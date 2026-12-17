"""Human Design gate-line fixings appear on the gate-line tokens themselves."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from ephemeraldaddy.analysis.human_design import (
    _build_hd_positions_lines,
    _build_hd_uncertain_time_variant_lines,
    _hd_activation_body_display_label,
    _hd_gate_line_fixing_prefix,
    _render_clickable_gate_line_summary,
    hd_line_fixing_for_activation,
)
from ephemeraldaddy.core.human_design_system import HDActivation


def _utf16_slice(text, entry):
    encoded = text.encode("utf-16-le")
    return encoded[2 * entry["span_start"]:2 * entry["span_end"]].decode("utf-16-le")


def _activation(body: str, gate: int, line: int) -> HDActivation:
    return HDActivation(
        body=body,
        side="personality",
        longitude=12.5,
        gate=gate,
        line=line,
        color=3,
        tone=2,
        base=1,
        style="black",
    )


def test_fixing_prefixes_are_symmetric_and_other_lines_unmarked():
    exalted = _activation("Moon", 1, 1)
    detriment = _activation("Uranus", 1, 1)
    neutral = _activation("Sun", 1, 1)
    assert hd_line_fixing_for_activation(exalted) == "exaltation"
    assert hd_line_fixing_for_activation(detriment) == "detriment"
    assert hd_line_fixing_for_activation(neutral) is None
    assert _hd_gate_line_fixing_prefix("exaltation") == "↑"
    assert _hd_gate_line_fixing_prefix("detriment") == "↓"
    assert _hd_gate_line_fixing_prefix(None) == ""


def test_positions_gate_line_prefixes_and_click_spans():
    activations = (
        _activation("Moon", 1, 1),
        _activation("Uranus", 1, 1),
        _activation("Sun", 1, 1),
    )
    result = SimpleNamespace(personality_activations=activations, design_activations=())
    rows, info_map = _build_hd_positions_lines(result)

    for body, expected in (("Moon", "↑1.1"), ("Uranus", "↓1.1"), ("Sun", "1.1")):
        activation = next(a for a in activations if a.body == body)
        body_label = _hd_activation_body_display_label(activation)
        row_index = next(i for i, line in enumerate(rows) if line.startswith(body_label + " "))
        row = rows[row_index]
        assert expected in row
        if body == "Uranus":
            assert "P. ↓Uranus" not in row
            assert "P. ↓ Uranus" not in row
        gate_entries = [
            e for e in info_map[row_index]
            if e["kind"] == "hd_gate_line" and "icon_index" not in e
        ]
        assert len(gate_entries) == 1
        entry = gate_entries[0]
        assert _utf16_slice(row, entry) == "1.1"
        assert (entry["gate"], entry["line"]) == (1, 1)
        color_entries = [e for e in info_map[row_index] if e["kind"] == "hd_color"]
        assert color_entries
        assert _utf16_slice(row, color_entries[0]) == "3"


def test_gates_and_lines_summary_prefixes_detriment_and_preserves_click_targets():
    activations = (
        _activation("Moon", 1, 1),  # exalted
        _activation("Mars", 1, 2),  # detriment
        _activation("Sun", 1, 3),  # no fixing
    )
    assert hd_line_fixing_for_activation(activations[1]) == "detriment"
    rows, info_map = _render_clickable_gate_line_summary(
        {(1, 1), (1, 2), (1, 3)},
        activations,
    )
    assert rows == ["↑1.1, ↓1.2, 1.3"]
    entries = info_map[0]
    assert [(e["gate"], e["line"]) for e in entries] == [(1, 1), (1, 2), (1, 3)]
    for entry in entries:
        actual = rows[0][entry["span_start"]:entry["span_end"]]
        assert actual == f'{entry["gate"]}.{entry["line"]}'


def test_body_dignities_and_hd_gate_line_fixings_are_independent():
    """The example's zodiac markers and gate-line markers must coexist."""
    from ephemeraldaddy.analysis.human_design import (
        _hd_activation_body_dignity_prefix,
        _hd_activation_body_display_label,
    )

    samples = [
        # side, body, longitude, gate, line, body prefix, line prefix
        ("personality", "Earth", 47.787, 2, 5, "👑", "↓"),
        ("personality", "Jupiter", 258.007, 26, 2, "👑", ""),
        ("personality", "Pluto", 239.995, 14, 6, "👑", ""),
        ("design", "Sun", 139.787, 4, 1, "👑", ""),
        ("design", "Mercury", 155.277, 59, 6, "↑", "↓"),
        ("design", "Jupiter", 245.692, 34, 6, "👑", "↓"),
        ("design", "Pluto", 237.822, 14, 4, "👑", ""),
        ("design", "Mars", 193.729, 48, 5, "", "↑"),
        ("design", "Venus", 137.580, 7, 5, "", "↑"),
    ]
    activations = [
        HDActivation(
            body=body,
            side=side,
            longitude=longitude,
            gate=gate,
            line=line,
            color=4,
            tone=1,
            base=2,
            style="black" if side == "personality" else "red",
        )
        for side, body, longitude, gate, line, body_prefix, line_prefix in samples
    ]
    result = SimpleNamespace(
        personality_activations=tuple(a for a in activations if a.side == "personality"),
        design_activations=tuple(a for a in activations if a.side == "design"),
    )
    rows, info_map = _build_hd_positions_lines(result)

    for activation, sample in zip(activations, samples):
        side, body, longitude, gate, line, body_prefix, line_prefix = sample
        alias = "P." if side == "personality" else "D."
        expected_body = f"{alias} {body_prefix}{body}"
        expected_line = f"{line_prefix}{gate}.{line}"
        assert _hd_activation_body_dignity_prefix(activation) == body_prefix
        assert _hd_activation_body_display_label(activation) == expected_body
        row_idx = next(i for i, rendered in enumerate(rows) if rendered.startswith(expected_body + " "))
        rendered = rows[row_idx]
        assert expected_line in rendered
        assert rendered.count(expected_body) == 1
        gate_entries = [
            item for item in info_map[row_idx]
            if item["kind"] == "hd_gate_line" and "icon_index" not in item
        ]
        assert len(gate_entries) == 1
        entry = gate_entries[0]
        assert _utf16_slice(rendered, entry) == f"{gate}.{line}"


def test_body_column_padding_accounts_for_crown_emoji_width():
    from ephemeraldaddy.analysis.human_design import (
        _hd_display_cell_width,
        _hd_pad_display_column,
    )

    names = ["P. 👑Earth", "D. 👑Jupiter", "D. ↑Mercury", "P. Saturn"]
    width = max(_hd_display_cell_width(name) for name in names)
    padded = [_hd_pad_display_column(name, width) for name in names]
    assert len({_hd_display_cell_width(value) for value in padded}) == 1
    assert _hd_display_cell_width("P. 👑Earth") == len("P. 👑Earth") + 1


def _crowned_and_plain_position_rows():
    # Include the same gate-line digits in the degree column to ensure the
    # metadata describes the actual G/L column, not an earlier occurrence.
    crowned = replace(_activation("Earth", 2, 5), longitude=47.787)
    plain = replace(_activation("Mars", 2, 5), longitude=192.5)
    result = SimpleNamespace(personality_activations=(crowned, plain), design_activations=())
    rows, info_map = _build_hd_positions_lines(result)
    return [(rows[index], entries) for index, entries in info_map.items()]


def _crowned_uncertain_rows():
    earth = replace(_activation("Earth", 2, 5), longitude=47.787)

    def result(activation):
        return SimpleNamespace(personality_activations=(activation,), design_activations=())

    variants = (
        result(replace(earth, longitude=29.9, gate=1, line=4, color=2, tone=1, base=3)),
        result(earth),
        result(earth),
    )
    rows, info_map = _build_hd_uncertain_time_variant_lines(result(earth), variants)
    return [(rows[index], entries) for index, entries in info_map.items()]


def _expected_click_token(entry, row):
    if "icon_index" in entry:
        return "ⓘ"
    kind = entry["kind"]
    if kind == "hd_position_body":
        return row.split("  ", 1)[0]
    if kind == "sign_keyword":
        return entry["sign"]
    if kind == "hd_gate_line":
        return f'{entry["gate"]}.{entry["line"]}'
    return str(entry[{"hd_color": "color", "hd_tone": "tone", "hd_base": "base"}[kind]])


@pytest.mark.parametrize("build_rows", [_crowned_and_plain_position_rows, _crowned_uncertain_rows])
def test_position_click_metadata_uses_utf16_offsets(build_rows):
    rows = build_rows()
    assert any("👑" in row for row, _ in rows)
    for row, entries in rows:
        kinds = {entry["kind"] for entry in entries}
        assert {"sign_keyword", "hd_gate_line", "hd_color", "hd_tone", "hd_base"} <= kinds
        for entry in entries:
            assert _utf16_slice(row, entry) == _expected_click_token(entry, row)
            if "icon_index" in entry:
                assert entry["icon_index"] == entry["span_start"]
                assert entry["icon_index"] == len(row[:row.index("ⓘ")].encode("utf-16-le")) // 2
            elif entry["kind"] == "hd_gate_line" and "192.500" in row:
                assert entry["span_start"] > row.index("°")


@pytest.mark.parametrize("build_rows", [_crowned_and_plain_position_rows, _crowned_uncertain_rows])
def test_position_click_metadata_matches_real_qtextcursor(build_rows, monkeypatch):
    qt_gui = pytest.importorskip("PySide6.QtGui")
    qt_widgets = pytest.importorskip("PySide6.QtWidgets")
    # QTextDocument can consult the font database, so retain a GUI application
    # even when running the test on a display-less CI host.
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = qt_widgets.QApplication.instance() or qt_widgets.QApplication([])
    for row, entries in build_rows():
        document = qt_gui.QTextDocument()
        document.setPlainText(row)
        cursor = qt_gui.QTextCursor(document)
        for entry in entries:
            expected = _expected_click_token(entry, row)
            cursor.setPosition(entry["span_start"])
            assert cursor.positionInBlock() == entry["span_start"]
            cursor.setPosition(entry["span_end"], qt_gui.QTextCursor.MoveMode.KeepAnchor)
            assert cursor.positionInBlock() == entry["span_end"]
            assert cursor.selectedText() == expected
            # A cursor at the last character is still inside the half-open span.
            cursor.setPosition(entry["span_end"])
            assert cursor.movePosition(qt_gui.QTextCursor.MoveOperation.PreviousCharacter)
            assert entry["span_start"] <= cursor.positionInBlock() < entry["span_end"]
