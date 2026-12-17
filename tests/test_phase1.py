"""
Tests de validation de la Phase 1.
Exécuter avec : pytest tests/test_phase1.py -v
"""
import asyncio
import os
import sys
from pathlib import Path

import pytest

# Ajoute la racine du projet au path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Variables d'environnement minimales pour les tests
os.environ.setdefault("TELEGRAM_API_ID", "123456")
os.environ.setdefault("TELEGRAM_API_HASH", "abcdef1234567890abcdef1234567890")

from database.database import Database
from core.constants import SIGNAL_STATUS_NEW, POSITION_STATUS_OPEN


@pytest.fixture
async def db(tmp_path):
    db = Database(db_path=tmp_path / "test.db")
    await db.connect()
    yield db
    await db.close()


@pytest.mark.asyncio
async def test_tables_created(db):
    """Vérifie que toutes les tables sont créées."""
    cursor = await db._conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    )
    rows = await cursor.fetchall()
    tables = {r[0] for r in rows}
    expected = {
        "telegram_groups", "messages", "signals", "positions",
        "modifications", "daily_results", "settings", "logs",
    }
    assert expected.issubset(tables), f"Tables manquantes : {expected - tables}"


@pytest.mark.asyncio
async def test_upsert_group(db):
    await db.upsert_group(-100123456, "Gold Signals", "goldsig", True)
    groups = await db.get_monitored_groups()
    assert len(groups) == 1
    assert groups[0]["chat_id"] == -100123456
    assert groups[0]["title"] == "Gold Signals"


@pytest.mark.asyncio
async def test_message_dedup(db):
    """Un même message ne doit pas être enregistré deux fois."""
    ok1 = await db.save_message(-100, 1, "signal A")
    ok2 = await db.save_message(-100, 1, "signal A")
    assert ok1 is True
    assert ok2 is False


@pytest.mark.asyncio
async def test_signal_insert_and_status(db):
    data = {
        "signal_hash": "abc123",
        "chat_id": -100,
        "message_id": 42,
        "direction": "BUY",
        "symbol": "XAUUSD",
        "entry_price": 2650.0,
        "stop_loss": 2640.0,
        "tp1": 2660.0,
        "raw_text": "BUY XAUUSD @ 2650 SL 2640 TP 2660",
    }
    sid = await db.insert_signal(data)
    assert sid > 0

    exists = await db.signal_exists("abc123")
    assert exists is True

    await db.update_signal_status(sid, "EXECUTED")
    # Le hash reste unique, donc pas de ré-insertion possible
    with pytest.raises(Exception):
        await db.insert_signal(data)


@pytest.mark.asyncio
async def test_position_lifecycle(db):
    sid = await db.insert_signal({
        "signal_hash": "pos1",
        "chat_id": -100,
        "message_id": 1,
        "direction": "SELL",
        "symbol": "XAUUSD",
    })
    pid = await db.insert_position({
        "signal_id": sid,
        "ticket": 123456,
        "symbol": "XAUUSD",
        "direction": "SELL",
        "volume": 0.01,
        "open_price": 2650.0,
        "magic_number": 20261217,
    })
    open_pos = await db.get_open_positions()
    assert len(open_pos) == 1

    await db.close_position(123456, "CLOSED_TP", 2640.0, 10.0)
    open_pos = await db.get_open_positions()
    assert len(open_pos) == 0


def test_constants():
    from core.constants import GOLD_SYMBOL_ALIASES, ROBOT_MAGIC_NUMBER
    assert "XAUUSD" in GOLD_SYMBOL_ALIASES
    assert ROBOT_MAGIC_NUMBER == 20261217


if __name__ == "__main__":
    pytest.main([__file__, "-v"])