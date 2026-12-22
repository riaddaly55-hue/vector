/**
 * Cinematic concept scenes for the fiction-to-feasibility analyzer (Directive #6 M9).
 *
 * A three.js PBR scene per principle category: an image-based environment, ACES tone mapping,
 * soft shadows, fog, emissive parts with bloom, and a slow camera move. Sizes and counts named in
 * the analysis (`render` in its result) set the scene: device volume and field; fan count, fan
 * diameter and energy-store mass; panel area, thickness, impact energy and healing time; fibre
 * diameter, pad area and load; image width, viewing angle and medium. Everything else is artistic,
 * and the geometry is generic and original.
 * The workspace always lays the watermark over the canvas: this is an illustration, never a
 * validated engineering model. Brand palette only (gold, orange, ember on black).
 */
import * as THREE from "three";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import { rng, seedOf, type RenderSpec } from "./conceptRender";

const GOLD = 0xdca43c;
const ORANGE = 0xef792f;
const EMBER = 0xaf5500;
const LIGHT = 0xffd27a;

const metal = (color: number, rough = 0.28) => new THREE.MeshStandardMaterial({ color, metalness: 1, roughness: rough });
const dark = (rough = 0.45) => new THREE.MeshStandardMaterial({ color: 0x1a1612, metalness: 0.85, roughness: rough });
const glow = (color: number, strength = 3) => new THREE.MeshStandardMaterial({ color: 0x000000, emissive: color, emissiveIntensity: strength });
const additive = (color: number, opacity: number) =>
  new THREE.MeshBasicMaterial({ color, transparent: true, opacity, blending: THREE.AdditiveBlending, depthWrite: false, side: THREE.DoubleSide });

interface Built { root: THREE.Group; animate: (t: number) => void; camera: [number, number, number]; target: [number, number, number] }

function sparks(n: number, rand: () => number, spread: [number, number, number], color: number, size = 0.025): THREE.Points {
  const pos = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) {
    pos[3 * i] = (rand() - 0.5) * spread[0];
    pos[3 * i + 1] = rand() * spread[1];
    pos[3 * i + 2] = (rand() - 0.5) * spread[2];
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  return new THREE.Points(g, new THREE.PointsMaterial({ color, size, transparent: true, opacity: 0.85, blending: THREE.AdditiveBlending, depthWrite: false }));
}

function powerSource(s: RenderSpec, rand: () => number): Built {
  const root = new THREE.Group();
  const k = 0.3 + 0.7 * num(s.intensity, 0, 1, 0.8);
  const size = Math.min(2.2, Math.max(0.5, Math.cbrt(num(s.volume_l, 1e-3, 1e4, 0.5) / 0.5)));
  const coilR = 0.014 + 0.004 * Math.log2(1 + num(s.field_T, 0, 1000, 10));
  const base = new THREE.Mesh(new THREE.CylinderGeometry(0.62, 0.7, 0.14, 64), dark(0.35));
  base.position.y = 0.07;
  root.add(base);
  const housing = new THREE.Mesh(new THREE.TorusGeometry(0.46, 0.1, 32, 96), metal(GOLD, 0.22));
  housing.rotation.x = Math.PI / 2;
  housing.position.y = 0.42;
  root.add(housing);
  // poloidal field coils around the plasma ring
  const coils = new THREE.Group();
  for (let i = 0; i < 12; i++) {
    const c = new THREE.Mesh(new THREE.TorusGeometry(0.13, coilR, 16, 40), metal(0xb87333, 0.3));
    const a = (i / 12) * Math.PI * 2;
    c.position.set(Math.cos(a) * 0.46, 0.42, Math.sin(a) * 0.46);
    c.rotation.y = -a;
    coils.add(c);
  }
  root.add(coils);
  const plasma = new THREE.Mesh(new THREE.TorusGeometry(0.46, 0.045, 24, 128), glow(ORANGE, 2.5 * k));
  plasma.rotation.x = Math.PI / 2;
  plasma.position.y = 0.42;
  root.add(plasma);
  const core = new THREE.Mesh(new THREE.SphereGeometry(0.12, 48, 32), glow(LIGHT, 2.5 * k));
  core.position.y = 0.42;
  root.add(core);
  const halo = new THREE.Mesh(new THREE.SphereGeometry(0.3, 32, 24), additive(ORANGE, 0.08));
  halo.position.y = 0.42;
  root.add(halo);
  for (let i = 0; i < 6; i++) {
    const strut = new THREE.Mesh(new THREE.BoxGeometry(0.05, 0.3, 0.05), metal(GOLD, 0.3));
    const a = (i / 6) * Math.PI * 2 + 0.26;
    strut.position.set(Math.cos(a) * 0.6, 0.27, Math.sin(a) * 0.6);
    root.add(strut);
  }
  const p = sparks(400, rand, [1.6, 1.0, 1.6], LIGHT, 0.012);
  p.position.y = 0.05;
  root.add(p);
  const light = new THREE.PointLight(ORANGE, 2.5 * k, 4, 2);
  light.position.y = 0.42;
  root.add(light);
  root.scale.setScalar(size);
  const z = Math.max(1, size * 0.9);
  return {
    root, camera: [1.9 * z, 1.15 * z, 2.2 * z], target: [0, 0.32 * size, 0],
    animate: (t) => {
      plasma.rotation.z = t * 0.9;
      coils.rotation.y = t * 0.05;
      (core.material as THREE.MeshStandardMaterial).emissiveIntensity = 2.5 * k * (0.85 + 0.15 * Math.sin(t * 6));
      p.rotation.y = t * 0.2;
    },
  };
}

/** A twisted, tapered fan blade: radius r0..r1, chord and pitch vary along the span. */
function bladeGeometry(r0: number, r1: number, chord: number): THREE.BufferGeometry {
  const g = new THREE.PlaneGeometry(1, 1, 14, 6);
  const p = g.attributes.position as THREE.BufferAttribute;
  for (let i = 0; i < p.count; i++) {
    const u = p.getX(i) + 0.5, v = p.getY(i);
    const pitch = 0.95 - 0.6 * u;
    const c = chord * (1 - 0.25 * u) * v;
    const camber = 0.12 * chord * (1 - 4 * v * v);
    p.setXYZ(i, r0 + (r1 - r0) * u, c * Math.sin(pitch) + camber * Math.cos(pitch), c * Math.cos(pitch) - camber * Math.sin(pitch));
  }
  g.computeVertexNormals();
  return g;
}

/** An open cylinder whose colour fades to black (invisible when additive) toward the bottom. */
function fadingTube(top: number, bottom: number, height: number): THREE.BufferGeometry {
  const g = new THREE.CylinderGeometry(top, bottom, height, 64, 12, true);
  const p = g.attributes.position as THREE.BufferAttribute, c = new Float32Array(p.count * 3), o = new THREE.Color(ORANGE);
  for (let i = 0; i < p.count; i++) {
    const f = Math.max(0, p.getY(i) / height + 0.5) ** 2;
    c.set([o.r * f, o.g * f, o.b * f], 3 * i);
  }
  g.setAttribute("color", new THREE.BufferAttribute(c, 3));
  return g;
}

/** Ducted fan of diameter `d` metres; lip, stator vanes, spinner and twisted blades. */
function ductedFan(d: number, blades: number, glowing: number): { g: THREE.Group; rotor: THREE.Group; wake: THREE.Mesh } {
  const g = new THREE.Group();
  const r = d / 2, h = Math.min(0.42, Math.max(0.12, d * 0.45)), wall = Math.max(0.012, r * 0.07);
  // duct section: rounded inlet lip, thin wall, slightly converging exit
  const pts = [
    [r * 1.02, h * 0.36], [r * 1.05, h * 0.47], [r * 1.05 + wall, h * 0.5], [r * 1.05 + 2 * wall, h * 0.44],
    [r * 1.03 + 1.8 * wall, h * 0.1], [r * 0.98 + wall, -h * 0.5], [r * 0.96, -h * 0.5], [r * 1.01, 0], [r * 1.02, h * 0.36],
  ].map(([x, y]) => new THREE.Vector2(x, y));
  const shell = new THREE.MeshStandardMaterial({ color: 0x2a231a, metalness: 0.75, roughness: 0.3, side: THREE.DoubleSide });
  g.add(new THREE.Mesh(new THREE.LatheGeometry(pts, 96), shell));
  const lip = new THREE.Mesh(new THREE.TorusGeometry(r * 1.05 + wall, wall * 0.75, 16, 96), metal(GOLD, 0.2));
  lip.rotation.x = Math.PI / 2;
  lip.position.y = h * 0.49;
  g.add(lip);
  const rotor = new THREE.Group();
  const spinner = new THREE.Mesh(new THREE.SphereGeometry(r * 0.24, 32, 20, 0, Math.PI * 2, 0, Math.PI / 2), metal(GOLD, 0.18));
  spinner.scale.y = 1.5;
  rotor.add(spinner);
  const geo = bladeGeometry(r * 0.2, r * 0.97, r * 0.42);
  const mat = new THREE.MeshStandardMaterial({ color: 0xb9a37a, metalness: 0.9, roughness: 0.3, side: THREE.DoubleSide });
  for (let i = 0; i < blades; i++) {
    const b = new THREE.Mesh(geo, mat);
    b.rotation.y = (i / blades) * Math.PI * 2;
    rotor.add(b);
  }
  rotor.position.y = h * 0.2;
  g.add(rotor);
  for (let i = 0; i < 5; i++) {
    const vane = new THREE.Mesh(new THREE.BoxGeometry(r * 0.98, h * 0.18, wall * 0.5), dark(0.4));
    const a = (i / 5) * Math.PI * 2;
    vane.position.set(Math.cos(a) * r * 0.5, -h * 0.25, -Math.sin(a) * r * 0.5);
    vane.rotation.y = a;
    g.add(vane);
  }
  const ring = new THREE.Mesh(new THREE.TorusGeometry(r * 0.97, wall * 0.35, 10, 96), glow(ORANGE, 1.2 + 2 * glowing));
  ring.rotation.x = Math.PI / 2;
  ring.position.y = -h * 0.5;
  g.add(ring);
  const wake = new THREE.Mesh(fadingTube(r * 0.94, r * 0.74, Math.min(1.1, 2.2 * d)), additive(0xffffff, 0.16 + 0.2 * glowing));
  wake.position.y = -h * 0.5 - Math.min(1.1, 2.2 * d) / 2;
  (wake.material as THREE.MeshBasicMaterial).vertexColors = true;
  g.add(wake);
  return { g, rotor, wake };
}

const num = (v: unknown, lo: number, hi: number, d: number) => {
  const n = Number(v);
  return Number.isFinite(n) ? Math.min(hi, Math.max(lo, n)) : d;
};

/** A tube through points: straps, booms and pipes. */
function tube(points: [number, number, number][], radius: number, mat: THREE.Material, flat = 1): THREE.Mesh {
  const c = new THREE.CatmullRomCurve3(points.map((p) => new THREE.Vector3(...p)));
  const m = new THREE.Mesh(new THREE.TubeGeometry(c, 60, radius, 12), mat);
  m.scale.z = flat;
  return m;
}

/** Personal flight: a tailor's torso stand wears the pack, so the scale is readable. */
function flight(s: RenderSpec, rand: () => number): Built {
  const d = num(s.rotor_m, 0.1, 2.5, 0.3), n = Math.round(num(s.rotors, 1, 8, 2));
  const power = num(s.intensity, 0, 1, 0.5), store = num(s.energy_kg, 1, 80, 15);
  const root = new THREE.Group();
  const body = new THREE.Group();
  // torso stand (elliptic lathe) on a post: a neutral display bust, not a suit
  const prof = [[0.0, 0], [0.13, 0], [0.165, 0.05], [0.15, 0.2], [0.165, 0.36], [0.19, 0.48], [0.17, 0.57], [0.08, 0.63], [0.055, 0.66], [0.055, 0.73], [0, 0.735]];
  const bust = new THREE.Mesh(new THREE.LatheGeometry(prof.map(([x, y]) => new THREE.Vector2(x, y)), 64), new THREE.MeshStandardMaterial({ color: 0x4a4034, metalness: 0.05, roughness: 0.8 }));
  bust.scale.set(1.12, 1, 0.68);
  bust.position.y = 0.95;
  body.add(bust);
  const post = new THREE.Mesh(new THREE.CylinderGeometry(0.022, 0.022, 0.95, 24), metal(GOLD, 0.25));
  post.position.y = 0.475;
  const foot = new THREE.Mesh(new THREE.CylinderGeometry(0.26, 0.29, 0.035, 64), dark(0.3));
  foot.position.y = 0.018;
  body.add(post, foot);
  // harness: shoulder straps, chest strap, waist belt with buckles
  const web = new THREE.MeshStandardMaterial({ color: 0xc27a2a, metalness: 0.1, roughness: 0.6 });
  for (const x of [-1, 1]) {
    body.add(tube([[x * 0.1, 1.05, 0.125], [x * 0.115, 1.3, 0.14], [x * 0.115, 1.46, 0.12], [x * 0.11, 1.555, 0.02], [x * 0.1, 1.5, -0.12]], 0.016, web));
  }
  const loop = (y: number, rx: number, rz: number) => {
    const c = new THREE.CatmullRomCurve3(Array.from({ length: 24 }, (_, i) => new THREE.Vector3(rx * Math.cos((i / 24) * Math.PI * 2), y, rz * Math.sin((i / 24) * Math.PI * 2))), true);
    body.add(new THREE.Mesh(new THREE.TubeGeometry(c, 96, 0.018, 12, true), web));
  };
  loop(1.05, 0.19, 0.122);
  loop(1.36, 0.202, 0.132);
  for (const y of [1.05, 1.36]) {
    const b = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.045, 0.02), metal(GOLD, 0.2));
    b.position.set(0, y, 0.14);
    body.add(b);
  }
  // pack: back plate, tube frame, energy store sized by its mass, status strip
  const plate = new THREE.Mesh(new THREE.BoxGeometry(0.3, 0.5, 0.025, 1, 1, 1), dark(0.35));
  plate.position.set(0, 1.28, -0.145);
  body.add(plate);
  const sh = Math.cbrt(store / 15);
  for (const x of [-1, 1]) {
    const cell = new THREE.Mesh(new THREE.CapsuleGeometry(0.062 * sh, 0.27 * sh, 12, 32), metal(0x6e5228, 0.32));
    cell.position.set(x * 0.07 * sh, 1.28, -0.165 - 0.06 * sh);
    body.add(cell);
    for (const y of [-0.1, 0.1]) {
      const band = new THREE.Mesh(new THREE.TorusGeometry(0.064 * sh, 0.006, 10, 40), metal(GOLD, 0.2));
      band.rotation.x = Math.PI / 2;
      band.position.set(x * 0.07 * sh, 1.28 + y * sh, -0.165 - 0.06 * sh);
      body.add(band);
    }
    body.add(tube([[x * 0.16, 1.02, -0.15], [x * 0.17, 1.25, -0.17], [x * 0.16, 1.55, -0.16]], 0.014, metal(GOLD, 0.22)));
  }
  const strip = new THREE.Mesh(new THREE.BoxGeometry(0.012, 0.3, 0.01), glow(ORANGE, 2));
  strip.position.set(0, 1.28, -0.17 - 0.12 * sh);
  body.add(strip);
  root.add(body);
  // fans: beside the shoulders when small; on overhead booms when they would hit the pilot
  const rotors: THREE.Group[] = [], wakes: THREE.Mesh[] = [];
  const small = d <= 0.55 && n <= 4;
  const ring = Math.max(d * 0.6 / Math.sin(Math.PI / Math.max(n, 2)), d * 0.62);
  for (let i = 0; i < n; i++) {
    const f = ductedFan(d, d > 0.8 ? 5 : 9, power);
    let x: number, y: number, z: number;
    if (small) {
      const side = i % 2 ? 1 : -1, row = Math.floor(i / 2);
      x = n === 1 ? 0 : side * (0.27 + d / 2); y = 1.42 - row * 0.45; z = n === 1 ? -0.38 - d / 2 : -0.2;
      f.g.rotation.z = -side * 0.1;
    } else {
      const a = (i / n) * Math.PI * 2;
      x = n === 1 ? 0 : ring * Math.cos(a); y = 2.05; z = n === 1 ? 0 : ring * Math.sin(a);
    }
    f.g.position.set(x, y, z);
    root.add(f.g);
    rotors.push(f.rotor);
    wakes.push(f.wake);
    const len = Math.hypot(x, z) || 1, edge = 1 - (d / 2) / len;
    const from: [number, number, number] = [Math.sign(x) * 0.15, small ? y - 0.03 : 1.5, -0.17];
    const to: [number, number, number] = [x * edge, y - 0.02, small ? z : z * edge];
    root.add(tube([from, [(from[0] + to[0]) / 2, (from[1] + to[1]) / 2 + (small ? 0.03 : 0.12), (from[2] + to[2]) / 2], to], 0.02, metal(GOLD, 0.22)));
  }
  const reach = small ? 0.6 : ring + d / 2;
  const dust = sparks(700, rand, [2.4 + reach, 0.3, 2 + reach], EMBER, 0.012 + 0.012 * power);
  root.add(dust);
  const light = new THREE.PointLight(ORANGE, 1.5 + 2 * power, 5, 2);
  light.position.set(0, 0.7, -0.7);
  const k = Math.max(1, (reach + 0.55) / 1.05);
  const front = new THREE.DirectionalLight(0xffe6bf, 2.6);
  front.position.set(-3.2, 3.4, -2.4);
  const fill = new THREE.DirectionalLight(LIGHT, 0.9);
  fill.position.set(2.5, 1.2, -3);
  root.add(light, front, fill);
  return {
    root, camera: [-0.95 * k, 1.3 + 0.6 * k, -1.5 * k], target: [0, small ? 1.24 : 1.5, -0.05],
    animate: (t) => {
      rotors.forEach((r, i) => { r.rotation.y = (i % 2 ? -1 : 1) * t * (d > 0.8 ? 5 : 9); });
      wakes.forEach((w) => { w.scale.x = w.scale.z = 1 + 0.02 * Math.sin(t * 17); });
      dust.rotation.y = t * 0.12;
    },
  };
}

/** Protective panel: curved ceramic tiles on a backing; a crack that heals as you watch. */
function protective(s: RenderSpec, rand: () => number): Built {
  const area = num(s.area_m2, 0.02, 4, 0.5), hit = num(s.impact_J, 0, 5000, 50);
  const thick = num(s.areal_density, 1, 80, 10), heal = num(s.heal_time_s, 1, 3600, 60);
  const root = new THREE.Group();
  const size = Math.sqrt(area) * 2.2 / Math.sqrt(0.5);
  const step = 0.17, cols = Math.max(4, Math.round(size / step)), rows = Math.max(4, Math.round(size / (step * 0.866)));
  const depth = 0.03 + 0.004 * thick;
  const hex = new THREE.CylinderGeometry(0.088, 0.094, depth, 6);
  const tileMat = new THREE.MeshStandardMaterial({ color: 0x8a7550, metalness: 0.85, roughness: 0.34 });
  const tiles = new THREE.InstancedMesh(hex, tileMat, rows * cols);
  const m = new THREE.Matrix4(), q = new THREE.Quaternion();
  const bend = (x: number) => -0.3 * x * x;
  const width = 0.05 + 0.05 * Math.log10(1 + hit);
  const crack = (z: number) => 0.13 * Math.sin(z * 4.1) + 0.05 * Math.sin(z * 11);
  const cy = 0.18 + size / 2;
  let k = 0;
  const scar = new THREE.Color(0x3b2a18), sound = new THREE.Color(0xffffff);
  for (let j = 0; j < rows; j++) {
    for (let i = 0; i < cols; i++) {
      const x = (i - (cols - 1) / 2) * step + (j % 2 ? step / 4 : -step / 4), y = (j - (rows - 1) / 2) * step * 0.866;
      const near = Math.max(0, 1 - Math.abs(x - crack(y)) / (width * 2.2));
      q.setFromEuler(new THREE.Euler(Math.PI / 2 + near * 0.25 * (rand() - 0.5), 0, near * 0.3 * (rand() - 0.5)));
      q.premultiply(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), Math.atan(0.6 * x)));
      m.compose(new THREE.Vector3(x, cy + y, bend(x) - near * 0.035), q, new THREE.Vector3(1, 1 + 0.15 * rand(), 1));
      tiles.setMatrixAt(k, m);
      tiles.setColorAt(k++, sound.clone().lerp(scar, near * 0.75).multiplyScalar(0.8 + 0.3 * rand()));
    }
  }
  root.add(tiles);
  // healing agent: veins that run along the crack between the tiles, brightest where it is open
  const veins: THREE.Mesh[] = [];
  const line = (off: number, amp: number) => Array.from({ length: 40 }, (_, i) => {
    const y = (i / 39 - 0.5) * size * 0.94, x = crack(y) + off * width + amp * Math.sin(i * 1.7 + off * 9);
    return new THREE.Vector3(x, cy + y, bend(x) + depth * 0.62);
  });
  for (const [off, r] of [[0, 0.009], [-0.7, 0.004], [0.75, 0.004]] as const) {
    const v = new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(line(off, 0.012)), 200, r, 8), glow(off ? EMBER : ORANGE, 1.4));
    veins.push(v);
    root.add(v);
  }
  // frame edge so the panel reads as one part
  const edge = metal(GOLD, 0.25);
  for (const sy of [-1, 1]) {
    const pts = Array.from({ length: 13 }, (_, i) => { const x = (i / 12 - 0.5) * (size + 0.12); return [x, cy + sy * (size / 2 + 0.07), bend(x)] as [number, number, number]; });
    root.add(tube(pts, 0.022, edge));
  }
  for (const sx of [-1, 1]) {
    const x = sx * (size / 2 + 0.06);
    root.add(tube([[x, cy - size / 2 - 0.07, bend(x)], [x, cy, bend(x)], [x, cy + size / 2 + 0.07, bend(x)]], 0.022, edge));
  }
  const front = new THREE.PointLight(ORANGE, 0.8, 2.5, 2);
  front.position.set(0.2, cy, 1.4);
  const wash = new THREE.DirectionalLight(0xffe6bf, 1.5);
  wash.position.set(1.5, cy + 2, 3);
  root.add(front, wash);
  const z = Math.max(2.2, size * 1.85);
  const pace = Math.min(3, 60 / heal);
  return {
    root, camera: [0.34 * z, cy + 0.1 * z, z], target: [0, cy, -0.15],
    animate: (t) => {
      const p = (t * 0.35 * Math.max(0.3, pace)) % 1;
      veins.forEach((v, i) => {
        (v.material as THREE.MeshStandardMaterial).emissiveIntensity = i ? 0.8 : 1.6 * (1 - 0.55 * p);
        v.geometry.setDrawRange(0, Math.floor((v.geometry.index?.count ?? 0) * (0.35 + 0.65 * p) / 3) * 3);
      });
    },
  };
}

/** Adhesive fibre, macro view: pillars between the pad and a glass wall, fibre holding a load. */
function adhesiveFibre(s: RenderSpec, rand: () => number): Built {
  const dia = num(s.fibre_mm, 0.05, 20, 1.7), pad = num(s.pad_area_m2, 1e-4, 0.25, 0.01), load = num(s.load_N, 1, 1e5, 800);
  const root = new THREE.Group();
  const side = Math.min(1.5, Math.max(0.4, Math.sqrt(pad) * 7.5));
  const wallX = -0.75, gap = 0.17, y0 = 1.45;
  const wall = new THREE.Mesh(new THREE.BoxGeometry(0.12, 2.3, 2.1), new THREE.MeshStandardMaterial({ color: 0x2b241a, metalness: 0.2, roughness: 0.22 }));
  wall.position.set(wallX - 0.06, 1.35, 0);
  root.add(wall);
  // pillar array with spatula tips, enlarged so the contact principle is visible
  const n = Math.max(6, Math.round(side / 0.07));
  const stem = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.011, 0.018, gap, 10), metal(0xc98a3a, 0.4), n * n);
  const tip = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.026, 0.012, 0.014, 14), glow(ORANGE, 1.3), n * n);
  const m = new THREE.Matrix4(), q = new THREE.Quaternion().setFromEuler(new THREE.Euler(0, 0, Math.PI / 2 - 0.12)), one = new THREE.Vector3(1, 1, 1);
  const q2 = new THREE.Quaternion().setFromEuler(new THREE.Euler(0, 0, Math.PI / 2));
  let k = 0;
  for (let i = 0; i < n; i++) {
    for (let j = 0; j < n; j++) {
      const y = y0 + ((i + 0.5) / n - 0.5) * side, z = ((j + 0.5) / n - 0.5) * side;
      m.compose(new THREE.Vector3(wallX + gap / 2 + 0.008, y, z), q, one);
      stem.setMatrixAt(k, m);
      m.compose(new THREE.Vector3(wallX + 0.007, y + 0.01, z), q2, one);
      tip.setMatrixAt(k++, m);
    }
  }
  root.add(stem, tip);
  const back = new THREE.Mesh(new THREE.BoxGeometry(0.07, side * 1.04, side * 1.04), metal(GOLD, 0.24));
  back.position.set(wallX + gap + 0.045, y0, 0);
  root.add(back);
  const boss = new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.12, 0.12, 40), dark(0.3));
  boss.rotation.z = -Math.PI / 2;
  boss.position.set(wallX + gap + 0.13, y0, 0);
  root.add(boss);
  // laid fibre bundle: seven strands, thickness follows the computed fibre diameter
  const rs = 0.012 + 0.009 * Math.sqrt(dia);
  const x0 = wallX + gap + 0.16;
  const curve = new THREE.CatmullRomCurve3([
    [x0, y0, 0], [x0 + 0.28, y0 - 0.03, 0], [x0 + 0.62, y0 - 0.2, 0], [x0 + 0.78, y0 - 0.5, 0], [x0 + 0.8, 0.62, 0],
  ].map((p) => new THREE.Vector3(p[0], p[1], p[2])));
  const frames = curve.computeFrenetFrames(240, false), base = curve.getSpacedPoints(240);
  for (let i = 0; i < 7; i++) {
    const pts = base.map((p, j) => {
      const a = i === 6 ? 0 : (i / 6) * Math.PI * 2 + j * 0.085, r = i === 6 ? 0 : 2 * rs;
      return p.clone().addScaledVector(frames.normals[j]!, r * Math.cos(a)).addScaledVector(frames.binormals[j]!, r * Math.sin(a));
    });
    root.add(new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 480, rs, 10), new THREE.MeshPhysicalMaterial({ color: i % 2 ? LIGHT : GOLD, metalness: 0.25, roughness: 0.3, clearcoat: 0.6 })));
  }
  // load: a plain calibration weight, volume follows the load
  const w = Math.min(0.36, Math.max(0.12, 0.2 * Math.cbrt(load / 800)));
  const wx = x0 + 0.8;
  const mass = new THREE.Mesh(new THREE.CylinderGeometry(w, w, w * 1.3, 64), metal(0x8a6a35, 0.28));
  mass.position.set(wx, 0.5 - w * 0.65, 0);
  const neck = new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.075, 0.12, 40), metal(GOLD, 0.2));
  neck.position.set(wx, 0.56, 0);
  root.add(mass, neck);
  root.add(sparks(120, rand, [2.2, 2.2, 1.6], LIGHT, 0.006));
  const l1 = new THREE.PointLight(LIGHT, 1.6, 3.5, 2);
  l1.position.set(-0.1, 2.0, 1.1);
  const l2 = new THREE.PointLight(ORANGE, 0.7, 1.6, 2);
  l2.position.set(wallX + 0.55, y0 - side / 2 - 0.3, side / 2 + 0.6);
  const l3 = new THREE.DirectionalLight(0xffe6bf, 1.1);
  l3.position.set(1.5, 2.5, 3);
  root.add(l1, l2, l3);
  return {
    root, camera: [0.75, 1.62, 3.0], target: [-0.08, 1.08, 0],
    animate: (t) => {
      (tip.material as THREE.MeshStandardMaterial).emissiveIntensity = 1.0 + 0.5 * Math.sin(t * 2);
      mass.rotation.y = 0.05 * Math.sin(t * 0.9);
    },
  };
}

/** Mid-air display: emitter base, light cone at the viewing angle, floating image of its width. */
function display(s: RenderSpec, rand: () => number): Built {
  const width = num(s.width_m, 0.05, 1.5, 0.3), fov = num(s.view_angle_deg, 10, 170, 90), open = num(s.free_space, 0, 1, 1) > 0.5;
  const root = new THREE.Group();
  const R = 0.28 * Math.min(2, Math.max(0.5, width / 0.3)), yi = 0.62 + R;
  const base = new THREE.Mesh(new THREE.CylinderGeometry(0.55, 0.62, 0.12, 64), dark(0.3));
  base.position.y = 0.06;
  root.add(base);
  const plate = new THREE.Mesh(new THREE.CylinderGeometry(0.48, 0.48, 0.01, 64), new THREE.MeshStandardMaterial({ color: 0x0b0906, metalness: 1, roughness: 0.05 }));
  plate.position.y = 0.125;
  root.add(plate);
  const rim = new THREE.Mesh(new THREE.TorusGeometry(0.5, 0.015, 12, 96), glow(GOLD, 2));
  rim.rotation.x = Math.PI / 2;
  rim.position.y = 0.13;
  root.add(rim);
  const top = Math.min(1.5, 0.2 + yi * Math.tan((fov / 2) * Math.PI / 180) * 0.45);
  const cone = new THREE.Mesh(new THREE.CylinderGeometry(top, 0.3, yi, 64, 1, true), additive(ORANGE, 0.03));
  cone.position.y = 0.13 + yi / 2;
  root.add(cone);
  const cloud = new THREE.Points(new THREE.IcosahedronGeometry(R, 7), new THREE.PointsMaterial({ color: LIGHT, size: 0.011, transparent: true, opacity: 0.9, blending: THREE.AdditiveBlending, depthWrite: false }));
  cloud.position.y = yi;
  root.add(cloud);
  const wire = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.IcosahedronGeometry(R * 1.18, 1)), new THREE.LineBasicMaterial({ color: ORANGE, transparent: true, opacity: 0.55, blending: THREE.AdditiveBlending }));
  wire.position.y = yi;
  root.add(wire);
  if (!open) { // image formed inside a medium: draw the enclosing volume
    const glass = new THREE.Mesh(new THREE.CylinderGeometry(R * 1.5, R * 1.5, R * 3, 64, 1, true), additive(GOLD, 0.05));
    glass.position.y = yi;
    root.add(glass);
    for (const e of [-1, 1]) {
      const cap = new THREE.Mesh(new THREE.TorusGeometry(R * 1.5, 0.012, 12, 96), metal(GOLD, 0.2));
      cap.rotation.x = Math.PI / 2;
      cap.position.y = yi + e * R * 1.5;
      root.add(cap);
    }
  }
  const rings: THREE.Mesh[] = [];
  for (let i = 0; i < 3; i++) {
    const r = new THREE.Mesh(new THREE.TorusGeometry(0.05 + i * 0.012, 0.004, 8, 48), glow(LIGHT, 1.5));
    r.position.set(R * 1.45, yi + i * 0.07, 0.15);
    r.rotation.y = 1.2;
    root.add(r);
    rings.push(r);
  }
  root.add(sparks(300, rand, [2, 1.6, 2], EMBER, 0.012));
  const light = new THREE.PointLight(ORANGE, 1.2, 3, 2);
  light.position.set(0, yi, 0);
  root.add(light);
  const k = Math.max(1, R / 0.32);
  return {
    root, camera: [2.0 * k, 1.35 * k, 2.5 * k], target: [0, 0.35 + yi * 0.38, 0],
    animate: (t) => {
      cloud.rotation.y = t * 0.4;
      wire.rotation.y = -t * 0.25;
      wire.rotation.x = t * 0.1;
      rings.forEach((r, i) => r.scale.setScalar(1 + 0.25 * Math.sin(t * 3 + i)));
    },
  };
}

function unmodelled(_s: RenderSpec, rand: () => number): Built {
  const root = new THREE.Group();
  const ring = new THREE.Mesh(new THREE.TorusGeometry(0.4, 0.02, 16, 96), glow(EMBER, 1.5));
  ring.position.y = 0.8;
  root.add(ring);
  root.add(sparks(400, rand, [2, 1.6, 2], EMBER, 0.012));
  return { root, camera: [1.4, 1.1, 1.8], target: [0, 0.7, 0], animate: (t) => { ring.rotation.y = t * 0.3; } };
}

const BUILDERS: Record<string, (s: RenderSpec, r: () => number) => Built> = {
  power_source: powerSource, flight, protective, adhesive_fibre: adhesiveFibre, display,
};

export interface SceneHandle { dispose: () => void; renderOnce: () => void }

/** Start a cinematic scene in a canvas; returns null when WebGL is not available. */
export function startConceptScene(canvas: HTMLCanvasElement, spec: RenderSpec, concept: string, animate = true): SceneHandle | null {
  let renderer: THREE.WebGLRenderer;
  try {
    renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
  } catch {
    return null;
  }
  const w = canvas.width, h = canvas.height;
  renderer.setSize(w, h, false);
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 0.9;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x000000);
  scene.fog = new THREE.FogExp2(0x050302, 0.16);
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
  scene.environmentIntensity = 0.35;
  const built = (BUILDERS[spec.category ?? ""] ?? unmodelled)(spec, rng(seedOf(concept)));
  built.root.traverse((o) => { if ((o as THREE.Mesh).isMesh) { o.castShadow = true; o.receiveShadow = true; } });
  scene.add(built.root);
  const floor = new THREE.Mesh(new THREE.CircleGeometry(8, 96), new THREE.MeshStandardMaterial({ color: 0x0c0a08, metalness: 0.7, roughness: 0.32 }));
  floor.rotation.x = -Math.PI / 2;
  floor.receiveShadow = true;
  scene.add(floor);
  const grid = new THREE.GridHelper(16, 64, EMBER, 0x2a1c08);
  (grid.material as THREE.Material).transparent = true;
  (grid.material as THREE.Material).opacity = 0.35;
  grid.position.y = 0.002;
  scene.add(grid);
  const key = new THREE.SpotLight(LIGHT, 40, 12, Math.PI / 6, 0.6, 1.5);
  key.position.set(2.5, 4.5, 2.5);
  key.castShadow = true;
  key.shadow.mapSize.set(1024, 1024);
  scene.add(key);
  const rimLight = new THREE.DirectionalLight(ORANGE, 1.2);
  rimLight.position.set(-3, 2, -3);
  scene.add(rimLight);
  const camera = new THREE.PerspectiveCamera(36, w / h, 0.05, 60);
  const target = new THREE.Vector3(...built.target);
  const base = new THREE.Vector3(...built.camera);
  const composer = new EffectComposer(renderer, new THREE.WebGLRenderTarget(w, h, { type: THREE.HalfFloatType, samples: 4 }));
  composer.setSize(w, h);
  composer.addPass(new RenderPass(scene, camera));
  composer.addPass(new UnrealBloomPass(new THREE.Vector2(w, h), 0.5, 0.4, 0.88));
  composer.addPass(new OutputPass());
  let raf = 0;
  const t0 = performance.now();
  const frame = (t: number) => {
    const ang = Math.sin(t * 0.12) * 0.35;
    const off = base.clone().sub(target).applyAxisAngle(new THREE.Vector3(0, 1, 0), ang);
    camera.position.copy(target).add(off);
    camera.lookAt(target);
    built.animate(t);
    composer.render();
  };
  const loop = () => {
    frame((performance.now() - t0) / 1000);
    raf = requestAnimationFrame(loop);
  };
  if (animate) loop();
  else frame(1.5);
  return {
    renderOnce: () => frame((performance.now() - t0) / 1000),
    dispose: () => {
      cancelAnimationFrame(raf);
      scene.traverse((o) => {
        const m = o as THREE.Mesh;
        m.geometry?.dispose?.();
        const mat = m.material as THREE.Material | THREE.Material[] | undefined;
        if (Array.isArray(mat)) mat.forEach((x) => x.dispose());
        else mat?.dispose?.();
      });
      pmrem.dispose();
      composer.dispose();
      renderer.dispose();
    },
  };
}
