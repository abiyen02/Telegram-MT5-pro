"""
Point d'entrée principal — Phase 2 : Signal Engine branché.
"""
from __future__ import annotations

import asyncio
import signal as os_signal
import sys
from typing import Optional

from loguru import logger

from config import settings
from core.logger import setup_logger
from database.database import Database
from telegram_module.telegram_client import telegram_client
from telegram_module.group_manager import GroupManager
from telegram_module.message_listener import MessageListener
from signal_engine.signal_manager import SignalManager
from signal_engine.signal_models import ParsedSignal, Modification


class TelegramMT5Copier:
    """Orchestrateur principal de l'application."""

    def __init__(self):
        self.db: Optional[Database] = None
        self.group_manager: Optional[GroupManager] = None
        self.listener: Optional[MessageListener] = None
        self.signal_manager: Optional[SignalManager] = None
        self._shutdown_event = asyncio.Event()

    async def start(self) -> None:
        logger.info("=" * 60)
        logger.info("TELEGRAM TO MT5 COPIER PRO — Démarrage (Phase 2)")
        logger.info("Mode simulation : {}", settings.mode_simulation)
        logger.info("Symbole         : {}", settings.symbol)
        logger.info("=" * 60)

        # 1. Base de données
        self.db = Database()
        await self.db.connect()

        # 2. Connexion Telegram
        if not await telegram_client.connect():
            logger.error("Connexion Telegram impossible — arrêt")
            await self.stop()
            return

        # 3. Gestionnaire de groupes
        self.group_manager = GroupManager(self.db)
        await self.group_manager.sync_monitored_groups()

        # 4. Signal Manager
        self.signal_manager = SignalManager(self.db, confidence_threshold=0.6)
        self.signal_manager.on_signal(self._on_signal_detected)
        self.signal_manager.on_modification(self._on_modification_detected)

        # 5. Listener branché sur SignalManager
        self.listener = MessageListener(self.db)
        self.listener.register_callback(self.signal_manager.handle_message)
        await self.listener.start()

        logger.info("✅ Phase 2 opérationnelle — détection de signaux active")
        logger.info("Appuyer sur Ctrl+C pour arrêter proprement")

        try:
            await self._shutdown_event.wait()
        except asyncio.CancelledError:
            pass
        finally:
            await self.stop()

    async def _on_signal_detected(self, signal: ParsedSignal) -> None:
        """Callback quand un signal est détecté. Phase 4 branchera MT5 ici."""
        logger.info(
            "🎯 SIGNAL → {} {} @ {} SL={} TPs={} [{}]",
            signal.direction.value,
            signal.symbol,
            signal.effective_entry(),
            signal.stop_loss,
            signal.take_profits,
            signal.parser_name,
        )
        # TODO Phase 4 : exécution MT5

    async def _on_modification_detected(self, mod: Modification, signal_id: int) -> None:
        """Callback quand une modification est détectée. Phase 5 branchera MT5 ici."""
        logger.info(
            "🔧 MODIFICATION → type={} value={} signal_id={}",
            mod.mod_type.value, mod.new_value, signal_id,
        )
        # TODO Phase 5 : application sur MT5

    async def stop(self) -> None:
        logger.info("Arrêt en cours...")
        if self.listener:
            await self.listener.stop()
        await telegram_client.disconnect()
        if self.db:
            await self.db.close()
        logger.info("Arrêt terminé.")

    def request_shutdown(self) -> None:
        self._shutdown_event.set()


async def main_async() -> None:
    setup_logger(level="INFO")
    app = TelegramMT5Copier()

    loop = asyncio.get_running_loop()
    for sig in (os_signal.SIGINT, os_signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, app.request_shutdown)
        except NotImplementedError:
            pass

    try:
        await app.start()
    except KeyboardInterrupt:
        logger.info("Interruption clavier")
        await app.stop()
    except Exception as e:
        logger.exception("Erreur fatale : {}", e)
        sys.exit(1)


def main() -> None:
    try:
        asyncio.run(main_async())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()