/**
 * Physically based material presets for the studio renderer (Directive #5 item D). The forge worker tags
 * every mesh with a preset name; the same names drive the offline Blender renderer
 * (backend vector/forge/render), so the real-time and offline looks agree. Colours stay neutral or warm
 * (the V.E.C.T.O.R. identity): metals, gloss paint in amber/white/black, rubber, glass, gold, copper.
 */
import * as THREE from "three";

export interface Preset {
  label: string;
  color: string;
  metalness: number;
  roughness: number;
  clearcoat?: number;
  clearcoatRoughness?: number;
  emissive?: string;
  emissiveIntensity?: number;
  anisotropy?: number;
  sheen?: number;
  transmission?: number;
  ior?: number;
}

export const PRESETS: Record<string, Preset> = {
  aluminum_brushed: { label: "Brushed aluminium", color: "#c9c7c3", metalness: 1, roughness: 0.4 },
  aluminum_anodized_silver: { label: "Anodized aluminium (silver)", color: "#bdbab4", metalness: 0.9, roughness: 0.38 },
  anodized_dark: { label: "Anodized aluminium (graphite)", color: "#2b2b2d", metalness: 0.85, roughness: 0.42 },
  anodized_orange: { label: "Anodized aluminium (amber)", color: "#c8701e", metalness: 0.8, roughness: 0.36 },
  gunmetal: { label: "Gunmetal", color: "#3d3d3f", metalness: 1, roughness: 0.3 },
  steel_polished: { label: "Polished steel", color: "#d8d6d2", metalness: 1, roughness: 0.12 },
  steel_black_oxide: { label: "Black-oxide steel", color: "#1d1d1e", metalness: 0.9, roughness: 0.42 },
  steel_zinc: { label: "Zinc-plated steel", color: "#bab6ad", metalness: 1, roughness: 0.28 },
  servo_black: { label: "Servo case (ABS, black)", color: "#161616", metalness: 0, roughness: 0.5, clearcoat: 0.15 },
  motor_black: { label: "Motor laminations (black paint)", color: "#1b1b1b", metalness: 0.25, roughness: 0.55, clearcoat: 0.2 },
  plastic_white: { label: "ABS (white)", color: "#e9e5dd", metalness: 0, roughness: 0.42 },
  plastic_black: { label: "ABS (black)", color: "#121212", metalness: 0, roughness: 0.45 },
  plastic_yellow: { label: "Nylon (amber)", color: "#e1a83a", metalness: 0, roughness: 0.4 },
  paint_gloss_orange: { label: "Gloss paint (amber)", color: "#e27a1c", metalness: 0.1, roughness: 0.28, clearcoat: 1, clearcoatRoughness: 0.08 },
  paint_gloss_white: { label: "Gloss paint (white)", color: "#efebe4", metalness: 0.05, roughness: 0.25, clearcoat: 1, clearcoatRoughness: 0.08 },
  paint_gloss_black: { label: "Gloss paint (black)", color: "#0e0e0e", metalness: 0.1, roughness: 0.22, clearcoat: 1, clearcoatRoughness: 0.06 },
  carbon: { label: "Carbon fibre (clear coat)", color: "#202020", metalness: 0.3, roughness: 0.35, clearcoat: 1, clearcoatRoughness: 0.05 },
  rubber_black: { label: "Rubber", color: "#0d0d0d", metalness: 0, roughness: 0.92, sheen: 0.3 },
  pcb_black: { label: "PCB (black solder mask)", color: "#141311", metalness: 0.1, roughness: 0.38, clearcoat: 0.6 },
  display_glass: { label: "Display glass", color: "#060606", metalness: 0, roughness: 0.04, clearcoat: 1, clearcoatRoughness: 0.02 },
  emissive_amber: { label: "Emissive (amber)", color: "#2a1606", metalness: 0, roughness: 0.3, emissive: "#ffae3d", emissiveIntensity: 4 },
  emissive_soft: { label: "Emissive (soft amber)", color: "#2a1606", metalness: 0, roughness: 0.9, emissive: "#ff9a2e", emissiveIntensity: 0.6 },
  emissive_white: { label: "Emissive (white)", color: "#222222", metalness: 0, roughness: 0.3, emissive: "#fff4e0", emissiveIntensity: 4 },
  cell_wrap: { label: "Cell wrap (amber PVC)", color: "#c4561d", metalness: 0, roughness: 0.3, clearcoat: 0.8 },
  pack_wrap: { label: "Pack shrink wrap", color: "#d58a2c", metalness: 0, roughness: 0.34, clearcoat: 0.6 },
  copper: { label: "Copper", color: "#b8723d", metalness: 1, roughness: 0.3 },
  gold: { label: "Gold plating", color: "#d6a33a", metalness: 1, roughness: 0.2 },
  brass: { label: "Brass", color: "#c49a4a", metalness: 1, roughness: 0.25 },
  frosted_glass: { label: "Frosted polycarbonate", color: "#f1ece4", metalness: 0, roughness: 0.35, transmission: 0.85, ior: 1.58 },
};

export const PRESET_NAMES = Object.keys(PRESETS);

const cache = new Map<string, THREE.MeshPhysicalMaterial>();

/** Fine brushing lines on metal, computed from the position on the part (mm), so no texture or UV map is
 * needed. They fade out where a line would be thinner than a pixel, or the surface would flicker. */
const GRAIN: Record<string, number> = { aluminum_brushed: 1, gunmetal: 0.7, steel_polished: 0.35 };
const LINES = `
varying vec3 vOnPart;
float cellNoise(vec2 q) { return fract(sin(dot(q, vec2(12.9898, 78.233))) * 43758.5453); }
float brushing(vec3 p) {
  // one direction per face: along the part, never diagonal; faces that look sideways use the height
  bool sideways = abs(normalize(cross(dFdx(p), dFdy(p))).y) > 0.9;
  vec2 q = sideways ? vec2(p.z * 3.0, p.x * 0.05) : vec2(p.y * 3.0, (p.x + p.z) * 0.05);
  vec2 i = floor(q), f = fract(q); f = f * f * (3.0 - 2.0 * f);
  float n = mix(mix(cellNoise(i), cellNoise(i + vec2(1.0, 0.0)), f.x), mix(cellNoise(i + vec2(0.0, 1.0)), cellNoise(i + 1.0), f.x), f.y);
  return (n - 0.5) * clamp(1.6 - fwidth(q.x), 0.0, 1.0);
}`;

function brushed(m: THREE.Material, amount: number): void {
  m.onBeforeCompile = (shader) => {
    shader.vertexShader = shader.vertexShader
      .replace("#include <common>", "#include <common>\nvarying vec3 vOnPart;")
      .replace("#include <begin_vertex>", "#include <begin_vertex>\nvOnPart = position;");
    shader.fragmentShader = shader.fragmentShader
      .replace("#include <common>", `#include <common>${LINES}`)
      .replace("#include <roughnessmap_fragment>",
        `#include <roughnessmap_fragment>
         float line = brushing(vOnPart) * ${amount.toFixed(2)};
         roughnessFactor = clamp(roughnessFactor + 0.3 * line, 0.05, 1.0);
         diffuseColor.rgb *= 1.0 + 0.22 * line;`);
  };
  m.customProgramCacheKey = () => `brushed-${amount}`;
}

/** A shared material for a preset name; unknown names fall back to brushed aluminium. */
export function material(name: string | undefined): THREE.MeshPhysicalMaterial {
  const key = name && PRESETS[name] ? name : "aluminum_brushed";
  const hit = cache.get(key);
  if (hit) return hit;
  const p = PRESETS[key]!;
  const m = new THREE.MeshPhysicalMaterial({
    color: new THREE.Color(p.color),
    metalness: p.metalness,
    roughness: p.roughness,
    clearcoat: p.clearcoat ?? 0,
    clearcoatRoughness: p.clearcoatRoughness ?? 0.1,
    anisotropy: p.anisotropy ?? 0,
    sheen: p.sheen ?? 0,
    transmission: p.transmission ?? 0,
    ior: p.ior ?? 1.5,
    envMapIntensity: 1,
  });
  if (p.emissive) {
    m.emissive = new THREE.Color(p.emissive);
    m.emissiveIntensity = p.emissiveIntensity ?? 1;
  }
  if (GRAIN[key]) brushed(m, GRAIN[key]);
  m.name = key;
  cache.set(key, m);
  return m;
}
