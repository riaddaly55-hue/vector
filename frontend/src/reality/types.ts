/** Wire types of the Reality Engine REST API (`/api/v1/reality`). SI units throughout. */

export type Vec3 = [number, number, number];
/** Unit quaternion in glTF order (x, y, z, w). */
export type Quat = [number, number, number, number];

export interface Transform {
  translation: Vec3;
  rotation: Quat;
}

export interface Parameter {
  id: string;
  label: string;
  kind: "count" | "length" | "angle" | "speed" | "ratio" | "choice";
  value: number | string;
  unit: string;
  si: number | null;
  source: "user" | "default" | "assumed_by_request" | "derived";
  editable: boolean;
  minimum: number | null;
  maximum: number | null;
  formula: string;
  note: string;
}

export interface NormalDetail {
  kind: "none" | "brushed" | "cast" | "machined";
  strength: number;
  scale_m: number;
}

export interface Appearance {
  base_color: string;
  metallic: number;
  roughness: number;
  normal: NormalDetail;
  opacity: number;
  transmission: number;
  ior: number;
  clearcoat: number;
  clearcoat_roughness: number;
  emissive: string;
  emissive_intensity: number;
}

export interface Physical {
  density_kg_m3: number;
  youngs_modulus_pa: number | null;
  poisson_ratio: number | null;
  yield_strength_pa: number | null;
  status: string;
  basis: string;
}

export interface Material {
  id: string;
  name: string;
  appearance: Appearance;
  physical: Physical | null;
  note: string;
}

export interface Component {
  id: string;
  name: string;
  role: "gear" | "shaft" | "frame" | "base" | "part";
  parent: string | null;
  generator: { type: string; params: Record<string, unknown> };
  transform: Transform;
  material: string;
  visible: boolean;
  explode: { direction: Vec3; distance: number } | null;
  depends_on: string[];
  metadata: Record<string, unknown>;
}

export interface Joint {
  id: string;
  type: "fixed" | "revolute" | "prismatic";
  parent: string | null;
  child: string;
  origin: Vec3;
  axis: Vec3;
  initial: number;
  lower: number | null;
  upper: number | null;
}

export interface Coupling {
  id: string;
  kind: "external_spur";
  driver_joint: string;
  driven_joint: string;
  driver_gear: string;
  driven_gear: string;
  teeth_driver: number;
  teeth_driven: number;
  centre_distance_m: number;
}

export interface SceneDocument {
  schema: "reality.scene.v1";
  name: string;
  description: string;
  axes: { handedness: string; up: string };
  parameters: Parameter[];
  materials: Record<string, Material>;
  components: Component[];
  joints: Joint[];
  couplings: Coupling[];
  drivers: { joint: string; kind: string; rate: number }[];
  animation: "kinematic" | "visual" | "none";
  version: number;
}

export interface MotionLaw {
  joint: string;
  q0: number;
  rate: number;
  unit: "rad" | "m";
  source: string;
}

export interface MeshReport {
  vertices: number;
  triangles: number;
  closed: boolean;
  oriented: boolean;
  valid: boolean;
  volume_m3: number;
  area_m2: number;
  euler: number;
  problems: string[];
}

export interface BuiltComponent {
  geometry_key: string;
  generator: string;
  mesh: MeshReport;
  analytic_volume_m3: number;
  volume_relative_error: number;
  mass_kg: number | null;
  info: Record<string, unknown>;
  cache_hit: boolean;
  build_ms: number;
  buffers?: { encoding: "base64-le"; positions: string; normals: string; indices: string };
}

export interface PairAnalysis {
  meshed: boolean;
  errors: string[];
  warnings: string[];
  contact_ratio?: number;
  operating_pressure_angle_deg?: number;
  tip_clearance_m?: number;
  expected_flank_clearance_m?: number;
  min_flank_clearance_m?: number;
  max_flank_clearance_m?: number;
  [key: string]: unknown;
}

export interface Overview {
  scene_id: string;
  name: string;
  scene_version: number;
  digest: string;
  teeth: number[];
  module_mm: number | null;
  ratio: number | null;
  meshed: boolean;
  contact_ratios: (number | null)[];
  components: number;
  warnings: string[];
  assumed: string[];
}

export interface SceneResponse {
  scene_id: string;
  name: string;
  scene_version: number;
  digest: string;
  overview: Overview;
  document: SceneDocument;
  state: {
    request: Record<string, unknown>;
    analyses: PairAnalysis[];
    build: {
      components: Record<string, BuiltComponent>;
      kinematics: { ok: boolean; laws: Record<string, MotionLaw>; errors: string[]; warnings: string[] };
      timings_ms: Record<string, number>;
    };
    warnings: string[];
    explanation: { en: string; ar: string };
  };
}

export interface GeometryResponse {
  scene_id: string;
  digest: string;
  version: number;
  components: Record<string, BuiltComponent>;
  timings_ms: Record<string, number>;
}

export interface SolverInfo {
  id: string;
  domain: string;
  version: string;
  status: "implemented" | "not_implemented";
  description: string;
  candidates: string;
}

export interface ToolRun<T> {
  execution: { id: string; status: string; approval_id: string | null; error: { code?: string; message?: string } | null };
  output: { scene_id: string; scene_version: number; overview: Overview; data: T; text: string } | null;
}

export interface SimulationResult {
  solver: { id: string; domain: string; version: string; status: string };
  ok: boolean;
  units: Record<string, string>;
  assumptions: string[];
  boundary_conditions: string[];
  initial_conditions: Record<string, unknown>;
  inputs: Record<string, unknown>;
  numerical_limitations: string[];
  validation: { status?: string; ratio_checks?: { pass: boolean; [k: string]: unknown }[]; [k: string]: unknown };
  uncertainty: string;
  outputs: Record<string, unknown>;
  errors: string[];
}
