"""
Point d'entrée principal — Phase 1 : Connexion Telegram + surveillance.
Les phases suivantes seront branchées ici au fur et à mesure.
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


class TelegramMT5Copier:
    """Orchestrateur principal de l'application."""

    def __init__(self):
        self.db: Optional[Database] = None
        self.group_manager: Optional[GroupManager] = None
        self.listener: Optional[MessageListener] = None
        self._shutdown_event = asyncio.Event()

    async def start(self) -> None:
        logger.info("=" * 60)
        logger.info("TELEGRAM TO MT5 COPIER PRO — Démarrage")
        logger.info("Mode simulation : {}", settings.mode_simulation)
        logger.info("Mode démo      : {}", settings.mode_demo)
        logger.info("Symbole        : {}", settings.symbol)
        logger.info("Lot fixe       : {}", settings.fixed_lot)
        logger.info("=" * 60)

        # 1. Base de données
        self.db = Database()
        await self.db.connect()
        logger.info("Base de données connectée : {}", settings.db_path)

        # 2. Connexion Telegram
        if not await telegram_client.connect():
            logger.error("Connexion Telegram impossible — arrêt")
            await self.stop()
            return

        # 3. Gestionnaire de groupes
        self.group_manager = GroupManager(self.db)
        monitored = await self.group_manager.sync_monitored_groups()
        if not monitored:
            logger.warning(
                "Aucun groupe surveillé. Utilisez le dashboard (Phase 7) "
                "ou ajoutez des groupes manuellement via GroupManager.add_group(chat_id)"
            )

        # 4. Listener
        self.listener = MessageListener(self.db)
        self.listener.register_callback(self._on_message)
        await self.listener.start()

        logger.info("✅ Phase 1 opérationnelle — écoute active")
        logger.info("Appuyer sur Ctrl+C pour arrêter proprement")

        # 5. Boucle principale
        try:
            await self._shutdown_event.wait()
        except asyncio.CancelledError:
            pass
        finally:
            await self.stop()

    async def _on_message(self, payload: dict) -> None:
        """
        Point d'entrée pour le signal_engine (Phase 2).
        Pour l'instant, on logue simplement.
        """
        logger.debug("→ Signal engine recevra : chat={} msg={}",
                     payload["chat_id"], payload["message_id"])

    async def stop(self) -> None:
        logger.info("Arrêt en cours...")
        if self.listener:
            await self.listener.stop()
        await telegram_client.disconnect()
        if self.db:
            await self.db.close()
        logger.info("Arrêt terminé. Au revoir.")

    def request_shutdown(self) -> None:
        self._shutdown_event.set()


async def main_async() -> None:
    setup_logger(level="INFO")
    app = TelegramMT5Copier()

    loop = asyncio.get_running_loop()

    # Gestion propre de Ctrl+C / SIGTERM
    for sig in (os_signal.SIGINT, os_signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, app.request_shutdown)
        except NotImplementedError:
            # Windows ne supporte pas add_signal_handler
            pass

    try:
        await app.start()
    except KeyboardInterrupt:
        logger.info("Interruption clavier détectée")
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