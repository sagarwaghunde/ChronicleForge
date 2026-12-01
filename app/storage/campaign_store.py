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

"""Persistent campaign state store: SQLite locally, Firestore in GCP."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Protocol

from app.config import load_config
from app.schemas import CharacterSheetData, FactionStandingData

SEED_CHARACTERS: list[dict[str, Any]] = [
    {
        "character_id": "lyra_shadowstep",
        "name": "Lyra Shadowstep",
        "character_class": "Rogue",
        "level": 5,
        "hp": 38,
        "max_hp": 38,
        "status": "alive",
        "inventory": [
            "Moonsteel Dagger",
            "Thieves' Tools",
            "Cloak of Mists",
            "Healing Potion",
        ],
        "conditions": [],
    },
    {
        "character_id": "thorne_ironclad",
        "name": "Thorne Ironclad",
        "character_class": "Paladin",
        "level": 5,
        "hp": 52,
        "max_hp": 52,
        "status": "alive",
        "inventory": ["Sunblade Longsword", "Tower Shield", "Silver Warden Sigil"],
        "conditions": [],
    },
    {
        "character_id": "mira_sunweaver",
        "name": "Mira Sunweaver",
        "character_class": "Arcanist",
        "level": 5,
        "hp": 30,
        "max_hp": 30,
        "status": "alive",
        "inventory": [
            "Starlight Focus",
            "Spellbook of Elderglen",
            "Scroll of Feather Fall",
        ],
        "conditions": [],
    },
]

SEED_FACTIONS: list[dict[str, Any]] = [
    {
        "faction_id": "obsidian_guild",
        "name": "The Obsidian Guild",
        "reputation": -10,
        "recent_events": [
            "Suspected of smuggling relic shards from the Shattered Spire."
        ],
    },
    {
        "faction_id": "silver_wardens",
        "name": "The Silver Wardens",
        "reputation": 25,
        "recent_events": [
            "Thanked the party for escorting refugees through Mistwood Pass."
        ],
    },
    {
        "faction_id": "ember_council",
        "name": "The Ember Council",
        "reputation": 5,
        "recent_events": ["Requested an independent audit of the Crown Vault seals."],
    },
]


def _disposition_for_score(
    score: int,
) -> Literal["hostile", "wary", "neutral", "friendly", "allied"]:
    if score <= -40:
        return "hostile"
    if score <= -10:
        return "wary"
    if score < 20:
        return "neutral"
    if score < 60:
        return "friendly"
    return "allied"


class CampaignStore(Protocol):
    """Backend-agnostic persistent campaign state interface."""

    def list_character_ids(self) -> list[str]: ...

    def get_character(self, character_id: str) -> CharacterSheetData | None: ...

    def save_character(self, sheet: CharacterSheetData) -> None: ...

    def list_faction_ids(self) -> list[str]: ...

    def get_faction(self, faction_id: str) -> FactionStandingData | None: ...

    def update_faction_reputation(
        self, faction_id: str, delta: int, catalyst_event: str
    ) -> FactionStandingData | None: ...

    def record_world_event(
        self,
        *,
        event_type: str,
        target_id: str,
        summary: str,
        metadata: dict[str, Any],
    ) -> str: ...

    def list_world_events(self) -> list[dict[str, Any]]: ...


class SQLiteCampaignStore:
    """Persistent local SQLite campaign store with automatic Elderglen seeding."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS characters (
                    character_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    character_class TEXT NOT NULL,
                    level INTEGER NOT NULL,
                    hp INTEGER NOT NULL,
                    max_hp INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    inventory_json TEXT NOT NULL,
                    conditions_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS factions (
                    faction_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    reputation INTEGER NOT NULL,
                    recent_events_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS world_events (
                    event_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    metadata_json TEXT NOT NULL
                );
                """
            )
            cur = conn.execute("SELECT COUNT(*) FROM characters")
            if cur.fetchone()[0] == 0:
                for char in SEED_CHARACTERS:
                    conn.execute(
                        """
                        INSERT INTO characters
                        (character_id, name, character_class, level, hp, max_hp, status, inventory_json, conditions_json)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            char["character_id"],
                            char["name"],
                            char["character_class"],
                            char["level"],
                            char["hp"],
                            char["max_hp"],
                            char["status"],
                            json.dumps(char["inventory"]),
                            json.dumps(char["conditions"]),
                        ),
                    )
            cur = conn.execute("SELECT COUNT(*) FROM factions")
            if cur.fetchone()[0] == 0:
                for fac in SEED_FACTIONS:
                    conn.execute(
                        """
                        INSERT INTO factions
                        (faction_id, name, reputation, recent_events_json)
                        VALUES (?, ?, ?, ?)
                        """,
                        (
                            fac["faction_id"],
                            fac["name"],
                            fac["reputation"],
                            json.dumps(fac["recent_events"]),
                        ),
                    )

    def list_character_ids(self) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT character_id FROM characters ORDER BY character_id"
            ).fetchall()
        return [str(r["character_id"]) for r in rows]

    def get_character(self, character_id: str) -> CharacterSheetData | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM characters WHERE character_id = ?",
                (character_id,),
            ).fetchone()
        if not row:
            return None
        return CharacterSheetData(
            character_id=row["character_id"],
            name=row["name"],
            character_class=row["character_class"],
            level=row["level"],
            hp=row["hp"],
            max_hp=row["max_hp"],
            status=row["status"],
            inventory=json.loads(row["inventory_json"]),
            conditions=json.loads(row["conditions_json"]),
        )

    def save_character(self, sheet: CharacterSheetData) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE characters
                SET name = ?, character_class = ?, level = ?, hp = ?, max_hp = ?,
                    status = ?, inventory_json = ?, conditions_json = ?
                WHERE character_id = ?
                """,
                (
                    sheet.name,
                    sheet.character_class,
                    sheet.level,
                    sheet.hp,
                    sheet.max_hp,
                    sheet.status,
                    json.dumps(sheet.inventory),
                    json.dumps(sheet.conditions),
                    sheet.character_id,
                ),
            )

    def list_faction_ids(self) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT faction_id FROM factions ORDER BY faction_id"
            ).fetchall()
        return [str(r["faction_id"]) for r in rows]

    def get_faction(self, faction_id: str) -> FactionStandingData | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM factions WHERE faction_id = ?",
                (faction_id,),
            ).fetchone()
        if not row:
            return None
        score = int(row["reputation"])
        return FactionStandingData(
            faction_id=row["faction_id"],
            name=row["name"],
            reputation=score,
            disposition=_disposition_for_score(score),
            recent_events=json.loads(row["recent_events_json"]),
        )

    def update_faction_reputation(
        self, faction_id: str, delta: int, catalyst_event: str
    ) -> FactionStandingData | None:
        current = self.get_faction(faction_id)
        if current is None:
            return None
        new_score = max(-100, min(100, current.reputation + delta))
        events = [*current.recent_events, catalyst_event][-10:]
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE factions
                SET reputation = ?, recent_events_json = ?
                WHERE faction_id = ?
                """,
                (new_score, json.dumps(events), faction_id),
            )
        return FactionStandingData(
            faction_id=current.faction_id,
            name=current.name,
            reputation=new_score,
            disposition=_disposition_for_score(new_score),
            recent_events=events,
        )

    def record_world_event(
        self,
        *,
        event_type: str,
        target_id: str,
        summary: str,
        metadata: dict[str, Any],
    ) -> str:
        now = datetime.now(UTC).isoformat()
        event_id = f"evt_{int(datetime.now(UTC).timestamp() * 1000)}"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO world_events
                (event_id, created_at, event_type, target_id, summary, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (event_id, now, event_type, target_id, summary, json.dumps(metadata)),
            )
        return event_id

    def list_world_events(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM world_events ORDER BY created_at DESC"
            ).fetchall()
        return [
            {
                "event_id": r["event_id"],
                "created_at": r["created_at"],
                "event_type": r["event_type"],
                "target_id": r["target_id"],
                "summary": r["summary"],
                "metadata": json.loads(r["metadata_json"]),
            }
            for r in rows
        ]


class FirestoreCampaignStore:
    """Google Cloud Firestore campaign state backend for production GCP deployments."""

    def __init__(self, project_id: str, client: Any | None = None) -> None:
        self._project_id = project_id
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            from google.cloud import firestore

            self._client = firestore.Client(project=self._project_id)
        return self._client

    def list_character_ids(self) -> list[str]:
        docs = self._get_client().collection("chronicleforge_characters").stream()
        return sorted(doc.id for doc in docs)

    def get_character(self, character_id: str) -> CharacterSheetData | None:
        snap = (
            self._get_client()
            .collection("chronicleforge_characters")
            .document(character_id)
            .get()
        )
        if not snap.exists:
            return None
        return CharacterSheetData(**snap.to_dict())

    def save_character(self, sheet: CharacterSheetData) -> None:
        (
            self._get_client()
            .collection("chronicleforge_characters")
            .document(sheet.character_id)
            .set(sheet.model_dump())
        )

    def list_faction_ids(self) -> list[str]:
        docs = self._get_client().collection("chronicleforge_factions").stream()
        return sorted(doc.id for doc in docs)

    def get_faction(self, faction_id: str) -> FactionStandingData | None:
        snap = (
            self._get_client()
            .collection("chronicleforge_factions")
            .document(faction_id)
            .get()
        )
        if not snap.exists:
            return None
        data = snap.to_dict()
        score = int(data["reputation"])
        return FactionStandingData(
            faction_id=data["faction_id"],
            name=data["name"],
            reputation=score,
            disposition=_disposition_for_score(score),
            recent_events=data.get("recent_events", []),
        )

    def update_faction_reputation(
        self, faction_id: str, delta: int, catalyst_event: str
    ) -> FactionStandingData | None:
        current = self.get_faction(faction_id)
        if current is None:
            return None
        new_score = max(-100, min(100, current.reputation + delta))
        events = [*current.recent_events, catalyst_event][-10:]
        updated = FactionStandingData(
            faction_id=current.faction_id,
            name=current.name,
            reputation=new_score,
            disposition=_disposition_for_score(new_score),
            recent_events=events,
        )
        (
            self._get_client()
            .collection("chronicleforge_factions")
            .document(faction_id)
            .set(updated.model_dump())
        )
        return updated

    def record_world_event(
        self,
        *,
        event_type: str,
        target_id: str,
        summary: str,
        metadata: dict[str, Any],
    ) -> str:
        event_id = f"evt_{int(datetime.now(UTC).timestamp() * 1000)}"
        (
            self._get_client()
            .collection("chronicleforge_world_events")
            .document(event_id)
            .set(
                {
                    "event_id": event_id,
                    "created_at": datetime.now(UTC).isoformat(),
                    "event_type": event_type,
                    "target_id": target_id,
                    "summary": summary,
                    "metadata": metadata,
                }
            )
        )
        return event_id

    def list_world_events(self) -> list[dict[str, Any]]:
        docs = self._get_client().collection("chronicleforge_world_events").stream()
        return [doc.to_dict() for doc in docs]


_override_campaign_store: CampaignStore | None = None
_cached_campaign_store: CampaignStore | None = None


def set_campaign_store(store: CampaignStore | None) -> None:
    """Overrides the active campaign store (intended for tests)."""
    global _override_campaign_store
    _override_campaign_store = store


def get_campaign_store() -> CampaignStore:
    """Returns the configured persistent CampaignStore (Firestore in GCP, SQLite locally)."""
    global _cached_campaign_store
    if _override_campaign_store is not None:
        return _override_campaign_store
    if _cached_campaign_store is None:
        cfg = load_config()
        if cfg.use_firestore and cfg.gcp_project:
            _cached_campaign_store = FirestoreCampaignStore(project_id=cfg.gcp_project)
        else:
            _cached_campaign_store = SQLiteCampaignStore(db_path=cfg.local_db_path)
    return _cached_campaign_store
