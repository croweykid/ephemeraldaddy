from types import SimpleNamespace

from matplotlib.figure import Figure
import pytest

from ephemeraldaddy.gui.features.popouts.human_design_plot import (
    classify_noon_gate_certainty,
    draw_human_design_chart,
    gate_pulse_alpha, possible_center_definitions, pulse_artist_alpha,
)


def test_certainty_reuses_time_sensitivity_summary():
    scan = SimpleNamespace(warnings=[], sample_count=49, human_design={
        "gates": {"always": ["10"], "sometimes": ["20", "34"], "sample_count": 49}
    })
    assert classify_noon_gate_certainty({10, 20}, scan) == ({20}, {34}, True)
    assert classify_noon_gate_certainty({10, 57}, scan) == ({10, 57}, set(), False)
    scan.warnings = ["12:30 Human Design skipped"]
    assert classify_noon_gate_certainty({10, 20}, scan) == ({10, 20}, set(), False)
    assert classify_noon_gate_certainty({10}, None) == ({10}, set(), False)


def test_pulse_has_four_second_smooth_cycle():
    assert gate_pulse_alpha(0) == pytest.approx(.95)
    assert gate_pulse_alpha(1000) == pytest.approx(.475)
    assert gate_pulse_alpha(2000) == pytest.approx(0)
    assert gate_pulse_alpha(4000) == pytest.approx(.95)


def test_only_possible_active_segments_pulse_including_dual_activations():
    result = SimpleNamespace(
        personality_activations=(), design_activations=(), defined_centers=set(),
    )
    figure = Figure()
    kwargs = dict(
        chart_theme_colors={"background": "#222222", "spine": "#444444"},
        personality_gate_set_override={10, 20},
        design_gate_set_override={20},
    )
    assert draw_human_design_chart(figure, result, **kwargs) == []
    pulsing = draw_human_design_chart(figure, result, possible_gates={20, 57}, **kwargs)
    assert len(pulsing) >= 2
    assert {line.get_gid() for line in pulsing} == {"gate-segment:20"}
    for line in pulsing:
        line.set_alpha(0)
    steady = [line for line in figure.axes[0].lines if line.get_gid() == "gate-segment:10"]
    assert steady and all(line.get_alpha() == .95 for line in steady)


def test_app_delegates_bodygraph_to_canonical_popout():
    from pathlib import Path

    app = (Path(__file__).resolve().parents[1] / "ephemeraldaddy/gui/app.py").read_text()
    assert "chart_container = HumanDesignBodygraph(" in app
    assert "classify_noon_gate_certainty(" not in app
    assert "def _pulse_possible_gates(" not in app
    assert "def _on_bodygraph_hover(" not in app


def test_center_certainty_allows_no_always_defined_centers():
    scan = SimpleNamespace(warnings=[], sample_count=49, human_design={
        "centers": {"always": [], "sometimes": ["Head", "Ajna"], "sample_count": 49}
    })
    assert possible_center_definitions({"Head"}, scan) == {"Head", "Ajna"}
    assert possible_center_definitions({"Head"}, None) == {"Head"}


def test_variable_centers_pulse_without_animating_definite_centers_or_labels():
    result = SimpleNamespace(
        personality_activations=(), design_activations=(), defined_centers={"Head", "Root"},
    )
    figure = Figure()
    artists = draw_human_design_chart(
        figure, result, chart_theme_colors={"background": "#222222", "spine": "#444444"},
        possible_centers={"Head", "Ajna"},
    )
    by_gid = {artist.get_gid(): artist for artist in artists}
    assert set(by_gid) == {"center-definition:Head", "center-possible-outline:Ajna"}
    assert pulse_artist_alpha(by_gid["center-definition:Head"], 0) == pytest.approx(1)
    assert pulse_artist_alpha(by_gid["center-definition:Head"], 2000) == pytest.approx(0)
    assert pulse_artist_alpha(by_gid["center-possible-outline:Ajna"], 0) == pytest.approx(.45)
    assert by_gid["center-possible-outline:Ajna"].get_facecolor()[-1] == 0
    assert all(text.get_gid() not in by_gid for text in figure.axes[0].texts)
