/** Layers of a print or levels of a milling job in WebGL: every path as a line at its height, up to
 * the level chosen; for milling also the block as the simulated cutter leaves it. */
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { remote } from "../viewer/orbit";
import { segments, type PathsData } from "./pathsMath";
import { power } from "../render3d/power";

export const COLOURS: Record<string, number> = {
  wall: 0xffd27a, inner: 0xdca43c, solid: 0xb8741e, infill: 0x7a4f1a, support: 0x9a5a3a, skirt: 0x5a4a34, cut: 0xffc55a, drill: 0xff8a3a,
};

export class PathsViewer {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera = new THREE.PerspectiveCamera(35, 1, 0.1, 1e5);
  private controls: OrbitControls;
  private lines: { kind: string; obj: THREE.LineSegments; ends: number[] }[] = [];
  private now: THREE.LineSegments;
  private resize: ResizeObserver | null;
  private frame = 0;

  constructor(private host: HTMLElement, private d: PathsData) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true });
    this.renderer.setPixelRatio(power.pixelRatio);
    this.renderer.setClearColor(0x0b0a09, 1);
    host.appendChild(this.renderer.domElement);
    const root = new THREE.Group();
    root.rotation.x = -Math.PI / 2; // heights are z, three.js has y up
    this.scene.add(root);
    for (const [kind, part] of Object.entries(segments(d))) {
      const geo = new THREE.BufferGeometry();
      geo.setAttribute("position", new THREE.BufferAttribute(part.at, 3));
      const obj = new THREE.LineSegments(geo, new THREE.LineBasicMaterial({ color: COLOURS[kind] ?? 0xdca43c, transparent: true, opacity: d.kind === "mill" ? 0.9 : 0.42 }));
      this.lines.push({ kind, obj, ends: part.ends });
      root.add(obj);
    }
    // the newest level, bright
    this.now = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color: 0xfff2d0 }));
    root.add(this.now);
    if (d.surface) root.add(this.block(d.surface));
    this.scene.add(new THREE.AmbientLight(0xffffff, 1.1));
    const key = new THREE.DirectionalLight(0xfff0d8, 2.2);
    key.position.set(1, 2, 1.4);
    this.scene.add(key);
    const [w, l, h] = d.size, r = Math.hypot(w, l, h) / 2;
    const middle = new THREE.Vector3(0, d.kind === "mill" ? -h / 2 : h / 2, 0);
    this.camera.near = r / 100;
    this.camera.far = r * 100;
    this.camera.position.copy(middle).add(new THREE.Vector3(0.55, 0.75, 1).normalize().multiplyScalar((r / Math.sin((17.5 * Math.PI) / 180)) * 1.08));
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    remote(this.controls);
    this.controls.target.copy(middle);
    this.controls.enableDamping = true;
    this.controls.addEventListener("change", () => this.request());
    this.resize = typeof ResizeObserver === "function" ? new ResizeObserver(() => this.fit()) : null;
    this.resize?.observe(host);
    this.fit();
    this.show(d.levels.length, new Set());
  }

  private block(s: NonNullable<PathsData["surface"]>): THREE.Mesh {
    // one more point on every side, on the ground, so that the block has walls
    const rows = s.z.length / s.columns, wide = s.columns + 2, index: number[] = [], ground = s.z.reduce((a, b) => Math.min(a, b), 0);
    const at = new Float32Array(wide * (rows + 2) * 3), inside = (v: number, n: number) => Math.min(n - 1, Math.max(0, v - 1));
    for (let j = 0; j < rows + 2; j++) for (let i = 0; i < wide; i++) {
      const k = j * wide + i, a = inside(i, s.columns), b = inside(j, rows), edge = a !== i - 1 || b !== j - 1;
      at.set([s.x0 + a * s.step, s.y0 + b * s.step, edge ? ground : s.z[b * s.columns + a]!], k * 3);
      if (i && j) index.push(k, k - 1, k - wide, k - 1, k - wide - 1, k - wide);
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(at, 3));
    geo.setIndex(index);
    const flat = geo.toNonIndexed();
    geo.dispose();
    flat.computeVertexNormals();
    return new THREE.Mesh(flat, new THREE.MeshStandardMaterial({ color: 0xa08a66, metalness: 0.35, roughness: 0.55, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 }));
  }

  /** Draw the first ``count`` levels without the kinds in ``hidden``. */
  show(count: number, hidden: ReadonlySet<string>): void {
    for (const { kind, obj, ends } of this.lines) {
      obj.visible = !hidden.has(kind);
      obj.geometry.setDrawRange(0, count > 0 ? ends[Math.min(count, ends.length) - 1]! : 0);
    }
    const newest = segments({ ...this.d, levels: this.d.levels.slice(Math.max(0, count - 1), count) });
    const all = Object.entries(newest).filter(([k]) => !hidden.has(k)).flatMap(([, p]) => Array.from(p.at));
    this.now.geometry.dispose();
    this.now.geometry = new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute(all, 3));
    this.now.visible = count < this.d.levels.length;
    this.request();
  }

  private fit(): void {
    const w = Math.max(1, this.host.clientWidth), h = Math.max(1, this.host.clientHeight);
    this.renderer.setSize(w, h, false);
    this.renderer.domElement.style.width = "100%";
    this.renderer.domElement.style.height = "100%";
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.request();
  }

  private request(): void {
    if (this.frame || !this.controls) return;
    this.frame = requestAnimationFrame(() => {
      this.frame = 0;
      const moving = this.controls.update();
      this.renderer.render(this.scene, this.camera);
      if (moving) this.request();
    });
  }

  dispose(): void {
    cancelAnimationFrame(this.frame);
    this.resize?.disconnect();
    this.controls.dispose();
    this.scene.traverse((o) => {
      const m = o as THREE.Mesh;
      m.geometry?.dispose();
      (m.material as THREE.Material | undefined)?.dispose();
    });
    this.renderer.dispose();
    this.renderer.domElement.remove();
  }
}
