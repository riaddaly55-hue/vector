"""Guardian errors."""

from __future__ import annotations

from typing import TYPE_CHECKING

from vector.kernel.errors import VectorError

if TYPE_CHECKING:
    from vector.guardian.models import Decision


class GuardianError(VectorError):
    def __init__(self, message: str, decision: Decision | None = None) -> None:
        super().__init__(message)
        self.decision = decision


class PermissionDenied(GuardianError):
    """The operation is not permitted."""


class ApprovalRequired(GuardianError):
    """The operation needs explicit user approval (see ``decision.approval_id``)."""


class AutonomyChangeDenied(GuardianError):
    """An actor attempted to change autonomy without user authority."""
