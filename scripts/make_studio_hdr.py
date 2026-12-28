"""Make the light-studio picture that surrounds a model: ``studio.hdr`` (Radiance RGBE, 512 x 256).

An original picture: a dark warm room with soft boxes, brighter than white, so that metal and paint
have something to reflect. The live view (three.js) and Blender use the same file.
Run from the root of the repository: ``backend/.venv/bin/python scripts/make_studio_hdr.py``.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

WIDTH, HEIGHT = 512, 256
# centre (azimuth, elevation), half size (deg), soft edge (deg), brightness, colour
BOXES = (
    ((40.0, 52.0), (34.0, 17.0), 7.0, 11.0, (1.0, 0.96, 0.90)),  # key, high in front on the right
    ((-62.0, 22.0), (10.0, 34.0), 5.0, 4.5, (1.0, 0.93, 0.84)),  # upright strip on the left
    ((118.0, 20.0), (6.0, 38.0), 4.0, 7.0, (1.0, 0.86, 0.68)),  # upright strip behind, right
    ((-138.0, 30.0), (22.0, 9.0), 5.0, 6.0, (1.0, 0.82, 0.60)),  # behind, left
    ((0.0, 86.0), (180.0, 9.0), 6.0, 3.0, (1.0, 0.97, 0.93)),  # round light in the ceiling
)


def studio() -> np.ndarray:
    az = (np.arange(WIDTH) + 0.5) / WIDTH * 360.0 - 180.0
    el = 90.0 - (np.arange(HEIGHT) + 0.5) / HEIGHT * 180.0
    a, e = np.meshgrid(az, el)
    # the room: dark, a little lighter towards the horizon; the floor gives back some light
    room = 0.05 + 0.10 * np.exp(-((e / 28.0) ** 2)) + 0.05 * (e < 0) * np.exp(-((e + 35) / 30) ** 2)
    out = room[..., None] * np.array([1.0, 0.90, 0.78])
    for (ca, ce), (wa, we), soft, power, colour in BOXES:
        da = np.abs((a - ca + 180.0) % 360.0 - 180.0) - wa
        de = np.abs(e - ce) - we
        edge = np.clip(0.5 - np.maximum(da, de) / soft, 0.0, 1.0)
        out += (edge * edge * (3 - 2 * edge) * power)[..., None] * np.array(colour)
    return out


def rgbe(picture: np.ndarray) -> bytes:
    top = picture.max(axis=2)
    mantissa, exponent = np.frexp(top)
    scale = np.where(top > 1e-32, mantissa * 256.0 / np.maximum(top, 1e-32), 0.0)
    data = np.zeros((HEIGHT, WIDTH, 4), np.uint8)
    data[..., :3] = np.clip(picture * scale[..., None], 0, 255)
    data[..., 3] = np.where(top > 1e-32, exponent + 128, 0)
    out = bytearray(b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y %d +X %d\n" % (HEIGHT, WIDTH))
    for row in data:
        out += bytes((2, 2, WIDTH >> 8, WIDTH & 255))
        for channel in row.T:
            out += _packed(channel.tolist())
    return bytes(out)


def _packed(values: list[int]) -> bytes:
    """Radiance run-length coding: runs of 4 or more equal bytes, the rest as they are."""
    out, i, plain = bytearray(), 0, bytearray()

    def flush() -> None:
        for k in range(0, len(plain), 128):
            part = plain[k : k + 128]
            out.append(len(part))
            out.extend(part)
        plain.clear()

    while i < len(values):
        n = 1
        while i + n < len(values) and n < 127 and values[i + n] == values[i]:
            n += 1
        if n >= 4:
            flush()
            out.extend((128 + n, values[i]))
        else:
            plain.extend(values[i : i + n])
        i += n
    flush()
    return bytes(out)


if __name__ == "__main__":
    data = rgbe(studio())
    root = Path(__file__).resolve().parents[1]
    for to in ("frontend/src/render3d/studio.hdr", "backend/src/vector/forge/render/studio.hdr"):
        (root / to).write_bytes(data)
        print(to, len(data), "bytes")
