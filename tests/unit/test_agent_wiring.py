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

"""Contract tests verifying ChronicleForge ADK multi-agent wiring and config."""

from __future__ import annotations

from google.adk.tools.preload_memory_tool import PreloadMemoryTool

from app.agent import (
    FAST_MODEL,
    PLANNING_MODEL,
    app,
    narrative_architect_agent,
    root_agent,
    rules_referee_agent,
)
from app.plugins import (
    AsyncMemoryConsolidationPlugin,
    ObservabilityAndTracingPlugin,
    PiiRedactionPlugin,
    SafetyAndCanonGuardrailPlugin,
)


def test_multi_agent_topology_and_model_routing() -> None:
    assert app.name == "app"
    assert root_agent.name == "chronicle_coordinator"
    assert [a.name for a in root_agent.sub_agents] == [
        "rules_referee_agent",
        "narrative_architect_agent",
    ]

    # Strategic Model Routing: Flash for fast tasks, Pro for deep narrative planning.
    assert "flash" in FAST_MODEL.lower()
    assert "pro" in PLANNING_MODEL.lower()
    assert FAST_MODEL != PLANNING_MODEL
    assert root_agent.model.model == FAST_MODEL
    assert rules_referee_agent.model.model == FAST_MODEL
    assert narrative_architect_agent.model.model == PLANNING_MODEL


def test_app_has_compaction_resumability_memory_and_plugins_wired() -> None:
    assert app.events_compaction_config is not None
    assert app.context_cache_config is not None
    assert app.resumability_config is not None
    assert app.resumability_config.is_resumable is True
    assert any(isinstance(t, PreloadMemoryTool) for t in root_agent.tools)

    plugin_types = {type(p) for p in app.plugins}
    assert plugin_types == {
        PiiRedactionPlugin,
        SafetyAndCanonGuardrailPlugin,
        ObservabilityAndTracingPlugin,
        AsyncMemoryConsolidationPlugin,
    }
