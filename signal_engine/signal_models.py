"""
Modèles de données pour les signaux et modifications.
Utilise Pydantic pour la validation stricte.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional


class Direction(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(str, Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    STOP = "STOP"


class ModType(str, Enum):
    """Types de modifications détectées sur un signal existant."""
    SL_TO_BE = "SL_TO_BE"              # Move SL to break-even
    SL_TO_PRICE = "SL_TO_PRICE"        # Move SL to specific price
    TRAILING_STOP = "TRAILING_STOP"    # Activate trailing
    TP_HIT = "TP_HIT"                  # TP level reached
    CLOSE_PARTIAL = "CLOSE_PARTIAL"    # Close X%
    CLOSE_ALL = "CLOSE_ALL"            # Close entire position
    CANCEL = "CANCEL"                  # Cancel signal
    EXIT = "EXIT"                      # Exit now


@dataclass
class ParsedSignal:
    """Signal de trading extrait d'un message Telegram."""
    direction: Direction
    symbol: str                              # Normalisé (ex: XAUUSD)
    order_type: OrderType = OrderType.MARKET

    entry_price: Optional[float] = None
    entry_zone_min: Optional[float] = None
    entry_zone_max: Optional[float] = None

    stop_loss: Optional[float] = None
    take_profits: List[float] = field(default_factory=list)  # 1 à 4 TP

    confidence: float = 0.0                  # 0.0 - 1.0
    parser_name: str = ""                    # Nom du parser ayant réussi
    raw_text: str = ""
    signal_hash: str = ""                    # Hash anti-doublon

    # Métadonnées Telegram
    chat_id: int = 0
    message_id: int = 0
    source_group: str = ""
    detected_at: str = ""

    def to_dict(self) -> dict:
        """Conversion pour insertion en base."""
        return {
            "signal_hash": self.signal_hash,
            "chat_id": self.chat_id,
            "message_id": self.message_id,
            "direction": self.direction.value,
            "symbol": self.symbol,
            "entry_price": self.entry_price,
            "entry_zone_min": self.entry_zone_min,
            "entry_zone_max": self.entry_zone_max,
            "order_type": self.order_type.value,
            "stop_loss": self.stop_loss,
            "tp1": self.take_profits[0] if len(self.take_profits) > 0 else None,
            "tp2": self.take_profits[1] if len(self.take_profits) > 1 else None,
            "tp3": self.take_profits[2] if len(self.take_profits) > 2 else None,
            "tp4": self.take_profits[3] if len(self.take_profits) > 3 else None,
            "raw_text": self.raw_text,
            "status": "PARSED",
            "detected_at": self.detected_at,
        }

    def effective_entry(self) -> Optional[float]:
        """Retourne le prix d'entrée effectif (milieu de zone si zone)."""
        if self.entry_price is not None:
            return self.entry_price
        if self.entry_zone_min is not None and self.entry_zone_max is not None:
            return (self.entry_zone_min + self.entry_zone_max) / 2
        return None


@dataclass
class Modification:
    """Modification détectée sur un signal existant."""
    mod_type: ModType
    new_value: Optional[float] = None      # Nouveau prix SL, pourcentage, etc.
    tp_level: Optional[int] = None         # Pour TP_HIT : quel TP (1-4)
    raw_text: str = ""
    chat_id: int = 0
    message_id: int = 0
    confidence: float = 0.0

    def to_dict(self, signal_id: int) -> dict:
        return {
            "signal_id": signal_id,
            "chat_id": self.chat_id,
            "message_id": self.message_id,
            "mod_type": self.mod_type.value,
            "new_value": str(self.new_value) if self.new_value is not None else None,
        }