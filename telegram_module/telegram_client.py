"""
Client Telegram basé sur Telethon.
- Connexion sécurisée avec session persistante.
- Support du code 2FA.
- Reconnexion automatique.
"""
from __future__ import annotations

import asyncio
from typing import Optional

from loguru import logger
from telethon import TelegramClient
from telethon.errors import (
    SessionPasswordNeededError,
    FloodWaitError,
    PhoneCodeInvalidError,
    PhoneNumberInvalidError,
)

from config import settings
from core.logger import sanitize_for_log


class TelegramClientManager:
    """Gère la connexion au compte Telegram personnel."""

    def __init__(self):
        self.client: Optional[TelegramClient] = None
        self._connected = False
        self._lock = asyncio.Lock()

    @property
    def is_connected(self) -> bool:
        return self._connected and self.client is not None and self.client.is_connected()

    async def connect(self) -> bool:
        """Établit la connexion. Retourne True si succès."""
        async with self._lock:
            try:
                if not settings.telegram_api_id or not settings.telegram_api_hash:
                    logger.error(
                        "API Telegram manquante. Renseigner TELEGRAM_API_ID "
                        "et TELEGRAM_API_HASH dans .env"
                    )
                    return False

                session_path = (
                    settings.SESSIONS_DIR
                    if hasattr(settings, "SESSIONS_DIR")
                    else None
                )
                # Telethon accepte un chemin complet de session
                from config import SESSIONS_DIR
                session_file = str(SESSIONS_DIR / settings.telegram_session_name)

                self.client = TelegramClient(
                    session_file,
                    settings.telegram_api_id,
                    settings.telegram_api_hash,
                    device_model="TG2MT5-Copier",
                    app_version="1.0.0",
                    system_version="Windows",
                    lang_code="fr",
                )

                await self.client.connect()

                if not await self.client.is_user_authorized():
                    logger.warning("Session non autorisée — authentification requise")
                    authorized = await self._interactive_authorize()
                    if not authorized:
                        return False

                me = await self.client.get_me()
                safe = sanitize_for_log(
                    {"id": me.id, "username": me.username, "phone": me.phone}
                )
                logger.info("Connecté à Telegram : {}", safe)
                self._connected = True
                return True

            except (PhoneNumberInvalidError, PhoneCodeInvalidError) as e:
                logger.error("Erreur d'authentification Telegram : {}", e)
                return False
            except FloodWaitError as e:
                logger.error(
                    "Telegram impose un délai d'attente de {}s — réessayer plus tard",
                    e.seconds,
                )
                return False
            except Exception as e:
                logger.exception("Erreur de connexion Telegram : {}", e)
                return False

    async def _interactive_authorize(self) -> bool:
        """Gère le flux d'authentification interactive (terminal)."""
        assert self.client is not None
        try:
            phone = input("Numéro de téléphone (format international +33...) : ").strip()
            await self.client.send_code_request(phone)
            code = input("Code reçu par SMS/Telegram : ").strip()
            try:
                await self.client.sign_in(phone=phone, code=code)
                return True
            except SessionPasswordNeededError:
                pwd = input("Mot de passe 2FA : ").strip()
                await self.client.sign_in(password=pwd)
                return True
        except Exception as e:
            logger.exception("Échec de l'autorisation interactive : {}", e)
            return False

    async def disconnect(self) -> None:
        if self.client:
            try:
                await self.client.disconnect()
            except Exception as e:
                logger.warning("Erreur lors de la déconnexion Telegram : {}", e)
            finally:
                self._connected = False
                logger.info("Déconnecté de Telegram")

    async def reconnect(self, max_attempts: int = 5, delay: float = 5.0) -> bool:
        """Tente de se reconnecter avec backoff."""
        for attempt in range(1, max_attempts + 1):
            logger.info("Tentative de reconnexion {}/{}", attempt, max_attempts)
            await self.disconnect()
            if await self.connect():
                return True
            await asyncio.sleep(delay * attempt)
        logger.error("Reconnexion Telegram échouée après {} tentatives", max_attempts)
        return False


# Instance globale (singleton)
telegram_client = TelegramClientManager()