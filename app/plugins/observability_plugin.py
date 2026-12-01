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

"""Runner-wide structured JSON logging (Intent vs. Outcome) & OpenTelemetry plugin."""

from __future__ import annotations

import logging
import time
from typing import Any

from google.adk.agents.base_agent import BaseAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.invocation_context import InvocationContext
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

from app.observability.logging import get_structured_logger, log_structured_event
from app.observability.tracing import get_tracer
from app.security.pii_redactor import PIIRedactor, get_pii_redactor


class ObservabilityAndTracingPlugin(BasePlugin):
    """Captures paired tool_intent / tool_outcome JSON logs and OpenTelemetry spans."""

    def __init__(
        self,
        *,
        logger: logging.Logger | None = None,
        tracer: trace.Tracer | None = None,
        redactor: PIIRedactor | None = None,
    ) -> None:
        super().__init__(name="chronicleforge_observability")
        self._logger = logger or get_structured_logger("chronicleforge.observability")
        self._tracer = tracer
        self._redactor = redactor
        self._run_spans: dict[str, tuple[trace.Span, Any]] = {}
        self._agent_spans: dict[str, tuple[trace.Span, Any]] = {}
        self._tool_spans: dict[str, tuple[trace.Span, Any, float]] = {}

    def _get_tracer(self) -> trace.Tracer:
        return self._tracer or get_tracer("chronicleforge")

    def _get_redactor(self) -> PIIRedactor:
        return self._redactor or get_pii_redactor()

    async def before_run_callback(
        self,
        *,
        invocation_context: InvocationContext,
    ) -> types.Content | None:
        inv_id = invocation_context.invocation_id
        span = self._get_tracer().start_span(
            "chronicleforge.turn",
            attributes={
                "chronicleforge.session_id": invocation_context.session.id,
                "chronicleforge.invocation_id": inv_id,
            },
        )
        token = trace.context_api.attach(trace.set_span_in_context(span))
        self._run_spans[inv_id] = (span, token)
        log_structured_event(
            self._logger,
            "turn_started",
            session_id=invocation_context.session.id,
            invocation_id=inv_id,
        )
        return None

    async def after_run_callback(
        self,
        *,
        invocation_context: InvocationContext,
    ) -> None:
        inv_id = invocation_context.invocation_id
        entry = self._run_spans.pop(inv_id, None)
        if entry is not None:
            span, token = entry
            span.set_status(Status(StatusCode.OK))
            span.end()
            trace.context_api.detach(token)
        log_structured_event(
            self._logger,
            "turn_completed",
            session_id=invocation_context.session.id,
            invocation_id=inv_id,
        )

    async def before_agent_callback(
        self,
        *,
        agent: BaseAgent,
        callback_context: CallbackContext,
    ) -> types.Content | None:
        key = f"{callback_context.invocation_id}:{agent.name}"
        span = self._get_tracer().start_span(
            f"chronicleforge.agent.{agent.name}",
            attributes={
                "gen_ai.agent.name": agent.name,
                "chronicleforge.invocation_id": callback_context.invocation_id,
            },
        )
        token = trace.context_api.attach(trace.set_span_in_context(span))
        self._agent_spans[key] = (span, token)
        return None

    async def after_agent_callback(
        self,
        *,
        agent: BaseAgent,
        callback_context: CallbackContext,
    ) -> types.Content | None:
        key = f"{callback_context.invocation_id}:{agent.name}"
        entry = self._agent_spans.pop(key, None)
        if entry is not None:
            span, token = entry
            span.set_status(Status(StatusCode.OK))
            span.end()
            trace.context_api.detach(token)
        return None

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict[str, Any] | None:
        redactor = self._get_redactor()
        safe_args = redactor.redact_value(tool_args)
        call_key = f"{tool_context.invocation_id}:{tool.name}"

        span = self._get_tracer().start_span(
            f"chronicleforge.tool.{tool.name}",
            attributes={
                "gen_ai.tool.name": tool.name,
                "gen_ai.agent.name": tool_context.agent_name,
            },
        )
        token = trace.context_api.attach(trace.set_span_in_context(span))
        self._tool_spans[call_key] = (span, token, time.perf_counter())

        log_structured_event(
            self._logger,
            "tool_intent",
            agent_name=tool_context.agent_name,
            tool_name=tool.name,
            intended_args=safe_args,
            invocation_id=tool_context.invocation_id,
        )
        return None

    async def after_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        result: dict[str, Any],
    ) -> dict[str, Any] | None:
        del tool_args
        redactor = self._get_redactor()
        safe_result = redactor.redact_value(result)
        outcome_status = (
            result.get("status", "success") if isinstance(result, dict) else "success"
        )
        call_key = f"{tool_context.invocation_id}:{tool.name}"
        latency_ms = 0.0
        entry = self._tool_spans.pop(call_key, None)
        if entry is not None:
            span, token, started = entry
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            span.set_attribute("chronicleforge.tool.status", str(outcome_status))
            span.set_attribute("chronicleforge.tool.latency_ms", latency_ms)
            span.set_status(
                Status(StatusCode.ERROR if outcome_status == "error" else StatusCode.OK)
            )
            span.end()
            trace.context_api.detach(token)

        log_structured_event(
            self._logger,
            "tool_outcome",
            agent_name=tool_context.agent_name,
            tool_name=tool.name,
            outcome_status=outcome_status,
            latency_ms=latency_ms,
            result_summary=safe_result,
            invocation_id=tool_context.invocation_id,
        )
        return None

    async def on_tool_error_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        error: Exception,
    ) -> dict[str, Any] | None:
        del tool_args
        call_key = f"{tool_context.invocation_id}:{tool.name}"
        latency_ms = 0.0
        entry = self._tool_spans.pop(call_key, None)
        if entry is not None:
            span, token, started = entry
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            span.record_exception(error)
            span.set_status(Status(StatusCode.ERROR, str(error)))
            span.end()
            trace.context_api.detach(token)

        log_structured_event(
            self._logger,
            "tool_outcome",
            level=logging.ERROR,
            agent_name=tool_context.agent_name,
            tool_name=tool.name,
            outcome_status="exception",
            latency_ms=latency_ms,
            error_type=type(error).__name__,
            error_message=str(error),
            invocation_id=tool_context.invocation_id,
        )
        return None
