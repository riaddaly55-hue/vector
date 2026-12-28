"""Hardware profiler + resource recommendations (RT-04).

Reads Linux ``/proc`` directly (no psutil dependency). On non-Linux systems values
degrade to ``None`` and conservative recommendations are used.
"""

from __future__ import annotations

import contextlib
import os
import platform
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

QualityTier = Literal["static", "low", "balanced", "ultra"]

_PROC = Path("/proc")


@dataclass(frozen=True)
class HardwareProfile:
    os: str
    arch: str
    python: str
    cpu_count: int
    cpu_model: str | None
    has_avx2: bool | None
    mem_total_mb: int | None
    mem_available_mb: int | None
    disk_free_mb: int | None
    is_crostini: bool
    process_rss_mb: float | None
    recommended_hud_tier: QualityTier
    recommended_max_heavy_jobs: int
    local_llm_feasible: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _read_meminfo(proc: Path) -> dict[str, int]:
    out: dict[str, int] = {}
    try:
        for line in (proc / "meminfo").read_text().splitlines():
            key, _, rest = line.partition(":")
            parts = rest.split()
            if parts and parts[0].isdigit():
                out[key] = int(parts[0])  # kB
    except OSError:
        pass
    return out


def roomy(proc: Path = _PROC, cpus: int | None = None) -> bool:
    """Room for a CAD worker that waits ready: two processors and 8 GB of memory (a computer sold
    with 8 GB reports a little less)."""
    total = _read_meminfo(proc).get("MemTotal", 0)
    return (cpus or os.cpu_count() or 1) >= 2 and total >= 7.4 * 1024 * 1024


def _read_cpu(proc: Path) -> tuple[str | None, bool | None]:
    try:
        text = (proc / "cpuinfo").read_text()
    except OSError:
        return None, None
    model = None
    flags: set[str] = set()
    for line in text.splitlines():
        key, _, value = line.partition(":")
        key = key.strip()
        if key == "model name" and model is None:
            model = value.strip()
        elif key == "flags" and not flags:
            flags = set(value.split())
    return model, ("avx2" in flags) if flags else None


def _process_rss_mb(proc: Path) -> float | None:
    try:
        for line in (proc / "self" / "status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return round(int(line.split()[1]) / 1024, 1)
    except (OSError, ValueError, IndexError):
        pass
    return None


def detect_crostini() -> bool:
    markers = (Path("/dev/.cros_milestone"), Path("/opt/google/cros-containers"))
    return any(m.exists() for m in markers) or platform.node() == "penguin"


def recommend(
    mem_total_mb: int | None, mem_available_mb: int | None
) -> tuple[QualityTier, int, bool]:
    """Return (HUD tier, max heavy jobs, local LLM feasible) for the given memory."""
    total = mem_total_mb or 0
    avail = mem_available_mb or 0
    if total == 0:
        return "low", 1, False
    if avail < 700:
        tier: QualityTier = "static"
    elif avail < 1200:
        tier = "low"
    elif total < 6000:
        tier = "balanced"
    else:
        tier = "ultra"
    jobs = 1 if total < 6000 else min(4, max(1, total // 4000))
    # A 1.5B Q4 model needs ~1.2 GB headroom on top of the platform itself.
    llm = avail >= 1800
    return tier, jobs, llm


def detect(data_dir: Path | None = None, proc: Path = _PROC) -> HardwareProfile:
    mem = _read_meminfo(proc)
    total = mem.get("MemTotal")
    avail = mem.get("MemAvailable")
    total_mb = total // 1024 if total else None
    avail_mb = avail // 1024 if avail else None
    model, avx2 = _read_cpu(proc)
    disk_free = None
    target = data_dir if data_dir and data_dir.exists() else Path.home()
    with contextlib.suppress(OSError):
        disk_free = shutil.disk_usage(target).free // (1024 * 1024)
    tier, jobs, llm = recommend(total_mb, avail_mb)
    return HardwareProfile(
        os=platform.system(),
        arch=platform.machine(),
        python=platform.python_version(),
        cpu_count=os.cpu_count() or 1,
        cpu_model=model,
        has_avx2=avx2,
        mem_total_mb=total_mb,
        mem_available_mb=avail_mb,
        disk_free_mb=disk_free,
        is_crostini=detect_crostini(),
        process_rss_mb=_process_rss_mb(proc),
        recommended_hud_tier=tier,
        recommended_max_heavy_jobs=jobs,
        local_llm_feasible=llm,
    )
