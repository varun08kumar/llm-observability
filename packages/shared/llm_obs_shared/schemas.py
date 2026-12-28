"""Event contracts that flow through the Kafka pipeline.

``InferenceLogEvent`` is produced by the SDK onto ``inference.logs``.
The Go ingestion service turns these into ``ProcessedLogEvent`` on
``processed.logs`` after validation, redaction and normalisation, and is what
the log writer service persists to PostgreSQL.

Both models are Pydantic v2 and are the single source of truth for the wire
format — services import them rather than hand-rolling dicts.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

#: Prompt / response previews are truncated to this many characters. Full
#: prompt and completion text is deliberately never carried on the event.
PREVIEW_MAX_CHARS = 200


def _utcnow() -> datetime:
    return datetime.now(UTC)


class InferenceStatus(str, Enum):
    SUCCESS = "success"
    ERROR = "error"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.value


class TokenUsage(BaseModel):
    """Token accounting for a single inference call."""

    model_config = ConfigDict(extra="ignore")

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class InferenceLogEvent(BaseModel):
    """Raw inference event emitted by the SDK's ``@observe_llm`` decorator."""

    model_config = ConfigDict(extra="ignore", use_enum_values=True)

    request_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    correlation_id: str | None = None
    session_id: str | None = None
    conversation_id: str | None = None
    user_id: str | None = None

    provider: str
    model: str
    endpoint: str | None = None

    prompt_preview: str = ""
    response_preview: str = ""

    usage: TokenUsage = Field(default_factory=TokenUsage)

    latency_ms: float = 0.0
    status: InferenceStatus = InferenceStatus.SUCCESS
    error: str | None = None

    #: Provider-specific response metadata (finish reason, system fingerprint…).
    provider_metadata: dict = Field(default_factory=dict)

    timestamp: datetime = Field(default_factory=_utcnow)
