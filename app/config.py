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

"""Central dual-mode configuration for ChronicleForge.

Supports both local-first development (SQLite, local regex/Luhn PII redaction,
local OpenTelemetry exporter) and GCP production mode (Vertex AI Agent Runtime,
Memory Bank, Firestore, Vertex AI Search, Cloud DLP, Cloud Trace, Secret Manager).
No credentials or API keys are ever hardcoded.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# Preserve the scaffolded Flash model by default; use live-verified Pro for planning.
DEFAULT_FAST_MODEL = "gemini-3.8-flash"
DEFAULT_PLANNING_MODEL = "gemini-3.1-pro-preview"

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_DATA_DIR = _PROJECT_ROOT / ".chronicleforge_data"


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class ChronicleConfig:
    """Immutable runtime settings resolved from environment variables."""

    fast_model: str
    planning_model: str
    gcp_project: str | None
    gcp_location: str
    data_store_id: str | None
    data_store_collection: str
    data_store_region: str
    use_firestore: bool
    use_cloud_dlp: bool
    use_secret_manager: bool
    enable_otel_cloud_trace: bool
    enable_llm_self_eval: bool
    local_db_path: Path
    compaction_token_threshold: int
    compaction_event_retention_size: int
    webhook_secret_id: str | None

    @property
    def is_gcp_mode(self) -> bool:
        """True when a GCP project is configured for cloud-backed services."""
        return bool(self.gcp_project)

    @property
    def vertex_search_data_store_path(self) -> str | None:
        """Fully qualified Vertex AI Search data store resource path, if configured."""
        if not (self.gcp_project and self.data_store_id):
            return None
        return (
            f"projects/{self.gcp_project}/locations/{self.data_store_region}"
            f"/collections/{self.data_store_collection}"
            f"/dataStores/{self.data_store_id}"
        )


def load_config() -> ChronicleConfig:
    """Loads ChronicleForge configuration from environment variables."""
    gcp_project = os.getenv("GOOGLE_CLOUD_PROJECT") or None
    local_db_raw = os.getenv("CHRONICLEFORGE_DB_PATH")
    local_db_path = (
        Path(local_db_raw)
        if local_db_raw
        else _DEFAULT_DATA_DIR / "campaign_state.sqlite3"
    )
    return ChronicleConfig(
        fast_model=os.getenv("CHRONICLEFORGE_FAST_MODEL", DEFAULT_FAST_MODEL),
        planning_model=os.getenv(
            "CHRONICLEFORGE_PLANNING_MODEL", DEFAULT_PLANNING_MODEL
        ),
        gcp_project=gcp_project,
        gcp_location=os.getenv("GOOGLE_CLOUD_LOCATION", "global"),
        data_store_id=os.getenv("DATA_STORE_ID") or None,
        data_store_collection=os.getenv("DATA_STORE_COLLECTION", "default_collection"),
        data_store_region=os.getenv("DATA_STORE_REGION", "global"),
        use_firestore=_env_bool("CHRONICLEFORGE_USE_FIRESTORE", default=False),
        use_cloud_dlp=_env_bool("CHRONICLEFORGE_USE_CLOUD_DLP", default=False),
        use_secret_manager=_env_bool(
            "CHRONICLEFORGE_USE_SECRET_MANAGER", default=bool(gcp_project)
        ),
        enable_otel_cloud_trace=_env_bool(
            "GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY", default=False
        ),
        enable_llm_self_eval=_env_bool(
            "CHRONICLEFORGE_ENABLE_LLM_SELF_EVAL", default=False
        ),
        local_db_path=local_db_path,
        compaction_token_threshold=int(
            os.getenv("CHRONICLEFORGE_COMPACTION_TOKEN_THRESHOLD", "32000")
        ),
        compaction_event_retention_size=int(
            os.getenv("CHRONICLEFORGE_COMPACTION_RETENTION_EVENTS", "6")
        ),
        webhook_secret_id=os.getenv("CAMPAIGN_WEBHOOK_SECRET_ID") or None,
    )
