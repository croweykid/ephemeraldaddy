"""Persistent global astrology-mode preferences without Qt widget ownership."""

from __future__ import annotations

from ephemeraldaddy.core.lilith_mode import configure_lilith_mode, normalize_lilith_mode
from ephemeraldaddy.core.sidereal import LAHIRI, ZodiacContext


SETTINGS_KEY_ZODIAC = "astrology/zodiac"
SETTINGS_KEY_SIDEREAL_AYANAMSHA = "astrology/sidereal_ayanamsha"


def load_astrology_context(settings: object) -> ZodiacContext:
    zodiac = str(settings.value(SETTINGS_KEY_ZODIAC, "tropical")).strip().lower()
    if zodiac != "sidereal":
        return ZodiacContext("tropical")
    ayanamsha = str(
        settings.value(SETTINGS_KEY_SIDEREAL_AYANAMSHA, LAHIRI)
    ).strip().lower()
    try:
        return ZodiacContext("sidereal", ayanamsha)
    except ValueError:
        return ZodiacContext("sidereal", LAHIRI)


def save_astrology_context(settings: object, context: ZodiacContext) -> None:
    settings.setValue(SETTINGS_KEY_ZODIAC, context.zodiac)
    if context.zodiac == "sidereal":
        settings.setValue(SETTINGS_KEY_SIDEREAL_AYANAMSHA, context.ayanamsha)


# Independent of the retired, inert two-option ephemeris display preference.
SETTINGS_KEY_LILITH_MODE = "astrology/lilith_mode"


def load_lilith_mode(settings: object) -> str:
    return normalize_lilith_mode(settings.value(SETTINGS_KEY_LILITH_MODE, None))


def save_lilith_mode(settings: object, mode: str) -> str:
    selected = configure_lilith_mode(mode)
    settings.setValue(SETTINGS_KEY_LILITH_MODE, selected)
    return selected
