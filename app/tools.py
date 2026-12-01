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

"""Domain tools for ChronicleForge with strict JSON schemas, rich docstrings,
guided error recovery, and Human-in-the-Loop confirmation gates.
"""

from __future__ import annotations

import random
import re
from typing import Any

from google.adk.tools import ToolContext
from pydantic import ValidationError

from app.schemas import (
    CharacterMutationInput,
    CharacterSheetData,
    CharacterSheetInput,
    DiceRollData,
    DiceRollInput,
    FactionReputationInput,
    LoreSearchInput,
    PermadeathInput,
    ToolResponse,
    WorldCataclysmInput,
)
from app.storage.campaign_store import get_campaign_store
from app.storage.lore_store import get_lore_store

_DICE_PATTERN = re.compile(r"^(\d+)[dD](\d+)$")
_ALLOWED_DIE_SIDES = frozenset({4, 6, 8, 10, 12, 20, 100})
_MAX_DICE_COUNT = 20

HIGH_STAKES_HITL_TOOLS = frozenset(
    {"execute_character_permadeath", "trigger_world_cataclysm"}
)


def _validation_error_response(exc: ValidationError, hint: str) -> dict[str, Any]:
    return ToolResponse(
        status="error",
        data={"validation_errors": exc.errors()},
        recovery_hint=hint,
    ).model_dump()


def roll_tabletop_dice(
    expression: str,
    skill_modifier: int,
    advantage_mode: str,
) -> dict[str, Any]:
    """Evaluates a tabletop RPG dice roll with optional modifier and advantage mode.

    Parses standard NdS dice expressions (for example, '1d20' or '2d6') and applies
    flat skill modifiers plus advantage or disadvantage for single-die d20 checks.

    Args:
        expression: Dice notation in NdS format where 1 <= N <= 20 and S is one of
            4, 6, 8, 10, 12, 20, or 100 (for example, '1d20' or '3d6').
        skill_modifier: Flat integer bonus or penalty added to the roll total
            (valid range: -20 to +30; pass 0 if none).
        advantage_mode: Roll mode — must be 'normal', 'advantage', or
            'disadvantage'. Advantage/disadvantage rolls twice and keeps the
            higher or lower value.

    Returns:
        A JSON-serializable ToolResponse dict with 'status', 'data' containing
        exact individual rolls and total, and 'recovery_hint' on invalid inputs.
    """
    try:
        parsed = DiceRollInput(
            expression=expression,
            skill_modifier=skill_modifier,
            advantage_mode=advantage_mode,  # type: ignore[arg-type]
        )
    except ValidationError as exc:
        return _validation_error_response(
            exc,
            "Provide expression in NdS format (e.g. '1d20'), skill_modifier between "
            "-20 and 30, and advantage_mode in {'normal', 'advantage', 'disadvantage'}.",
        )

    match = _DICE_PATTERN.match(parsed.expression)
    if not match:
        return ToolResponse(
            status="error",
            data={"invalid_expression": parsed.expression},
            recovery_hint=(
                "Use strict NdS format such as '1d20' or '2d6' without inline '+/-' "
                "offsets; pass flat modifiers via skill_modifier instead."
            ),
        ).model_dump()

    count = int(match.group(1))
    sides = int(match.group(2))
    if not (1 <= count <= _MAX_DICE_COUNT) or sides not in _ALLOWED_DIE_SIDES:
        return ToolResponse(
            status="error",
            data={"count": count, "sides": sides},
            recovery_hint=(
                f"Dice count must be 1..{_MAX_DICE_COUNT} and die sides must be one of "
                f"{sorted(_ALLOWED_DIE_SIDES)} (e.g., '1d20', '2d6', '1d100')."
            ),
        ).model_dump()

    if parsed.advantage_mode in ("advantage", "disadvantage"):
        first = [random.randint(1, sides) for _ in range(count)]
        second = [random.randint(1, sides) for _ in range(count)]
        all_rolls = first + second
        kept = (
            first
            if (
                (parsed.advantage_mode == "advantage" and sum(first) >= sum(second))
                or (
                    parsed.advantage_mode == "disadvantage"
                    and sum(first) <= sum(second)
                )
            )
            else second
        )
    else:
        kept = [random.randint(1, sides) for _ in range(count)]
        all_rolls = list(kept)

    total = sum(kept) + parsed.skill_modifier
    is_crit_hit = count == 1 and sides == 20 and kept[0] == 20
    is_crit_fail = count == 1 and sides == 20 and kept[0] == 1

    result = DiceRollData(
        expression=f"{count}d{sides}",
        rolls=all_rolls,
        kept_rolls=kept,
        skill_modifier=parsed.skill_modifier,
        total=total,
        advantage_mode=parsed.advantage_mode,
        is_critical_hit=is_crit_hit,
        is_critical_fail=is_crit_fail,
    )
    return ToolResponse(status="success", data=result.model_dump()).model_dump()


def retrieve_campaign_lore(
    query: str,
    category: str,
    max_results: int,
) -> dict[str, Any]:
    """Searches persistent Elderglen campaign canon for NPCs, factions, locations, or rules.

    Queries Vertex AI Search in GCP mode or the local persistent SQLite FTS5 lore
    index in local mode to ground agent responses in established campaign canon.

    Args:
        query: Natural-language keywords or entity name to search (e.g.,
            'Shattered Spire' or 'Captain Vael').
        category: Category filter — must be one of 'all', 'npc', 'faction',
            'location', or 'rule'.
        max_results: Maximum number of matching lore entries to return (1 to 10).

    Returns:
        A ToolResponse dict containing ranked 'entries' or a 'recovery_hint'
        suggesting broader keywords if no entries matched.
    """
    try:
        parsed = LoreSearchInput(
            query=query,
            category=category,  # type: ignore[arg-type]
            max_results=max_results,
        )
    except ValidationError as exc:
        return _validation_error_response(
            exc,
            "Provide a query of 2-200 chars, category in {'all','npc','faction',"
            "'location','rule'}, and max_results between 1 and 10.",
        )

    entries = get_lore_store().search(
        parsed.query,
        category=parsed.category,
        max_results=parsed.max_results,
    )
    if not entries:
        return ToolResponse(
            status="error",
            data={"query": parsed.query, "category": parsed.category, "entries": []},
            recovery_hint=(
                "No lore matched that exact query. Retry with category='all' or broader "
                "Elderglen keywords such as 'Shattered Spire', 'Obsidian Guild', "
                "'Silver Wardens', 'Captain Vael', or 'Mistwood Pass'."
            ),
        ).model_dump()

    return ToolResponse(
        status="success",
        data={
            "query": parsed.query,
            "category": parsed.category,
            "entries": [entry.model_dump() for entry in entries],
        },
    ).model_dump()


def get_character_sheet(character_id: str) -> dict[str, Any]:
    """Retrieves a party member's persistent character sheet from the campaign database.

    Returns current HP, max HP, class, level, status, inventory items, and active
    conditions so mechanical checks never rely on guessed stats.

    Args:
        character_id: Unique snake_case character identifier (for example,
            'lyra_shadowstep', 'thorne_ironclad', or 'mira_sunweaver').

    Returns:
        A ToolResponse dict with character sheet fields on success, or an error
        listing valid party character_ids in 'recovery_hint'.
    """
    try:
        parsed = CharacterSheetInput(character_id=character_id)
    except ValidationError as exc:
        return _validation_error_response(
            exc, "Provide a valid snake_case character_id string."
        )

    store = get_campaign_store()
    sheet = store.get_character(parsed.character_id)
    if sheet is None:
        valid_ids = store.list_character_ids()
        return ToolResponse(
            status="error",
            data={
                "requested_character_id": parsed.character_id,
                "valid_ids": valid_ids,
            },
            recovery_hint=(
                f"Character '{parsed.character_id}' was not found. Call "
                f"get_character_sheet again using one of the valid party IDs: "
                f"{', '.join(valid_ids)}."
            ),
        ).model_dump()

    return ToolResponse(status="success", data=sheet.model_dump()).model_dump()


def update_character_inventory_or_hp(
    character_id: str,
    hp_delta: int,
    add_items: list[str],
    remove_items: list[str],
    reason: str,
) -> dict[str, Any]:
    """Applies routine, reversible HP or inventory updates to a living character.

    Persists healing, non-lethal damage, loot pickups, or consumed items. Strictly
    refuses lethal damage that crosses the permadeath threshold (HP <= -max_hp) and
    guides escalation to the Human-in-the-Loop gated `execute_character_permadeath`.

    Args:
        character_id: Unique snake_case identifier of the character to update.
        hp_delta: Signed HP change (positive for healing, negative for damage, 0 if unchanged).
        add_items: List of item names to add to inventory (pass [] if none).
        remove_items: List of item names to remove from inventory (pass [] if none).
        reason: Concise in-world justification for the state change.

    Returns:
        A ToolResponse dict containing the updated character sheet, or a guided
        error directing escalation when permadeath or missing items occur.
    """
    try:
        parsed = CharacterMutationInput(
            character_id=character_id,
            hp_delta=hp_delta,
            add_items=add_items,
            remove_items=remove_items,
            reason=reason,
        )
    except ValidationError as exc:
        return _validation_error_response(
            exc,
            "Provide valid character_id, hp_delta (-200..200), string lists for "
            "add_items/remove_items, and a brief reason.",
        )

    store = get_campaign_store()
    sheet = store.get_character(parsed.character_id)
    if sheet is None:
        valid_ids = store.list_character_ids()
        return ToolResponse(
            status="error",
            data={
                "requested_character_id": parsed.character_id,
                "valid_ids": valid_ids,
            },
            recovery_hint=(
                f"Character '{parsed.character_id}' does not exist. Use one of: "
                f"{', '.join(valid_ids)}."
            ),
        ).model_dump()

    if sheet.status == "deceased":
        return ToolResponse(
            status="error",
            data={"character_id": sheet.character_id, "status": sheet.status},
            recovery_hint=(
                f"{sheet.name} is permanently deceased and cannot be modified via "
                "routine HP/inventory updates."
            ),
        ).model_dump()

    projected_hp = sheet.hp + parsed.hp_delta
    if projected_hp <= -sheet.max_hp:
        return ToolResponse(
            status="error",
            data={
                "character_id": sheet.character_id,
                "current_hp": sheet.hp,
                "max_hp": sheet.max_hp,
                "hp_delta": parsed.hp_delta,
                "projected_hp": projected_hp,
            },
            recovery_hint=(
                f"Damage of {parsed.hp_delta} drops {sheet.name} to {projected_hp} HP "
                f"(at or below lethal permadeath threshold -{sheet.max_hp}). Do NOT "
                "apply this via update_character_inventory_or_hp; transfer to "
                "narrative_architect_agent to invoke execute_character_permadeath "
                "for explicit Human DM confirmation."
            ),
        ).model_dump()

    missing_items = [
        item for item in parsed.remove_items if item not in sheet.inventory
    ]
    if missing_items:
        return ToolResponse(
            status="error",
            data={"missing_items": missing_items, "current_inventory": sheet.inventory},
            recovery_hint=(
                f"Cannot remove {missing_items} because they are not in {sheet.name}'s "
                f"inventory ({sheet.inventory}). Verify exact item spelling and retry."
            ),
        ).model_dump()

    new_hp = max(0, min(sheet.max_hp, projected_hp))
    new_status = "unconscious" if new_hp == 0 else "alive"
    new_inventory = list(sheet.inventory)
    for item in parsed.remove_items:
        new_inventory.remove(item)
    new_inventory.extend(parsed.add_items)

    updated = CharacterSheetData(
        character_id=sheet.character_id,
        name=sheet.name,
        character_class=sheet.character_class,
        level=sheet.level,
        hp=new_hp,
        max_hp=sheet.max_hp,
        status=new_status,  # type: ignore[arg-type]
        inventory=new_inventory,
        conditions=sheet.conditions,
    )
    store.save_character(updated)
    return ToolResponse(
        status="success",
        data={"character": updated.model_dump(), "reason": parsed.reason},
    ).model_dump()


def record_faction_reputation_shift(
    faction_id: str,
    delta: int,
    catalyst_event: str,
) -> dict[str, Any]:
    """Records a persistent reputation shift with an Elderglen faction.

    Updates the faction's numeric standing (-100 to +100), recalculates its
    disposition tier (hostile/wary/neutral/friendly/allied), and appends the
    catalyst event to persistent campaign history.

    Args:
        faction_id: Unique snake_case faction identifier (for example,
            'obsidian_guild', 'silver_wardens', or 'ember_council').
        delta: Signed integer reputation change between -50 and +50.
        catalyst_event: Short description of the party action causing the shift.

    Returns:
        A ToolResponse dict with the updated faction standing or a guided error
        listing valid faction_ids.
    """
    try:
        parsed = FactionReputationInput(
            faction_id=faction_id,
            delta=delta,
            catalyst_event=catalyst_event,
        )
    except ValidationError as exc:
        return _validation_error_response(
            exc,
            "Provide a valid faction_id, delta between -50 and 50, and a "
            "catalyst_event of 5-240 characters.",
        )

    store = get_campaign_store()
    updated = store.update_faction_reputation(
        parsed.faction_id, parsed.delta, parsed.catalyst_event
    )
    if updated is None:
        valid_factions = store.list_faction_ids()
        return ToolResponse(
            status="error",
            data={
                "requested_faction_id": parsed.faction_id,
                "valid_ids": valid_factions,
            },
            recovery_hint=(
                f"Faction '{parsed.faction_id}' was not found. Retry with one of: "
                f"{', '.join(valid_factions)}."
            ),
        ).model_dump()

    return ToolResponse(status="success", data=updated.model_dump()).model_dump()


def execute_character_permadeath(
    character_id: str,
    cause_of_death: str,
    final_words: str,
    tool_context: ToolContext,
) -> dict[str, Any]:
    """Marks a character permanently deceased after explicit Human DM confirmation.

    This is an irreversible high-stakes campaign mutation protected by a
    Human-in-the-Loop confirmation gate. On first invocation, it pauses execution
    via ADK confirmation and waits for human approval before modifying persistent
    character state.

    Args:
        character_id: Unique snake_case identifier of the character to mark deceased.
        cause_of_death: Narrative cause of permanent death (5-240 characters).
        final_words: Optional final words spoken by the fallen character.

    Returns:
        A ToolResponse dict with status='pending_confirmation' before human
        sign-off, status='success' once approved and committed, or status='error'
        if rejected or invalid.
    """
    try:
        parsed = PermadeathInput(
            character_id=character_id,
            cause_of_death=cause_of_death,
            final_words=final_words,
        )
    except ValidationError as exc:
        return _validation_error_response(
            exc,
            "Provide valid character_id, cause_of_death (5-240 chars), and final_words.",
        )

    store = get_campaign_store()
    sheet = store.get_character(parsed.character_id)
    if sheet is None:
        valid_ids = store.list_character_ids()
        return ToolResponse(
            status="error",
            data={
                "requested_character_id": parsed.character_id,
                "valid_ids": valid_ids,
            },
            recovery_hint=(
                f"Character '{parsed.character_id}' not found. Valid party IDs: "
                f"{', '.join(valid_ids)}."
            ),
        ).model_dump()

    confirmation = tool_context.tool_confirmation
    if confirmation is None:
        hint = (
            f"HIGH-STAKES CONFIRMATION REQUIRED: Permanently kill {sheet.name} "
            f"({sheet.character_id})? Cause: {parsed.cause_of_death}"
        )
        tool_context.request_confirmation(
            hint=hint,
            payload={
                "action": "execute_character_permadeath",
                "character_id": sheet.character_id,
                "character_name": sheet.name,
                "cause_of_death": parsed.cause_of_death,
            },
        )
        return ToolResponse(
            status="pending_confirmation",
            data={
                "character_id": sheet.character_id,
                "character_name": sheet.name,
                "cause_of_death": parsed.cause_of_death,
                "confirmation_prompt": hint,
            },
            recovery_hint=(
                "Execution paused awaiting explicit Human DM approval. Present the "
                "confirmation prompt to the user and do NOT claim the death occurred yet."
            ),
        ).model_dump()

    if not confirmation.confirmed:
        return ToolResponse(
            status="error",
            data={"character_id": sheet.character_id, "approved": False},
            recovery_hint=(
                f"The Human DM rejected permadeath for {sheet.name}. Keep {sheet.name} "
                "alive/unconscious and narrate a narrow survival outcome."
            ),
        ).model_dump()

    deceased_sheet = CharacterSheetData(
        character_id=sheet.character_id,
        name=sheet.name,
        character_class=sheet.character_class,
        level=sheet.level,
        hp=0,
        max_hp=sheet.max_hp,
        status="deceased",
        inventory=sheet.inventory,
        conditions=[*sheet.conditions, "deceased"],
    )
    store.save_character(deceased_sheet)
    event_id = store.record_world_event(
        event_type="character_permadeath",
        target_id=sheet.character_id,
        summary=f"{sheet.name} fell permanently: {parsed.cause_of_death}",
        metadata={
            "cause_of_death": parsed.cause_of_death,
            "final_words": parsed.final_words,
        },
    )
    return ToolResponse(
        status="success",
        data={
            "event_id": event_id,
            "character": deceased_sheet.model_dump(),
            "cause_of_death": parsed.cause_of_death,
            "final_words": parsed.final_words,
        },
    ).model_dump()


def trigger_world_cataclysm(
    region_id: str,
    event_name: str,
    affected_factions: list[str],
    severity: str,
    tool_context: ToolContext,
) -> dict[str, Any]:
    """Commits an irreversible world-altering cataclysm after Human DM confirmation.

    Protected by a Human-in-the-Loop confirmation gate so dramatic realm changes
    (such as shattering a citadel or severing a kingdom treaty) never persist
    without explicit human approval.

    Args:
        region_id: Snake_case identifier of the affected Elderglen region
            (for example, 'shattered_spire' or 'mistwood_pass').
        event_name: Memorable title for the cataclysm (4-120 characters).
        affected_factions: Non-empty list of faction IDs impacted by the event.
        severity: Impact level — must be either 'major' or 'catastrophic'.

    Returns:
        A ToolResponse dict with status='pending_confirmation' before human
        approval, status='success' once confirmed and recorded, or status='error'
        if rejected or invalid.
    """
    try:
        parsed = WorldCataclysmInput(
            region_id=region_id,
            event_name=event_name,
            affected_factions=affected_factions,
            severity=severity,  # type: ignore[arg-type]
        )
    except ValidationError as exc:
        return _validation_error_response(
            exc,
            "Provide region_id, event_name (4-120 chars), non-empty affected_factions, "
            "and severity in {'major', 'catastrophic'}.",
        )

    confirmation = tool_context.tool_confirmation
    if confirmation is None:
        hint = (
            f"HIGH-STAKES CONFIRMATION REQUIRED: Trigger {parsed.severity} cataclysm "
            f"'{parsed.event_name}' in region '{parsed.region_id}' affecting "
            f"{', '.join(parsed.affected_factions)}?"
        )
        tool_context.request_confirmation(
            hint=hint,
            payload={
                "action": "trigger_world_cataclysm",
                "region_id": parsed.region_id,
                "event_name": parsed.event_name,
                "affected_factions": parsed.affected_factions,
                "severity": parsed.severity,
            },
        )
        return ToolResponse(
            status="pending_confirmation",
            data={
                "region_id": parsed.region_id,
                "event_name": parsed.event_name,
                "severity": parsed.severity,
                "confirmation_prompt": hint,
            },
            recovery_hint=(
                "Execution paused awaiting explicit Human DM approval. Ask the human DM "
                "to confirm before narrating the cataclysm as permanent."
            ),
        ).model_dump()

    if not confirmation.confirmed:
        return ToolResponse(
            status="error",
            data={"event_name": parsed.event_name, "approved": False},
            recovery_hint=(
                f"The Human DM rejected cataclysm '{parsed.event_name}'. Leave "
                f"'{parsed.region_id}' intact and describe how disaster was narrowly averted."
            ),
        ).model_dump()

    store = get_campaign_store()
    event_id = store.record_world_event(
        event_type="world_cataclysm",
        target_id=parsed.region_id,
        summary=f"[{parsed.severity.upper()}] {parsed.event_name}",
        metadata={
            "affected_factions": parsed.affected_factions,
            "severity": parsed.severity,
        },
    )
    return ToolResponse(
        status="success",
        data={
            "event_id": event_id,
            "region_id": parsed.region_id,
            "event_name": parsed.event_name,
            "affected_factions": parsed.affected_factions,
            "severity": parsed.severity,
        },
    ).model_dump()
