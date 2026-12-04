"""Resource limits for computations, with a low-memory profile for the 4 GB Chromebook.

Inputs over a limit are rejected before any work starts; the worker process additionally runs
under operating-system limits (address space, CPU time, file size) and a wall-clock timeout.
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
)


def profile(name: str) -> ComputeLimits:
    return LOW_MEMORY if name == "low_memory" else STANDARD
