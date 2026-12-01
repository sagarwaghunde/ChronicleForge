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

"""Secure secret management behind a backend-agnostic Protocol.

In GCP mode, secrets are fetched dynamically from Google Cloud Secret Manager
using least-privilege Workload Identity / ADC. In local/test mode, secrets are
resolved from environment variables without ever hardcoding credentials in code.
"""

from __future__ import annotations

import os
from typing import Any, Protocol

from app.config import load_config


class SecretStore(Protocol):
    """Protocol for retrieving runtime secrets without exposing them in code."""

    def get_secret(self, secret_id: str, version: str = "latest") -> str | None:
        """Fetches a secret value by identifier, or None if not configured."""
        ...


class EnvSecretStore:
    """Local-development secret store backed exclusively by environment variables."""

    def __init__(self, env: dict[str, str] | None = None) -> None:
        self._env = env if env is not None else os.environ

    def get_secret(self, secret_id: str, version: str = "latest") -> str | None:
        del version  # Environment variables are unversioned.
        env_key = secret_id.upper().replace("-", "_")
        return self._env.get(secret_id) or self._env.get(env_key)


class SecretManagerStore:
    """Google Cloud Secret Manager client with in-process caching."""

    def __init__(
        self,
        project_id: str,
        client: Any | None = None,
    ) -> None:
        self._project_id = project_id
        self._client = client
        self._cache: dict[tuple[str, str], str] = {}

    def _get_client(self) -> Any:
        if self._client is None:
            from google.cloud import secretmanager

            self._client = secretmanager.SecretManagerServiceClient()
        return self._client

    def get_secret(self, secret_id: str, version: str = "latest") -> str | None:
        cache_key = (secret_id, version)
        if cache_key in self._cache:
            return self._cache[cache_key]

        resource_name = (
            secret_id
            if secret_id.startswith("projects/")
            else f"projects/{self._project_id}/secrets/{secret_id}/versions/{version}"
        )
        client = self._get_client()
        response = client.access_secret_version(request={"name": resource_name})
        secret_value = response.payload.data.decode("utf-8")
        self._cache[cache_key] = secret_value
        return secret_value


_override_store: SecretStore | None = None


def set_secret_store(store: SecretStore | None) -> None:
    """Overrides the active secret store (intended for tests)."""
    global _override_store
    _override_store = store


def get_secret_store() -> SecretStore:
    """Returns the configured SecretStore (Secret Manager in GCP, env locally)."""
    if _override_store is not None:
        return _override_store
    cfg = load_config()
    if cfg.use_secret_manager and cfg.gcp_project:
        return SecretManagerStore(project_id=cfg.gcp_project)
    return EnvSecretStore()
