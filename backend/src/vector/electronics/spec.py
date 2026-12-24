"""What a circuit simulation and a board are asked with."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CircuitSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    circuit: str = Field(min_length=3, max_length=6000)
    analysis: Literal["time", "frequency", "dc"] = "time"
    end_s: float | None = Field(None, gt=0, le=1e4)
    low_hz: float = Field(10.0, gt=0, le=1e9)
    high_hz: float = Field(1e6, gt=0, le=1e10)
    output: str = Field("", max_length=16)


class BoardSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    circuit: str = Field(min_length=3, max_length=6000)
    end_s: float | None = Field(default=None, gt=0, le=100)
    output: str = Field(default="", max_length=16)
    rise_k: float = Field(default=20.0, ge=2, le=60)  # warming of a trace that is accepted
    copper_oz: float = Field(default=1.0, ge=0.5, le=4)
    seed: int = Field(default=1, ge=1, le=1000)
