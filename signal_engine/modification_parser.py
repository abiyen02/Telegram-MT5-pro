"""
Détection des modifications sur un signal existant :
- MOVE SL TO BE / BREAK EVEN
- MOVE SL TO 3650
- TRAILING STOP
- TP1 HIT / TP2 HIT
- CLOSE 50% / CLOSE ALL
- CANCEL SIGNAL / EXIT NOW
"""
from __future__ import annotations

import re
from typing import Optional

from loguru import logger

from signal_engine.signal_models import ModType, Modification


# Patterns de modifications
PATTERNS = [
    # SL → Break Even
    (
        ModType.SL_TO_BE,
        re.compile(
            r"\b(?:MOVE\s+)?SL\s+(?:TO\s+)?(?:BE|BREAK\s*EVEN|BREAKEVEN|ENTRY|ENTR[ÉE]|0)\b",
            re.IGNORECASE,
        ),
        None,
    ),
    # SL → prix spécifique
    (
        ModType.SL_TO_PRICE,
        re.compile(
            r"\b(?:MOVE\s+)?SL\s+(?:TO|@|=|:)\s*(\d{3,5}(?:[.,]\d{1,2})?)\b",
            re.IGNORECASE,
        ),
        1,  # groupe contenant le prix
    ),
    # Trailing Stop
    (
        ModType.TRAILING_STOP,
        re.compile(r"\bTRAILING\s*STOP\b", re.IGNORECASE),
        None,
    ),
    # TP HIT
    (
        ModType.TP_HIT,
        re.compile(r"\bTP\s*(\d)\s*(?:HIT|REACHED|TOUCH[ÉE]|ATTEINT)\b", re.IGNORECASE),
        1,  # groupe contenant le numéro de TP
    ),
    # Close partiel
    (
        ModType.CLOSE_PARTIAL,
        re.compile(r"\bCLOSE\s+(\d{1,3})\s*%?\b", re.IGNORECASE),
        1,  # groupe contenant le pourcentage
    ),
    # Close all
    (
        ModType.CLOSE_ALL,
        re.compile(r"\bCLOSE\s+ALL\b|\bCLOSE\s+POSITION\b", re.IGNORECASE),
        None,
    ),
    # Cancel
    (
        ModType.CANCEL,
        re.compile(
            r"\b(?:CANCEL|ANNULER|DELETE|SUPPRIMER)\s+(?:SIGNAL|ORDER|ORDRE|TRADE)\b",
            re.IGNORECASE,
        ),
        None,
    ),
    # Exit
    (
        ModType.EXIT,
        re.compile(r"\bEXIT\s+NOW\b|\bEXIT\s+TRADE\b|\bSORTIE\b", re.IGNORECASE),
        None,
    ),
]


class ModificationParser:
    """Détecte les modifications dans un message."""

    def parse(
        self,
        text: str,
        chat_id: int,
        message_id: int,
    ) -> Optional[Modification]:
        """Tente d'extraire une modification du texte."""
        if not text:
            return None

        for mod_type, pattern, value_group in PATTERNS:
            m = pattern.search(text)
            if not m:
                continue

            new_value = None
            tp_level = None
            confidence = 0.8

            if value_group is not None:
                try:
                    raw = m.group(value_group)
                    # TP level ?
                    if mod_type == ModType.TP_HIT:
                        tp_level = int(raw)
                        if not (1 <= tp_level <= 4):
                            continue
                    # Pourcentage ?
                    elif mod_type == ModType.CLOSE_PARTIAL:
                        new_value = float(raw)
                        if not (0 < new_value <= 100):
                            continue
                    # Prix ?
                    elif mod_type == ModType.SL_TO_PRICE:
                        new_value = float(raw.replace(",", "."))
                        if not (500 <= new_value <= 10000):
                            continue
                except (ValueError, IndexError):
                    continue

            mod = Modification(
                mod_type=mod_type,
                new_value=new_value,
                tp_level=tp_level,
                raw_text=text,
                chat_id=chat_id,
                message_id=message_id,
                confidence=confidence,
            )
            logger.info(
                "Modification détectée : {} (chat={} msg={})",
                mod_type.value, chat_id, message_id,
            )
            return mod

        return None