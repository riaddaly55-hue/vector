/** Lamps of the 3D studio in real units (Directive #6 M8): lumens, candela and lux decide how bright
 * a model looks. Model units are millimetres; a white surface at the reference illuminance has the
 * radiance 1 before the camera's exposure. */
import * as THREE from "three";

export type LampKind = "spot" | "bulb" | "panel";
export interface Lamp {
  kind: LampKind;
  lumen: number;
  /** colour temperature in kelvin */
  cct: number;
  /** colour of a coloured lamp instead, #rrggbb */
  hex?: string;
  /** full angle to half of the brightest candela (spot) */
  beam: number;
  /** direction from the model's centre, degrees */
  around: number;
  up: number;
  /** distance from the model's centre, mm */
  far: number;
}
export const newLamp = (radius: number, more: Partial<Lamp> = {}): Lamp => ({ kind: "spot", lumen: 800, cct: 4000, beam: 50, around: 35, up: 50, far: Math.round((radius * 2.6) / 10) * 10, ...more });

/** Linear sRGB of a black body with luminance 1: Planck's law over the CIE 1931 functions in the fit
 * of Wyman, Sloan and Shirley (2013); the same calculation as ``vector.lighting.leds``. */
export function cctColor(cct: number): [number, number, number] {
  const g = (x: number, mu: number, a: number, b: number) => Math.exp(-0.5 * ((x - mu) * (x < mu ? a : b)) ** 2);
  let x = 0, y = 0, z = 0;
  for (let nm = 380; nm <= 780; nm += 5) {
    const e = 1 / (nm ** 5 * (Math.exp(1.4387769e7 / (nm * cct)) - 1));
    x += e * (0.362 * g(nm, 442, 0.0624, 0.0374) + 1.056 * g(nm, 599.8, 0.0264, 0.0323) - 0.065 * g(nm, 501.1, 0.049, 0.0382));
    y += e * (0.821 * g(nm, 568.8, 0.0213, 0.0247) + 0.286 * g(nm, 530.9, 0.0613, 0.0322));
    z += e * (1.217 * g(nm, 437, 0.0845, 0.0278) + 0.681 * g(nm, 459, 0.0385, 0.0725));
  }
  const c = [3.2406 * x - 1.5372 * y - 0.4986 * z, -0.9689 * x + 1.8758 * y + 0.0415 * z, 0.0557 * x - 0.204 * y + 1.057 * z].map((v) => Math.max(0, v));
  const lum = 0.2126 * c[0]! + 0.7152 * c[1]! + 0.0722 * c[2]!;
  return [c[0]! / lum, c[1]! / lum, c[2]! / lum];
}
export const cctHex = (cct: number) => { const c = cctColor(cct), top = Math.max(...c); return `#${new THREE.Color(c[0] / top, c[1] / top, c[2] / top).getHexString()}`; };

const rad = Math.PI / 180;
const BEAM = 160;
/** Exponent of the beam I = I₀ cosᵐ, the one the light lab calculates with. */
export const order = (beam: number) => -Math.LN2 / Math.log(Math.cos((Math.min(beam, BEAM) / 2) * rad));
// three.js draws a spot as a soft-edged cone. A lamp here has an opening of 90° (cosine 0) and hands
// over the cosine of its half beam angle as the inner edge: then its light follows cosᵐ.
const OLD = "return smoothstep( coneCosine, penumbraCosine, angleCosine );";
THREE.ShaderChunk.lights_pars_begin = THREE.ShaderChunk.lights_pars_begin.replace(OLD, `return coneCosine < 0.0001 ? pow( max( angleCosine, 0.0 ), - 0.6931472 / log( penumbraCosine ) ) : ${OLD.slice(7)}`);
/** Candela in the middle: ∫ I₀ cosᵐ dΩ = 2π I₀ / (m + 1). */
export function candela(l: Lamp): number {
  return l.kind === "spot" ? (l.lumen * (order(l.beam) + 1)) / (2 * Math.PI) : l.kind === "bulb" ? l.lumen / (4 * Math.PI) : l.lumen / Math.PI;
}
/** Side of the square light panel, mm. */
export const panelSide = (l: Lamp) => l.far * 0.35;
/** Radius of the glowing face of a spot or bulb, mm. */
export const faceRadius = (l: Lamp) => Math.max(1.5, l.far * 0.028);
/** Brightness of the lamp's own glowing face, cd/m². */
export function nits(l: Lamp): number {
  if (l.kind === "panel") return l.lumen / (Math.PI * (panelSide(l) / 1000) ** 2);
  const a = Math.PI * (faceRadius(l) / 1000) ** 2;
  return l.kind === "spot" ? candela(l) / a : l.lumen / (4 * Math.PI * a);
}
/** Illuminance at the model's centre on a surface that faces the lamp, lux (no shadows). */
export const luxOf = (l: Lamp) => candela(l) / (l.far / 1000) ** 2;
/** Place of a lamp around a centre, y up. */
export function placeOf(l: Lamp, c: THREE.Vector3): THREE.Vector3 {
  const u = l.up * rad, a = l.around * rad;
  return new THREE.Vector3(c.x + l.far * Math.cos(u) * Math.sin(a), c.y + l.far * Math.sin(u), c.z + l.far * Math.cos(u) * Math.cos(a));
}

/** A part of the model that gives light. */
export interface Glow { lumen: number; cct: number }
/** Brightness of an evenly glowing matt surface, cd/m²; ``area`` in mm². */
export const glowNits = (g: Glow, area: number) => g.lumen / (Math.PI * Math.max(1, area) * 1e-6);

/** Light of ``cct`` seen by a camera whose white is ``white`` kelvin, luminance 1. */
export function seen(cct: number, white: number, hex?: string): THREE.Color {
  const a = hex ? new THREE.Color(hex).toArray() : cctColor(cct), b = cctColor(white), c = a.map((v, i) => v / b[i]!), y = 0.2126 * c[0]! + 0.7152 * c[1]! + 0.0722 * c[2]!;
  return new THREE.Color(c[0]! / y, c[1]! / y, c[2]! / y);
}

/** Lights and glowing bodies for the scene. ``ref``: illuminance that looks white. */
export function buildLamps(lamps: Lamp[], center: THREE.Vector3, ref: number, shadows: boolean, white = 6500): THREE.Group {
  const out = new THREE.Group(), k = Math.PI / ref;
  let shadow = 0;
  for (const l of lamps) {
    const color = seen(l.cct, white, l.hex), at = placeOf(l, center), node = new THREE.Group();
    const glow = Math.min(40, nits(l) * k);
    const face = new THREE.MeshBasicMaterial({ color: color.clone().multiplyScalar(glow), side: THREE.DoubleSide });
    const body = new THREE.MeshStandardMaterial({ color: 0x24211e, metalness: 0.7, roughness: 0.45 });
    node.position.copy(at);
    node.lookAt(center); // +z towards the model
    if (l.kind === "panel") {
      const side = panelSide(l), a = new THREE.RectAreaLight(color, nits(l) * k, side, side);
      a.rotation.y = Math.PI; // an area light shines along its own -z
      const back = new THREE.Mesh(new THREE.BoxGeometry(side * 1.04, side * 1.04, side * 0.03), body);
      back.position.z = -side * 0.02;
      node.add(a, new THREE.Mesh(new THREE.PlaneGeometry(side, side), face), back);
    } else {
      const r = faceRadius(l);
      if (l.kind === "bulb") {
        node.add(new THREE.PointLight(color, candela(l) * 1e6 * k, 0, 2), new THREE.Mesh(new THREE.SphereGeometry(r, 24, 16), face));
      } else {
        const s = new THREE.SpotLight(color, candela(l) * 1e6 * k, 0, Math.PI / 2, 1 - Math.min(l.beam, BEAM) / 180, 2);
        s.position.copy(at);
        s.target.position.copy(center);
        if (shadows && shadow++ < 4) {
          s.castShadow = true;
          s.shadow.focus = Math.min(0.75, (l.beam * 2.2) / 180); // the part of the beam that throws shadows
          s.shadow.mapSize.set(2048, 2048);
          s.shadow.camera.near = l.far * 0.05;
          s.shadow.camera.far = l.far * 6;
          s.shadow.radius = 6;
          s.shadow.bias = -0.0005;
        }
        out.add(s, s.target);
        const can = new THREE.Mesh(new THREE.CylinderGeometry(r * 1.25, r * 0.95, r * 2.4, 40, 1, false), body);
        can.rotation.x = Math.PI / 2;
        can.position.z = -r * 1.25;
        const disc = new THREE.Mesh(new THREE.CircleGeometry(r, 40), face);
        node.add(can, disc);
      }
    }
    out.add(node);
  }
  return out;
}

export function disposeLamps(g: THREE.Group): void {
  g.traverse((o) => {
    const m = o as THREE.Mesh;
    if (m.isMesh) { m.geometry.dispose(); (m.material as THREE.Material).dispose(); }
    if ((o as THREE.Light).isLight) (o as THREE.SpotLight).dispose?.();
  });
}
