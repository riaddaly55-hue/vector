/**
 * The Earth twin globe (three.js, WebGL2). It draws only what the backend returned: the terrain grid from
 * `earth.terrain` (relief exaggerated for display, the factor is shown in the HUD), earthquake markers from
 * `earth.earthquakes` (or `earth.regional_catalogue`), the curated GHCN station positions, and an ERA5 monthly
 * anomaly frame from `earth.reanalysis_anomaly` that recolours the surface while keeping its relief. No texture or tile is fetched from the browser.
 * Loaded with the Earth workspace only (its own chunk).
 */
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { remote } from "../viewer/orbit";
import {
  coastLines,
  fieldColor,
  latLonToVec3,
  quakeSize,
  sampleField,
  sphereMesh,
  srgbToLinear,
  vec3ToLatLon,
  type Field,
  type Quake,
  type TerrainGrid,
} from "./grid";
import { power } from "../render3d/power";

export interface GlobePick {
  kind: "quake" | "station" | "surface";
  id?: string;
  lat: number;
  lon: number;
}

export interface StationMarker {
  id: string;
  latitude: number;
  longitude: number;
}

const SPACE = 0x050403;
const QUAKE = new THREE.Color(0xffb347); // hot orange
const QUAKE_RECENT = new THREE.Color(0xfff6e0);
const STATION = new THREE.Color(0xdca43c);

export function hasWebGL2(): boolean {
  try {
    return !!document.createElement("canvas").getContext("webgl2");
  } catch {
    return false;
  }
}

export class Globe {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera: THREE.PerspectiveCamera;
  private controls: OrbitControls;
  private surface: THREE.Mesh;
  private quakeGroup = new THREE.Group();
  private stationGroup = new THREE.Group();
  private raycaster = new THREE.Raycaster();
  private frame = 0;
  private dirty = true;
  private ro: ResizeObserver;
  private pickables: THREE.Object3D[] = [];
  private down: { x: number; y: number } | null = null;
  private rim: THREE.Mesh;
  private coast = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color: 0xf3b64c, transparent: true, opacity: 0.55 }));
  // terrain colours (linear) kept so an anomaly overlay can be removed again
  private terrainColors: Float32Array | null = null;
  private anomaly: Field | null = null;
  // marker geometry and materials are shared and created once: the scrubber and Play
  // redraw the quake layer every 100 ms, so per-call allocations would leak GPU memory
  private quakeGeo = new THREE.SphereGeometry(1, 10, 8);
  private quakeMat = new THREE.MeshBasicMaterial({ color: QUAKE, transparent: true, opacity: 0.7 });
  private quakeRecentMat = new THREE.MeshBasicMaterial({ color: QUAKE_RECENT, transparent: true, opacity: 0.95 });
  private stationGeo = new THREE.OctahedronGeometry(0.012);
  private stationMat = new THREE.MeshBasicMaterial({ color: STATION, wireframe: true });

  constructor(
    private host: HTMLElement,
    private onPick: (p: GlobePick | null) => void,
  ) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
    this.renderer.setPixelRatio(power.pixelRatio);
    this.renderer.setClearColor(SPACE);
    host.appendChild(this.renderer.domElement);
    this.camera = new THREE.PerspectiveCamera(35, 1, 0.01, 100);
    this.camera.position.set(0.9, 1.2, 3.4);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    remote(this.controls);
    this.controls.enableDamping = true;
    this.controls.minDistance = 1.3;
    this.controls.maxDistance = 8;
    this.controls.addEventListener("change", () => (this.dirty = true));

    // placeholder sphere until the terrain grid arrives (sea-level shell, no data drawn on it)
    this.surface = new THREE.Mesh(
      new THREE.SphereGeometry(1, 96, 48),
      new THREE.MeshStandardMaterial({ color: 0x1c1a18, roughness: 0.9, metalness: 0.05 }),
    );
    this.scene.add(this.surface);
    // a thin golden rim (atmosphere hint, decorative)
    const rim = (this.rim = new THREE.Mesh(
      new THREE.SphereGeometry(1.025, 96, 48),
      new THREE.MeshBasicMaterial({ color: 0xdca43c, transparent: true, opacity: 0.06, side: THREE.BackSide }),
    ));
    this.scene.add(rim, this.coast, this.quakeGroup, this.stationGroup);
    this.scene.add(new THREE.AmbientLight(0xfff3e2, 0.55));
    const sun = new THREE.DirectionalLight(0xffe7b0, 1.6);
    sun.position.set(4, 2, 3);
    this.scene.add(sun);

    this.renderer.domElement.addEventListener("pointerdown", this.press);
    this.renderer.domElement.addEventListener("pointerup", this.pick);
    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(host);
    this.resize();
    this.loop();
  }

  private resize() {
    const w = Math.max(1, this.host.clientWidth);
    const h = Math.max(1, this.host.clientHeight);
    this.renderer.setSize(w, h, false);
    this.renderer.domElement.style.width = "100%";
    this.renderer.domElement.style.height = "100%";
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.dirty = true;
  }

  private loop = () => {
    this.frame = requestAnimationFrame(this.loop);
    const moved = this.controls.update();
    if (moved || this.dirty) {
      this.renderer.render(this.scene, this.camera);
      this.dirty = false;
    }
  };

  setTerrain(grid: TerrainGrid, exaggeration: number) {
    const { positions, colors, indices } = sphereMesh(grid, Math.min(grid.height, 180), exaggeration);
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    // the ramp is written in sRGB; three.js shades in linear space
    for (let i = 0; i < colors.length; i++) colors[i] = srgbToLinear(colors[i]!);
    this.terrainColors = colors.slice();
    geo.setAttribute("color", new THREE.BufferAttribute(colors, 3));
    geo.setIndex(new THREE.BufferAttribute(indices, 1));
    geo.computeVertexNormals();
    this.surface.geometry.dispose();
    (this.surface.material as THREE.Material).dispose();
    this.surface.geometry = geo;
    this.surface.material = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.85, metalness: 0.1 });
    const line = coastLines(grid);
    const at = new Float32Array((line.length / 2) * 3);
    for (let i = 0; i < line.length / 2; i++) at.set(latLonToVec3(line[2 * i]!, line[2 * i + 1]!, 1.002), 3 * i);
    this.coast.geometry.dispose();
    this.coast.geometry = new THREE.BufferGeometry().setAttribute("position", new THREE.BufferAttribute(at, 3));
    this.applyColors();
    this.dirty = true;
  }

  /** Colour the surface by a weather field, or restore the terrain colours with `null`. */
  setAnomaly(field: Field | null) {
    this.anomaly = field;
    this.applyColors();
  }

  private applyColors() {
    const geo = this.surface.geometry;
    const pos = geo.getAttribute("position");
    let attr = geo.getAttribute("color") as THREE.BufferAttribute | undefined;
    if (!this.anomaly) {
      if (attr && this.terrainColors && attr.array.length === this.terrainColors.length) {
        (attr.array as Float32Array).set(this.terrainColors);
        attr.needsUpdate = true;
      }
      this.dirty = true;
      return;
    }
    if (!attr) {
      // the placeholder sphere has no colours yet: give it some and switch the material to use them
      attr = new THREE.BufferAttribute(new Float32Array(pos.count * 3), 3);
      geo.setAttribute("color", attr);
      (this.surface.material as THREE.Material).dispose();
      this.surface.material = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.85, metalness: 0.1 });
    }
    const out = attr.array as Float32Array;
    for (let i = 0; i < pos.count; i++) {
      const [lat, lon] = vec3ToLatLon(pos.getX(i), pos.getY(i), pos.getZ(i));
      const v = sampleField(this.anomaly, lat, lon);
      if (Number.isNaN(v) && this.terrainColors?.length === out.length) {
        for (let k = 3 * i; k < 3 * i + 3; k++) out[k] = this.terrainColors[k]! * 0.25; // no value here: the ground, dimmed
        continue;
      }
      const c = fieldColor(this.anomaly, v);
      out[3 * i] = srgbToLinear(c[0]);
      out[3 * i + 1] = srgbToLinear(c[1]);
      out[3 * i + 2] = srgbToLinear(c[2]);
    }
    attr.needsUpdate = true;
    this.dirty = true;
  }

  setQuakes(events: Quake[], now: number, recentMs: number) {
    this.clear(this.quakeGroup);
    for (const e of events) {
      const recent = now - e.time_ms < recentMs;
      const m = new THREE.Mesh(this.quakeGeo, recent ? this.quakeRecentMat : this.quakeMat);
      m.scale.setScalar(quakeSize(e.magnitude));
      m.position.set(...latLonToVec3(e.latitude, e.longitude, 1.004));
      m.userData = { kind: "quake", id: e.id, lat: e.latitude, lon: e.longitude };
      this.quakeGroup.add(m);
    }
    this.refreshPickables();
  }

  setStations(stations: StationMarker[]) {
    this.clear(this.stationGroup);
    for (const s of stations) {
      const m = new THREE.Mesh(this.stationGeo, this.stationMat);
      m.position.set(...latLonToVec3(s.latitude, s.longitude, 1.012));
      m.userData = { kind: "station", id: s.id, lat: s.latitude, lon: s.longitude };
      this.stationGroup.add(m);
    }
    this.refreshPickables();
  }

  setVisible(layer: "quakes" | "stations", on: boolean) {
    (layer === "quakes" ? this.quakeGroup : this.stationGroup).visible = on;
    this.refreshPickables();
  }

  focus(lat: number, lon: number) {
    const d = this.camera.position.length();
    this.camera.position.set(...latLonToVec3(lat, lon, d));
    this.controls.update();
    this.dirty = true;
  }

  private refreshPickables() {
    this.pickables = [
      ...(this.quakeGroup.visible ? this.quakeGroup.children : []),
      ...(this.stationGroup.visible ? this.stationGroup.children : []),
    ];
    this.dirty = true;
  }

  private clear(g: THREE.Group) {
    // markers share geometry and materials (freed once in dispose), so only detach them
    for (const c of [...g.children]) g.remove(c);
  }

  private press = (ev: PointerEvent) => {
    this.down = { x: ev.clientX, y: ev.clientY };
  };

  private pick = (ev: PointerEvent) => {
    // a drag rotates the globe; only a click (under 5 px of travel) picks
    const d = this.down;
    this.down = null;
    if (!d || Math.hypot(ev.clientX - d.x, ev.clientY - d.y) > 5) return;
    const r = this.renderer.domElement.getBoundingClientRect();
    const ndc = new THREE.Vector2(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
    this.raycaster.setFromCamera(ndc, this.camera);
    const hit = this.raycaster.intersectObjects(this.pickables, false)[0];
    if (hit) {
      const u = hit.object.userData as GlobePick;
      this.onPick({ kind: u.kind, id: u.id, lat: u.lat, lon: u.lon });
      return;
    }
    const s = this.raycaster.intersectObject(this.surface, false)[0];
    if (s) {
      const [lat, lon] = vec3ToLatLon(s.point.x, s.point.y, s.point.z);
      this.onPick({ kind: "surface", lat, lon });
    } else this.onPick(null);
  };

  dispose() {
    cancelAnimationFrame(this.frame);
    this.ro.disconnect();
    this.renderer.domElement.removeEventListener("pointerdown", this.press);
    this.renderer.domElement.removeEventListener("pointerup", this.pick);
    this.controls.dispose();
    this.clear(this.quakeGroup);
    this.clear(this.stationGroup);
    this.surface.geometry.dispose();
    (this.surface.material as THREE.Material).dispose();
    this.rim.geometry.dispose();
    this.coast.geometry.dispose();
    this.coast.material.dispose();
    (this.rim.material as THREE.Material).dispose();
    for (const x of [this.quakeGeo, this.quakeMat, this.quakeRecentMat, this.stationGeo, this.stationMat]) x.dispose();
    this.renderer.dispose();
    // release the WebGL context now; browsers cap live contexts (about 16)
    this.renderer.forceContextLoss();
    this.renderer.domElement.remove();
  }
}
