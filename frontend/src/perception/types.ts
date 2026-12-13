/** `perception.observation.v1` and related shapes (backend: vector/perception/observation.py). */

export interface Box { x: number; y: number; w: number; h: number }
export interface Point2 { x: number; y: number }
export type FingerName = "thumb" | "index" | "middle" | "ring" | "pinky";
export type FingerState = "extended" | "curled" | "unknown";

export interface DetectedObject { id: string; label: string; score: number; box: Box; model: string }

export interface HandObservation {
  id: string;
  handedness: "left" | "right" | "unknown";
  handedness_score: number;
  presence_score: number;
  box: Box;
  palm_center: Point2;
  fingers: Partial<Record<FingerName, FingerState>>;
  gesture: string | null;
  gesture_score: number | null;
  orientation: { roll_deg: number; facing: "camera" | "away" | "unknown"; status?: "estimated" } | null;
  span_m_estimate?: number | null;
}

export interface TextBlock { text: string; language: "en" | "ar" | "mixed" | "unknown"; confidence: number; box?: Box | null }

export interface ModelRef {
  task: "objects" | "hands" | "ocr";
  name: string;
  version: string;
  sha256?: string | null;
  licence: string;
  delegate: "cpu" | "gpu" | "wasm";
}

export interface Observation {
  schema: "perception.observation.v1";
  request_id: string | null;
  frame: { width: number; height: number; mirrored: boolean; captured_at: string };
  objects: DetectedObject[];
  hands: HandObservation[];
  text: TextBlock[];
  models: ModelRef[];
  detector_threshold: number;
  timings_ms: Record<string, number>;
  quality: { brightness: number | null; contrast: number | null; frames_analysed: number };
  processing: "local_browser";
}

export interface Explanation {
  language: string;
  summary: string;
  observed: string[];
  inferred: string[];
  not_established: string[];
}

export interface SceneRelation {
  subject: string;
  predicate: string;
  target: string;
  kind: "image_plane" | "heuristic";
  confidence: number;
  basis: string;
}

export interface Scene {
  schema: "perception.scene.v1";
  objects: (DetectedObject & { region: string; level: "image_2d" })[];
  counts: Record<string, number>;
  relations: SceneRelation[];
  not_established: string[];
}

export type CameraEvent =
  | "consent_granted"
  | "consent_revoked"
  | "camera_started"
  | "camera_paused"
  | "camera_resumed"
  | "camera_stopped"
  | "camera_error"
  | "camera_disconnected"
  | "gesture_mode_changed"
  | "gesture_action"
  | "ocr_run"
  | "request_declined";

export interface PerceptionStatus {
  enabled: boolean;
  consent: boolean;
  camera: "off" | "on" | "paused";
  gesture_mode: string;
  stores_frames: false;
  face_recognition: false;
  processing: "local_browser";
  observation_ttl_s: number;
  latest_age_s: number | null;
  spatial: { levels: string[]; note: string };
  models: { name: string; task: string; licence: string; default: boolean; available: boolean }[];
}

/** One normalised landmark from the hand model (x, y in [0, 1] of the frame; z relative to the wrist). */
export interface Landmark { x: number; y: number; z: number }
