"""Structured computation failures. Every failure has a stable code and is returned as data."""

from __future__ import annotations

from typing import Any


class ComputeError(Exception):
    """A computation could not be performed or completed.

    Codes (stable): ``invalid_expression``, ``invalid_request``, ``unsupported_operation``,
    ``limit_exceeded``, ``dependency_unavailable``, ``dimension_mismatch``, ``invalid_unit``,
    ``no_convergence``, ``numerical_error``, ``singular_matrix``, ``timeout``, ``cpu_limit``,
    ``memory_limit``, ``cancelled``, ``output_too_large``, ``worker_failed``,
    ``isolation_unavailable``, ``internal_error``.
    """

    def __init__(self, code: str, message: str, **detail: Any) -> None:
        super().__init__(message)
        self.code, self.message, self.detail = code, message, detail

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.detail}
