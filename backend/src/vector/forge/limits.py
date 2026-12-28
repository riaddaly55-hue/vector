"""Process limits for forge jobs (solvers are heavier than the scientific worker's operations)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Profile = Literal["quick", "standard", "long", "heavy", "render", "render_long"]


class ForgeLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    profile: Profile = "standard"
    timeout_s: float = Field(default=120.0, gt=0, le=2700)
    cpu_s: int = Field(default=110, ge=1, le=9000)
    memory_mb: int = Field(default=3072, ge=256, le=8192)
    max_output_bytes: int = Field(default=8_000_000, ge=1000, le=40_000_000)
    # bytes a job may write in its directory (RLIMIT_FSIZE per file) and keep as artifacts
    max_file_mb: int = Field(default=256, ge=1, le=2048)
    max_artifact_mb: int = Field(default=200, ge=1, le=2048)
    # each solver binary started by a job (ccx, ngspice, ...) has its own wall-clock limit
    solver_timeout_s: float = Field(default=100.0, gt=0, le=2600)
    # memory the executor reserves against its aggregate budget; None = memory_mb. A job that
    # starts a solver binary reserves 2 x memory_mb: the worker and the solver child each have
    # the full address-space limit
    reserve_memory_mb: int | None = Field(default=None, ge=256, le=16384)

    @classmethod
    def for_profile(cls, profile: Profile) -> ForgeLimits:
        if profile == "quick":
            return cls(profile=profile, timeout_s=45, cpu_s=40, solver_timeout_s=35)
        if profile == "long":  # one tool call at the longest a tool may take
            return cls(profile=profile, timeout_s=290, cpu_s=280)
        if profile == "heavy":
            return cls(
                profile=profile, timeout_s=900, cpu_s=880, memory_mb=6144, solver_timeout_s=850
            )
        if profile == "render":
            # offline Blender Cycles inside the 300 s tool limit; all cores, so the CPU seconds
            # (summed over threads) may exceed the wall clock
            return cls(
                profile=profile,
                timeout_s=290,
                cpu_s=1100,
                memory_mb=3584,
                solver_timeout_s=270,
                max_artifact_mb=400,
                max_file_mb=512,
            )
        if profile == "render_long":
            # a turntable runs as a background forge job (started by an approved forge.render
            # call, not bound by the 300 s tool limit): 40 min wall clock, every core
            return cls(
                profile=profile,
                timeout_s=2400,
                cpu_s=9000,
                memory_mb=3584,
                solver_timeout_s=2350,
                max_artifact_mb=400,
                max_file_mb=512,
            )
        return cls()
