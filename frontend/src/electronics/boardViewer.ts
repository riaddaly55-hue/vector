/** A two-layer board in WebGL, as laid out: copper, holes, ground area, parts by their sizes. Lengths in mm. */
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { remote } from "../viewer/orbit";
import { power } from "../render3d/power";

type XY = [number, number];
export interface BoardItem { name: string; label: string; look: string; foot: string; body: [number, number, number]; x: number; y: number; turn: number; /** x, y, width, height, drill, round, net */ pads: [number, number, number, number, number, boolean, string][] }
export interface BoardData { size: XY; items: BoardItem[]; /** net, layer (0 top), width, points */ lines: [string, number, number, XY[]][]; vias: [string, number, number][]; pour: [XY[], XY[][]][]; holes: XY[]; drill: number; via: XY }
const THICK = 1.6, SKIN = 0.05;
const GOLD = 0xdca43c, BRIGHT = 0xfff2d0;

export class BoardViewer {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera = new THREE.PerspectiveCamera(32, 1, 0.5, 5000);
  private controls: OrbitControls;
  private parts = new THREE.Group();
  private copper: { net: string; layer: number; mesh: THREE.Mesh }[] = [];
  private mats = new Map<string, THREE.MeshStandardMaterial>();
  private resize: ResizeObserver | null;
  private frame = 0;
  private r: number;

  constructor(private host: HTMLElement, private d: BoardData) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true });
    this.renderer.setPixelRatio(power.pixelRatio);
    this.renderer.setClearColor(0x0b0a09, 1);
    host.appendChild(this.renderer.domElement);
    const [w, h] = d.size, root = new THREE.Group();
    root.rotation.x = -Math.PI / 2;
    root.position.set(-w / 2, 0, h / 2);
    this.scene.add(root);
    // the plate with its holes
    const plate = new THREE.Shape([new THREE.Vector2(0, 0), new THREE.Vector2(w, 0), new THREE.Vector2(w, h), new THREE.Vector2(0, h)]);
    const hole = (x: number, y: number, r: number) => { const p = new THREE.Path(); p.absarc(x, y, r, 0, Math.PI * 2, true); plate.holes.push(p); };
    d.holes.forEach(([x, y]) => hole(x, y, d.drill / 2));
    d.items.forEach((i) => i.pads.forEach((p) => p[4] && hole(p[0], p[1], p[4] / 2)));
    d.vias.forEach(([, x, y]) => hole(x, y, d.via[1] / 2));
    root.add(this.mesh(new THREE.ExtrudeGeometry(plate, { depth: THICK, bevelEnabled: false, curveSegments: 20 }), this.mat("plate", 0x2b2116, 0.1, 0.5)));
    const flat = (net: string, layer: number, geo: THREE.BufferGeometry, up = 0) => {
      const m = this.mesh(geo, this.mat(`cu${layer}${net}`, GOLD, 0.85, 0.32));
      m.position.z = layer === 0 ? THICK + SKIN / 2 + up : -SKIN / 2 - up;
      this.copper.push({ net, layer, mesh: m });
      root.add(m);
    };
    for (const [outer, inner] of d.pour) {
      const s = new THREE.Shape(outer.map(([x, y]) => new THREE.Vector2(x, y)));
      s.holes = inner.map((l) => new THREE.Path(l.map(([x, y]) => new THREE.Vector2(x, y))));
      flat("0", 1, new THREE.ExtrudeGeometry(s, { depth: SKIN * 0.6, bevelEnabled: false }).translate(0, 0, -SKIN * 0.3));
    }
    for (const [net, layer, width, points] of d.lines) {
      points.slice(1).forEach((b, i) => {
        const a = points[i]!, n = Math.hypot(b[0] - a[0], b[1] - a[1]);
        if (n > 1e-6) flat(net, layer, new THREE.BoxGeometry(n, width, SKIN).rotateZ(Math.atan2(b[1] - a[1], b[0] - a[0])).translate((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, 0));
      });
      for (const p of points) flat(net, layer, new THREE.CylinderGeometry(width / 2, width / 2, SKIN, 16).rotateX(Math.PI / 2).translate(p[0], p[1], 0));
    }
    const ring = (x: number, y: number, a: number, b: number, drill: number, round: boolean) => {
      const s = new THREE.Shape();
      if (round && a === b) s.absarc(x, y, a / 2, 0, Math.PI * 2);
      else s.moveTo(x - a / 2, y - b / 2).lineTo(x + a / 2, y - b / 2).lineTo(x + a / 2, y + b / 2).lineTo(x - a / 2, y + b / 2);
      if (drill) { const p = new THREE.Path(); p.absarc(x, y, drill / 2, 0, Math.PI * 2, true); s.holes.push(p); }
      return new THREE.ExtrudeGeometry(s, { depth: SKIN, bevelEnabled: false, curveSegments: 20 }).translate(0, 0, -SKIN / 2);
    };
    for (const i of d.items) for (const [x, y, a, b, drill, round, net] of i.pads) for (const layer of drill ? [0, 1] : [0]) flat(net, layer, ring(x, y, a, b, drill, round), SKIN * 0.6);
    for (const [net, x, y] of d.vias) for (const layer of [0, 1]) flat(net, layer, ring(x, y, d.via[0], d.via[0], d.via[1], true), SKIN * 0.6);
    root.add(this.print());
    for (const i of d.items) this.parts.add(this.part(i));
    this.parts.position.z = THICK;
    root.add(this.parts);
    this.scene.add(new THREE.HemisphereLight(0xfff4e0, 0x5a4630, 2.4));
    const key = new THREE.DirectionalLight(0xfff0d8, 3.4), back = new THREE.DirectionalLight(0xffd9a0, 1.6);
    key.position.set(40, 90, 60);
    back.position.set(-30, -80, -20);
    this.scene.add(key, back);
    this.r = Math.hypot(w, h) / 2;
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    remote(this.controls);
    this.controls.enableDamping = true;
    this.controls.addEventListener("change", () => this.request());
    this.look(false);
    this.resize = typeof ResizeObserver === "function" ? new ResizeObserver(() => this.fit()) : null;
    this.resize?.observe(host);
    this.fit();
  }

  private mat(key: string, color: number, metalness: number, roughness: number, opacity = 1): THREE.MeshStandardMaterial {
    let m = this.mats.get(key);
    if (!m) this.mats.set(key, (m = new THREE.MeshStandardMaterial({ color, metalness, roughness, transparent: opacity < 1, opacity })));
    return m;
  }
  private mesh(geo: THREE.BufferGeometry, m: THREE.Material): THREE.Mesh { return new THREE.Mesh(geo, m); }

  /** Frames and names of the parts, printed on top. */
  private print(): THREE.Object3D {
    const [w, h] = this.d.size, k = Math.min(24, 2048 / Math.max(w, h)), c = document.createElement("canvas");
    c.width = Math.round(w * k); c.height = Math.round(h * k);
    const g = c.getContext("2d");
    if (!g) return new THREE.Group();
    g.strokeStyle = g.fillStyle = "#f4e6c8";
    g.lineWidth = 0.16 * k;
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.font = `600 ${1.5 * k}px sans-serif`;
    for (const i of this.d.items) {
      const [a, b] = i.turn % 2 ? [i.body[1], i.body[0]] : [i.body[0], i.body[1]];
      g.strokeRect((i.x - a / 2) * k, (h - i.y - b / 2) * k, a * k, b * k);
      const top = Math.max(i.y + b / 2, ...i.pads.map((p) => p[1] + p[3] / 2));
      g.fillText(i.name, i.x * k, (h - Math.min(h - 1, top + 1)) * k);
    }
    const t = new THREE.CanvasTexture(c);
    t.anisotropy = 8;
    const m = this.mesh(new THREE.PlaneGeometry(w, h).translate(w / 2, h / 2, THICK + SKIN * 1.9), new THREE.MeshBasicMaterial({ map: t, transparent: true, depthWrite: false }));
    return m;
  }

  private part(i: BoardItem): THREE.Object3D {
    const g = new THREE.Group(), [l, w, h] = i.body, dark = this.mat("dark", 0x35302a, 0.1, 0.45), metal = this.mat("metal", 0xb9ab92, 0.9, 0.3), can = this.mat("can", 0x5a4222, 0.35, 0.4);
    const box = (a: number, b: number, c: number, m: THREE.Material, x = 0, y = 0, z = 0) => { const o = this.mesh(new THREE.BoxGeometry(a, b, c), m); o.position.set(x, y, z + c / 2); g.add(o); };
    const tube = (r: number, c: number, m: THREE.Material, x = 0, y = 0, z = 0) => { const o = this.mesh(new THREE.CylinderGeometry(r, r, c, 32).rotateX(Math.PI / 2), m); o.position.set(x, y, z + c / 2); g.add(o); };
    if (i.look === "can") { tube(l / 2, h, can); tube(l / 2 - 0.5, 0.15, metal, 0, 0, h); }
    else if (i.look === "coil") { box(l, w, h * 0.96, dark); tube(l * 0.36, 0.2, this.mat("wire", 0xb8641e, 0.7, 0.35), 0, 0, h * 0.96); }
    else if (i.look === "plug") {
      const n = Math.max(1, i.pads.length);
      box(l, w, h * 0.75, this.mat("plug", 0x8a4f16, 0.05, 0.5));
      box(l, w * 0.6, h * 0.25, this.mat("plug", 0x8a4f16, 0.05, 0.5), 0, 0, h * 0.75);
      for (let k = 0; k < n; k++) { const x = (k - (n - 1) / 2) * 5.08; tube(1.7, 0.3, metal, x, 0, h); box(3.2, 0.4, 0.1, dark, x, 0, h + 0.3); box(3.4, 0.2, 3, dark, x, -w / 2, 1.6); }
    } else if (i.look === "tab") { box(l, w, 9, dark, 0, 0, 3.4); box(l, 1.3, 6.4, metal, 0, w / 2 - 0.65, 12.4); for (const p of i.pads) box(0.8, 0.5, 3.4, metal, i.turn % 2 ? p[1] - i.y : p[0] - i.x); }
    else if (i.look === "led") { box(l, w, h * 0.5, this.mat("cream", 0xe8dcc0, 0.05, 0.6)); const m = this.mat("glow", 0xff5a2a, 0, 0.3, 0.85); m.emissive.setHex(0xff3a10); m.emissiveIntensity = 0.7; box(l * 0.62, w, h * 0.5, m, 0, 0, h * 0.5); }
    else if (i.look === "chip") { if (h > 3) { const o = this.mesh(new THREE.CapsuleGeometry(w / 2, l - w, 6, 24).rotateZ(Math.PI / 2), this.mat("cream", 0xe8dcc0, 0.05, 0.6)); o.position.z = h / 2; g.add(o); } else { box(l * 0.72, w * 0.98, h, dark); for (const s of [-1, 1]) box(l * 0.16, w, h * 1.02, metal, s * l * 0.42); } }
    else box(l, w, h, dark, 0, 0, 0.1);
    g.rotation.z = (i.turn * Math.PI) / 2;
    g.position.set(i.x, i.y, SKIN);
    g.name = i.name;
    return g;
  }

  /** From above, or from below. */
  look(under: boolean): void {
    const far = (this.r / Math.sin((16 * Math.PI) / 180)) * 1.02;
    this.controls.target.set(0, 0, 0);
    this.camera.position.copy(new THREE.Vector3(under ? 0.05 : 0.35, under ? -1 : 0.95, under ? 0.35 : 0.75).normalize().multiplyScalar(far));
    this.request();
  }
  show({ parts, net }: { parts: boolean; net: string | null }): void {
    this.parts.visible = parts;
    for (const c of this.copper) {
      const m = c.mesh.material as THREE.MeshStandardMaterial, on = net !== null && c.net === net;
      m.color.setHex(on ? BRIGHT : net !== null ? 0x5a4018 : GOLD);
      m.emissive.setHex(on ? 0xffa030 : 0);
      m.emissiveIntensity = on ? 0.25 : 0;
    }
    this.request();
  }

  private fit(): void {
    const w = Math.max(1, this.host.clientWidth), h = Math.max(1, this.host.clientHeight);
    this.renderer.setSize(w, h, false);
    this.renderer.domElement.style.width = this.renderer.domElement.style.height = "100%";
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
      const m = o as THREE.Mesh, a = m.material as THREE.MeshBasicMaterial | undefined;
      m.geometry?.dispose();
      a?.map?.dispose();
      a?.dispose();
    });
    this.renderer.dispose();
    this.renderer.domElement.remove();
  }
}
