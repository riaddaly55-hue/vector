"""Apply the reference-device gates (P-1, P-2) to probe results from the Chromebook.

    python3 scripts/device/summarise.py <probe.json> [<probe.json> ...] [--task-manager-mb N]

Each <probe.json> is a file saved from the HUD's device probe (`?bench=p1` or `?bench=p2`;
see README.md). Prints a Markdown table for docs/verification/. A gate is evaluated only for
results measured in ChromeOS (the user agent says so); anything else is reported as "not
evaluated", never as a pass, so a development machine can never produce a device claim.
Standard library only.

Exit status: 0 when every evaluated gate passes, 1 when one fails, 2 on unreadable input.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

# docs/capability-quality-gates.md
P1_FIRST_FRAME_MS = 2000.0
P2_MIN_FPS = 30.0
P2_MAX_P95_MS = 40.0
P2_MAX_TAB_MB = 300.0


def is_chromeos(result: dict[str, Any]) -> bool:
    dev = result.get("device", {})
    platform = str(dev.get("platform") or "")
    return platform.replace(" ", "").lower() == "chromeos" or "CrOS" in str(
        dev.get("user_agent", "")
    )


def device_line(result: dict[str, Any]) -> str:
    dev = result.get("device", {})
    gl = result.get("graphics", {}).get("webgl2", {}) or {}
    gpu = result.get("graphics", {}).get("webgpu", {}) or {}
    return (
        f"{dev.get('platform') or '?'}; {dev.get('hardware_concurrency')} threads; "
        f"~{dev.get('device_memory_gb')} GB; screen {dev.get('screen', {}).get('width')}x"
        f"{dev.get('screen', {}).get('height')} at DPR {dev.get('device_pixel_ratio')}; "
        f"WebGL2 {'yes: ' + str(gl.get('renderer')) if gl.get('available') else 'no'}; "
        f"WebGPU {'yes' if gpu.get('available') else 'no'}"
    )


def p1_rows(result: dict[str, Any], device_ok: bool) -> list[tuple[str, str, str, str]]:
    st = result.get("startup", {})
    frame = (st.get("orb_first_frame_presented") or {}).get("ms")
    nav = st.get("navigation") or {}
    js = st.get("bytes", {}).get("js", {})
    cold = nav.get("type") == "navigate" and not st.get("js_from_http_cache")
    rows = [
        (
            "P-1",
            "JavaScript parsed for the home screen",
            f"{js.get('decoded', 0) / 1024:.1f} KiB ({js.get('count', 0)} file(s); "
            f"{js.get('transfer', 0) / 1024:.1f} KiB over the network)",
            "reported",
        ),
    ]
    if frame is None:
        verdict = "FAIL (no first-frame mark: the Orb never appeared)"
    elif not device_ok:
        verdict = "not evaluated (not measured in ChromeOS)"
    elif not cold:
        verdict = (
            "not evaluated (not a cold start: reload or cached scripts; restart Chrome and retry)"
        )
    else:
        verdict = "PASS" if frame <= P1_FIRST_FRAME_MS else "FAIL"
    shown = "none" if frame is None else f"{frame:.0f} ms"
    rows.append(
        ("P-1", f"first Orb frame on screen (<= {P1_FIRST_FRAME_MS:.0f} ms)", shown, verdict)
    )
    return rows


def p2_rows(
    result: dict[str, Any], device_ok: bool, tab_mb: float | None
) -> list[tuple[str, str, str, str]]:
    p2 = result.get("p2")
    if not p2:
        return [
            (
                "P-2",
                "frame run",
                "not run (press Start and wait for the run to end before downloading)",
                "not evaluated",
            )
        ]
    if "error" in p2:
        return [("P-2", "frame run", str(p2["error"]), "not evaluated")]
    frames = p2.get("frames", {})
    iv = frames.get("interval_ms") or {}
    store = p2.get("backing_store", {})
    workload = p2.get("workload")
    rows = [
        (
            "P-2",
            f"workload {workload} at {store.get('width')}x{store.get('height')} device px "
            f"for {frames.get('seconds')} s, full screen {p2.get('fullscreen')}",
            f"{frames.get('fps')} fps; frame time p50 {iv.get('p50')} / p95 {iv.get('p95')} / "
            f"max {iv.get('max')} ms; {frames.get('long_frames')} late frames",
            # The P-2 thresholds apply to the motion tiers (Day 2); a still Orb only shows headroom.
            "reported (the P-2 thresholds apply to the motion tiers)"
            if workload == "static-redraw"
            else _p2_verdict(frames, iv, device_ok),
        ),
    ]
    gpu = p2.get("gpu_ms")
    if gpu:
        rows.append(
            (
                "P-2",
                "GPU time per redraw (timer query)",
                f"p50 {gpu.get('p50')} / p95 {gpu.get('p95')} ms",
                "reported",
            )
        )
    if tab_mb is not None:
        verdict = (
            "not evaluated (not measured in ChromeOS)"
            if not device_ok
            else "PASS"
            if tab_mb <= P2_MAX_TAB_MB
            else "FAIL"
        )
        rows.append(
            (
                "P-2",
                f"tab memory, ChromeOS Task Manager (<= {P2_MAX_TAB_MB:.0f} MB)",
                f"{tab_mb:.0f} MB",
                verdict,
            )
        )
    return rows


def _p2_verdict(frames: dict[str, Any], iv: dict[str, Any], device_ok: bool) -> str:
    if not device_ok:
        return "not evaluated (not measured in ChromeOS)"
    ok = float(frames.get("fps", 0)) >= P2_MIN_FPS and float(iv.get("p95", 1e9)) <= P2_MAX_P95_MS
    return "PASS" if ok else "FAIL"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("results", nargs="+")
    ap.add_argument(
        "--task-manager-mb", type=float, help="the tab's memory in ChromeOS Task Manager during P-2"
    )
    a = ap.parse_args(argv)
    rows: list[tuple[str, str, str, str]] = []
    devices: list[str] = []
    for path in a.results:
        try:
            with open(path, encoding="utf-8") as f:
                result = json.load(f)
        except (OSError, ValueError) as exc:
            print(f"{path}: {exc}", file=sys.stderr)
            return 2
        if result.get("schema") != "vector-device-probe/1":
            print(f"{path}: not a device-probe result", file=sys.stderr)
            return 2
        ok = is_chromeos(result)
        devices.append(
            f"- `{path}` ({result.get('gate')}, {result.get('measured_at')}): {device_line(result)}"
            + ("" if ok else " - **not ChromeOS: no gate is evaluated**")
        )
        # Each file answers the gate it was saved for: the start-up of a P-2 run is in its JSON,
        # but P-1 is judged only on the cold-start runs of README.md (fresh Incognito windows).
        if result.get("gate") == "P-1":
            rows += p1_rows(result, ok)
        elif result.get("gate") == "P-2":
            rows += p2_rows(result, ok, a.task_manager_mb)
        else:
            print(f"{path}: unknown gate {result.get('gate')!r}", file=sys.stderr)
            return 2
    print("\n".join(devices))
    print()
    print("| Gate | Check | Measured | Verdict |")
    print("|---|---|---|---|")
    for gate, check, value, verdict in rows:
        print(f"| {gate} | {check} | {value} | {verdict} |")
    return 1 if any(v.startswith("FAIL") for *_, v in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
