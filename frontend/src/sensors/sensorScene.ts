/** Sensors in 3D (Directive #6 M4): a room with fields of view and what they cover, a camera in
 * front of its target, a beam, attitudes and calibration views. Metres, z up. */
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { remote } from "../viewer/orbit";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { net, reach, type Block, type Mount, type V3 } from "./sight";
import { power } from "../render3d/power";

const GOLD = 0xdca43c, ORANGE = 0xef792f, EMBER = 0xaf5500, LIGHT = 0xffd27a, BLACK = 0x060504, STEEL = 0x9a8f7c, DARK = 0x2c2620;
export const TINTS = [LIGHT, ORANGE, GOLD, 0xc9b48a, 0xe8a05a, 0x8a6a3a, 0xf0c27a, EMBER];
export type SceneInput =
  | { kind: "room"; area: [number, number]; top: number; height: number; grid: [number, number]; seen: number[]; need: number; boxes: Block[]; sensors: Mount[]; chosen: number }
  | { kind: "view"; distance: number; width: number; height: number; lines?: V2[][]; target: number; hot?: boolean; sharp?: [number, number | null] }
  | { kind: "beam"; distance: number; angle: number; method: string; spacing?: [number, number]; reach: number | null }
  | { kind: "attitude"; truth: number[][]; filter: number[][]; gyro: number[][] }
  | { kind: "boards"; poses: number[][]; target: V2[]; hfov: number; vfov: number }
  | { kind: "sphere"; raw: V3[]; fixed: V3[]; length: number };
type V2 = [number, number];
/** How many times larger the errors of a calibration are drawn, so that they can be seen. */
export function enlarged(d: { raw: V3[]; length: number }): number {
  const most = d.raw.reduce((m, v) => Math.max(m, Math.abs(Math.hypot(...v) / d.length - 1)), 1e-9);
  return Math.max(1, Math.min(50, Math.round(0.4 / most)));
}
export interface Eye { from: V3; to: V3 }
export interface SensorScene { seek: (share: number) => void; resize: () => void; dispose: () => void; view: (k: "iso" | "top" | "front") => void; eye: () => Eye }
const metal = (color: number, roughness = 0.36, metalness = 0.82) => new THREE.MeshStandardMaterial({ color, metalness, roughness });
const Z = new THREE.Vector3(0, 0, 1);

function add(p: THREE.Object3D, g: THREE.BufferGeometry, m: THREE.Material, shadow = true) {
  const o = new THREE.Mesh(g, m);
  o.castShadow = o.receiveShadow = shadow;
  p.add(o);
  return o;
}
const line = (p: THREE.Object3D, pts: THREE.Vector3[], color: number, opacity = 1) => {
  const o = new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({ color, transparent: opacity < 1, opacity }));
  p.add(o);
  return o;
};
/** A generic sensor head that looks along +x. */
function head(size: number, tint = GOLD) {
  const g = new THREE.Group();
  add(g, new RoundedBoxGeometry(size, size * 0.86, size * 0.8, 4, size * 0.12), metal(DARK, 0.45, 0.6)).position.x = -size * 0.5;
  add(g, new RoundedBoxGeometry(size * 0.16, size * 0.92, size * 0.86, 4, size * 0.05), metal(tint)).position.x = -size * 0.02;
  const lens = add(g, new THREE.CylinderGeometry(size * 0.27, size * 0.31, size * 0.34, 40), metal(STEEL, 0.25));
  lens.rotation.z = -Math.PI / 2; lens.position.x = size * 0.14;
  const glass = add(g, new THREE.SphereGeometry(size * 0.22, 32, 16, 0, Math.PI * 2, 0, Math.PI / 2), new THREE.MeshStandardMaterial({ color: 0x1a120a, roughness: 0.08, metalness: 0.5, emissive: EMBER, emissiveIntensity: 0.25 }));
  glass.rotation.z = -Math.PI / 2; glass.position.x = size * 0.26; glass.scale.y = 0.35;
  return g;
}
const place = (o: THREE.Object3D, m: Mount) => { o.position.set(...m.at); o.rotation.set(0, -(m.pitch_deg * Math.PI) / 180, (m.yaw_deg * Math.PI) / 180, "ZYX"); };

/** The space a sensor sees, cut off where something is in the way. */
function volume(e: Mount, room: V3 | null, blocks: Block[], tint: number, strong: boolean) {
  const g = new THREE.Group(), n = e.shape === "scan" ? 96 : 26, m = e.shape === "cone" ? 40 : 20;
  const rows = net(e, n, m).map((r) => r.map((d) => { const k = reach(e.at, d, e.far_m, room, blocks); return new THREE.Vector3(e.at[0] + d[0] * k, e.at[1] + d[1] * k, e.at[2] + d[2] * k); }));
  const pos: number[] = [], tri = (...p: THREE.Vector3[]) => p.forEach((q) => pos.push(q.x, q.y, q.z)), eye = new THREE.Vector3(...e.at);
  const rim: THREE.Vector3[] = e.shape === "cone" ? rows[n]! : [...rows.map((r) => r[0]!), ...rows[n]!.slice(1), ...rows.map((r) => r[m]!).reverse().slice(1), ...[...rows[0]!].reverse().slice(1)];
  for (let i = 1; i < rim.length; i++) tri(eye, rim[i - 1]!, rim[i]!);
  const side = new THREE.BufferGeometry();
  side.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  add(g, side, new THREE.MeshBasicMaterial({ color: tint, transparent: true, opacity: strong ? 0.13 : 0.06, side: THREE.DoubleSide, depthWrite: false }), false);
  line(g, rim, tint, strong ? 0.95 : 0.5);
  const corners = e.shape === "cone" ? [0, 10, 20, 30].map((j) => rows[n]![j]!) : e.shape === "scan" && e.h_fov_deg >= 350 ? [] : [rows[0]![0]!, rows[0]![m]!, rows[n]![0]!, rows[n]![m]!];
  for (const c of corners) line(g, [eye, c], tint, strong ? 0.9 : 0.45);
  return g;
}

export interface Touch { pick: (i: number) => void; move: (i: number, at: V3) => void }
export function createSensorScene(canvas: HTMLCanvasElement, d: SceneInput, touch?: Touch, eye?: Eye): SensorScene | null {
  let renderer: THREE.WebGLRenderer;
  try { renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true }); } catch { return null; }
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(36, 16 / 9, 0.01, 4000);
  scene.background = new THREE.Color(BLACK);
  camera.up.copy(Z);
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
  scene.environmentIntensity = 0.45;
  const box = new THREE.Box3(), heads: THREE.Group[] = [];
  const see = (...p: V3[]) => p.forEach((q) => box.expandByPoint(new THREE.Vector3(...q)));
  let seek = (_: number) => {}, floor = 0, plain = true;

  if (d.kind === "room") {
    const [lx, ly] = d.area, room: V3 = [lx, ly, d.top];
    see([0, 0, 0], [lx, ly, d.top]);
    plain = false;
    const [ny, nx] = d.grid, px = new Uint8Array(nx * ny * 4), dark = new THREE.Color(0x5a200a), ok = [new THREE.Color(0x8f6420), new THREE.Color(0xc48a2c), new THREE.Color(0xffc75a)];
    d.seen.forEach((n, i) => { const c = n < 0 ? new THREE.Color(0x181210) : n < d.need ? (n === 0 ? dark : new THREE.Color(0x74380f)) : ok[Math.min(2, n - d.need)]!; const s = c.clone().convertLinearToSRGB(); px.set([s.r * 255, s.g * 255, s.b * 255, 255], i * 4); });
    const tex = new THREE.DataTexture(px, nx, ny);
    tex.colorSpace = THREE.SRGBColorSpace; tex.needsUpdate = true; tex.magFilter = THREE.NearestFilter;
    const sheet = add(scene, new THREE.PlaneGeometry(lx, ly), new THREE.MeshBasicMaterial({ map: tex, toneMapped: false }));
    sheet.position.set(lx / 2, ly / 2, d.height + 0.002); sheet.castShadow = sheet.receiveShadow = false;
    // the room: a frame and two low see-through walls
    const c = (x: number, y: number, z: number) => new THREE.Vector3(x, y, z), k: V2[] = [[0, 0], [lx, 0], [lx, ly], [0, ly]];
    for (const z of [0, d.top]) line(scene, [...k, k[0]!].map(([x, y]) => c(x, y, z)), z ? 0x6b5227 : GOLD, z ? 0.5 : 0.9);
    for (const [x, y] of k) line(scene, [c(x, y, 0), c(x, y, d.top)], 0x6b5227, 0.6);
    for (const b of d.boxes) {
      const o = add(scene, new RoundedBoxGeometry(...b.size, 2, Math.min(0.03, Math.min(...b.size) * 0.2)), metal(0x4a3d2e, 0.6, 0.35));
      o.position.set(...b.centre); o.rotation.z = (b.yaw_deg * Math.PI) / 180;
      const edge = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(...b.size)), new THREE.LineBasicMaterial({ color: 0x9a7434 }));
      edge.position.copy(o.position); edge.rotation.copy(o.rotation); scene.add(edge);
    }
    const size = Math.min(0.32, Math.max(0.1, Math.max(lx, ly) * 0.026));
    d.sensors.forEach((s, i) => {
      const tint = TINTS[i % TINTS.length]!, g = head(size, tint);
      place(g, s); scene.add(g); heads.push(g);
      scene.add(volume(s, room, d.boxes, tint, i === d.chosen));
      line(scene, [c(s.at[0], s.at[1], 0), c(...s.at)], tint, 0.35);
    });
  } else if (d.kind === "view" || d.kind === "beam") {
    // drawn to scale with the distance as the unit, so that a millimetre and a kilometre both fit
    const D = 3, k = D / d.distance;
    floor = -1.1;
    scene.add(head(0.26));
    if (d.kind === "view") {
      const w = (d.width * k) / 2, h = (d.height * k) / 2, at = (x: number, p: number, q: number) => new THREE.Vector3(x, -p, q), f = d.sharp?.[1] ? Math.min(D * 1.5, d.sharp[1] * k) : D * 1.5;
      const frame = (x: number, color: number, o: number) => { const s = x / D; line(scene, [[-1, -1], [1, -1], [1, 1], [-1, 1], [-1, -1]].map(([p, q]) => at(x, p! * w * s, q! * h * s)), color, o); };
      frame(D, GOLD, 0.95);
      for (const [p, q] of [[-1, -1], [1, -1], [1, 1], [-1, 1]] as V2[]) line(scene, [new THREE.Vector3(0.1, 0, 0), at(D * 1.5, p * w * 1.5, q * h * 1.5)], GOLD, 0.45);
      const pos = [[-1, -1], [1, -1], [1, 1], [-1, 1], [-1, -1]].map(([p, q]) => at(D, p! * w, q! * h)), tri: number[] = [];
      for (let i = 1; i < 5; i++) for (const v of [new THREE.Vector3(), pos[i - 1]!, pos[i]!]) tri.push(v.x, v.y, v.z);
      const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(tri, 3));
      add(scene, g, new THREE.MeshBasicMaterial({ color: GOLD, transparent: true, opacity: 0.07, side: THREE.DoubleSide, depthWrite: false }), false);
      for (const l of d.lines ?? []) line(scene, l.map(([u, v]) => at(D, u * k, -v * k)), LIGHT, 0.4);
      if (d.sharp) { frame(Math.min(D * 1.5, d.sharp[0] * k), ORANGE, 0.9); if (d.sharp[1] && f < D * 1.5) frame(f, ORANGE, 0.9); }
      const s = Math.max(0.012, d.target * k), m = d.hot ? new THREE.MeshStandardMaterial({ color: ORANGE, emissive: ORANGE, emissiveIntensity: 1.1, roughness: 0.6 }) : metal(ORANGE, 0.4, 0.5);
      const o = add(scene, d.hot ? new THREE.SphereGeometry(s / 2, 32, 24) : new RoundedBoxGeometry(s, s, s, 3, s * 0.1), m);
      o.position.x = D;
      see([-0.3, -w, Math.max(floor, -h)], [D, w, h]);
      if (h > 1.05) floor = -h - 0.05;
    } else {
      const h = Math.tan((Math.min(150, d.angle) * Math.PI) / 360) * D, plate = 0.9;
      const o = add(scene, new RoundedBoxGeometry(0.06, plate * 1.6, plate * 1.6, 3, 0.02), metal(0x5a4a36, 0.55, 0.4));
      o.position.x = D + 0.03;
      const cone = add(scene, new THREE.ConeGeometry(h, D, 48, 1, true), new THREE.MeshBasicMaterial({ color: GOLD, transparent: true, opacity: 0.1, side: THREE.DoubleSide, depthWrite: false }), false);
      cone.rotation.z = Math.PI / 2; cone.position.x = D / 2;
      line(scene, [new THREE.Vector3(0.1, 0, 0), new THREE.Vector3(D, 0, 0)], LIGHT, 0.7);
      if (d.spacing) {
        const pts: THREE.Vector3[] = [], [a, b] = [Math.max(0.02, d.spacing[0] * k), Math.max(0.02, d.spacing[1] * k)];
        for (let y = -Math.floor(0.7 / a); y <= 0.7 / a; y++) for (let z = -Math.floor(0.7 / b); z <= 0.7 / b; z++) pts.push(new THREE.Vector3(D - 0.005, y * a, z * b));
        scene.add(new THREE.Points(new THREE.BufferGeometry().setFromPoints(pts), new THREE.PointsMaterial({ color: LIGHT, size: 0.03 })));
      }
      // the pulse travels out and comes back
      const ring = [0, 1, 2].map((i) => add(scene, new THREE.TorusGeometry(1, 0.012, 10, 64), new THREE.MeshBasicMaterial({ color: LIGHT, transparent: true, opacity: 0.85 - i * 0.25 }), false));
      ring.forEach((r) => { r.rotation.y = Math.PI / 2; });
      seek = (s) => ring.forEach((r, i) => { const p = Math.max(0, Math.min(1, s - i * 0.025)), x = (p < 0.5 ? p : 1 - p) * 2 * D; r.position.x = x; r.scale.setScalar(Math.max(0.02, d.angle > 5 ? (x / D) * h : 0.04)); (r.material as THREE.MeshBasicMaterial).color.set(p < 0.5 ? LIGHT : ORANGE); });
      see([-0.3, -Math.max(plate, Math.min(h, 1.6)), -1], [D, Math.max(plate, Math.min(h, 1.6)), 1]);
    }
  } else if (d.kind === "attitude") {
    const board = (m: THREE.Material, ghost: boolean) => {
      const g = new THREE.Group();
      if (!ghost) { add(g, new RoundedBoxGeometry(1.5, 1, 0.2, 4, 0.06), m); add(g, new RoundedBoxGeometry(0.34, 0.34, 0.08, 3, 0.03), metal(DARK, 0.5, 0.5)).position.z = 0.13; for (const x of [-0.62, 0.62]) for (const y of [-0.38, 0.38]) add(g, new THREE.CylinderGeometry(0.05, 0.05, 0.24, 24).rotateX(Math.PI / 2), metal(STEEL, 0.25)).position.set(x, y, 0); }
      else g.add(new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(1.5, 1, 0.2)), new THREE.LineBasicMaterial({ color: ORANGE })));
      [[1.25, 0, 0], [0, 0.95, 0], [0, 0, 0.8]].forEach((v, i) => { line(g, [new THREE.Vector3(), new THREE.Vector3(...v)], ghost ? ORANGE : [LIGHT, GOLD, STEEL][i]!, ghost ? 0.8 : 1); });
      scene.add(g);
      return g;
    };
    const real = board(metal(GOLD), false), lost = board(metal(ORANGE), true), kept = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(1.56, 1.06, 0.26)), new THREE.LineBasicMaterial({ color: LIGHT }));
    scene.add(kept);
    const set = (o: THREE.Object3D, q: number[] | undefined) => { if (q) o.quaternion.set(q[1]!, q[2]!, q[3]!, q[0]!); };
    seek = (s) => { const i = Math.min(d.truth.length - 1, Math.floor(s * d.truth.length)); set(real, d.truth[i]); set(lost, d.gyro[i]); set(kept, d.filter[i]); };
    floor = -1.3;
    see([-1.2, -1.1, -1], [1.2, 1.1, 1]);
  } else if (d.kind === "boards") {
    const w = Math.max(...d.target.map((p) => Math.abs(p[0]))) + 0.02, h = Math.max(...d.target.map((p) => Math.abs(p[1]))) + 0.02;
    // the camera looks along z in its own frame: turned to look along +x, image down is -z
    const world = new THREE.Group(); world.matrixAutoUpdate = false; world.matrix.set(0, 0, 1, 0, -1, 0, 0, 0, 0, -1, 0, 0, 0, 0, 0, 1); scene.add(world);
    let far = 0;
    d.poses.forEach((p, i) => {
      const g = new THREE.Group(), r = new THREE.Vector3(p[0], p[1], p[2]), a = r.length();
      g.position.set(p[3]!, p[4]!, p[5]!); if (a > 0) g.quaternion.setFromAxisAngle(r.divideScalar(a), a);
      far = Math.max(far, p[5]!);
      const tint = TINTS[i % TINTS.length]!;
      add(g, new THREE.PlaneGeometry(2 * w, 2 * h), new THREE.MeshStandardMaterial({ color: tint, roughness: 0.7, metalness: 0.1, transparent: true, opacity: 0.34, side: THREE.DoubleSide, depthWrite: false }), false);
      g.add(new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.PlaneGeometry(2 * w, 2 * h)), new THREE.LineBasicMaterial({ color: tint })));
      g.add(new THREE.Points(new THREE.BufferGeometry().setFromPoints(d.target.map(([x, y]) => new THREE.Vector3(x, y, 0))), new THREE.PointsMaterial({ color: LIGHT, size: w * 0.07 })));
      world.add(g);
    });
    scene.add(head(far * 0.09));
    const tw = Math.tan((d.hfov * Math.PI) / 360) * far, th = Math.tan((d.vfov * Math.PI) / 360) * far, q: V2[] = [[-1, -1], [1, -1], [1, 1], [-1, 1]];
    for (const [a, b] of q) line(scene, [new THREE.Vector3(), new THREE.Vector3(far, a * tw, b * th)], GOLD, 0.45);
    line(scene, [...q, q[0]!].map(([a, b]) => new THREE.Vector3(far, a * tw, b * th)), GOLD, 0.6);
    floor = -th - far * 0.03;
    see([0, -tw, -th], [far, tw, th]);
  } else {
    const k = 1 / d.length;
    const n = enlarged(d), off = (v: V3): V3 => { const r = Math.hypot(...v) || 1, s = Math.max(0.1, 1 + n * (r * k - 1)) / (r * k); return [v[0] * s, v[1] * s, v[2] * s]; };
    const raw = d.raw.map(off), fixed = d.fixed.map(off);
    raw.forEach((v, i) => { const w = fixed[i]; if (w) line(scene, [new THREE.Vector3(...v).multiplyScalar(k), new THREE.Vector3(...w).multiplyScalar(k)], ORANGE, 0.5); });
    for (const [set, color, size] of [[raw, ORANGE, 0.032], [fixed, LIGHT, 0.024]] as const) for (const v of set) add(scene, new THREE.SphereGeometry(size, 16, 12), new THREE.MeshBasicMaterial({ color })).position.set(v[0] * k, v[1] * k, v[2] * k);
    scene.add(new THREE.LineSegments(new THREE.WireframeGeometry(new THREE.SphereGeometry(1, 24, 16)), new THREE.LineBasicMaterial({ color: GOLD, transparent: true, opacity: 0.2 })));
    [[1.35, 0, 0], [0, 1.35, 0], [0, 0, 1.35]].forEach((v) => line(scene, [new THREE.Vector3(), new THREE.Vector3(...v)], STEEL, 0.9));
    for (const v of raw) see([v[0] * k, v[1] * k, v[2] * k]);
    see([-1, -1, -1], [1, 1, 1]);
    floor = Math.min(-1.15, box.min.z - 0.1);
  }

  const size = box.getSize(new THREE.Vector3()), mid = box.getCenter(new THREE.Vector3()), span = Math.max(size.x, size.y, size.z, 0.2);
  const ground = add(scene, new THREE.PlaneGeometry(span * 14, span * 14), new THREE.MeshStandardMaterial({ color: 0x0d0a07, roughness: 0.85, metalness: 0.15 }));
  ground.castShadow = false; ground.position.z = floor - 0.004 * span;
  const step = 10 ** Math.floor(Math.log10(span)) / (plain ? 2 : 1), n = Math.min(160, Math.ceil((span * 4) / step)), grid = new THREE.GridHelper(n * step, n, 0x5a4522, 0x241b11);
  grid.rotation.x = Math.PI / 2; grid.position.set(Math.round(mid.x / step) * step, Math.round(mid.y / step) * step, floor - 0.003 * span);
  scene.add(grid);
  scene.fog = new THREE.Fog(BLACK, span * 3, span * 7);
  const key = new THREE.DirectionalLight(0xfff1dc, 2.3), rim = new THREE.DirectionalLight(ORANGE, 0.9);
  key.position.copy(mid).add(new THREE.Vector3(span * 0.7, -span, span * 1.9)); key.target.position.copy(mid);
  rim.position.copy(mid).add(new THREE.Vector3(-span, span * 1.4, span * 0.8)); rim.target.position.copy(mid);
  key.castShadow = true; key.shadow.mapSize.set(2048, 2048); key.shadow.bias = -0.0004; key.shadow.normalBias = 0.01 * span;
  Object.assign(key.shadow.camera, { left: -span, right: span, top: span, bottom: -span, near: 0.05 * span, far: span * 6 });
  scene.add(key, key.target, rim, rim.target, new THREE.HemisphereLight(0xffe2b8, 0x120c06, 0.4));

  const controls = new OrbitControls(camera, canvas);
  remote(controls);
  controls.maxPolarAngle = Math.PI * 0.495;
  const draw = () => renderer.render(scene, camera);
  controls.addEventListener("change", draw);
  const view = (k: "iso" | "top" | "front") => {
    const dir = k === "top" ? new THREE.Vector3(0, -0.001, 1) : k === "front" ? new THREE.Vector3(0, -1, 0.1) : d.kind === "room" ? new THREE.Vector3(-0.55, -1, 1.05) : new THREE.Vector3(-0.62, -1, 0.5);
    const z = dir.normalize(), x = new THREE.Vector3().crossVectors(Z, z).normalize(), y = z.clone().cross(x), tan = Math.tan((camera.fov * Math.PI) / 360), h = size.clone().multiplyScalar(0.5);
    let far = 0;
    for (let i = 0; i < 8; i++) { const c = new THREE.Vector3(i & 1 ? h.x : -h.x, i & 2 ? h.y : -h.y, i & 4 ? h.z : -h.z); far = Math.max(far, c.dot(z) + Math.max(Math.abs(c.dot(x)) / tan / camera.aspect, Math.abs(c.dot(y)) / tan)); }
    controls.target.copy(mid);
    camera.position.copy(mid).addScaledVector(z, far * 1.08);
    controls.update();
    draw();
  };
  // sensors in the room can be moved along the plane they hang in
  const ray = new THREE.Raycaster();
  let drag: { i: number; at: V3; off: THREE.Vector3; plane: THREE.Plane } | null = null;
  const aim = (e: PointerEvent) => { const b = canvas.getBoundingClientRect(); ray.setFromCamera(new THREE.Vector2(((e.clientX - b.left) / b.width) * 2 - 1, 1 - ((e.clientY - b.top) / b.height) * 2), camera); };
  const under = () => { const hit = ray.intersectObjects(heads, true)[0]; return hit ? { i: heads.findIndex((g) => { let o: THREE.Object3D | null = hit.object; while (o && o !== g) o = o.parent; return o === g; }), p: hit.point } : null; };
  const down = (e: PointerEvent) => {
    if (!touch || d.kind !== "room" || e.button !== 0) return;
    aim(e);
    const hit = under();
    if (!hit) return;
    const at = [...d.sensors[hit.i]!.at] as V3, plane = new THREE.Plane(Z, -at[2]), p = ray.ray.intersectPlane(plane, new THREE.Vector3()) ?? hit.p;
    drag = { i: hit.i, at, plane, off: new THREE.Vector3(at[0] - p.x, at[1] - p.y, 0) };
    controls.enabled = false;
    canvas.setPointerCapture(e.pointerId);
  };
  const move = (e: PointerEvent) => {
    if (d.kind !== "room" || !touch) return;
    aim(e);
    if (!drag) { canvas.style.cursor = under() ? "grab" : ""; return; }
    const p = ray.ray.intersectPlane(drag.plane, new THREE.Vector3());
    if (!p) return;
    const fit = (v: number, top: number) => Math.round(Math.min(top, Math.max(0, v)) * 100) / 100;
    drag.at = [fit(p.x + drag.off.x, d.area[0]), fit(p.y + drag.off.y, d.area[1]), drag.at[2]];
    heads[drag.i]!.position.set(...drag.at);
    draw();
  };
  const up = () => {
    controls.enabled = true;
    if (!drag || d.kind !== "room") return;
    const { i, at } = drag, was = d.sensors[i]!.at;
    drag = null;
    if (Math.hypot(at[0] - was[0], at[1] - was[1]) > 0.005) touch?.move(i, at); else touch?.pick(i);
  };
  canvas.addEventListener("pointerdown", down, true);
  canvas.addEventListener("pointermove", move);
  canvas.addEventListener("pointerup", up);
  let placed = false;
  const resize = () => {
    const w = canvas.clientWidth || 960, h = canvas.clientHeight || 540;
    renderer.setPixelRatio(power.pixelRatio);
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    if (!placed) { placed = true; if (eye) { controls.target.set(...eye.to); camera.position.set(...eye.from); controls.update(); } else view("iso"); }
    draw();
  };
  seek(0);
  resize();
  return {
    resize, view,
    eye: () => ({ from: camera.position.toArray() as V3, to: controls.target.toArray() as V3 }),
    seek: (s) => { seek(s); draw(); },
    dispose: () => {
      controls.dispose();
      canvas.removeEventListener("pointerdown", down, true); canvas.removeEventListener("pointermove", move); canvas.removeEventListener("pointerup", up);
      scene.traverse((o) => { const m = o as THREE.Mesh; m.geometry?.dispose?.(); for (const x of [m.material ?? []].flat()) { (x as THREE.MeshStandardMaterial).map?.dispose(); (x as THREE.Material).dispose(); } });
      scene.environment?.dispose(); pmrem.dispose(); renderer.dispose();
    },
  };
}
