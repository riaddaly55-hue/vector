/**
 * Pure helpers for the Earth globe (no three.js, no DOM): decode the backend's terrain grid, sample it,
 * colour it in the golden-on-black identity and place points on the sphere. The globe module and the tests
 * share them, so what the tests check is what the globe draws.
 */

export interface TerrainGrid {
  width: number;
  height: number;
  /** metres, row 0 northernmost, column 0 at 180° W; NaN where the source has no data */
  values: Float32Array;
}

/** Decode `int16 little-endian, metres, base64` (the `earth.terrain` encoding). `nodata` becomes NaN. */
export function decodeGrid(b64: string, width: number, height: number, nodata: number): TerrainGrid {
  const bin = atob(b64);
  if (bin.length !== width * height * 2) throw new Error(`terrain grid is ${bin.length} bytes, expected ${width * height * 2}`);
  const values = new Float32Array(width * height);
  for (let i = 0; i < values.length; i++) {
    let v = bin.charCodeAt(2 * i) | (bin.charCodeAt(2 * i + 1) << 8);
    if (v >= 0x8000) v -= 0x10000;
    values[i] = v === nodata ? NaN : v;
  }
  return { width, height, values };
}

/** Bilinear sample at (lat, lon) between cell centres; longitude wraps; NaN if any neighbour has no data. */
export function sampleGrid(g: TerrainGrid, lat: number, lon: number): number {
  const d = 360 / g.width;
  const fx = (lon + 180) / d - 0.5;
  const fy = Math.min(Math.max((90 - lat) / d - 0.5, 0), g.height - 1);
  const x0 = Math.floor(fx);
  const y0 = Math.floor(fy);
  const tx = fx - x0;
  const ty = fy - y0;
  const y1 = Math.min(y0 + 1, g.height - 1);
  const wrap = (x: number) => ((x % g.width) + g.width) % g.width;
  const at = (x: number, y: number) => g.values[y * g.width + wrap(x)]!;
  const top = at(x0, y0) * (1 - tx) + at(x0 + 1, y0) * tx;
  const bottom = at(x0, y1) * (1 - tx) + at(x0 + 1, y1) * tx;
  return top * (1 - ty) + bottom * ty;
}

type RGB = [number, number, number];
const hex = (h: number): RGB => [((h >> 16) & 255) / 255, ((h >> 8) & 255) / 255, (h & 255) / 255];

/** Elevation ramp stops (metres → colour): deep ocean near-black, land rising through gold to white-hot. */
export const RAMP: [number, RGB][] = [
  [-8000, hex(0x050302)],
  [-4000, hex(0x120c05)],
  [-200, hex(0x2a1b09)],
  [-1, hex(0x3a260c)],
  [0, hex(0x6b4716)],
  [500, hex(0x9c6a20)],
  [1500, hex(0xc48a2c)],
  [3000, hex(0xf2bd5c)],
  [5500, hex(0xfff6e0)],
];
/** Cells without data (poleward of ±85.05° in Web Mercator tiles): a flat neutral, never a guessed value. */
export const NO_DATA: RGB = hex(0x1c1a18);

export function elevationColor(m: number): RGB {
  if (!Number.isFinite(m)) return NO_DATA;
  if (m <= RAMP[0]![0]) return RAMP[0]![1];
  for (let i = 1; i < RAMP.length; i++) {
    const [m1, c1] = RAMP[i]!;
    if (m <= m1) {
      const [m0, c0] = RAMP[i - 1]!;
      const t = (m - m0) / (m1 - m0);
      return [c0[0] + (c1[0] - c0[0]) * t, c0[1] + (c1[1] - c0[1]) * t, c0[2] + (c1[2] - c0[2]) * t];
    }
  }
  return RAMP[RAMP.length - 1]![1];
}

/** sRGB transfer to linear (IEC 61966-2-1): the ramp is written in sRGB, three.js shades in linear. */
export function srgbToLinear(c: number): number {
  return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
}

/** Y up (north), longitude 0 on +X, 90° E on −Z. */
export function latLonToVec3(lat: number, lon: number, r: number): [number, number, number] {
  const la = (lat * Math.PI) / 180;
  const lo = (lon * Math.PI) / 180;
  return [r * Math.cos(la) * Math.cos(lo), r * Math.sin(la), -r * Math.cos(la) * Math.sin(lo)];
}

export function vec3ToLatLon(x: number, y: number, z: number): [number, number] {
  const r = Math.hypot(x, y, z);
  return [(Math.asin(y / r) * 180) / Math.PI, (Math.atan2(-z, x) * 180) / Math.PI];
}

export const EARTH_RADIUS_M = 6_371_000;

/**
 * Sphere mesh data for the grid: (rows+1) × (cols+1) vertices on a regular latitude/longitude lattice,
 * radius 1 + exaggeration × elevation / R (sea level and no-data at radius 1), vertex colours from the ramp.
 */
export function sphereMesh(g: TerrainGrid, rows: number, exaggeration: number) {
  const cols = rows * 2;
  const n = (rows + 1) * (cols + 1);
  const positions = new Float32Array(n * 3);
  const colors = new Float32Array(n * 3);
  let k = 0;
  for (let j = 0; j <= rows; j++) {
    const lat = 90 - (j * 180) / rows;
    for (let i = 0; i <= cols; i++) {
      const lon = -180 + (i * 360) / cols;
      const m = sampleGrid(g, lat, lon);
      const r = 1 + (Number.isFinite(m) ? (Math.max(m, 0) * exaggeration) / EARTH_RADIUS_M : 0);
      const p = latLonToVec3(lat, lon, r);
      const c = elevationColor(m);
      positions.set(p, k * 3);
      colors.set(c, k * 3);
      k++;
    }
  }
  const indices = new Uint32Array(rows * cols * 6);
  let q = 0;
  for (let j = 0; j < rows; j++) {
    for (let i = 0; i < cols; i++) {
      const a = j * (cols + 1) + i;
      const b = a + cols + 1;
      indices.set([a, b, a + 1, a + 1, b, b + 1], q);
      q += 6;
    }
  }
  return { positions, colors, indices };
}

/**
 * Coast lines: where the terrain crosses sea level, as pairs of points [lat, lon, lat, lon, …] (marching squares
 * between cell centres, wrapping at 180°). Land below sea level counts as sea: the grid holds heights only.
 */
export function coastLines(g: TerrainGrid): number[] {
  const out: number[] = [];
  const d = 360 / g.width;
  const h = (x: number, y: number) => g.values[y * g.width + (x % g.width)]!;
  for (let y = 0; y + 1 < g.height; y++) {
    for (let x = 0; x < g.width; x++) {
      const v = [h(x, y), h(x + 1, y), h(x + 1, y + 1), h(x, y + 1)] as const;
      if (v.some((q) => !Number.isFinite(q))) continue;
      const lat = 90 - (y + 0.5) * d;
      const lon = -180 + (x + 0.5) * d;
      const corner = [[lat, lon], [lat, lon + d], [lat - d, lon + d], [lat - d, lon]] as const;
      const cuts: [number, number][] = [];
      for (let i = 0; i < 4; i++) {
        const j = (i + 1) % 4;
        const [a, b] = [v[i]!, v[j]!];
        if (a > 0 === b > 0) continue;
        const t = a / (a - b);
        cuts.push([corner[i]![0] + (corner[j]![0] - corner[i]![0]) * t, corner[i]![1] + (corner[j]![1] - corner[i]![1]) * t]);
      }
      for (let i = 0; i + 1 < cuts.length; i += 2) out.push(...cuts[i]!, ...cuts[i + 1]!);
    }
  }
  return out;
}

export interface Quake {
  id: string;
  time: string;
  time_ms: number;
  magnitude: number;
  magnitude_type?: string | null;
  place: string;
  latitude: number;
  longitude: number;
  depth_km: number | null;
  status?: string | null;
  tsunami_flag?: boolean;
  url?: string | null;
}

/** Events that happened at or before `t` (ms), and within `windowMs` of it when given. */
export function quakesAt(events: Quake[], t: number, windowMs?: number): Quake[] {
  return events.filter((e) => e.time_ms <= t && (windowMs === undefined || e.time_ms > t - windowMs));
}

/** Display size only (not a physical scale): the marker grows ×10^0.25 ≈ 1.78 per magnitude unit. */
export function quakeSize(magnitude: number): number {
  return Math.max(0.004, 0.006 * Math.pow(10, 0.25 * (magnitude - 4.5)));
}

/** A regular latitude/longitude field (e.g. an ERA5 monthly anomaly frame from `earth.reanalysis_anomaly`). */
export interface Field {
  width: number;
  height: number;
  /** centre longitude of column 0 and centre latitude of row 0 (northernmost), degrees */
  lon0: number;
  lat0: number;
  /** cell size in degrees (equal in latitude and longitude) */
  step: number;
  /** null where the source has no value (sea temperature on land) */
  values: ArrayLike<number | null>;
  /** anomaly at the end of the colour scale (6 when absent: kelvin), or the range of a map of mean values */
  span?: number;
  range?: [number, number];
}

/**
 * Bilinear sample between cell centres; longitude wraps, latitude clamps at the outermost rows. NaN where the
 * nearest cell is empty; an empty neighbour takes no part.
 */
export function sampleField(f: Field, lat: number, lon: number): number {
  const fx = (((lon - f.lon0) / f.step) % f.width + f.width) % f.width;
  const fy = Math.min(Math.max((f.lat0 - lat) / f.step, 0), f.height - 1);
  const x0 = Math.floor(fx);
  const y0 = Math.floor(fy);
  const tx = fx - x0;
  const ty = fy - y0;
  const x1 = (x0 + 1) % f.width;
  const y1 = Math.min(y0 + 1, f.height - 1);
  const at = (x: number, y: number) => f.values[y * f.width + x] ?? NaN;
  if (Number.isNaN(at(tx < 0.5 ? x0 : x1, ty < 0.5 ? y0 : y1))) return NaN;
  let sum = 0;
  let weight = 0;
  for (const [x, y, w] of [[x0, y0, (1 - tx) * (1 - ty)], [x1, y0, tx * (1 - ty)], [x0, y1, (1 - tx) * ty], [x1, y1, tx * ty]] as const) {
    const v = at(x, y);
    if (Number.isNaN(v)) continue;
    sum += v * w;
    weight += w;
  }
  return sum / weight;
}

/** Colour of a value: the anomaly ramp stretched to the field's span, or a dark-to-bright ramp over its range. */
export function fieldColor(f: Field, v: number): RGB {
  if (!Number.isFinite(v)) return NO_DATA;
  if (!f.range) return anomalyColor((v * 6) / (f.span ?? 6));
  const [lo, hi] = f.range;
  const t = Math.min(Math.max((v - lo) / (hi - lo || 1), 0), 1) * (MEAN_RAMP.length - 1);
  const i = Math.min(Math.floor(t), MEAN_RAMP.length - 2);
  const [a, b] = [MEAN_RAMP[i]!, MEAN_RAMP[i + 1]!];
  const k = t - i;
  return [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k];
}

/** Map of mean values, evenly spaced from the lowest to the highest value. */
export const MEAN_RAMP: RGB[] = [0x120c05, 0x3d2509, 0x7d4a10, 0xc67d1d, 0xf3b64c, 0xfff2d6].map(hex);

/**
 * Diverging anomaly ramp (kelvin → sRGB) in the golden-on-black identity: below normal fades to pale ash,
 * above normal burns through amber to orange-gold, and zero is a dark neutral so both extremes stand out.
 */
export const ANOMALY_RAMP: [number, RGB][] = [
  [-6, hex(0xe8dfd2)],
  [-3, hex(0xa89c8c)],
  [-1, hex(0x6e6458)],
  [0, hex(0x2e2822)],
  [1, hex(0x8a4a12)],
  [3, hex(0xe07a1e)],
  [6, hex(0xffc46a)],
];

export function anomalyColor(k: number): RGB {
  if (!Number.isFinite(k)) return NO_DATA;
  const r = ANOMALY_RAMP;
  if (k <= r[0]![0]) return r[0]![1];
  for (let i = 1; i < r.length; i++) {
    const [k1, c1] = r[i]!;
    if (k <= k1) {
      const [k0, c0] = r[i - 1]!;
      const t = (k - k0) / (k1 - k0);
      return [c0[0] + (c1[0] - c0[0]) * t, c0[1] + (c1[1] - c0[1]) * t, c0[2] + (c1[2] - c0[2]) * t];
    }
  }
  return r[r.length - 1]![1];
}
