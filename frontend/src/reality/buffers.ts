/** Decode the backend's base64 little-endian render buffers (float32 positions/normals, uint32 indices). */

function bytes(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

const LITTLE = new Uint8Array(new Uint32Array([1]).buffer)[0] === 1;

function view<T extends Float32Array | Uint32Array>(raw: Uint8Array, Make: { new (b: ArrayBuffer): T }, read: (dv: DataView, o: number) => number): T {
  if (raw.byteLength % 4 !== 0) throw new Error("buffer length is not a multiple of 4");
  if (LITTLE) return new Make(raw.slice().buffer);
  const out = new Make(new ArrayBuffer(raw.byteLength));
  const dv = new DataView(raw.buffer, raw.byteOffset, raw.byteLength);
  for (let i = 0; i < out.length; i++) out[i] = read(dv, i * 4);
  return out;
}

export interface Decoded {
  positions: Float32Array;
  normals: Float32Array;
  indices: Uint32Array;
}

export function decode(b: { encoding: string; positions: string; normals: string; indices: string }): Decoded {
  if (b.encoding !== "base64-le") throw new Error(`unsupported buffer encoding ${b.encoding}`);
  const positions = view(bytes(b.positions), Float32Array, (dv, o) => dv.getFloat32(o, true));
  const normals = view(bytes(b.normals), Float32Array, (dv, o) => dv.getFloat32(o, true));
  const indices = view(bytes(b.indices), Uint32Array, (dv, o) => dv.getUint32(o, true));
  if (positions.length !== normals.length || positions.length % 3 !== 0) throw new Error("positions and normals differ in length");
  const n = positions.length / 3;
  for (let i = 0; i < indices.length; i++) if (indices[i]! >= n) throw new Error("index out of range");
  return { positions, normals, indices };
}
