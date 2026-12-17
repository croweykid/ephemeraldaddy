from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from ephemeraldaddy.gui.features.popouts import human_design_timeline as timeline


@pytest.mark.parametrize("unknown,retcon,expected,expanded", [
    (True, False, 720, True),
    (True, True, 375, False),
    (False, False, 495, False),
    (False, True, 375, False),
])
def test_initial_time_and_visibility(unknown, retcon, expected, expanded):
    chart = SimpleNamespace(
        birthtime_unknown=unknown, retcon_time_used=retcon,
        retcon_hour=6, retcon_minute=15, dt=datetime(2000, 1, 1, 8, 15),
    )
    assert timeline.initial_minute(chart) == expected
    assert timeline.timeline_expanded_by_default(chart) is expanded


def test_exact_gradient_anchors():
    assert timeline.timeline_color(0) == "#213a4f"
    assert timeline.timeline_color(720) == "#96640f"
    assert timeline.timeline_color(1439) == "#6d0f96"
    assert timeline.timeline_color(360) not in ("#213a4f", "#96640f")


def test_preview_never_mutates_source_chart(monkeypatch):
    dt = datetime(2000, 1, 1, 12, tzinfo=timezone.utc)
    chart = SimpleNamespace(dt=dt, dt_local=dt, retcon_time_used=True)
    monkeypatch.setattr(timeline, "_sampling_timezone", lambda *_: timezone.utc)
    monkeypatch.setattr(timeline, "build_human_design_result", lambda chart: chart.dt)
    variant, result = timeline.preview_at_minute(chart, 1439)
    assert variant is not chart and result.hour == 23 and result.minute == 59
    assert not variant.retcon_time_used
    assert chart.dt == dt and chart.retcon_time_used


def test_nonexistent_dst_time_is_not_silently_shifted(monkeypatch):
    from zoneinfo import ZoneInfo

    zone = ZoneInfo("America/New_York")
    chart = SimpleNamespace(dt=datetime(2024, 3, 10, 12, tzinfo=zone))
    monkeypatch.setattr(timeline, "_sampling_timezone", lambda *_: zone)
    with pytest.raises(ValueError, match="does not exist"):
        timeline.preview_at_minute(chart, 150)


def test_repeated_dst_time_uses_earlier_occurrence(monkeypatch):
    from zoneinfo import ZoneInfo

    zone = ZoneInfo("America/New_York")
    chart = SimpleNamespace(dt=datetime(2024, 11, 3, 12, tzinfo=zone))
    monkeypatch.setattr(timeline, "_sampling_timezone", lambda *_: zone)
    monkeypatch.setattr(timeline, "build_human_design_result", lambda variant: variant.dt)
    variant, result = timeline.preview_at_minute(chart, 90)
    assert result.fold == 0
    assert result.astimezone(timezone.utc).hour == 5


def test_range_midpoint_is_not_cached_as_noon():
    dt = datetime(2000, 1, 1, 3, tzinfo=timezone.utc)
    chart = SimpleNamespace(
        dt=dt, birthtime_unknown=True, retcon_time_used=False,
        rectification_range_used=True,
    )
    result = SimpleNamespace(birth_utc=dt)
    assert timeline.initial_minute(chart) == 720
    assert timeline.original_result_minute(chart, result) == 180
    assert timeline.initial_preview_cache(chart, result) == {}


def test_actual_noon_is_reusable():
    dt = datetime(2000, 1, 1, 12, tzinfo=timezone.utc)
    chart = SimpleNamespace(dt=dt, birthtime_unknown=True, retcon_time_used=False)
    result = SimpleNamespace(birth_utc=dt)
    assert timeline.initial_preview_cache(chart, result) == {720: (chart, result)}


@pytest.mark.parametrize("opened,unknown,hypothetical,expected", [
    (True, True, False, False),
    (True, True, True, False),
    (True, False, True, False),
    (True, False, False, False),
    (False, True, False, True),
    (False, False, True, True),
    (False, False, False, False),
])
def test_timeline_open_disables_uncertainty_animation(opened, unknown, hypothetical, expected):
    assert timeline.should_animate_uncertainty(
        timeline_open=opened, birthtime_unknown=unknown, hypothetical=hypothetical,
    ) is expected


@pytest.mark.parametrize("displayed,completed,requested,expected", [
    (720, 750, 800, True),
    (800, 750, 720, True),
    (720, 810, 800, False),
    (720, 700, 800, False),
    (800, 850, 720, False),
    (800, 800, 720, False),
])
def test_intermediate_preview_must_advance_toward_current_target(displayed, completed, requested, expected):
    assert timeline.preview_progresses_toward_target(displayed, completed, requested) is expected


def test_render_key_ignores_line_changes_but_not_visual_activation_changes():
    result = SimpleNamespace(
        personality_activations=[SimpleNamespace(gate=10, line=1)],
        design_activations=[SimpleNamespace(gate=20, line=3)],
        defined_centers={"G", "Throat"},
    )
    key = timeline.bodygraph_render_key(result, set(), set())
    result.personality_activations[0].line = 2
    assert timeline.bodygraph_render_key(result, set(), set()) == key
    assert timeline.bodygraph_render_key(result, {10}, set()) != key
    result.defined_centers = {"G"}
    assert timeline.bodygraph_render_key(result, set(), set()) != key


def test_popout_title_includes_chart_name():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "ephemeraldaddy/gui/app.py").read_text()
    assert 'dialog.setWindowTitle(f"🪐Human Design — {source_chart.name}")' in source
