"""
SignalDetector — Orchestre parsing + validation + hash.
Fait le pont entre le MessageListener et le SignalManager.
"""
from __future__ import annotations

from typing import Optional

from loguru import logger

from signal_engine.signal_models import ParsedSignal, Modification
from signal_engine.signal_parser import SignalParser
from signal_engine.modification_parser import ModificationParser


class SignalDetector:
    """Détecte signaux et modifications dans un message."""

    def __init__(self, confidence_threshold: float = 0.6):
        self.signal_parser = SignalParser(confidence_threshold)
        self.mod_parser = ModificationParser()

    def detect(
        self,
        text: str,
        chat_id: int,
        message_id: int,
        source_group: str = "",
        group_rules: Optional[dict] = None,
    ) -> tuple[Optional[ParsedSignal], Optional[Modification]]:
        """
        Tente de détecter soit un signal, soit une modification.
        Retourne (signal, None) ou (None, modification) ou (None, None).
        """
        if not text or len(text.strip()) < 5:
            return None, None

        # 1. Tenter une modification d'abord (plus spécifique)
        mod = self.mod_parser.parse(text, chat_id, message_id)
        if mod:
            return None, mod

        # 2. Tenter un signal
        signal = self.signal_parser.parse(
            text, chat_id, message_id, source_group, group_rules
        )
        if signal:
            logger.info(
                "Signal détecté : {} {} @ {} SL={} TPs={} (parser={}, conf={:.2f})",
                signal.direction.value,
                signal.symbol,
                signal.effective_entry(),
                signal.stop_loss,
                len(signal.take_profits),
                signal.parser_name,
                signal.confidence,
            )
            return signal, None

        return None, None