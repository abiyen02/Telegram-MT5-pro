"""
Pipeline de parsing multi-format.
Chaque stratégie tente d'extraire un signal avec un score de confiance.
Le meilleur candidat est retenu.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional, Tuple

from loguru import logger

from signal_engine.signal_models import (
    Direction,
    OrderType,
    ParsedSignal,
)
from signal_engine.normalizers import (
    compute_signal_hash,
    extract_emoji_meaning,
    normalize_numbers,
    normalize_symbol,
    normalize_text,
)


# ---------------------------------------------------------------------------
# Patterns réutilisables
# ---------------------------------------------------------------------------

# Directions
RE_DIRECTION = re.compile(
    r"\b(BUY|SELL|LONG|SHORT)\b",
    re.IGNORECASE,
)

# Symboles
RE_SYMBOL = re.compile(
    r"\b(XAUUSD[_\.]?[AMC]?|GOLD[_\.]?[AMC]?)\b",
    re.IGNORECASE,
)

# Prix unique (ex: @ 3653, 3653.50, 3653,50)
RE_PRICE = re.compile(
    r"(?:@|ENTRY|PRICE|ENTR[ÉE]|IN\s*AT|AT)?\s*[:=]?\s*(\d{3,5}(?:[.,]\d{1,2})?)",
    re.IGNORECASE,
)

# Zone d'entrée (ex: 3653-3649, 3653/3649, 3649-3653)
RE_ZONE = re.compile(
    r"(?:ZONE|ENTRY|AREA|FROM|ENTR[ÉE])?\s*[:=]?\s*(\d{3,5}(?:[.,]\d{1,2})?)\s*[-/àto]+\s*(\d{3,5}(?:[.,]\d{1,2})?)",
    re.IGNORECASE,
)

# Stop Loss
RE_SL = re.compile(
    r"(?:SL|STOP\s*LOSS|STOP|🛑|⛔)\s*[:=]?\s*(\d{3,5}(?:[.,]\d{1,2})?)",
    re.IGNORECASE,
)

# Take Profits (1 à 4)
RE_TP = re.compile(
    r"(?:TP|TARGET|TAKE\s*PROFIT|OBJECTIF|🎯)\s*(\d)?\s*[:=]?\s*(\d{3,5}(?:[.,]\d{1,2})?|OPEN)",
    re.IGNORECASE,
)

# Type d'ordre
RE_LIMIT = re.compile(r"\b(BUY|SELL)\s+LIMIT\b", re.IGNORECASE)
RE_STOP = re.compile(r"\b(BUY|SELL)\s+STOP\b", re.IGNORECASE)
RE_NOW = re.compile(r"\b(BUY|SELL)\s+(?:NOW|AT\s+MARKET)\b", re.IGNORECASE)


@dataclass
class ParseCandidate:
    """Candidat produit par un parser."""
    signal: Optional[ParsedSignal]
    confidence: float
    parser_name: str


class SignalParser:
    """Pipeline de parsing multi-format."""

    def __init__(self, confidence_threshold: float = 0.6):
        self.confidence_threshold = confidence_threshold

    def parse(
        self,
        text: str,
        chat_id: int,
        message_id: int,
        source_group: str = "",
        group_rules: Optional[dict] = None,
    ) -> Optional[ParsedSignal]:
        """
        Tente d'extraire un signal du texte.
        Retourne le meilleur candidat si confiance >= seuil.
        """
        if not text or len(text.strip()) < 10:
            return None

        normalized = normalize_text(text)
        _, emoji_hint = extract_emoji_meaning(text)

        candidates: List[ParseCandidate] = []

        # Pipeline de parsers — ordre d'importance
        strategies = [
            self._parse_format_entry_zone,     # FORMAT 1 : ZONE + SL + TP
            self._parse_format_at_price,       # FORMAT 2 : @ price-range
            self._parse_format_simple,         # Simple : BUY XAUUSD SL TP
            self._parse_format_limit_stop,     # BUY LIMIT / SELL STOP
            self._parse_format_emoji_driven,   # Basé sur emojis
        ]

        for strategy in strategies:
            try:
                candidate = strategy(normalized, emoji_hint)
                if candidate and candidate.confidence > 0:
                    candidates.append(candidate)
            except Exception as e:
                logger.debug("Parser {} a échoué : {}", strategy.__name__, e)

        if not candidates:
            return None

        # Meilleur candidat
        best = max(candidates, key=lambda c: c.confidence)

        if best.confidence < self.confidence_threshold:
            logger.debug(
                "Meilleur score {:.2f} < seuil {:.2f} — rejet",
                best.confidence, self.confidence_threshold,
            )
            return None

        # Enrichissement final
        signal = best.signal
        assert signal is not None
        signal.confidence = best.confidence
        signal.parser_name = best.parser_name
        signal.raw_text = text
        signal.chat_id = chat_id
        signal.message_id = message_id
        signal.source_group = source_group
        signal.detected_at = datetime.utcnow().isoformat()
        signal.signal_hash = compute_signal_hash(chat_id, normalized)

        # Détermination du type d'ordre
        signal.order_type = self._infer_order_type(text, signal)

        # Validation finale
        if not self._validate(signal):
            logger.debug("Signal invalidé après validation : {}", signal)
            return None

        return signal

    # ------------------------------------------------------------------
    # Stratégies de parsing
    # ------------------------------------------------------------------

    def _parse_format_entry_zone(
        self, text: str, emoji_hint: str
    ) -> Optional[ParseCandidate]:
        """FORMAT 1 : SELL XAUUSD / ZONE : 3649 / SL : 3656 / TP1 : 3644 ..."""
        direction = self._extract_direction(text, emoji_hint)
        if not direction:
            return ParseCandidate(None, 0.0, "format_entry_zone")

        symbol = self._extract_symbol(text)
        if not symbol:
            return ParseCandidate(None, 0.0, "format_entry_zone")

        zone = self._extract_zone(text)
        sl = self._extract_sl(text)
        tps = self._extract_tps(text)

        if not zone and not sl:
            return ParseCandidate(None, 0.0, "format_entry_zone")

        # Score : direction + symbol + (zone ou SL) + TPs
        score = 0.4  # direction + symbol
        if zone:
            score += 0.2
        if sl:
            score += 0.2
        if tps:
            score += 0.1 * min(len(tps), 2)

        signal = ParsedSignal(
            direction=direction,
            symbol=symbol,
            entry_zone_min=zone[0] if zone else None,
            entry_zone_max=zone[1] if zone else None,
            stop_loss=sl,
            take_profits=tps,
        )
        return ParseCandidate(signal, min(score, 1.0), "format_entry_zone")

    def _parse_format_at_price(
        self, text: str, emoji_hint: str
    ) -> Optional[ParseCandidate]:
        """FORMAT 2 : XAUUSD BUY NOW @ 3653-3649 / SL : 3642.50 / TP1 : 3660 ..."""
        direction = self._extract_direction(text, emoji_hint)
        if not direction:
            return ParseCandidate(None, 0.0, "format_at_price")

        symbol = self._extract_symbol(text)
        if not symbol:
            return ParseCandidate(None, 0.0, "format_at_price")

        # Chercher @ price-range
        at_match = re.search(
            r"@\s*(\d{3,5}(?:[.,]\d{1,2})?)\s*[-/àto]+\s*(\d{3,5}(?:[.,]\d{1,2})?)",
            text, re.IGNORECASE,
        )
        zone = None
        entry_price = None
        if at_match:
            p1 = float(at_match.group(1).replace(",", "."))
            p2 = float(at_match.group(2).replace(",", "."))
            zone = (min(p1, p2), max(p1, p2))
        else:
            # Prix unique après @
            at_single = re.search(r"@\s*(\d{3,5}(?:[.,]\d{1,2})?)", text)
            if at_single:
                entry_price = float(at_single.group(1).replace(",", "."))

        sl = self._extract_sl(text)
        tps = self._extract_tps(text)

        if not (zone or entry_price) or not sl:
            return ParseCandidate(None, 0.0, "format_at_price")

        score = 0.5  # direction + symbol + @
        if zone or entry_price:
            score += 0.2
        if sl:
            score += 0.2
        if tps:
            score += 0.1 * min(len(tps), 2)

        signal = ParsedSignal(
            direction=direction,
            symbol=symbol,
            entry_price=entry_price,
            entry_zone_min=zone[0] if zone else None,
            entry_zone_max=zone[1] if zone else None,
            stop_loss=sl,
            take_profits=tps,
        )
        return ParseCandidate(signal, min(score, 1.0), "format_at_price")

    def _parse_format_simple(
        self, text: str, emoji_hint: str
    ) -> Optional[ParseCandidate]:
        """Format simple : BUY XAUUSD @ 2650 SL 2640 TP 2660"""
        direction = self._extract_direction(text, emoji_hint)
        if not direction:
            return ParseCandidate(None, 0.0, "format_simple")

        symbol = self._extract_symbol(text)
        if not symbol:
            return ParseCandidate(None, 0.0, "format_simple")

        # Prix d'entrée : premier nombre après le symbole
        sym_match = re.search(re.escape(symbol), text, re.IGNORECASE)
        entry_price = None
        if sym_match:
            after = text[sym_match.end():]
            price_match = re.search(r"(?:@|:|=)?\s*(\d{3,5}(?:[.,]\d{1,2})?)", after)
            if price_match:
                entry_price = float(price_match.group(1).replace(",", "."))

        sl = self._extract_sl(text)
        tps = self._extract_tps(text)

        if not entry_price or not sl:
            return ParseCandidate(None, 0.0, "format_simple")

        score = 0.5
        if tps:
            score += 0.1 * min(len(tps), 2)

        signal = ParsedSignal(
            direction=direction,
            symbol=symbol,
            entry_price=entry_price,
            stop_loss=sl,
            take_profits=tps,
        )
        return ParseCandidate(signal, min(score, 1.0), "format_simple")

    def _parse_format_limit_stop(
        self, text: str, emoji_hint: str
    ) -> Optional[ParseCandidate]:
        """BUY LIMIT / SELL STOP avec prix."""
        direction = self._extract_direction(text, emoji_hint)
        if not direction:
            return ParseCandidate(None, 0.0, "format_limit_stop")

        symbol = self._extract_symbol(text)
        if not symbol:
            return ParseCandidate(None, 0.0, "format_limit_stop")

        # Chercher prix après LIMIT/STOP
        ls_match = re.search(
            r"\b(BUY|SELL)\s+(LIMIT|STOP)\b\s*[:=]?\s*(\d{3,5}(?:[.,]\d{1,2})?)?",
            text, re.IGNORECASE,
        )
        if not ls_match:
            return ParseCandidate(None, 0.0, "format_limit_stop")

        entry_price = None
        if ls_match.group(3):
            entry_price = float(ls_match.group(3).replace(",", "."))

        sl = self._extract_sl(text)
        tps = self._extract_tps(text)

        if not entry_price or not sl:
            return ParseCandidate(None, 0.0, "format_limit_stop")

        score = 0.7  # Format explicite = haute confiance
        if tps:
            score += 0.1 * min(len(tps), 2)

        signal = ParsedSignal(
            direction=direction,
            symbol=symbol,
            entry_price=entry_price,
            stop_loss=sl,
            take_profits=tps,
        )
        return ParseCandidate(signal, min(score, 1.0), "format_limit_stop")

    def _parse_format_emoji_driven(
        self, text: str, emoji_hint: str
    ) -> Optional[ParseCandidate]:
        """Signaux basés sur emojis (🟢 BUY, 🔴 SELL)."""
        if "BUY" not in emoji_hint and "SELL" not in emoji_hint:
            return ParseCandidate(None, 0.0, "format_emoji_driven")

        direction = (
            Direction.BUY if "BUY" in emoji_hint else Direction.SELL
        )
        symbol = self._extract_symbol(text)
        if not symbol:
            return ParseCandidate(None, 0.0, "format_emoji_driven")

        sl = self._extract_sl(text)
        tps = self._extract_tps(text)
        entry_price = None

        # Chercher prix principal
        price_match = re.search(r"(\d{3,5}(?:[.,]\d{1,2})?)", text)
        if price_match:
            entry_price = float(price_match.group(1).replace(",", "."))

        if not sl:
            return ParseCandidate(None, 0.0, "format_emoji_driven")

        score = 0.5
        if tps:
            score += 0.1 * min(len(tps), 2)

        signal = ParsedSignal(
            direction=direction,
            symbol=symbol,
            entry_price=entry_price,
            stop_loss=sl,
            take_profits=tps,
        )
        return ParseCandidate(signal, min(score, 1.0), "format_emoji_driven")

    # ------------------------------------------------------------------
    # Extracteurs
    # ------------------------------------------------------------------

    def _extract_direction(
        self, text: str, emoji_hint: str
    ) -> Optional[Direction]:
        """Extrait la direction BUY/SELL."""
        m = RE_DIRECTION.search(text)
        if m:
            word = m.group(1).upper()
            if word in ("BUY", "LONG"):
                return Direction.BUY
            if word in ("SELL", "SHORT"):
                return Direction.SELL
        # Fallback emoji
        if "BUY" in emoji_hint:
            return Direction.BUY
        if "SELL" in emoji_hint:
            return Direction.SELL
        return None

    def _extract_symbol(self, text: str) -> Optional[str]:
        """Extrait et normalise le symbole."""
        m = RE_SYMBOL.search(text)
        if m:
            return normalize_symbol(m.group(1))
        return None

    def _extract_zone(self, text: str) -> Optional[Tuple[float, float]]:
        """Extrait une zone d'entrée (min, max)."""
        m = RE_ZONE.search(text)
        if m:
            p1 = float(m.group(1).replace(",", "."))
            p2 = float(m.group(2).replace(",", "."))
            return (min(p1, p2), max(p1, p2))
        return None

    def _extract_sl(self, text: str) -> Optional[float]:
        """Extrait le Stop Loss."""
        m = RE_SL.search(text)
        if m:
            return float(m.group(1).replace(",", "."))
        return None

    def _extract_tps(self, text: str) -> List[float]:
        """Extrait les Take Profits (1 à 4)."""
        tps = {}
        for m in RE_TP.finditer(text):
            level_str = m.group(1)
            value_str = m.group(2)
            if value_str.upper() == "OPEN":
                continue  # TP "OPEN" ignoré
            try:
                value = float(value_str.replace(",", "."))
            except ValueError:
                continue
            level = int(level_str) if level_str else (len(tps) + 1)
            if 1 <= level <= 4:
                tps[level] = value
        # Retourner dans l'ordre
        return [tps[k] for k in sorted(tps.keys())]

    def _infer_order_type(self, text: str, signal: ParsedSignal) -> OrderType:
        """Déduit le type d'ordre (MARKET/LIMIT/STOP)."""
        text_upper = text.upper()
        if RE_LIMIT.search(text):
            return OrderType.LIMIT
        if RE_STOP.search(text):
            return OrderType.STOP
        if RE_NOW.search(text):
            return OrderType.MARKET
        # Heuristique : si pas de prix d'entrée → MARKET
        if signal.entry_price is None and signal.entry_zone_min is None:
            return OrderType.MARKET
        return OrderType.LIMIT  # Par défaut si prix spécifié

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    def _validate(self, signal: ParsedSignal) -> bool:
        """Validation de cohérence du signal."""
        entry = signal.effective_entry()
        if entry is None:
            logger.debug("Validation échouée : pas de prix d'entrée")
            return False

        # Fourchette XAUUSD raisonnable (500 - 10000)
        if not (500 <= entry <= 10000):
            logger.debug("Validation échouée : prix hors fourchette {}", entry)
            return False

        if signal.stop_loss is not None:
            if not (500 <= signal.stop_loss <= 10000):
                logger.debug("Validation échouée : SL hors fourchette")
                return False
            # Cohérence direction/SL
            if signal.direction == Direction.BUY and signal.stop_loss >= entry:
                logger.debug("Validation échouée : SL >= entry pour BUY")
                return False
            if signal.direction == Direction.SELL and signal.stop_loss <= entry:
                logger.debug("Validation échouée : SL <= entry pour SELL")
                return False
            # Distance minimale SL (0.5 USD)
            if abs(entry - signal.stop_loss) < 0.5:
                logger.debug("Validation échouée : SL trop proche de l'entrée")
                return False

        # Cohérence TPs
        for tp in signal.take_profits:
            if not (500 <= tp <= 10000):
                logger.debug("Validation échouée : TP hors fourchette {}", tp)
                return False
            if signal.direction == Direction.BUY and tp <= entry:
                logger.debug("Validation échouée : TP <= entry pour BUY")
                return False
            if signal.direction == Direction.SELL and tp >= entry:
                logger.debug("Validation échouée : TP >= entry pour SELL")
                return False

        return True