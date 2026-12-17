"""
Couche d'accès à la base SQLite.
- Toutes les tables du projet sont créées ici.
- Opérations asynchrones via aiosqlite.
- Garantie : un signal n'est jamais exécuté deux fois après redémarrage.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import aiosqlite

from config import get_db_path
from core.constants import (
    POSITION_STATUS_OPEN,
    SIGNAL_STATUS_NEW,
)


class Database:
    """Gestionnaire de base de données SQLite asynchrone."""

    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = db_path or get_db_path()
        self._conn: Optional[aiosqlite.Connection] = None

    # ------------------------------------------------------------------
    # Cycle de vie
    # ------------------------------------------------------------------
    async def connect(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(str(self.db_path))
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL;")
        await self._conn.execute("PRAGMA foreign_keys=ON;")
        await self._create_tables()

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()
            self._conn = None

    async def _create_tables(self) -> None:
        assert self._conn is not None
        scripts = [
            """
            CREATE TABLE IF NOT EXISTS telegram_groups (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id         INTEGER NOT NULL UNIQUE,
                title           TEXT,
                username        TEXT,
                is_monitored    INTEGER NOT NULL DEFAULT 0,
                custom_rules    TEXT,
                created_at      TEXT NOT NULL,
                updated_at      TEXT NOT NULL
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS messages (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id         INTEGER NOT NULL,
                message_id      INTEGER NOT NULL,
                original_chat_id    INTEGER,
                original_message_id INTEGER,
                is_forwarded    INTEGER NOT NULL DEFAULT 0,
                is_edited       INTEGER NOT NULL DEFAULT 0,
                text            TEXT,
                has_image       INTEGER NOT NULL DEFAULT 0,
                image_path      TEXT,
                received_at     TEXT NOT NULL,
                processed       INTEGER NOT NULL DEFAULT 0,
                UNIQUE(chat_id, message_id)
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS signals (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                signal_hash     TEXT NOT NULL UNIQUE,
                chat_id         INTEGER NOT NULL,
                message_id      INTEGER NOT NULL,
                direction       TEXT,
                symbol          TEXT,
                entry_price     REAL,
                entry_zone_min  REAL,
                entry_zone_max  REAL,
                order_type      TEXT,
                stop_loss       REAL,
                tp1             REAL,
                tp2             REAL,
                tp3             REAL,
                tp4             REAL,
                raw_text        TEXT,
                ocr_used        INTEGER NOT NULL DEFAULT 0,
                status          TEXT NOT NULL DEFAULT 'NEW',
                rejection_reason TEXT,
                detected_at     TEXT NOT NULL,
                executed_at     TEXT
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS positions (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                signal_id       INTEGER NOT NULL,
                ticket          INTEGER,
                symbol          TEXT,
                direction       TEXT,
                volume          REAL,
                open_price      REAL,
                stop_loss       REAL,
                take_profit     REAL,
                tp_level        INTEGER,
                magic_number    INTEGER,
                comment         TEXT,
                status          TEXT NOT NULL DEFAULT 'OPEN',
                close_price     REAL,
                profit          REAL,
                opened_at       TEXT NOT NULL,
                closed_at       TEXT,
                FOREIGN KEY(signal_id) REFERENCES signals(id)
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS modifications (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                signal_id       INTEGER NOT NULL,
                chat_id         INTEGER NOT NULL,
                message_id      INTEGER NOT NULL,
                mod_type        TEXT NOT NULL,
                new_value       TEXT,
                applied         INTEGER NOT NULL DEFAULT 0,
                applied_at      TEXT,
                created_at      TEXT NOT NULL,
                FOREIGN KEY(signal_id) REFERENCES signals(id)
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS daily_results (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                date            TEXT NOT NULL UNIQUE,
                starting_balance REAL,
                ending_balance   REAL,
                trades_count     INTEGER,
                total_profit     REAL,
                max_drawdown     REAL
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS settings (
                key             TEXT PRIMARY KEY,
                value           TEXT NOT NULL,
                updated_at      TEXT NOT NULL
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS logs (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                level           TEXT NOT NULL,
                module          TEXT,
                message         TEXT NOT NULL,
                created_at      TEXT NOT NULL
            );
            """,
        ]
        for s in scripts:
            await self._conn.executescript(s)
        await self._conn.commit()

    # ------------------------------------------------------------------
    # Groupes Telegram
    # ------------------------------------------------------------------
    async def upsert_group(
        self,
        chat_id: int,
        title: str,
        username: Optional[str],
        is_monitored: bool = False,
        custom_rules: Optional[dict] = None,
    ) -> None:
        assert self._conn is not None
        now = datetime.utcnow().isoformat()
        rules_json = json.dumps(custom_rules or {})
        await self._conn.execute(
            """
            INSERT INTO telegram_groups(chat_id, title, username, is_monitored, custom_rules, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                title=excluded.title,
                username=excluded.username,
                is_monitored=excluded.is_monitored,
                custom_rules=excluded.custom_rules,
                updated_at=excluded.updated_at
            """,
            (chat_id, title, username, int(is_monitored), rules_json, now, now),
        )
        await self._conn.commit()

    async def get_monitored_groups(self) -> List[Dict[str, Any]]:
        assert self._conn is not None
        cursor = await self._conn.execute(
            "SELECT * FROM telegram_groups WHERE is_monitored = 1"
        )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]

    async def set_group_monitored(self, chat_id: int, monitored: bool) -> None:
        assert self._conn is not None
        await self._conn.execute(
            "UPDATE telegram_groups SET is_monitored=?, updated_at=? WHERE chat_id=?",
            (int(monitored), datetime.utcnow().isoformat(), chat_id),
        )
        await self._conn.commit()

    # ------------------------------------------------------------------
    # Messages
    # ------------------------------------------------------------------
    async def save_message(
        self,
        chat_id: int,
        message_id: int,
        text: Optional[str],
        has_image: bool = False,
        image_path: Optional[str] = None,
        is_forwarded: bool = False,
        original_chat_id: Optional[int] = None,
        original_message_id: Optional[int] = None,
        is_edited: bool = False,
    ) -> bool:
        """Enregistre un message. Retourne False si doublon."""
        assert self._conn is not None
        try:
            await self._conn.execute(
                """
                INSERT INTO messages(
                    chat_id, message_id, original_chat_id, original_message_id,
                    is_forwarded, is_edited, text, has_image, image_path, received_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    chat_id, message_id, original_chat_id, original_message_id,
                    int(is_forwarded), int(is_edited), text, int(has_image),
                    image_path, datetime.utcnow().isoformat(),
                ),
            )
            await self._conn.commit()
            return True
        except sqlite3.IntegrityError:
            # Message déjà enregistré (doublon)
            return False

    # ------------------------------------------------------------------
    # Signaux
    # ------------------------------------------------------------------
    async def signal_exists(self, signal_hash: str) -> bool:
        assert self._conn is not None
        cursor = await self._conn.execute(
            "SELECT 1 FROM signals WHERE signal_hash = ? LIMIT 1",
            (signal_hash,),
        )
        row = await cursor.fetchone()
        return row is not None

    async def insert_signal(self, data: Dict[str, Any]) -> int:
        assert self._conn is not None
        data.setdefault("status", SIGNAL_STATUS_NEW)
        data.setdefault("detected_at", datetime.utcnow().isoformat())
        cols = ", ".join(data.keys())
        placeholders = ", ".join("?" for _ in data)
        sql = f"INSERT INTO signals({cols}) VALUES ({placeholders})"
        cursor = await self._conn.execute(sql, tuple(data.values()))
        await self._conn.commit()
        return cursor.lastrowid

    async def update_signal_status(
        self, signal_id: int, status: str, rejection_reason: Optional[str] = None
    ) -> None:
        assert self._conn is not None
        await self._conn.execute(
            "UPDATE signals SET status=?, rejection_reason=? WHERE id=?",
            (status, rejection_reason, signal_id),
        )
        await self._conn.commit()

    async def mark_signal_executed(self, signal_id: int) -> None:
        assert self._conn is not None
        await self._conn.execute(
            "UPDATE signals SET status='EXECUTED', executed_at=? WHERE id=?",
            (datetime.utcnow().isoformat(), signal_id),
        )
        await self._conn.commit()

    # ------------------------------------------------------------------
    # Positions
    # ------------------------------------------------------------------
    async def insert_position(self, data: Dict[str, Any]) -> int:
        assert self._conn is not None
        data.setdefault("status", POSITION_STATUS_OPEN)
        data.setdefault("opened_at", datetime.utcnow().isoformat())
        cols = ", ".join(data.keys())
        placeholders = ", ".join("?" for _ in data)
        sql = f"INSERT INTO positions({cols}) VALUES ({placeholders})"
        cursor = await self._conn.execute(sql, tuple(data.values()))
        await self._conn.commit()
        return cursor.lastrowid

    async def get_open_positions(self) -> List[Dict[str, Any]]:
        assert self._conn is not None
        cursor = await self._conn.execute(
            "SELECT * FROM positions WHERE status = 'OPEN'"
        )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]

    async def close_position(
        self,
        ticket: int,
        status: str,
        close_price: float,
        profit: float,
    ) -> None:
        assert self._conn is not None
        await self._conn.execute(
            """
            UPDATE positions
            SET status=?, close_price=?, profit=?, closed_at=?
            WHERE ticket=?
            """,
            (status, close_price, profit, datetime.utcnow().isoformat(), ticket),
        )
        await self._conn.commit()

    # ------------------------------------------------------------------
    # Modifications
    # ------------------------------------------------------------------
    async def insert_modification(self, data: Dict[str, Any]) -> int:
        assert self._conn is not None
        data.setdefault("created_at", datetime.utcnow().isoformat())
        cols = ", ".join(data.keys())
        placeholders = ", ".join("?" for _ in data)
        sql = f"INSERT INTO modifications({cols}) VALUES ({placeholders})"
        cursor = await self._conn.execute(sql, tuple(data.values()))
        await self._conn.commit()
        return cursor.lastrowid

    # ------------------------------------------------------------------
    # Stats dashboard
    # ------------------------------------------------------------------
    async def get_dashboard_stats(self) -> Dict[str, Any]:
        assert self._conn is not None
        stats: Dict[str, Any] = {}
        for table, where in [
            ("telegram_groups", "is_monitored=1"),
            ("signals", "1=1"),
            ("positions", "status='OPEN'"),
        ]:
            cursor = await self._conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}")
            row = await cursor.fetchone()
            stats[f"{table}_count"] = row[0] if row else 0
        return stats