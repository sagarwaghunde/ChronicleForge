# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Cloud Logging-compatible structured JSON logging with active PII redaction."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

from opentelemetry import trace

from app.security.pii_redactor import PIIRedactor, get_pii_redactor


class StructuredJsonFormatter(logging.Formatter):
    """Formats log records as Cloud Logging-compatible JSON with PII scrubbed."""

    def __init__(self, redactor: PIIRedactor | None = None) -> None:
        super().__init__()
        self._redactor = redactor

    def format(self, record: logging.LogRecord) -> str:
        redactor = self._redactor or get_pii_redactor()
        span = trace.get_current_span()
        span_ctx = span.get_span_context() if span else None
        trace_id = (
            format(span_ctx.trace_id, "032x")
            if span_ctx and span_ctx.is_valid
            else None
        )
        span_id = (
            format(span_ctx.span_id, "016x") if span_ctx and span_ctx.is_valid else None
        )

        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "severity": record.levelname,
            "logger": record.name,
            "message": redactor.redact_text(record.getMessage()).text,
        }
        if trace_id:
            payload["trace_id"] = trace_id
            payload["span_id"] = span_id

        extra_fields = getattr(record, "structured_fields", None)
        if isinstance(extra_fields, dict):
            payload.update(redactor.redact_value(extra_fields))

        if record.exc_info:
            payload["exception"] = redactor.redact_text(
                self.formatException(record.exc_info)
            ).text

        return json.dumps(payload, default=str, ensure_ascii=False)


def get_structured_logger(name: str = "chronicleforge") -> logging.Logger:
    """Returns a logger configured with StructuredJsonFormatter."""
    logger = logging.getLogger(name)
    if not any(
        isinstance(h.formatter, StructuredJsonFormatter) for h in logger.handlers
    ):
        handler = logging.StreamHandler()
        handler.setFormatter(StructuredJsonFormatter())
        logger.addHandler(handler)
        logger.propagate = False
    if logger.level == logging.NOTSET:
        logger.setLevel(logging.INFO)
    return logger


def log_structured_event(
    logger: logging.Logger,
    event: str,
    *,
    level: int = logging.INFO,
    message: str | None = None,
    **fields: Any,
) -> None:
    """Emits a single structured JSON log event with PII scrubbed."""
    logger.log(
        level,
        message or event,
        extra={"structured_fields": {"event": event, **fields}},
    )
