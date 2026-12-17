"""
Gestion des groupes Telegram surveillés.
- Synchronisation avec la base SQLite.
- Résolution des entités (chat_id, titre, username).
- Ajout/suppression depuis le dashboard.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from loguru import logger
from telethon.tl.types import Channel, Chat, User

from database.database import Database
from telegram_module.telegram_client import telegram_client


class GroupManager:
    """Gère la liste des groupes/canaux surveillés."""

    def __init__(self, db: Database):
        self.db = db
        self._cache: Dict[int, dict] = {}

    async def sync_monitored_groups(self) -> List[dict]:
        """
        Synchronise la base avec les groupes réellement rejoints par le compte.
        Retourne la liste des groupes surveillés.
        """
        assert telegram_client.client is not None
        monitored = await self.db.get_monitored_groups()
        result = []
        for g in monitored:
            try:
                entity = await telegram_client.client.get_entity(g["chat_id"])
                title = getattr(entity, "title", None) or getattr(entity, "username", "Inconnu")
                username = getattr(entity, "username", None)
                await self.db.upsert_group(
                    chat_id=g["chat_id"],
                    title=title,
                    username=username,
                    is_monitored=True,
                )
                result.append({
                    "chat_id": g["chat_id"],
                    "title": title,
                    "username": username,
                })
            except Exception as e:
                logger.warning(
                    "Groupe {} introuvable ou inaccessible : {}", g["chat_id"], e
                )
        logger.info("{} groupes surveillés synchronisés", len(result))
        return result

    async def list_all_dialogs(self, limit: int = 200) -> List[dict]:
        """Liste tous les groupes/canaux rejoints (pour sélection dashboard)."""
        assert telegram_client.client is not None
        dialogs = []
        async for dialog in telegram_client.client.iter_dialogs(limit=limit):
            entity = dialog.entity
            if isinstance(entity, (Channel, Chat)):
                dialogs.append({
                    "chat_id": entity.id,
                    "title": getattr(entity, "title", "Sans titre"),
                    "username": getattr(entity, "username", None),
                    "is_group": isinstance(entity, Chat),
                    "is_channel": isinstance(entity, Channel),
                    "members_count": getattr(entity, "participants_count", None),
                })
        return dialogs

    async def add_group(self, chat_id: int) -> bool:
        """Active la surveillance d'un groupe."""
        assert telegram_client.client is not None
        try:
            entity = await telegram_client.client.get_entity(chat_id)
            title = getattr(entity, "title", "Sans titre")
            username = getattr(entity, "username", None)
            await self.db.upsert_group(
                chat_id=chat_id,
                title=title,
                username=username,
                is_monitored=True,
            )
            logger.info("Groupe ajouté à la surveillance : {} ({})", title, chat_id)
            return True
        except Exception as e:
            logger.error("Impossible d'ajouter le groupe {} : {}", chat_id, e)
            return False

    async def remove_group(self, chat_id: int) -> bool:
        """Désactive la surveillance d'un groupe."""
        try:
            await self.db.set_group_monitored(chat_id, False)
            logger.info("Groupe retiré de la surveillance : {}", chat_id)
            return True
        except Exception as e:
            logger.error("Impossible de retirer le groupe {} : {}", chat_id, e)
            return False

    async def get_entities(self) -> List:
        """Retourne les entités Telethon des groupes surveillés (pour l'écoute)."""
        assert telegram_client.client is not None
        groups = await self.db.get_monitored_groups()
        entities = []
        for g in groups:
            try:
                entity = await telegram_client.client.get_entity(g["chat_id"])
                entities.append(entity)
            except Exception as e:
                logger.warning("Entité {} introuvable : {}", g["chat_id"], e)
        return entities