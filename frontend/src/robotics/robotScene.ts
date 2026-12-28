/** Robots, parts and tables in 3D (Directive #6 M2). Positions and motion come from the
 * calculation; housings are drawn around the links that the clearance check uses. Metres, z up. */
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { remote } from "../viewer/orbit";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { frames, partPose, sample, type BoxSpec, type CellMove, type PartSpec, type RobotModel, type V3 } from "./pose";
import { power } from "../render3d/power";

const GOLD = 0xdca43c, ORANGE = 0xef792f, EMBER = 0xaf5500, LIGHT = 0xffd27a, BLACK = 0x060504, STEEL = 0x9a8f7c, DARK = 0x2c2620;
const PARTS = [ORANGE, LIGHT, 0xc9b48a, EMBER, GOLD, 0x8a6a3a];
export interface SceneRobot { model: RobotModel; q: number[][]; ts: number | number[]; name?: string }
export interface SceneInput {
  robots: SceneRobot[]; boxes?: BoxSpec[]; solid?: boolean; parts?: PartSpec[]; moves?: CellMove[];
  path?: V3[]; cloud?: V3[]; section?: [height: number, inner: number, outer: number][]; targets?: V3[];
}
export interface RobotScene {
  seek: (time: number) => void; pose: (q: number[]) => void; resize: () => void; dispose: () => void; view: (k: "iso" | "top" | "front") => void;
  /** where the viewer stands, to carry over into the next scene */
  eye: () => Eye;
}
type Sixteen = Parameters<THREE.Matrix4["set"]>;
export interface Eye { from: V3; to: V3 }
const metal = (color: number, roughness = 0.36, metalness = 0.82) => new THREE.MeshStandardMaterial({ color, metalness, roughness });
const Y = new THREE.Vector3(0, 1, 0), Z = new THREE.Vector3(0, 0, 1);

function add(p: THREE.Object3D, g: THREE.BufferGeometry, m: THREE.Material) {
  const o = new THREE.Mesh(g, m);
  o.castShadow = o.receiveShadow = true;
  p.add(o);
  return o;
}
/** A bar between two points: a tapered tube, or a square beam for sliding axes. */
function link(p: THREE.Object3D, a: THREE.Vector3, b: THREE.Vector3, r0: number, r1: number, m: THREE.Material, square = false) {
  const d = b.clone().sub(a), len = d.length();
  if (len < 1e-6) return;
  const g = square ? new RoundedBoxGeometry(r0 * 1.7, len, r0 * 1.7, 3, r0 * 0.2) : new THREE.CylinderGeometry(r1, r0, len, 40);
  const o = add(p, g, m);
  o.position.copy(a).addScaledVector(d, 0.5);
  o.quaternion.setFromUnitVectors(Y, d.normalize());
}
function drum(p: THREE.Object3D, at: THREE.Vector3, axis: THREE.Vector3, r: number, h: number, m: THREE.Material) {
  const pts = [[0, -h / 2], [r * 0.9, -h / 2], [r, -h / 2 + r * 0.1], [r, h / 2 - r * 0.1], [r * 0.9, h / 2], [0, h / 2]].map(([x, y]) => new THREE.Vector2(x, y));
  const o = add(p, new THREE.LatheGeometry(pts, 48), m);
  o.position.copy(at);
  o.quaternion.setFromUnitVectors(Y, axis);
  return o;
}

interface Drawn { model: RobotModel; joints: THREE.Group[]; fingers: [THREE.Mesh, THREE.Mesh]; tool: THREE.Group; size: number; booms: { i: number; o: THREE.Mesh }[] }

function drawRobot(scene: THREE.Object3D, model: RobotModel): Drawn {
  const shell = metal(GOLD), dark = metal(DARK, 0.5, 0.6), steel = metal(STEEL, 0.25), accent = metal(ORANGE, 0.4, 0.5);
  const joints = model.joints.map(() => { const g = new THREE.Group(); g.matrixAutoUpdate = false; scene.add(g); return g; });
  const start = frames(model, model.home), booms: Drawn["booms"] = [];
  const base = new THREE.Vector3().setFromMatrixPosition(start.joints[0]!);
  model.joints.forEach((j, i) => {
    const g = joints[i]!, body = j.body.map((v) => new THREE.Vector3(...v)), r = j.radius, slide = j.kind === "prismatic";
    for (let k = 1; k < body.length; k++) {
      const last = i === model.joints.length - 1;
      link(g, body[k - 1]!, body[k]!, last ? r * 0.8 : r * 0.82, last ? r * 0.62 : r * 0.7, last ? steel : i % 2 || slide ? dark : shell, slide && r > 0.04);
      if (k < body.length - 1) add(g, new THREE.SphereGeometry(r * 0.82, 32, 20), i % 2 ? dark : shell).position.copy(body[k]!);
    }
    if (j.telescopic) {
      const g = new THREE.CylinderGeometry(r * 0.62, r * 0.62, 1, 40);
      booms.push({ i, o: add(joints[i]!, g.translate(0, -0.5, 0), steel) });
      booms.at(-1)!.o.quaternion.setFromUnitVectors(Y, new THREE.Vector3(...j.axis).normalize());
    }
    if (slide) return;
    // the motor drum sits on the joint axis; the first one is the turning column
    const at = body[0] ?? new THREE.Vector3(), axis = new THREE.Vector3(...j.axis).normalize();
    if (r < 0.02) { drum(g, at, axis, r * 1.25, r * 1.6, accent); return; }
    drum(g, at, axis, r * 1.12, r * 2.3, i === 0 ? dark : shell);
    for (const s of [-1, 1]) drum(g, at.clone().addScaledVector(axis, s * r * 1.17), axis, r * 0.72, r * 0.16, accent);
  });
  // a foot for floor-standing arms, a portal frame for overhead ones
  const first = model.joints[0]!, floor = new THREE.Group();
  scene.add(floor);
  if (first.kind === "prismatic") {
    const a = new THREE.Vector3().setFromMatrixPosition(start.joints[0]!.clone().multiply(new THREE.Matrix4().makeTranslation(new THREE.Vector3(...first.axis).multiplyScalar(-(model.home[0] ?? 0)))));
    const len = first.upper - first.lower, span = new THREE.Vector3(...(first.body.at(-1) ?? [0, 1, 0])), dir = new THREE.Vector3(...first.axis).transformDirection(start.joints[0]!);
    for (const side of [0, 1]) {
      const p = a.clone().addScaledVector(span, side), up = first.radius * 1.6;
      p.z -= up;
      link(floor, p.clone().addScaledVector(dir, -0.08), p.clone().addScaledVector(dir, len + 0.08), first.radius * 0.8, 0, dark, true);
      for (const e of [0, len]) { const foot = p.clone().addScaledVector(dir, e); link(floor, new THREE.Vector3(foot.x, foot.y, 0), foot, first.radius * 0.9, 0, metal(0x6d5a3a, 0.5), true); }
    }
  } else {
    const r = first.radius, foot = drum(floor, base.clone().add(new THREE.Vector3(0, 0, r * 0.12)), Z, r * 2, r * 0.36, dark);
    foot.receiveShadow = true;
    for (let k = 0; k < 6; k++) drum(floor, base.clone().add(new THREE.Vector3(r * 1.65 * Math.cos((k * Math.PI) / 3), r * 1.65 * Math.sin((k * Math.PI) / 3), r * 0.34)), Z, r * 0.14, r * 0.12, steel);
  }
  // two-finger gripper drawn behind the tool point
  const tool = new THREE.Group(), tip = model.joints.at(-1)!, w = Math.min(0.03, Math.max(0.012, tip.radius * 1.1));
  tool.matrixAutoUpdate = false;
  scene.add(tool);
  // some textbook robots have their tool point inside the wrist: nothing to hold with
  tool.visible = new THREE.Vector3().setFromMatrixPosition(start.tool).distanceTo(new THREE.Vector3().setFromMatrixPosition(start.joints.at(-1)!)) > tip.radius * 1.5;
  const palm = add(tool, new RoundedBoxGeometry(w * 3.6, w * 1.5, w * 0.9, 3, w * 0.15), dark);
  palm.position.z = -w * 2.4;
  const finger = () => { const f = add(tool, new RoundedBoxGeometry(w * 0.4, w * 0.9, w * 2.6, 2, w * 0.1), steel); f.position.z = -w * 0.9; return f; };
  return { model, joints, fingers: [finger(), finger()], tool, size: w, booms };
}

function setPose(r: Drawn, q: number[], grip: number) {
  const f = frames(r.model, q);
  f.joints.forEach((m, i) => { r.joints[i]!.matrix.copy(m); });
  for (const { i, o } of r.booms) o.scale.y = Math.abs(q[i] ?? 0) > 1e-4 ? q[i]! : 1e-4;
  r.tool.matrix.copy(f.tool);
  r.fingers[0].position.x = -grip;
  r.fingers[1].position.x = grip;
  return f.tool;
}

/** ``onMove``: a part was dragged to a new place, either its start or (once placed) its goal. */
export function createRobotScene(canvas: HTMLCanvasElement, d: SceneInput, onMove?: (part: string, end: "start" | "goal", at: V3) => void, eye?: Eye): RobotScene | null {
  let renderer: THREE.WebGLRenderer;
  try { renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true }); } catch { return null; }
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(36, 16 / 9, 0.02, 80);
  scene.background = new THREE.Color(BLACK);
  camera.up.copy(Z);
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
  scene.environmentIntensity = 0.42;
  const robots = d.robots.map((r) => drawRobot(scene, r.model));
  const box = new THREE.Box3();
  // the room: everything that can be seen, from the recorded motion
  d.robots.forEach((r) => {
    box.expandByPoint(new THREE.Vector3().setFromMatrixPosition(frames(r.model, r.model.home).joints[0]!).setZ(0));
    for (let k = 0; k < r.q.length; k += Math.max(1, Math.floor(r.q.length / 40))) {
      const f = frames(r.model, r.q[k]!);
      [...f.joints, f.tool].forEach((m) => box.expandByPoint(new THREE.Vector3().setFromMatrixPosition(m)));
    }
  });
  // one posture: leave room for the others
  if (d.robots.length === 1 && d.robots[0]!.q.length === 1 && !d.cloud) {
    const at = frames(d.robots[0]!.model, d.robots[0]!.q[0]!), pts = [...at.joints, at.tool].map((m) => new THREE.Vector3().setFromMatrixPosition(m));
    const reach = 0.5 * pts.slice(1).reduce((n, p, i) => n + p.distanceTo(pts[i]!), 0), o = pts[0]!;
    box.expandByPoint(new THREE.Vector3(o.x - reach, o.y - reach, 0)).expandByPoint(new THREE.Vector3(o.x + reach, o.y + reach, o.z + reach * 1.2));
  }
  for (const b of d.boxes ?? []) {
    const m = d.solid ? metal(0x3a3128, 0.62, 0.35) : new THREE.MeshStandardMaterial({ color: EMBER, transparent: true, opacity: 0.42, roughness: 0.6, metalness: 0.1 });
    const o = add(scene, new RoundedBoxGeometry(...b.size, 2, Math.min(0.012, Math.min(...b.size) * 0.2)), m);
    o.position.set(...b.centre);
    o.rotation.z = (b.yaw_deg * Math.PI) / 180;
    const edge = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(...b.size)), new THREE.LineBasicMaterial({ color: d.solid ? 0x7a5c2c : ORANGE }));
    edge.position.copy(o.position); edge.rotation.copy(o.rotation);
    scene.add(edge);
    box.expandByObject(o);
  }
  const parts = (d.parts ?? []).map((p, i) => {
    const color = PARTS[i % PARTS.length]!, m = metal(color, 0.42, 0.55);
    const g = p.shape === "cylinder" ? new THREE.CylinderGeometry(p.size[0] / 2, p.size[0] / 2, p.size[2], 40).rotateX(Math.PI / 2) : new RoundedBoxGeometry(...p.size, 2, Math.min(0.006, Math.min(...p.size) * 0.2));
    const o = add(scene, g, m);
    o.matrixAutoUpdate = false;
    // where it belongs, as an outline
    const ghost = new THREE.LineSegments(new THREE.EdgesGeometry(g, 40), new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.45 }));
    ghost.position.set(p.goal[0], p.goal[1], p.goal[2] + p.size[2] / 2);
    ghost.rotation.z = (p.goal_yaw_deg * Math.PI) / 180;
    scene.add(ghost);
    box.expandByPoint(new THREE.Vector3(...p.start)); box.expandByPoint(new THREE.Vector3(...p.goal));
    return o;
  });
  const line = (pts: V3[], color: number, opacity: number) => {
    const l = new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts.map((p) => new THREE.Vector3(...p))), new THREE.LineBasicMaterial({ color, transparent: true, opacity }));
    scene.add(l);
    return l;
  };
  if (d.path) line(d.path, LIGHT, 0.95);
  for (const p of d.targets ?? []) { const o = add(scene, new THREE.SphereGeometry(0.012, 24, 16), new THREE.MeshBasicMaterial({ color: LIGHT })); o.position.set(...p); o.castShadow = false; }
  if (d.cloud?.length) {
    const pos = new Float32Array(d.cloud.flat()), col = new Float32Array(pos.length), far = Math.max(...d.cloud.map((p) => Math.hypot(...p))), lo = new THREE.Color(EMBER), hi = new THREE.Color(LIGHT), c = new THREE.Color();
    d.cloud.forEach((p, i) => { c.copy(lo).lerp(hi, Math.hypot(...p) / far).toArray(col, i * 3); box.expandByPoint(new THREE.Vector3(...p)); });
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    g.setAttribute("color", new THREE.BufferAttribute(col, 3));
    scene.add(new THREE.Points(g, new THREE.PointsMaterial({ size: far * 0.009, vertexColors: true, transparent: true, opacity: 0.6, depthWrite: false })));
  }
  if (d.section?.length && d.section.length > 1) {
    // a cut through the first joint's axis: what the arm reaches on one side of it
    const model = d.robots[0]!.model, j = model.joints[0]!, m = new THREE.Matrix4().set(...(model.base.flat() as Sixteen)).multiply(new THREE.Matrix4().set(...(j.pre.flat() as Sixteen)));
    const up = new THREE.Vector3(...(j.axis as V3)).normalize(), out = new THREE.Vector3().crossVectors(up, Math.abs(up.y) > 0.9 ? new THREE.Vector3(1, 0, 0) : Y).normalize();
    const at = (h: number, r: number) => up.clone().multiplyScalar(h).addScaledVector(out, r).applyMatrix4(m), pos: number[] = [];
    const s = d.section, tri = (...p: THREE.Vector3[]) => p.forEach((q) => pos.push(q.x, q.y, q.z));
    for (let i = 1; i < s.length; i++) { const [h0, a0, b0] = s[i - 1]!, [h1, a1, b1] = s[i]!; tri(at(h0, a0), at(h0, b0), at(h1, b1), at(h0, a0), at(h1, b1), at(h1, a1)); }
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    scene.add(new THREE.Mesh(g, new THREE.MeshBasicMaterial({ color: GOLD, transparent: true, opacity: 0.3, side: THREE.DoubleSide, depthWrite: false })));
    const rim = [...s.map(([h, , b]) => at(h, b)), ...[...s].reverse().map(([h, a]) => at(h, a))];
    line([...rim, rim[0]!].map((p) => p.toArray() as V3), LIGHT, 1);
  }
  // trails of the tools in a cell
  if (!d.path && d.robots.length > 1) d.robots.forEach((r) => {
    const pts: V3[] = [];
    for (let k = 0; k < r.q.length; k += 2) { const e = frames(r.model, r.q[k]!).tool.elements; pts.push([e[12]!, e[13]!, e[14]!]); }
    line(pts, GOLD, 0.28);
  });
  const size = box.getSize(new THREE.Vector3()), mid = box.getCenter(new THREE.Vector3()), reach = Math.max(size.x, size.y, size.z, 0.4);
  const ground = add(scene, new THREE.PlaneGeometry(reach * 14, reach * 14), new THREE.MeshStandardMaterial({ color: 0x0d0a07, roughness: 0.85, metalness: 0.15 }));
  ground.castShadow = false;
  const under = Math.min(0, box.min.z) - 0.002;
  ground.position.z = under;
  const step = reach > 6 ? 1 : reach > 1.4 ? 0.25 : 0.1, n = Math.ceil((reach * 3) / step) * 2, grid = new THREE.GridHelper(n * step, n, 0x6b5227, 0x2a2013);
  grid.rotation.x = Math.PI / 2;
  grid.position.set(Math.round(mid.x / step) * step, Math.round(mid.y / step) * step, under + 0.001);
  scene.add(grid);
  scene.fog = new THREE.Fog(BLACK, reach * 3.2, reach * 7);
  const key = new THREE.DirectionalLight(0xfff1dc, 2.4), rim = new THREE.DirectionalLight(ORANGE, 0.9);
  key.position.copy(mid).add(new THREE.Vector3(reach * 0.8, -reach * 1.1, reach * 2));
  key.target.position.copy(mid);
  rim.position.copy(mid).add(new THREE.Vector3(-reach, reach * 1.5, reach * 0.8));
  rim.target.position.copy(mid);
  key.castShadow = true;
  key.shadow.mapSize.set(2048, 2048);
  key.shadow.bias = -0.0004; key.shadow.normalBias = 0.01;
  Object.assign(key.shadow.camera, { left: -reach, right: reach, top: reach, bottom: -reach, near: 0.05, far: reach * 6 });
  scene.add(key, key.target, rim, rim.target, new THREE.HemisphereLight(0xffe2b8, 0x120c06, 0.35));

  const controls = new OrbitControls(camera, canvas);
  remote(controls);
  controls.maxPolarAngle = Math.PI * 0.495;
  const draw = () => renderer.render(scene, camera);
  controls.addEventListener("change", draw);
  const view = (k: "iso" | "top" | "front") => {
    const dir = k === "top" ? new THREE.Vector3(0, -0.001, 1) : k === "front" ? new THREE.Vector3(0, -1, 0.12) : new THREE.Vector3(0.62, -1, 0.72);
    const z = dir.normalize(), x = new THREE.Vector3().crossVectors(Z, z).normalize(), y = z.clone().cross(x), tan = Math.tan((camera.fov * Math.PI) / 360), h = size.clone().multiplyScalar(0.5).addScalar(0.04);
    let far = 0;
    for (let i = 0; i < 8; i++) { const c = new THREE.Vector3(i & 1 ? h.x : -h.x, i & 2 ? h.y : -h.y, i & 4 ? h.z : -h.z); far = Math.max(far, c.dot(z) + Math.max(Math.abs(c.dot(x)) / tan / camera.aspect, Math.abs(c.dot(y)) / tan)); }
    controls.target.copy(mid);
    camera.position.copy(mid).addScaledVector(z, far * 1.06);
    controls.update();
    draw();
  };
  const taken = (d.moves ?? []).map((m) => { const r = d.robots.find((x) => x.name === m.robot)!; return frames(r.model, sample(r.q, r.ts, m.taken_s)).tool; });
  const pose = (qs: number[][], time: number) => {
    const tools = robots.map((r, i) => {
      const name = d.robots[i]!.name, held = d.moves?.find((m) => m.robot === name && time >= m.taken_s - 0.15 && time <= m.placed_s + 0.02);
      const p = held && d.parts?.find((x) => x.name === held.part);
      return setPose(r, qs[i] ?? r.model.home, p ? Math.min(p.size[0], p.size[1], r.size * 3) / 2 + r.size * 0.2 : r.size * 1.5);
    });
    d.parts?.forEach((p, i) => {
      const k = d.moves?.findIndex((m) => m.part === p.name) ?? -1, o = parts[i]!;
      if (k < 0) { o.matrix.makeTranslation(p.start[0], p.start[1], p.start[2] + p.size[2] / 2); return; }
      const m = d.moves![k]!;
      o.matrix.copy(partPose(p, m, time, tools[d.robots.findIndex((r) => r.name === m.robot)]!, taken[k]!));
    });
    draw();
  };
  // drag a part along the plane it lies on
  let now = 0, drag: { i: number; end: "start" | "goal"; off: THREE.Vector3; plane: THREE.Plane; at: V3 } | null = null;
  const ray = new THREE.Raycaster();
  const aim = (e: PointerEvent) => { const b = canvas.getBoundingClientRect(); ray.setFromCamera(new THREE.Vector2(((e.clientX - b.left) / b.width) * 2 - 1, 1 - ((e.clientY - b.top) / b.height) * 2), camera); };
  const lies = (i: number): "start" | "goal" | null => { const p = d.parts![i]!, m = d.moves?.find((x) => x.part === p.name); return !m || now <= m.taken_s ? "start" : now >= m.placed_s ? "goal" : null; };
  const down = (e: PointerEvent) => {
    if (!onMove || e.button !== 0) return;
    aim(e);
    const hit = ray.intersectObjects(parts, false)[0], i = hit ? parts.indexOf(hit.object as (typeof parts)[number]) : -1, end = i < 0 ? null : lies(i);
    if (!hit || !end) return;
    const at = [...d.parts![i]![end]] as V3;
    drag = { i, end, at, plane: new THREE.Plane(Z, -hit.point.z), off: new THREE.Vector3(at[0] - hit.point.x, at[1] - hit.point.y, 0) };
    controls.enabled = false;
    canvas.setPointerCapture(e.pointerId);
  };
  const move = (e: PointerEvent) => {
    aim(e);
    if (!drag) { if (onMove) { const hit = ray.intersectObjects(parts, false)[0]; canvas.style.cursor = hit && lies(parts.indexOf(hit.object as (typeof parts)[number])) ? "grab" : ""; } return; }
    const p = ray.ray.intersectPlane(drag.plane, new THREE.Vector3());
    if (!p) return;
    const o = parts[drag.i]!, x = Math.round((p.x + drag.off.x) * 200) / 200, y = Math.round((p.y + drag.off.y) * 200) / 200;
    o.matrix.elements[12] = x; o.matrix.elements[13] = y;
    drag.at = [x, y, drag.at[2]];
    draw();
  };
  const up = () => {
    controls.enabled = true;
    if (!drag) return;
    const { i, end, at } = drag, p = d.parts![i]!;
    drag = null;
    if (Math.hypot(at[0] - p[end][0], at[1] - p[end][1]) > 1e-4) onMove?.(p.name, end, at);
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
  resize();
  pose(d.robots.map((r) => sample(r.q, r.ts, 0)), 0);
  return {
    resize, view,
    eye: () => ({ from: camera.position.toArray() as V3, to: controls.target.toArray() as V3 }),
    seek: (time) => { now = time; if (!drag) pose(d.robots.map((r) => sample(r.q, r.ts, time)), time); },
    pose: (q) => pose([q], 0),
    dispose: () => {
      controls.dispose();
      canvas.removeEventListener("pointerdown", down, true); canvas.removeEventListener("pointermove", move); canvas.removeEventListener("pointerup", up);
      scene.traverse((o) => { const m = o as THREE.Mesh; m.geometry?.dispose?.(); for (const x of [m.material ?? []].flat()) (x as THREE.Material).dispose(); });
      scene.environment?.dispose(); pmrem.dispose(); renderer.dispose();
    },
  };
}
