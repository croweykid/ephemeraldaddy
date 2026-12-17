"""Source guards for the default dark tab and menu states."""
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
STYLE_SOURCE = ROOT / "ephemeraldaddy/gui/style.py"
APP_SOURCE = ROOT / "ephemeraldaddy/gui/app.py"


def _rules(source, *, fstring=False):
    if fstring:
        source = source.replace("{{", "{").replace("}}", "}")
        # Theme tokens are values, not QSS rule delimiters.
        source = re.sub(r"\{(COLOR_[A-Z_]+)\}", r"\1", source)
    rules = {}
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]+)\}", source):
        properties = dict(
            (key.strip(), value.strip())
            for key, value in (
                part.split(":", 1) for part in body.split(";") if part.strip()
            )
        )
        for selector in selectors.split(","):
            rules[selector.strip()] = properties
    return rules


def test_global_dark_theme_explicitly_styles_native_tab_subcontrols():
    source = STYLE_SOURCE.read_text()
    theme = source.split('APPWIDE_DARK_THEME_STYLESHEET = f"""', 1)[1].split('"""', 1)[0]
    # Restrict parsing to the tab rules, independently of unrelated f-string tokens.
    tab_source = theme[theme.index("QTabWidget::pane"):theme.index("QLineEdit, QDateEdit")]
    rules = _rules(tab_source, fstring=True)
    expected = {
        "QTabWidget::pane": ("COLOR_BG_PANEL", None),
        "QTabBar::tab": ("COLOR_BG_SURFACE", "COLOR_TEXT_SECONDARY"),
        "QTabBar::tab:hover": ("COLOR_BG_ELEVATED", "COLOR_TEXT_PRIMARY"),
        "QTabBar::tab:selected": ("COLOR_BG_PANEL", "COLOR_ACCENT_PRIMARY"),
        "QTabBar::tab:disabled": ("COLOR_BG_SURFACE", "COLOR_TEXT_MUTED"),
    }
    for selector, (background, foreground) in expected.items():
        assert rules[selector]["background-color"] == background
        if foreground is not None:
            assert rules[selector]["color"] == foreground
    assert rules["QTabWidget::pane"]["border"] == "1px solid COLOR_BORDER_SUBTLE"
    assert rules["QTabBar::tab"]["border"] == "1px solid COLOR_BORDER_SUBTLE"
    assert rules["QTabBar::tab:selected"]["border-color"] == "COLOR_ACCENT_PRIMARY"
    assert list(rules).index("QTabBar::tab:selected") > list(rules).index("QTabBar::tab:hover")
    assert list(rules).index("QTabBar::tab:disabled") > list(rules).index("QTabBar::tab:selected")


def test_tab_defaults_are_installed_appwide_not_only_in_settings():
    source = APP_SOURCE.read_text()
    start = source.index("def _apply_global_dropdown_and_menu_styles")
    end = source.index("\ndef ", start + 1)
    installer = source[start:end]
    assert "APPWIDE_DARK_THEME_STYLESHEET" in installer
    assert "WINDOW_CHROME_MENU_STYLE" in installer
    assert "app.setStyleSheet(" in installer


def test_parent_menu_selection_and_open_state_match_dropdown():
    source = STYLE_SOURCE.read_text()
    menu = source.split('WINDOW_CHROME_MENU_STYLE = """', 1)[1].split('"""', 1)[0]
    rules = _rules(menu)
    expected = {"background-color": "#6a532d", "color": "#fff2d8"}
    assert rules["QMenuBar::item:selected"] == expected
    assert rules["QMenuBar::item:pressed"] == expected
    assert rules["QMenu::item:selected"] == expected
