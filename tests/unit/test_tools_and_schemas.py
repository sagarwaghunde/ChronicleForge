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

"""Deterministic contract tests for tools, JSON schemas, guided errors, and HITL."""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.schemas import DiceRollInput, PermadeathInput, WorldCataclysmInput
from app.storage.campaign_store import SQLiteCampaignStore, set_campaign_store
from app.storage.lore_store import SQLiteFtsLoreStore, set_lore_store
from app.tools import (
    execute_character_permadeath,
    get_character_sheet,
    record_faction_reputation_shift,
    retrieve_campaign_lore,
    roll_tabletop_dice,
    trigger_world_cataclysm,
    update_character_inventory_or_hp,
)


@dataclass
class _FakeConfirmation:
    confirmed: bool


class _FakeToolContext:
    """Minimal ToolContext double exercising ADK request_confirmation()."""

    def __init__(self, confirmed: bool | None = None) -> None:
        self.tool_confirmation = (
            None if confirmed is None else _FakeConfirmation(confirmed=confirmed)
        )
        self.requested_confirmations: list[dict[str, Any]] = []

    def request_confirmation(
        self, *, hint: str, payload: dict[str, Any] | None = None
    ) -> None:
        self.requested_confirmations.append({"hint": hint, "payload": payload})


@pytest.fixture(autouse=True)
def _isolated_stores(tmp_path: Path):
    db_file = tmp_path / "test_campaign.sqlite3"
    set_campaign_store(SQLiteCampaignStore(db_file))
    set_lore_store(SQLiteFtsLoreStore(db_file))
    yield
    set_campaign_store(None)
    set_lore_store(None)


def test_all_tools_have_comprehensive_docstrings_and_specific_names() -> None:
    tools = [
        roll_tabletop_dice,
        retrieve_campaign_lore,
        get_character_sheet,
        update_character_inventory_or_hp,
        record_faction_reputation_shift,
        execute_character_permadeath,
        trigger_world_cataclysm,
    ]
    for fn in tools:
        doc = inspect.getdoc(fn) or ""
        assert len(doc) >= 120, f"{fn.__name__} docstring is too short"
        assert "Args:" in doc and "Returns:" in doc
        assert "_" in fn.__name__, (
            f"{fn.__name__} should use descriptive verb_noun name"
        )


def test_strict_pydantic_schemas_reject_extra_fields_and_invalid_bounds() -> None:
    with pytest.raises(ValidationError):
        DiceRollInput(
            expression="1d20",
            skill_modifier=0,
            advantage_mode="normal",
            unexpected_field="nope",  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        WorldCataclysmInput(
            region_id="shattered_spire",
            event_name="The Rift",
            affected_factions=[],
            severity="catastrophic",
        )

    schema = PermadeathInput.model_json_schema()
    assert schema["additionalProperties"] is False
    assert "character_id" in schema["properties"]


def test_roll_tabletop_dice_success_and_guided_error_recovery() -> None:
    ok = roll_tabletop_dice("2d6", 3, "normal")
    assert ok["status"] == "success"
    assert len(ok["data"]["kept_rolls"]) == 2
    assert 5 <= ok["data"]["total"] <= 15

    adv = roll_tabletop_dice("1d20", 2, "advantage")
    assert adv["status"] == "success"
    assert len(adv["data"]["rolls"]) == 2
    assert adv["data"]["kept_rolls"][0] == max(adv["data"]["rolls"])

    bad_sides = roll_tabletop_dice("5d7", 0, "normal")
    assert bad_sides["status"] == "error"
    assert bad_sides["recovery_hint"] is not None
    assert "20" in bad_sides["recovery_hint"]

    bad_syntax = roll_tabletop_dice("1d20+5", 0, "normal")
    assert bad_syntax["status"] == "error"
    assert "skill_modifier" in (bad_syntax["recovery_hint"] or "")


def test_character_sheet_and_guided_escalation_for_lethal_damage() -> None:
    missing = get_character_sheet("ghost_knight")
    assert missing["status"] == "error"
    assert "lyra_shadowstep" in (missing["recovery_hint"] or "")

    routine = update_character_inventory_or_hp(
        "lyra_shadowstep",
        hp_delta=-5,
        add_items=["Obsidian Shard"],
        remove_items=["Healing Potion"],
        reason="Scouted the Shattered Spire ambush.",
    )
    assert routine["status"] == "success"
    assert routine["data"]["character"]["hp"] == 33
    assert "Obsidian Shard" in routine["data"]["character"]["inventory"]
    assert "Healing Potion" not in routine["data"]["character"]["inventory"]

    lethal = update_character_inventory_or_hp(
        "thorne_ironclad",
        hp_delta=-120,
        add_items=[],
        remove_items=[],
        reason="Ancient dragon breath.",
    )
    assert lethal["status"] == "error"
    assert "execute_character_permadeath" in (lethal["recovery_hint"] or "")


def test_retrieve_campaign_lore_and_faction_reputation() -> None:
    lore = retrieve_campaign_lore("Shattered Spire", "all", 3)
    assert lore["status"] == "success"
    assert any(e["lore_id"] == "lore_shattered_spire" for e in lore["data"]["entries"])

    no_match = retrieve_campaign_lore("xyzzynonexistent", "npc", 2)
    assert no_match["status"] == "error"
    assert no_match["recovery_hint"] is not None

    shift = record_faction_reputation_shift(
        "silver_wardens", 15, "Delivered Obsidian Guild cipher to Captain Vael."
    )
    assert shift["status"] == "success"
    assert shift["data"]["reputation"] == 40
    assert shift["data"]["disposition"] == "friendly"


def test_hitl_permadeath_pause_reject_and_approve() -> None:
    # 1. First invocation pauses and requests Human DM confirmation.
    ctx_pause = _FakeToolContext(confirmed=None)
    paused = execute_character_permadeath(
        "thorne_ironclad",
        "Slain by the Shadow Wyrm of Mistwood Pass.",
        "Hold the line!",
        ctx_pause,  # type: ignore[arg-type]
    )
    assert paused["status"] == "pending_confirmation"
    assert len(ctx_pause.requested_confirmations) == 1
    assert get_character_sheet("thorne_ironclad")["data"]["status"] == "alive"

    # 2. Human rejection leaves character alive.
    ctx_reject = _FakeToolContext(confirmed=False)
    rejected = execute_character_permadeath(
        "thorne_ironclad",
        "Slain by the Shadow Wyrm of Mistwood Pass.",
        "Hold the line!",
        ctx_reject,  # type: ignore[arg-type]
    )
    assert rejected["status"] == "error"
    assert get_character_sheet("thorne_ironclad")["data"]["status"] == "alive"

    # 3. Human approval commits permanent death to persistent storage.
    ctx_approve = _FakeToolContext(confirmed=True)
    approved = execute_character_permadeath(
        "thorne_ironclad",
        "Slain by the Shadow Wyrm of Mistwood Pass.",
        "Hold the line!",
        ctx_approve,  # type: ignore[arg-type]
    )
    assert approved["status"] == "success"
    assert get_character_sheet("thorne_ironclad")["data"]["status"] == "deceased"


def test_hitl_world_cataclysm_pause_and_approve() -> None:
    ctx_pause = _FakeToolContext(confirmed=None)
    paused = trigger_world_cataclysm(
        "shattered_spire",
        "Collapse of the Astral Seal",
        ["obsidian_guild", "silver_wardens"],
        "catastrophic",
        ctx_pause,  # type: ignore[arg-type]
    )
    assert paused["status"] == "pending_confirmation"
    assert len(ctx_pause.requested_confirmations) == 1

    ctx_approve = _FakeToolContext(confirmed=True)
    approved = trigger_world_cataclysm(
        "shattered_spire",
        "Collapse of the Astral Seal",
        ["obsidian_guild", "silver_wardens"],
        "catastrophic",
        ctx_approve,  # type: ignore[arg-type]
    )
    assert approved["status"] == "success"
    assert approved["data"]["event_id"].startswith("evt_")
