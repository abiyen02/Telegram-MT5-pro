"""
SignalManager — Couche d'orchestration.
- Anti-doublons via hash
- Association signal ↔ groupe
- Historique
- Dispatch vers MT5 (Phase 4)
"""
from __future__ import annotations

from typing import Callable, Coroutine, Any, List, Optional

from loguru import logger

from database.database import Database
from signal_engine.signal_detector import SignalDetector
from signal_engine.signal_models import ParsedSignal, Modification


class SignalManager:
    """Gère le cycle de vie complet des signaux."""

    def __init__(self, db: Database, confidence_threshold: float = 0.6):
        self.db = db
        self.detector = SignalDetector(confidence_threshold)
        self._on_signal_callbacks: List[Callable[[ParsedSignal], Coroutine[Any, Any, None]]] = []
        self._on_mod_callbacks: List[Callable[[Modification, int], Coroutine[Any, Any, None]]] = []

    def on_signal(self, callback: Callable[[ParsedSignal], Coroutine[Any, Any, None]]) -> None:
        """Enregistre un callback appelé quand un signal valide est détecté."""
        self._on_signal_callbacks.append(callback)

    def on_modification(
        self, callback: Callable[[Modification, int], Coroutine[Any, Any, None]]
    ) -> None:
        """Enregistre un callback appelé quand une modification est détectée.
        Le second argument est le signal_id associé."""
        self._on_mod_callbacks.append(callback)

    async def handle_message(self, payload: dict) -> None:
        """
        Point d'entrée appelé par MessageListener pour chaque message.
        """
        text = payload.get("text", "")
        chat_id = payload.get("chat_id", 0)
        message_id = payload.get("message_id", 0)
        source_group = payload.get("source_group", "")

        # Récupérer les règles spécifiques du groupe
        group_rules = await self._get_group_rules(chat_id)

        signal, mod = self.detector.detect(
            text, chat_id, message_id, source_group, group_rules
        )

        if signal:
            await self._handle_signal(signal)
        elif mod:
            await self._handle_modification(mod)
        else:
            logger.debug("Message ignoré (ni signal ni modification) : {}/{}", chat_id, message_id)

    async def _handle_signal(self, signal: ParsedSignal) -> None:
        """Traite un signal détecté."""
        # Anti-doublon : vérifier le hash
        if await self.db.signal_exists(signal.signal_hash):
            logger.info("Signal doublon ignoré : hash={}", signal.signal_hash)
            return

        # Insérer en base
        try:
            signal_id = await self.db.insert_signal(signal.to_dict())
            logger.info("Signal enregistré : id={} hash={}", signal_id, signal.signal_hash)
        except Exception as e:
            logger.exception("Erreur insertion signal : {}", e)
            return

        # Dispatch vers callbacks (MT5 en Phase 4)
        for cb in self._on_signal_callbacks:
            try:
                await cb(signal)
            except Exception as e:
                logger.exception("Erreur callback signal : {}", e)

    async def _handle_modification(self, mod: Modification) -> None:
        """Traite une modification détectée."""
        # Trouver le signal associé (même chat_id, message antérieur)
        signal_id = await self._find_signal_for_modification(mod)
        if signal_id is None:
            logger.warning(
                "Modification orpheline : aucun signal trouvé pour chat={} msg={}",
                mod.chat_id, mod.message_id,
            )
            return

        # Enregistrer en base
        try:
            await self.db.insert_modification(mod.to_dict(signal_id))
            logger.info(
                "Modification enregistrée : signal_id={} type={}",
                signal_id, mod.mod_type.value,
            )
        except Exception as e:
            logger.exception("Erreur insertion modification : {}", e)
            return

        # Dispatch
        for cb in self._on_mod_callbacks:
            try:
                await cb(mod, signal_id)
            except Exception as e:
                logger.exception("Erreur callback modification : {}", e)

    async def _find_signal_for_modification(self, mod: Modification) -> Optional[int]:
        """
        Trouve le signal le plus récent dans le même groupe.
        Heuristique simple pour la Phase 2 — sera affinée en Phase 5.
        """
        assert self.db._conn is not None
        cursor = await self.db._conn.execute(
            """
            SELECT id FROM signals
            WHERE chat_id = ? AND status IN ('PARSED', 'EXECUTED')
            ORDER BY detected_at DESC
            LIMIT 1
            """,
            (mod.chat_id,),
        )
        row = await cursor.fetchone()
        return row[0] if row else None

    async def _get_group_rules(self, chat_id: int) -> Optional[dict]:
        """Récupère les règles spécifiques du groupe."""
        assert self.db._conn is not None
        cursor = await self.db._conn.execute(
            "SELECT custom_rules FROM telegram_groups WHERE chat_id = ?",
            (chat_id,),
        )
        row = await cursor.fetchone()
        if row and row[0]:
            import json
            try:
                return json.loads(row[0])
            except Exception:
                return None
        return None