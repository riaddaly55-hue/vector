/**
 * Cinematic concept scenes for the fiction-to-feasibility analyzer (Directive #6 M9).
 *
 * A three.js PBR scene per principle category: an image-based environment, ACES tone mapping,
 * soft shadows, fog, emissive parts with bloom, and a slow camera move. Scene parameters come
 * from the analysis (intensity, fan count and so on), and the geometry is generic and original.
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
  const k = Math.max(0.3, Math.min(1, Number(s.intensity ?? 0.8)));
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
    const c = new THREE.Mesh(new THREE.TorusGeometry(0.13, 0.022, 16, 40), metal(0xb87333, 0.3));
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
  return {
    root, camera: [1.9, 1.15, 2.2], target: [0, 0.32, 0],
    animate: (t) => {
      plasma.rotation.z = t * 0.9;
      coils.rotation.y = t * 0.05;
      (core.material as THREE.MeshStandardMaterial).emissiveIntensity = 2.5 * k * (0.85 + 0.15 * Math.sin(t * 6));
      p.rotation.y = t * 0.2;
    },
  };
}

function ductedFan(blades: number): { g: THREE.Group; rotor: THREE.Group } {
  const g = new THREE.Group();
  const duct = new THREE.Mesh(new THREE.CylinderGeometry(0.3, 0.27, 0.42, 64, 1, true), new THREE.MeshStandardMaterial({ color: 0x15120e, metalness: 0.6, roughness: 0.35, side: THREE.DoubleSide }));
  g.add(duct);
  const lip = new THREE.Mesh(new THREE.TorusGeometry(0.3, 0.025, 16, 64), metal(GOLD, 0.25));
  lip.rotation.x = Math.PI / 2;
  lip.position.y = 0.21;
  g.add(lip);
  const rotor = new THREE.Group();
  const hub = new THREE.Mesh(new THREE.ConeGeometry(0.07, 0.16, 32), metal(GOLD, 0.2));
  hub.position.y = 0.08;
  rotor.add(hub);
  for (let i = 0; i < blades; i++) {
    const b = new THREE.Mesh(new THREE.BoxGeometry(0.22, 0.012, 0.06), metal(0x8a7a60, 0.35));
    b.position.x = 0.14;
    b.rotation.x = 0.4;
    const arm = new THREE.Group();
    arm.add(b);
    arm.rotation.y = (i / blades) * Math.PI * 2;
    rotor.add(arm);
  }
  rotor.position.y = 0.05;
  g.add(rotor);
  const exhaust = new THREE.Mesh(new THREE.CylinderGeometry(0.26, 0.5, 1.6, 48, 1, true), additive(ORANGE, 0.07));
  exhaust.position.y = -1.0;
  g.add(exhaust);
  const ring = new THREE.Mesh(new THREE.TorusGeometry(0.255, 0.012, 12, 64), glow(ORANGE, 3));
  ring.rotation.x = Math.PI / 2;
  ring.position.y = -0.2;
  g.add(ring);
  return { g, rotor };
}

function flight(_s: RenderSpec, rand: () => number): Built {
  const root = new THREE.Group();
  const frame = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.8, 0.2), metal(0x3a3024, 0.35));
  frame.position.set(0, 1.75, 0);
  root.add(frame);
  const spine = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.9, 0.06), metal(GOLD, 0.25));
  spine.position.set(0, 1.75, 0.13);
  root.add(spine);
  for (const y of [1.5, 2.0]) {
    const strap = new THREE.Mesh(new THREE.TorusGeometry(0.2, 0.025, 12, 48, Math.PI), dark(0.7));
    strap.position.set(0, y, -0.12);
    strap.rotation.set(Math.PI / 2, 0, 0);
    root.add(strap);
  }
  const rotors: THREE.Group[] = [];
  for (const side of [-1, 1]) {
    const { g, rotor } = ductedFan(7);
    g.position.set(side * 0.55, 1.65, 0);
    root.add(g);
    rotors.push(rotor);
    const arm = new THREE.Mesh(new THREE.BoxGeometry(0.2, 0.06, 0.08), metal(GOLD, 0.3));
    arm.position.set(side * 0.32, 1.75, 0);
    root.add(arm);
  }
  const dust = sparks(900, rand, [3.2, 0.35, 2.2], EMBER, 0.02);
  root.add(dust);
  const light = new THREE.PointLight(ORANGE, 4, 5, 2);
  light.position.set(0, 0.6, 0);
  root.add(light);
  return {
    root, camera: [2.5, 2.0, 3.2], target: [0, 1.5, 0],
    animate: (t) => {
      for (const r of rotors) r.rotation.y = t * 40;
      root.position.y = 0.04 * Math.sin(t * 1.3);
      dust.rotation.y = t * 0.15;
      dust.scale.setScalar(1 + 0.04 * Math.sin(t * 3));
    },
  };
}

function protective(_s: RenderSpec, rand: () => number): Built {
  const root = new THREE.Group();
  const n = 13;
  const hex = new THREE.CylinderGeometry(0.1, 0.1, 0.05, 6);
  const tiles = new THREE.InstancedMesh(hex, metal(0x6b5a3e, 0.4), n * n);
  const healing = new THREE.InstancedMesh(hex, glow(ORANGE, 2.5), n * n);
  const m = new THREE.Matrix4();
  const q = new THREE.Quaternion();
  let a = 0, b = 0;
  const crack = (x: number) => 0.18 * Math.sin(x * 3.1) + 0.06 * Math.sin(x * 9.0);
  for (let i = 0; i < n; i++) {
    for (let j = 0; j < n; j++) {
      const x = (i - n / 2) * 0.175 + (j % 2) * 0.0875;
      const z = (j - n / 2) * 0.152;
      const bend = -0.35 * x * x;
      q.setFromEuler(new THREE.Euler(Math.PI / 2, 0.7 * x, 0));
      m.compose(new THREE.Vector3(x, 1.0 + z, bend), q, new THREE.Vector3(1, 1, 1 + 0.2 * rand()));
      if (Math.abs(z - crack(x)) < 0.09) healing.setMatrixAt(b++, m);
      else tiles.setMatrixAt(a++, m);
    }
  }
  tiles.count = a;
  healing.count = b;
  root.add(tiles, healing);
  const capsules = sparks(260, rand, [2.1, 2.0, 0.3], LIGHT, 0.018);
  capsules.position.set(0, 0.0, 0.08);
  root.add(capsules);
  const light = new THREE.PointLight(ORANGE, 3, 3, 2);
  light.position.set(0, 1.0, 0.5);
  root.add(light);
  return {
    root, camera: [1.6, 1.3, 3.1], target: [0, 1.0, 0],
    animate: (t) => {
      (healing.material as THREE.MeshStandardMaterial).emissiveIntensity = 1.5 + 1.2 * (0.5 + 0.5 * Math.sin(t * 2));
      capsules.rotation.z = Math.sin(t * 0.3) * 0.05;
    },
  };
}

function adhesiveFibre(_s: RenderSpec, rand: () => number): Built {
  const root = new THREE.Group();
  const wall = new THREE.Mesh(new THREE.BoxGeometry(0.1, 2.4, 1.6), new THREE.MeshStandardMaterial({ color: 0x17140f, metalness: 0.1, roughness: 0.85 }));
  wall.position.set(-1.2, 1.5, 0);
  root.add(wall);
  const pad = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.5, 0.5), metal(GOLD, 0.3));
  pad.position.set(-1.12, 1.8, 0);
  root.add(pad);
  // micro-pillar contact array (gecko-like setae), magnified
  const pillars = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.008, 0.012, 0.05, 8), glow(ORANGE, 1.6), 400);
  const m = new THREE.Matrix4();
  let k = 0;
  for (let i = 0; i < 20; i++) {
    for (let j = 0; j < 20; j++) {
      m.makeRotationZ(Math.PI / 2);
      m.setPosition(-1.165, 1.57 + i * 0.024, -0.23 + j * 0.024);
      pillars.setMatrixAt(k++, m);
    }
  }
  root.add(pillars);
  // a twisted fibre bundle hanging from the pad: material and attachment only
  const curve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(-1.08, 1.8, 0), new THREE.Vector3(-0.6, 1.55, 0.1), new THREE.Vector3(0.0, 1.2, 0.05),
    new THREE.Vector3(0.5, 0.75, -0.05), new THREE.Vector3(0.8, 0.25, 0),
  ]);
  const strands = new THREE.Group();
  for (let i = 0; i < 7; i++) {
    const a = (i / 7) * Math.PI * 2;
    const pts = curve.getPoints(80).map((p, idx) => {
      const tw = idx * 0.35 + a;
      return new THREE.Vector3(p.x, p.y + 0.012 * Math.cos(tw), p.z + 0.012 * Math.sin(tw));
    });
    const tube = new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 160, 0.006, 8), metal(i % 2 ? LIGHT : GOLD, 0.25));
    strands.add(tube);
  }
  root.add(strands);
  const strain = new THREE.Mesh(new THREE.TubeGeometry(curve, 160, 0.03, 12), additive(ORANGE, 0.12));
  root.add(strain);
  const weight = new THREE.Mesh(new THREE.BoxGeometry(0.3, 0.3, 0.3), dark(0.4));
  weight.position.set(0.8, 0.1, 0);
  root.add(weight);
  root.add(sparks(150, rand, [2.5, 2.4, 1.5], LIGHT, 0.01));
  const light = new THREE.PointLight(ORANGE, 2.5, 3, 2);
  light.position.set(-0.8, 1.8, 0.4);
  root.add(light);
  return {
    root, camera: [2.2, 1.7, 3.6], target: [-0.2, 1.0, 0],
    animate: (t) => {
      (strain.material as THREE.MeshBasicMaterial).opacity = 0.08 + 0.06 * (0.5 + 0.5 * Math.sin(t * 2.4));
      (pillars.material as THREE.MeshStandardMaterial).emissiveIntensity = 1.2 + 0.6 * Math.sin(t * 3);
    },
  };
}

function display(_s: RenderSpec, rand: () => number): Built {
  const root = new THREE.Group();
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
  const cone = new THREE.Mesh(new THREE.CylinderGeometry(0.42, 0.46, 0.9, 64, 1, true), additive(ORANGE, 0.025));
  cone.position.y = 0.58;
  root.add(cone);
  // the floating image: a point-cloud object with a wire shell
  const pts = new THREE.IcosahedronGeometry(0.28, 4);
  const cloud = new THREE.Points(pts, new THREE.PointsMaterial({ color: LIGHT, size: 0.012, transparent: true, opacity: 0.9, blending: THREE.AdditiveBlending, depthWrite: false }));
  cloud.position.y = 0.95;
  root.add(cloud);
  const wire = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.IcosahedronGeometry(0.33, 1)), new THREE.LineBasicMaterial({ color: ORANGE, transparent: true, opacity: 0.55, blending: THREE.AdditiveBlending }));
  wire.position.y = 0.95;
  root.add(wire);
  // gesture markers: rings where tracked fingertips meet the image
  const rings: THREE.Mesh[] = [];
  for (let i = 0; i < 3; i++) {
    const r = new THREE.Mesh(new THREE.TorusGeometry(0.05 + i * 0.012, 0.004, 8, 48), glow(LIGHT, 1.5));
    r.position.set(0.42, 1.0 + i * 0.07, 0.15);
    r.rotation.y = 1.2;
    root.add(r);
    rings.push(r);
  }
  root.add(sparks(300, rand, [2, 1.6, 2], EMBER, 0.012));
  const light = new THREE.PointLight(ORANGE, 1.2, 3, 2);
  light.position.set(0, 0.95, 0);
  root.add(light);
  return {
    root, camera: [2.0, 1.35, 2.5], target: [0, 0.7, 0],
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
  const composer = new EffectComposer(renderer);
  composer.setSize(w, h);
  composer.addPass(new RenderPass(scene, camera));
  composer.addPass(new UnrealBloomPass(new THREE.Vector2(w, h), 0.55, 0.45, 0.85));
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
