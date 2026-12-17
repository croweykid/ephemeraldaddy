"""Read-only, local-clock Human Design previews and timeline colors."""
from __future__ import annotations

from copy import copy
from typing import TYPE_CHECKING

from ephemeraldaddy.analysis.human_design import build_human_design_result
from ephemeraldaddy.core.human_design_system import (
    HumanDesignResult, _effective_human_design_datetime,
)
from ephemeraldaddy.gui.features.chart_editor.time_sensitivity.hourly_scan import (
    _sampling_timezone, _valid_local_candidates,
)

if TYPE_CHECKING:
    from ephemeraldaddy.core.chart import Chart

DAY_END = 1439
NOON = 720
COLOR_STOPS = ((0, (33, 58, 79)), (NOON, (150, 100, 15)), (DAY_END, (109, 15, 150)))


def timeline_expanded_by_default(chart: Chart) -> bool:
    return bool(chart.birthtime_unknown and not chart.retcon_time_used)


def should_animate_uncertainty(*, timeline_open: bool, birthtime_unknown: bool,
                               hypothetical: bool) -> bool:
    """An open timeline is a concrete snapshot, not a certainty visualization."""
    return not timeline_open and (birthtime_unknown or hypothetical)


def preview_progresses_toward_target(displayed: int, completed: int, requested: int) -> bool:
    """Only show intermediate work that advances toward the current target."""
    return displayed < completed < requested or requested < completed < displayed


def bodygraph_render_key(result: HumanDesignResult, possible_gates: set[int],
                         possible_centers: set[str]) -> tuple[frozenset, ...]:
    """Visual identity; line/profile changes alone do not change graph geometry."""
    return (
        frozenset(a.gate for a in result.personality_activations),
        frozenset(a.gate for a in result.design_activations),
        frozenset(result.defined_centers),
        frozenset(possible_gates),
        frozenset(possible_centers),
    )


def initial_minute(chart: Chart) -> int:
    if chart.retcon_time_used and chart.retcon_hour is not None and chart.retcon_minute is not None:
        return int(chart.retcon_hour) * 60 + int(chart.retcon_minute)
    if chart.birthtime_unknown:
        return NOON
    return chart.dt.hour * 60 + chart.dt.minute


def original_result_minute(chart: Chart, result: HumanDesignResult) -> int:
    """Use the actual HD result instant, not the slider's preferred initial time."""
    effective = _effective_human_design_datetime(chart)
    local = result.birth_utc.astimezone(effective.tzinfo)
    return local.hour * 60 + local.minute


def initial_preview_cache(chart: Chart, result: HumanDesignResult) -> dict[int, tuple[Chart, HumanDesignResult]]:
    """Never assign a midpoint (or another effective time) to the noon key."""
    minute = initial_minute(chart)
    return {minute: (chart, result)} if original_result_minute(chart, result) == minute else {}


def time_label(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


def timeline_color(minute: int) -> str:
    minute = max(0, min(DAY_END, minute))
    left, right = COLOR_STOPS[:2] if minute <= NOON else COLOR_STOPS[1:]
    fraction = (minute - left[0]) / (right[0] - left[0])
    rgb = tuple(round(a + (b - a) * fraction) for a, b in zip(left[1], right[1]))
    return "#" + "".join(f"{value:02x}" for value in rgb)


def preview_at_minute(chart: Chart, minute: int) -> tuple[Chart, HumanDesignResult]:
    """Calculate only HD, using the hourly scan's local-time/DST rules.

    This copy is a Human Design input, not a recalculated natal chart.
    No original chart fields, saved metadata, or house state are mutated.
    """
    if not 0 <= minute <= DAY_END:
        raise ValueError("Preview time outside the birth day.")
    source_dt = chart.dt
    timezone = _sampling_timezone(chart, source_dt)
    naive = source_dt.replace(hour=minute // 60, minute=minute % 60,
                              second=0, microsecond=0, tzinfo=None)
    if timezone is None:
        raise ValueError("Birth timezone unavailable.")
    candidates = _valid_local_candidates(naive, timezone)
    if not candidates:
        raise ValueError(f"{time_label(minute)} does not exist in the birth timezone.")
    variant = copy(chart)
    # The established fine-tune default for repeated local times is earlier.
    variant.dt = candidates[0]
    variant.dt_local = candidates[0]
    variant.retcon_time_used = False
    return variant, build_human_design_result(variant)
