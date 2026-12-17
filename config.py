"""
Configuration centralisée du projet.
Toutes les valeurs sont chargées depuis .env et validées par pydantic.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# Chemins de base du projet
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
LOGS_DIR = BASE_DIR / "logs"
SESSIONS_DIR = BASE_DIR / "sessions"

for d in (DATA_DIR, LOGS_DIR, SESSIONS_DIR):
    d.mkdir(parents=True, exist_ok=True)


class Settings(BaseSettings):
    """Paramètres globaux de l'application."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Telegram API ---
    telegram_api_id: int = Field(..., description="API ID Telegram")
    telegram_api_hash: str = Field(..., min_length=10)
    telegram_session_name: str = "main_session"

    # --- Bot de notifications ---
    notif_bot_token: str = ""
    notif_allowed_user_ids: List[int] = Field(default_factory=list)

    # --- MetaTrader 5 ---
    mt5_login: int = 0
    mt5_password: str = ""
    mt5_server: str = ""
    mt5_path: str = r"C:\Program Files\MetaTrader 5\terminal64.exe"

    # --- Trading ---
    symbol: str = "XAUUSD"
    fixed_lot: float = Field(default=0.01, gt=0)
    max_positions: int = Field(default=5, ge=1, le=100)
    max_daily_loss_usd: float = Field(default=100.0, ge=0)
    max_drawdown_usd: float = Field(default=500.0, ge=0)
    max_spread_points: int = Field(default=50, ge=0)
    signal_max_age_seconds: int = Field(default=300, ge=10)
    mode_simulation: bool = True
    mode_demo: bool = True

    # --- FTMO ---
    ftmo_enabled: bool = False
    ftmo_daily_loss_limit: float = Field(default=5.0, ge=0)
    ftmo_max_loss_limit: float = Field(default=10.0, ge=0)
    ftmo_safety_margin: float = Field(default=0.5, ge=0)

    # --- Chemins internes ---
    db_path: Path = DATA_DIR / "copier.db"
    log_path: Path = LOGS_DIR / "copier.log"

    @field_validator("notif_allowed_user_ids", mode="before")
    @classmethod
    def _parse_user_ids(cls, v):
        if isinstance(v, str):
            if not v.strip():
                return []
            return [int(x.strip()) for x in v.split(",") if x.strip()]
        return v


# Instance globale
settings = Settings()


def get_db_path() -> Path:
    return settings.db_path


def get_log_path() -> Path:
    return settings.log_path