"""Provider-independent model communication (ADR-0016).

Public surface: ``ModelClient``, ``ProviderRegistry``, ``ModelCatalog`` and the types below.
Vendor adapters live in ``vector.providers.adapters`` and are never imported elsewhere.
"""

from vector.providers.catalog import ModelCatalog
from vector.providers.client import Authorizer, ModelClient
from vector.providers.errors import ErrorKind, ProviderError
from vector.providers.registry import ProviderRegistry
from vector.providers.types import (
    ChatMessage,
    GenerationRequest,
    GenerationResult,
    HealthStatus,
    ModelInfo,
    Pricing,
    StreamEnd,
    StreamEvent,
    TextDelta,
    TokenUsage,
)
from vector.providers.usage import PersistentUsageSink

__all__ = [
    "Authorizer",
    "ChatMessage",
    "ErrorKind",
    "GenerationRequest",
    "GenerationResult",
    "HealthStatus",
    "ModelCatalog",
    "ModelClient",
    "ModelInfo",
    "PersistentUsageSink",
    "Pricing",
    "ProviderError",
    "ProviderRegistry",
    "StreamEnd",
    "StreamEvent",
    "TextDelta",
    "TokenUsage",
]
