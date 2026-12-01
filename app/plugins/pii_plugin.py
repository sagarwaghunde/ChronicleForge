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

"""Runner-wide ADK plugin that actively scrubs player PII before persistence."""

from __future__ import annotations

from google.adk.agents.invocation_context import InvocationContext
from google.adk.plugins.base_plugin import BasePlugin
from google.genai import types

from app.observability.logging import get_structured_logger, log_structured_event
from app.security.pii_redactor import PIIRedactor, get_pii_redactor


class PiiRedactionPlugin(BasePlugin):
    """Scrubs out-of-character PII from incoming user messages before storage."""

    def __init__(self, redactor: PIIRedactor | None = None) -> None:
        super().__init__(name="chronicleforge_pii_redaction")
        self._redactor = redactor
        self._logger = get_structured_logger("chronicleforge.pii")

    async def on_user_message_callback(
        self,
        *,
        invocation_context: InvocationContext,
        user_message: types.Content,
    ) -> types.Content | None:
        if not user_message or not user_message.parts:
            return None

        redactor = self._redactor or get_pii_redactor()
        modified = False
        all_findings: list[str] = []
        new_parts: list[types.Part] = []

        for part in user_message.parts:
            if part.text:
                result = redactor.redact_text(part.text)
                if result.had_pii:
                    modified = True
                    all_findings.extend(result.findings)
                    new_parts.append(types.Part.from_text(text=result.text))
                    continue
            new_parts.append(part)

        if not modified:
            return None

        invocation_context.session.state["last_pii_redacted_types"] = sorted(
            set(all_findings)
        )
        log_structured_event(
            self._logger,
            "pii_redacted",
            session_id=invocation_context.session.id,
            redacted_types=sorted(set(all_findings)),
            backend="cloud_dlp" if redactor._use_cloud_dlp else "local_regex",
        )
        return types.Content(role=user_message.role or "user", parts=new_parts)
