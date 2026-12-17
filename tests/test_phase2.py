"""
Tests de validation de la Phase 2 — Signal Engine.
Exécuter : pytest tests/test_phase2.py -v
"""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("TELEGRAM_API_ID", "123456")
os.environ.setdefault("TELEGRAM_API_HASH", "abcdef1234567890abcdef1234567890")

from signal_engine.signal_parser import SignalParser
from signal_engine.modification_parser import ModificationParser
from signal_engine.normalizers import (
    normalize_text,
    normalize_symbol,
    compute_signal_hash,
)
from signal_engine.signal_models import Direction, OrderType, ModType


# ---------------------------------------------------------------------------
# Tests de normalisation
# ---------------------------------------------------------------------------

class TestNormalizers:
    def test_normalize_symbol_gold(self):
        assert normalize_symbol("GOLD") == "XAUUSD"
        assert normalize_symbol("GOLDm") == "XAUUSD"
        assert normalize_symbol("GOLD.a") == "XAUUSD"

    def test_normalize_symbol_xauusd(self):
        assert normalize_symbol("XAUUSD") == "XAUUSD"
        assert normalize_symbol("XAUUSDm") == "XAUUSD"
        assert normalize_symbol("XAUUSD.a") == "XAUUSD"

    def test_normalize_numbers(self):
        text = normalize_text("SL : 3642,50")
        assert "3642.50" in text

    def test_hash_deterministic(self):
        h1 = compute_signal_hash(-100, "BUY XAUUSD SL 1 TP 2")
        h2 = compute_signal_hash(-100, "BUY XAUUSD SL 1 TP 2")
        assert h1 == h2

    def test_hash_different_content(self):
        h1 = compute_signal_hash(-100, "signal A")
        h2 = compute_signal_hash(-100, "signal B")
        assert h1 != h2


# ---------------------------------------------------------------------------
# Tests de parsing — FORMAT 1
# ---------------------------------------------------------------------------

class TestFormat1:
    def setup_method(self):
        self.parser = SignalParser(confidence_threshold=0.5)

    def test_format1_sell_basic(self):
        text = """SELL XAUUSD
ZONE : 3649
SL : 3656
TP1 : 3644
TP2 : 3639
TP3 : 3632
TP4 : 3620"""
        sig = self.parser.parse(text, -100, 1)
        assert sig is not None
        assert sig.direction == Direction.SELL
        assert sig.symbol == "XAUUSD"
        assert sig.entry_zone_min == 3649.0
        assert sig.stop_loss == 3656.0
        assert len(sig.take_profits) == 4
        assert sig.take_profits == [3644.0, 3639.0, 3632.0, 3620.0]

    def test_format1_buy(self):
        text = """BUY XAUUSD
ZONE: 2640
SL: 2630
TP1: 2650
TP2: 2660"""
        sig = self.parser.parse(text, -100, 2)
        assert sig is not None
        assert sig.direction == Direction.BUY
        assert sig.stop_loss == 2630.0
        assert len(sig.take_profits) == 2


# ---------------------------------------------------------------------------
# Tests de parsing — FORMAT 2
# ---------------------------------------------------------------------------

class TestFormat2:
    def setup_method(self):
        self.parser = SignalParser(confidence_threshold=0.5)

    def test_format2_at_zone(self):
        text = """XAUUSD BUY NOW @ 3653-3649
SL : 3642.50
TP1 : 3660
TP2 : 3667
TP3 : 3674
TP4 : OPEN"""
        sig = self.parser.parse(text, -100, 3)
        assert sig is not None
        assert sig.direction == Direction.BUY
        assert sig.entry_zone_min == 3649.0
        assert sig.entry_zone_max == 3653.0
        assert sig.stop_loss == 3642.50
        # TP4 = OPEN doit être ignoré
        assert len(sig.take_profits) == 3
        assert sig.take_profits == [3660.0, 3667.0, 3674.0]

    def test_format2_single_price(self):
        text = "XAUUSD SELL @ 2650 SL 2660 TP1 2640"
        sig = self.parser.parse(text, -100, 4)
        assert sig is not None
        assert sig.direction == Direction.SELL
        assert sig.entry_price == 2650.0


# ---------------------------------------------------------------------------
# Tests de parsing — Variantes
# ---------------------------------------------------------------------------

class TestVariants:
    def setup_method(self):
        self.parser = SignalParser(confidence_threshold=0.5)

    def test_gold_symbol(self):
        text = "GOLD BUY NOW @ 2650 SL 2640 TP 2660"
        sig = self.parser.parse(text, -100, 5)
        assert sig is not None
        assert sig.symbol == "XAUUSD"

    def test_goldm_suffix(self):
        text = "XAUUSDm SELL @ 2650 SL 2660 TP 2640"
        sig = self.parser.parse(text, -100, 6)
        assert sig is not None
        assert sig.symbol == "XAUUSD"

    def test_buy_limit(self):
        text = "BUY LIMIT XAUUSD @ 2640 SL 2630 TP 2660"
        sig = self.parser.parse(text, -100, 7)
        assert sig is not None
        assert sig.order_type == OrderType.LIMIT

    def test_sell_stop(self):
        text = "SELL STOP XAUUSD @ 2660 SL 2670 TP 2640"
        sig = self.parser.parse(text, -100, 8)
        assert sig is not None
        assert sig.order_type == OrderType.STOP

    def test_long_short(self):
        text = "LONG XAUUSD @ 2650 SL 2640 TP 2660"
        sig = self.parser.parse(text, -100, 9)
        assert sig is not None
        assert sig.direction == Direction.BUY

    def test_with_emojis(self):
        text = "🟢 XAUUSD @ 2650 🛑 2640 🎯 2660"
        sig = self.parser.parse(text, -100, 10)
        assert sig is not None
        assert sig.direction == Direction.BUY

    def test_decimal_comma(self):
        text = "BUY XAUUSD @ 2650,50 SL 2640,50 TP 2660,50"
        sig = self.parser.parse(text, -100, 11)
        assert sig is not None
        assert sig.entry_price == 2650.50
        assert sig.stop_loss == 2640.50

    def test_reject_invalid_price(self):
        """Prix hors fourchette XAUUSD doit être rejeté."""
        text = "BUY XAUUSD @ 100 SL 90 TP 110"
        sig = self.parser.parse(text, -100, 12)
        assert sig is None

    def test_reject_incoherent_sl(self):
        """SL > entry pour BUY doit être rejeté."""
        text = "BUY XAUUSD @ 2650 SL 2660 TP 2670"
        sig = self.parser.parse(text, -100, 13)
        assert sig is None

    def test_reject_no_sl(self):
        """Signal sans SL doit être rejeté."""
        text = "BUY XAUUSD @ 2650 TP 2660"
        sig = self.parser.parse(text, -100, 14)
        assert sig is None

    def test_reject_non_gold(self):
        """Message sans symbole or doit être rejeté."""
        text = "BUY EURUSD @ 1.1000 SL 1.0950 TP 1.1100"
        sig = self.parser.parse(text, -100, 15)
        assert sig is None


# ---------------------------------------------------------------------------
# Tests de modifications
# ---------------------------------------------------------------------------

class TestModifications:
    def setup_method(self):
        self.parser = ModificationParser()

    def test_sl_to_be(self):
        mod = self.parser.parse("MOVE SL TO BE", -100, 100)
        assert mod is not None
        assert mod.mod_type == ModType.SL_TO_BE

    def test_sl_to_breakeven(self):
        mod = self.parser.parse("SL TO BREAK EVEN", -100, 101)
        assert mod is not None
        assert mod.mod_type == ModType.SL_TO_BE

    def test_sl_to_price(self):
        mod = self.parser.parse("MOVE SL TO 3650", -100, 102)
        assert mod is not None
        assert mod.mod_type == ModType.SL_TO_PRICE
        assert mod.new_value == 3650.0

    def test_trailing_stop(self):
        mod = self.parser.parse("TRAILING STOP", -100, 103)
        assert mod is not None
        assert mod.mod_type == ModType.TRAILING_STOP

    def test_tp_hit(self):
        mod = self.parser.parse("TP1 HIT", -100, 104)
        assert mod is not None
        assert mod.mod_type == ModType.TP_HIT
        assert mod.tp_level == 1

    def test_tp2_hit(self):
        mod = self.parser.parse("TP2 REACHED", -100, 105)
        assert mod is not None
        assert mod.tp_level == 2

    def test_close_partial(self):
        mod = self.parser.parse("CLOSE 50%", -100, 106)
        assert mod is not None
        assert mod.mod_type == ModType.CLOSE_PARTIAL
        assert mod.new_value == 50.0

    def test_close_all(self):
        mod = self.parser.parse("CLOSE ALL", -100, 107)
        assert mod is not None
        assert mod.mod_type == ModType.CLOSE_ALL

    def test_cancel_signal(self):
        mod = self.parser.parse("CANCEL SIGNAL", -100, 108)
        assert mod is not None
        assert mod.mod_type == ModType.CANCEL

    def test_exit_now(self):
        mod = self.parser.parse("EXIT NOW", -100, 109)
        assert mod is not None
        assert mod.mod_type == ModType.EXIT

    def test_no_modification(self):
        mod = self.parser.parse("BUY XAUUSD @ 2650", -100, 110)
        assert mod is None


# ---------------------------------------------------------------------------
# Tests d'intégration SignalDetector
# ---------------------------------------------------------------------------

class TestSignalDetector:
    def setup_method(self):
        from signal_engine.signal_detector import SignalDetector
        self.detector = SignalDetector(confidence_threshold=0.5)

    def test_detect_signal(self):
        text = "SELL XAUUSD ZONE 3649 SL 3656 TP1 3644"
        sig, mod = self.detector.detect(text, -100, 200)
        assert sig is not None
        assert mod is None
        assert sig.direction == Direction.SELL

    def test_detect_modification(self):
        text = "MOVE SL TO BE"
        sig, mod = self.detector.detect(text, -100, 201)
        assert sig is None
        assert mod is not None
        assert mod.mod_type == ModType.SL_TO_BE

    def test_detect_nothing(self):
        text = "Hello world, how are you?"
        sig, mod = self.detector.detect(text, -100, 202)
        assert sig is None
        assert mod is None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])