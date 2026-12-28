/**
 * A single CAD part in WebGL (Directive #3 step 2): the engine's own triangles (geometry.cad_*
 * `buffers`, metres, Z up), orbit to rotate, wheel to zoom. Nothing is drawn that the engine did not
 * compute; the shading is for display only. Loaded on demand with three.js (its own chunk).
 */
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { remote } from "../viewer/orbit";
import { decode } from "./buffers";
import { power } from "../render3d/power";

export interface PartBuffers {
  encoding: string;
  positions: string;
  normals: string;
  indices: string;
}

export class PartViewer {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera = new THREE.PerspectiveCamera(35, 1, 1e-4, 100);
  private controls: OrbitControls;
  private resize: ResizeObserver | null = null;
  private frame = 0;
  readonly triangles: number;

  constructor(private host: HTMLElement, buffers: PartBuffers) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
    this.renderer.setPixelRatio(power.pixelRatio);
    this.renderer.setClearColor(0x0b0a09, 1);
    host.appendChild(this.renderer.domElement);

    const d = decode(buffers);
    this.triangles = d.indices.length / 3;
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(d.positions, 3));
    geo.setAttribute("normal", new THREE.BufferAttribute(d.normals, 3));
    geo.setIndex(new THREE.BufferAttribute(d.indices, 1));
    geo.computeBoundingBox();
    const mesh = new THREE.Mesh(
      geo,
      new THREE.MeshStandardMaterial({ color: 0xb9b3aa, metalness: 0.55, roughness: 0.42 }),
    );
    const edges = new THREE.LineSegments(
      new THREE.EdgesGeometry(geo, 25),
      new THREE.LineBasicMaterial({ color: 0xdca43c, transparent: true, opacity: 0.55 }),
    );
    // scene coordinates are Z up; three.js is Y up
    const root = new THREE.Group();
    root.rotation.x = -Math.PI / 2;
    root.add(mesh, edges);
    const box = geo.boundingBox ?? new THREE.Box3();
    const centre = box.getCenter(new THREE.Vector3());
    root.position.set(-centre.x, -centre.z, centre.y);
    this.scene.add(root);

    this.scene.add(new THREE.HemisphereLight(0xfff3e2, 0x1a1106, 1.1));
    const key = new THREE.DirectionalLight(0xfff3e2, 2.2);
    key.position.set(1, 2, 1.5);
    this.scene.add(key);

    const size = box.getSize(new THREE.Vector3()).length() || 1;
    this.camera.near = size / 1000;
    this.camera.far = size * 100;
    this.camera.position.set(size * 0.9, size * 0.75, size * 1.05);
    this.camera.updateProjectionMatrix();
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    remote(this.controls);
    this.controls.enableDamping = true;
    this.controls.minDistance = size * 0.3;
    this.controls.maxDistance = size * 6;
    this.controls.addEventListener("change", () => this.request());

    this.resize = typeof ResizeObserver === "function" ? new ResizeObserver(() => this.fit()) : null;
    this.resize?.observe(host);
    this.fit();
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

  /** Draws only when something changed (damping keeps drawing until it settles). */
  private request(): void {
    if (this.frame) return;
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
      const mat = m.material as THREE.Material | THREE.Material[] | undefined;
      (Array.isArray(mat) ? mat : mat ? [mat] : []).forEach((x) => x.dispose());
    });
    this.renderer.dispose();
    this.renderer.domElement.remove();
  }
}
