/**
 * The V.E.C.T.O.R. studio renderer (Directive #5 item D): physically based materials, an image-based
 * studio environment, soft shadows, ambient occlusion (GTAO), bloom for emissive parts, ACES tone mapping
 * and an optional depth of field, over geometry produced by the CAD engine (GLB from the forge worker, mm,
 * Z up). It renders on demand (only when something changed) so a large static model costs nothing idle;
 * continuous rendering is used while the camera moves or an animation plays.
 *
 * Nothing here invents geometry: every mesh comes from the engine's tessellation. Display aids (feature
 * edges, section plane, explode offsets, hologram look) only change how that geometry is drawn.
 */
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { GTAOPass } from "three/examples/jsm/postprocessing/GTAOPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
import { BokehPass } from "three/examples/jsm/postprocessing/BokehPass.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import { ShaderPass } from "three/examples/jsm/postprocessing/ShaderPass.js";
import { material } from "./materials";
import { faceInfo, faceRegion, faceRegions, nearestEdge, type EdgeInfo, type FaceInfo, type Vec3 } from "./brep";

export type Look = "studio" | "hologram" | "clay";
export type SelectMode = "part" | "face" | "edge";

/** A B-rep face or edge picked on the model, measured in the model frame (mm, Z up). */
export interface BrepPick {
  mode: "face" | "edge";
  node: string;
  face: FaceInfo;
  edge: EdgeInfo | null;
  /** the face centroid and normal (planar faces) or the clicked point, in the model frame */
  point: Vec3;
  normal: Vec3 | null;
  /** the same face in the frame of ``node`` (its home pose): what a mate is stored in */
  local: { point: Vec3; centroid: Vec3; normal: Vec3 | null };
}

const PICK_FACE = new THREE.MeshBasicMaterial({ color: 0xffa630, transparent: true, opacity: 0.55, depthTest: true, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2, side: THREE.DoubleSide, toneMapped: false });
const PICK_EDGE = new THREE.LineBasicMaterial({ color: 0xffb347, depthTest: false, toneMapped: false });

export interface RenderOptions {
  ao: boolean;
  bloom: boolean;
  dof: boolean;
  shadows: boolean;
  edges: boolean;
  look: Look;
  exposure: number;
}

export interface PartInfo {
  name: string;
  part: string;
  material: string;
  triangles: number;
  extras: Record<string, unknown>;
}

export const DEFAULT_OPTIONS: RenderOptions = {
  ao: true, bloom: true, dof: false, shadows: true, edges: false, look: "studio", exposure: 1.0,
};

const HOLO = new THREE.Color("#ffb347");

export class StudioRenderer {
  readonly renderer: THREE.WebGLRenderer;
  readonly scene = new THREE.Scene();
  readonly camera = new THREE.PerspectiveCamera(30, 1, 1, 1e6);
  readonly controls: OrbitControls;
  /** model root: mm, Z up (rotated into three.js Y up) */
  readonly root = new THREE.Group();
  private composer!: EffectComposer;
  private gtao!: GTAOPass;
  private bloom!: UnrealBloomPass;
  private bokeh!: BokehPass;
  private key = new THREE.DirectionalLight(0xfff6ea, 2.6);
  private ground: THREE.Mesh;
  private edges = new THREE.Group();
  private resize: ResizeObserver | null = null;
  private dirty = true;
  private raf = 0;
  private moving = false;
  private disposed = false;
  private frameTimes: number[] = [];
  private opts: RenderOptions = { ...DEFAULT_OPTIONS };
  private nodes = new Map<string, THREE.Object3D>();
  private base = new Map<string, THREE.Matrix4>();
  private explodeDir = new Map<string, THREE.Vector3>();
  /** library parts mated to a node: children of that node, so they follow its joint and explode */
  private hosted = new Map<string, THREE.Group>();
  private faceCache = new WeakMap<THREE.BufferGeometry, FaceInfo[]>();
  private explode = 0;
  private section: THREE.Plane | null = null;
  private selected: string | null = null;
  private radius = 100;
  private center = new THREE.Vector3();
  onFrame: ((fps: number) => void) | null = null;
  onSelect: ((name: string | null) => void) | null = null;
  /** called with the measured face or edge after a click in face / edge mode */
  onPickBrep: ((p: BrepPick | null) => void) | null = null;
  selectMode: SelectMode = "part";
  private overlay: THREE.Object3D | null = null;
  private turntable = 0;

  constructor(private host: HTMLElement, opts: Partial<RenderOptions> = {}) {
    this.opts = { ...this.opts, ...opts };
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, preserveDrawingBuffer: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = this.opts.exposure;
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.renderer.localClippingEnabled = true;
    this.renderer.setClearColor(0x0a0908, 1);
    host.appendChild(this.renderer.domElement);
    this.renderer.domElement.style.display = "block";

    const pmrem = new THREE.PMREMGenerator(this.renderer);
    this.scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    this.scene.environmentIntensity = 0.55;
    pmrem.dispose();
    this.scene.background = new THREE.Color(0x0a0908);
    this.scene.fog = new THREE.Fog(0x0a0908, 1e5, 1e6);

    this.key.castShadow = true;
    this.key.shadow.mapSize.set(2048, 2048);
    this.key.shadow.radius = 9;
    this.key.shadow.blurSamples = 16;
    this.key.shadow.bias = -0.0004;
    this.key.shadow.normalBias = 0.02;
    this.scene.add(this.key, this.key.target);
    const rim = new THREE.DirectionalLight(0xffe2c0, 0.9);
    rim.position.set(-1, 0.6, -1.2);
    const fill = new THREE.HemisphereLight(0xfff1e0, 0x1a1410, 0.25);
    this.scene.add(rim, fill);

    this.ground = new THREE.Mesh(
      new THREE.CircleGeometry(1, 96),
      new THREE.MeshStandardMaterial({ color: 0x0b0908, roughness: 0.88, metalness: 0.0, envMapIntensity: 0.22 }),
    );
    this.ground.rotation.x = -Math.PI / 2;
    this.ground.receiveShadow = true;
    this.scene.add(this.ground);

    this.root.rotation.x = -Math.PI / 2;
    this.scene.add(this.root, this.edges);

    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.08;
    this.controls.addEventListener("start", () => { this.moving = true; this.kick(); });
    this.controls.addEventListener("end", () => { this.moving = false; });
    this.controls.addEventListener("change", () => this.invalidate());

    this.buildComposer(THREE.HalfFloatType, 0);
    this.applyOptions();

    this.renderer.domElement.addEventListener("pointerdown", this.onPointerDown);
    this.resize = new ResizeObserver(() => this.fit());
    this.resize.observe(host);
    this.fit();
    this.probeHdr();
    this.kick();
  }

  /** "hdr": half-float post-processing chain; "ldr": 8-bit chain with 4x MSAA, used when the GPU (or a
   * software renderer) cannot render the bloom chain into half-float targets. */
  pipeline: "hdr" | "ldr" = "hdr";

  private bloomComposer!: EffectComposer;
  private mix!: ShaderPass;

  private buildComposer(type: THREE.TextureDataType, samples: number): void {
    this.composer?.dispose();
    this.bloomComposer?.dispose();
    // selective bloom (three.js "unreal bloom selective" pattern): a second, cheap render keeps only
    // emissive surfaces, so lights and displays glow while specular glints on metal stay crisp
    this.bloomComposer = new EffectComposer(this.renderer, new THREE.WebGLRenderTarget(1, 1, { type, samples: 0 }));
    this.bloomComposer.renderToScreen = false;
    this.bloomComposer.addPass(new RenderPass(this.scene, this.camera));
    this.bloom = new UnrealBloomPass(new THREE.Vector2(1, 1), 0.9, 0.4, 0.0);
    this.bloomComposer.addPass(this.bloom);

    this.composer = new EffectComposer(this.renderer, new THREE.WebGLRenderTarget(1, 1, { type, samples }));
    this.composer.addPass(new RenderPass(this.scene, this.camera));
    this.gtao = new GTAOPass(this.scene, this.camera, 1, 1);
    this.gtao.blendIntensity = 0.85;
    this.composer.addPass(this.gtao);
    this.mix = new ShaderPass(
      new THREE.ShaderMaterial({
        uniforms: { baseTexture: { value: null }, bloomTexture: { value: this.bloomComposer.renderTarget2.texture }, strength: { value: 1 } },
        vertexShader: "varying vec2 vUv; void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }",
        fragmentShader:
          "uniform sampler2D baseTexture; uniform sampler2D bloomTexture; uniform float strength; varying vec2 vUv;" +
          " void main() { gl_FragColor = texture2D(baseTexture, vUv) + strength * vec4(texture2D(bloomTexture, vUv).rgb, 0.0); }",
      }),
      "baseTexture",
    );
    this.mix.needsSwap = true;
    this.composer.addPass(this.mix);
    this.bokeh = new BokehPass(this.scene, this.camera, { focus: 500, aperture: 0.00012, maxblur: 0.008 });
    this.composer.addPass(this.bokeh);
    this.composer.addPass(new OutputPass());
  }

  private saved = new Map<THREE.Mesh, THREE.Material | THREE.Material[]>();

  /** Render one frame: the emissive-only bloom pass (when enabled), then the full chain. */
  private renderFrame(): void {
    const bloomOn = this.bloom.enabled;
    this.mix.enabled = bloomOn;
    if (bloomOn) {
      const bg = this.scene.background;
      const groundVis = this.ground.visible;
      const edgesVis = this.edges.visible;
      this.scene.background = null;
      this.ground.visible = false;
      this.edges.visible = this.opts.look === "hologram";
      this.root.traverse((x) => {
        const mesh = x as THREE.Mesh;
        if (!mesh.isMesh) return;
        const m = mesh.material as THREE.MeshPhysicalMaterial;
        const glows = mesh.userData.overlay || this.opts.look === "hologram" || (m.emissive && m.emissiveIntensity > 0 && m.emissive.getHex() !== 0);
        if (!glows) {
          this.saved.set(mesh, mesh.material);
          mesh.material = BLACK;
        }
      });
      this.bloomComposer.render();
      for (const [mesh, m] of this.saved) mesh.material = m;
      this.saved.clear();
      this.scene.background = bg;
      this.ground.visible = groundVis;
      this.edges.visible = edgesVis;
    }
    this.composer.render();
  }

  /** Render one frame of the background through the HDR chain; if it comes back black, fall back. */
  private probeHdr(): void {
    const bloomWas = this.bloom.enabled;
    this.bloom.enabled = true;
    this.renderFrame();
    const gl = this.renderer.getContext();
    const px = new Uint8Array(4);
    gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
    this.bloom.enabled = bloomWas;
    if (px[0]! + px[1]! + px[2]! === 0) {
      this.pipeline = "ldr";
      this.buildComposer(THREE.UnsignedByteType, 4);
      this.fit();
      this.applyOptions();
    }
  }

  // ------------------------------------------------------------------ loading

  /** Load a GLB produced by the forge worker; returns one entry per mesh node. */
  async load(data: ArrayBuffer): Promise<PartInfo[]> {
    const gltf = await new GLTFLoader().parseAsync(data, "");
    this.clear();
    const infos: PartInfo[] = [];
    gltf.scene.traverse((o) => {
      const mesh = o as THREE.Mesh;
      if (!mesh.isMesh || mesh.userData.overlay) return;
      const extras = (mesh.userData ?? {}) as Record<string, unknown>;
      const preset = String(extras.material ?? "aluminum_brushed");
      mesh.material = material(preset);
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      const tris = (mesh.geometry.index?.count ?? mesh.geometry.attributes.position!.count) / 3;
      infos.push({ name: mesh.name, part: String(extras.part ?? mesh.name.split("/")[0]), material: preset, triangles: tris, extras });
    });
    const items = [...gltf.scene.children];
    for (const child of items) {
      this.root.add(child);
      this.nodes.set(child.name, child);
      this.base.set(child.name, child.matrix.clone());
    }
    this.frame();
    return infos;
  }

  clear(): void {
    for (const c of [...this.root.children]) {
      this.root.remove(c);
      c.traverse((o) => (o as THREE.Mesh).geometry?.dispose());
    }
    this.edges.clear();
    this.overlay = null;
    this.hosted.clear();
    this.nodes.clear();
    this.base.clear();
    this.explodeDir.clear();
    this.invalidate();
  }

  /** Fit camera, lights, ground and shadow frustum to the model. */
  frame(): void {
    this.root.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(this.root);
    if (box.isEmpty()) return;
    const sphere = box.getBoundingSphere(new THREE.Sphere());
    this.center.copy(sphere.center);
    this.radius = Math.max(sphere.radius, 1);
    const r = this.radius;
    this.ground.position.set(sphere.center.x, box.min.y - 0.002 * r, sphere.center.z);
    this.ground.scale.setScalar(r * 6);
    this.key.position.set(this.center.x + r * 1.6, this.center.y + r * 2.4, this.center.z + r * 1.2);
    this.key.target.position.copy(this.center);
    const cam = this.key.shadow.camera;
    cam.left = -r * 1.6; cam.right = r * 1.6; cam.top = r * 1.6; cam.bottom = -r * 1.6;
    cam.near = r * 0.1; cam.far = r * 8;
    cam.updateProjectionMatrix();
    this.camera.near = r / 200;
    this.camera.far = r * 60;
    this.camera.position.set(this.center.x + r * 2.2, this.center.y + r * 1.25, this.center.z + r * 2.6);
    this.camera.updateProjectionMatrix();
    this.controls.target.copy(this.center);
    this.controls.update();
    (this.bokeh.uniforms as Record<string, { value: number }>)["focus"]!.value = this.camera.position.distanceTo(this.center);
    this.gtao.updateGtaoMaterial({ radius: r * 0.12, distanceExponent: 1, thickness: r * 0.05, scale: 1 });
    // explode directions: from the model centre to each node's centre
    for (const [name, node] of this.nodes) {
      const c = new THREE.Box3().setFromObject(node).getCenter(new THREE.Vector3());
      const d = c.sub(this.center);
      this.explodeDir.set(name, d.lengthSq() > 1e-9 ? d : new THREE.Vector3(0, 1, 0));
    }
    if (this.opts.edges) this.buildEdges();
    this.invalidate();
  }

  // ------------------------------------------------------------------ options

  setOptions(o: Partial<RenderOptions>): void {
    const edgesBefore = this.opts.edges;
    this.opts = { ...this.opts, ...o };
    this.applyOptions();
    if (this.opts.edges !== edgesBefore) this.buildEdges();
  }

  get options(): RenderOptions {
    return { ...this.opts };
  }

  private applyOptions(): void {
    const o = this.opts;
    this.gtao.enabled = o.ao && o.look !== "hologram";
    this.bloom.enabled = o.bloom || o.look === "hologram";
    // selective bloom: only emissive surfaces reach the bloom buffer (see renderFrame)
    this.bloom.threshold = 0.0;
    this.bloom.strength = o.look === "hologram" ? 1.2 : 0.8;
    this.bloom.radius = 0.4;
    this.bokeh.enabled = o.dof;
    this.renderer.toneMappingExposure = o.exposure;
    this.renderer.shadowMap.enabled = o.shadows;
    this.key.castShadow = o.shadows;
    this.ground.visible = o.look !== "hologram";
    this.scene.background = o.look === "hologram" ? null : new THREE.Color(0x0a0908);
    this.renderer.setClearColor(0x000000, o.look === "hologram" ? 0 : 1);
    this.root.traverse((x) => {
      const mesh = x as THREE.Mesh;
      if (!mesh.isMesh || mesh.userData.overlay) return;
      const preset = String((mesh.userData ?? {}).material ?? "");
      if (o.look === "studio") mesh.material = material(preset);
      else if (o.look === "clay") mesh.material = CLAY;
      else mesh.material = HOLO_FILL;
    });
    this.buildEdges();
    this.renderer.shadowMap.needsUpdate = true;
    this.invalidate();
  }

  private buildEdges(): void {
    this.edges.clear();
    if (!this.opts.edges && this.opts.look !== "hologram") return;
    const lineMat = this.opts.look === "hologram" ? HOLO_LINE : EDGE_LINE;
    this.root.updateMatrixWorld(true);
    this.root.traverse((x) => {
      const mesh = x as THREE.Mesh;
      if (!mesh.isMesh || !mesh.visible || mesh.userData.overlay) return;
      const g = new THREE.EdgesGeometry(mesh.geometry, 28);
      const l = new THREE.LineSegments(g, lineMat);
      l.matrixAutoUpdate = false;
      l.matrix.copy(mesh.matrixWorld);
      l.userData.source = mesh;
      this.edges.add(l);
    });
    this.invalidate();
  }

  // ------------------------------------------------------------------ model edits (display only)

  /** Move a node to a matrix in the model frame (mm, Z up), e.g. a joint motion from the engine. */
  /** Top-level nodes of the loaded model with their glTF extras (link, kind, material, library). */
  nodeList(): { name: string; extras: Record<string, unknown> }[] {
    return [...this.nodes.entries()].map(([name, n]) => {
      let extras = (n.userData ?? {}) as Record<string, unknown>;
      if (!Object.keys(extras).length) n.traverse((x) => { if (!Object.keys(extras).length && Object.keys(x.userData ?? {}).length) extras = x.userData as Record<string, unknown>; });
      return { name, extras };
    });
  }

  /** Set many node matrices with one redraw (joint poses). */
  setNodeMatrices(ms: Iterable<[string, THREE.Matrix4]>): void {
    for (const [name, m] of ms) if (this.nodes.has(name)) this.base.set(name, m.clone());
    for (const name of this.nodes.keys()) this.placeNode(name);
    this.renderer.shadowMap.needsUpdate = true;
  }

  setNodeMatrix(name: string, m: THREE.Matrix4 | number[]): void {
    const n = this.nodes.get(name);
    if (!n) return;
    const mat = Array.isArray(m) ? new THREE.Matrix4().fromArray(m) : m;
    this.base.set(name, mat.clone());
    this.placeNode(name);
  }

  private placeNode(name: string): void {
    const n = this.nodes.get(name)!;
    const b = this.base.get(name) ?? new THREE.Matrix4();
    const d = this.explodeDir.get(name);
    n.matrixAutoUpdate = false;
    n.matrix.copy(b);
    if (d && this.explode > 0) {
      // explode offset is computed in world space; convert into the root (mm, Z up) frame
      const local = d.clone().applyQuaternion(this.root.quaternion.clone().invert()).multiplyScalar(this.explode);
      n.matrix.premultiply(new THREE.Matrix4().makeTranslation(local.x, local.y, local.z));
    }
    n.matrixWorldNeedsUpdate = true;
    this.syncEdges();
    this.invalidate();
  }

  setExplode(f: number): void {
    this.explode = Math.max(0, Math.min(2, f));
    for (const name of this.nodes.keys()) this.placeNode(name);
    this.renderer.shadowMap.needsUpdate = true;
  }

  setVisible(name: string, visible: boolean): void {
    const n = this.nodes.get(name);
    if (n) n.visible = visible;
    this.buildEdges();
    this.invalidate();
  }

  setOpacity(name: string, opacity: number): void {
    const n = this.nodes.get(name);
    if (!n) return;
    n.traverse((x) => {
      const mesh = x as THREE.Mesh;
      if (!mesh.isMesh || mesh.userData.overlay) return;
      const base = mesh.material as THREE.MeshPhysicalMaterial;
      if (opacity >= 1) {
        mesh.material = material(String(mesh.userData.material ?? ""));
        return;
      }
      const m = base.clone();
      m.transparent = true;
      m.opacity = opacity;
      m.depthWrite = false;
      mesh.material = m;
    });
    this.invalidate();
  }

  /** Section plane along an axis of the model (mm, Z up); null removes it. */
  setSection(axis: "x" | "y" | "z" | null, offsetMm = 0): void {
    if (axis === null) {
      this.section = null;
      this.renderer.clippingPlanes = [];
    } else {
      const n = { x: new THREE.Vector3(-1, 0, 0), y: new THREE.Vector3(0, 0, 1), z: new THREE.Vector3(0, -1, 0) }[axis];
      const p = this.center.clone();
      const along = { x: new THREE.Vector3(offsetMm, 0, 0), y: new THREE.Vector3(0, 0, -offsetMm), z: new THREE.Vector3(0, offsetMm, 0) }[axis];
      p.add(along);
      this.section = new THREE.Plane().setFromNormalAndCoplanarPoint(n, p);
      this.renderer.clippingPlanes = [this.section];
    }
    this.invalidate();
  }

  select(name: string | null): void {
    if (this.selected) this.tint(this.selected, false);
    this.selected = name;
    if (name) this.tint(name, true);
    this.invalidate();
  }

  private tint(name: string, on: boolean): void {
    const n = this.nodes.get(name);
    n?.traverse((x) => {
      const mesh = x as THREE.Mesh;
      if (!mesh.isMesh || mesh.userData.overlay) return;
      if (on) {
        const m = (mesh.material as THREE.MeshPhysicalMaterial).clone();
        m.emissive = new THREE.Color("#ff9a1f");
        m.emissiveIntensity = 0.35;
        mesh.material = m;
      } else {
        mesh.material = material(String(mesh.userData.material ?? ""));
      }
    });
  }

  private onPointerDown = (ev: PointerEvent) => {
    const el = this.renderer.domElement;
    const start = { x: ev.clientX, y: ev.clientY };
    const up = (e: PointerEvent) => {
      el.removeEventListener("pointerup", up);
      if (Math.hypot(e.clientX - start.x, e.clientY - start.y) > 4) return; // a drag, not a click
      const hit = this.pick(e.clientX, e.clientY);
      const name = hit ? this.topName(hit.object) : null;
      if (this.selectMode !== "part") {
        this.onPickBrep?.(hit ? this.pickBrep(hit, this.selectMode) : null);
        return;
      }
      this.select(name);
      this.onSelect?.(name);
    };
    el.addEventListener("pointerup", up);
  };

  /** Measure the B-rep face (or its nearest boundary edge) under a raycast hit and highlight it. */
  pickBrep(hit: THREE.Intersection, mode: "face" | "edge"): BrepPick | null {
    this.clearOverlay();
    const mesh = hit.object as THREE.Mesh;
    const g = mesh.geometry as THREE.BufferGeometry | undefined;
    if (!mesh.isMesh || !g?.index || hit.faceIndex == null) return null;
    const pos = g.attributes.position!.array as ArrayLike<number>;
    const index = g.index.array as ArrayLike<number>;
    const tris = faceRegion(index, hit.faceIndex);
    if (!tris.length) return null;
    const face = faceInfo(pos, index, tris);
    // mesh frame -> model (root) frame
    this.root.updateMatrixWorld(true);
    const toModel = new THREE.Matrix4().copy(this.root.matrixWorld).invert().multiply(mesh.matrixWorld);
    const normalM = new THREE.Matrix3().getNormalMatrix(toModel);
    const local = mesh.worldToLocal(hit.point.clone());
    let edge: EdgeInfo | null = null;
    if (mode === "edge") edge = nearestEdge(pos, index, tris, [local.x, local.y, local.z]);
    // highlight: a child of the mesh, so it follows joint motion and explode
    if (mode === "face") {
      const sub = new THREE.BufferGeometry();
      sub.setAttribute("position", g.attributes.position!);
      sub.setIndex(tris.flatMap((t) => [index[3 * t]!, index[3 * t + 1]!, index[3 * t + 2]!]));
      this.overlay = new THREE.Mesh(sub, PICK_FACE);
      this.overlay.userData.overlay = true;
    } else if (edge) {
      const lg = new THREE.BufferGeometry().setFromPoints(edge.points.map((p) => new THREE.Vector3(...p)));
      const line = new THREE.Line(lg, PICK_EDGE);
      line.renderOrder = 10;
      line.userData.overlay = true;
      this.overlay = line;
    }
    if (this.overlay) mesh.add(this.overlay);
    this.invalidate();
    const at = (v: Vec3): Vec3 => {
      const p = new THREE.Vector3(...v).applyMatrix4(toModel);
      return [p.x, p.y, p.z];
    };
    const n = face.normal ? new THREE.Vector3(...face.normal).applyMatrix3(normalM).normalize() : null;
    const modelFace: FaceInfo = { ...face, centroid: at(face.centroid), normal: n ? [n.x, n.y, n.z] : null };
    const modelEdge: EdgeInfo | null = edge
      ? { ...edge, points: edge.points.map(at), circle: edge.circle ? { ...edge.circle, centre: at(edge.circle.centre) } : null }
      : null;
    // the clicked spot (on the face, so a part mated there sits flush); the centroid stays in face info
    const point = at([local.x, local.y, local.z]);
    const nodeName = this.topName(mesh) ?? mesh.name;
    const top = this.root.children.find((c) => c.name === nodeName) ?? mesh;
    const toNode = new THREE.Matrix4().copy(top.matrixWorld).invert().multiply(mesh.matrixWorld);
    const inNode = (v: Vec3): Vec3 => new THREE.Vector3(...v).applyMatrix4(toNode).toArray() as Vec3;
    const nN = face.normal ? new THREE.Vector3(...face.normal).applyMatrix3(new THREE.Matrix3().getNormalMatrix(toNode)).normalize() : null;
    return {
      mode, node: nodeName, face: modelFace, edge: modelEdge, point, normal: modelFace.normal,
      local: { point: inNode([local.x, local.y, local.z]), centroid: inNode(face.centroid), normal: nN ? (nN.toArray() as Vec3) : null },
    };
  }

  clearOverlay(): void {
    if (this.overlay) {
      this.overlay.parent?.remove(this.overlay);
      (this.overlay as THREE.Mesh).geometry?.dispose();
      this.overlay = null;
      this.invalidate();
    }
  }

  /** Add a library part (GLB from forge.design action "part") as its own node, placed by a model-frame matrix. */
  async addPart(name: string, data: ArrayBuffer, placement: THREE.Matrix4, host?: string | null): Promise<{ triangles: number; min: Vec3; max: Vec3 }> {
    const gltf = await new GLTFLoader().parseAsync(data, "");
    const group = new THREE.Group();
    group.name = name;
    group.userData = { added: true };
    let tris = 0;
    gltf.scene.traverse((o) => {
      const mesh = o as THREE.Mesh;
      if (!mesh.isMesh || mesh.userData.overlay) return;
      mesh.material = material(String((mesh.userData ?? {}).material ?? "aluminum_brushed"));
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      tris += (mesh.geometry.index?.count ?? mesh.geometry.attributes.position!.count) / 3;
    });
    for (const c of [...gltf.scene.children]) group.add(c);
    const box = new THREE.Box3().setFromObject(group);
    this.removePart(name);
    const hostNode = host ? this.nodes.get(host) : undefined;
    if (hostNode) {
      // mated: a child of the host node in its frame, so joints, explode and motion carry it
      group.matrixAutoUpdate = false;
      group.matrix.copy(placement);
      hostNode.add(group);
      this.hosted.set(name, group);
      this.applyOptions();
      this.invalidate();
      return { triangles: tris, min: [box.min.x, box.min.y, box.min.z], max: [box.max.x, box.max.y, box.max.z] };
    }
    this.root.add(group);
    this.nodes.set(name, group);
    this.base.set(name, placement.clone());
    this.root.updateMatrixWorld(true);
    const c = placement.clone().multiply(new THREE.Matrix4().makeTranslation(...box.getCenter(new THREE.Vector3()).toArray())).elements;
    const d = new THREE.Vector3(c[12]!, c[13]!, c[14]!).applyMatrix4(this.root.matrixWorld).sub(this.center);
    this.explodeDir.set(name, d.lengthSq() > 1e-9 ? d : new THREE.Vector3(0, 1, 0));
    this.placeNode(name);
    this.applyOptions();
    return { triangles: tris, min: [box.min.x, box.min.y, box.min.z], max: [box.max.x, box.max.y, box.max.z] };
  }

  /** A free spot on the ground beside the model (model frame, mm): where a part without a face goes. */
  groundSpot(): Vec3 {
    this.root.updateMatrixWorld(true);
    const inv = new THREE.Matrix4().copy(this.root.matrixWorld).invert();
    const box = new THREE.Box3();
    for (const n of this.nodes.values()) if (!n.userData.added) box.union(new THREE.Box3().setFromObject(n));
    if (box.isEmpty()) return [0, 0, 0];
    const local = box.clone().applyMatrix4(inv);
    return [local.max.x + 0.15 * (local.max.x - local.min.x) + 20, (local.min.y + local.max.y) / 2, local.min.z];
  }

  /** Move a part added with addPart: a mated part in its host's frame, a free one in the model frame. */
  placePart(name: string, m: THREE.Matrix4): void {
    const h = this.hosted.get(name);
    if (h) {
      h.matrix.copy(m);
      h.matrixWorldNeedsUpdate = true;
      this.syncEdges();
      this.invalidate();
    } else this.setNodeMatrix(name, m);
  }

  /** Every planar and curved B-rep face of a node, in the node's own frame (cached per mesh). */
  nodeFaces(name: string): FaceInfo[] {
    const node = this.nodes.get(name);
    if (!node) return [];
    this.root.updateMatrixWorld(true);
    const inv = new THREE.Matrix4().copy(node.matrixWorld).invert();
    const out: FaceInfo[] = [];
    node.traverse((o) => {
      const mesh = o as THREE.Mesh;
      if (!mesh.isMesh || mesh.userData.overlay || !mesh.geometry.index) return;
      for (let p = mesh.parent; p && p !== node; p = p.parent) if (p.userData.added) return;
      let faces = this.faceCache.get(mesh.geometry);
      if (!faces) {
        const pos = mesh.geometry.attributes.position!.array as ArrayLike<number>;
        const index = mesh.geometry.index.array as ArrayLike<number>;
        faces = faceRegions(index).map((tris) => faceInfo(pos, index, tris));
        this.faceCache.set(mesh.geometry, faces);
      }
      const m = inv.clone().multiply(mesh.matrixWorld);
      const nm = new THREE.Matrix3().getNormalMatrix(m);
      for (const f of faces) {
        const c = new THREE.Vector3(...f.centroid).applyMatrix4(m);
        const n = f.normal ? new THREE.Vector3(...f.normal).applyMatrix3(nm).normalize() : null;
        out.push({ ...f, centroid: c.toArray() as Vec3, normal: n ? (n.toArray() as Vec3) : null });
      }
    });
    return out;
  }

  /** Draw one frame now (frame-exact video export), bypassing the on-demand loop. */
  renderNow(): HTMLCanvasElement {
    this.syncEdges();
    this.renderFrame();
    return this.renderer.domElement;
  }

  /** Remove a part added with addPart (engine-built nodes are never removed here). */
  removePart(name: string): void {
    const h = this.hosted.get(name);
    if (h) {
      h.parent?.remove(h);
      h.traverse((o) => (o as THREE.Mesh).geometry?.dispose());
      this.hosted.delete(name);
      this.invalidate();
      return;
    }
    const n = this.nodes.get(name);
    if (!n || !n.userData.added) return;
    this.root.remove(n);
    n.traverse((o) => (o as THREE.Mesh).geometry?.dispose());
    this.nodes.delete(name);
    this.base.delete(name);
    this.explodeDir.delete(name);
    this.invalidate();
  }

  /** Raycast from screen coordinates; returns the hit (point in the model frame, mm). */
  pick(clientX: number, clientY: number): (THREE.Intersection & { modelPoint: THREE.Vector3 }) | null {
    const rect = this.renderer.domElement.getBoundingClientRect();
    const ndc = new THREE.Vector2(((clientX - rect.left) / rect.width) * 2 - 1, -((clientY - rect.top) / rect.height) * 2 + 1);
    const ray = new THREE.Raycaster();
    ray.setFromCamera(ndc, this.camera);
    const hits = ray.intersectObjects(this.root.children, true).filter((h) => h.object.visible && !h.object.userData.overlay && (!this.section || this.section.distanceToPoint(h.point) >= 0));
    const h = hits[0];
    if (!h) return null;
    const modelPoint = this.root.worldToLocal(h.point.clone());
    return Object.assign(h, { modelPoint });
  }

  private topName(o: THREE.Object3D): string | null {
    let cur: THREE.Object3D | null = o;
    while (cur && cur.parent !== this.root) cur = cur.parent;
    return cur?.name ?? null;
  }

  // ------------------------------------------------------------------ loop

  private syncEdges(): void {
    this.root.updateMatrixWorld(true);
    for (const l of this.edges.children) {
      const src = l.userData.source as THREE.Mesh | undefined;
      if (src) l.matrix.copy(src.matrixWorld);
    }
  }

  invalidate(): void {
    this.dirty = true;
    this.kick();
  }

  setTurntable(degPerSecond: number): void {
    this.turntable = degPerSecond;
    this.kick();
  }

  private kick(): void {
    if (this.raf || this.disposed) return;
    let last = performance.now();
    const tick = (now: number) => {
      this.raf = 0;
      const dt = now - last;
      last = now;
      if (this.turntable) {
        const a = THREE.MathUtils.degToRad(this.turntable) * (dt / 1000);
        const off = this.camera.position.clone().sub(this.controls.target);
        off.applyAxisAngle(new THREE.Vector3(0, 1, 0), a);
        this.camera.position.copy(this.controls.target).add(off);
        this.dirty = true;
      }
      const damping = this.controls.update();
      if (this.dirty || damping || this.moving) {
        this.dirty = false;
        this.renderFrame();
        this.frameTimes.push(now);
        while (this.frameTimes.length && now - this.frameTimes[0]! > 1000) this.frameTimes.shift();
        this.onFrame?.(this.frameTimes.length);
      }
      if (this.moving || damping || this.turntable || this.dirty) this.raf = requestAnimationFrame(tick);
    };
    this.raf = requestAnimationFrame(tick);
  }

  /** Render continuously for `ms` while orbiting; returns frames per second and frame-time p95 (ms). */
  async benchmark(ms = 3000): Promise<{ fps: number; p95: number; frames: number; triangles: number }> {
    const times: number[] = [];
    const t0 = performance.now();
    let prev = t0;
    while (performance.now() - t0 < ms) {
      await new Promise<void>((r) => requestAnimationFrame(() => r()));
      const off = this.camera.position.clone().sub(this.controls.target);
      off.applyAxisAngle(new THREE.Vector3(0, 1, 0), 0.01);
      this.camera.position.copy(this.controls.target).add(off);
      this.camera.lookAt(this.controls.target);
      this.renderFrame();
      const now = performance.now();
      times.push(now - prev);
      prev = now;
    }
    const sorted = [...times].sort((a, b) => a - b);
    return {
      fps: Math.round((times.length / ((performance.now() - t0) / 1000)) * 10) / 10,
      p95: Math.round((sorted[Math.floor(sorted.length * 0.95)] ?? 0) * 10) / 10,
      frames: times.length,
      triangles: this.renderer.info.render.triangles,
    };
  }

  screenshot(): string {
    this.renderFrame();
    return this.renderer.domElement.toDataURL("image/png");
  }

  fit(): void {
    const w = Math.max(1, this.host.clientWidth);
    const h = Math.max(1, this.host.clientHeight);
    this.renderer.setSize(w, h, false);
    this.renderer.domElement.style.width = "100%";
    this.renderer.domElement.style.height = "100%";
    this.composer.setSize(w, h);
    this.bloomComposer.setSize(w, h);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.invalidate();
  }

  dispose(): void {
    this.disposed = true;
    cancelAnimationFrame(this.raf);
    this.resize?.disconnect();
    this.controls.dispose();
    this.clear();
    this.composer.dispose();
    this.bloomComposer.dispose();
    this.renderer.dispose();
    this.renderer.domElement.remove();
  }
}

const BLACK = new THREE.MeshBasicMaterial({ color: 0x000000 });
const CLAY = new THREE.MeshStandardMaterial({ color: 0xd9d3c9, roughness: 0.7, metalness: 0 });
const HOLO_FILL = new THREE.MeshBasicMaterial({ color: HOLO, transparent: true, opacity: 0.08, depthWrite: false, blending: THREE.AdditiveBlending });
const HOLO_LINE = new THREE.LineBasicMaterial({ color: HOLO, transparent: true, opacity: 0.9, blending: THREE.AdditiveBlending });
const EDGE_LINE = new THREE.LineBasicMaterial({ color: 0x050505, transparent: true, opacity: 0.55 });
