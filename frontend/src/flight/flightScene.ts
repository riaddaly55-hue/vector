/**
 * 3D playback of a simulated multirotor flight (Directive #6 M1). The scene only replays the
 * logged states: position, attitude and rotor speed. The vehicle is a generic frame.
 */
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { sampleAt, toThree, type FlightLog } from "./playback";

const GOLD = 0xdca43c, ORANGE = 0xef792f, EMBER = 0xaf5500, LIGHT = 0xffd27a;

export interface FlightScene { seek: (s: number) => void; resize: () => void; dispose: () => void }

export function createFlightScene(canvas: HTMLCanvasElement, log: FlightLog, rotors: number, armM: number, failed: { motor: number; at: number } | null): FlightScene | null {
  let renderer: THREE.WebGLRenderer;
  try {
    renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
  } catch {
    return null;
  }
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.shadowMap.enabled = true;
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x060504);
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
  scene.environmentIntensity = 0.5;
  const pts = log.pos.map((p) => new THREE.Vector3(...toThree(p)));
  const box = new THREE.Box3().setFromPoints([...pts, ...log.target.map((p) => new THREE.Vector3(...toThree(p)))]);
  const centre = box.getCenter(new THREE.Vector3());
  const span = Math.max(2.5, box.getSize(new THREE.Vector3()).length());

  const sun = new THREE.DirectionalLight(LIGHT, 2.2);
  sun.position.set(centre.x + span, span * 2, centre.z + span * 0.6);
  sun.target.position.copy(centre);
  sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  Object.assign(sun.shadow.camera, { left: -span, right: span, top: span, bottom: -span, far: span * 6 });
  scene.add(sun, sun.target);
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(400, 400), new THREE.MeshStandardMaterial({ color: 0x15110b, roughness: 0.95 }));
  ground.rotation.x = -Math.PI / 2;
  ground.receiveShadow = true;
  const cells = Math.ceil(span * 3);
  const grid = new THREE.GridHelper(cells, cells, EMBER, 0x3a2a14); // 1 m squares
  grid.position.set(Math.round(centre.x), 0.005, Math.round(centre.z));
  scene.add(ground, grid);

  // the flown path grows with time; the whole path stays faintly visible
  const geo = new THREE.BufferGeometry().setFromPoints(pts);
  const full = new THREE.Line(geo, new THREE.LineBasicMaterial({ color: GOLD, transparent: true, opacity: 0.22 }));
  const flownGeo = new THREE.BufferGeometry().setFromPoints(pts);
  const flown = new THREE.Line(flownGeo, new THREE.LineBasicMaterial({ color: ORANGE }));
  scene.add(full, flown);
  const targets = [...new Set(log.target.map((p) => p.join(",")))].map((k) => k.split(",").map(Number));
  for (const p of targets) {
    const m = new THREE.Mesh(new THREE.TorusGeometry(0.12, 0.012, 10, 40), new THREE.MeshBasicMaterial({ color: LIGHT }));
    m.position.set(...toThree(p));
    scene.add(m);
  }

  // inner group in simulation axes (z up); outer group carries the axis change
  const world = new THREE.Group();
  world.rotation.x = -Math.PI / 2;
  const craft = new THREE.Group();
  world.add(craft);
  scene.add(world);
  const metal = (color: number, roughness = 0.35) => new THREE.MeshStandardMaterial({ color, metalness: 0.9, roughness });
  const add = (parent: THREE.Object3D, g: THREE.BufferGeometry, m: THREE.Material) => {
    const mesh = new THREE.Mesh(g, m);
    mesh.castShadow = true;
    parent.add(mesh);
    return mesh;
  };
  const cyl = (r: number, h: number) => new THREE.CylinderGeometry(r, r, h, 28).rotateX(Math.PI / 2);
  add(craft, cyl(armM * 0.3, armM * 0.16), metal(0x2a241b, 0.5));
  add(craft, cyl(armM * 0.18, armM * 0.1), metal(GOLD)).position.z = armM * 0.12;
  const nose = add(craft, new THREE.ConeGeometry(armM * 0.07, armM * 0.2, 20).rotateZ(-Math.PI / 2), metal(ORANGE));
  nose.position.x = armM * 0.38; // body x: the heading
  const props: THREE.Group[] = [], discs: THREE.Mesh[] = [];
  for (let i = 0; i < rotors; i++) {
    const ang = Math.PI / rotors + (2 * Math.PI * i) / rotors, x = armM * Math.cos(ang), y = armM * Math.sin(ang);
    const arm = add(craft, new THREE.BoxGeometry(armM, armM * 0.07, armM * 0.05), metal(0x3a3226, 0.45));
    arm.position.set(x / 2, y / 2, 0);
    arm.rotation.z = ang;
    add(craft, cyl(armM * 0.09, armM * 0.16), metal(GOLD, 0.3)).position.set(x, y, armM * 0.06);
    const prop = new THREE.Group();
    prop.position.set(x, y, armM * 0.16);
    const r = armM * (rotors === 6 ? 0.44 : 0.55);
    add(prop, new THREE.BoxGeometry(2 * r, r * 0.13, 0.004), metal(LIGHT, 0.4));
    const disc = new THREE.Mesh(new THREE.CircleGeometry(r, 48), new THREE.MeshBasicMaterial({ color: GOLD, transparent: true, opacity: 0.14, side: THREE.DoubleSide, depthWrite: false }));
    prop.add(disc);
    craft.add(prop);
    props.push(prop);
    discs.push(disc);
  }

  const camera = new THREE.PerspectiveCamera(42, 16 / 9, 0.02, 600);
  camera.position.copy(centre).add(new THREE.Vector3(span * 0.55, span * 0.4, span * 0.95));
  const controls = new OrbitControls(camera, canvas);
  controls.target.copy(centre);
  controls.maxPolarAngle = Math.PI / 2 - 0.02;
  let now = 0;
  const draw = () => renderer.render(scene, camera);
  controls.addEventListener("change", draw);
  const e = new THREE.Euler(0, 0, 0, "ZYX");
  const seek = (s: number) => {
    now = s;
    const k = sampleAt(log.t, s), p = log.pos[k] ?? [0, 0, 0], a = log.euler[k] ?? [0, 0, 0];
    craft.position.set(p[0] ?? 0, p[1] ?? 0, (p[2] ?? 0) + armM * 0.1);
    const d = Math.PI / 180;
    e.set((a[0] ?? 0) * d, (a[1] ?? 0) * d, (a[2] ?? 0) * d, "ZYX");
    craft.quaternion.setFromEuler(e);
    props.forEach((g, i) => {
      const om = log.omega[k]?.[i] ?? 0;
      // visual spin only: slowed, since true rotor speed would alias at display rates
      g.rotation.z = (i % 2 ? -1 : 1) * s * om * 0.05;
      const mat = discs[i]?.material as THREE.MeshBasicMaterial;
      const dead = failed !== null && failed.motor === i && now >= failed.at;
      mat.opacity = dead ? 0 : Math.min(0.32, om / 3000);
    });
    flownGeo.setDrawRange(0, k + 1);
    draw();
  };
  const resize = () => {
    const w = canvas.clientWidth || 960, h = canvas.clientHeight || 540;
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    draw();
  };
  resize();
  controls.update();
  seek(0);
  return {
    seek, resize,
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
