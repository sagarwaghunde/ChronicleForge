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

"""Active PII redaction pipeline backed by Google Cloud DLP with local fallback.

Scrubs out-of-character player PII (emails, phone numbers, SSNs, credit cards,
IPv4 addresses, and street addresses) before any payload is written to structured
logs, OpenTelemetry span attributes, or asynchronous Memory Bank consolidation.
"""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass, field
from typing import Any

from app.config import load_config

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_PHONE_RE = re.compile(
    r"(?<!\w)(?:\+?1[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]\d{3}[-.\s]\d{4}\b"
)
_CARD_RE = re.compile(r"\b(?:\d[ -]*?){13,19}\b")
_IPV4_RE = re.compile(
    r"\b(?:(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\.){3}(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\b"
)
_STREET_RE = re.compile(
    r"\b\d{1,5}\s+[A-Z][a-zA-Z0-9.\s]{2,35}\s+"
    r"(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Lane|Ln|Drive|Dr|Court|Ct|Way)\b",
    re.IGNORECASE,
)

_LOCAL_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("EMAIL_ADDRESS", _EMAIL_RE, "[REDACTED_EMAIL]"),
    ("US_SOCIAL_SECURITY_NUMBER", _SSN_RE, "[REDACTED_SSN]"),
    ("PHONE_NUMBER", _PHONE_RE, "[REDACTED_PHONE]"),
    ("IP_ADDRESS", _IPV4_RE, "[REDACTED_IP]"),
    ("STREET_ADDRESS", _STREET_RE, "[REDACTED_ADDRESS]"),
)


def _passes_luhn(digits: str) -> bool:
    """Returns True if a digit string passes the Luhn payment-card checksum."""
    if not (13 <= len(digits) <= 19) or not digits.isdigit():
        return False
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        val = int(ch)
        if idx % 2 == 1:
            val *= 2
            if val > 9:
                val -= 9
        total += val
    return total % 10 == 0


@dataclass(frozen=True)
class RedactionResult:
    """Result of scrubbing a text payload."""

    text: str
    findings: list[str] = field(default_factory=list)
    backend: str = "local_regex"

    @property
    def had_pii(self) -> bool:
        return bool(self.findings)


class PIIRedactor:
    """Scrubs sensitive PII using Google Cloud DLP when enabled, else local rules."""

    def __init__(
        self,
        *,
        gcp_project: str | None = None,
        use_cloud_dlp: bool = False,
    ) -> None:
        self._gcp_project = gcp_project
        self._use_cloud_dlp = use_cloud_dlp and bool(gcp_project)
        self._dlp_client: Any = None

    def _get_dlp_client(self) -> Any:
        if self._dlp_client is None:
            from google.cloud import dlp_v2

            self._dlp_client = dlp_v2.DlpServiceClient()
        return self._dlp_client

    def _redact_with_cloud_dlp(self, text: str) -> RedactionResult:
        client = self._get_dlp_client()
        parent = f"projects/{self._gcp_project}/locations/global"
        info_types = [
            {"name": "EMAIL_ADDRESS"},
            {"name": "PHONE_NUMBER"},
            {"name": "US_SOCIAL_SECURITY_NUMBER"},
            {"name": "CREDIT_CARD_NUMBER"},
            {"name": "STREET_ADDRESS"},
            {"name": "IP_ADDRESS"},
        ]
        deidentify_config = {
            "info_type_transformations": {
                "transformations": [
                    {"primitive_transformation": {"replace_with_info_type_config": {}}}
                ]
            }
        }
        response = client.deidentify_content(
            request={
                "parent": parent,
                "deidentify_config": deidentify_config,
                "inspect_config": {"info_types": info_types},
                "item": {"value": text},
            }
        )
        redacted_text = response.item.value
        findings: list[str] = []
        for summary in response.overview.transformation_summaries:
            if summary.info_type and summary.info_type.name:
                findings.append(summary.info_type.name)
        return RedactionResult(
            text=redacted_text, findings=findings, backend="cloud_dlp"
        )

    def _redact_local(self, text: str) -> RedactionResult:
        findings: list[str] = []
        scrubbed = text

        def _replace_card(match: re.Match[str]) -> str:
            digits = re.sub(r"\D", "", match.group(0))
            if _passes_luhn(digits):
                findings.append("CREDIT_CARD_NUMBER")
                return "[REDACTED_CARD]"
            return match.group(0)

        scrubbed = _CARD_RE.sub(_replace_card, scrubbed)

        for label, pattern, replacement in _LOCAL_PATTERNS:
            if pattern.search(scrubbed):
                findings.append(label)
                scrubbed = pattern.sub(replacement, scrubbed)

        return RedactionResult(text=scrubbed, findings=findings, backend="local_regex")

    def redact_text(self, text: str) -> RedactionResult:
        """Redacts PII from a single string."""
        if not text:
            return RedactionResult(text=text)
        if self._use_cloud_dlp:
            try:
                return self._redact_with_cloud_dlp(text)
            except Exception:
                # Fail closed onto deterministic local redaction if DLP API is unreachable.
                return self._redact_local(text)
        return self._redact_local(text)

    def redact_value(self, value: Any) -> Any:
        """Recursively redacts PII across nested dicts, lists, and strings."""
        if isinstance(value, str):
            return self.redact_text(value).text
        if isinstance(value, dict):
            return {k: self.redact_value(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.redact_value(item) for item in value]
        if isinstance(value, tuple):
            return tuple(self.redact_value(item) for item in value)
        return value


@functools.cache
def get_pii_redactor() -> PIIRedactor:
    """Returns the process-wide PII redactor configured from environment."""
    cfg = load_config()
    return PIIRedactor(
        gcp_project=cfg.gcp_project,
        use_cloud_dlp=cfg.use_cloud_dlp,
    )
