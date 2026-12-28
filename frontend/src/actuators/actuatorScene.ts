/**
 * Moving 3D drawings of drives and machine elements (Directive #6 M3). Teeth, diameters, ratios
 * and motion come from the calculation; housings, bolts and other surroundings are generic.
 * Drawing axes: millimetres, the main axis is z (gears) or x (shafts and screws).
 */
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { remote } from "../viewer/orbit";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { toCreasedNormals } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { beltPath, cardan, cycloidPose, flexPoint, lookup, meshAngle, planetaryPose, type Member } from "./motion";
import { power } from "../render3d/power";

const GOLD = 0xdca43c, ORANGE = 0xef792f, EMBER = 0xaf5500, LIGHT = 0xffd27a, BLACK = 0x060504, STEEL = 0x9a8f7c, DARK = 0x3a3226;
const TAU = 2 * Math.PI;
type Pt = [number, number];
type Data = Record<string, unknown>;
export interface ActuatorScene { seek: (turn: number) => void; resize: () => void; dispose: () => void }
/** What a builder returns: the pose for an input angle, and whether the view is side-on. */
interface Built { pose: (turn: number) => void; side?: boolean }

const metal = (color: number, roughness = 0.34) => new THREE.MeshStandardMaterial({ color, metalness: 0.88, roughness, side: THREE.DoubleSide });
const n = (v: unknown, d = 0) => (typeof v === "number" && Number.isFinite(v) ? v : d);

function add(p: THREE.Object3D, g: THREE.BufferGeometry, m: THREE.Material, x = 0, y = 0, z = 0) {
  const o = new THREE.Mesh(g, m);
  o.position.set(x, y, z);
  o.castShadow = o.receiveShadow = true;
  p.add(o);
  return o;
}
const group = (p: THREE.Object3D) => { const g = new THREE.Group(); p.add(g); return g; };
const poly = (pts: Pt[]) => new THREE.Shape(pts.map((p) => new THREE.Vector2(p[0], p[1])));
const hole = (r: number, x = 0, y = 0) => new THREE.Path().absarc(x, y, r, 0, TAU, true);
const circle = (r: number) => new THREE.Shape().absarc(0, 0, r, 0, TAU, false);
/** Extruded about the drawing plane, centred on z = 0. */
function plate(s: THREE.Shape, h: number, bevel = 0) {
  const g = new THREE.ExtrudeGeometry(s, { depth: h - 2 * bevel, bevelEnabled: bevel > 0, bevelSize: bevel, bevelThickness: bevel, bevelOffset: -bevel, bevelSegments: 2, curveSegments: 72 });
  g.translate(0, 0, -h / 2 + bevel);
  return g;
}
/** A round bar or tube along z. */
const bar = (r: number, h: number, inner = 0) => (inner ? plate(withHoles(circle(r), [hole(inner)]), h) : new THREE.CylinderGeometry(r, r, h, 72).rotateX(Math.PI / 2));
function withHoles(s: THREE.Shape, holes: THREE.Path[]) { s.holes.push(...holes); return s; }
function gear(p: THREE.Object3D, outline: Pt[], h: number, m: THREE.Material, bore: number, lighten = 0) {
  const s = poly(outline), g = group(p), root = Math.min(...outline.map((q) => Math.hypot(...q)));
  s.holes.push(hole(bore));
  if (lighten && root > bore * 2.6) {
    const mid = (root + bore) / 2, r = Math.min((root - bore) * 0.28, (Math.PI * mid) / lighten * 0.62);
    for (let i = 0; i < lighten; i++) s.holes.push(hole(r, mid * Math.cos((i * TAU) / lighten), mid * Math.sin((i * TAU) / lighten)));
  }
  add(g, plate(s, h, h * 0.02), m);
  return g;
}
/** A mark on the face so that slow turning is visible. */
function mark(p: THREE.Object3D, r: number, z: number, size: number, color = LIGHT) {
  return add(p, new THREE.CylinderGeometry(size, size, size * 0.5, 24).rotateX(Math.PI / 2), new THREE.MeshStandardMaterial({ color, emissive: color, emissiveIntensity: 0.5 }), r, 0, z);
}
/** Force arrow in the drawing plane, tip at (x, y). */
function arrow(p: THREE.Object3D, x: number, y: number, dx: number, dy: number, size: number, color: number, z = 0) {
  const dir = new THREE.Vector3(dx, dy, 0).normalize(), g = group(p), m = new THREE.MeshStandardMaterial({ color, emissive: color, emissiveIntensity: 0.35, roughness: 0.6 });
  add(g, new THREE.ConeGeometry(size * 0.13, size * 0.34, 24), m, 0, -size * 0.17);
  add(g, new THREE.CylinderGeometry(size * 0.045, size * 0.045, size * 0.68, 16), m, 0, -size * 0.66);
  g.position.set(x, y, z);
  g.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir);
  return g;
}
/** Deep-groove style bearing about x: inner and outer ring with rolling elements. */
function rollingBearing(p: THREE.Object3D, bore: number, x: number, roller = false, width = bore * 0.55, open = 1) {
  const g = group(p), ri = bore / 2, ball = bore * 0.17, mid = ri + ball * 1.55, ro = mid + ball * 1.55;
  g.position.x = x;
  g.rotation.y = Math.PI / 2;
  const ring = (a: number, b: number, groove: number) => {
    const pts: Pt[] = [[a, -width / 2], [b, -width / 2]], at = groove > 0 ? b : a, k = ball * 1.03;
    const arc: Pt[] = roller ? [] : Array.from({ length: 13 }, (_, i) => { const t = -0.95 + (1.9 * i) / 12; return [mid - groove * k * Math.cos(t), k * Math.sin(t)] as Pt; });
    if (at === b) pts.push(...arc, [b, width / 2], [a, width / 2]); else pts.push([b, width / 2], [a, width / 2], ...arc.reverse());
    pts.push(pts[0] ?? [a, -width / 2]);
    return toCreasedNormals(new THREE.LatheGeometry(pts.map((q) => new THREE.Vector2(q[0], q[1])), 96, 0, groove > 0 ? TAU : TAU * open), 0.5).rotateX(Math.PI / 2);
  };
  const inner = group(g), cage = group(g);
  add(inner, ring(ri, mid - ball * 0.55, 1), metal(GOLD));
  add(g, ring(mid + ball * 0.55, ro, -1), metal(STEEL));
  const count = Math.floor((TAU * mid) / (ball * 2.6));
  for (let i = 0; i < count; i++) {
    const t = (i * TAU) / count;
    add(cage, roller ? new THREE.CylinderGeometry(ball, ball, width * 0.8, 24).rotateX(Math.PI / 2) : new THREE.SphereGeometry(ball, 28, 20), metal(LIGHT, 0.16), mid * Math.cos(t), mid * Math.sin(t));
  }
  mark(inner, ri + ball * 0.5, width / 2, ball * 0.22, ORANGE);
  // pure rolling: the cage turns at (1 − d/D)/2 of the shaft
  const share = (1 - ball / mid) / 2;
  return { ro, pose: (a: number) => { inner.rotation.z = a; cage.rotation.z = a * share; } };
}
/** A screw thread as one surface: the radius follows the thread's axial section. */
function thread(length: number, lead: number, starts: number, radius: (u: number) => number) {
  const nt = 72, nx = Math.min(900, Math.ceil((length / lead) * starts * 14)), pos: number[] = [], idx: number[] = [];
  for (let i = 0; i <= nx; i++) for (let j = 0; j <= nt; j++) {
    const x = (i / nx - 0.5) * length, t = (j / nt) * TAU, u = (((x / lead - t / TAU) * starts) % 1 + 1) % 1, r = radius(u);
    pos.push(x, r * Math.cos(t), r * Math.sin(t));
    if (i < nx && j < nt) { const a = i * (nt + 1) + j, b = a + nt + 1; idx.push(a, b, a + 1, a + 1, b, b + 1); }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  g.setIndex(idx);
  g.computeVertexNormals();
  return g;
}

// ---- one builder for each calculation

function gearPair(w: THREE.Object3D, d: Data, body: Data): Built {
  const o = d.outlines as { pinion_mm: Pt[]; wheel_mm: Pt[] }, g = d.geometry as Record<string, number>, z1 = n(body.z1), z2 = n(body.z2), b = n(body.face_width_mm);
  const a = n(g.center_distance), shaft = Math.min(...o.pinion_mm.map((q) => Math.hypot(...q))) * 0.45;
  const p = gear(w, o.pinion_mm, b, metal(ORANGE), shaft), wheel = gear(w, o.wheel_mm, b, metal(GOLD), shaft * 1.6, 6);
  wheel.position.x = a;
  add(p, bar(shaft, b * 2.4), metal(STEEL, 0.25));
  add(wheel, bar(shaft * 1.6, b * 2.4), metal(STEEL, 0.25));
  mark(p, shaft * 1.55, b / 2, shaft * 0.16);
  mark(wheel, shaft * 2.1, b / 2, shaft * 0.16);
  return { pose: (t) => { p.rotation.z = t; wheel.rotation.z = meshAngle(z1, z2, t); } };
}

function planetary(w: THREE.Object3D, d: Data): Built {
  const o = d.outlines as { sun_mm: Pt[]; planet_mm: Pt[]; ring_mm: Pt[] }, teeth = d.teeth as { sun: number; planet: number; ring: number };
  const c = n(d.center_distance_mm), count = n(d.planets, 3), rp = n(d.ring_pitch_diameter_mm) / 2, m = (2 * rp) / teeth.ring, h = Math.max(6 * m, c * 0.3), ro = rp + 5 * m;
  const shaft = Math.min(...o.sun_mm.map((q) => Math.hypot(...q))) * 0.5, pin = Math.min(...o.planet_mm.map((q) => Math.hypot(...q))) * 0.42;
  const sun = gear(w, o.sun_mm, h, metal(ORANGE), shaft), ring = group(w), carrier = group(w);
  add(sun, bar(shaft, h * 2.2), metal(STEEL, 0.25), 0, 0, h * 0.5);
  mark(sun, shaft * 1.5, h / 2, shaft * 0.15);
  add(ring, plate(withHoles(circle(ro), [new THREE.Path(o.ring_mm.map((q) => new THREE.Vector2(q[0], q[1])))]), h), metal(0x6d5a3a, 0.42));
  for (let i = 0; i < 12; i++) add(ring, bar(m * 0.8, h * 1.04), metal(DARK), (rp + 3.4 * m) * Math.cos((i * TAU) / 12), (rp + 3.4 * m) * Math.sin((i * TAU) / 12));
  mark(ring, rp + 3.4 * m, h * 0.55, m * 0.9);
  add(carrier, bar(c + pin * 1.6, h * 0.22), metal(DARK, 0.45), 0, 0, -h * 0.66);
  add(carrier, bar(shaft * 1.4, h), metal(STEEL, 0.25), 0, 0, -h * 1.2);
  const planets = Array.from({ length: count }, () => {
    const g = gear(w, o.planet_mm, h * 0.96, metal(GOLD), pin);
    add(g, bar(pin, h * 1.3), metal(STEEL, 0.22), 0, 0, -h * 0.12);
    mark(g, pin * 1.5, h * 0.48, pin * 0.18);
    return g;
  });
  return { pose: (t) => {
    const p = planetaryPose(teeth, count, d.rpm as Record<Member, number>, d.input as Member, t);
    sun.rotation.z = p.sun; ring.rotation.z = p.ring; carrier.rotation.z = p.carrier;
    p.planets.forEach((q, i) => { const g = planets[i]; if (g) { g.position.set(c * Math.cos(q.at), c * Math.sin(q.at), 0); g.rotation.z = q.spin; } });
  } };
}

function cycloidal(w: THREE.Object3D, d: Data, body: Data): Built {
  const lobes = n(d.lobes), e = n(d.eccentricity_mm), rc = n(d.pin_circle_d_mm) / 2, rp = n(d.pin_d_mm) / 2, discs = n(d.discs, 1), h = Math.max(rc * 0.16, 2 * rp * 0.8), gap = h * 0.12;
  const prof = d.profile_mm as Pt[], root = Math.min(...prof.map((q) => Math.hypot(...q))), outs = n(body.output_pins, 8);
  const ro = n(body.output_circle_d_mm) / 2 || root * 0.62, bore = Math.min(root * 0.34, ro * 0.5), pin = Math.min(root * 0.09, (Math.PI * ro) / outs * 0.36, (root - ro) * 0.4), full = discs * h + (discs - 1) * gap;
  add(w, plate(withHoles(circle(rc + rp * 2.6), [hole(rc + rp * 0.35)]), full * 1.05), metal(0x6d5a3a, 0.45));
  for (let i = 0; i <= lobes; i++) add(w, bar(rp, full * 1.08), metal(LIGHT, 0.18), rc * Math.cos((i * TAU) / (lobes + 1)), rc * Math.sin((i * TAU) / (lobes + 1)));
  const out = group(w), cam = group(w);
  add(out, bar(root * 0.82, h * 0.5), metal(DARK, 0.5), 0, 0, -full * 0.5 - h * 0.45);
  for (let i = 0; i < outs; i++) add(out, bar(pin, full * 1.25), metal(STEEL, 0.2), ro * Math.cos((i * TAU) / outs), ro * Math.sin((i * TAU) / outs));
  mark(out, ro, full * 0.63, pin * 0.55, ORANGE);
  add(cam, bar(bore * 0.5, full * 2), metal(STEEL, 0.22), 0, 0, full * 0.4);
  const parts = Array.from({ length: discs }, (_, i) => {
    const s = poly(prof), z = full / 2 - h / 2 - i * (h + gap), phase = cycloidPose(lobes, e, 0, i, discs).phase;
    s.holes.push(hole(bore));
    for (let k = 0; k < outs; k++) { const a = (k * TAU) / outs + phase; s.holes.push(hole(pin + e, ro * Math.cos(a), ro * Math.sin(a))); }
    const g = group(w);
    add(g, plate(s, h, h * 0.03), metal(i % 2 ? GOLD : ORANGE));
    const ecc = add(w, bar(bore * 0.98, h * 0.96), metal(i % 2 ? STEEL : LIGHT, 0.25));
    return { g, ecc, z };
  });
  return { pose: (t) => {
    cam.rotation.z = t; out.rotation.z = -t / lobes;
    parts.forEach((p, i) => { const q = cycloidPose(lobes, e, t, i, discs); p.g.position.set(q.x, q.y, p.z); p.g.rotation.z = q.angle; p.ecc.position.set(q.x, q.y, p.z); });
  } };
}

function harmonic(w: THREE.Object3D, d: Data): Built {
  const zf = n(d.flex_teeth, 200), zc = zf + 2, r = zf / 2, h = r * 0.3, rc = zc / 2, tooth = 0.88;
  // module 1: the radial deflection is one module, as in a real two-wave drive
  const trap = (z: number, rad: number, s: 1 | -1, turn: number): Pt[] => Array.from({ length: z }, (_, i) => [-0.36, -0.14, 0.14, 0.36].map((f): Pt => { const a = turn + ((i + f) * TAU) / z, q = rad + s * (Math.abs(f) < 0.2 ? tooth : -tooth); return [q * Math.cos(a), q * Math.sin(a)]; })).flat();
  const wall = plate(withHoles(circle(rc * 1.2), [new THREE.Path(trap(zc, rc, -1, Math.PI / zc).map((q) => new THREE.Vector2(...q)))]), h);
  add(w, wall, metal(0x6d5a3a, 0.42));
  for (let i = 0; i < 16; i++) add(w, bar(r * 0.03, h * 1.05), metal(DARK), rc * 1.12 * Math.cos((i * TAU) / 16), rc * 1.12 * Math.sin((i * TAU) / 16));
  const spots = Array.from({ length: zf }, (_, i) => [-0.36, -0.14, 0.14, 0.36].map((f) => ({ psi: ((i + f) * TAU) / zf, dr: Math.abs(f) < 0.2 ? tooth : -tooth }))).flat(), ns = spots.length, thick = r * 0.045;
  const pos = new Float32Array(ns * 4 * 3), idx: number[] = [], geo = new THREE.BufferGeometry();
  for (let i = 0; i < ns; i++) for (let s = 0; s < 4; s++) { const a = i * 4 + s, b = i * 4 + ((s + 1) % 4), c = ((i + 1) % ns) * 4 + s, e = ((i + 1) % ns) * 4 + ((s + 1) % 4); idx.push(a, c, b, b, c, e); }
  geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  geo.setIndex(idx);
  const flat = metal(GOLD);
  flat.flatShading = true;
  add(w, geo, flat).frustumCulled = false;
  const cup = group(w), wave = group(w), inner = r - thick - tooth;
  add(cup, bar(inner * 0.97, r * 0.03), metal(GOLD, 0.45), 0, 0, -h * 0.8);
  add(cup, bar(r * 0.3, r * 0.12), metal(STEEL), 0, 0, -h * 0.9);
  const tick = mark(w, r - thick * 0.6, h / 2 + 0.4, r * 0.022, ORANGE);
  const oval = (k: number, w0: number) => poly(Array.from({ length: 180 }, (_, i): Pt => { const a = (i * TAU) / 180, q = k + w0 * Math.cos(2 * a); return [q * Math.cos(a), q * Math.sin(a)]; }));
  const race = r * 0.07;
  const hub = oval(inner - race * 1.5, 1);
  hub.holes.push(hole(r * 0.16), hole(r * 0.09, r * 0.45), hole(r * 0.09, -r * 0.45));
  add(wave, plate(hub, h * 0.7, r * 0.01), metal(EMBER, 0.4));
  add(wave, bar(r * 0.16, h * 1.8), metal(STEEL, 0.22), 0, 0, h * 0.4);
  const balls = Array.from({ length: 34 }, (_, i) => ({ o: add(w, new THREE.SphereGeometry(race * 0.62, 20, 14), metal(LIGHT, 0.16)), a: (i * TAU) / 34 }));
  return { pose: (t) => {
    spots.forEach((s, i) => {
      const p = flexPoint(s.psi, r, 1, t, zf), out = p.r + s.dr, c = Math.cos(p.angle), q = Math.sin(p.angle), ri = p.r - tooth - thick;
      pos.set([out * c, out * q, h * 0.46, out * c, out * q, -h * 0.46, ri * c, ri * q, -h * 0.46, ri * c, ri * q, h * 0.46], i * 12);
    });
    const at = geo.getAttribute("position");
    at.needsUpdate = true;
    const own = flexPoint(0, r, 1, t, zf);
    tick.position.set((own.r - thick * 0.6 - tooth) * Math.cos(own.angle), (own.r - thick * 0.6 - tooth) * Math.sin(own.angle), h / 2);
    cup.rotation.z = (-2 * t) / zf;
    wave.rotation.z = t;
    for (const b of balls) { const a = b.a + t / 2, q = inner - race * 0.75 + Math.cos(2 * (a - t)); b.o.position.set(q * Math.cos(a), q * Math.sin(a), h * 0.12); }
  } };
}

function screw(w: THREE.Object3D, d: Data, body: Data, ball: boolean): Built {
  const D = n(d.diameter_mm), lead = n(d.lead_mm), starts = ball ? 1 : n(body.starts, 1), pitch = lead / starts;
  const shown = Math.min(n(d.length_mm), Math.max(7 * D, 9 * lead)), travel = shown * 0.26;
  const rod = group(w), nut = group(w);
  let rb = 0, rm = D / 2;
  if (ball) {
    rb = Math.min(0.29 * lead, D * 0.16);
    rm = n(body.ball_circle_mm) / 2 || D / 2 + rb * 0.12;
    add(rod, thread(shown, lead, 1, (u) => { const x = (u - 0.5) * lead; return Math.abs(x) < rb ? Math.min(D / 2, rm - Math.sqrt(Math.max(0, (rb * 1.03) ** 2 - x * x))) : D / 2; }), metal(GOLD, 0.26));
  } else {
    const half = n(body.thread_half_angle_deg, 15), depth = pitch / 2, slope = Math.tan((half * Math.PI) / 180) * depth, crest = Math.max(0.04, 0.25 - slope / 2 / pitch), root = Math.min(0.49, 0.25 + slope / 2 / pitch);
    add(rod, thread(shown, lead, starts, (u) => { const x = Math.abs(u - 0.5); return x < crest ? D / 2 : x > root ? D / 2 - depth : D / 2 - (depth * (x - crest)) / (root - crest || 1); }), metal(GOLD, 0.26));
  }
  for (const s of [-1, 1]) {
    add(rod, new THREE.CylinderGeometry(D * 0.38, D * 0.38, D, 48).rotateZ(Math.PI / 2), metal(STEEL, 0.25), s * (shown / 2 + D * 0.5));
    const b = add(w, new THREE.BoxGeometry(D * 0.7, D * 1.9, D * 1.9), metal(DARK, 0.5), s * (shown / 2 + D * 0.75));
    b.position.y = -D * 0.08;
  }
  // the nut is cut open so that the thread and the balls are visible
  const len = Math.max(ball ? 3.4 * lead : 1.4 * D, D * 1.2), ro = D * 0.95, open = 1.75 * Math.PI, start = 0.55 * Math.PI;
  const shell = (r1: number, r2: number, l: number, x: number, m: THREE.Material) => {
    const g = new THREE.LatheGeometry([[r1, -l / 2], [r2, -l / 2], [r2, l / 2], [r1, l / 2], [r1, -l / 2]].map((q) => new THREE.Vector2(q[0], q[1])), 80, start, open * 0.8);
    add(nut, toCreasedNormals(g, 0.5).rotateZ(-Math.PI / 2), m, x);
  };
  shell(D / 2 + (ball ? rb * 0.35 : 0.02 * D), ro, len, 0, metal(ORANGE, 0.36));
  shell(D / 2 + (ball ? rb * 0.35 : 0.02 * D), ro * 1.55, D * 0.28, -len / 2, metal(ORANGE, 0.36));
  arrow(nut, -len / 2 - D * 0.2, ro * 1.25, 1, 0, D * 0.9, LIGHT);
  const per = ball ? Math.floor((Math.PI * 2 * rm) / (rb * 2.05)) : 0, count = Math.floor(per * Math.min(3, len / lead - 0.3));
  const balls = new THREE.InstancedMesh(new THREE.SphereGeometry(rb || 1, 18, 12), metal(LIGHT, 0.14), Math.max(1, count));
  balls.visible = count > 0;
  balls.frustumCulled = false;
  w.add(balls);
  const m4 = new THREE.Matrix4();
  return { side: true, pose: (t) => {
    // the nut runs to and fro; the screw's turn always follows from its position
    const s = (((t * lead) / TAU / travel) % 4 + 4) % 4, x = travel * (s < 1 ? s : s < 3 ? 2 - s : s - 4), a = (x / lead) * TAU;
    rod.rotation.x = -a;
    nut.position.x = x;
    for (let i = 0; i < count; i++) {
      const turns = (((i + (a / 2 / TAU) * per) % count) + count) % count / per;
      // on the groove: x/lead − (angle in the screw)/2π = 1/2
      const px = x + (turns - count / per / 2) * lead, th = ((px / lead - 0.5) * TAU) - a;
      m4.makeTranslation(px, rm * Math.cos(th), rm * Math.sin(th));
      balls.setMatrixAt(i, m4);
    }
    balls.instanceMatrix.needsUpdate = true;
  } };
}

function belt(w: THREE.Object3D, d: Data, body: Data): Built {
  const p = n(body.pitch_mm), z1 = n(body.z1), z2 = n(body.z2), c = n(d.center_mm), width = n(body.width_mm), r1 = n(d.d1_mm) / 2, r2 = n(d.d2_mm) / 2, deep = p * 0.22;
  const pulley = (z: number, r: number, m: THREE.Material) => {
    const pts = Array.from({ length: z }, (_, i) => [-0.32, -0.2, 0.2, 0.32].map((f): Pt => { const a = ((i + f) * TAU) / z, q = r - p * 0.1 - (Math.abs(f) < 0.25 ? 0 : deep); return [q * Math.cos(a), q * Math.sin(a)]; })).flat();
    const g = gear(w, pts, width * 1.04, m, r * 0.28, r > 4 * p ? 5 : 0);
    for (const s of [-1, 1]) add(g, plate(withHoles(circle(r + p * 0.25), [hole(r * 0.8)]), width * 0.06), m, 0, 0, s * width * 0.57);
    add(g, bar(r * 0.28, width * 2), metal(STEEL, 0.22));
    mark(g, r * 0.88, width * 0.6, r * 0.05);
    return g;
  };
  const a = pulley(z1, r1, metal(ORANGE)), b = pulley(z2, r2, metal(GOLD));
  b.position.x = c;
  const path = beltPath(r1, r2, c), band = new THREE.MeshStandardMaterial({ color: 0x2b2620, roughness: 0.75, side: THREE.DoubleSide });
  const ring = (off: number) => Array.from({ length: 400 }, (_, i): Pt => { const q = path.at((i * path.length) / 400); return [q.x + q.nx * off, q.y + q.ny * off]; });
  const outer = poly(ring(-p * 0.22));
  outer.holes.push(new THREE.Path(ring(p * 0.08).map((q) => new THREE.Vector2(...q))));
  add(w, plate(outer, width), band);
  const count = Math.max(1, Math.round(path.length / p)), teeth = new THREE.InstancedMesh(new THREE.BoxGeometry(p * 0.38, deep, width), metal(LIGHT, 0.5), count);
  teeth.frustumCulled = false;
  w.add(teeth);
  arrow(w, c * 0.62, (r1 + r2) / 2 + p * 2.4, -1, 0, Math.min(c * 0.3, r1 * 1.4), ORANGE);
  const m4 = new THREE.Matrix4(), q4 = new THREE.Quaternion(), one = new THREE.Vector3(1, 1, 1), at = new THREE.Vector3(), z = new THREE.Vector3(0, 0, 1);
  // teeth lie in the gaps of the first pulley: the belt starts on it at the angle `top`
  const top = Math.PI / 2 + Math.asin((r2 - r1) / c), first = ((((0.5 * TAU) / z1 - top) * r1) % p + p) % p;
  const into = Math.asin((r2 - r1) / c), s2 = r1 * (Math.PI - 2 * into) + Math.sqrt(c * c - (r2 - r1) ** 2);
  return { pose: (t) => {
    a.rotation.z = t;
    // the second pulley's gap meets the belt tooth where the belt runs onto it
    const lead0 = s2 - first, step = lead0 / p;
    b.rotation.z = (t * z1) / z2 + (-top - ((step - Math.floor(step)) * p) / r2) + (0.5 * TAU) / z2;
    for (let i = 0; i < count; i++) {
      const q = path.at(first + t * r1 + (i * path.length) / count);
      at.set(q.x + q.nx * p * 0.17, q.y + q.ny * p * 0.17, 0);
      q4.setFromAxisAngle(z, Math.atan2(q.ny, q.nx) + Math.PI / 2);
      teeth.setMatrixAt(i, m4.compose(at, q4, one));
    }
    teeth.instanceMatrix.needsUpdate = true;
  } };
}

function seriesElastic(w: THREE.Object3D, d: Data): Built {
  const R = 40, r = 13, arms = 6, nseg = 40, h = 9, real = (n(d.deflection_deg) * Math.PI) / 180, shown = Math.min(0.35, Math.max(real, 0.16));
  const inner = group(w), outer = group(w);
  add(inner, bar(r, h, r * 0.55), metal(ORANGE));
  add(inner, bar(r * 0.55, h * 3.2), metal(STEEL, 0.22), 0, 0, -h);
  mark(inner, r * 0.78, h / 2, 1.3);
  add(outer, bar(R * 1.16, h, R * 0.98), metal(GOLD));
  for (let i = 0; i < 12; i++) add(outer, bar(1.7, h * 1.06), metal(DARK), R * 1.07 * Math.cos((i * TAU) / 12), R * 1.07 * Math.sin((i * TAU) / 12));
  const link = new THREE.Shape([[R, -9], [R * 2.6, -5], [R * 2.6, 5], [R, 9]].map((q) => new THREE.Vector2(q[0], q[1])));
  link.holes.push(hole(3, R * 2.45));
  add(outer, plate(link, h * 0.7, 0.5), metal(GOLD));
  add(w, bar(r * 1.7, h * 2.2), metal(DARK, 0.5), 0, 0, -h * 2.6);
  add(w, bar(r * 1.35, h * 3), metal(0x6d5a3a, 0.45), 0, 0, -h * 5);
  const pos = new Float32Array(arms * (nseg + 1) * 4 * 3), idx: number[] = [], geo = new THREE.BufferGeometry();
  for (let k = 0; k < arms; k++) for (let i = 0; i < nseg; i++) for (let s = 0; s < 4; s++) { const o = (k * (nseg + 1) + i) * 4; idx.push(o + s, o + 4 + s, o + ((s + 1) % 4), o + ((s + 1) % 4), o + 4 + s, o + 4 + ((s + 1) % 4)); }
  geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  geo.setIndex(idx);
  add(w, geo, metal(LIGHT, 0.3)).frustumCulled = false;
  return { pose: (t) => {
    // a sine torque: the output holds the load, the motor side winds the spring up
    const twist = shown * Math.sin(t), half = 1.5;
    inner.rotation.z = twist;
    for (let k = 0; k < arms; k++) for (let i = 0; i <= nseg; i++) {
      const f = i / nseg, rad = r * 0.95 + (R - r * 0.95) * f, a = (k * TAU) / arms + 1.9 * f + twist * (1 - f) ** 2, b = 1.9 * rad / (R - r) + 1e-6;
      const nx = Math.cos(a + Math.atan(b) + Math.PI / 2), ny = Math.sin(a + Math.atan(b) + Math.PI / 2), x = rad * Math.cos(a), y = rad * Math.sin(a), q = half * (1.35 - 0.7 * Math.sin(Math.PI * f));
      pos.set([x + nx * q, y + ny * q, h * 0.4, x + nx * q, y + ny * q, -h * 0.4, x - nx * q, y - ny * q, -h * 0.4, x - nx * q, y - ny * q, h * 0.4], (k * (nseg + 1) + i) * 12);
    }
    geo.getAttribute("position").needsUpdate = true;
    geo.computeVertexNormals();
  } };
}

function shaft(w: THREE.Object3D, d: Data): Built {
  const seg = d.segments as Pt[], total = seg.reduce((s, q) => s + q[0], 0), most = Math.max(...seg.map((q) => q[1])), rod = group(w), bearings = d.bearings_mm as Pt, loads = d.loads as [number, number, number][], left = -total / 2;
  const prof: Pt[] = [[0, 0]];
  let x = 0;
  for (const [l, dia] of seg) { const c = Math.min(dia, l) * 0.02; prof.push([Math.max(0, dia / 2 - c), x], [dia / 2, x + c], [dia / 2, x + l - c], [Math.max(0, dia / 2 - c), x + l]); x += l; }
  prof.push([0, x]);
  const lathe = new THREE.LatheGeometry(prof.map((q) => new THREE.Vector2(q[0], q[1])), 96).rotateZ(-Math.PI / 2);
  const g = toCreasedNormals(lathe, 0.5);
  const p = d.plot as { x_mm: number[]; moment_nm: number[]; deflection_mm: number[]; diameter_mm: number[] };
  // colour: bending stress M/d³ relative to its largest value
  const s = p.moment_nm.map((m, i) => Math.abs(m) / Math.max(1e-9, (p.diameter_mm[i] ?? 1) ** 3)), top = Math.max(...s, 1e-30);
  const at = g.getAttribute("position"), col = new Float32Array(at.count * 3), lo = new THREE.Color(0x4a4032), hi = new THREE.Color(ORANGE), c = new THREE.Color();
  for (let i = 0; i < at.count; i++) c.copy(lo).lerp(hi, lookup(p.x_mm, s, Math.min(total * 0.999, Math.max(total * 0.001, at.getX(i)))) / top).toArray(col, i * 3);
  g.setAttribute("color", new THREE.BufferAttribute(col, 3));
  const m = metal(0xffffff, 0.36);
  m.vertexColors = true;
  add(rod, g, m, left);
  const end = seg[seg.length - 1]?.[1] ?? most, dot = mark(rod, 0, 0, end * 0.07);
  dot.rotation.y = Math.PI / 2;
  dot.position.set(total / 2, end * 0.3, 0);
  const turning = bearings.map((b) => { let q = 0, dia = most; for (const [l, dd] of seg) { if (b >= q && b <= q + l) dia = dd; q += l; } return rollingBearing(w, dia, left + b); });
  const force = Math.max(...loads.map((l) => Math.hypot(l[1], l[2]))), size = Math.max(most * 0.9, total * 0.12);
  for (const [lx, fy, fz] of loads) {
    const f = Math.hypot(fy, fz), len = size * (0.5 + 0.5 * (f / force)), a = arrow(w, left + lx, 0, 0, 1, len, LIGHT), dir = new THREE.Vector3(0, fy, fz).normalize();
    a.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir);
    a.position.set(left + lx, 0, 0).addScaledVector(dir, -most * 0.55);
  }
  // the bent centre line, enlarged so that its largest deflection is a fifth of the shaft's length
  const dir = loads.reduce((v, l) => v + l[1], 0) > 0 ? 1 : -1, big = Math.max(...p.deflection_mm.map(Math.abs), 1e-12), y0 = -most * 1.25;
  const inside = (v: number) => (v >= Math.min(...bearings) && v <= Math.max(...bearings) ? 1 : -1);
  const bent = p.x_mm.map((v, i) => new THREE.Vector3(left + v, y0 + ((dir * inside(v) * Math.abs(p.deflection_mm[i] ?? 0)) / big) * most * 0.45, most * 0.75));
  add(w, new THREE.TubeGeometry(new THREE.CatmullRomCurve3(bent), 160, most * 0.025, 10), new THREE.MeshBasicMaterial({ color: ORANGE }));
  add(w, new THREE.CylinderGeometry(most * 0.012, most * 0.012, total, 8).rotateZ(Math.PI / 2), new THREE.MeshBasicMaterial({ color: STEEL }), 0, y0, most * 0.75);
  return { side: true, pose: (t) => { rod.rotation.x = t; for (const b of turning) b.pose(t); } };
}

function motorModel(w: THREE.Object3D): Built {
  const R = 45, h = 42, slots = 12, poles = 14, rot = group(w), yoke: Pt[] = [];
  // twelve-slot stator: teeth with shoes pointing outwards
  for (let i = 0; i < slots; i++) for (const [f, r] of [[-0.5, 17], [-0.16, 17], [-0.16, 31], [-0.4, 32.4], [-0.4, 34], [-0.2, 34.5], [0.2, 34.5], [0.4, 34], [0.4, 32.4], [0.16, 31], [0.16, 17]] as Pt[]) { const a = ((i + f) * TAU) / slots; yoke.push([r * Math.cos(a), r * Math.sin(a)]); }
  add(w, plate(withHoles(poly(yoke), [hole(9)]), h * 0.8), metal(STEEL, 0.45));
  for (let i = 0; i < slots; i++) {
    const g = group(w);
    g.rotation.z = (i * TAU) / slots;
    // copper coil around the tooth: a rounded frame, stacked in layers
    for (let k = 0; k < 6; k++) { const s = 4.6 + (k % 2) * 0.25, zc = h * 0.4 + 2.6; add(g, new THREE.TubeGeometry(new THREE.CatmullRomCurve3([[-s, -zc], [s, -zc], [s, zc], [-s, zc]].map((q) => new THREE.Vector3(20 + k * 2, q[0], q[1])), true, "catmullrom", 0.12), 60, 1.05, 10, true), metal([ORANGE, EMBER, GOLD][i % 3] ?? ORANGE, 0.4)); }
  }
  add(rot, plate(withHoles(circle(R), [hole(R - 3.4)]), h), metal(DARK, 0.42));
  for (let i = 0; i < poles; i++) { const s = new THREE.Shape(), a = ((i + 0.08) * TAU) / poles, b = ((i + 0.92) * TAU) / poles; s.absarc(0, 0, R - 3.4, a, b, false); s.absarc(0, 0, R - 9, b, a, true); add(rot, plate(s, h * 0.86), metal(i % 2 ? LIGHT : 0x7a4a18, 0.3)); }
  add(rot, bar(5.5, h * 2.4), metal(STEEL, 0.2), 0, 0, h * 0.1);
  add(rot, plate(withHoles(circle(R), Array.from({ length: 6 }, (_, i) => hole(9.5, 25 * Math.cos((i * TAU) / 6), 25 * Math.sin((i * TAU) / 6)))), 2.6), metal(DARK, 0.42), 0, 0, -h * 0.56);
  mark(rot, R - 1.7, h / 2, 1.5);
  return { pose: (t) => { rot.rotation.z = t; } };
}

function servoAxis(w: THREE.Object3D, d: Data): Built {
  const sim = d.simulation as { log: { t_s: number[]; angle_deg: number[]; target_deg: number[] } }, L = sim.log, end = L.t_s[L.t_s.length - 1] ?? 1;
  add(w, plate(withHoles(circle(46), [hole(20)]), 10, 0.8), metal(DARK, 0.45), 0, 0, -12);
  add(w, bar(26, 34), metal(0x6d5a3a, 0.42), 0, 0, -32);
  add(w, bar(19, 46), metal(DARK, 0.4), 0, 0, -70);
  for (let i = 0; i < 36; i++) { const a = (i * TAU) / 36, big = i % 9 === 0; const k = add(w, new THREE.BoxGeometry(big ? 6 : 3, 0.7, 0.8), new THREE.MeshBasicMaterial({ color: big ? LIGHT : GOLD }), 41 * Math.cos(a), 41 * Math.sin(a), -6.8); k.rotation.z = a; }
  const arm = (m: THREE.Material, z: number, h: number) => {
    const g = group(w), s = new THREE.Shape();
    s.absarc(0, 0, 15, Math.PI / 2, 1.5 * Math.PI, false);
    s.lineTo(82, -7); s.absarc(82, 0, 7, -Math.PI / 2, Math.PI / 2, false); s.lineTo(0, 15);
    s.holes.push(hole(3, 82), hole(5, 30), hole(4, 48), hole(3, 62));
    add(g, plate(s, h, h * 0.08), m, 0, 0, z);
    return g;
  };
  const real = arm(metal(GOLD), 0, 7), want = arm(new THREE.MeshBasicMaterial({ color: ORANGE, transparent: true, opacity: 0.32, depthWrite: false }), 5.5, 1.5);
  add(real, bar(9, 5), metal(ORANGE), 0, 0, 5);
  // large moves are drawn on the same dial; more than a turn simply goes round
  return { pose: (t) => { const s = ((t / TAU) * end) % end; real.rotation.z = (lookup(L.t_s, L.angle_deg, s) * Math.PI) / 180; want.rotation.z = (lookup(L.t_s, L.target_deg, s) * Math.PI) / 180; } };
}

function element(w: THREE.Object3D, d: Data, body: Data): Built {
  const e = body.element as Record<string, unknown>;
  if (d.kind === "key") {
    const r = n(e.shaft_mm) / 2, L = n(e.length_mm), b = n(d.width_mm), h = n(d.height_mm), g = group(w), t1 = h * 0.57;
    const sh = new THREE.Shape(), a = Math.asin(b / 2 / r), y = r * Math.cos(a);
    sh.absarc(0, 0, r, Math.PI / 2 + a, Math.PI / 2 - a + TAU, false);
    sh.lineTo(b / 2, r - t1); sh.lineTo(-b / 2, r - t1); sh.lineTo(-b / 2, y);
    add(g, plate(sh, L * 1.9), metal(STEEL, 0.28));
    const hub = circle(r * 1.75), bore = new THREE.Path();
    bore.absarc(0, 0, r * 1.01, Math.PI / 2 + a, Math.PI / 2 - a + TAU, false);
    bore.lineTo(b / 2, r - t1 + h * 1.04); bore.lineTo(-b / 2, r - t1 + h * 1.04);
    hub.holes.push(bore);
    // a section of the hub is left out to show the key
    add(g, plate(hub, L * 0.62, r * 0.03), metal(GOLD), 0, 0, -L * 0.18);
    add(g, new THREE.BoxGeometry(b, h, L), metal(ORANGE), 0, r - t1 + h / 2);
    return { pose: (t) => { g.rotation.z = -t; } };
  }
  if (d.kind === "universal_joint") {
    const bend = (n(e.angle_deg) * Math.PI) / 180, a = group(w), seat = group(w), b = group(seat), cross = group(w);
    seat.rotation.z = -bend;
    const yoke = (g: THREE.Object3D, s: 1 | -1, m: THREE.Material) => {
      add(g, new THREE.CylinderGeometry(9, 9, 90, 48).rotateZ(Math.PI / 2), m, s * 73);
      add(g, new THREE.CylinderGeometry(17, 13, 10, 48).rotateZ((s * Math.PI) / 2), m, s * 27);
      for (const k of [-1, 1]) { add(g, new THREE.BoxGeometry(30, 7, 15), m, s * 9, k * 19); add(g, new THREE.CylinderGeometry(8.5, 8.5, 7.4, 40), m, 0, k * 19); }
    };
    const turned = group(b);
    turned.rotation.x = Math.PI / 2; // its pins are a quarter turn from the input's
    yoke(a, -1, metal(ORANGE)); yoke(turned, 1, metal(GOLD));
    add(cross, new THREE.CylinderGeometry(4.6, 4.6, 48, 32), metal(LIGHT, 0.2));
    add(cross, new THREE.CylinderGeometry(4.6, 4.6, 48, 32).rotateX(Math.PI / 2), metal(LIGHT, 0.2));
    add(cross, new THREE.SphereGeometry(8, 32, 20), metal(STEEL));
    const u = new THREE.Vector3(), v = new THREE.Vector3(), basis = new THREE.Matrix4();
    return { side: true, pose: (t) => {
      // input pin in the plane across x; output pin across the bent axis and square to it
      a.rotation.x = t;
      u.set(0, Math.cos(t), Math.sin(t));
      v.crossVectors(new THREE.Vector3(Math.cos(bend), -Math.sin(bend), 0), u).normalize();
      cross.quaternion.setFromRotationMatrix(basis.makeBasis(new THREE.Vector3().crossVectors(u, v), u, v));
      b.rotation.x = cardan(t, bend);
    } };
  }
  if (d.kind === "bellows") {
    const folds = n(d.folds, 5), ri = n(e.inner_mm) / 2, ro = n(e.outer_mm) / 2, stroke = n(d.stroke_available_mm, n(e.stroke_mm)), short = Math.max(2 * folds * n(e.wall_mm, 1), 1e-3), skin = new THREE.MeshStandardMaterial({ color: 0x4a3a26, roughness: 0.62, metalness: 0.15, side: THREE.DoubleSide });
    const lathe = new THREE.LatheGeometry(Array.from({ length: 2 * folds + 1 }, (_, i) => new THREE.Vector2(i % 2 ? ro : ri, i / (2 * folds))), 80);
    const b = add(w, lathe.rotateZ(-Math.PI / 2), skin), end = group(w), full = short + stroke, rod = ri * 0.55;
    add(w, new THREE.CylinderGeometry(ro * 1.05, ro * 1.05, ro * 0.18, 64).rotateZ(Math.PI / 2), metal(GOLD), -full / 2 - ro * 0.09);
    add(w, new THREE.CylinderGeometry(rod, rod, full * 1.35, 48).rotateZ(Math.PI / 2), metal(STEEL, 0.16));
    add(end, new THREE.CylinderGeometry(ro * 1.05, ro * 1.05, ro * 0.18, 64).rotateZ(Math.PI / 2), metal(ORANGE), ro * 0.09);
    b.position.x = -full / 2;
    return { side: true, pose: (t) => { const len = short + (stroke * (1 + Math.cos(t))) / 2; b.scale.x = len; end.position.x = len - full / 2; } };
  }
  if (d.kind === "cable") {
    const wrap = Math.min((n(e.wrap_deg) * Math.PI) / 180, 1.9 * Math.PI), dia = n(e.diameter_mm), R = Math.min(n(e.pulley_mm) / 2 || dia * 9, dia * 14), g = group(w), loss = n(d.efficiency, 1);
    const rim = [[R * 0.25, -dia], [R + dia * 0.6, -dia], [R - dia * 0.45, -dia * 0.35], [R - dia * 0.45, dia * 0.35], [R + dia * 0.6, dia], [R * 0.25, dia], [R * 0.25, -dia]] as Pt[];
    add(g, toCreasedNormals(new THREE.LatheGeometry(rim.map((q) => new THREE.Vector2(q[0], q[1])), 110), 0.5).rotateX(Math.PI / 2), metal(GOLD));
    add(g, bar(R * 0.25, dia * 5), metal(STEEL, 0.2));
    mark(g, R * 0.6, dia, R * 0.05);
    const pr = R + dia * 0.05, pts: THREE.Vector3[] = [], tail = R * 1.6, a0 = Math.PI / 2 + wrap / 2, a1 = Math.PI / 2 - wrap / 2;
    const on = (a: number) => new THREE.Vector3(pr * Math.cos(a), pr * Math.sin(a), 0);
    for (let i = 12; i > 0; i--) pts.push(on(a0).add(new THREE.Vector3(-Math.sin(a0), Math.cos(a0), 0).multiplyScalar((tail * i) / 12)));
    for (let i = 0; i <= 80; i++) pts.push(on(a0 + ((a1 - a0) * i) / 80));
    for (let i = 1; i <= 12; i++) pts.push(on(a1).add(new THREE.Vector3(Math.sin(a1), -Math.cos(a1), 0).multiplyScalar((tail * i) / 12)));
    const geo = new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 400, dia / 2, 14), at = geo.getAttribute("position"), col = new Float32Array(at.count * 3), lo = new THREE.Color(0x5b4a30), hi = new THREE.Color(ORANGE), c = new THREE.Color();
    // colour: remaining tension, falling along the wrap as e^(−µθ)
    for (let i = 0; i < at.count; i++) { const f = Math.floor(i / 15) / 400; c.copy(lo).lerp(hi, loss ** Math.min(1, Math.max(0, (f - 0.12) / 0.76)) * (1 + loss) - loss).toArray(col, i * 3); }
    geo.setAttribute("color", new THREE.BufferAttribute(col, 3));
    const m = metal(0xffffff, 0.4);
    m.vertexColors = true;
    add(w, geo, m);
    return { pose: (t) => { g.rotation.z = Math.sin(t) * 0.8; } };
  }
  // coupling: two hubs with jaws and an elastic star
  const a = group(w), b = group(w), jaw = (g: THREE.Object3D, s: 1 | -1, m: THREE.Material) => {
    add(g, new THREE.CylinderGeometry(24, 24, 24, 72).rotateZ(Math.PI / 2), m, s * 21);
    add(g, new THREE.CylinderGeometry(8, 8, 60, 48).rotateZ(Math.PI / 2), metal(STEEL, 0.2), s * 62);
    for (let i = 0; i < 3; i++) { const q = new THREE.Shape(), c0 = (i * TAU) / 3 + (s > 0 ? Math.PI / 3 : 0); q.absarc(0, 0, 23.6, c0 - 0.33, c0 + 0.33, false); q.absarc(0, 0, 11, c0 + 0.33, c0 - 0.33, true); add(g, plate(q, 17).rotateY(Math.PI / 2), m, s * 2); }
  };
  jaw(a, -1, metal(ORANGE)); jaw(b, 1, metal(GOLD));
  const star = new THREE.MeshStandardMaterial({ color: EMBER, roughness: 0.7 });
  for (let i = 0; i < 6; i++) { const q = new THREE.Shape(), c0 = ((i + 0.5) * TAU) / 6; q.absarc(0, 0, 23, c0 - 0.17, c0 + 0.17, false); q.absarc(0, 0, 9, c0 + 0.17, c0 - 0.17, true); add(a, plate(q, 14).rotateY(Math.PI / 2), star); }
  b.position.y = Math.min(3, n(e.parallel_mm));
  const seat = (Math.min(5, n(e.angular_deg)) * Math.PI) / 180;
  b.rotation.order = "ZYX";
  b.rotation.z = -seat;
  return { side: true, pose: (t) => { a.rotation.x = t; b.rotation.x = t; } };
}

function bearingModel(w: THREE.Object3D, body: Data): Built {
  const b = rollingBearing(w, 40, 0, body.kind === "roller", 20, 0.72), g = group(w);
  const load = Math.hypot(n(body.radial_n), n(body.axial_n)) || 1;
  add(g, new THREE.CylinderGeometry(19.8, 19.8, 70, 72).rotateZ(Math.PI / 2), metal(DARK, 0.35));
  if (n(body.radial_n)) arrow(w, 0, b.ro * 1.05, 0, -1, 12 + 16 * (n(body.radial_n) / load), ORANGE);
  if (n(body.axial_n)) arrow(w, -37, 0, 1, 0, 12 + 16 * (n(body.axial_n) / load), LIGHT);
  return { pose: (t) => { b.pose(t); g.rotation.x = t; } };
}

function build(mode: string, w: THREE.Object3D, d: Data, body: Data): Built {
  switch (mode) {
    case "gear_pair": return gearPair(w, d, body);
    case "planetary": return planetary(w, d);
    case "cycloidal": return cycloidal(w, d, body);
    case "harmonic": return harmonic(w, d);
    case "ball_screw": return screw(w, d, body, true);
    case "lead_screw": return screw(w, d, body, false);
    case "belt": return belt(w, d, body);
    case "series_elastic": return seriesElastic(w, d);
    case "shaft": return shaft(w, d);
    case "bearing": return bearingModel(w, body);
    case "servo": return servoAxis(w, d);
    case "element": return element(w, d, body);
    default: return motorModel(w);
  }
}

export function createActuatorScene(canvas: HTMLCanvasElement, mode: string, data: Data, body: Data): ActuatorScene | null {
  let renderer: THREE.WebGLRenderer;
  try {
    renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
  } catch {
    return null;
  }
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(BLACK);
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.03).texture;
  scene.environmentIntensity = 0.7;
  const w = new THREE.Group();
  const made = build(mode, w, data, body);
  made.pose(0);
  // fit: the drawing's bounding sphere becomes the unit sphere
  const box = new THREE.Box3().setFromObject(w), size = box.getSize(new THREE.Vector3()), k = 2 / size.length();
  const fit = new THREE.Group();
  w.position.copy(box.getCenter(new THREE.Vector3())).multiplyScalar(-1);
  fit.scale.setScalar(k);
  fit.add(w);
  scene.add(fit);
  const key = new THREE.DirectionalLight(0xfff1d6, 2.6), rim = new THREE.DirectionalLight(ORANGE, 1.1);
  key.position.set(1.6, 2.4, 2.8);
  rim.position.set(-2, 0.8, -1.4);
  key.castShadow = true;
  key.shadow.mapSize.set(2048, 2048);
  key.shadow.normalBias = 0.006;
  Object.assign(key.shadow.camera, { left: -1.1, right: 1.1, top: 1.1, bottom: -1.1, near: 0.5, far: 8 });
  scene.add(key, rim);
  const floor = new THREE.Mesh(new THREE.CircleGeometry(4, 96), new THREE.MeshStandardMaterial({ color: 0x14100a, roughness: 0.95 }));
  floor.rotation.x = -Math.PI / 2;
  floor.position.y = (-size.y * k) / 2 - 0.12;
  floor.receiveShadow = true;
  const grid = new THREE.GridHelper(6, 48, 0x4a3518, 0x2a1f10);
  grid.position.y = floor.position.y + 0.002;
  scene.add(floor, grid);

  const camera = new THREE.PerspectiveCamera(32, 16 / 9, 0.02, 60), controls = new OrbitControls(camera, canvas);
  remote(controls);
  controls.minDistance = 0.6;
  controls.maxDistance = 9;
  const view = made.side ? new THREE.Vector3(0.42, 0.34, 1) : new THREE.Vector3(0.5, 0.32, 1), half = size.clone().multiplyScalar(k / 2);
  const draw = () => renderer.render(scene, camera);
  controls.addEventListener("change", draw);
  let placed = false;
  const resize = () => {
    const cw = canvas.clientWidth || 960, ch = canvas.clientHeight || 540;
    renderer.setPixelRatio(power.pixelRatio);
    renderer.setSize(cw, ch, false);
    camera.aspect = cw / ch;
    camera.updateProjectionMatrix();
    if (!placed) {
      placed = true;
      // nearest distance at which every corner of the drawing's box stays inside the view, centred
      const tan = Math.tan((camera.fov * Math.PI) / 360), z = view.clone().normalize(), x = new THREE.Vector3(0, 1, 0).cross(z).normalize(), y = z.clone().cross(x);
      const corners = Array.from({ length: 8 }, (_, i) => new THREE.Vector3(i & 1 ? half.x : -half.x, i & 2 ? half.y : -half.y, i & 4 ? half.z : -half.z)).map((c) => [c.dot(x), c.dot(y), c.dot(z)] as const);
      camera.position.copy(z).multiplyScalar(1.1 * Math.max(...corners.map(([u, v, d]) => d + Math.max(Math.abs(u) / tan / camera.aspect, Math.abs(v) / tan))));
      controls.update();
    }
    draw();
  };
  resize();
  return {
    resize,
    seek: (turn) => { made.pose(turn); draw(); },
    dispose: () => {
      controls.dispose();
      scene.traverse((o) => {
        const m = o as THREE.Mesh;
        m.geometry?.dispose?.();
        for (const x of [m.material ?? []].flat()) (x as THREE.Material).dispose();
      });
      scene.environment?.dispose();
      pmrem.dispose();
      renderer.dispose();
    },
  };
}
