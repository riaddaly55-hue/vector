/**
 * The Reality Engine's three.js view (WebGL2). It draws what the backend built and nothing else: every
 * mesh comes from the backend's validated buffers, every pose from the scene's motion laws
 * (./kinematics). Appearance is physically based shading for display, not an engineering result.
 *
 * Scene coordinates are Z up (SI metres); three.js is Y up, so the whole assembly hangs under one root
 * rotated −90° about X. This is the only module that imports three.js, and it is loaded with the modelling
 * workspace only (a separate chunk): the home screen never downloads it.
 */
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { remote } from "../viewer/orbit";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { decode } from "./buffers";
import { coordinates, explodeOffset, worldPoses } from "./kinematics";
import type { Appearance, BuiltComponent, MotionLaw, NormalDetail, SceneDocument } from "./types";

export interface ViewerStats {
  /** frames drawn per second while the view is moving (0 frames are drawn while it is still) */
  fps: number;
  /** CPU time to submit one frame (the GPU finishes asynchronously, so this is not the frame time) */
  frameMs: number;
  /** device pixels per CSS pixel the view currently renders at (adaptive) */
  pixelRatio: number;
  triangles: number;
  drawCalls: number;
  geometries: number;
  textures: number;
}

export interface ViewerOptions {
  onPick?: (id: string | null) => void;
  onStats?: (s: ViewerStats) => void;
  /** accent for the selection glow (a CSS colour) */
  accent?: string;
}

interface Part {
  group: THREE.Group;
  mesh: THREE.Mesh;
  key: string;
  material: THREE.MeshPhysicalMaterial;
  appearanceKey: string;
}

const STUDIO = 0x0b0a09; // near-black, faintly warm: the stage the assembly stands in
const KEY_LIGHT = 0xfff3e2;

function hasWebGL2(): boolean {
  try {
    return !!document.createElement("canvas").getContext("webgl2");
  } catch {
    return false;
  }
}

/** Box-projected UVs (scale in metres per texture repeat), so procedural normal detail has coordinates. */
function boxUV(pos: Float32Array, nor: Float32Array, scale: number): Float32Array {
  const uv = new Float32Array((pos.length / 3) * 2);
  const k = 1 / Math.max(scale, 1e-5);
  for (let i = 0, j = 0; i < pos.length; i += 3, j += 2) {
    const ax = Math.abs(nor[i]!), ay = Math.abs(nor[i + 1]!), az = Math.abs(nor[i + 2]!);
    let u: number, v: number;
    if (ax >= ay && ax >= az) [u, v] = [pos[i + 1]!, pos[i + 2]!];
    else if (ay >= az) [u, v] = [pos[i]!, pos[i + 2]!];
    else [u, v] = [pos[i]!, pos[i + 1]!];
    uv[j] = u * k;
    uv[j + 1] = v * k;
  }
  return uv;
}

/** Seeded procedural normal maps (no image files): brushed streaks, cast speckle, machined lay. */
const normalCache = new Map<string, THREE.Texture>();
function normalMap(detail: NormalDetail): THREE.Texture | null {
  if (detail.kind === "none" || detail.strength <= 0) return null;
  const hit = normalCache.get(detail.kind);
  if (hit) return hit;
  const N = 256;
  const height = new Float32Array(N * N);
  let seed = detail.kind.length * 7919;
  const rand = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  if (detail.kind === "brushed") {
    for (let y = 0; y < N; y++) {
      let h = rand();
      for (let x = 0; x < N; x++) {
        h = 0.92 * h + 0.08 * rand();
        height[y * N + x] = h;
      }
    }
  } else if (detail.kind === "cast") {
    for (let i = 0; i < N * N; i++) height[i] = rand();
    for (let pass = 0; pass < 2; pass++) {
      for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) {
        const s = height[y * N + x]! + height[y * N + ((x + 1) % N)]! + height[((y + 1) % N) * N + x]!;
        height[y * N + x] = s / 3;
      }
    }
  } else {
    // machined: fine periodic lay with slight irregularity
    for (let y = 0; y < N; y++) {
      const jitter = rand() * 0.3;
      for (let x = 0; x < N; x++) height[y * N + x] = 0.5 + 0.5 * Math.sin((y / N) * Math.PI * 2 * 24 + jitter);
    }
  }
  const data = new Uint8Array(N * N * 4);
  for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) {
    const dx = height[y * N + ((x + 1) % N)]! - height[y * N + ((x + N - 1) % N)]!;
    const dy = height[((y + 1) % N) * N + x]! - height[((y + N - 1) % N) * N + x]!;
    const nx = -dx * 2, ny = -dy * 2, nz = 1;
    const l = Math.hypot(nx, ny, nz);
    const o = (y * N + x) * 4;
    data[o] = ((nx / l) * 0.5 + 0.5) * 255;
    data[o + 1] = ((ny / l) * 0.5 + 0.5) * 255;
    data[o + 2] = ((nz / l) * 0.5 + 0.5) * 255;
    data[o + 3] = 255;
  }
  const tex = new THREE.DataTexture(data, N, N, THREE.RGBAFormat);
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.colorSpace = THREE.NoColorSpace;
  tex.generateMipmaps = true;
  tex.minFilter = THREE.LinearMipmapLinearFilter;
  tex.needsUpdate = true;
  normalCache.set(detail.kind, tex);
  return tex;
}

function applyAppearance(m: THREE.MeshPhysicalMaterial, a: Appearance): void {
  m.color.setStyle(a.base_color, THREE.SRGBColorSpace);
  m.metalness = a.metallic;
  m.roughness = a.roughness;
  // Transmission is drawn as plain see-through alpha: three.js's transmission costs a second render
  // pass of the whole scene (measured: it halved the frame rate under software WebGL) and blurs the
  // parts behind a clear plate, which is what the user needs to see.
  m.transmission = 0;
  m.ior = a.ior;
  m.opacity = Math.min(a.opacity, 1 - 0.78 * a.transmission);
  m.transparent = m.opacity < 1;
  m.depthWrite = m.opacity >= 1;
  m.clearcoat = a.clearcoat;
  m.clearcoatRoughness = a.clearcoat_roughness;
  m.emissive.setStyle(a.emissive, THREE.SRGBColorSpace);
  m.emissiveIntensity = a.emissive_intensity;
  const nm = normalMap(a.normal);
  m.normalMap = nm;
  if (nm) m.normalScale.set(a.normal.strength, a.normal.strength);
  m.envMapIntensity = 1;
  m.needsUpdate = true;
}

export class RealityViewer {
  readonly canvas: HTMLCanvasElement;
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private root = new THREE.Group();
  private camera: THREE.PerspectiveCamera;
  private controls: OrbitControls;
  private key: THREE.DirectionalLight;
  private floor: THREE.Mesh;
  private grid: THREE.GridHelper;
  private parts = new Map<string, Part>();
  private geometries = new Map<string, THREE.BufferGeometry>();
  private doc: SceneDocument | null = null;
  private laws: Record<string, MotionLaw> = {};
  private raf = 0;
  private last = 0;
  private frames = 0;
  private frameAcc = 0;
  private statsAt = 0;
  private selected: string | null = null;
  private section: THREE.Plane | null = null;
  private down: { x: number; y: number } | null = null;
  private resizeObs: ResizeObserver | null = null;
  /** simulation time (s), advanced while playing */
  time = 0;
  speed = 1;
  private explodeValue = 0;
  private playingValue = true;
  /** something changed since the last frame was drawn */
  private dirty = true;
  /** pixel ratios the view steps through when frames are slow; a still view is redrawn at the first */
  private ratios: number[];
  private level = 0;
  private slowWindows = 0;
  private fastWindows = 0;
  private sharp = false;
  private restSince = 0;

  get explode(): number {
    return this.explodeValue;
  }
  set explode(v: number) {
    this.explodeValue = v;
    this.dirty = true;
  }
  get playing(): boolean {
    return this.playingValue;
  }
  set playing(v: boolean) {
    this.playingValue = v;
    this.dirty = true;
  }

  static supported(): boolean {
    return hasWebGL2();
  }

  constructor(private host: HTMLElement, private opts: ViewerOptions = {}) {
    const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
    const best = Math.min(window.devicePixelRatio || 1, 2);
    this.ratios = [best, ...[1.5, 1, 0.75].filter((r) => r < best)];
    renderer.setPixelRatio(best);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.0;
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.localClippingEnabled = true;
    this.renderer = renderer;
    this.canvas = renderer.domElement;
    this.canvas.className = "vx-model-canvas";
    host.appendChild(this.canvas);

    const pmrem = new THREE.PMREMGenerator(renderer);
    this.scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    pmrem.dispose();
    this.scene.background = new THREE.Color(STUDIO);

    this.camera = new THREE.PerspectiveCamera(32, 1, 0.001, 50);
    this.camera.position.set(0.22, 0.16, 0.26);
    this.controls = new OrbitControls(this.camera, this.canvas);
    remote(this.controls);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.12;
    this.controls.screenSpacePanning = true;
    this.controls.minDistance = 0.02;
    this.controls.maxDistance = 5;
    this.controls.addEventListener("change", this.invalidate);

    this.scene.add(new THREE.HemisphereLight(0xfff6ea, 0x1a1612, 0.35));
    this.key = new THREE.DirectionalLight(KEY_LIGHT, 2.4);
    this.key.castShadow = true;
    this.key.shadow.mapSize.set(2048, 2048);
    this.key.shadow.bias = -0.0002;
    this.key.shadow.normalBias = 0.0004;
    this.key.shadow.radius = 3;
    this.scene.add(this.key, this.key.target);
    const rim = new THREE.DirectionalLight(0xffe2c0, 0.6);
    rim.position.set(-0.3, 0.25, -0.35);
    this.scene.add(rim);

    this.floor = new THREE.Mesh(
      new THREE.CircleGeometry(1, 96),
      new THREE.MeshStandardMaterial({ color: 0x141210, roughness: 0.92, metalness: 0 }),
    );
    this.floor.rotation.x = -Math.PI / 2;
    this.floor.receiveShadow = true;
    this.scene.add(this.floor);
    this.grid = new THREE.GridHelper(1, 40, 0x3a3128, 0x221d18);
    (this.grid.material as THREE.Material).transparent = true;
    (this.grid.material as THREE.Material).opacity = 0.55;
    this.scene.add(this.grid);

    this.root.rotation.x = -Math.PI / 2; // scene Z up → three.js Y up
    this.scene.add(this.root);

    this.canvas.addEventListener("pointerdown", this.onDown);
    this.canvas.addEventListener("pointerup", this.onUp);
    this.resizeObs = new ResizeObserver(() => this.resize());
    this.resizeObs.observe(host);
    this.resize();
    this.raf = requestAnimationFrame(this.loop);
  }

  // ---- content -----------------------------------------------------------------------------

  /** Show a scene. Geometry is reused by key, so an edit only replaces what was regenerated. */
  setScene(doc: SceneDocument, built: Record<string, BuiltComponent>, laws: Record<string, MotionLaw>): void {
    this.dirty = true;
    const first = this.doc === null;
    this.doc = doc;
    this.laws = laws;
    const keep = new Set<string>();
    for (const c of doc.components) {
      const b = built[c.id];
      if (!b?.buffers) continue;
      keep.add(c.id);
      let geo = this.geometries.get(b.geometry_key);
      if (!geo) {
        const d = decode(b.buffers);
        geo = new THREE.BufferGeometry();
        geo.setAttribute("position", new THREE.BufferAttribute(d.positions, 3));
        geo.setAttribute("normal", new THREE.BufferAttribute(d.normals, 3));
        const mat = doc.materials[c.material];
        geo.setAttribute("uv", new THREE.BufferAttribute(boxUV(d.positions, d.normals, mat?.appearance.normal.scale_m ?? 0.004), 2));
        geo.setIndex(new THREE.BufferAttribute(d.indices, 1));
        geo.computeBoundingSphere();
        this.geometries.set(b.geometry_key, geo);
      }
      let part = this.parts.get(c.id);
      if (!part) {
        const material = new THREE.MeshPhysicalMaterial();
        const mesh = new THREE.Mesh(geo, material);
        mesh.castShadow = true;
        mesh.receiveShadow = true;
        mesh.userData.componentId = c.id;
        const group = new THREE.Group();
        group.add(mesh);
        this.root.add(group);
        part = { group, mesh, key: b.geometry_key, material, appearanceKey: "" };
        this.parts.set(c.id, part);
      } else if (part.key !== b.geometry_key) {
        part.mesh.geometry = geo;
        part.key = b.geometry_key;
      }
      const mat = doc.materials[c.material];
      const aKey = `${c.material}:${JSON.stringify(mat?.appearance)}`;
      if (mat && aKey !== part.appearanceKey) {
        applyAppearance(part.material, mat.appearance);
        part.appearanceKey = aKey;
        if (c.id === this.selected) this.highlight(c.id, true);
      }
      part.group.visible = c.visible;
      // the transparent front plate should not throw a solid shadow
      part.mesh.castShadow = !(mat && mat.appearance.transmission > 0.5);
    }
    for (const [id, part] of this.parts) {
      if (keep.has(id)) continue;
      this.root.remove(part.group);
      part.material.dispose();
      this.parts.delete(id);
    }
    const used = new Set([...this.parts.values()].map((p) => p.key));
    for (const [k, g] of this.geometries) if (!used.has(k)) (g.dispose(), this.geometries.delete(k));
    this.applySection();
    this.pose();
    if (first) this.frame();
  }

  setVisible(id: string, visible: boolean): void {
    this.dirty = true;
    const p = this.parts.get(id);
    if (p) p.group.visible = visible;
  }

  select(id: string | null): void {
    if (this.selected) this.highlight(this.selected, false);
    this.selected = id;
    if (id) this.highlight(id, true);
  }

  private highlight(id: string, on: boolean): void {
    this.dirty = true;
    const p = this.parts.get(id);
    const mat = this.doc?.components.find((c) => c.id === id);
    const app = mat ? this.doc?.materials[mat.material]?.appearance : undefined;
    if (!p || !app) return;
    if (on) {
      p.material.emissive.setStyle(this.opts.accent ?? "#dca43c", THREE.SRGBColorSpace);
      p.material.emissiveIntensity = 0.16;
    } else {
      p.material.emissive.setStyle(app.emissive, THREE.SRGBColorSpace);
      p.material.emissiveIntensity = app.emissive_intensity;
    }
  }

  /** Section view: keep only the part of the assembly behind a plane across the shafts (scene Y). */
  setSection(on: boolean, offset = 0): void {
    this.section = on ? new THREE.Plane(new THREE.Vector3(0, 0, -1), offset) : null;
    this.applySection();
  }

  private applySection(): void {
    this.dirty = true;
    for (const p of this.parts.values()) {
      p.material.clippingPlanes = this.section ? [this.section] : null;
      p.material.side = this.section ? THREE.DoubleSide : THREE.FrontSide;
      p.material.needsUpdate = true;
    }
  }

  /** Fit the camera to the visible assembly. */
  frame(): void {
    this.dirty = true;
    const box = new THREE.Box3();
    this.root.updateMatrixWorld(true);
    for (const p of this.parts.values()) if (p.group.visible) box.expandByObject(p.group);
    if (box.isEmpty()) return;
    const sphere = box.getBoundingSphere(new THREE.Sphere());
    const r = Math.max(sphere.radius, 0.01);
    const dist = r / Math.sin(THREE.MathUtils.degToRad(this.camera.fov / 2)) * 1.05;
    const dir = new THREE.Vector3(0.62, 0.42, 0.66).normalize();
    this.controls.target.copy(sphere.center);
    this.camera.position.copy(sphere.center).addScaledVector(dir, dist);
    this.camera.near = r / 100;
    this.camera.far = r * 100;
    this.camera.updateProjectionMatrix();
    // floor and grid sit just under the assembly; the shadow camera covers it
    const floorY = box.min.y - 0.0005;
    this.floor.position.y = floorY;
    this.floor.scale.setScalar(r * 8);
    this.grid.position.y = floorY + 0.0002;
    this.grid.scale.setScalar(r * 4);
    this.key.position.copy(sphere.center).add(new THREE.Vector3(r * 2.2, r * 4, r * 1.6));
    this.key.target.position.copy(sphere.center);
    const cam = this.key.shadow.camera;
    cam.left = cam.bottom = -r * 1.8;
    cam.right = cam.top = r * 1.8;
    cam.near = r * 0.5;
    cam.far = r * 10;
    cam.updateProjectionMatrix();
    this.controls.update();
  }

  /** Turn the view around the target (radians); used by the gesture actions, like a mouse drag. */
  orbit(dTheta: number, dPhi: number): void {
    const offset = this.camera.position.clone().sub(this.controls.target);
    const sph = new THREE.Spherical().setFromVector3(offset);
    sph.theta -= dTheta;
    sph.phi = Math.min(Math.PI - 0.05, Math.max(0.05, sph.phi - dPhi));
    offset.setFromSpherical(sph);
    this.camera.position.copy(this.controls.target).add(offset);
    this.camera.lookAt(this.controls.target);
    this.controls.update();
    this.dirty = true;
  }

  /** The camera around the target: azimuth and polar angle in degrees, distance in scene units. */
  view(): { azimuth: number; polar: number; distance: number } {
    const sph = new THREE.Spherical().setFromVector3(this.camera.position.clone().sub(this.controls.target));
    return { azimuth: (sph.theta * 180) / Math.PI, polar: (sph.phi * 180) / Math.PI, distance: sph.radius };
  }

  /** Move the camera towards (factor < 1) or away from (> 1) the target, within the control limits. */
  dolly(factor: number): void {
    const offset = this.camera.position.clone().sub(this.controls.target);
    const d = Math.min(this.controls.maxDistance, Math.max(this.controls.minDistance, offset.length() * factor));
    offset.setLength(d);
    this.camera.position.copy(this.controls.target).add(offset);
    this.controls.update();
    this.dirty = true;
  }

  reset(): void {
    this.dirty = true;
    this.time = 0;
    this.pose();
  }

  // ---- loop --------------------------------------------------------------------------------

  private pose(): void {
    if (!this.doc) return;
    const poses = worldPoses(this.doc, coordinates(this.laws, this.time));
    for (const c of this.doc.components) {
      const p = this.parts.get(c.id);
      const w = poses.get(c.id);
      if (!p || !w) continue;
      const off = explodeOffset(c.explode?.direction, c.explode?.distance ?? 0, this.explode);
      p.group.position.set(w.translation[0] + off[0], w.translation[1] + off[1], w.translation[2] + off[2]);
      p.group.quaternion.set(w.rotation[0], w.rotation[1], w.rotation[2], w.rotation[3]);
    }
  }

  /** Ask for a redraw (the view draws only when something moved or changed). */
  invalidate = (): void => {
    this.dirty = true;
  };

  private setRatio(r: number): void {
    if (this.renderer.getPixelRatio() === r) return;
    this.renderer.setPixelRatio(r);
    this.resize();
  }

  // Adaptive resolution: while moving, step the pixel ratio down after two slow windows (< 24 fps)
  // and back up after five fast ones (> 50 fps). Simulation time does not depend on it.
  private adapt(fps: number): void {
    if (fps < 24) {
      this.fastWindows = 0;
      if (++this.slowWindows >= 2 && this.level < this.ratios.length - 1) {
        this.level++;
        this.slowWindows = 0;
      }
    } else if (fps > 50) {
      this.slowWindows = 0;
      if (++this.fastWindows >= 5 && this.level > 0) {
        this.level--;
        this.fastWindows = 0;
      }
    } else this.slowWindows = this.fastWindows = 0;
    this.setRatio(this.ratios[this.level] ?? 1);
  }

  private loop = (now: number): void => {
    this.raf = requestAnimationFrame(this.loop);
    // analytic motion: any time step is exact, so only a long pause (hidden tab) is clamped
    const dt = this.last ? Math.min((now - this.last) / 1000, 1) : 0;
    this.last = now;
    if (this.playing) this.time += dt * this.speed;
    this.controls.update(); // emits "change" while damping, which marks the view dirty
    const moving = this.playing || this.dirty;
    if (!this.statsAt) this.statsAt = now;
    if (moving) {
      this.restSince = now;
      if (this.sharp) {
        this.sharp = false;
        this.setRatio(this.ratios[this.level] ?? 1);
      }
      this.dirty = false;
      this.draw();
    } else if (!this.sharp && now - this.restSince > 400) {
      // at rest for 400 ms: one frame at full resolution, so a still image is never degraded (the delay
      // keeps this possibly slow frame out of the way of the next click or drag)
      this.sharp = true;
      this.setRatio(this.ratios[0] ?? 1);
      this.draw();
      this.frames--; // not a motion frame
    }
    if (now - this.statsAt >= 1000) {
      const info = this.renderer.info;
      const fps = (this.frames * 1000) / (now - this.statsAt);
      if (this.frames > 0) this.adapt(fps);
      this.opts.onStats?.({
        fps,
        frameMs: this.frames > 0 ? this.frameAcc / this.frames : 0,
        pixelRatio: this.renderer.getPixelRatio(),
        triangles: info.render.triangles,
        drawCalls: info.render.calls,
        geometries: info.memory.geometries,
        textures: info.memory.textures,
      });
      this.frames = 0;
      this.frameAcc = 0;
      this.statsAt = now;
    }
  };

  private draw(): void {
    this.pose();
    const t0 = performance.now();
    this.renderer.render(this.scene, this.camera);
    this.frameAcc += performance.now() - t0;
    this.frames++;
  }

  private resize(): void {
    const w = Math.max(1, this.host.clientWidth);
    const h = Math.max(1, this.host.clientHeight);
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.dirty = true;
  }

  // ---- picking -----------------------------------------------------------------------------

  private onDown = (e: PointerEvent): void => {
    this.down = { x: e.clientX, y: e.clientY };
  };

  private onUp = (e: PointerEvent): void => {
    if (!this.down) return;
    const moved = Math.hypot(e.clientX - this.down.x, e.clientY - this.down.y);
    this.down = null;
    if (moved > 4) return; // a drag rotates the view; only a click picks
    const rect = this.canvas.getBoundingClientRect();
    const ndc = new THREE.Vector2(((e.clientX - rect.left) / rect.width) * 2 - 1, -((e.clientY - rect.top) / rect.height) * 2 + 1);
    const ray = new THREE.Raycaster();
    ray.setFromCamera(ndc, this.camera);
    const meshes = [...this.parts.values()].filter((p) => p.group.visible).map((p) => p.mesh);
    const hits = ray.intersectObjects(meshes, false).filter((h) => !this.section || this.section.distanceToPoint(h.point) >= 0);
    const id = (hits[0]?.object.userData.componentId as string | undefined) ?? null;
    this.opts.onPick?.(id);
  };

  dispose(): void {
    cancelAnimationFrame(this.raf);
    this.resizeObs?.disconnect();
    this.canvas.removeEventListener("pointerdown", this.onDown);
    this.canvas.removeEventListener("pointerup", this.onUp);
    this.controls.dispose();
    for (const p of this.parts.values()) p.material.dispose();
    for (const g of this.geometries.values()) g.dispose();
    this.scene.environment?.dispose();
    this.floor.geometry.dispose();
    (this.floor.material as THREE.Material).dispose();
    this.grid.geometry.dispose();
    (this.grid.material as THREE.Material).dispose();
    this.renderer.dispose();
    this.canvas.remove();
  }
}
