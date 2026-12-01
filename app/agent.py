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

"""ChronicleForge multi-agent hierarchy, model routing, compaction, and plugins.

Architecture (Option A):
- `chronicle_coordinator` (Root LlmAgent, Gemini Flash): Elderglen Campaign
  Constitution + fast intent routing + cross-session PreloadMemoryTool.
- `rules_referee_agent` (Specialist LlmAgent, Gemini Flash): Dice rolls,
  character sheets, routine HP/inventory updates, and persistent lore search.
- `narrative_architect_agent` (Specialist LlmAgent, Gemini Pro): Deep creative
  storytelling, faction politics, and HITL-gated irreversible world mutations.
"""

from __future__ import annotations

from google.adk.agents import Agent
from google.adk.agents.context_cache_config import ContextCacheConfig
from google.adk.apps import App, ResumabilityConfig
from google.adk.apps.app import EventsCompactionConfig
from google.adk.apps.llm_event_summarizer import LlmEventSummarizer
from google.adk.models import Gemini
from google.adk.tools.preload_memory_tool import PreloadMemoryTool
from google.genai import types

from app.config import load_config
from app.plugins import (
    AsyncMemoryConsolidationPlugin,
    ObservabilityAndTracingPlugin,
    PiiRedactionPlugin,
    SafetyAndCanonGuardrailPlugin,
)
from app.prompts import (
    COMPACTION_SUMMARY_PROMPT,
    COORDINATOR_CONSTITUTION,
    NARRATIVE_ARCHITECT_INSTRUCTION,
    RULES_REFEREE_INSTRUCTION,
)
from app.tools import (
    execute_character_permadeath,
    get_character_sheet,
    record_faction_reputation_shift,
    retrieve_campaign_lore,
    roll_tabletop_dice,
    trigger_world_cataclysm,
    update_character_inventory_or_hp,
)

_CONFIG = load_config()
FAST_MODEL = _CONFIG.fast_model
PLANNING_MODEL = _CONFIG.planning_model

_RETRY_OPTIONS = types.HttpRetryOptions(attempts=3)


def _make_gemini(model_name: str) -> Gemini:
    return Gemini(model=model_name, retry_options=_RETRY_OPTIONS)


rules_referee_agent = Agent(
    name="rules_referee_agent",
    model=_make_gemini(FAST_MODEL),
    description=(
        "Fast mechanical tabletop referee for dice rolls, skill checks, "
        "character sheet lookups, routine HP/inventory changes, and Elderglen "
        "lore retrieval."
    ),
    instruction=RULES_REFEREE_INSTRUCTION,
    tools=[
        roll_tabletop_dice,
        retrieve_campaign_lore,
        get_character_sheet,
        update_character_inventory_or_hp,
    ],
)

narrative_architect_agent = Agent(
    name="narrative_architect_agent",
    model=_make_gemini(PLANNING_MODEL),
    description=(
        "Deep planning storyteller for plot twists, NPC dialogue, faction "
        "reputation shifts, tactical encounters, and Human-in-the-Loop gated "
        "irreversible events (character permadeath, world cataclysms)."
    ),
    instruction=NARRATIVE_ARCHITECT_INSTRUCTION,
    tools=[
        record_faction_reputation_shift,
        execute_character_permadeath,
        trigger_world_cataclysm,
    ],
)

root_agent = Agent(
    # Keep in sync with create_params.root_agent_name in agents-cli-manifest.yaml.
    name="chronicle_coordinator",
    model=_make_gemini(FAST_MODEL),
    description=(
        "Root Tabletop Campaign Coordinator for ChronicleForge (Realm of Elderglen). "
        "Routes mechanical queries to rules_referee_agent (Flash) and deep narrative "
        "or high-stakes turns to narrative_architect_agent (Pro)."
    ),
    instruction=COORDINATOR_CONSTITUTION,
    tools=[PreloadMemoryTool()],
    sub_agents=[rules_referee_agent, narrative_architect_agent],
)

events_compaction_config = EventsCompactionConfig(
    token_threshold=_CONFIG.compaction_token_threshold,
    event_retention_size=_CONFIG.compaction_event_retention_size,
    summarizer=LlmEventSummarizer(
        llm=_make_gemini(FAST_MODEL),
        prompt_template=COMPACTION_SUMMARY_PROMPT,
    ),
)

runner_plugins = [
    PiiRedactionPlugin(),
    SafetyAndCanonGuardrailPlugin(
        enable_llm_self_eval=_CONFIG.enable_llm_self_eval,
        self_eval_model=FAST_MODEL,
    ),
    ObservabilityAndTracingPlugin(),
    AsyncMemoryConsolidationPlugin(),
]

context_cache_config = ContextCacheConfig(
    min_tokens=2048,
    ttl_seconds=1800,
    cache_intervals=10,
)

# App name MUST match the agent directory name ("app") for agents-cli eval & serving.
app = App(
    name="app",
    root_agent=root_agent,
    plugins=runner_plugins,
    events_compaction_config=events_compaction_config,
    context_cache_config=context_cache_config,
    resumability_config=ResumabilityConfig(is_resumable=True),
)
