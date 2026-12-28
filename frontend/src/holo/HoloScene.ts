/**
 * The hologram: the real geometry of the open design, drawn as light over the camera picture.
 *
 * Every link of the design becomes one mesh (a few dozen draws instead of hundreds), first into depth only,
 * then as a glow that is strongest where the surface turns away, plus the sharp edges as lines. A ring of
 * marks turns underneath. No post-processing: the picture has to follow a hand within a few milliseconds.
 */
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { mergeGeometries } from "three/addons/utils/BufferGeometryUtils.js";

const AMBER = new THREE.Color("#ffb347");
const HOT = new THREE.Color("#ffe2ad");

const GLOW = {
  vertexShader: `varying vec3 vN; varying vec3 vV; varying float vY;
    void main() { vec4 p = modelViewMatrix * vec4(position, 1.0); vN = normalize(normalMatrix * normal); vV = normalize(-p.xyz);
      vY = p.y; gl_Position = projectionMatrix * p; }`,
  fragmentShader: `uniform vec3 color; uniform float time; uniform float gain; uniform float pitch;
    varying vec3 vN; varying vec3 vV; varying float vY;
    void main() { float f = 1.0 - abs(dot(normalize(vN), normalize(vV)));
      float line = 0.82 + 0.18 * sin(6.2831 * (vY / pitch - time * 0.6));
      float a = (0.10 + 0.95 * f * f) * line * gain; gl_FragColor = vec4(color * a, a * 0.75); }`,
};

interface Link { group: THREE.Group; mesh: THREE.Mesh; parts: { name: string; from: number; count: number }[]; away: THREE.Vector3 }

export class HoloScene {
  readonly renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera = new THREE.PerspectiveCamera(32, 1, 0.05, 50);
  /** where the hand put it: position, turn and size; the model inside has a radius of one */
  private holder = new THREE.Group();
  private root = new THREE.Group();
  private ring = new THREE.Group();
  private links = new Map<string, Link>();
  private glow = new THREE.ShaderMaterial({
    ...GLOW, uniforms: { color: { value: AMBER }, time: { value: 0 }, gain: { value: 1 }, pitch: { value: 0.05 } },
    transparent: true, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor, depthWrite: false,
  });
  private depth = new THREE.MeshBasicMaterial({ colorWrite: false, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 });
  private line = new THREE.LineBasicMaterial({ color: AMBER, transparent: true, opacity: 0.55, blending: THREE.AdditiveBlending, depthWrite: false });
  private chosen: THREE.Mesh | null = null;
  private mats: Record<string, THREE.Matrix4> = {};
  private spread = 0;
  private wanted = 0;
  triangles = 0;
  /** no graphics card: the processor draws, so the picture is kept small and calm */
  readonly software: boolean;

  /** Draws in a canvas of its own inside `host`: a canvas whose context was given up cannot be used again. */
  constructor(host: HTMLElement) {
    this.renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true, premultipliedAlpha: true });
    host.appendChild(this.renderer.domElement);
    this.renderer.setPixelRatio(1);
    const gl = this.renderer.getContext();
    const info = gl.getExtension("WEBGL_debug_renderer_info");
    this.software = /swiftshader|llvmpipe|software|basic render/i.test(String(info ? gl.getParameter(info.UNMASKED_RENDERER_WEBGL) : ""));
    this.renderer.setClearColor(0, 0);
    this.camera.position.set(0, 0, 4.6);
    this.root.rotation.x = -Math.PI / 2; // millimetres, Z up
    this.holder.add(this.root, this.ring);
    this.scene.add(this.holder);
    this.buildRing();
    this.reset();
  }

  private buildRing(): void {
    const seg: number[] = [];
    const arc = (r: number, from: number, to: number, n = 40) => {
      for (let i = 0; i < n; i++) for (const k of [i, i + 1]) {
        const a = from + ((to - from) * k) / n;
        seg.push(r * Math.cos(a), 0, r * Math.sin(a));
      }
    };
    for (let i = 0; i < 3; i++) arc(1.02, (i * 2 * Math.PI) / 3, (i * 2 * Math.PI) / 3 + 1.7);
    for (let i = 0; i < 6; i++) arc(1.1, (i * Math.PI) / 3 + 0.2, (i * Math.PI) / 3 + 0.75, 12);
    for (let i = 0; i < 72; i++) {
      const a = (i * Math.PI) / 36, q = i % 6 ? 0.965 : 0.93;
      seg.push(0.985 * Math.cos(a), 0, 0.985 * Math.sin(a), q * Math.cos(a), 0, q * Math.sin(a));
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(seg, 3));
    this.ring.add(new THREE.LineSegments(g, this.line));
  }

  /** `linkOf`: node of the file → link of the design; `pose`: where the links stand now. */
  async load(glb: ArrayBuffer, linkOf: ReadonlyMap<string, string>, pose: Record<string, THREE.Matrix4>): Promise<void> {
    const gltf = await new GLTFLoader().parseAsync(glb, "");
    for (const l of this.links.values()) l.group.removeFromParent();
    this.links.clear();
    this.triangles = 0;
    gltf.scene.updateMatrixWorld(true);
    const byLink = new Map<string, { name: string; g: THREE.BufferGeometry; e: THREE.BufferGeometry }[]>();
    const edges = new Map<string, THREE.BufferGeometry>();
    for (const node of [...gltf.scene.children]) {
      const link = linkOf.get(node.name) ?? "base";
      const list = byLink.get(link) ?? [];
      byLink.set(link, list);
      node.traverse((o) => {
        const m = o as THREE.Mesh;
        if (!m.isMesh) return;
        const g = new THREE.BufferGeometry();
        g.setAttribute("position", m.geometry.attributes.position!.clone());
        g.setAttribute("normal", m.geometry.attributes.normal!.clone());
        const n = m.geometry.attributes.position!.count;
        g.setIndex(m.geometry.index ? m.geometry.index.clone() : [...Array(n).keys()]);
        g.applyMatrix4(m.matrixWorld);
        // the same screw many times: find its edges once
        const e = edges.get(m.geometry.uuid) ?? new THREE.EdgesGeometry(m.geometry, 32);
        edges.set(m.geometry.uuid, e);
        list.push({ name: node.name, g, e: e.clone().applyMatrix4(m.matrixWorld) });
      });
    }
    const all = new THREE.Box3();
    for (const [link, list] of byLink) {
      const geometry = mergeGeometries(list.map((x) => x.g));
      const lines = mergeGeometries(list.map((x) => x.e));
      if (!geometry || !lines) continue;
      const parts: Link["parts"] = [];
      let from = 0;
      for (const x of list) {
        const count = x.g.index!.count;
        parts.push({ name: x.name, from, count });
        from += count;
      }
      this.triangles += from / 3;
      const mesh = new THREE.Mesh(geometry, this.glow);
      mesh.renderOrder = 2;
      const first = new THREE.Mesh(geometry, this.depth);
      const ln = new THREE.LineSegments(lines, this.line);
      ln.renderOrder = 3;
      const group = new THREE.Group();
      group.matrixAutoUpdate = false;
      group.add(first, mesh, ln);
      this.root.add(group);
      geometry.computeBoundingBox();
      all.union(geometry.boundingBox!.clone().applyMatrix4(pose[link] ?? new THREE.Matrix4()));
      this.links.set(link, { group, mesh, parts, away: geometry.boundingBox!.getCenter(new THREE.Vector3()) });
    }
    const ball = all.getBoundingSphere(new THREE.Sphere());
    const k = 1 / Math.max(ball.radius, 1);
    this.root.scale.setScalar(k);
    this.root.position.set(-ball.center.x * k, -ball.center.z * k, ball.center.y * k);
    this.ring.position.y = (all.min.z - ball.center.z) * k - 0.03;
    this.glow.uniforms.pitch!.value = 0.035;
    for (const [name, l] of this.links) l.away.applyMatrix4(pose[name] ?? new THREE.Matrix4()).sub(ball.center);
    this.pose(pose);
  }

  pose(mats: Record<string, THREE.Matrix4>): void {
    this.mats = mats;
    const move = new THREE.Matrix4();
    for (const [name, l] of this.links) {
      l.group.matrix.copy(mats[name] ?? move.identity());
      if (this.spread > 0) l.group.matrix.premultiply(new THREE.Matrix4().makeTranslation(l.away.clone().multiplyScalar(this.spread)));
      l.group.matrixWorldNeedsUpdate = true;
    }
  }

  // ---- what gestures and the mouse do (dx, dy: share of the picture's width and height)

  turn(dx: number, dy: number): void {
    const q = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), dx * Math.PI * 2.2);
    q.premultiply(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), dy * Math.PI * 1.4));
    this.holder.quaternion.premultiply(q);
  }

  scale(factor: number, roll = 0): void {
    this.holder.scale.setScalar(Math.min(2, Math.max(0.25, this.holder.scale.x * factor)));
    if (roll) this.holder.quaternion.premultiply(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), -roll));
  }

  carry(dx: number, dy: number): void {
    const h = 2 * this.camera.position.z * Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2));
    const p = this.holder.position;
    p.x = Math.min(2, Math.max(-2, p.x + dx * h * this.camera.aspect));
    p.y = Math.min(1.4, Math.max(-1.4, p.y - dy * h));
  }

  explode(): void {
    this.wanted = this.wanted > 0 ? 0 : 0.7;
  }

  reset(): void {
    this.holder.position.set(0, -0.05, 0);
    this.holder.scale.setScalar(0.95);
    this.holder.quaternion.setFromEuler(new THREE.Euler(0.32, -0.6, 0));
    this.wanted = 0;
    this.choose(null);
  }

  /** The part at a place of the picture (0…1), lit up; null when there is none. */
  select(x: number, y: number): string | null {
    const ray = new THREE.Raycaster();
    this.scene.updateMatrixWorld(true);
    ray.setFromCamera(new THREE.Vector2(x * 2 - 1, 1 - y * 2), this.camera);
    const hit = ray.intersectObjects([...this.links.values()].map((l) => l.mesh), false)[0];
    const link = hit ? [...this.links.values()].find((l) => l.mesh === hit.object) : undefined;
    const at = (hit?.faceIndex ?? -1) * 3;
    const part = link?.parts.find((p) => at >= p.from && at < p.from + p.count);
    this.choose(link && part ? { link, part } : null);
    return part?.name ?? null;
  }

  private choose(c: { link: Link; part: Link["parts"][number] } | null): void {
    this.chosen?.removeFromParent();
    this.chosen?.geometry.dispose();
    (this.chosen?.material as THREE.Material | undefined)?.dispose();
    this.chosen = null;
    if (!c) return;
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", c.link.mesh.geometry.attributes.position!);
    g.setIndex(c.link.mesh.geometry.index);
    g.setDrawRange(c.part.from, c.part.count);
    this.chosen = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ color: HOT, transparent: true, opacity: 0.3, blending: THREE.AdditiveBlending, depthWrite: false }));
    this.chosen.renderOrder = 4;
    c.link.group.add(this.chosen);
  }

  /** Where things stand, for the tests and the display. */
  state(): { x: number; y: number; scale: number; turn: number[]; spread: number } {
    const { position: p, scale: s, quaternion: q } = this.holder;
    return { x: p.x, y: p.y, scale: s.x, turn: q.toArray().map((v) => Math.round(v * 1e4) / 1e4), spread: this.spread };
  }

  size(w: number, h: number): void {
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }

  /** Draw; `dt` seconds since the last picture (0: do not advance the slow movements). */
  draw(dt: number, still = false): void {
    if (Math.abs(this.wanted - this.spread) > 1e-3) {
      this.spread = still ? this.wanted : this.spread + (this.wanted - this.spread) * Math.min(1, dt * 6);
      this.pose(this.mats);
    }
    if (!still) {
      this.ring.rotation.y += dt * 0.35;
      this.glow.uniforms.time!.value += dt;
    }
    this.renderer.render(this.scene, this.camera);
  }

  dispose(): void {
    this.choose(null);
    for (const l of this.links.values()) l.group.traverse((o) => (o as THREE.Mesh).geometry?.dispose());
    for (const m of [this.glow, this.depth, this.line]) m.dispose();
    this.renderer.dispose();
    this.renderer.forceContextLoss();
    this.renderer.domElement.remove();
  }
}
