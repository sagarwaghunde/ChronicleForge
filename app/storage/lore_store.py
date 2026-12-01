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

"""Persistent Elderglen lore retrieval: SQLite FTS5 locally, Vertex AI Search in GCP."""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Protocol

from app.config import load_config
from app.schemas import LoreEntry

SEED_LORE_ENTRIES: list[dict[str, Any]] = [
    {
        "lore_id": "lore_shattered_spire",
        "title": "The Shattered Spire",
        "category": "location",
        "summary": (
            "An obsidian tower north of Elderglen Keep fractured during the Astral Rift. "
            "Its lower vaults hold resonant relic shards sought by the Obsidian Guild."
        ),
        "tags": ["shattered spire", "relic shards", "obsidian guild", "vaults"],
    },
    {
        "lore_id": "lore_captain_vael",
        "title": "Captain Vael of the Silver Wardens",
        "category": "npc",
        "summary": (
            "A disciplined Silver Warden commander guarding Mistwood Pass. Rumors tie "
            "his missing brother to an Obsidian Guild courier ring."
        ),
        "tags": ["captain vael", "silver wardens", "mistwood pass", "obsidian guild"],
    },
    {
        "lore_id": "lore_obsidian_guild",
        "title": "The Obsidian Guild",
        "category": "faction",
        "summary": (
            "A secretive syndicate of relic brokers operating beneath Elderglen's docks. "
            "They trade forbidden runestones and bribe harbor inspectors."
        ),
        "tags": ["obsidian guild", "smuggling", "runestones", "docks"],
    },
    {
        "lore_id": "lore_ember_council",
        "title": "The Ember Council",
        "category": "faction",
        "summary": (
            "Elderglen's civic council of seven guildmasters who control the Crown Vault "
            "charters and mediate disputes between the Wardens and merchants."
        ),
        "tags": ["ember council", "crown vault", "politics", "charters"],
    },
    {
        "lore_id": "lore_permadeath_rule",
        "title": "House Rule: Lethal Permadeath Threshold",
        "category": "rule",
        "summary": (
            "If a character suffers damage reducing HP to negative max HP or below, "
            "they face permanent death and require explicit Human DM confirmation."
        ),
        "tags": ["permadeath", "hp", "combat", "confirmation", "rule"],
    },
    {
        "lore_id": "lore_mistwood_pass",
        "title": "Mistwood Pass",
        "category": "location",
        "summary": (
            "A fog-shrouded mountain corridor linking Elderglen to the northern mines. "
            "Ambushers use silver-chime decoys to mislead caravans."
        ),
        "tags": ["mistwood pass", "caravans", "northern mines", "silver wardens"],
    },
]


class LoreStore(Protocol):
    """Backend-agnostic persistent lore search interface."""

    def search(
        self, query: str, *, category: str = "all", max_results: int = 3
    ) -> list[LoreEntry]: ...


class SQLiteFtsLoreStore:
    """Local persistent SQLite FTS5 lore retrieval store."""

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
                CREATE TABLE IF NOT EXISTS lore_entries (
                    lore_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    category TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    tags_json TEXT NOT NULL
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS lore_fts USING fts5(
                    lore_id UNINDEXED,
                    title,
                    category,
                    summary,
                    tags
                );
                """
            )
            count = conn.execute("SELECT COUNT(*) FROM lore_entries").fetchone()[0]
            if count == 0:
                for item in SEED_LORE_ENTRIES:
                    conn.execute(
                        """
                        INSERT INTO lore_entries (lore_id, title, category, summary, tags_json)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            item["lore_id"],
                            item["title"],
                            item["category"],
                            item["summary"],
                            json.dumps(item["tags"]),
                        ),
                    )
                    conn.execute(
                        """
                        INSERT INTO lore_fts (lore_id, title, category, summary, tags)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            item["lore_id"],
                            item["title"],
                            item["category"],
                            item["summary"],
                            " ".join(item["tags"]),
                        ),
                    )

    def search(
        self, query: str, *, category: str = "all", max_results: int = 3
    ) -> list[LoreEntry]:
        tokens = [t for t in re.findall(r"[A-Za-z0-9]+", query.lower()) if len(t) > 1]
        if not tokens:
            return []
        fts_query = " OR ".join(f"{tok}*" for tok in tokens)
        sql = """
            SELECT e.lore_id, e.title, e.category, e.summary, e.tags_json
            FROM lore_fts f
            JOIN lore_entries e ON e.lore_id = f.lore_id
            WHERE lore_fts MATCH ?
        """
        params: list[Any] = [fts_query]
        if category != "all":
            sql += " AND e.category = ?"
            params.append(category)
        sql += " ORDER BY bm25(lore_fts) LIMIT ?"
        params.append(max_results)

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()

        return [
            LoreEntry(
                lore_id=r["lore_id"],
                title=r["title"],
                category=r["category"],
                summary=r["summary"],
                tags=json.loads(r["tags_json"]),
            )
            for r in rows
        ]


class VertexAiSearchLoreStore:
    """Vertex AI Search (Discovery Engine) lore retrieval store for GCP mode."""

    def __init__(self, data_store_path: str, client: Any | None = None) -> None:
        self._data_store_path = data_store_path
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            from google.cloud import discoveryengine_v1 as discoveryengine

            self._client = discoveryengine.SearchServiceClient()
        return self._client

    def search(
        self, query: str, *, category: str = "all", max_results: int = 3
    ) -> list[LoreEntry]:
        from google.cloud import discoveryengine_v1 as discoveryengine

        serving_config = f"{self._data_store_path}/servingConfigs/default_config"
        filter_expr = f'category: ANY("{category}")' if category != "all" else ""
        request = discoveryengine.SearchRequest(
            serving_config=serving_config,
            query=query,
            page_size=max_results,
            filter=filter_expr,
        )
        response = self._get_client().search(request=request)
        entries: list[LoreEntry] = []
        for result in response.results:
            doc = result.document
            struct_data = dict(doc.struct_data) if doc.struct_data else {}
            entries.append(
                LoreEntry(
                    lore_id=doc.id or "vertex_lore",
                    title=str(struct_data.get("title", doc.id or "Lore Entry")),
                    category=str(struct_data.get("category", category)),
                    summary=str(struct_data.get("summary", "")),
                    tags=list(struct_data.get("tags", [])),
                )
            )
        return entries


_override_lore_store: LoreStore | None = None
_cached_lore_store: LoreStore | None = None


def set_lore_store(store: LoreStore | None) -> None:
    """Overrides the active lore store (intended for tests)."""
    global _override_lore_store
    _override_lore_store = store


def get_lore_store() -> LoreStore:
    """Returns Vertex AI Search lore store when configured, else SQLite FTS5."""
    global _cached_lore_store
    if _override_lore_store is not None:
        return _override_lore_store
    if _cached_lore_store is None:
        cfg = load_config()
        if cfg.vertex_search_data_store_path:
            _cached_lore_store = VertexAiSearchLoreStore(
                data_store_path=cfg.vertex_search_data_store_path
            )
        else:
            _cached_lore_store = SQLiteFtsLoreStore(db_path=cfg.local_db_path)
    return _cached_lore_store
