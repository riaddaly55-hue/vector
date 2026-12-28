/**
 * A forge FEA result in WebGL: the surface of the solved mesh (mm, Z up), coloured by von Mises
 * stress or displacement, deformed by the engine's displacements times a scale the user picks.
 * Mode shapes oscillate (normalised; amplitude is arbitrary for an eigenmode). Loaded on demand.
 */
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { remote } from "../viewer/orbit";
import { colours, creases, norms, type DecodedFea } from "./feaMath";
import { power } from "../render3d/power";

const srgbToLinear = (c: number) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);

export class FeaViewer {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera = new THREE.PerspectiveCamera(35, 1, 0.1, 1e5);
  private controls: OrbitControls;
  private resize: ResizeObserver | null = null;
  private frame = 0;
  private anim = 0;
  private geo = new THREE.BufferGeometry();
  private base: Float32Array;
  private field: Float32Array | null = null;
  private scale = 0;
  private oscillate = false;
  private wire: THREE.LineSegments;
  private edges: THREE.LineSegments;
  private marker: THREE.Group;
  private marked = 0; // index of the marked vertex in the packed positions
  private markAt: [number, number, number] = [0, 0, 0];

  constructor(
    private host: HTMLElement,
    d: DecodedFea,
    /** the model stands on its z axis but works lying down: z to the right, x up */
    lying = false,
  ) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
    this.renderer.setPixelRatio(power.pixelRatio);
    this.renderer.setClearColor(0x0b0a09, 1);
    host.appendChild(this.renderer.domElement);

    this.base = d.positions;
    this.geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(this.base), 3));
    this.geo.setAttribute("color", new THREE.BufferAttribute(new Float32Array(this.base.length).fill(0.6), 3));
    this.geo.setIndex(new THREE.BufferAttribute(d.indices, 1));
    this.geo.computeVertexNormals();
    const root = new THREE.Group();
    if (lying) root.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(new THREE.Vector3(0, 1, 0), new THREE.Vector3(0, 0, 1), new THREE.Vector3(1, 0, 0)));
    else root.rotation.x = -Math.PI / 2; // engine is Z up, three.js is Y up
    root.add(new THREE.Mesh(this.geo, new THREE.MeshLambertMaterial({ vertexColors: true, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 })));
    // the edges of the part, on the deformed shape: they share its positions
    const edges = new THREE.BufferGeometry();
    edges.setAttribute("position", this.geo.getAttribute("position"));
    edges.setIndex(new THREE.BufferAttribute(creases(d.positions, d.indices, 30), 1));
    this.edges = new THREE.LineSegments(edges, new THREE.LineBasicMaterial({ color: 0x140c04 }));
    this.edges.frustumCulled = false; // it moves with the deformation
    root.add(this.edges);
    // the unloaded shape as pale edges only: a filled ghost over the part could be read as stress
    const ref = new THREE.BufferGeometry();
    ref.setAttribute("position", new THREE.BufferAttribute(this.base, 3));
    ref.setIndex(edges.getIndex());
    root.add(new THREE.LineSegments(ref, new THREE.LineBasicMaterial({ color: 0xdca43c, transparent: true, opacity: 0.5 })));
    // mesh lines: the edges of the solved elements, sharing the deformed positions
    const lines = new THREE.BufferGeometry();
    lines.setAttribute("position", this.geo.getAttribute("position"));
    lines.setIndex(new THREE.BufferAttribute(d.lines, 1));
    this.wire = new THREE.LineSegments(lines, new THREE.LineBasicMaterial({ color: 0x140c04, transparent: true, opacity: 0.55 }));
    this.wire.visible = false;
    this.wire.frustumCulled = false;
    root.add(this.wire);
    // the max-stress marker: a ring and a stem, sized to the model
    this.marker = new THREE.Group();
    this.marker.visible = false;
    root.add(this.marker);
    this.scene.add(root);
    // mostly ambient light: the colours carry the data, shading only hints at the shape
    this.scene.add(new THREE.AmbientLight(0xffffff, 2.3));
    const key = new THREE.DirectionalLight(0xffffff, 0.7);
    key.position.set(1, 2, 1.5);
    this.scene.add(key);

    const box = new THREE.Box3().setFromObject(root);
    const centre = box.getCenter(new THREE.Vector3());
    const size = box.getSize(new THREE.Vector3()).length() || 1;
    this.camera.near = size / 1000;
    this.camera.far = size * 100;
    // fit the bounding sphere in the (narrower) horizontal field of view, from above and in front
    const fit = (size / 2 / Math.sin(((this.camera.fov / 2) * Math.PI) / 180)) * 1.05;
    const dir = new THREE.Vector3(0.25, 0.6, 1).normalize().multiplyScalar(fit);
    this.camera.position.copy(centre).add(dir);
    this.camera.updateProjectionMatrix();
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    remote(this.controls);
    this.controls.target.copy(centre);
    this.controls.enableDamping = true;
    this.controls.minDistance = size * 0.1;
    this.controls.maxDistance = size * 6;
    this.controls.addEventListener("change", () => this.request());

    this.resize = typeof ResizeObserver === "function" ? new ResizeObserver(() => this.fit()) : null;
    this.resize?.observe(host);
    this.fit();
    if (lying) {
      // a long low model: its length fills the width
      const half = Math.tan(((this.camera.fov / 2) * Math.PI) / 180) * this.camera.aspect;
      const far = box.getSize(new THREE.Vector3()).x / 2 / half;
      this.camera.position.copy(centre).add(new THREE.Vector3(0.3, 0.35, 1).normalize().multiplyScalar(far * 1.25));
    } else this.frameFor(this.camera.aspect);
  }

  /** Show or hide the mesh lines of the solved surface. */
  setMeshLines(on: boolean): void {
    this.wire.visible = on;
    this.request();
  }

  /** Mark a point of the model (mm, Z up), e.g. the peak stress; null hides the marker. */
  setMarker(at: [number, number, number] | null): void {
    this.marker.clear();
    this.marker.visible = at !== null;
    if (at) {
      this.geo.computeBoundingSphere();
      const r = (this.geo.boundingSphere?.radius ?? 100) * 0.04;
      const mat = new THREE.MeshBasicMaterial({ color: 0xfff1c9, depthTest: false });
      const ring = new THREE.Mesh(new THREE.TorusGeometry(r, r * 0.18, 8, 32), mat);
      const dot = new THREE.Mesh(new THREE.SphereGeometry(r * 0.35, 16, 12), mat);
      ring.renderOrder = dot.renderOrder = 10;
      this.marker.add(ring, dot);
      // it belongs to the nearest point of the mesh and moves with it
      let best = Infinity;
      for (let i = 0; i < this.base.length; i += 3) {
        const d = (this.base[i]! - at[0]) ** 2 + (this.base[i + 1]! - at[1]) ** 2 + (this.base[i + 2]! - at[2]) ** 2;
        if (d < best) [best, this.marked] = [d, i];
      }
      this.markAt = at;
      this.placeMarker(1);
    }
    this.request();
  }

  private placeMarker(phase: number): void {
    const f = this.field, s = this.scale * phase, i = this.marked;
    this.marker.position.set(...this.markAt);
    if (f) this.marker.position.add(new THREE.Vector3(f[i]! * s, f[i + 1]! * s, f[i + 2]! * s));
  }

  private draw(): void {
    // the ring looks at the camera from every side
    this.marker.parent!.getWorldQuaternion(this.marker.quaternion).invert().multiply(this.camera.quaternion);
    this.renderer.render(this.scene, this.camera);
  }

  /** Colour by a scalar per vertex over [lo, hi]. */
  setColours(values: Float32Array, lo: number, hi: number): void {
    // the ramp is sRGB; three.js shades in linear space and converts back on output
    const c = colours(values, lo, hi);
    for (let i = 0; i < c.length; i++) c[i] = srgbToLinear(c[i]!);
    (this.geo.getAttribute("color") as THREE.BufferAttribute).copyArray(c).needsUpdate = true;
    this.request();
  }

  /** Deform by `field` (packed xyz, mm) times `scale`; a mode shape oscillates when `oscillate`. */
  setDeformation(field: Float32Array | null, scale: number, oscillate = false): void {
    this.field = field;
    this.scale = scale;
    this.oscillate = oscillate && !(typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches);
    cancelAnimationFrame(this.anim);
    this.anim = 0;
    if (this.oscillate && field) {
      const tick = (ms: number) => {
        this.apply(Math.sin(ms / 400));
        this.anim = requestAnimationFrame(tick);
      };
      this.anim = requestAnimationFrame(tick);
    } else this.apply(1);
  }

  /** Colour a mode by its displacement magnitude (normalised to 1). */
  colourByMagnitude(field: Float32Array): void {
    this.setColours(norms(field), 0, 1);
  }

  private apply(phase: number): void {
    const pos = this.geo.getAttribute("position") as THREE.BufferAttribute;
    const arr = pos.array as Float32Array;
    const f = this.field;
    const s = this.scale * phase;
    for (let i = 0; i < arr.length; i++) arr[i] = this.base[i]! + (f ? f[i]! * s : 0);
    pos.needsUpdate = true;
    this.geo.computeVertexNormals();
    this.placeMarker(phase);
    this.draw();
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

  /** Move the camera back along its view line so the model also fits a narrow canvas. */
  private frameFor(aspect: number): void {
    if (aspect >= 1) return;
    const off = this.camera.position.clone().sub(this.controls.target);
    this.camera.position.copy(this.controls.target).add(off.multiplyScalar(1 / Math.max(aspect, 0.4)));
  }

  private request(): void {
    if (this.frame || !this.controls) return;
    this.frame = requestAnimationFrame(() => {
      this.frame = 0;
      const moving = this.controls.update();
      this.draw();
      if (moving) this.request();
    });
  }

  dispose(): void {
    cancelAnimationFrame(this.frame);
    cancelAnimationFrame(this.anim);
    this.resize?.disconnect();
    this.controls.dispose();
    this.scene.traverse((o) => {
      const m = o as THREE.Mesh;
      m.geometry?.dispose();
      const mat = m.material as THREE.Material | THREE.Material[] | undefined;
      (Array.isArray(mat) ? mat : mat ? [mat] : []).forEach((x) => x.dispose());
    });
    this.renderer.dispose();
    this.renderer.forceContextLoss();
    this.renderer.domElement.remove();
  }
}
