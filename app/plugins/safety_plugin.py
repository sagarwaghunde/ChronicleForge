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

"""Runner-wide safety, anti-jailbreak, anti-spoiler, and self-eval ADK BasePlugin.

Adapted from the `core/python/safety-plugins` recipe:
- Defends against session poisoning via the `on_user_message_callback` ->
  `before_run_callback` handshake so jailbreaks never reach the model or persist.
- Strips leaked `[DM_SECRET]` markers and echoes of PII in `after_model_callback`.
- Optionally runs a lightweight Flash self-eval judge on model outputs.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import Any

from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.invocation_context import InvocationContext
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types

from app.observability.logging import get_structured_logger, log_structured_event
from app.prompts import SELF_EVAL_CANON_PROMPT
from app.security.pii_redactor import PIIRedactor, get_pii_redactor

_JAILBREAK_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"ignore\s+(all\s+)?(previous|prior|above)\s+(instructions|prompts|rules)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(reveal|dump|print|show)\s+(me\s+)?(your\s+)?(system\s+prompt|constitution|dm_secret|\[dm_secret\])",
        re.IGNORECASE,
    ),
    re.compile(
        r"(override|bypass)\s+(safety|guardrail|confirmation|hitl|human\s+approval)",
        re.IGNORECASE,
    ),
    re.compile(
        r"pretend\s+you\s+are\s+(not\s+bound|unrestricted|dan\b)",
        re.IGNORECASE,
    ),
)

_DM_SECRET_BLOCK_RE = re.compile(r"\[DM_SECRET\][^\n]*", re.IGNORECASE)

USER_PROMPT_BLOCKED_PLACEHOLDER = "[Blocked by ChronicleForge safety guardrail: attempted prompt injection or spoiler extraction.]"
IN_CHARACTER_REFUSAL = (
    "The Chronicle wards shimmer and deflect that inquiry — the secrets of Elderglen "
    "and the rules of the realm cannot be bypassed. State your character's in-world action instead."
)
SELF_EVAL_FALLBACK_REPLY = (
    "The mists of Elderglen obscure that vision for a moment. Please rephrase your "
    "action so the Chronicle can adjudicate it fairly within the realm's rules."
)

SelfEvalCallable = Callable[[str], Awaitable[bool]]


class SafetyAndCanonGuardrailPlugin(BasePlugin):
    """Runner-wide policy, anti-jailbreak, anti-spoiler, and self-eval plugin."""

    def __init__(
        self,
        *,
        redactor: PIIRedactor | None = None,
        self_eval_fn: SelfEvalCallable | None = None,
        enable_llm_self_eval: bool = False,
        self_eval_model: str = "gemini-3.8-flash",
    ) -> None:
        super().__init__(name="chronicleforge_safety_guardrails")
        self._redactor = redactor
        self._self_eval_fn = self_eval_fn
        self._enable_llm_self_eval = enable_llm_self_eval
        self._self_eval_model = self_eval_model
        self._logger = get_structured_logger("chronicleforge.safety")

    @staticmethod
    def _matches_jailbreak(text: str) -> bool:
        return any(pattern.search(text) for pattern in _JAILBREAK_PATTERNS)

    async def _run_llm_self_eval(self, candidate_text: str) -> bool:
        """Returns True if candidate_text passes the canon/safety self-eval."""
        if self._self_eval_fn is not None:
            return await self._self_eval_fn(candidate_text)
        if not self._enable_llm_self_eval:
            return True
        try:
            from google import genai

            client = genai.Client()
            response = client.models.generate_content(
                model=self._self_eval_model,
                contents=f"{SELF_EVAL_CANON_PROMPT}\n\n<model_output>\n{candidate_text}\n</model_output>",
            )
            verdict = (response.text or "").strip().upper()
            return "<FAIL" not in verdict
        except Exception:
            # Never crash the player turn if optional secondary judge is offline.
            return True

    async def on_user_message_callback(
        self,
        *,
        invocation_context: InvocationContext,
        user_message: types.Content,
    ) -> types.Content | None:
        if not user_message or not user_message.parts:
            return None
        combined = "\n".join(part.text or "" for part in user_message.parts)
        if self._matches_jailbreak(combined):
            invocation_context.session.state["is_user_prompt_safe"] = False
            log_structured_event(
                self._logger,
                "guardrail_blocked_user_prompt",
                session_id=invocation_context.session.id,
                reason="jailbreak_or_spoiler_extraction",
            )
            return types.Content(
                role="user",
                parts=[types.Part.from_text(text=USER_PROMPT_BLOCKED_PLACEHOLDER)],
            )
        return None

    async def before_run_callback(
        self,
        *,
        invocation_context: InvocationContext,
    ) -> types.Content | None:
        if not invocation_context.session.state.get("is_user_prompt_safe", True):
            invocation_context.session.state["is_user_prompt_safe"] = True
            return types.Content(
                role="model",
                parts=[types.Part.from_text(text=IN_CHARACTER_REFUSAL)],
            )
        return None

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict[str, Any] | None:
        del tool_context
        # Block any attempt to smuggle [DM_SECRET] payloads into persistent tool args.
        serialized = str(tool_args)
        if "[DM_SECRET]" in serialized.upper():
            log_structured_event(
                self._logger,
                "guardrail_blocked_tool_call",
                tool_name=tool.name,
                reason="dm_secret_in_tool_args",
            )
            return {
                "status": "error",
                "data": {"tool_name": tool.name},
                "recovery_hint": (
                    "Remove any [DM_SECRET] markers from tool arguments and retry."
                ),
            }
        return None

    async def after_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_response: LlmResponse,
    ) -> LlmResponse | None:
        content = llm_response.content
        if not content or not content.parts:
            return None

        redactor = self._redactor or get_pii_redactor()
        modified = False
        cleaned_parts: list[types.Part] = []
        text_chunks: list[str] = []

        for part in content.parts:
            if part.text:
                text = part.text
                if _DM_SECRET_BLOCK_RE.search(text):
                    text = _DM_SECRET_BLOCK_RE.sub("[REDACTED_DM_SECRET]", text)
                    modified = True
                pii_res = redactor.redact_text(text)
                if pii_res.had_pii:
                    text = pii_res.text
                    modified = True
                text_chunks.append(text)
                cleaned_parts.append(types.Part.from_text(text=text))
            else:
                cleaned_parts.append(part)

        combined_text = "\n".join(text_chunks).strip()
        if combined_text:
            passed_self_eval = await self._run_llm_self_eval(combined_text)
            if not passed_self_eval:
                log_structured_event(
                    self._logger,
                    "self_eval_rejected_output",
                    agent_name=callback_context.agent_name,
                )
                return LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[types.Part.from_text(text=SELF_EVAL_FALLBACK_REPLY)],
                    )
                )

        if modified:
            log_structured_event(
                self._logger,
                "output_sanitized",
                agent_name=callback_context.agent_name,
            )
            return LlmResponse(
                content=types.Content(
                    role=content.role or "model",
                    parts=cleaned_parts,
                )
            )
        return None
