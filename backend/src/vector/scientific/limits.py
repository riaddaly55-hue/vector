"""Resource limits for computations, with a low-memory profile for the 4 GB Chromebook.

Inputs over a limit are rejected before any work starts; the worker process additionally runs
under operating-system limits (address space, CPU time, file size) and a wall-clock timeout.

Per-process limits do not protect the application on their own: the governance fields cap how
many workers run at once, how many requests may wait, and the sum of their address-space
limits (see ``vector.scientific.executor``).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Profile = Literal["standard", "low_memory"]


class ComputeLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    profile: Profile = "standard"
    # parser
    max_expression_chars: int = Field(default=2000, ge=1, le=20_000)
    max_nodes: int = Field(default=400, ge=1, le=5000)
    max_depth: int = Field(default=40, ge=1, le=200)
    max_integer_digits: int = Field(default=40, ge=1, le=400)
    max_exponent: int = Field(default=200, ge=1, le=10_000)
    max_variables: int = Field(default=10, ge=1, le=50)
    max_equations: int = Field(default=10, ge=1, le=50)
    # symbolic
    max_symbolic_matrix_dim: int = Field(default=8, ge=1, le=30)
    max_series_order: int = Field(default=12, ge=1, le=40)
    max_derivative_order: int = Field(default=10, ge=1, le=40)
    max_polynomial_degree: int = Field(default=30, ge=1, le=200)
    # numerical
    max_matrix_dim: int = Field(default=200, ge=1, le=2000)
    max_array_items: int = Field(default=100_000, ge=1, le=5_000_000)
    max_iterations: int = Field(default=1000, ge=1, le=100_000)
    max_digits: int = Field(default=30, ge=5, le=100)  # significant digits for numeric output
    # process
    timeout_s: float = Field(default=15.0, gt=0, le=120)
    cpu_s: int = Field(default=12, ge=1, le=120)
    memory_mb: int = Field(default=768, ge=128, le=8192)
    max_output_bytes: int = Field(default=200_000, ge=1000, le=5_000_000)
    # simulation (vector.simulation): ODE initial-value problems
    sim_max_states: int = Field(default=20, ge=1, le=200)
    sim_max_parameters: int = Field(default=30, ge=0, le=200)
    sim_max_total_nodes: int = Field(default=2000, ge=10, le=50_000)  # all expressions together
    sim_max_points: int = Field(default=2000, ge=2, le=100_000)  # output time points
    sim_max_evaluations: int = Field(default=200_000, ge=100, le=10_000_000)  # RHS calls
    # governance of the worker pool (not part of a computation's reproducibility digest)
    max_workers: int = Field(default=2, ge=1, le=8)  # simultaneous worker processes
    max_queued: int = Field(default=4, ge=0, le=64)  # requests allowed to wait for a slot
    queue_timeout_s: float = Field(default=30.0, gt=0, le=300)
    aggregate_memory_mb: int = Field(default=1536, ge=128, le=65_536)  # sum over live workers


GOVERNANCE = frozenset({"max_workers", "max_queued", "queue_timeout_s", "aggregate_memory_mb"})


STANDARD = ComputeLimits()
# Chromebook (Celeron, 4 GB, Crostini): smaller inputs, half the address space, slower CPU.
LOW_MEMORY = ComputeLimits(
    profile="low_memory",
    max_nodes=250,
    max_symbolic_matrix_dim=6,
    max_matrix_dim=100,
    max_array_items=20_000,
    max_iterations=500,
    timeout_s=20.0,
    cpu_s=15,
    memory_mb=512,
    max_output_bytes=100_000,
    sim_max_states=8,
    sim_max_parameters=15,
    sim_max_total_nodes=800,
    sim_max_points=500,
    sim_max_evaluations=50_000,
    max_workers=1,  # one worker of at most 512 MB at a time
    max_queued=2,
    aggregate_memory_mb=512,
)


def profile(name: str) -> ComputeLimits:
    return LOW_MEMORY if name == "low_memory" else STANDARD
