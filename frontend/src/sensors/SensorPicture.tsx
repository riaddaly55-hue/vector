/** What a thermal camera of this size and noise would show: a simulated picture, one square per
 * pixel, computed from the result (pixels on the target, contrast, NETD). */
import { useEffect, useRef } from "react";
import { gauss } from "./sight";

export function SensorPicture({ width, height, pixels, contrast, noise, label }: { width: number; height: number; pixels: number; contrast: number; noise: number; label: string }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = ref.current, g = c?.getContext("2d");
    if (!c || !g) return;
    c.width = width; c.height = height;
    const img = g.createImageData(width, height), rnd = gauss(7), r = pixels / 2, cx = width / 2 + 0.3, cy = height / 2 - 0.2, full = Math.max(Math.abs(contrast), 6 * noise), low = Math.min(0, contrast) - 3 * noise;
    for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) {
      // the share of the pixel that the round target fills
      let n = 0;
      if (Math.hypot(x + 0.5 - cx, y + 0.5 - cy) < r + 1) for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) if (Math.hypot(x + (i + 0.5) / 4 - cx, y + (j + 0.5) / 4 - cy) <= r) n++;
      const v = Math.min(1, Math.max(0, ((n / 16) * contrast + rnd() * noise - low) / (full + 3 * noise))), k = (y * width + x) * 4;
      img.data.set([Math.min(255, 20 + 330 * v), Math.max(0, 300 * v - 60), Math.max(0, 420 * (v - 0.6)), 255], k);
    }
    g.putImageData(img, 0, 0);
  }, [width, height, pixels, contrast, noise]);
  return <figure className="vx-sn-picture"><figcaption>{label}</figcaption><canvas ref={ref} role="img" aria-label={label} data-testid="sn-picture" style={{ aspectRatio: `${width} / ${height}` }} /></figure>;
}
