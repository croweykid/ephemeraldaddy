"""Three-Lilith aggregate scoring must match a single-apogee projection."""
from types import SimpleNamespace

import pytest

from ephemeraldaddy.core import chart_metrics as metrics
from ephemeraldaddy.analysis import body_dynamics_reworked as dynamics
from ephemeraldaddy.core.body_identity import canonicalize_semantic_body_name
from ephemeraldaddy.core.lilith_mode import (
    LILITH_MODES, filter_lilith_aspects, visible_lilith_positions,
)


def chart():
    return SimpleNamespace(
        birthtime_unknown=False, houses=[float(i * 30) for i in range(12)],
        positions={"Mean Lilith": 15., "Osculating Lilith": 45.,
                   "Natural Lilith": 75., "Sun": 165., "Moon": 105.},
        aspects=[{"p1": body, "p2": "Sun", "type": "trine", "delta": 0.}
                 for body in LILITH_MODES],
    )


@pytest.mark.parametrize("mode", LILITH_MODES)
@pytest.mark.parametrize("unknown", [False, True])
def test_single_apogee_projection(mode, unknown):
    whole = chart()
    whole.birthtime_unknown = unknown
    projected = chart()
    projected.birthtime_unknown = unknown
    projected.positions = visible_lilith_positions(projected.positions, mode)
    projected.aspects = filter_lilith_aspects(projected.aspects, mode)
    for fn in (metrics.calculate_dominant_sign_weights,
               metrics.calculate_dominant_planet_weights,
               metrics.calculate_dominant_house_weights,
               metrics.calculate_sign_prevalence_counts,
               metrics.calculate_house_prevalence_counts,
               metrics.calculate_modal_prevalence_counts,
               metrics.calculate_element_prevalence_counts,
               dynamics.calculate_planet_condition_weights):
        assert fn(whole, lilith_mode=mode) == pytest.approx(fn(projected, lilith_mode=mode))
    assert len(whole.positions) == 5
    weights = metrics.calculate_dominant_planet_weights(whole, lilith_mode=mode)
    assert set(weights).intersection(LILITH_MODES) == {mode}


@pytest.mark.parametrize("alias", ["Lilith", "Llilith", "True Lilith", "lilith"])
def test_legacy_identity_is_permanent(alias):
    assert canonicalize_semantic_body_name(alias) == "Osculating Lilith"
    assert canonicalize_semantic_body_name("Mean Lilith") == "Mean Lilith"


def test_prediction_context_token_tracks_mode_without_remapping_explicit_identity():
    from ephemeraldaddy.analysis.prediction_context import _chart_context_token
    from ephemeraldaddy.analysis.weighted_chart_predictor import normalize_factor_value
    candidate = chart()
    assert _chart_context_token(candidate, lilith_mode="Mean Lilith") != _chart_context_token(
        candidate, lilith_mode="Osculating Lilith")
    assert normalize_factor_value("Lilith") == "Osculating Lilith"
    assert normalize_factor_value("Llilith") == "Osculating Lilith"
    assert normalize_factor_value("Mean Lilith") == "Mean Lilith"
