/**
 * 3D playback of a simulated flight (Directive #6 M1). The scene only replays logged states:
 * position, attitude, rotor speed, thrust and wind. Size, rotor count, rotor positions and turning
 * directions are the simulated ones; the frame itself is a generic drawing.
 */
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { remote } from "../viewer/orbit";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { bladeGeometry, fadingTube } from "../render3d/rotorGeometry";
import { between, rotorCentre, shownAngles, toThree, turning, type FlightLog, type FlightVehicle } from "./playback";
import { power } from "../render3d/power";

const GOLD = 0xdca43c, ORANGE = 0xef792f, EMBER = 0xaf5500, LIGHT = 0xffd27a, BLACK = 0x060504;
const RAD = Math.PI / 180;

export interface FlightScene { seek: (s: number) => void; follow: (on: boolean) => void; resize: () => void; dispose: () => void; cell: number }

const metal = (color: number, roughness = 0.35) => new THREE.MeshStandardMaterial({ color, metalness: 0.9, roughness });

function mesh(parent: THREE.Object3D, g: THREE.BufferGeometry, m: THREE.Material, x = 0, y = 0, z = 0): THREE.Mesh {
  const o = new THREE.Mesh(g, m);
  o.position.set(x, y, z);
  o.castShadow = true;
  parent.add(o);
  return o;
}

/** A tube between two body-axis points. */
function strut(parent: THREE.Object3D, a: [number, number, number], b: [number, number, number], r: number, m: THREE.Material) {
  const p = new THREE.Vector3(...a), q = new THREE.Vector3(...b), d = q.clone().sub(p);
  const o = mesh(parent, new THREE.CylinderGeometry(r, r, d.length(), 16), m);
  o.position.copy(p.add(q).multiplyScalar(0.5));
  o.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), d.normalize());
}

/** A plain 1.8 m figure standing on the ground: a scale reference only. */
function scaleFigure(): THREE.Group {
  const g = new THREE.Group(), m = new THREE.MeshStandardMaterial({ color: 0x8a7350, roughness: 0.8 });
  mesh(g, new THREE.SphereGeometry(0.115, 24, 16), m, 0, 1.685, 0);
  mesh(g, new THREE.CapsuleGeometry(0.17, 0.4, 8, 20), m, 0, 1.17, 0).scale.z = 0.65;
  for (const s of [-1, 1]) {
    mesh(g, new THREE.CapsuleGeometry(0.07, 0.72, 6, 14), m, s * 0.095, 0.43, 0);
    mesh(g, new THREE.CapsuleGeometry(0.045, 0.52, 6, 12), m, s * 0.245, 1.1, 0).rotation.z = s * 0.09;
  }
  return g;
}

interface Rotor { hub: THREE.Group; wake: THREE.Mesh; disc: THREE.Mesh; dir: 1 | -1 }

/** The aircraft in body axes (x forward, y left, z up). */
function buildCraft(v: FlightVehicle): { craft: THREE.Group; rotors: Rotor[]; pusher: THREE.Group | null } {
  const craft = new THREE.Group(), a = v.arm_m, r = v.rotor_diameter_m / 2;
  const frame = metal(0x3a3226, 0.45), dark = metal(0x2a241b, 0.5), gold = metal(GOLD, 0.28);
  const tube = Math.max(0.012, a * 0.026), lift = r * 0.16 + a * 0.03;
  const disk = (rad: number, h: number, m: THREE.Material, z: number) => mesh(craft, new THREE.CylinderGeometry(rad, rad, h, 40).rotateX(Math.PI / 2), m, 0, 0, z);
  const winged = v.wing_span_m !== undefined;
  if (winged) {
    const span = v.wing_span_m ?? 2, chord = (v.wing_area_m2 ?? span / 9) / span, len = Math.max(span * 0.55, 3.2 * a);
    const skin = new THREE.MeshStandardMaterial({ color: 0x6d5a3a, metalness: 0.5, roughness: 0.45 });
    const wing = new THREE.CapsuleGeometry(chord * 0.5, span - chord, 8, 24);
    const w = mesh(craft, wing, skin, 0, 0, a * 0.1);
    w.scale.z = 0.14;
    const body = mesh(craft, new THREE.CapsuleGeometry(len * 0.055, len * 0.8, 12, 28).rotateZ(Math.PI / 2), dark);
    body.position.x = -len * 0.06;
    const tail = -len * 0.44;
    mesh(craft, new THREE.CapsuleGeometry(chord * 0.3, span * 0.26, 6, 16), skin, tail, 0, len * 0.13).scale.z = 0.14;
    mesh(craft, new THREE.BoxGeometry(chord * 0.5, chord * 0.05, len * 0.13), skin, tail, 0, len * 0.065);
    mesh(craft, new THREE.SphereGeometry(len * 0.057, 24, 16), gold, len * 0.35).scale.x = 1.5;
  } else {
    disk(a * 0.24, a * 0.035, dark, a * 0.05);
    disk(a * 0.24, a * 0.035, dark, -a * 0.05);
    mesh(craft, new THREE.BoxGeometry(a * 0.34, a * 0.2, a * 0.1), metal(0x4a3a20, 0.55), 0, 0, -a * 0.13);
    disk(a * 0.1, a * 0.06, gold, a * 0.1);
    const nose = mesh(craft, new THREE.ConeGeometry(a * 0.05, a * 0.16, 20).rotateZ(-Math.PI / 2), metal(ORANGE), a * 0.33);
    nose.name = "heading"; // body x: the heading
    for (const s of [-1, 1]) {
      const y = s * a * 0.3, z = -a * 0.42;
      strut(craft, [-a * 0.36, y, z], [a * 0.36, y, z], tube * 0.7, frame);
      for (const x of [-a * 0.18, a * 0.18]) strut(craft, [x, s * a * 0.12, -a * 0.04], [x, y, z], tube * 0.55, frame);
    }
  }
  const blade = bladeGeometry(r * 0.1, r, r * 0.17);
  const rotors: Rotor[] = [];
  for (let i = 0; i < v.rotors; i++) {
    const [x, y] = rotorCentre(i, v.rotors, a), dir = turning(v.spin[i] ?? 1), color = dir > 0 ? GOLD : ORANGE;
    // on the winged craft booms run fore and aft from the wing; otherwise arms leave the hub
    strut(craft, winged ? [0, y, 0] : [0, 0, 0], [x, y, 0], tube, frame);
    mesh(craft, new THREE.CylinderGeometry(r * 0.13, r * 0.15, lift, 28).rotateX(Math.PI / 2), metal(0x2a241b, 0.4), x, y, lift / 2);
    const seat = new THREE.Group(); // y up for the rotor shapes
    seat.position.set(x, y, lift);
    seat.rotation.x = Math.PI / 2;
    craft.add(seat);
    const hub = new THREE.Group();
    seat.add(hub);
    const bm = new THREE.MeshStandardMaterial({ color, metalness: 0.8, roughness: 0.35, side: THREE.DoubleSide });
    const n = v.rotor_diameter_m > 1 ? 3 : 2;
    for (let b = 0; b < n; b++) {
      const o = mesh(hub, blade, bm);
      if (dir > 0) o.scale.z = -1; // the shape has its leading edge at +z: clockwise from above
      o.rotation.y = (b / n) * 2 * Math.PI;
    }
    mesh(hub, new THREE.SphereGeometry(r * 0.12, 24, 12, 0, 2 * Math.PI, 0, Math.PI / 2), metal(color, 0.25)).scale.y = 1.2;
    const disc = new THREE.Mesh(new THREE.RingGeometry(r * 0.12, r, 56).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.14, side: THREE.DoubleSide, depthWrite: false }));
    seat.add(disc);
    const h = 3.2 * r;
    const wake = new THREE.Mesh(fadingTube(r * 0.96, r * 0.74, h), new THREE.MeshBasicMaterial({ color: 0xffffff, vertexColors: true, transparent: true, opacity: 0, blending: THREE.AdditiveBlending, depthWrite: false, side: THREE.DoubleSide }));
    wake.position.y = -h / 2;
    seat.add(wake);
    rotors.push({ hub, wake, disc, dir });
  }
  let pusher: THREE.Group | null = null;
  if (winged) {
    const span = v.wing_span_m ?? 2, len = Math.max(span * 0.55, 3.2 * a);
    pusher = new THREE.Group();
    const seat = new THREE.Group();
    seat.position.x = -len * 0.52;
    seat.rotation.z = Math.PI / 2;
    seat.add(pusher);
    craft.add(seat);
    for (let b = 0; b < 2; b++) mesh(pusher, blade, new THREE.MeshStandardMaterial({ color: LIGHT, metalness: 0.8, roughness: 0.35, side: THREE.DoubleSide })).rotation.y = b * Math.PI;
  }
  return { craft, rotors, pusher };
}

export function createFlightScene(canvas: HTMLCanvasElement, log: FlightLog, vehicle: FlightVehicle, failed: { motor: number; at: number } | null, following: boolean): FlightScene | null {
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
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
  scene.environmentIntensity = 0.55;
  const v3 = (p: readonly number[]) => new THREE.Vector3(...toThree(p));
  const pts = log.pos.map(v3);
  const box = new THREE.Box3().setFromPoints([...pts, ...log.target.map(v3)]);
  const size = Math.max(vehicle.arm_m * 2 + vehicle.rotor_diameter_m, vehicle.wing_span_m ?? 0);
  box.expandByScalar(size * 0.6);
  const centre = box.getCenter(new THREE.Vector3()), span = Math.max(2.2, box.getSize(new THREE.Vector3()).length());
  scene.fog = new THREE.Fog(BLACK, span * 1.4, span * 3.5 + 40);

  const lit = Math.min(span * 0.75, 40), sun = new THREE.DirectionalLight(LIGHT, 2.4), toSun = new THREE.Vector3(0.6, 1.5, 0.45).multiplyScalar(lit * 1.4);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  sun.shadow.normalBias = 0.02;
  Object.assign(sun.shadow.camera, { left: -lit, right: lit, top: lit, bottom: -lit, near: 0.1, far: lit * 6 });
  const rim = new THREE.DirectionalLight(ORANGE, 0.9);
  rim.position.set(-1, 0.6, -1);
  scene.add(sun, sun.target, rim);
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(4000, 4000), new THREE.MeshStandardMaterial({ color: 0x15110b, roughness: 0.92 }));
  ground.rotation.x = -Math.PI / 2;
  ground.receiveShadow = true;
  const cell = span > 60 ? 10 : 1, half = Math.min(60, Math.ceil((span * 1.6) / cell));
  const grid = new THREE.GridHelper(2 * half * cell, 2 * half, 0x6b4c1e, 0x4a3518);
  scene.add(ground, grid);
  const pad = new THREE.Mesh(new THREE.RingGeometry(size * 0.62, size * 0.66, 72), new THREE.MeshBasicMaterial({ color: EMBER }));
  pad.rotation.x = -Math.PI / 2;
  pad.position.copy(pts[0] ?? new THREE.Vector3()).setY(0.008);
  scene.add(pad);
  const person = scaleFigure();
  person.position.set((pts[0]?.x ?? 0) - size * 0.75 - 0.5, 0, (pts[0]?.z ?? 0) - size * 0.55 - 0.3);
  person.rotation.y = 0.7;
  scene.add(person);

  // the flown path grows with time; the whole path stays faintly visible
  const flownGeo = new THREE.BufferGeometry().setFromPoints(pts);
  scene.add(
    new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({ color: GOLD, transparent: true, opacity: 0.22 })),
    new THREE.Line(flownGeo, new THREE.LineBasicMaterial({ color: ORANGE })),
  );
  const marks = [...new Set(log.target.map((p) => p.join(",")))];
  if (marks.length <= 24) for (const key of marks) {
    const at = v3(key.split(",").map(Number)), k = Math.max(0.1, size * 0.09);
    const m = new THREE.Mesh(new THREE.TorusGeometry(k, k * 0.09, 10, 44), new THREE.MeshBasicMaterial({ color: LIGHT }));
    m.position.copy(at);
    m.rotation.x = Math.PI / 2;
    scene.add(m, new THREE.Line(new THREE.BufferGeometry().setFromPoints([at, at.clone().setY(0)]), new THREE.LineBasicMaterial({ color: GOLD, transparent: true, opacity: 0.18 })));
  }

  // inner group in simulation axes (z up); outer group carries the axis change
  const world = new THREE.Group();
  world.rotation.x = -Math.PI / 2;
  const { craft, rotors, pusher } = buildCraft(vehicle);
  world.add(craft);
  const wind = new THREE.ArrowHelper(new THREE.Vector3(1, 0, 0), new THREE.Vector3(), 1, LIGHT, 0.25, 0.14);
  world.add(wind);
  scene.add(world);
  const angles = shownAngles(log.t, log.omega), hover = (vehicle.mass_kg * 9.80665) / vehicle.rotors;

  const camera = new THREE.PerspectiveCamera(40, 16 / 9, 0.02, 4000);
  const controls = new OrbitControls(camera, canvas);
  remote(controls);
  controls.maxPolarAngle = Math.PI / 2 - 0.02;
  controls.minDistance = size * 0.6;
  controls.maxDistance = span * 4;
  const seen = new THREE.Vector3();
  let chase = following;
  const draw = () => renderer.render(scene, camera);
  const frameUp = () => {
    const d = chase ? size * 1.9 : span * 0.92;
    controls.target.copy(chase ? seen : centre);
    camera.position.copy(controls.target).add(new THREE.Vector3(-0.5, 0.42, 0.78).normalize().multiplyScalar(d));
    if (chase) camera.position.y = Math.max(camera.position.y, 0.3);
    controls.update();
  };
  const qa = new THREE.Quaternion(), qb = new THREE.Quaternion(), e = new THREE.Euler(0, 0, 0, "ZYX");
  const att = (k: number, q: THREE.Quaternion) => {
    const a = log.euler[k] ?? [];
    return q.setFromEuler(e.set((a[0] ?? 0) * RAD, (a[1] ?? 0) * RAD, (a[2] ?? 0) * RAD, "ZYX"));
  };
  const stand = vehicle.wing_span_m === undefined ? vehicle.arm_m * 0.45 : vehicle.arm_m * 0.3;
  const seek = (s: number) => {
    const { k, next, f } = between(log.t, s);
    const mix = (rows: number[][] | undefined, i: number) => { const x = rows?.[k]?.[i] ?? 0; return x + ((rows?.[next]?.[i] ?? x) - x) * f; };
    craft.position.set(mix(log.pos, 0), mix(log.pos, 1), mix(log.pos, 2) + stand);
    craft.quaternion.copy(att(k, qa)).slerp(att(next, qb), f);
    rotors.forEach((o, i) => {
      const dead = failed !== null && failed.motor === i && s >= failed.at, share = mix(log.thrust, i) / hover;
      o.hub.rotation.y = o.dir * mix(angles, i);
      (o.disc.material as THREE.MeshBasicMaterial).opacity = dead ? 0 : Math.min(0.26, 0.15 * share);
      (o.wake.material as THREE.MeshBasicMaterial).opacity = dead ? 0 : Math.min(0.3, 0.13 * share);
    });
    if (pusher) pusher.rotation.y = (log.pusher_n?.[k] ?? 0) > 0.5 ? s * 11 : 0;
    const w = new THREE.Vector3(mix(log.wind, 0), mix(log.wind, 1), mix(log.wind, 2)), speed = w.length();
    wind.visible = speed > 0.3;
    if (wind.visible) {
      const len = size * (0.2 + Math.min(1, speed / 10) * 0.7);
      wind.setDirection(w.normalize());
      wind.setLength(len, len * 0.25, len * 0.13);
      wind.position.copy(craft.position).addScaledVector(w, -len - size * 0.6);
    }
    flownGeo.setDrawRange(0, k + 1);
    const now = new THREE.Vector3(...toThree([craft.position.x, craft.position.y, craft.position.z]));
    if (chase) {
      camera.position.add(now).sub(seen); // keep the viewer's own angle and distance
      controls.target.copy(now);
      controls.update();
    }
    seen.copy(now);
    const lamp = chase || span > 2 * lit ? now : centre;
    sun.target.position.copy(lamp);
    sun.position.copy(lamp).add(toSun);
    grid.position.set(Math.round(lamp.x / cell) * cell, 0.004, Math.round(lamp.z / cell) * cell);
    draw();
  };
  const resize = () => {
    const w = canvas.clientWidth || 960, h = canvas.clientHeight || 540;
    renderer.setPixelRatio(power.pixelRatio);
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    draw();
  };
  seek(0);
  frameUp();
  resize();
  controls.addEventListener("change", draw);
  return {
    seek, resize, cell,
    follow: (on) => { chase = on; frameUp(); draw(); },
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
