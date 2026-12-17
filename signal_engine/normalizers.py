"""
Normalisation du texte Telegram avant parsing.
- Suppression des emojis (avec extraction de sens)
- Normalisation des espaces et ponctuations
- Standardisation des symboles (GOLD → XAUUSD)
- Gestion des séparateurs décimaux
"""
from __future__ import annotations

import re
import unicodedata
from typing import Tuple


# Mapping emojis → sémantique trading
EMOJI_SEMANTICS = {
    "🟢": "BUY",
    "🟩": "BUY",
    "✅": "BUY",
    "🔴": "SELL",
    "🟥": "SELL",
    "❌": "SELL",
    "⬆️": "BUY",
    "⬆": "BUY",
    "📈": "BUY",
    "⬇️": "SELL",
    "⬇": "SELL",
    "📉": "SELL",
    "💚": "BUY",
    "❤️": "SELL",
    "🎯": "TP",
    "🛑": "SL",
    "⛔": "SL",
}


def remove_accents(text: str) -> str:
    """Supprime les accents (é→e, à→a, etc.)."""
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def extract_emoji_meaning(text: str) -> Tuple[str, str]:
    """
    Extrait la sémantique des emojis et retourne (texte_modifié, hint).
    hint peut être 'BUY', 'SELL', '' ou une combinaison.
    """
    hints = []
    cleaned = []
    for char in text:
        if char in EMOJI_SEMANTICS:
            hints.append(EMOJI_SEMANTICS[char])
        elif unicodedata.category(char).startswith("So"):  # Symbole autre
            pass  # Ignorer les autres emojis
        else:
            cleaned.append(char)
    hint = ",".join(sorted(set(hints)))
    return "".join(cleaned), hint


def normalize_symbol(text: str) -> str:
    """
    Normalise les variantes de symboles :
    GOLD, GOLD., GOLDm, XAUUSD.a, XAUUSDm → XAUUSD
    """
    t = text.upper().strip()
    # Ordre important : les plus spécifiques d'abord
    patterns = [
        (r"\bXAUUSD[_\.]?[AMC]?\b", "XAUUSD"),
        (r"\bGOLD[_\.]?[AMC]?\b", "XAUUSD"),
    ]
    for pat, repl in patterns:
        t = re.sub(pat, repl, t)
    return t


def normalize_numbers(text: str) -> str:
    """
    Normalise les nombres :
    - Remplace les virgules décimales par des points (3649,50 → 3649.50)
    - Supprime les espaces dans les nombres (3 649 → 3649)
    - Gère les formats "3649.5" et "3649,5"
    """
    # Remplacer virgule décimale (mais pas les séparateurs de liste)
    # Heuristique : virgule suivie de 1-2 chiffres puis espace/fin → décimale
    text = re.sub(r",(\d{1,2})(?=\s|$|[^0-9])", r".\1", text)
    # Supprimer espaces dans les nombres
    text = re.sub(r"(\d)\s+(\d)", r"\1\2", text)
    return text


def normalize_whitespace(text: str) -> str:
    """Normalise les espaces : un seul espace, pas d'espaces multiples."""
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def normalize_text(text: str) -> str:
    """Pipeline complet de normalisation."""
    if not text:
        return ""
    # 1. Extraire le sens des emojis
    text, _ = extract_emoji_meaning(text)
    # 2. Supprimer accents
    text = remove_accents(text)
    # 3. Normaliser symboles
    text = normalize_symbol(text)
    # 4. Normaliser nombres
    text = normalize_numbers(text)
    # 5. Normaliser espaces
    text = normalize_whitespace(text)
    return text


def compute_signal_hash(chat_id: int, normalized_text: str) -> str:
    """
    Hash SHA256 du signal pour anti-doublon.
    Basé sur le chat_id + texte normalisé.
    Deux messages identiques dans le même groupe → même hash.
    """
    import hashlib
    content = f"{chat_id}|{normalized_text}"
    return hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]