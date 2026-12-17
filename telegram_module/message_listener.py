"""
Écoute asynchrone des messages Telegram.
- Détecte les nouveaux messages, modifications, transferts.
- Délègue le stockage à la base de données.
- Publie les événements vers le signal_engine (Phase 2).
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Callable, Coroutine, Any, List, Optional

from loguru import logger
from telethon import events
from telethon.tl.types import (
    MessageMediaPhoto,
    MessageMediaDocument,
    PeerChannel,
    PeerChat,
)

from config import DATA_DIR
from database.database import Database
from telegram_module.telegram_client import telegram_client


class MessageListener:
    """Écoute les messages des groupes surveillés."""

    def __init__(self, db: Database):
        self.db = db
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._callbacks: List[Callable[[dict], Coroutine[Any, Any, None]]] = []
        self._monitored_chat_ids: set = set()

    def register_callback(
        self, callback: Callable[[dict], Coroutine[Any, Any, None]]
    ) -> None:
        """Enregistre un callback appelé pour chaque message reçu."""
        self._callbacks.append(callback)

    async def refresh_monitored_chats(self) -> None:
        groups = await self.db.get_monitored_groups()
        self._monitored_chat_ids = {g["chat_id"] for g in groups}
        logger.info(
            "Listener : {} groupes surveillés chargés", len(self._monitored_chat_ids)
        )

    async def start(self) -> None:
        if self._running:
            logger.warning("Listener déjà démarré")
            return
        if not telegram_client.is_connected:
            logger.error("Impossible de démarrer le listener : Telegram non connecté")
            return

        await self.refresh_monitored_chats()
        self._running = True

        assert telegram_client.client is not None

        # Nouvelles messages
        @telegram_client.client.on(events.NewMessage)
        async def on_new_message(event):
            await self._handle_message(event, is_edited=False)

        # Messages modifiés
        @telegram_client.client.on(events.MessageEdited)
        async def on_edited_message(event):
            await self._handle_message(event, is_edited=True)

        logger.info("MessageListener démarré")

    async def stop(self) -> None:
        self._running = False
        if telegram_client.client:
            telegram_client.client.remove_event_handler(on_new_message)  # type: ignore
            telegram_client.client.remove_event_handler(on_edited_message)  # type: ignore
        logger.info("MessageListener arrêté")

    async def _handle_message(self, event, is_edited: bool) -> None:
        try:
            chat_id = event.chat_id
            if chat_id not in self._monitored_chat_ids:
                return

            message = event.message
            message_id = message.id
            text = message.message or ""

            # Gestion des images
            has_image = isinstance(message.media, (MessageMediaPhoto, MessageMediaDocument))
            image_path: Optional[str] = None
            if has_image:
                image_path = await self._download_media(message, chat_id, message_id)

            # Gestion des transferts
            is_forwarded = bool(message.forward)
            original_chat_id: Optional[int] = None
            original_message_id: Optional[int] = None
            if is_forwarded and message.forward:
                fwd = message.forward
                if isinstance(fwd.original_id, int):
                    original_message_id = fwd.original_id
                if fwd.from_id:
                    if isinstance(fwd.from_id, (PeerChannel, PeerChat)):
                        original_chat_id = fwd.from_id.channel_id or fwd.from_id.chat_id

            # Enregistrement en base (anti-doublon)
            saved = await self.db.save_message(
                chat_id=chat_id,
                message_id=message_id,
                text=text,
                has_image=has_image,
                image_path=image_path,
                is_forwarded=is_forwarded,
                original_chat_id=original_chat_id,
                original_message_id=original_message_id,
                is_edited=is_edited,
            )

            if not saved:
                logger.debug("Message doublon ignoré : {}/{}", chat_id, message_id)
                return

            payload = {
                "chat_id": chat_id,
                "message_id": message_id,
                "text": text,
                "has_image": has_image,
                "image_path": image_path,
                "is_forwarded": is_forwarded,
                "original_chat_id": original_chat_id,
                "original_message_id": original_message_id,
                "is_edited": is_edited,
                "date": message.date.isoformat() if message.date else None,
            }

            logger.info(
                "Message reçu [{edit}] chat={} msg={} img={} fwd={}",
                "EDIT" if is_edited else "NEW",
                chat_id, message_id, has_image, is_forwarded,
            )

            # Dispatch vers les callbacks (signal_engine en Phase 2)
            for cb in self._callbacks:
                try:
                    await cb(payload)
                except Exception as e:
                    logger.exception("Erreur dans callback listener : {}", e)

        except Exception as e:
            logger.exception("Erreur traitement message : {}", e)

    async def _download_media(self, message, chat_id: int, message_id: int) -> Optional[str]:
        """Télécharge l'image dans data/images/ pour traitement OCR."""
        try:
            target_dir = DATA_DIR / "images"
            target_dir.mkdir(parents=True, exist_ok=True)
            filename = f"{chat_id}_{message_id}.jpg"
            path = target_dir / filename
            await message.download_media(file=str(path))
            if os.path.exists(path):
                return str(path)
        except Exception as e:
            logger.warning("Échec téléchargement média : {}", e)
        return None