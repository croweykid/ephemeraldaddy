"""Shared GUI styling and interface constants."""
import html
import re

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    #QParallelAnimationGroup,
    QPoint,
    QPropertyAnimation,
    QSize,
    QTimer,
    Qt,
    QEventLoop,
    #QVariantAnimation,
)
from PySide6.QtGui import QColor, QFont, QIcon#, QFontMetrics
from PySide6.QtWidgets import (
    QApplication,
    QAbstractButton,
    QComboBox,
    #QGraphicsOpacityEffect,
    QLabel,
    QListView,
    QProgressDialog,
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QWidget,
)

from ephemeraldaddy.core.interpretations import (
    ASPECT_COLORS,
    NAKSHATRA_PLANET_COLOR,
    PLANET_COLORS,
    SIGN_COLORS,
    blend_hex_colors,
)


# Shared cursor policy. Keep these constants and helpers as the single source of
# truth for clickable UI affordances across Chart View, Database View, popouts,
# and utility panels.
APP_CHART_INFO_LINK_CURSOR = Qt.WhatsThisCursor
APP_POPOUT_CURSOR = Qt.PointingHandCursor
APP_BUTTON_CURSOR = Qt.PointingHandCursor

# Reusable uncertainty motif for charts calculated from a default or
# hypothetical time rather than reliable house data.
HOUSES_UNKNOWN_NOTE_STYLE = (
    "font-size: 10px; color: #ffffff; font-variant: small-caps;"
)


def houses_unknown_note_html(text: str = "(houses unknown)") -> str:
    """Return the shared rich-text marker for unavailable house data."""
    return f'<span style="{HOUSES_UNKNOWN_NOTE_STYLE}">{html.escape(text)}</span>'

APPWIDE_AFFIRMATIVE_BUTTON_TONE = "affirmative"
APPWIDE_NEGATION_BUTTON_TONE = "negation"

APPWIDE_AFFIRMATIVE_BUTTON_LABELS = frozenset(
    {
        "affirmative",
        "apply",
        "cool",
        "done",
        "go",
        "got it",
        "ok",
        "okay",
        "save",
        "yes",
    }
)
APPWIDE_NEGATION_BUTTON_LABELS = frozenset(
    {
        "abort",
        "cancel",
        "close",
        "discard",
        "dismiss",
        "fix",
        "nah",
        "no",
        "nope",
        "reject",
        "remove",
        "stop",
    }
)


def apply_chart_info_link_cursor(widget: QWidget) -> None:
    """Use the appwide question cursor for links that open Chart Info details."""
    widget.setCursor(APP_CHART_INFO_LINK_CURSOR)


def apply_popout_cursor(widget: QWidget) -> None:
    """Use the appwide pointing-hand cursor for clickable charts/popout targets."""
    widget.setCursor(APP_POPOUT_CURSOR)


def apply_button_cursor(button: QAbstractButton) -> None:
    """Use the appwide pointing-hand cursor for clickable buttons."""
    button.setCursor(APP_BUTTON_CURSOR)


def _normalized_button_label(button: QAbstractButton) -> str:
    return re.sub(r"[\s&.?!…:;]+", " ", button.text()).strip().lower()


def _appwide_button_tone(button: QAbstractButton) -> str | None:
    label = _normalized_button_label(button)
    if label in APPWIDE_AFFIRMATIVE_BUTTON_LABELS:
        return APPWIDE_AFFIRMATIVE_BUTTON_TONE
    if label in APPWIDE_NEGATION_BUTTON_LABELS:
        return APPWIDE_NEGATION_BUTTON_TONE
    return None


def apply_appwide_button_tone(button: QAbstractButton) -> None:
    """Tag common confirmation/cancellation buttons for global stylesheet colors."""
    tone = _appwide_button_tone(button)
    tone_property = tone or ""
    if button.property("eddButtonTone") == tone_property:
        return
    button.setProperty("eddButtonTone", tone_property)
    button.style().unpolish(button)
    button.style().polish(button)
    button.update()


class _AppwideCursorDefaultsFilter(QObject):
    """Apply shared button defaults to widgets created after QApplication setup."""

    def __init__(self, app: QApplication) -> None:
        super().__init__(app)
        self._app = app

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        if event.type() in (QEvent.ChildAdded, QEvent.Show, QEvent.DynamicPropertyChange):
            self._apply_to_object(watched)
        return super().eventFilter(watched, event)

    def _apply_to_object(self, obj: QObject) -> None:
        if isinstance(obj, QAbstractButton):
            apply_button_cursor(obj)
            apply_appwide_button_tone(obj)
        for child in obj.findChildren(QAbstractButton):
            apply_button_cursor(child)
            apply_appwide_button_tone(child)


def install_appwide_cursor_defaults(app: QApplication) -> None:
    """Install appwide cursor defaults for standard interactive widgets."""
    if getattr(app, "_edd_appwide_cursor_defaults_installed", False):
        return
    cursor_filter = _AppwideCursorDefaultsFilter(app)
    app.installEventFilter(cursor_filter)
    app._edd_appwide_cursor_defaults_filter = cursor_filter  # type: ignore[attr-defined]
    app._edd_appwide_cursor_defaults_installed = True  # type: ignore[attr-defined]
    cursor_filter._apply_to_object(app)


# Appwide design tokens shared by Chart View, Database View, and utility panels.
# Keep these as the foundation for the dark UI so feature code can compose
# professional, layered surfaces without scattering one-off hex values.
COLOR_BG_APP = "#0f1014"
COLOR_BG_PANEL = "#15161c"
COLOR_BG_SURFACE = "#12101b" # was "#1c1e26"
COLOR_BG_ELEVATED = "#242734"
COLOR_BG_INPUT = "#20232d"
COLOR_BORDER_SUBTLE = "#2c303d"  # Qt-safe approximation of rgba(255,255,255,0.08).
COLOR_BORDER_STRONG = "#3c4252"
COLOR_TEXT_PRIMARY = "#f4f1ea"
COLOR_TEXT_SECONDARY = "#b7b0a4"
COLOR_TEXT_MUTED = "#7f7a72"
COLOR_ACCENT_PRIMARY = "#c8914f"
COLOR_ACCENT_SUCCESS = "#68d391"
COLOR_ACCENT_DANGER = "#f87171"
COLOR_ACCENT_WARNING = "#f6c85f"

# The Chart Info content area has a permanent black background, independent of
# the semantic foreground colors used for signs, planets, or other tokens.
CHART_INFO_BACKGROUND_COLOR = "#000000"

# Optional semantic colors for dropdowns whose choices need a visual category
# distinction.  Keep these separate from the base dropdown stylesheet so
# callers can opt into per-item coloring without changing every combo box.
DROPDOWN_MUTED_ITEM_TEXT_COLOR = "#cfcfcf"
DROPDOWN_ACCENT_ITEM_TEXT_COLOR = "#ff9f1c"

SPACE_1 = 2
SPACE_2 = 4
SPACE_3 = 6
SPACE_4 = 8
SPACE_5 = 10
SPACE_6 = 12

FONT_SIZE_SMALL = 11
FONT_SIZE_BODY = 13
FONT_SIZE_HEADER = 15

# Appwide body-copy measure. Use this for explanatory prose so text blocks
# remain readable regardless of the containing panel width.
APPWIDE_BODY_TEXT_MAX_LINE_CHARS = 70

# Backward-compatible aliases for existing code paths while the UI migrates to
# the token names above.
APPWIDE_TEXT_INPUT_BACKGROUND_COLOR = COLOR_BG_INPUT
APPWIDE_TEXT_INPUT_BORDER_COLOR = COLOR_BORDER_STRONG
APPWIDE_BUTTON_BACKGROUND_COLOR = COLOR_BG_ELEVATED
APPWIDE_BUTTON_HOVER_BACKGROUND_COLOR = "#303442"
APPWIDE_BUTTON_BORDER_COLOR = COLOR_BORDER_STRONG
APPWIDE_AFFIRMATIVE_BUTTON_BACKGROUND_COLOR = "#7b2cbf"
APPWIDE_AFFIRMATIVE_BUTTON_HOVER_BACKGROUND_COLOR = "#9d4edd"
APPWIDE_AFFIRMATIVE_BUTTON_BORDER_COLOR = "#c77dff"
APPWIDE_NEGATION_BUTTON_BACKGROUND_COLOR = "#4a4d57"
APPWIDE_NEGATION_BUTTON_HOVER_BACKGROUND_COLOR = "#5a5e6b"
APPWIDE_NEGATION_BUTTON_BORDER_COLOR = "#747987"
APPWIDE_PLAIN_TEXT_INPUT_BACKGROUND_COLOR = COLOR_BG_SURFACE

# Collections Manager actions share a restrained violet interaction motif so
# compact panel buttons remain visibly responsive without competing with the
# appwide affirmative/negation semantics.
COLLECTION_MANAGER_BUTTON_HOVER_BACKGROUND_COLOR = "#3a3048"
COLLECTION_MANAGER_BUTTON_HOVER_BORDER_COLOR = "#8f63b8"
COLLECTION_MANAGER_BUTTON_PRESSED_BACKGROUND_COLOR = "#241b30"
COLLECTION_MANAGER_BUTTON_PRESSED_BORDER_COLOR = "#c77dff"


# Default tab subcontrols must be styled explicitly: native Windows tab
# painting can otherwise retain light backgrounds with inherited dark-theme text.
# Feature-specific tab styles may override these compact, orientation-neutral defaults.
APPWIDE_DARK_THEME_STYLESHEET = f"""
QMainWindow {{
    background-color: {COLOR_BG_APP};
}}
QWidget {{
    color: {COLOR_TEXT_PRIMARY};
    background-color: {COLOR_BG_APP};
    font-size: {FONT_SIZE_BODY}px;
}}
QTabWidget::pane {{
    background-color: {COLOR_BG_PANEL};
    border: 1px solid {COLOR_BORDER_SUBTLE};
}}
QTabBar::tab {{
    background-color: {COLOR_BG_SURFACE};
    color: {COLOR_TEXT_SECONDARY};
    border: 1px solid {COLOR_BORDER_SUBTLE};
    padding: 4px 8px;
}}
QTabBar::tab:hover {{
    background-color: {COLOR_BG_ELEVATED};
    color: {COLOR_TEXT_PRIMARY};
}}
QTabBar::tab:selected {{
    background-color: {COLOR_BG_PANEL};
    color: {COLOR_ACCENT_PRIMARY};
    border-color: {COLOR_ACCENT_PRIMARY};
}}
QTabBar::tab:disabled {{
    background-color: {COLOR_BG_SURFACE};
    color: {COLOR_TEXT_MUTED};
    border-color: {COLOR_BORDER_SUBTLE};
}}
QLineEdit, QDateEdit, QTimeEdit, QTextEdit, QPlainTextEdit {{
    background-color: {APPWIDE_TEXT_INPUT_BACKGROUND_COLOR};
    border: 1px solid {APPWIDE_TEXT_INPUT_BORDER_COLOR};
    padding: 4px;
}}
QPushButton {{
    background-color: {APPWIDE_BUTTON_BACKGROUND_COLOR};
    border: 1px solid {APPWIDE_BUTTON_BORDER_COLOR};
    padding: 6px 10px;
}}
QPushButton:hover {{
    background-color: {APPWIDE_BUTTON_HOVER_BACKGROUND_COLOR};
}}
QPushButton[eddCollectionManagerButton="true"]:hover {{
    background-color: {COLLECTION_MANAGER_BUTTON_HOVER_BACKGROUND_COLOR};
    border-color: {COLLECTION_MANAGER_BUTTON_HOVER_BORDER_COLOR};
}}
QPushButton[eddCollectionManagerButton="true"]:pressed {{
    background-color: {COLLECTION_MANAGER_BUTTON_PRESSED_BACKGROUND_COLOR};
    border-color: {COLLECTION_MANAGER_BUTTON_PRESSED_BORDER_COLOR};
    padding-top: 7px;
    padding-bottom: 5px;
}}
QPushButton[eddButtonTone="{APPWIDE_AFFIRMATIVE_BUTTON_TONE}"] {{
    background-color: {APPWIDE_AFFIRMATIVE_BUTTON_BACKGROUND_COLOR};
    border: 1px solid {APPWIDE_AFFIRMATIVE_BUTTON_BORDER_COLOR};
}}
QPushButton[eddButtonTone="{APPWIDE_AFFIRMATIVE_BUTTON_TONE}"]:hover {{
    background-color: {APPWIDE_AFFIRMATIVE_BUTTON_HOVER_BACKGROUND_COLOR};
}}
QPushButton[eddButtonTone="{APPWIDE_NEGATION_BUTTON_TONE}"] {{
    background-color: {APPWIDE_NEGATION_BUTTON_BACKGROUND_COLOR};
    border: 1px solid {APPWIDE_NEGATION_BUTTON_BORDER_COLOR};
}}
QPushButton[eddButtonTone="{APPWIDE_NEGATION_BUTTON_TONE}"]:hover {{
    background-color: {APPWIDE_NEGATION_BUTTON_HOVER_BACKGROUND_COLOR};
}}
QPlainTextEdit {{
    background-color: {APPWIDE_PLAIN_TEXT_INPUT_BACKGROUND_COLOR};
}}
QTextEdit[eddChartInfoBackground="true"],
QPlainTextEdit[eddChartInfoBackground="true"] {{
    background-color: {CHART_INFO_BACKGROUND_COLOR};
}}
"""


def configure_collection_manager_button(button: QAbstractButton) -> None:
    """Apply the shared hover, press, and cursor affordances for collection actions."""
    button.setProperty("eddCollectionManagerButton", True)
    apply_button_cursor(button)
    button.style().unpolish(button)
    button.style().polish(button)
    button.update()

DARK_THEME = {
    "background": COLOR_BG_APP,
    "foreground": COLOR_TEXT_PRIMARY,
    "wheel_circle": "#444444",
    "house_line": "#333333",
    "planet": "#f1d28f",
}

CHART_THEME_COLORS = {
    "background": COLOR_BG_APP,
    "text": COLOR_TEXT_PRIMARY,
    "muted_text": COLOR_TEXT_MUTED,
    "spine": COLOR_BORDER_STRONG,
    "accent": "#6fa8dc",
}

# Shared Chart Data Output separator styling. This is intentionally a visual-only
# ghost for existing whitespace between padded table columns: the underlying
# plain text remains unchanged so fixed-width column positions do not shift.
SEPARATOR_STYLE = {
    "character": ".",
    "color": "#555555",
    "minimum_space_run": 2,
}

GENDER_GUESSER_COLORS = {
    "masculine": "#f16464",
    "feminine": "#7bdb7b",
    "androgynous": "#ffd966",
}

MIDDLE_PANEL_ACCENT_COLOR = COLOR_ACCENT_PRIMARY
CHART_DATA_HIGHLIGHT_COLOR = MIDDLE_PANEL_ACCENT_COLOR
CHART_INFO_POSITIVE_WEIGHT_COLOR = "#39ff6a"
CHART_INFO_NEGATIVE_WEIGHT_COLOR = "#ff4d4d"

TRANSIT_THEME_TABLE_STYLE = f"""
QTableWidget {{
    color: {COLOR_TEXT_PRIMARY};
    background: {COLOR_BG_SURFACE};
    border: 1px solid {COLOR_BORDER_STRONG};
    gridline-color: {COLOR_BORDER_SUBTLE};
}}
QHeaderView::section {{
    color: {COLOR_TEXT_PRIMARY};
    background: {COLOR_BG_ELEVATED};
    border: 0;
    padding: 3px 6px;
}}
QTableWidget::item {{ padding: 2px 6px; }}
"""


def set_chart_info_contrast_background(widget: QWidget, text_color: str | None = None) -> None:
    """Keep Chart Info black; retain this API for existing rendering callers.

    The foreground color is intentionally ignored. No text color, sign color,
    or rendering path may change the Chart Info background.
    """
    if widget.property("eddChartInfoBackground") is True:
        return
    widget.setProperty("eddChartInfoBackground", True)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()

# Tags styling
TAG_CHIP_BACKGROUND_COLOR = "#2d2d2d"
TAG_CHIP_ALL_SELECTED_BACKGROUND_COLOR = "#7b2cbf"
TAG_CHIP_TEXT_COLOR = "#f4f1ea"
TAG_CHIP_MUTED_TEXT_COLOR = "#d6d1c9"
TAG_CHIP_BORDER_COLOR = "#4a4a4a"
TAG_CHIP_ALL_SELECTED_BORDER_COLOR = "#9d4edd"
TAG_CHIP_REMOVE_COLOR = "#ff6f6f"
TAG_CHIP_GAP_PX = 3


def configure_tag_chip_label(label: QLabel | None) -> None:
    """Apply appwide rich-text label behavior for wrapping tag-chip lists."""
    if label is None:
        return
    label.setWordWrap(True)
    label.setTextFormat(Qt.RichText)
    label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)


def tag_chip_style(*, shared_by_all: bool = False) -> str:
    """Return the appwide rich-text CSS for rounded tag chips."""
    background = (
        TAG_CHIP_ALL_SELECTED_BACKGROUND_COLOR
        if shared_by_all
        else TAG_CHIP_BACKGROUND_COLOR
    )
    border = TAG_CHIP_ALL_SELECTED_BORDER_COLOR if shared_by_all else TAG_CHIP_BORDER_COLOR
    color = TAG_CHIP_TEXT_COLOR if shared_by_all else TAG_CHIP_MUTED_TEXT_COLOR
    return (
        "display:inline-block;"
        "white-space:nowrap;"
        f"background:{background};"
        f"color:{color};"
        f"border:1px solid {border};"
        "border-radius:999px;"
        "padding:2px 8px;"
        f"margin:2px {TAG_CHIP_GAP_PX}px 2px 0;"
    )


def tag_remove_link_style() -> str:
    """Return the appwide rich-text CSS for tag-chip remove links."""
    return (
        "display:inline-block;"
        "white-space:nowrap;"
        f"margin-left:{TAG_CHIP_GAP_PX}px;"
        f"color:{TAG_CHIP_REMOVE_COLOR};"
        "text-decoration:none;"
        "font-weight:700;"
    )


def build_tag_chip_html(
    tag: str,
    *,
    remove_href: str | None = None,
    shared_by_all: bool = False,
) -> str:
    """Build one rounded tag chip, optionally with the remove X kept inside it."""
    # QLabel rich text can still wrap at ordinary spaces inside an inline span,
    # which visually slices a tag phrase across rows.  Convert intra-tag
    # whitespace to non-breaking spaces and leave a normal space after each chip
    # so the label wraps only between complete Tumblr-style tag pills.
    escaped_tag = re.sub(r"\s+", "&nbsp;", html.escape(str(tag or "")))
    remove_html = (
        f"<a href='{html.escape(remove_href, quote=True)}' style='{tag_remove_link_style()}'>✕</a>"
        if remove_href
        else ""
    )
    return (
        f"<span style='{tag_chip_style(shared_by_all=shared_by_all)}'>"
        f"{escaped_tag}{remove_html}"
        "</span> "
    )


APP_LOADING_PROGRESS_STYLESHEET = """
QProgressDialog {
    background: rgba(22, 18, 30, 245);
    color: #f1e8ff;
    border: 1px solid #8a2be2;
    border-radius: 8px;
}
QProgressDialog QLabel {
    color: #f1e8ff;
    font-size: 11px;
    font-weight: 600;
}
QProgressBar {
    border: 1px solid #3f3f3f;
    border-radius: 4px;
    background: #101010;
    color: #f1e8ff;
    text-align: center;
}
QProgressBar::chunk {
    background-color: #9933ff;
    border-radius: 3px;
}
QPushButton {
    background-color: #333333;
    border: 1px solid #555555;
    border-radius: 4px;
    color: #f5f5f5;
    padding: 5px 10px;
}
QPushButton:hover {
    background-color: #444444;
}
"""


def create_app_loading_progress(
    *,
    parent: QWidget | None = None,
    title: str = "Loading",
    message: str = "Preparing…",
    cancel_text: str | None = None,
    minimum: int = 0,
    maximum: int = 100,
) -> QProgressDialog:
    """Create the universal in-app loading progress dialog (not startup splash)."""
    progress = QProgressDialog(message, cancel_text or "", minimum, maximum, parent)
    progress.setWindowTitle(title)
    progress.setWindowModality(Qt.WindowModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    progress.setStyleSheet(APP_LOADING_PROGRESS_STYLESHEET)
    if cancel_text is None:
        progress.setCancelButton(None)
    progress.setValue(minimum)
    progress.show()
    QApplication.processEvents(QEventLoop.AllEvents, 50)
    return progress


def update_app_loading_progress(
    progress: QProgressDialog | None,
    message: str,
    percent: int | float | None = None,
) -> None:
    """Update the universal in-app loading progress dialog."""
    if progress is None:
        return
    bounded_percent = 0 if percent is None else int(max(0, min(100, round(float(percent)))))
    progress.setLabelText(f"{message} ({bounded_percent}%)")
    progress.setValue(bounded_percent)
    QApplication.processEvents(QEventLoop.AllEvents, 50)


def close_app_loading_progress(progress: QProgressDialog | None) -> None:
    """Close the universal in-app loading progress dialog."""
    if progress is None:
        return
    progress.close()
    QApplication.processEvents(QEventLoop.AllEvents, 50)


def human_design_type_display_name(value: object) -> str:
    """Return the appwide display label for a Human Design type key/value."""
    text = str(value or "").strip()
    normalized = re.sub(r"[^a-z0-9]+", "_", text.casefold()).strip("_")
    if normalized == "manifesting_generator":
        return "Manifesting Generator"
    if normalized:
        return normalized.replace("_", " ").title()
    return text


def _chart_info_center_colors() -> dict[str, str]:
    from ephemeraldaddy.analysis.human_design_reference import HD_CENTERS

    return {
        str(center_data.get("center", "")).strip(): str(center_data.get("color", ""))
        for center_data in HD_CENTERS.values()
        if isinstance(center_data, dict)
        and str(center_data.get("center", "")).strip()
        and str(center_data.get("color", "")).strip()
    }


def chart_info_token_color_map() -> dict[str, str]:
    """Return appwide Chart Info text-token colors from canonical reference data."""
    from ephemeraldaddy.analysis.human_design_reference import (
        GATE_COLORS,
        HD_AUTHORITY_COLORS,
        HD_LINE_COLORS,
        HD_TYPE_COLORS,
    )

    colors: dict[str, str] = {}
    colors.update({str(name): str(color) for name, color in SIGN_COLORS.items() if color})
    colors.update({str(name): str(color) for name, color in PLANET_COLORS.items() if color})
    colors.update(
        {
            str(name): str(color)
            for name, (_ruler, color) in NAKSHATRA_PLANET_COLOR.items()
            if color
        }
    )
    colors.update({str(name).replace("_", " ").title(): str(color) for name, color in ASPECT_COLORS.items() if color})
    colors.update(_chart_info_center_colors())
    colors.update({f"Gate {gate}": str(color) for gate, color in GATE_COLORS.items() if color})
    colors.update({f"Line {line}": str(color) for line, color in HD_LINE_COLORS.items() if color})
    colors.update({str(key): str(color) for key, color in HD_AUTHORITY_COLORS.items() if color})
    colors.update(
        {
            human_design_type_display_name(key): str(color or "#6699ff")
            for key, color in HD_TYPE_COLORS.items()
        }
    )
    return colors


def _sorted_chart_info_tokens() -> list[tuple[str, str]]:
    return sorted(chart_info_token_color_map().items(), key=lambda item: len(item[0]), reverse=True)


def _colorized_plain_chart_info_fragment(text: str) -> str:
    """Escape and colorize one non-HTML fragment of Chart Info text."""
    if not text:
        return ""
    text = html.unescape(text)
    tokens = _sorted_chart_info_tokens()
    case_sensitive_word_only_tokens = {"AS", "DS", "IC", "MC", "G", "Ego"}
    strict_pattern_parts = [
        re.escape(token)
        for token, _color in tokens
        if token in case_sensitive_word_only_tokens
    ]
    pattern_parts = [
        re.escape(token)
        for token, _color in tokens
        if token and token not in case_sensitive_word_only_tokens
    ]
    word_left_boundary = r"(?<![A-Za-z0-9])"
    word_right_boundary = r"(?![A-Za-z0-9])"
    weight_pattern = r"(?<![\w.])[-+]\d+(?:\.\d+)?(?![\w.])"
    channel_pattern = r"\bChannel\s+\d{1,2}-\d{1,2}\b"
    strict_token_pattern = (
        rf"{word_left_boundary}(?:{'|'.join(strict_pattern_parts)}){word_right_boundary}"
        if strict_pattern_parts
        else ""
    )
    if pattern_parts:
        token_pattern = "|".join(pattern_parts)
        token_group = rf"{word_left_boundary}(?i:{token_pattern}){word_right_boundary}"
        if strict_token_pattern:
            pattern = re.compile(
                f"({weight_pattern})|({channel_pattern})|({strict_token_pattern})|({token_group})"
            )
        else:
            pattern = re.compile(f"({weight_pattern})|({channel_pattern})|({token_group})")
    else:
        if strict_token_pattern:
            pattern = re.compile(f"({weight_pattern})|({channel_pattern})|({strict_token_pattern})")
        else:
            pattern = re.compile(f"({weight_pattern})|({channel_pattern})")
    color_by_casefold = {token.casefold(): color for token, color in tokens}
    color_by_exact = {token: color for token, color in tokens}

    rendered: list[str] = []
    last = 0
    for match in pattern.finditer(text):
        rendered.append(html.escape(text[last:match.start()]))
        raw = match.group(0)
        color = None
        if re.match(weight_pattern, raw):
            color = CHART_INFO_POSITIVE_WEIGHT_COLOR if raw.startswith("+") else CHART_INFO_NEGATIVE_WEIGHT_COLOR
        elif re.match(channel_pattern, raw, re.IGNORECASE):
            color = CHART_DATA_HIGHLIGHT_COLOR
        elif raw in case_sensitive_word_only_tokens:
            color = color_by_exact.get(raw)
        else:
            color = color_by_casefold.get(raw.casefold())
        escaped = html.escape(raw)
        rendered.append(
            f'<span style="color:{html.escape(str(color), quote=True)};font-weight:700;">{escaped}</span>'
            if color
            else escaped
        )
        last = match.end()
    rendered.append(html.escape(text[last:]))
    return "".join(rendered)


def colorize_chart_info_html(html_text: str) -> str:
    """Apply universal Chart Info token/weight colors without disturbing markup."""
    source = str(html_text or "")
    if not source:
        return ""
    parts = re.split(r"(<[^>]+>)", source)
    return "".join(part if part.startswith("<") and part.endswith(">") else _colorized_plain_chart_info_fragment(part) for part in parts)


def chart_info_text_to_html(text: str) -> str:
    """Convert plain Chart Info text to HTML and apply universal token colors."""
    return _colorized_plain_chart_info_fragment(str(text or "")).replace("\n", "<br>")


def set_chart_info_text(widget: QWidget, text: str) -> None:
    """Set Chart Info plain text with the appwide reusable color formatter."""
    if hasattr(widget, "setHtml"):
        widget.setHtml(chart_info_text_to_html(text))
    elif hasattr(widget, "setPlainText"):
        widget.setPlainText(text)


def set_chart_info_html(widget: QWidget, html_text: str) -> None:
    """Set Chart Info HTML with the appwide reusable color formatter."""
    if hasattr(widget, "setHtml"):
        widget.setHtml(colorize_chart_info_html(html_text))
    elif hasattr(widget, "setPlainText"):
        widget.setPlainText(re.sub(r"<[^>]+>", "", str(html_text or "")))


EARTH_TONE_COLOR_CYCLE = (
    "#7b5b45",  # clay brown
    "#8f7a5a",  # tan umber
    "#6e7f52",  # muted olive
    "#8d5f4d",  # terracotta
    "#6a6d58",  # moss gray
    "#a07855",  # saddle
    "#7a6a4f",  # bark
    "#8c735d",  # warm taupe
    "#5f6b4f",  # forest dust
)


def get_cycled_earthtone_colors(count: int) -> list[str]:
    """Return `count` colors cycling through the shared 9-color earthtone palette."""
    total = max(0, int(count))
    palette_size = len(EARTH_TONE_COLOR_CYCLE)
    if total == 0 or palette_size == 0:
        return []
    return [EARTH_TONE_COLOR_CYCLE[index % palette_size] for index in range(total)]


CHART_HEADER_TEMPLATES = {
    "name_alias": "Name: {name} | Alias: {alias}",
    "date_times": "Date: {date} | Official Time: {official_time} | Rectified Time: {retcon_time}",
    "place": "Place: {birth_place} | {lat:.4f}, {lon:.4f}",
    "when_where": "When/Where: {date} @ {time} {timezone} | {location}, {lat:.4f}, {lon:.4f}",
    "when_where_compact": "When/Where: {date_time} | {lat:.4f}, {lon:.4f}",
}


CHART_AXES_STYLE = {
    "y_tick": {"labelsize": 7.5, "colors": CHART_THEME_COLORS["text"], "pad": 6},
    "x_tick": {"labelsize": 7, "colors": CHART_THEME_COLORS["muted_text"]},
    "barh_adjust": {"left": 0.36, "bottom": 0.12, "right": 0.97, "top": 0.96},
}

# Alignment-score visualization tuning.
ALIGNMENT_SCORE_RANGE = (-10.0, 10.0)
ALIGNMENT_NEGATIVE_RGB = (100, 0, 0)
ALIGNMENT_POSITIVE_RGB = (0, 0, 100)
ALIGNMENT_CUMULATIVE_SUBTITLE_WRAP_WIDTH = 44
# Canonical app-wide quantitative colour scale.  Keep the endpoints here rather
# than in individual panels so every "less -> more" comparison has the same
# visual meaning: a dark, desaturated red at the low end and saturated lime at
# the high end.
APPWIDE_RED_GREEN_SCALE_LESS_RGB = (140, 48, 48)
APPWIDE_RED_GREEN_SCALE_MORE_RGB = (124, 255, 0)

# Subtle quantitative scale for displays where every item remains relevant and
# colour should provide prioritization without implying that low values do not
# matter. These endpoints are #6666ff (less) and #ff66ff (more).
MORE_READABLE_COLOR_SCALE_LESS_RGB = (102, 102, 255)
MORE_READABLE_COLOR_SCALE_MORE_RGB = (255, 102, 255)


def _interpolate_rgb_channel(start: int, end: int, ratio: float) -> int:
    return int(round(start + ((end - start) * ratio)))


def alignment_score_to_rgb(value: float) -> tuple[float, float, float]:
    """
    Map alignment scores to an RGB gradient:
    - most negative -> red (100, 0, 0)
    - most positive -> blue (0, 0, 100)
    """
    min_value, max_value = ALIGNMENT_SCORE_RANGE
    clamped = max(min_value, min(max_value, float(value)))
    ratio = (clamped - min_value) / (max_value - min_value) if max_value > min_value else 0.5
    red = _interpolate_rgb_channel(ALIGNMENT_NEGATIVE_RGB[0], ALIGNMENT_POSITIVE_RGB[0], ratio)
    green = _interpolate_rgb_channel(ALIGNMENT_NEGATIVE_RGB[1], ALIGNMENT_POSITIVE_RGB[1], ratio)
    blue = _interpolate_rgb_channel(ALIGNMENT_NEGATIVE_RGB[2], ALIGNMENT_POSITIVE_RGB[2], ratio)
    return (red / 100.0, green / 100.0, blue / 100.0)


def value_to_red_blue_rgb(
    value: float,
    min_value: float,
    max_value: float,
) -> tuple[float, float, float]:
    """Map any scalar value to the shared red→blue gradient for a numeric range."""
    if max_value > min_value:
        ratio = (float(value) - float(min_value)) / (float(max_value) - float(min_value))
    else:
        ratio = 0.5
    clamped_ratio = max(0.0, min(1.0, ratio))
    red = _interpolate_rgb_channel(
        ALIGNMENT_NEGATIVE_RGB[0],
        ALIGNMENT_POSITIVE_RGB[0],
        clamped_ratio,
    )
    green = _interpolate_rgb_channel(
        ALIGNMENT_NEGATIVE_RGB[1],
        ALIGNMENT_POSITIVE_RGB[1],
        clamped_ratio,
    )
    blue = _interpolate_rgb_channel(
        ALIGNMENT_NEGATIVE_RGB[2],
        ALIGNMENT_POSITIVE_RGB[2],
        clamped_ratio,
    )
    return (red / 100.0, green / 100.0, blue / 100.0)


def appwide_red_green_rgb_from_ratio(ratio: float) -> tuple[int, int, int]:
    """
    Return the app-wide dark-desaturated-red -> bright-lime scale colour.

    Ratio is clamped into [0.0, 1.0]:
    - 0.0 => dark, desaturated red (less)
    - 1.0 => bright, saturated lime green (more)
    """
    clamped = max(0.0, min(1.0, float(ratio)))
    return (
        _interpolate_rgb_channel(APPWIDE_RED_GREEN_SCALE_LESS_RGB[0], APPWIDE_RED_GREEN_SCALE_MORE_RGB[0], clamped),
        _interpolate_rgb_channel(APPWIDE_RED_GREEN_SCALE_LESS_RGB[1], APPWIDE_RED_GREEN_SCALE_MORE_RGB[1], clamped),
        _interpolate_rgb_channel(APPWIDE_RED_GREEN_SCALE_LESS_RGB[2], APPWIDE_RED_GREEN_SCALE_MORE_RGB[2], clamped),
    )


def appwide_red_green_rgb_for_range(
    value: float,
    minimum: float,
    maximum: float,
) -> tuple[int, int, int]:
    """Map a numeric range onto the canonical app-wide less-to-more scale."""
    if maximum > minimum:
        ratio = (float(value) - float(minimum)) / (float(maximum) - float(minimum))
    else:
        ratio = 0.0
    return appwide_red_green_rgb_from_ratio(ratio)


def more_readable_color_scale_rgb_from_ratio(ratio: float) -> tuple[int, int, int]:
    """Return the subtle blue-violet (less) -> pink-violet (more) scale colour."""
    clamped = max(0.0, min(1.0, float(ratio)))
    return (
        _interpolate_rgb_channel(
            MORE_READABLE_COLOR_SCALE_LESS_RGB[0],
            MORE_READABLE_COLOR_SCALE_MORE_RGB[0],
            clamped,
        ),
        _interpolate_rgb_channel(
            MORE_READABLE_COLOR_SCALE_LESS_RGB[1],
            MORE_READABLE_COLOR_SCALE_MORE_RGB[1],
            clamped,
        ),
        _interpolate_rgb_channel(
            MORE_READABLE_COLOR_SCALE_LESS_RGB[2],
            MORE_READABLE_COLOR_SCALE_MORE_RGB[2],
            clamped,
        ),
    )


def more_readable_color_scale_rgb_for_range(
    value: float,
    minimum: float,
    maximum: float,
) -> tuple[int, int, int]:
    """Map a numeric range onto the subtle app-wide readable colour scale."""
    if maximum > minimum:
        ratio = (float(value) - float(minimum)) / (float(maximum) - float(minimum))
    else:
        ratio = 0.0
    return more_readable_color_scale_rgb_from_ratio(ratio)


def format_chart_header(template_key: str, **kwargs: object) -> str:
    """Format a standard chart header line using the shared template catalog."""
    return CHART_HEADER_TEMPLATES[template_key].format(**kwargs)

TRISTATE_SENTIMENT_STYLE = """
QCheckBox::indicator {
    width: 16px;
    height: 16px;
}
QCheckBox::indicator:indeterminate {
    image: url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='16' height='16' viewBox='0 0 16 16'><rect width='16' height='16' rx='2' ry='2' fill='%23cc0000'/><path d='M4 4 L12 12 M12 4 L4 12' stroke='white' stroke-width='2' stroke-linecap='round'/></svg>");
}
"""

QUAD_STATE_SLIDER_VISUALS = {
    "true": {
        "text": "✓",
        "style": "background: #19391f; color: #4de06c; border: 1px solid #2d6a38;",
        "background": "#19391f",
        "foreground": "#4de06c",
        "border": "#2d6a38",
        "tooltip": "All selected charts have this property.",
    },
    "false": {
        "text": "✕",
        "style": "background: #3a1717; color: #ff6b6b; border: 1px solid #7b2d2d;",
        "background": "#3a1717",
        "foreground": "#ff6b6b",
        "border": "#7b2d2d",
        "tooltip": "All selected charts are set negative for this property.",
    },
    "mixed": {
        "text": "–",
        "style": "background: #2b2b2b; color: #b0b0b0; border: 1px solid #5a5a5a;",
        "background": "#2b2b2b",
        "foreground": "#b0b0b0",
        "border": "#5a5a5a",
        "tooltip": "Selection has mixed values for this property.",
    },
    "empty": {
        "text": "",
        "style": "background: #111; color: #ddd; border: 1px solid #444;",
        "background": "#111111",
        "foreground": "#dddddd",
        "border": "#444444",
        "tooltip": "No value set.",
    },
}

RIGHT_PANEL_SCROLLBAR_STYLE = """
QScrollArea {
    border: none;
    background: __COLOR_BG_PANEL__;
}
QScrollArea::viewport {
    background: __COLOR_BG_PANEL__;
}
QScrollBar:vertical {
    background: __COLOR_BG_SURFACE__;
    width: 8px;
    margin: 0px;
}
QScrollBar::handle:vertical {
    background: __COLOR_BORDER_STRONG__;
    min-height: 20px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: #4a5163;
}
QScrollBar::add-line:vertical,
QScrollBar::sub-line:vertical {
    background: __COLOR_BG_SURFACE__;
    height: 0px;
    width: 0px;
}
QScrollBar::add-page:vertical,
QScrollBar::sub-page:vertical {
    background: __COLOR_BG_SURFACE__;
}
QScrollBar:horizontal {
    background: __COLOR_BG_SURFACE__;
    height: 8px;
    margin: 0px;
}
QScrollBar::handle:horizontal {
    background: __COLOR_BORDER_STRONG__;
    min-width: 20px;
    border-radius: 4px;
}
QScrollBar::handle:horizontal:hover {
    background: #4a5163;
}
QScrollBar::add-line:horizontal,
QScrollBar::sub-line:horizontal {
    background: __COLOR_BG_SURFACE__;
    height: 0px;
    width: 0px;
}
QScrollBar::add-page:horizontal,
QScrollBar::sub-page:horizontal {
    background: __COLOR_BG_SURFACE__;
}
""".replace("__COLOR_BG_PANEL__", COLOR_BG_PANEL).replace("__COLOR_BG_SURFACE__", COLOR_BG_SURFACE).replace("__COLOR_BORDER_STRONG__", COLOR_BORDER_STRONG)

DEFAULT_DROPDOWN_STYLE = """
QComboBox {
    background-color: __COLOR_BG_SURFACE__;
    alternate-background-color: __COLOR_BG_SURFACE__;
    color: __CHART_DATA_HIGHLIGHT_COLOR__;
    border: 1px solid __COLOR_BORDER_STRONG__;
    border-radius: 4px;
    padding: 3px 2px;
    min-height: 24px;
    combobox-popup: 1;
}
QComboBox:disabled {
    color: #aaaaaa;
    background: #444444;
}
QComboBox::drop-down {
    background-color: transparent;
    border: none;
    width: 18px;
}
QComboBox QAbstractItemView {
    background-color: __COLOR_BG_SURFACE__;
    alternate-background-color: __COLOR_BG_SURFACE__;
    selection-background-color: #4f3f25;
    outline: 0;
}
QComboBox QAbstractItemView::item {
    padding: 3px 2px 3px 2px;
    margin: 0px;
}
QComboBox QAbstractItemView::item:selected {
    background-color: #4f3f25;
    color: __CHART_DATA_HIGHLIGHT_COLOR__;
}
QComboBox QAbstractItemView::item:hover {
    background-color: #6a532d;
    color: #fff2d8;
}
QComboBox QAbstractItemView::item:checked {
    background-color: #4f3f25;
    color: __CHART_DATA_HIGHLIGHT_COLOR__;
}
QComboBox QAbstractItemView::item:checked:hover {
    background-color: #6a532d;
    color: #fff2d8;
}
QComboBox QAbstractItemView::indicator {
    width: 0px;
    height: 0px;
    margin: 0px;
    padding: 0px;
}
""".replace("__COLOR_BG_SURFACE__", COLOR_BG_SURFACE).replace("__COLOR_BORDER_STRONG__", COLOR_BORDER_STRONG).replace("__CHART_DATA_HIGHLIGHT_COLOR__", CHART_DATA_HIGHLIGHT_COLOR)

# Opt-in variant for filters and criteria whose non-default value should remain
# conspicuous after the popup closes.  Popup behavior and every other visual
# rule continue to come from the appwide dropdown standard above.
LOUD_SELECTION_DROPDOWN_MENU_STYLE = DEFAULT_DROPDOWN_STYLE + """
QComboBox[loudSelection="true"] {
    background-color: __MIDDLE_PANEL_ACCENT_COLOR__;
    color: white;
}
QComboBox[loudSelection="true"]:disabled {
    background: #444444;
    color: #aaaaaa;
}
""".replace("__MIDDLE_PANEL_ACCENT_COLOR__", MIDDLE_PANEL_ACCENT_COLOR)

WINDOW_CHROME_MENU_STYLE = """
QMenuBar::item {
    background-color: transparent;
}
QMenu {
    background-color: __COLOR_BG_SURFACE__;
    color: __COLOR_TEXT_PRIMARY__;
    border: 1px solid __COLOR_BORDER_SUBTLE__;
}
QMenu::item {
    background-color: transparent;
    padding: 4px 12px;
}
QMenuBar::item:selected,
QMenuBar::item:pressed,
QMenu::item:selected {
    background-color: #6a532d;
    color: #fff2d8;
}
QMenu::item:checked {
    background-color: #4f3f25;
    color: #f6ead1;
}
QMenu::item:checked:selected {
    background-color: #6a532d;
    color: #fff2d8;
}
QMenu::indicator {
    width: 0px;
    height: 0px;
}
QMenu::separator {
    background: #2a2a2a;
    height: 1px;
    margin: 4px 10px;
}
""".replace("__COLOR_BG_SURFACE__", COLOR_BG_SURFACE).replace("__COLOR_TEXT_PRIMARY__", COLOR_TEXT_PRIMARY).replace("__COLOR_BORDER_SUBTLE__", COLOR_BORDER_SUBTLE)

INACTIVE_ACTION_BUTTON_STYLE = """
QPushButton {
    background-color: #2b2b2b;
    color: #b8b8b8;
    border: 1px solid #3a3a3a;
}
"""

SIMILARITY_CALCULATE_BUTTON_ACTIVE_STYLE = """
QPushButton {
    background-color: #1f3a1f;
    color: #c6f7c6;
    border: 1px solid #2f6130;
    padding: 4px 10px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #274b27;
}
"""

SIMILARITY_CALCULATE_BUTTON_INACTIVE_STYLE = """
QPushButton {
    background-color: #2a2a2a;
    color: #7d7d7d;
    border: 1px solid #3c3c3c;
    padding: 4px 10px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #303030;
}
"""

DATABASE_ANALYTICS_DROPDOWN_STYLE = DEFAULT_DROPDOWN_STYLE
DATABASE_ANALYTICS_HEADER_SPACING = 6
DATABASE_ANALYTICS_DROPDOWN_TOP_PADDING = 6
DATABASE_ANALYTICS_EXPORT_ICON_SIZE = (14, 14)
DATABASE_ANALYTICS_EXPORT_BUTTON_SIZE = (20, 20)
# Official appwide style for explanatory copy immediately below a collapsible
# section header. Feature-specific styles should compose this token rather than
# redefining the typography locally.
COLLAPSIBLE_SECTION_SUBHEADER_STYLE = "font-style: italic; color: #b8b8b8;"
DATABASE_ANALYTICS_SUBHEADER_STYLE = (
    f"{COLLAPSIBLE_SECTION_SUBHEADER_STYLE} margin-bottom: 0px;"
)
DATABASE_VIEW_SUBHEADER_WORD_WRAP = True
DATABASE_ANALYTICS_CONTENT_MARGINS = (8, 6, 8, 6)
DATABASE_ANALYTICS_CONTENT_SPACING = 2
DATABASE_ANALYTICS_CHART_CONTENT_MARGINS = (0, 0, 0, 0)


# Temporary debug colors for visualizing Database Analytics panel boundaries.
DATABASE_ANALYTICS_DEBUG_VISUAL_BOUNDS = False
DATABASE_ANALYTICS_PANEL_DEBUG_STYLE = "background-color: #240046;" #black currant/dark purple
DATABASE_ANALYTICS_SECTION_DEBUG_STYLE = "background-color: #3c096c;" #brighter purple
DATABASE_ANALYTICS_CONTENT_DEBUG_STYLE = "background-color: #5a189a;" #even brighter purple
DATABASE_ANALYTICS_SUBTITLE_DEBUG_STYLE = "background-color: #0f4c5c;" #dark teal
DATABASE_ANALYTICS_HEADER_ROW_DEBUG_STYLE = "background-color: #1b4332;" #dark green
DATABASE_ANALYTICS_CHART_CONTAINER_DEBUG_STYLE = "background-color: #ff006e;" #hot pink
DATABASE_ANALYTICS_GRAPH_LABEL_REGION_DEBUG_COLOR = "#33ccff" #cornflower blue
DATABASE_ANALYTICS_GRAPH_AREA_DEBUG_COLOR = "#ff6699" #lighter pink

SETTINGS_ORG = "EphemeralDaddy"
SETTINGS_APP = "EphemeralDaddy"
FAILSAFE_EXIT_TIMEOUT_MS = 5000
CRASH_MESSAGE = (
    "¡Lo siento! Ephemeral Daddy is experiencing a stellar collision. "
    "✨Deuces for now, cowboy.✨"
)

RELATIVE_YEAR_COLORS = {
    "year before last":"#9966ff",
    "last year":"#6699ff",
    "current":"#66ffff",
    "next":"#99ff99",
    "year after next":"#ffff66",
    "other":"#ffffff"
}

ARROW_STYLES = {
#"nope":"➡",
"classic":"→",
"sensible":"→",
"ascii":"˃",
#"weirdo":"↝",
"aggro":"↦",
"superfast":"↠",
}

MIDDLE_PANEL_PLACEHOLDER_COLOR_RGBA = "rgba(200, 145, 79, 0.92)"
CHART_VIEW_TIME_INPUT_WIDTH = 78
CHART_VIEW_TIME_INPUT_DISPLAY_FORMAT = "HH:mm"
CHART_VIEW_TIME_OVERWRITE_ENABLED = True
CHART_VIEW_RECTIFIED_GROUP_LEFT_SPACER = 12
CHART_VIEW_RECTIFIED_LABEL_CHECKBOX_SPACING = 4
DATABASE_VIEW_HEADER_COLOR = MIDDLE_PANEL_ACCENT_COLOR
DATABASE_VIEW_PANEL_BACKGROUND = COLOR_BG_PANEL
DATABASE_VIEW_CONTROL_ROW_BACKGROUND = COLOR_BG_PANEL
DATABASE_VIEW_LIST_PANEL_BACKGROUND = COLOR_BG_PANEL
DATABASE_VIEW_LIST_BACKGROUND = COLOR_BG_INPUT
DATABASE_VIEW_LIST_ALTERNATE_BACKGROUND = COLOR_BG_SURFACE
DATABASE_VIEW_LIST_SELECTION_BACKGROUND = "#2d3f55"
DATABASE_VIEW_LIST_HOVER_BACKGROUND = COLOR_BG_ELEVATED
DATABASE_VIEW_TOOLBAR_BUTTON_STYLE = (
    "QPushButton {"
    f"padding: {SPACE_1}px {SPACE_5}px; "
    f"font-size: {FONT_SIZE_SMALL}px; "
    f"background-color: {COLOR_BG_ELEVATED}; "
    f"color: {COLOR_TEXT_PRIMARY}; "
    f"border: 1px solid {COLOR_BORDER_STRONG};"
    "}"
    "QPushButton:hover {"
    "background-color: #303442;"
    "}"
    "QPushButton:disabled {"
    f"background-color: {COLOR_BG_SURFACE}; "
    f"color: {COLOR_TEXT_MUTED}; "
    f"border-color: {COLOR_BORDER_SUBTLE};"
    "}"
)
DATABASE_VIEW_TOOLBAR_SUCCESS_BUTTON_STYLE = (
    f"{DATABASE_VIEW_TOOLBAR_BUTTON_STYLE} "
    f"QPushButton {{ color: {COLOR_ACCENT_SUCCESS}; font-weight: 600; }}"
)
DATABASE_VIEW_TOOLBAR_DANGER_BUTTON_STYLE = (
    f"{DATABASE_VIEW_TOOLBAR_BUTTON_STYLE} "
    f"QPushButton {{ color: {COLOR_ACCENT_DANGER}; font-weight: 600; }}"
)
DATABASE_VIEW_TINY_FILTER_STYLE = (
    "QCheckBox {"
    f"font-size: {FONT_SIZE_SMALL}px; "
    f"color: {COLOR_TEXT_SECONDARY}; "
    "padding: 0px; spacing: 3px;"
    "}"
    "QCheckBox::indicator { width: 11px; height: 11px; }"
)
DATABASE_VIEW_CHART_LIST_STYLE = (
    "QListWidget {"
    f"  background-color: {DATABASE_VIEW_LIST_BACKGROUND};"
    f"  alternate-background-color: {DATABASE_VIEW_LIST_ALTERNATE_BACKGROUND};"
    f"  color: {COLOR_TEXT_PRIMARY};"
    f"  border: 1px solid {COLOR_BORDER_SUBTLE};"
    "}"
    "QListWidget::item {"
    f"  padding: {SPACE_3}px {SPACE_4}px;"
    "}"
    "QListWidget::item:hover {"
    f"  background-color: {DATABASE_VIEW_LIST_HOVER_BACKGROUND};"
    "}"
    "QListWidget::item:selected {"
    f"  background-color: {DATABASE_VIEW_LIST_SELECTION_BACKGROUND};"
    "}"
)
COLLAPSIBLE_SECTION_BACKGROUND = COLOR_BG_APP
COLLAPSIBLE_NESTED_SECTION_BACKGROUND = "#16071f"  # Subtle dark purple for sections containing nested collapsibles.
COLLAPSIBLE_HEADER_BACKGROUND = COLOR_BG_SURFACE  # Dark charcoal for clickable collapsible headers.
COLLAPSIBLE_SECTION_CONTENT_STYLE = f"background-color: {COLLAPSIBLE_SECTION_BACKGROUND};"
COLLAPSIBLE_NESTED_SECTION_CONTENT_STYLE = (
    f"background-color: {COLLAPSIBLE_NESTED_SECTION_BACKGROUND};"
)
DATABASE_VIEW_PANEL_HEADER_STYLE = (
    f"font-weight: bold; font-size: 14.5px; color: {DATABASE_VIEW_HEADER_COLOR};"
)
COLLAPSIBLE_SECTION_HEADER_WIGGLE_DURATION_MS = 220
COLLAPSIBLE_SECTION_HEADER_WIGGLE_OFFSET_PX = 4
COLLAPSIBLE_STATIC_HEADER_LEFT_ALIGNMENT_STYLE = "text-align: left;"
COLLAPSIBLE_HEADER_LEVEL_PARENT = "parent"
COLLAPSIBLE_HEADER_LEVEL_SUBSECTION = "subsection"
COLLAPSIBLE_SUBSECTION_FONT_SIZE_PX = 12
COLLAPSIBLE_PARENT_FONT_SIZE_PX = COLLAPSIBLE_SUBSECTION_FONT_SIZE_PX + 1.5
COLLAPSIBLE_PARENT_TEXT_COLOR = "#d8d8d8"
COLLAPSIBLE_SUBSECTION_TEXT_COLOR = "#f0f0f0"
COLLAPSIBLE_HEADER_BASE_LEFT_PADDING_PX = 6
COLLAPSIBLE_SUBSECTION_EXTRA_INDENT_PX = 10


def collapsible_section_header_toggle_style(
    *,
    text_color: str,
    background_color: str = COLLAPSIBLE_HEADER_BACKGROUND,
) -> str:
    """Return the appwide expandable/collapsible section-header text rule."""
    return (
        "QToolButton {"
        "font-weight: bold; font-size: 12px; "
        f"color: {text_color}; "
        "padding: 6px; text-align: left; "
        f"background-color: {background_color};"
        "}"
        "QToolButton:hover {"
        "font-weight: bold; font-size: 12px; "
        f"color: {CHART_DATA_HIGHLIGHT_COLOR}; "
        "padding: 6px; text-align: left; "
        f"background-color: {background_color};"
        "}"
    )


DATABASE_VIEW_COLLAPSIBLE_TOGGLE_STYLE = collapsible_section_header_toggle_style(
    text_color="#ffffff",
)
COLLAPSIBLE_SECTION_STATIC_HEADER_STYLE = (
    "font-weight: bold; font-size: 12px; "
    "color: #ffffff; "
    "padding: 6px; text-align: left; "
    f"background-color: {COLLAPSIBLE_HEADER_BACKGROUND};"
    f"{COLLAPSIBLE_STATIC_HEADER_LEFT_ALIGNMENT_STYLE}"
)
SETTINGS_COLLAPSIBLE_TOGGLE_STYLE = DATABASE_VIEW_COLLAPSIBLE_TOGGLE_STYLE
SETTINGS_SECTION_SUBHEADER_STYLE = (
    f"{COLLAPSIBLE_SECTION_SUBHEADER_STYLE} font-weight: 700;"
)

# Settings tab style
#
# Keep nested Settings pages visually consistent with the Astro Twin
# Calculator's Algorithm / Calibration / Research tabs.  This stylesheet is
# intentionally valid for both a complete QTabWidget and a standalone QTabBar
# used to switch a shared settings panel.
SETTINGS_TAB_STYLE = (
    "QTabWidget::pane {"
    f"background-color: {COLOR_BG_PANEL};"
    f"border: 1px solid {COLOR_BORDER_SUBTLE};"
    "border-radius: 6px;"
    "top: -1px;"
    "}"
    "QTabBar::tab {"
    f"background-color: {COLOR_BG_SURFACE};"
    f"color: {COLOR_TEXT_SECONDARY};"
    f"border: 1px solid {COLOR_BORDER_SUBTLE};"
    "border-bottom: 0;"
    "border-top-left-radius: 6px;"
    "border-top-right-radius: 6px;"
    "font-weight: 700;"
    "padding: 7px 14px;"
    "margin-right: 2px;"
    "}"
    "QTabBar::tab:hover {"
    f"color: {COLOR_TEXT_PRIMARY};"
    f"background-color: {COLOR_BG_PANEL};"
    "}"
    "QTabBar::tab:selected {"
    f"background-color: {COLOR_BG_PANEL};"
    f"color: {COLOR_ACCENT_PRIMARY};"
    f"border-color: {COLOR_ACCENT_PRIMARY};"
    "border-bottom: 1px solid " + COLOR_BG_PANEL + ";"
    "}"
)

SETTINGS_TAB_HEADER_STYLE = (
    f"background-color: {COLOR_BG_PANEL};"
    f"border: 1px solid {COLOR_BORDER_SUBTLE};"
    "border-radius: 10px;"
)
SETTINGS_TAB_BUTTON_CHECKED_STYLE = (
    f"background-color: {COLOR_ACCENT_PRIMARY};"
    f"border: 1px solid {COLOR_ACCENT_WARNING};"
    "color: #111111;"
)
SETTINGS_TAB_PANEL_STYLE = (
    f"background-color: {COLOR_BG_PANEL};"
    f"border: 1px solid {COLOR_BORDER_SUBTLE};"
    "border-radius: 12px;"
)
DATABASE_ANALYTICS_COLLAPSIBLE_TOGGLE_STYLE = DATABASE_VIEW_COLLAPSIBLE_TOGGLE_STYLE

ABC_PANEL_SECTION_FRAME_STYLE = (
    "QFrame {"
    f"background-color: {COLOR_BG_SURFACE};"
    f"border: 1px solid {COLOR_BORDER_SUBTLE};"
    "border-radius: 6px;"
    "}"
)
ABC_PANEL_SECTION_FRAME_MARGINS = (8, 4, 8, 8)
ABC_PANEL_SECTION_FRAME_SPACING = 0
ABC_PANEL_SECTION_CONTENT_MARGINS = (0, 2, 0, 0)
ABC_PANEL_SECTION_CONTENT_SPACING = 4
ABC_PANEL_BODY_LABEL_STYLE = f"color: {COLOR_TEXT_PRIMARY}; padding: 4px 0 8px 0;"
CHART_DATA_MONOSPACE_FONT_FAMILY = "Courier New"
DIVIDER_STYLE = "color: #2f2f2f; background-color: #2f2f2f; max-height: 1px;"
CHART_INFO_GRAPHIC_DIVIDER_HTML = (
    '<hr style="border: 0; height: 1px; margin: 0; '
    'background-color: #2f2f2f; color: #2f2f2f;" />'
)
CHART_DATA_DIVIDER = ""


def create_divider(parent: QWidget | None = None) -> QFrame:
    """Return the appwide styled horizontal graphic divider."""
    divider = QFrame(parent)
    divider.setFrameShape(QFrame.HLine)
    divider.setFrameShadow(QFrame.Plain)
    divider.setStyleSheet(DIVIDER_STYLE)
    return divider
CHART_DATA_SECTION_HEADER_STYLE = {
    "background_color": COLOR_BG_ELEVATED,
    "text_color": COLOR_TEXT_PRIMARY,
}
CHART_DATA_SECTION_HEADERS = (
    "CHART INFO",
    "CORE DESIGNATION",
    "POSITIONS",
    "POSITIONS (Tropical)",
    "POSITIONS (Draconic)",
    "HOUSES",
    "ASPECTS",
    "ASPECTS (Draconic)",
    "BODYGRAPH PROPERTIES",
    "UNCERTAIN TIME VARIANTS",
    "DEFINED CENTERS",
    "GATES",
    "LINES",
    "CHANNELS",
    "AWARENESS STREAMS",
    "CURSEDNESS",
    "FANTASY RPG",
)
CHART_DATA_COLON_LABELS = (
    "CURSEDNESS:",
    "FANTASY SPECIES/RACE:",
    "Reasoning:",
)

CHART_DATA_COMMON_LABELS = (
    "Name:",
    "Alias:",
    "Date:",
    "Birth date:",
    "Time:",
    "Birth time:",
    "Official Time:",
    "Rectified Time:",
    "Place:",
    "Chart UID:",
    "Birthplace:",
    "Location:",
    "When/Where:",
    "Personal Transit (Transit → Natal)",
    "Daily Vibe",
    "(Short-term 1-3 day personal transits)",
    "Life Forecast",
    "(Longer-term and structural transits)",
)
CHART_DATA_INFO_LABEL_STYLE = f"font-weight: bold; color: {CHART_DATA_HIGHLIGHT_COLOR};"
CHART_DATA_POPOUT_HEADER_STYLE = "font-weight: 600;"
CHART_DATA_DND_SUBHEADER_BOLD = True
CHART_DATA_DND_SUBHEADER_NOTE_ITALIC = True
CHART_DATA_DND_SUBHEADER_NOTE_BOLD = False
DND_STAT_EARTHTONE_COLORS = {
    "STR": "#7b5b45",
    "DEX": "#8f7a5a",
    "CON": "#6e7f52",
    "INT": "#6a6d58",
    "WIS": "#7a6a4f",
    "CHA": "#8d5f4d",
}
CHART_INFO_SPECIES_HEADER_COLOR = CHART_DATA_HIGHLIGHT_COLOR
CHART_INFO_SPECIES_DESCRIPTION_ITALIC = True
CHART_INFO_EVIDENCE_LABEL_BOLD = True


def _run_collapsible_header_wiggle(toggle: QToolButton) -> None:
    """Animate a compact up/down wiggle on a clicked collapsible header."""
    origin = toggle.pos()
    previous_animation = getattr(toggle, "_collapsible_header_wiggle_animation", None)
    if previous_animation is not None:
        previous_animation.stop()
        previous_origin = getattr(toggle, "_collapsible_header_wiggle_origin", None)
        if isinstance(previous_origin, QPoint):
            toggle.move(previous_origin)
            origin = toggle.pos()
    toggle._collapsible_header_wiggle_origin = origin  # type: ignore[attr-defined]
    wiggle_offset = COLLAPSIBLE_SECTION_HEADER_WIGGLE_OFFSET_PX

    animation = QPropertyAnimation(toggle, b"pos", toggle)
    animation.setDuration(COLLAPSIBLE_SECTION_HEADER_WIGGLE_DURATION_MS)
    animation.setEasingCurve(QEasingCurve.InOutSine)
    animation.setStartValue(origin)
    half_wiggle_offset = max(1, abs(wiggle_offset) // 2)
    animation.setKeyValueAt(0.25, origin + QPoint(0, -wiggle_offset))
    animation.setKeyValueAt(0.50, origin + QPoint(0, wiggle_offset))
    animation.setKeyValueAt(0.75, origin + QPoint(0, -half_wiggle_offset))
    animation.setEndValue(origin)
    animation.finished.connect(
        lambda header_toggle=toggle, start_pos=origin: header_toggle.move(start_pos)
    )
    toggle._collapsible_header_wiggle_animation = animation  # type: ignore[attr-defined]
    animation.start()


def _install_collapsible_header_interactions(toggle: QToolButton, style_sheet: str) -> None:
    """Install the shared click-wiggle and autoscroll behavior on a collapsible header."""
    if not toggle.property("collapsible_header_wiggle_installed"):
        toggle.clicked.connect(
            lambda _checked=False, header_toggle=toggle: _run_collapsible_header_wiggle(
                header_toggle
            )
        )
        toggle.setProperty("collapsible_header_wiggle_installed", True)
    if not toggle.property("collapsible_header_autoscroll_installed"):
        toggle.toggled.connect(
            lambda checked=False, header_toggle=toggle: (
                _schedule_collapsible_section_autoscroll(header_toggle) if checked else None
            )
        )
        toggle.setProperty("collapsible_header_autoscroll_installed", True)


def _nearest_scroll_area(widget: QWidget) -> QScrollArea | None:
    """Return the nearest ancestor scroll area containing ``widget``."""
    parent = widget.parentWidget()
    while parent is not None:
        if isinstance(parent, QScrollArea):
            return parent
        parent = parent.parentWidget()
    return None


def _collapsible_section_for_toggle(toggle: QToolButton) -> QWidget | None:
    """Return the section widget controlled by a collapsible header toggle."""
    section = toggle.parentWidget()
    while section is not None and section.layout() is None:
        section = section.parentWidget()
    return section


def _scroll_collapsible_section_bottom_into_view(toggle: QToolButton) -> None:
    """Scroll a containing panel down until the expanded section bottom is visible."""
    if not toggle.isChecked():
        return

    section = _collapsible_section_for_toggle(toggle)
    if section is None:
        return

    scroll_area = _nearest_scroll_area(section)
    if scroll_area is None:
        return

    scroll_widget = scroll_area.widget()
    viewport = scroll_area.viewport()
    scrollbar = scroll_area.verticalScrollBar()
    horizontal_scrollbar = scroll_area.horizontalScrollBar()
    if scroll_widget is None or viewport is None or scrollbar is None:
        return
    if horizontal_scrollbar is not None:
        horizontal_scrollbar.setValue(horizontal_scrollbar.minimum())

    section_bottom_y = section.mapTo(scroll_widget, QPoint(0, section.height())).y()
    current_value = scrollbar.value()
    viewport_bottom_y = current_value + viewport.height()
    if section_bottom_y <= viewport_bottom_y:
        return

    target_value = section_bottom_y - viewport.height()
    scrollbar.setValue(
        max(current_value, min(target_value, scrollbar.maximum()))
    )


def _schedule_collapsible_section_autoscroll(toggle: QToolButton) -> None:
    """Defer autoscroll until expansion layouts and lazy content refreshes settle."""
    # These one-shot callbacks are cheap and bounded: immediate reveal,
    # post-layout passes, and delayed passes for lazy graph/content insertion.
    # Matplotlib canvases in the chart panels can change section height well
    # after the first Qt layout cycle, so keep this appwide behavior reusable
    # instead of adding panel-specific autoscroll code in app.py.
    for delay_ms in (0, 50, 120, 220, 420, 700, 950):
        QTimer.singleShot(
            delay_ms,
            lambda header_toggle=toggle: _scroll_collapsible_section_bottom_into_view(
                header_toggle
            ),
        )


def configure_share_export_icon_button(
    button: QAbstractButton,
    *,
    share_icon_path: str | None,
    tooltip: str,
    fallback_text: str = "↗",
) -> None:
    """Apply shared visual behavior for compact share/export icon buttons."""
    if share_icon_path:
        button.setIcon(QIcon(share_icon_path))
        button.setIconSize(QSize(*DATABASE_ANALYTICS_EXPORT_ICON_SIZE))
    else:
        button.setText(fallback_text)

    if hasattr(button, "setFlat"):
        button.setFlat(True)
    if isinstance(button, QToolButton):
        button.setAutoRaise(True)

    button.setFixedSize(*DATABASE_ANALYTICS_EXPORT_BUTTON_SIZE)
    apply_button_cursor(button)
    button.setToolTip(tooltip)


def set_collapsible_header_title(toggle: QToolButton, title: str) -> None:
    """Set the visible overlay title for a configured collapsible header."""
    # The visible title is rendered by the overlay label installed in
    # ``configure_collapsible_header_toggle``.  Keep the native QToolButton text
    # empty so Qt style hover painting cannot draw a second, centered copy of
    # the title over the left-aligned label.
    toggle.setText("")
    display_title = str(title).strip()
    if toggle.property("collapsibleHeaderLevel") == COLLAPSIBLE_HEADER_LEVEL_PARENT:
        display_title = display_title.upper()
    else:
        # Emoji are reserved for parent headers.  Strip emoji pictographs,
        # variation selectors, and joiners even when a legacy caller still
        # includes them in a subsection title.
        display_title = re.sub(
            r"[\U0001F000-\U0001FAFF\U00002600-\U000027BF\uFE0F\u200D]+",
            "",
            display_title,
        ).strip()
    toggle.setAccessibleName(display_title)
    title_label = getattr(toggle, "_collapsible_header_title_label", None)
    if isinstance(title_label, QLabel):
        title_label.setText(display_title)


class _CollapsibleHeaderHoverFilter(QObject):
    """Keep overlay header labels aligned while applying hover highlight."""

    def __init__(self, toggle: QToolButton, label: QLabel, base_color: str, font_size: float) -> None:
        super().__init__(toggle)
        self._label = label
        self._base_color = base_color
        self._font_size = font_size

    def _set_hovered(self, hovered: bool) -> None:
        color = CHART_DATA_HIGHLIGHT_COLOR if hovered else self._base_color
        self._label.setStyleSheet(
            "background: transparent; "
            f"color: {color}; "
            f"font-weight: bold; font-size: {self._font_size:g}px;"
        )

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() == QEvent.Enter:
            self._set_hovered(True)
        elif event.type() in (QEvent.Leave, QEvent.EnabledChange):
            self._set_hovered(False)
        return super().eventFilter(watched, event)


def configure_collapsible_header_toggle(
    toggle: QToolButton,
    *,
    title: str,
    expanded: bool,
    style_sheet: str,
    title_alignment: Qt.AlignmentFlag | Qt.Alignment = Qt.AlignLeft,
    hierarchy_level: str = COLLAPSIBLE_HEADER_LEVEL_PARENT,
    title_color: str | None = None,
) -> None:
    """Apply default shared behavior for collapsible/expandable section headers."""
    toggle.setCheckable(True)
    toggle.setChecked(expanded)
    toggle.setArrowType(Qt.NoArrow)
    toggle.setToolButtonStyle(Qt.ToolButtonTextOnly)
    toggle.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    if hierarchy_level not in {
        COLLAPSIBLE_HEADER_LEVEL_PARENT,
        COLLAPSIBLE_HEADER_LEVEL_SUBSECTION,
    }:
        raise ValueError(f"Unknown collapsible header hierarchy level: {hierarchy_level}")
    toggle.setProperty("collapsibleHeaderLevel", hierarchy_level)
    is_parent = hierarchy_level == COLLAPSIBLE_HEADER_LEVEL_PARENT
    font_size = (
        COLLAPSIBLE_PARENT_FONT_SIZE_PX if is_parent else COLLAPSIBLE_SUBSECTION_FONT_SIZE_PX
    )
    base_title_color = title_color or (
        COLLAPSIBLE_PARENT_TEXT_COLOR if is_parent else COLLAPSIBLE_SUBSECTION_TEXT_COLOR
    )
    text_align = "center" if title_alignment == Qt.AlignCenter else "left"
    toggle.setStyleSheet(
        f"{style_sheet} "
        f"QToolButton {{ color: transparent; text-align: {text_align}; }} "
        f"QToolButton:hover {{ color: transparent; text-align: {text_align}; }}"
    )
    toggle.setLayoutDirection(Qt.LeftToRight)

    title_label = QLabel(toggle)
    title_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
    title_label.setStyleSheet(
        "background: transparent; "
        f"color: {base_title_color}; "
        f"font-weight: bold; font-size: {font_size:g}px;"
    )
    title_layout = QHBoxLayout(toggle)
    left_margin = COLLAPSIBLE_HEADER_BASE_LEFT_PADDING_PX + (
        0 if is_parent else COLLAPSIBLE_SUBSECTION_EXTRA_INDENT_PX
    )
    title_layout.setContentsMargins(left_margin, 0, 6, 0)
    title_layout.setSpacing(0)
    if title_alignment == Qt.AlignCenter:
        title_layout.addStretch(1)
        title_layout.addWidget(title_label, 0, Qt.AlignCenter | Qt.AlignVCenter)
        title_layout.addStretch(1)
    else:
        title_layout.addWidget(title_label, 0, Qt.AlignLeft | Qt.AlignVCenter)
        title_layout.addStretch(1)
    toggle._collapsible_header_title_label = title_label  # type: ignore[attr-defined]
    hover_filter = _CollapsibleHeaderHoverFilter(toggle, title_label, base_title_color, font_size)
    toggle.installEventFilter(hover_filter)
    toggle._collapsible_header_hover_filter = hover_filter  # type: ignore[attr-defined]
    set_collapsible_header_title(toggle, title)
    _install_collapsible_header_interactions(toggle, style_sheet)


def configure_static_collapsible_header_label(label: QLabel, *, title: str) -> None:
    """Apply the shared left-aligned visual rule to non-collapsible section headers."""
    label.setText(title)
    label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    label.setStyleSheet(COLLAPSIBLE_SECTION_STATIC_HEADER_STYLE)


def apply_shared_dropdown_style(dropdown: QComboBox) -> None:
    """Force shared dropdown styling on a combo and its popup view.

    Dropdowns should expose their full option labels instead of replacing
    meaningful text with ellipses.  Let the closed combo and popup size to
    their contents, and disable item eliding in the popup view so short
    values such as Human Design profiles/channels remain readable.
    """
    dropdown.setStyleSheet(DEFAULT_DROPDOWN_STYLE)
    dropdown.setSizeAdjustPolicy(QComboBox.AdjustToContents)
    dropdown.setMinimumContentsLength(max(dropdown.minimumContentsLength(), 3))
    popup_view = QListView(dropdown)
    popup_view.setTextElideMode(Qt.ElideNone)
    popup_view.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    popup_view.setSizePolicy(QSizePolicy.MinimumExpanding, QSizePolicy.Preferred)
    popup_view.setStyleSheet(
        """
QListView {
    background-color: #1c1c1c;
    alternate-background-color: #1c1c1c;
    outline: 0;
}
QListView::viewport {
    background-color: #1c1c1c;
}
QListView::item {
    background-color: #1c1c1c;
    padding: 3px 2px;
    margin: 0px;
}
QListView::item:selected {
    background-color: #4f3f25;
    color: __CHART_DATA_HIGHLIGHT_COLOR__;
}
QListView::item:hover {
    background-color: #6a532d;
    color: #fff2d8;
}
QListView::item:checked {
    background-color: #4f3f25;
    color: __CHART_DATA_HIGHLIGHT_COLOR__;
}
QListView::item:checked:hover {
    background-color: #6a532d;
    color: #fff2d8;
}
QListView::indicator {
    width: 0px;
    height: 0px;
    margin: 0px;
    padding: 0px;
}
""".replace("__CHART_DATA_HIGHLIGHT_COLOR__", CHART_DATA_HIGHLIGHT_COLOR)
    )
    dropdown.setView(popup_view)


def apply_loud_selection_dropdown_menu(
    dropdown: QComboBox, *, default_value: str = "Any"
) -> None:
    """Apply the shared dropdown style and highlight a non-default selection."""
    apply_shared_dropdown_style(dropdown)
    dropdown.setStyleSheet(LOUD_SELECTION_DROPDOWN_MENU_STYLE)

    def update_loud_selection(value: str) -> None:
        is_loud = value != default_value
        if dropdown.property("loudSelection") == is_loud:
            return
        dropdown.setProperty("loudSelection", is_loud)
        dropdown.style().unpolish(dropdown)
        dropdown.style().polish(dropdown)
        dropdown.update()

    dropdown.currentTextChanged.connect(update_loud_selection)
    update_loud_selection(dropdown.currentText())


def set_dropdown_item_text_color(dropdown: QComboBox, item_index: int, color: str) -> None:
    """Apply a reusable foreground color to one dropdown option."""
    dropdown.setItemData(item_index, QColor(color), Qt.ForegroundRole)


# About dialog typography/color hierarchy (aligned to Database View middle panel palette).
ABOUT_DIALOG_INTRO_STYLE = f"font-weight: 700; color: {MIDDLE_PANEL_ACCENT_COLOR};"
ABOUT_DIALOG_SUBHEADER_COLOR = CHART_DATA_HIGHLIGHT_COLOR
ABOUT_DIALOG_ACCENT_BUTTON_COLOR = "#7a4cd6"
ABOUT_DIALOG_QUESTION_COLOR = "#d6b15a"
ABOUT_DIALOG_MARKDOWN_STYLESHEET = f"""
h1 {{
    color: {MIDDLE_PANEL_ACCENT_COLOR};
    font-weight: 700;
}}
h2 {{
    color: {ABOUT_DIALOG_ACCENT_BUTTON_COLOR};
    font-weight: 650;
}}
h3, h4, h5, h6 {{
    color: {MIDDLE_PANEL_ACCENT_COLOR};
    font-weight: 600;
}}
.about-question {{
    color: {ABOUT_DIALOG_QUESTION_COLOR};
    font-weight: 650;
}}
.about-answer {{
    color: #ffffff;
    font-weight: 600;
}}
.about-major-header {{
    color: {ABOUT_DIALOG_ACCENT_BUTTON_COLOR};
    font-weight: 650;
}}
.about-subheader {{
    color: {ABOUT_DIALOG_SUBHEADER_COLOR};
    font-weight: 650;
}}
"""

# Standardized Natal Chart View chart layout/style references.
STANDARD_NCV_HORIZONTAL_BAR_CHART = {
    "background": "#111111",
    "spine_color": "#444444",
    "x_tick_color": "#f5f5f5", #white-ish
    "y_tick_color": "#f5f5f5", #white-ish
    "x_tick_label_rotation": 90,
    "x_tick_label_size": 7,
    "y_tick_label_size": 8,
    "x_tick_pad": 2,
    "x_margin": 0.03,
    "left": 0.18, #padding; keeps 5+ character y-axis tick labels inside the matplotlib canvas
    "bottom": 0.20, #padding
    "top": 0.92, #padding
    "right": 0.96, #padding
    "show_vertical_tick_labels": True,
    "show_info_icon": False,
}

STANDARD_NCV_PIE_CHART = {
    "start_angle": 90,
    "wedge_edge_color": "#111111",
    "legend_loc": "upper center",
    "legend_anchor": (0.5, -0.08),
    "legend_label_color": "#f5f5f5", #white-ish
    "legend_font_size": 8,
    "legend_label_format": "{percent:.0f}% {label}",
    "legend_ncol": 2,
    "subplots_adjust": {"left": 0.12, "right": 0.88, "bottom": 0.26, "top": 0.92},
}

PLANET_DYNAMICS_BAR_COLORS = {
    "antagonizing": "#b30000",  # stress/friction red
    "enabling": "#6666ff",      # chill vibes violet/blue
    "escalating": "#ffff00",    # amplifying yellow
}

STANDARD_NCV_POPOUT_LAYOUT = {
    "window_min_size": (720, 540),
    "content_margins": (12, 12, 12, 12),
    "chart_stretch": 2,
    "info_stretch": 1,
    "info_placeholder": "ⓘ Click a label to view detailed information.",
}
