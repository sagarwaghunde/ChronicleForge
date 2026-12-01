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

"""Strict Pydantic v2 JSON input/output schemas for all ChronicleForge tools."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ToolStatus = Literal["success", "error", "pending_confirmation"]
AdvantageMode = Literal["normal", "advantage", "disadvantage"]
LoreCategory = Literal["all", "npc", "faction", "location", "rule"]
CataclysmSeverity = Literal["major", "catastrophic"]


class StrictModel(BaseModel):
    """Base model forbidding unexpected fields so LLM tool arguments stay constrained."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ToolResponse(StrictModel):
    """Standardized tool response envelope with guided recovery instructions."""

    status: ToolStatus = Field(
        description="Outcome status: 'success', 'error', or 'pending_confirmation'."
    )
    data: dict[str, Any] = Field(
        default_factory=dict,
        description="Structured JSON payload returned by the tool.",
    )
    recovery_hint: str | None = Field(
        default=None,
        description=(
            "Actionable recovery instructions for the LLM whenever status is "
            "'error' or 'pending_confirmation'."
        ),
    )


# ---------------------------------------------------------------------------
# Tool Input Schemas
# ---------------------------------------------------------------------------


class DiceRollInput(StrictModel):
    """Validated input arguments for roll_tabletop_dice."""

    expression: str = Field(
        min_length=3,
        max_length=16,
        description="Standard tabletop dice notation in NdS format (e.g., '1d20', '2d6').",
    )
    skill_modifier: int = Field(
        default=0,
        ge=-20,
        le=30,
        description="Flat integer modifier added to the roll total (-20 to +30).",
    )
    advantage_mode: AdvantageMode = Field(
        default="normal",
        description="Whether to roll normally, with advantage, or with disadvantage.",
    )


class LoreSearchInput(StrictModel):
    """Validated input arguments for retrieve_campaign_lore."""

    query: str = Field(
        min_length=2,
        max_length=200,
        description="Natural-language search query over Elderglen campaign canon.",
    )
    category: LoreCategory = Field(
        default="all",
        description="Optional lore category filter: all, npc, faction, location, or rule.",
    )
    max_results: int = Field(
        default=3,
        ge=1,
        le=10,
        description="Maximum number of lore entries to return (1 to 10).",
    )


class CharacterSheetInput(StrictModel):
    """Validated input arguments for get_character_sheet."""

    character_id: str = Field(
        min_length=2,
        max_length=64,
        description="Unique character identifier (e.g., 'lyra_shadowstep').",
    )


class CharacterMutationInput(StrictModel):
    """Validated input arguments for update_character_inventory_or_hp."""

    character_id: str = Field(
        min_length=2,
        max_length=64,
        description="Unique character identifier to update.",
    )
    hp_delta: int = Field(
        default=0,
        ge=-200,
        le=200,
        description="Signed HP adjustment (negative for damage, positive for healing).",
    )
    add_items: list[str] = Field(
        default_factory=list,
        max_length=10,
        description="Item names to add to the character's inventory.",
    )
    remove_items: list[str] = Field(
        default_factory=list,
        max_length=10,
        description="Item names to remove from the character's inventory.",
    )
    reason: str = Field(
        min_length=3,
        max_length=200,
        description="Short in-world reason explaining why the update occurred.",
    )


class FactionReputationInput(StrictModel):
    """Validated input arguments for record_faction_reputation_shift."""

    faction_id: str = Field(
        min_length=2,
        max_length=64,
        description="Unique faction identifier (e.g., 'obsidian_guild').",
    )
    delta: int = Field(
        ge=-50,
        le=50,
        description="Signed reputation shift (-50 to +50).",
    )
    catalyst_event: str = Field(
        min_length=5,
        max_length=240,
        description="Summary of the player action that shifted faction standing.",
    )


class PermadeathInput(StrictModel):
    """Validated input arguments for execute_character_permadeath (HITL-gated)."""

    character_id: str = Field(
        min_length=2,
        max_length=64,
        description="Unique character identifier to mark permanently deceased.",
    )
    cause_of_death: str = Field(
        min_length=5,
        max_length=240,
        description="In-world cause of the character's permanent death.",
    )
    final_words: str = Field(
        default="None recorded.",
        max_length=240,
        description="Optional final words spoken by the fallen character.",
    )


class WorldCataclysmInput(StrictModel):
    """Validated input arguments for trigger_world_cataclysm (HITL-gated)."""

    region_id: str = Field(
        min_length=2,
        max_length=64,
        description="Elderglen region identifier affected by the cataclysm.",
    )
    event_name: str = Field(
        min_length=4,
        max_length=120,
        description="Memorable title of the irreversible world event.",
    )
    affected_factions: list[str] = Field(
        min_length=1,
        max_length=10,
        description="List of faction IDs impacted by the cataclysm.",
    )
    severity: CataclysmSeverity = Field(
        description="Cataclysm impact level: 'major' or 'catastrophic'.",
    )


# ---------------------------------------------------------------------------
# Structured Domain Output Schemas
# ---------------------------------------------------------------------------


class DiceRollData(StrictModel):
    """Structured dice roll breakdown."""

    expression: str
    rolls: list[int]
    kept_rolls: list[int]
    skill_modifier: int
    total: int
    advantage_mode: AdvantageMode
    is_critical_hit: bool
    is_critical_fail: bool


class LoreEntry(StrictModel):
    """Single Elderglen canon lore record."""

    lore_id: str
    title: str
    category: str
    summary: str
    tags: list[str] = Field(default_factory=list)


class CharacterSheetData(StrictModel):
    """Persistent character sheet record."""

    character_id: str
    name: str
    character_class: str
    level: int
    hp: int
    max_hp: int
    status: Literal["alive", "unconscious", "deceased"]
    inventory: list[str]
    conditions: list[str]


class FactionStandingData(StrictModel):
    """Persistent faction reputation record."""

    faction_id: str
    name: str
    reputation: int = Field(ge=-100, le=100)
    disposition: Literal["hostile", "wary", "neutral", "friendly", "allied"]
    recent_events: list[str]
