/** Rotor shapes shared by the concept scenes and the flight playback (y up, disk in the xz plane). */
import * as THREE from "three";

/** A twisted, tapered fan blade: radius r0..r1, chord and pitch vary along the span. */
export function bladeGeometry(r0: number, r1: number, chord: number): THREE.BufferGeometry {
  const g = new THREE.PlaneGeometry(1, 1, 14, 6);
  const p = g.attributes.position as THREE.BufferAttribute;
  for (let i = 0; i < p.count; i++) {
    const u = p.getX(i) + 0.5, v = p.getY(i);
    const pitch = 0.95 - 0.6 * u;
    const c = chord * (1 - 0.25 * u) * v;
    const camber = 0.12 * chord * (1 - 4 * v * v);
    p.setXYZ(i, r0 + (r1 - r0) * u, c * Math.sin(pitch) + camber * Math.cos(pitch), c * Math.cos(pitch) - camber * Math.sin(pitch));
  }
  g.computeVertexNormals();
  return g;
}

/** An open cylinder whose colour fades to black (invisible when additive) toward the bottom. */
export function fadingTube(top: number, bottom: number, height: number): THREE.BufferGeometry {
  const g = new THREE.CylinderGeometry(top, bottom, height, 64, 12, true);
  const p = g.attributes.position as THREE.BufferAttribute, c = new Float32Array(p.count * 3), o = new THREE.Color(0xef792f);
  for (let i = 0; i < p.count; i++) {
    const f = Math.max(0, p.getY(i) / height + 0.5) ** 2;
    c.set([o.r * f, o.g * f, o.b * f], 3 * i);
  }
  g.setAttribute("color", new THREE.BufferAttribute(c, 3));
  return g;
}
