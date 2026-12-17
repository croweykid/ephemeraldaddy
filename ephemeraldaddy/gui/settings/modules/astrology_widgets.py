"""Qt controls for Settings > Astrology mode selection."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import QButtonGroup, QLabel, QRadioButton, QVBoxLayout

from ephemeraldaddy.core.lilith_mode import LILITH_MODES
from ephemeraldaddy.core.ephemeris import lilith_body_available
from ephemeraldaddy.core.sidereal import ZodiacContext


def add_astrology_mode_controls(
    layout: QVBoxLayout,
    *,
    dialog: object,
    context: ZodiacContext,
    on_changed: Callable[[ZodiacContext], None],
) -> dict[str, QRadioButton]:
    layout.addWidget(QLabel("Default astrology mode:"))
    tropical = QRadioButton("Tropical")
    sidereal = QRadioButton("Sidereal (Lahiri)")
    group = QButtonGroup(dialog)
    group.setExclusive(True)
    group.addButton(tropical)
    group.addButton(sidereal)
    tropical.setChecked(context.zodiac == "tropical")
    sidereal.setChecked(context.zodiac == "sidereal")
    tropical.toggled.connect(
        lambda checked: checked and on_changed(ZodiacContext("tropical"))
    )
    sidereal.toggled.connect(
        lambda checked: checked and on_changed(ZodiacContext("sidereal", "lahiri"))
    )
    layout.addWidget(tropical)
    layout.addWidget(sidereal)
    layout.addWidget(QLabel("Sidereal calculations currently use the Lahiri ayanamsha."))
    return {"tropical": tropical, "sidereal": sidereal}


def add_lilith_mode_controls(
    layout: QVBoxLayout, *, dialog: object, selected: str,
    on_changed: Callable[[str], None],
) -> dict[str, QRadioButton]:
    """One selection for aggregate scoring; never changes the zodiac."""
    layout.addWidget(QLabel("Lilith used for aggregate astrology calculations:"))
    layout.addWidget(QLabel("All three positions are preserved; explicit body criteria are unchanged."))
    group = QButtonGroup(dialog)
    group.setExclusive(True)
    controls = {}
    for mode in LILITH_MODES:
        button = QRadioButton(mode)
        group.addButton(button)
        button.setChecked(mode == selected)
        button.setEnabled(lilith_body_available(mode))
        button.toggled.connect(lambda checked, mode=mode: checked and on_changed(mode))
        layout.addWidget(button)
        controls[mode] = button
    return controls
