/**
 * A forge CAD assembly in WebGL: one mesh per instance from the engine's own tessellation (mm, Z up),
 * placed with the engine's joint formula (assemblyMath.ts). Moving a joint re-places the parts; no
 * geometry is invented here. Loaded on demand with three.js.
 */
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { remote } from "../viewer/orbit";
import { decodeMesh, placements, type InlineMesh, type InstanceInfo, type JointInfo, type Mat4 } from "./assemblyMath";
import { power } from "../render3d/power";

export interface ViewerPart {
  name: string;
  mesh: InlineMesh | null;
  color: string | null;
}

function toMatrix(m: Mat4): THREE.Matrix4 {
  const out = new THREE.Matrix4();
  out.set(
    m[0]![0]!, m[0]![1]!, m[0]![2]!, m[0]![3]!,
    m[1]![0]!, m[1]![1]!, m[1]![2]!, m[1]![3]!,
    m[2]![0]!, m[2]![1]!, m[2]![2]!, m[2]![3]!,
    0, 0, 0, 1,
  );
  return out;
}

export class AssemblyViewer {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera = new THREE.PerspectiveCamera(35, 1, 0.1, 1e5);
  private controls: OrbitControls;
  private resize: ResizeObserver | null = null;
  private frame = 0;
  private root = new THREE.Group();
  private groups = new Map<string, THREE.Group>();
  /** where each part moves to when the model is taken apart (mm, engine axes) */
  private apart = new Map<string, THREE.Vector3>();
  private amount = 0;
  private values: Record<string, number> = {};
  private raf = 0;

  constructor(
    private host: HTMLElement,
    parts: ViewerPart[],
    private instances: InstanceInfo[],
    private joints: JointInfo[],
  ) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
    this.renderer.setPixelRatio(power.pixelRatio);
    this.renderer.setClearColor(0x0b0a09, 1);
    host.appendChild(this.renderer.domElement);

    this.root.rotation.x = -Math.PI / 2; // engine is Z up, three.js is Y up
    for (const p of parts) {
      const g = new THREE.Group();
      g.matrixAutoUpdate = false;
      if (p.mesh) {
        const d = decodeMesh(p.mesh);
        const geo = new THREE.BufferGeometry();
        geo.setAttribute("position", new THREE.BufferAttribute(d.positions, 3));
        geo.setIndex(new THREE.BufferAttribute(d.indices, 1));
        geo.computeVertexNormals();
        const color = new THREE.Color(p.color && /^#[0-9a-f]{6}$/i.test(p.color) ? p.color : "#b9b3aa");
        g.add(
          new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color, metalness: 0.45, roughness: 0.45, flatShading: false })),
          new THREE.LineSegments(
            new THREE.EdgesGeometry(geo, 30),
            new THREE.LineBasicMaterial({ color: 0xdca43c, transparent: true, opacity: 0.35 }),
          ),
        );
      }
      g.name = p.name;
      this.groups.set(p.name, g);
      this.root.add(g);
    }
    this.scene.add(this.root);
    this.scene.add(new THREE.HemisphereLight(0xfff3e2, 0x1a1106, 1.1));
    const key = new THREE.DirectionalLight(0xfff3e2, 2.2);
    key.position.set(1, 2, 1.5);
    this.scene.add(key);

    this.setJoints({});
    this.spread();
    const box = new THREE.Box3().setFromObject(this.root);
    const centre = box.getCenter(new THREE.Vector3());
    const size = box.getSize(new THREE.Vector3()).length() || 1;
    this.camera.near = size / 1000;
    this.camera.far = size * 100;
    this.camera.position.set(centre.x + size * 0.9, centre.y + size * 0.6, centre.z + size * 1.0);
    this.camera.updateProjectionMatrix();
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    remote(this.controls, { explode: (amount) => this.explode(amount) });
    this.controls.target.copy(centre);
    this.controls.enableDamping = true;
    this.controls.minDistance = size * 0.2;
    this.controls.maxDistance = size * 6;
    this.controls.addEventListener("change", () => this.request());

    this.resize = typeof ResizeObserver === "function" ? new ResizeObserver(() => this.fit()) : null;
    this.resize?.observe(host);
    this.fit();
  }

  /** Re-place every part for the given joint values (degrees, or spec units for prismatic joints). */
  setJoints(values: Record<string, number>): void {
    this.values = values;
    const world = placements(this.instances, this.joints, values);
    for (const [name, g] of this.groups) {
      const m = world[name];
      if (m) g.matrix.copy(toMatrix(m));
      const off = this.apart.get(name);
      if (off && this.amount > 0) g.matrix.premultiply(new THREE.Matrix4().makeTranslation(off.x * this.amount, off.y * this.amount, off.z * this.amount));
      g.matrixWorldNeedsUpdate = true;
    }
    this.request();
  }

  /** Parts in the order of the chain move away from the first one, far enough to stand clear of each other. */
  private spread(): void {
    this.root.updateMatrixWorld(true);
    const all = new THREE.Box3().setFromObject(this.root), middle = all.getCenter(new THREE.Vector3()), size = all.getSize(new THREE.Vector3()).length() || 1;
    for (const [name, g] of this.groups) {
      const box = new THREE.Box3().setFromObject(g);
      if (box.isEmpty()) continue;
      const d = box.getCenter(new THREE.Vector3()).sub(middle);
      if (d.length() < size * 0.01) d.set(0, 0, size * 0.12);
      // the root turns the engine's axes (Z up) into the scene's (Y up): back again
      this.apart.set(name, new THREE.Vector3(d.x, -d.z, d.y).multiplyScalar(0.7));
    }
  }

  /** 0 assembled … 1 apart, moving there in half a second. */
  explode(amount: number): void {
    const from = this.amount, t0 = performance.now();
    cancelAnimationFrame(this.raf);
    const step = () => {
      const k = Math.min(1, (performance.now() - t0) / 500);
      this.amount = from + (amount - from) * k * k * (3 - 2 * k);
      this.setJoints(this.values);
      if (k < 1) this.raf = requestAnimationFrame(step);
    };
    this.raf = requestAnimationFrame(step);
  }

  private fit(): void {
    const w = Math.max(1, this.host.clientWidth);
    const h = Math.max(1, this.host.clientHeight);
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
    cancelAnimationFrame(this.raf);
    this.resize?.disconnect();
    this.controls.dispose();
    this.scene.traverse((o) => {
      const m = o as THREE.Mesh;
      m.geometry?.dispose();
      const mat = m.material as THREE.Material | THREE.Material[] | undefined;
      (Array.isArray(mat) ? mat : mat ? [mat] : []).forEach((x) => x.dispose());
    });
    this.renderer.dispose();
    this.renderer.forceContextLoss(); // free the WebGL context now, not at garbage collection
    this.renderer.domElement.remove();
  }
}
