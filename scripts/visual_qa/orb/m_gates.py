"""Gates M-1 and M-2 of docs/capability-quality-gates.md, as defined, on a renderer capture (analysis tool).

    python -I m_gates.py <orb-motion-measurements.json> <idle motion.json> <idle motion2.json> \
        <burst motion.json> <burst motion2.json> [frames before the burst, default 3]

The four renderer files are the outputs of analyze.py and analyze2.py on captures rescaled with rescale.py:
an idle run, and a run whose frames start a few frames before an alert burst. The clip's values come from
the committed measurements (phase A: frames 3-14; phase D: frames 30-39). Prints one JSON object with each
measure, the clip's value, the limit and the verdict; exit status 1 if a gate fails.

Optical flow measures texture motion. Since Day 2.1 the renderer moves the art's own structure, so both gates
see it; light alone would be invisible to them, which is why a gate never accepts light in place of motion.
"""

from __future__ import annotations

import json
import sys

import numpy as np

FPS = 50 / 3
QUADRANTS = ("E", "S", "W", "N")


def load(path: str) -> dict:
    with open(path) as fh:
        return json.load(fh)


def median(values: list[float]) -> float:
    return float(np.median([v for v in values if v is not None]))


def within(value: float, ref: float, rel: float, absolute: float = 0.0) -> bool:
    return abs(value - ref) <= max(rel * abs(ref), absolute)


def main() -> int:
    ref = load(sys.argv[1])
    idle_doc = load(sys.argv[2])
    idle = idle_doc["frames"]
    idle2 = load(sys.argv[3])
    burst = load(sys.argv[4])["frames"]
    burst2 = load(sys.argv[5])
    before = int(sys.argv[6]) if len(sys.argv) > 6 else 3
    radius = ref["motion_frames"][0]["r95"]
    flow_a = [r for r in ref["flow_frames"] if 3 <= r["frame"] <= 14]
    flow_d = [r for r in ref["flow_frames"] if r["frame"] >= 30]
    motion_d = [r for r in ref["motion_frames"] if r["frame"] >= 30]
    rows = idle2[1:]  # frame 1 has no flow
    out: dict[str, dict] = {"M-1": {}, "M-2": {}}

    # M-1: steady motion against phase A
    m1 = out["M-1"]
    for k, name in enumerate(QUADRANTS):
        mine = median([r["outer_vt_quadrants_E_S_W_N_px_s"][k] for r in rows])
        clip = median([r["outer_vt_quadrants_E_S_W_N_px_s"][k] for r in flow_a])
        m1["shell_" + name] = {"renderer_px_s": round(mine, 2), "clip_px_s": round(clip, 2), "limit": "within 20 % or 2 px/s", "pass": within(mine, clip, 0.2, 2.0)}
    centre = len(rows[0]["u_strips_px_s"]) // 2
    mine = median([r["u_strips_px_s"][centre] for r in rows])
    clip = median([r["u_strips_px_s"][centre] for r in flow_a])
    m1["yaw_u"] = {"renderer_px_s": round(mine, 3), "clip_px_s": round(clip, 3), "limit": "within 20 %", "pass": within(mine, clip, 0.2)}
    swirl = median([f.get("core_omega_deg_s") for f in idle])
    m1["core_swirl"] = {"renderer_deg_s": round(swirl, 3), "limit": "0.5 to 3.5 deg/s", "pass": 0.5 <= swirl <= 3.5}
    bg = idle_doc["summary"]["background_flow_px_per_frame"]
    m1["background"] = {"renderer_px_frame": bg, "limit": "0 (median |u|, |v| <= 0.05 px/frame); also the camera check", "pass": bg["median_abs_u"] <= 0.05 and bg["median_abs_v"] <= 0.05}
    m1["frame_mad"] = {"renderer": round(median([r["mad"] for r in rows]), 3), "clip": round(median([r["mad"] for r in flow_a]), 3), "note": "information only"}
    m1["pass"] = all(v["pass"] for v in m1.values() if isinstance(v, dict) and "pass" in v)

    # M-2: burst against phase D
    m2 = out["M-2"]
    speed = [max(abs(v) for v in r["outer_vt_quadrants_E_S_W_N_px_s"]) if r.get("outer_vt_quadrants_E_S_W_N_px_s") else 0.0 for r in burst2]
    for k, f in enumerate(burst):
        if f.get("outer_speed_px_s") is not None:
            speed[k] = max(speed[k], abs(f["outer_speed_px_s"]))
    peak = max(speed)
    clip_peak = max(max(abs(v) for v in r["outer_vt_quadrants_E_S_W_N_px_s"]) for r in flow_d if r.get("outer_vt_quadrants_E_S_W_N_px_s"))
    m2["peak_shell_speed"] = {"renderer_R_s": round(peak / radius, 3), "renderer_px_s": round(peak, 2), "clip_R_s": round(clip_peak / radius, 3), "limit": "0.9 to 1.3 R/s", "pass": 0.9 <= peak / radius <= 1.3}
    # growth from the burst's first frame to its largest r95, as the spec's +8.8 % (clip frame 30 to 38)
    r95 = [f["r95"] for f in burst]
    growth = max(r95[before:]) / r95[before] - 1
    clip_growth = max(r["r95"] for r in motion_d) / motion_d[0]["r95"] - 1
    m2["radius_growth"] = {"renderer_pct": round(100 * growth, 2), "clip_pct": round(100 * clip_growth, 2), "limit": "7 to 10 %", "pass": 0.07 <= growth <= 0.10}
    base = float(np.median(speed[1:before + 1])) if before > 1 else speed[1]
    high = [k for k, v in enumerate(speed) if v >= base + 0.5 * (peak - base)]
    duration = (high[-1] - high[0] + 1) / FPS if high else 0.0
    m2["duration"] = {"renderer_s": round(duration, 3), "method": "frames at or above half the peak over the pre-burst speed", "limit": "0.45 to 0.65 s", "pass": 0.45 <= duration <= 0.65}
    m2["identity_after_recovery"] = {"note": "V-2 on every frame is checked by motion_report.py"}
    m2["pass"] = all(v["pass"] for v in m2.values() if isinstance(v, dict) and "pass" in v)

    print(json.dumps(out, indent=1))
    return 0 if m1["pass"] and m2["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
