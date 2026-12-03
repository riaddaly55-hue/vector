"""Guardian — security and operational oversight (Spec §15).

Core principle: the ability to execute an operation does not grant permission to
execute it. Every side-effecting tool call passes through ``Guardian``.
"""

from vector.guardian.audit import AuditLog, AuditVerification
from vector.guardian.errors import ApprovalRequired, AutonomyChangeDenied, PermissionDenied
from vector.guardian.guardian import Approval, ApprovalStatus, Guardian
from vector.guardian.models import (
    USER,
    ActionRequest,
    Actor,
    ActorKind,
    Autonomy,
    CapabilityRequest,
    Decision,
    Risk,
    Verdict,
)

__all__ = [
    "USER",
    "ActionRequest",
    "Actor",
    "ActorKind",
    "Approval",
    "ApprovalRequired",
    "ApprovalStatus",
    "AuditLog",
    "AuditVerification",
    "Autonomy",
    "AutonomyChangeDenied",
    "CapabilityRequest",
    "Decision",
    "Guardian",
    "PermissionDenied",
    "Risk",
    "Verdict",
]
