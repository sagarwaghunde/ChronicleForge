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

"""Runner-wide non-blocking asynchronous memory consolidation plugin."""

from __future__ import annotations

import asyncio
import logging

from google.adk.agents.invocation_context import InvocationContext
from google.adk.plugins.base_plugin import BasePlugin

from app.observability.logging import get_structured_logger, log_structured_event
from app.observability.tracing import get_tracer
from app.security.pii_redactor import PIIRedactor, get_pii_redactor


class AsyncMemoryConsolidationPlugin(BasePlugin):
    """Schedules non-blocking background memory consolidation after each turn.

    PII is scrubbed before persisting session events into Vertex AI Memory Bank
    (or local MemoryService), and the consolidation runs inside an `asyncio.Task`
    so player turn latency is never blocked.
    """

    def __init__(self, redactor: PIIRedactor | None = None) -> None:
        super().__init__(name="chronicleforge_async_memory")
        self._redactor = redactor
        self._logger = get_structured_logger("chronicleforge.memory")
        self._background_tasks: set[asyncio.Task[None]] = set()

    @property
    def pending_tasks(self) -> set[asyncio.Task[None]]:
        """Exposes active background consolidation tasks (useful for graceful drain/tests)."""
        return self._background_tasks

    async def _consolidate_session(self, invocation_context: InvocationContext) -> None:
        memory_service = invocation_context.memory_service
        if memory_service is None:
            return

        redactor = self._redactor or get_pii_redactor()
        session = invocation_context.session

        # Scrub any residual text parts on session events before memory ingestion.
        for event in session.events:
            if event.content and event.content.parts:
                for part in event.content.parts:
                    if part.text:
                        res = redactor.redact_text(part.text)
                        if res.had_pii:
                            part.text = res.text

        with get_tracer("chronicleforge").start_as_current_span(
            "chronicleforge.async_memory_consolidate",
            attributes={"chronicleforge.session_id": session.id},
        ):
            try:
                await memory_service.add_session_to_memory(session)
                log_structured_event(
                    self._logger,
                    "async_memory_consolidated",
                    session_id=session.id,
                    event_count=len(session.events),
                )
            except Exception as exc:
                log_structured_event(
                    self._logger,
                    "async_memory_consolidation_failed",
                    level=logging.WARNING,
                    session_id=session.id,
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                )

    async def after_run_callback(
        self,
        *,
        invocation_context: InvocationContext,
    ) -> None:
        if invocation_context.memory_service is None:
            return
        task = asyncio.create_task(
            self._consolidate_session(invocation_context),
            name=f"chronicleforge-memory-{invocation_context.session.id}",
        )
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
