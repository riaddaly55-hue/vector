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
import { buildLamps, disposeLamps, glowNits, seen, type Glow, type Lamp } from "./lamps";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { remote } from "../viewer/orbit";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { RGBELoader } from "three/examples/jsm/loaders/RGBELoader.js";
import studioHdr from "./studio.hdr?url";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { GTAOPass } from "three/examples/jsm/postprocessing/GTAOPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
import { BokehPass } from "three/examples/jsm/postprocessing/BokehPass.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import { ShaderPass } from "three/examples/jsm/postprocessing/ShaderPass.js";
import { RectAreaLightUniformsLib } from "three/examples/jsm/lights/RectAreaLightUniformsLib.js";
import { material } from "./materials";
import { faceInfo, faceRegion, nearestEdge, type EdgeInfo, type FaceInfo, type Vec3 } from "./brep";
import { power } from "./power";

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
  local: { point: Vec3; centroid: Vec3; normal: Vec3 | null; circle: { centre: Vec3; radius: number; normal: Vec3; distance: number } | null };
  /** the CAD name of the picked part (glTF extras), or the node name */
  host: string;
}

RectAreaLightUniformsLib.init();

const PICK_FACE = new THREE.MeshBasicMaterial({ color: 0xffa630, transparent: true, opacity: 0.55, depthTest: true, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2, side: THREE.DoubleSide, toneMapped: false });
const PICK_EDGE = new THREE.LineBasicMaterial({ color: 0xffb347, depthTest: false, toneMapped: false });

export interface LampSetup {
  lamps: Lamp[];
  /** share of the studio's own light that stays on, 0 to 1 */
  level: number;
  /** illuminance that looks white, lux (the camera's exposure) */
  reference: number;
  /** brightness of emissive materials of the model, cd/m² */
  nits: number;
  /** colour temperature that looks white, kelvin */
  white: number;
  /** parts that give light, by node name */
  glows: Record<string, Glow>;
}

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

/**
 * Show where a section plane cuts a solid: the inside of its far wall, seen through the cut, is drawn as a
 * flat hatched face, which is what the cut surface of a closed solid looks like.
 */
function cutFace(m: THREE.Material, on: boolean): void {
  if ((m.userData.cut ?? false) === on) return;
  if (on) m.userData.side = m.side;
  m.side = on ? THREE.DoubleSide : ((m.userData.side as THREE.Side | undefined) ?? m.side);
  m.userData.cut = on;
  m.onBeforeCompile = on
    ? (sh) => {
        sh.fragmentShader = sh.fragmentShader.replace("#include <opaque_fragment>", `#include <opaque_fragment>
          if (!gl_FrontFacing) {
            float hatch = step(1.6, mod(gl_FragCoord.x + gl_FragCoord.y, 11.0));
            gl_FragColor = vec4(mix(vec3(0.16, 0.065, 0.012), mix(vec3(0.62, 0.3, 0.06), diffuseColor.rgb, 0.22), hatch), 1.0);
          }`);
      }
    : () => undefined;
  m.customProgramCacheKey = () => (on ? "cut" : "");
  m.needsUpdate = true;
}

/** the light from behind that draws the outline of dark parts */
const RIM = 2.4;

/** A soft round gradient from the middle to the corners, as a texture. */
function radial(inner: string, middle: string, outer: string): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = c.height = 256;
  const g = c.getContext("2d");
  if (g) {
    const f = g.createRadialGradient(128, 120, 0, 128, 128, 128 * 1.1);
    f.addColorStop(0, inner);
    f.addColorStop(0.5, middle);
    f.addColorStop(1, outer);
    g.fillStyle = f;
    g.fillRect(0, 0, 256, 256);
  }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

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
  private backdrop = radial("#4a4036", "#241e19", "#0d0b09");
  private key = new THREE.DirectionalLight(0xfff6ea, 2.6);
  private rim = new THREE.DirectionalLight(0xffe2c0, RIM);
  private fill = new THREE.HemisphereLight(0xfff1e0, 0x1a1410, 0.25);
  /** lamps in real units (see lamps.ts): what they are, and the lights built from them */
  private lamps: LampSetup | null = null;
  private lampNodes: THREE.Group | null = null;
  private areas = new Map<string, number>();
  private ground: THREE.Mesh;
  private edges = new THREE.Group();
  private resize: ResizeObserver | null = null;
  private filming: { width: number; height: number } | null = null;
  private dirty = true;
  private raf = 0;
  private moving = false;
  private disposed = false;
  private frameTimes: number[] = [];
  private opts: RenderOptions = { ...DEFAULT_OPTIONS };
  private nodes = new Map<string, THREE.Object3D>();
  private base = new Map<string, THREE.Matrix4>();
  private explodeDir = new Map<string, THREE.Vector3>();
  /** each node's box in its own frame, and the hidden and see-through nodes (kept across rebuilds) */
  private boxes = new Map<string, THREE.Box3>();
  private hiddenNodes = new Set<string>();
  private opacities = new Map<string, number>();
  private groundY = 0;
  /** what the camera distance is fitted to: the model's sphere at the current explode factor */
  private fitted = { center: new THREE.Vector3(), radius: 100 };
  private explode = 0;
  private section: THREE.Plane | null = null;
  private sectionAxis: { axis: string; sign: number } | null = null;
  private selected: string | null = null;
  private radius = 100;
  private center = new THREE.Vector3();
  onFrame: ((fps: number) => void) | null = null;
  onSelect: ((name: string | null) => void) | null = null;
  /** called after every drawn frame, so an HTML overlay can follow the camera and the model */
  onDraw: (() => void) | null = null;
  /** called with the measured face or edge after a click in face / edge mode */
  onPickBrep: ((p: BrepPick | null) => void) | null = null;
  selectMode: SelectMode = "part";
  private overlay: THREE.Object3D | null = null;
  private turntable = 0;

  constructor(private host: HTMLElement, opts: Partial<RenderOptions> = {}) {
    this.opts = { ...this.opts, ...opts };
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, preserveDrawingBuffer: true });
    this.renderer.setPixelRatio(power.pixelRatio);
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
    // the light studio (scripts/make_studio_hdr.py), the same picture Blender uses; the plain room is for the moment before
    new RGBELoader().loadAsync(studioHdr).then(
      (picture) => {
        if (!this.disposed) {
          this.scene.environment?.dispose();
          this.scene.environment = pmrem.fromEquirectangular(picture).texture;
          this.scene.environmentIntensity = 0.6;
          this.invalidate();
        }
        picture.dispose();
      },
      () => undefined, // without the file the plain room stays
    ).finally(() => pmrem.dispose());
    this.scene.background = this.backdrop;

    this.key.castShadow = true;
    this.key.shadow.mapSize.set(2048, 2048);
    this.key.shadow.radius = 9;
    this.key.shadow.blurSamples = 16;
    this.key.shadow.bias = -0.0004;
    this.key.shadow.normalBias = 0.02;
    this.scene.add(this.key, this.key.target);
    // the light from behind casts shadows too, or it would light the inside of closed housings
    this.rim.castShadow = true;
    this.rim.shadow.mapSize.set(1024, 1024);
    this.rim.shadow.bias = -0.0006;
    this.rim.shadow.normalBias = 0.03;
    this.scene.add(this.rim, this.rim.target, this.fill);

    this.ground = new THREE.Mesh(
      new THREE.CircleGeometry(1, 96),
      new THREE.MeshStandardMaterial({ color: 0x15110d, roughness: 0.88, metalness: 0.0, envMapIntensity: 0.22, alphaMap: radial("#ffffff", "#ffffff", "#000000"), transparent: true }),
    );
    this.ground.rotation.x = -Math.PI / 2;
    this.ground.receiveShadow = true;
    this.scene.add(this.ground);

    this.root.rotation.x = -Math.PI / 2;
    this.scene.add(this.root, this.edges);

    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    remote(this.controls);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.08;
    this.controls.addEventListener("start", () => { this.moving = true; this.kick(); });
    this.controls.addEventListener("end", () => { this.moving = false; });
    this.controls.addEventListener("change", () => this.invalidate());

    const info = this.renderer.getContext().getExtension("WEBGL_debug_renderer_info");
    if (info && /swiftshader|llvmpipe|software/i.test(String(this.renderer.getContext().getParameter(info.UNMASKED_RENDERER_WEBGL)))) power.software();
    this.offPower = power.subscribe(() => { this.applyOptions(); this.fit(); });

    this.buildComposer(THREE.HalfFloatType, 4);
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

  private offPower: () => void = () => undefined;
  /** the speed test and films draw with every effect, whatever the mode */
  private forceFull = false;
  private probed = false;
  private get plain(): boolean { return power.light && !this.forceFull; }

  private saved = new Map<THREE.Mesh, THREE.Material | THREE.Material[]>();

  /** Render one frame: the emissive-only bloom pass (when enabled), then the full chain. */
  private renderFrame(): void {
    if (this.plain) {
      this.renderer.render(this.scene, this.camera); // light mode: the model, its materials and one shadow, no effects
      return;
    }
    const bloomOn = this.bloom.enabled;
    this.mix.enabled = bloomOn;
    if (bloomOn) {
      const bg = this.scene.background;
      const groundVis = this.ground.visible;
      const edgesVis = this.edges.visible;
      this.scene.background = null;
      this.ground.visible = false;
      this.edges.visible = this.opts.look === "hologram";
      const dark = (x: THREE.Object3D) => {
        const mesh = x as THREE.Mesh;
        if (!mesh.isMesh) return;
        const m = mesh.material as THREE.MeshPhysicalMaterial;
        const glows = m.type === "MeshBasicMaterial" || mesh.userData.overlay || this.opts.look === "hologram" || (m.emissive && !m.userData.tint && m.emissiveIntensity > 0 && m.emissive.getHex() !== 0);
        if (!glows) {
          this.saved.set(mesh, mesh.material);
          mesh.material = BLACK;
        }
      };
      this.root.traverse(dark);
      this.lampNodes?.traverse(dark);
      this.bloomComposer.render();
      for (const [mesh, m] of this.saved) mesh.material = m;
      this.saved.clear();
      this.scene.background = bg;
      this.ground.visible = groundVis;
      this.edges.visible = edgesVis;
    }
    if (this.bokeh.enabled) {
      // sharp on the near side of what the view turns around; the blur grows with the size of the model, not in mm
      const u = this.bokeh.uniforms as Record<string, { value: number }>;
      u["focus"]!.value = Math.max(this.camera.near, this.camera.position.distanceTo(this.controls.target) - 0.4 * this.radius);
      u["aperture"]!.value = 0.004 / this.radius;
    }
    this.composer.render();
  }

  /** Render one frame of the background through the HDR chain; if it comes back black, fall back. */
  private probeHdr(): void {
    this.probed = !this.plain;
    if (this.plain) return; // asked again when the effects come on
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
    const again = this.nodes.size > 0;
    this.clear();
    const infos: PartInfo[] = [];
    gltf.scene.traverse((o) => {
      const mesh = o as THREE.Mesh;
      if (!mesh.isMesh || mesh.userData.overlay) return;
      const extras = (mesh.userData ?? {}) as Record<string, unknown>;
      const preset = String(extras.material ?? "aluminum_brushed");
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
      child.visible = !this.hiddenNodes.has(child.name);
      const m = child.matrix.clone();
      child.matrix.identity();
      child.matrixAutoUpdate = false;
      child.matrixWorldNeedsUpdate = true;
      const parent = child.parent;
      child.removeFromParent();
      this.boxes.set(child.name, new THREE.Box3().setFromObject(child));
      parent!.add(child);
      child.matrix.copy(m);
      child.matrixWorldNeedsUpdate = true;
      this.styleNode(child.name);
    }
    this.frame(again);
    return infos;
  }

  clear(): void {
    for (const c of [...this.root.children]) {
      this.root.remove(c);
      c.traverse((o) => (o as THREE.Mesh).geometry?.dispose());
    }
    this.edges.clear();
    this.overlay = null;
    this.marker = null;
    this.selected = null;
    this.boxes.clear();
    this.areas.clear();
    this.nodes.clear();
    this.base.clear();
    this.explodeDir.clear();
    this.invalidate();
  }

  /** Fit camera, lights, ground and shadow frustum to the model; ``keepView`` keeps the direction and zoom. */
  frame(keepView = false): void {
    this.root.position.y = 0;
    this.root.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(this.root);
    if (box.isEmpty()) return;
    const sphere = box.getBoundingSphere(new THREE.Sphere());
    this.center.copy(sphere.center);
    this.radius = Math.max(sphere.radius, 1);
    const r = this.radius;
    this.groundY = box.min.y;
    this.ground.position.set(sphere.center.x, box.min.y - 0.002 * r, sphere.center.z);
    this.key.position.set(this.center.x + r * 1.6, this.center.y + r * 2.4, this.center.z + r * 1.2);
    this.key.target.position.copy(this.center);
    this.rim.position.set(this.center.x - r * 2, this.center.y + r * 1.3, this.center.z - r * 2.4);
    this.rim.target.position.copy(this.center);
    this.shadowFit(r);
    if (!keepView) {
      // three quarters from above, as close as the model's ball allows (most of the ball is empty)
      const half = THREE.MathUtils.degToRad(this.camera.fov / 2);
      const away = (0.86 * r) / Math.sin(Math.min(half, Math.atan(Math.tan(half) * this.camera.aspect)));
      this.camera.position.set(2.2, 1.25, 2.6).setLength(away).add(this.center);
      this.controls.target.copy(this.center);
      this.fitted = { center: this.center.clone(), radius: r };
    }
    this.controls.update();
    this.gtao.updateGtaoMaterial({ radius: r * 0.12, distanceExponent: 1, thickness: r * 0.05, scale: 1 });
    // explode directions: from the model centre to each node's centre
    for (const [name, node] of this.nodes) {
      const c = new THREE.Box3().setFromObject(node).getCenter(new THREE.Vector3());
      const d = c.sub(this.center);
      this.explodeDir.set(name, d.lengthSq() > 1e-9 ? d : new THREE.Vector3(0, 1, 0));
    }
    this.settle();
    this.buildEdges();
    this.placeLamps();
    this.invalidate();
  }

  /** Step the camera back until every one of these poses of the model is in the picture. */
  roomFor(poses: (() => void)[]): void {
    const box = new THREE.Box3();
    for (const pose of poses) {
      pose();
      this.root.updateMatrixWorld(true);
      box.union(this.worldBox());
    }
    if (box.isEmpty()) return;
    const half = THREE.MathUtils.degToRad(this.camera.fov / 2);
    const { center, radius } = box.getBoundingSphere(new THREE.Sphere());
    // less than the whole sphere: the box and the ball around it are mostly empty
    const need = (0.6 * radius) / Math.sin(Math.min(half, Math.atan(Math.tan(half) * this.camera.aspect)));
    const away = this.camera.position.clone().sub(this.controls.target);
    if (away.length() >= need) return;
    this.controls.target.copy(center);
    this.camera.position.copy(center).add(away.setLength(need));
    this.controls.update();
    this.invalidate();
  }

  /** Light frustum, clip planes and ground disc for a model of radius ``r``. */
  private shadowFit(r: number): void {
    for (const light of [this.key, this.rim]) {
      const cam = light.shadow.camera;
      cam.left = -r * 1.6; cam.right = r * 1.6; cam.top = r * 1.6; cam.bottom = -r * 1.6;
      cam.near = this.radius * 0.1; cam.far = r * 8;
      cam.updateProjectionMatrix();
    }
    this.camera.near = this.radius / 200;
    this.camera.far = r * 60;
    this.camera.updateProjectionMatrix();
    this.ground.scale.setScalar(r * 6);
  }

  /** The model's world box from the cached node boxes (fast enough to run on every frame). */
  private worldBox(): THREE.Box3 {
    this.root.updateMatrixWorld(true);
    const box = new THREE.Box3(), b = new THREE.Box3();
    for (const [name, n] of this.nodes) {
      const own = this.boxes.get(name);
      if (own && !own.isEmpty()) box.union(b.copy(own).applyMatrix4(n.matrixWorld));
    }
    return box;
  }

  /** Lift the exploded model so nothing goes through the ground, and move the camera with its size,
   *  keeping the direction and zoom the user chose. */
  private settle(): void {
    this.root.position.y = 0;
    let center = this.center.clone(), radius = this.radius;
    if (this.explode > 0) {
      const box = this.worldBox();
      if (!box.isEmpty()) {
        const lift = Math.max(0, this.groundY - box.min.y);
        this.root.position.y = lift;
        box.translate(new THREE.Vector3(0, lift, 0));
        const s = box.getBoundingSphere(new THREE.Sphere());
        center = s.center;
        radius = Math.max(s.radius, this.radius);
      }
    }
    this.root.updateMatrixWorld(true);
    const off = this.camera.position.clone().sub(this.controls.target).multiplyScalar(radius / this.fitted.radius);
    this.controls.target.add(center.clone().sub(this.fitted.center));
    this.camera.position.copy(this.controls.target).add(off);
    this.fitted = { center, radius };
    this.shadowFit(radius);
    this.controls.update();
    this.syncEdges();
  }

  // ------------------------------------------------------------------ options

  setOptions(o: Partial<RenderOptions>): void {
    const edgesBefore = this.opts.edges;
    this.opts = { ...this.opts, ...o };
    this.applyOptions();
    if (this.opts.edges !== edgesBefore) this.buildEdges();
  }

  /** Radius of the loaded model, mm. */
  get modelRadius(): number { return this.radius; }

  /** Light the model with lamps in real units; null brings the studio light back. */
  setLamps(s: LampSetup | null): void {
    this.lamps = s && (s.lamps.length || Object.keys(s.glows).length) ? s : null;
    for (const name of this.nodes.keys()) this.styleNode(name);
    this.placeLamps();
    this.invalidate();
  }

  /** Area of the surfaces of a part, mm². */
  private areaOf(name: string): number {
    const known = this.areas.get(name);
    if (known) return known;
    let sum = 0;
    const a = new THREE.Vector3(), b = new THREE.Vector3(), c = new THREE.Vector3();
    this.nodes.get(name)?.traverse((x) => {
      const mesh = x as THREE.Mesh;
      if (!mesh.isMesh || mesh.userData.overlay) return;
      const p = mesh.geometry.getAttribute("position"), ix = mesh.geometry.getIndex(), n = ix ? ix.count : p.count, at = (i: number) => (ix ? ix.getX(i) : i);
      for (let i = 0; i + 2 < n; i += 3) {
        a.fromBufferAttribute(p, at(i)); b.fromBufferAttribute(p, at(i + 1)).sub(a); c.fromBufferAttribute(p, at(i + 2)).sub(a);
        sum += b.cross(c).length() / 2;
      }
    });
    this.areas.set(name, sum);
    return sum;
  }

  private placeLamps(): void {
    if (this.lampNodes) { this.scene.remove(this.lampNodes); disposeLamps(this.lampNodes); this.lampNodes = null; }
    const s = this.lamps, level = s ? s.level : 1;
    this.key.intensity = 2.6 * level;
    this.rim.intensity = RIM * level;
    this.fill.intensity = 0.25 * level;
    this.scene.environmentIntensity = 0.55 * level;
    // the studio's floor is nearly black; under lamps it is a grey floor that shows their light
    (this.ground.material as THREE.MeshStandardMaterial).color.set(s ? 0x5c564f : 0x0b0908);
    if (s) {
      this.lampNodes = buildLamps(s.lamps, this.center, s.reference, this.opts.shadows, s.white);
      // what a glowing part sends to its surroundings, as from a point in its middle (no shadows)
      for (const [name, g] of Object.entries(s.glows)) {
        const node = this.nodes.get(name);
        if (!node) continue;
        const p = new THREE.PointLight(seen(g.cct, s.white), (g.lumen / (4 * Math.PI)) * 1e6 * (Math.PI / s.reference), 0, 2);
        new THREE.Box3().setFromObject(node).getCenter(p.position);
        this.lampNodes.add(p);
      }
      this.scene.add(this.lampNodes);
    }
    // glowing parts of the model in cd/m² on the same scale
    this.root.traverse((o) => {
      const m = (o as THREE.Mesh).material as THREE.MeshPhysicalMaterial | undefined;
      if (!m || Array.isArray(m) || !m.emissive || m.userData.tint || m.userData.shines || m.emissive.getHex() === 0) return;
      m.userData.glow ??= m.emissiveIntensity;
      m.emissiveIntensity = s ? Math.min(40, (s.nits * Math.PI) / s.reference) : (m.userData.glow as number);
    });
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
    this.bloom.strength = o.look === "hologram" ? 1.2 : 0.25;
    this.bloom.radius = 0.4;
    this.bokeh.enabled = o.dof;
    this.renderer.toneMappingExposure = o.exposure;
    this.renderer.shadowMap.enabled = o.shadows;
    this.key.castShadow = this.rim.castShadow = o.shadows;
    this.ground.visible = o.look !== "hologram";
    this.scene.background = o.look === "hologram" ? null : this.backdrop;
    this.renderer.setClearColor(0x000000, o.look === "hologram" ? 0 : 1);
    for (const name of this.nodes.keys()) this.styleNode(name);
    this.placeLamps();
    this.buildEdges();
    this.renderer.shadowMap.needsUpdate = true;
    this.invalidate();
  }

  /** The one place a node gets its materials: look, then opacity, then the selection tint. */
  private styleNode(name: string): void {
    const opacity = this.opacities.get(name) ?? 1;
    const glow = this.opts.look === "hologram" ? undefined : this.lamps?.glows[name];
    const tint = this.selected === name && this.opts.look !== "hologram" && !glow;
    this.nodes.get(name)?.traverse((x) => {
      const mesh = x as THREE.Mesh;
      if (!mesh.isMesh || mesh.userData.overlay) return;
      const old = mesh.material as THREE.Material;
      const shared = this.opts.look === "studio" ? material(String(mesh.userData.material ?? "aluminum_brushed")) : this.opts.look === "clay" ? CLAY : HOLO_FILL;
      let m: THREE.Material = shared;
      if (opacity < 1 || tint || glow) {
        const own = shared.clone() as THREE.MeshPhysicalMaterial;
        own.userData = { own: true };
        if (opacity < 1) {
          own.transparent = true;
          own.opacity = shared.opacity * opacity;
          own.depthWrite = false;
        }
        if (glow && this.lamps && own.emissive) {
          own.emissive = seen(glow.cct, this.lamps.white);
          own.emissiveIntensity = Math.min(40, (glowNits(glow, this.areaOf(name)) * Math.PI) / this.lamps.reference);
          own.userData.shines = true;
        }
        if (tint) {
          own.emissive = new THREE.Color("#ff9a1f");
          own.emissiveIntensity = 0.35;
          own.userData.tint = true;
        }
        m = own;
      }
      cutFace(m, this.section !== null && opacity >= 1 && this.opts.look !== "hologram");
      m.clippingPlanes = this.section ? [this.section] : null; // the parts only: the floor stays whole
      mesh.material = m;
      mesh.castShadow = opacity > 0.5;
      if (old?.userData?.own) old.dispose();
    });
  }

  private buildEdges(): void {
    this.edges.clear();
    if (!this.opts.edges && this.opts.look !== "hologram") return;
    const lineMat = this.opts.look === "hologram" ? HOLO_LINE : EDGE_LINE;
    this.root.updateMatrixWorld(true);
    this.root.traverse((x) => {
      const mesh = x as THREE.Mesh;
      if (!mesh.isMesh || mesh.userData.overlay) return;
      for (let n: THREE.Object3D | null = mesh; n && n !== this.root; n = n.parent) if (!n.visible) return;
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
    this.placeAll();
  }

  private placeAll(): void {
    for (const name of this.nodes.keys()) this.placeNode(name);
    if (this.explode > 0 || this.root.position.y !== 0) this.settle();
    this.syncEdges();
    this.renderer.shadowMap.needsUpdate = true;
    this.invalidate();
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
  }

  setExplode(f: number): void {
    const next = Math.max(0, Math.min(2, f));
    if (next === this.explode) return;
    this.explode = next;
    for (const name of this.nodes.keys()) this.placeNode(name);
    this.settle();
    this.renderer.shadowMap.needsUpdate = true;
    this.invalidate();
  }

  setVisible(name: string, visible: boolean): void {
    if (visible) this.hiddenNodes.delete(name);
    else this.hiddenNodes.add(name);
    const n = this.nodes.get(name);
    if (n) n.visible = visible;
    this.buildEdges();
    this.invalidate();
  }

  setOpacity(name: string, opacity: number): void {
    if (opacity >= 1) this.opacities.delete(name);
    else this.opacities.set(name, opacity);
    this.styleNode(name);
    this.invalidate();
  }

  /** Section plane along an axis of the model (mm, Z up); null removes it. The half on the camera's side is
   *  taken away when the axis is chosen, so the cut can be seen; ``flip`` keeps that half instead. */
  setSection(axis: "x" | "y" | "z" | null, offsetMm = 0, flip = false): void {
    if (axis === null) {
      this.section = null;
      this.sectionAxis = null;
    } else {
      const along = { x: new THREE.Vector3(1, 0, 0), y: new THREE.Vector3(0, 0, -1), z: new THREE.Vector3(0, 1, 0) }[axis];
      if (this.sectionAxis?.axis !== axis) {
        const side = this.camera.position.clone().sub(this.center).dot(along);
        this.sectionAxis = { axis, sign: side > 0 ? -1 : 1 };
      }
      const n = along.clone().multiplyScalar(this.sectionAxis.sign * (flip ? -1 : 1));
      this.section = new THREE.Plane().setFromNormalAndCoplanarPoint(n, this.center.clone().addScaledVector(along, offsetMm));
    }
    for (const name of this.nodes.keys()) this.styleNode(name);
    for (const m of [EDGE_LINE, HOLO_LINE]) m.clippingPlanes = this.section ? [this.section] : null;
    this.invalidate();
  }

  select(name: string | null): void {
    const before = this.selected;
    this.selected = name;
    if (before) this.styleNode(before);
    if (name) this.styleNode(name);
    this.invalidate();
  }

  private marker: THREE.Mesh | null = null;

  /** A glowing dot where a part is about to go, while the CAD worker builds it; null removes it. */
  setMarker(p: Vec3 | null): void {
    if (this.marker) {
      this.root.remove(this.marker);
      this.marker.geometry.dispose();
      this.marker = null;
    }
    if (p) {
      this.marker = new THREE.Mesh(new THREE.SphereGeometry(Math.max(2, this.radius * 0.012), 20, 14), PICK_FACE);
      this.marker.userData.overlay = true;
      this.marker.position.set(...p);
      this.root.add(this.marker);
    }
    this.invalidate();
  }

  /** Where a model-frame point (mm) is on the canvas, in CSS pixels; null behind the camera. */
  project(p: THREE.Vector3): { x: number; y: number } | null {
    const v = p.clone().applyMatrix4(this.root.matrixWorld).project(this.camera);
    if (v.z > 1) return null;
    return { x: ((v.x + 1) / 2) * this.host.clientWidth, y: ((1 - v.y) / 2) * this.host.clientHeight };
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
    const near = nearestEdge(pos, index, tris, [local.x, local.y, local.z]);
    if (mode === "edge") edge = near;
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
      ? { ...edge, points: edge.points.map(at), circle: edge.circle ? { ...edge.circle, centre: at(edge.circle.centre), normal: new THREE.Vector3(...edge.circle.normal).applyMatrix3(normalM).normalize().toArray() as Vec3 } : null }
      : null;
    // the clicked spot (on the face, so a part mated there sits flush); the centroid stays in face info
    const point = at([local.x, local.y, local.z]);
    const nodeName = this.topName(mesh) ?? mesh.name;
    const top = this.root.children.find((c) => c.name === nodeName) ?? mesh;
    const toNode = new THREE.Matrix4().copy(top.matrixWorld).invert().multiply(mesh.matrixWorld);
    const inNode = (v: Vec3): Vec3 => new THREE.Vector3(...v).applyMatrix4(toNode).toArray() as Vec3;
    const nN = face.normal ? new THREE.Vector3(...face.normal).applyMatrix3(new THREE.Matrix3().getNormalMatrix(toNode)).normalize() : null;
    let circle: BrepPick["local"]["circle"] = null;
    if (near?.circle) {
      const c = near.circle;
      const axis = new THREE.Vector3(...c.normal).applyMatrix3(new THREE.Matrix3().getNormalMatrix(toNode)).normalize();
      // the axis points at the viewer: a part dropped into a hole goes on the side it was dropped from
      const eye = this.camera.position.clone().applyMatrix4(new THREE.Matrix4().copy(top.matrixWorld).invert()).sub(new THREE.Vector3(...inNode(c.centre)));
      if (axis.dot(eye) < 0) axis.negate();
      circle = { centre: inNode(c.centre), radius: c.diameter_mm / 2, normal: axis.toArray() as Vec3, distance: near.distance };
    }
    const id = (mesh.userData.id ?? top.userData.id) as unknown;
    return {
      mode, node: nodeName, host: typeof id === "string" ? id : nodeName, face: modelFace, edge: modelEdge, point, normal: modelFace.normal,
      local: { point: inNode([local.x, local.y, local.z]), centroid: inNode(face.centroid), normal: nN ? (nN.toArray() as Vec3) : null, circle },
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

  /** Draw one frame now (frame-exact video export), bypassing the on-demand loop. */
  renderNow(): HTMLCanvasElement {
    this.syncEdges();
    this.renderFrame();
    this.onDraw?.();
    return this.renderer.domElement;
  }

  /** Raycast from screen coordinates; returns the hit (point in the model frame, mm). */
  pick(clientX: number, clientY: number): (THREE.Intersection & { modelPoint: THREE.Vector3 }) | null {
    const rect = this.renderer.domElement.getBoundingClientRect();
    const ndc = new THREE.Vector2(((clientX - rect.left) / rect.width) * 2 - 1, -((clientY - rect.top) / rect.height) * 2 + 1);
    const ray = new THREE.Raycaster();
    ray.setFromCamera(ndc, this.camera);
    const hits = ray.intersectObjects(this.root.children, true).filter((h) => !this.hiddenNodes.has(this.topName(h.object) ?? "") && !h.object.userData.overlay && (!this.section || this.section.distanceToPoint(h.point) >= 0));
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
      // gliding on after a turn takes some hundred frames: fine at 60 a second, minutes on a slow computer
      this.controls.enableDamping = dt < 100;
      const damping = this.controls.update();
      if (this.dirty || damping || this.moving) {
        this.dirty = false;
        this.renderFrame();
        this.onDraw?.();
        this.frameTimes.push(now);
        if (this.moving || this.turntable) power.sample(dt);
        while (this.frameTimes.length && now - this.frameTimes[0]! > 1000) this.frameTimes.shift();
        this.onFrame?.(this.frameTimes.length);
      }
      if (this.moving || damping || this.turntable || this.dirty) this.raf = requestAnimationFrame(tick);
    };
    this.raf = requestAnimationFrame(tick);
  }

  /** Draw for `ms` while the camera goes round, at full HD with every effect on: pictures a second, and the time 95 % stay under. */
  async benchmark(ms = 5000): Promise<{ fps: number; p95: number; frames: number }> {
    const [opts, at] = [{ ...this.opts }, this.camera.position.clone()];
    this.forceFull = true;
    if (!this.probed) this.probeHdr();
    this.setOptions({ ao: true, bloom: true, dof: true, shadows: true });
    this.film({ width: 1920, height: 1080 });
    this.renderFrame(); // compiles what the effects need, outside the measurement
    try {
      return await this.measure(ms);
    } finally {
      this.camera.position.copy(at);
      this.forceFull = false;
      this.setOptions(opts);
      this.film(null);
    }
  }

  private async measure(ms: number): Promise<{ fps: number; p95: number; frames: number }> {
    const times: number[] = [];
    const t0 = performance.now();
    let prev = t0;
    while (performance.now() - t0 < ms) {
      await new Promise<void>((r, no) => {
        const late = setTimeout(() => no(new Error("no pictures: the tab is hidden")), 20_000);
        requestAnimationFrame(() => (clearTimeout(late), r()));
      });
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
    };
  }

  screenshot(): string {
    this.renderFrame();
    return this.renderer.domElement.toDataURL("image/png");
  }

  /** Draw at a fixed number of pixels while a film is made, whatever the window; null: back to the window. */
  film(size: { width: number; height: number } | null): void {
    this.filming = size;
    this.forceFull = size !== null;
    if (this.forceFull && !this.probed) this.probeHdr();
    this.applyOptions();
    this.fit();
  }

  fit(): void {
    const w = this.filming?.width ?? Math.max(1, this.host.clientWidth);
    const h = this.filming?.height ?? Math.max(1, this.host.clientHeight);
    const ratio = this.filming ? 1 : power.pixelRatio; // may change with the monitor
    if (this.renderer.getPixelRatio() !== ratio)
      for (const x of [this.renderer, this.composer, this.bloomComposer]) x.setPixelRatio(ratio);
    this.renderer.setSize(w, h, false);
    this.renderer.domElement.style.width = "100%";
    this.renderer.domElement.style.height = "100%";
    this.renderer.domElement.style.objectFit = "contain";
    this.composer.setSize(w, h);
    this.bloomComposer.setSize(w, h);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.invalidate();
  }

  dispose(): void {
    this.setLamps(null); // the materials are shared: leave them as they were
    this.setSection(null);
    this.disposed = true;
    this.offPower();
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
