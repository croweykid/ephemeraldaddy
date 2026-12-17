"""Regression coverage for the disposable legacy Trait reconstruction tool."""
from datetime import date

import pytest

from ephemeraldaddy.analysis.legacy_trait_reconstruction import (
    historical_roster, solve_cohorts,
)


def row(uid, added, placeholder=False, chart_type=None):
    result = [None] * 31
    result[1] = uid
    result[6] = added
    result[14] = chart_type
    result[15] = placeholder
    result[30] = uid
    return result


def test_historical_cutoff_inclusive_and_excludes_unknown_dates_and_placeholders():
    roster, unknown = historical_roster([
        row("A", "2026-09-07T12:00:00"),
        row("B", "2026-09-08T23:59:00"),
        row("C", "2026-09-09"),
        row("D", ""),
        row("E", "2026-09-01", True),
    ], date(2026, 9, 8))
    assert roster == {"A": "A", "B": "B"}
    assert unknown == 1


def test_solver_recovers_known_exact_cardinality_cohort():
    pytest.importorskip("scipy.optimize")
    matrix = [[1, 0, 1], [0, 1, 1], [0, 0, 0], [1, 1, 0]]
    solutions, _ = solve_cohorts(matrix, [50, 50, 100], 2, max_solutions=1)
    assert solutions[0]["indices"] == (0, 1)
    assert solutions[0]["rounding_consistent"] == 3
    assert solutions[0]["mean_abs_error_pp"] == 0


def test_solver_reports_distinct_alternatives_not_membership_probabilities():
    pytest.importorskip("scipy.optimize")
    solutions, _ = solve_cohorts([[1], [1], [0]], [100], 1, max_solutions=3)
    assert {s["indices"] for s in solutions[:2]} == {(0,), (1,)}
    assert len({s["indices"] for s in solutions}) == len(solutions)
    assert solutions[-1]["mean_abs_error_pp"] == 100


def test_solver_respects_required_uid_position():
    pytest.importorskip("scipy.optimize")
    solutions, _ = solve_cohorts([[1], [0]], [100], 1, required=(1,), max_solutions=1)
    assert solutions[0]["indices"] == (1,)
    assert solutions[0]["mean_abs_error_pp"] == 100


def test_solver_preserves_impossible_target_as_residual():
    pytest.importorskip("scipy.optimize")
    solutions, _ = solve_cohorts([[1], [0]], [110], 1, max_solutions=1)
    assert solutions[0]["mean_abs_error_pp"] == 10
    assert solutions[0]["rounding_consistent"] == 0


def test_solver_cancels_before_search():
    pytest.importorskip("scipy.optimize")
    solutions, reason = solve_cohorts([[1], [0]], [100], 1, cancelled=lambda: True)
    assert not solutions
    assert reason == "Cancelled"


def test_legacy_weights_are_deltas_and_house_factors_are_explicitly_skipped():
    from ephemeraldaddy.analysis.legacy_trait_reconstruction import exported_factors
    factors, skipped = exported_factors({
        "positions": {"Sun in Scorpio": 20, "Moon in H5": 15},
        "gates": {"48": -12},
        "houses": {"5": 10},
        "antigates": {"12": 30},
    })
    assert [(f[0], f[1], f[3]) for f in factors] == [
        ("positions", "Sun in Scorpio", 20.0), ("gates", "48", -12.0),
    ]
    assert "positions: Moon in H5" in skipped
    assert "houses: 5" in skipped


def test_gate_line_vector_derives_pairs_from_both_activation_sides(monkeypatch):
    from types import SimpleNamespace
    from ephemeraldaddy.analysis import human_design
    from ephemeraldaddy.analysis.legacy_trait_reconstruction import chart_factor_vector

    # Model a freshly hydrated chart: separate gate and line lists exist,
    # but the analytics-only gate-line attribute has never been populated.
    chart = SimpleNamespace(positions={"Sun": 0.0},
                            human_design_gates=[48, 16],
                            human_design_lines=[2, 5])
    assert not hasattr(chart, "human_design_gate_lines")
    activation = lambda gate, line: SimpleNamespace(gate=gate, line=line)
    result = SimpleNamespace(
        personality_activations=[activation(48, 2), activation(48, 2)],
        design_activations=[activation(16, 5), activation(48, 5)],
    )
    calls = []

    def cached_result(candidate):
        calls.append(candidate)
        return result

    monkeypatch.setattr(human_design, "_cached_human_design_result", cached_result)
    factors = [
        ("gate_lines", "48.2", (48, 2), 10.0),
        ("gate_lines", "16.5", (16, 5), 10.0),
        ("gate_lines", "48.5", (48, 5), 10.0),
        ("gate_lines", "16.2", (16, 2), -10.0),
    ]
    assert chart_factor_vector(chart, factors) == [1, 1, 1, 0]
    assert calls == [chart]
    assert not hasattr(chart, "human_design_gate_lines")


def test_gate_line_derivation_not_needed_for_position_only_traits(monkeypatch):
    from types import SimpleNamespace
    from ephemeraldaddy.analysis import human_design
    from ephemeraldaddy.analysis.legacy_trait_reconstruction import chart_factor_vector

    def unexpected_derivation(chart):
        pytest.fail("Position-only Traits must not derive Human Design activations")

    monkeypatch.setattr(human_design, "get_active_human_design_gates_and_lines",
                        unexpected_derivation)
    chart = SimpleNamespace(positions={"Sun": 0.0})
    assert chart_factor_vector(chart, [("positions", "Sun in Aries",
                                        ("Sun", "Aries"), 10.0)]) == [1]


def test_gate_line_baseline_and_solver_use_derived_pairs(monkeypatch):
    pytest.importorskip("scipy.optimize")
    from types import SimpleNamespace
    from ephemeraldaddy.analysis import human_design
    from ephemeraldaddy.analysis.legacy_trait_reconstruction import (
        ReconstructionRequest, reconstruct,
    )
    from ephemeraldaddy.core import db

    charts = {
        "A": SimpleNamespace(positions={"Sun": 0.0}, human_design_gates=[48],
                             human_design_lines=[2]),
        "B": SimpleNamespace(positions={"Sun": 0.0}, human_design_gates=[48],
                             human_design_lines=[5]),
    }

    def cached_result(chart):
        line = chart.human_design_lines[0]
        return SimpleNamespace(
            personality_activations=[SimpleNamespace(gate=48, line=line)],
            design_activations=[],
        )

    monkeypatch.setattr(human_design, "_cached_human_design_result", cached_result)
    monkeypatch.setattr(db, "list_charts", lambda: [
        row("A", "2026-09-01"), row("B", "2026-09-02"),
    ])
    monkeypatch.setattr(db, "load_charts_by_uids",
                        lambda uids: {uid: charts[uid] for uid in uids})
    request = ReconstructionRequest(
        "Legacy", {"gate_lines": {"48.2": 50}}, date(2026, 9, 8), 1,
        max_solutions=1,
    )
    report = reconstruct(request, progress=lambda message: None, cancelled=lambda: False)
    assert report["factors"][0]["proxy_baseline_percent"] == 50.0
    assert report["factors"][0]["target_percent"] == 100.0
    assert report["solutions"][0]["observed"] == [100.0]
    assert report["solutions"][0]["charts"] == [{"uid": "A", "name": "A"}]


def test_historical_baseline_uses_similarity_population_eligibility():
    rows = [
        row("A", "2026-09-01", chart_type="Personal"),
        row("H", "2026-09-01", chart_type="Hypothetical"),
        row("P", "2026-09-01", True),
        row("L", "2026-09-01", chart_type="placeholder"),
        row("F", "2026-09-09", chart_type="Personal"),
        row("U", "", chart_type="Personal"),
    ]
    candidates, unknown = historical_roster(rows, date(2026, 9, 8))
    baseline, _ = historical_roster(rows, date(2026, 9, 8), baseline_only=True)
    assert candidates == {"A": "A", "H": "H"}
    assert baseline == {"A": "A"}
    assert unknown == 1


def test_hypothetical_candidate_does_not_change_baseline_or_target(monkeypatch):
    pytest.importorskip("scipy.optimize")
    from ephemeraldaddy.analysis import legacy_trait_reconstruction as engine
    from ephemeraldaddy.core import db

    monkeypatch.setattr(db, "list_charts", lambda: [
        row("A", "2026-09-01", chart_type="Personal"),
        row("B", "2026-09-01", chart_type="Personal"),
        row("H", "2026-09-01", chart_type="Hypothetical"),
    ])
    monkeypatch.setattr(db, "load_charts_by_uids", lambda uids: {uid: uid for uid in uids})
    monkeypatch.setattr(engine, "exported_factors",
                        lambda profile: ([("positions", "factor", "factor", 50.0)], []))
    monkeypatch.setattr(engine, "chart_factor_vector",
                        lambda chart, factors: [int(chart in {"A", "H"})])
    request = engine.ReconstructionRequest(
        "Legacy", {}, date(2026, 9, 8), 1,
        candidate_uids=("H",), required_uids=("H",), max_solutions=1,
    )
    report = engine.reconstruct(request, progress=lambda _: None, cancelled=lambda: False)
    assert report["historical_proxy_count"] == 2
    assert report["hypothetical_charts_excluded_from_baseline"] == 1
    assert report["candidate_count"] == 1
    assert report["factors"][0]["proxy_baseline_percent"] == 50.0
    assert report["factors"][0]["target_percent"] == 100.0
    assert report["solutions"][0]["charts"] == [{"uid": "H", "name": "H"}]
    assert report["solutions"][0]["mean_abs_error_pp"] == 0


def test_no_loaded_aggregable_charts_cannot_fall_back_to_hypothetical_baseline(monkeypatch):
    pytest.importorskip("scipy.optimize")
    from ephemeraldaddy.analysis import legacy_trait_reconstruction as engine
    from ephemeraldaddy.core import db

    monkeypatch.setattr(db, "list_charts", lambda: [
        row("A", "2026-09-01", chart_type="Personal"),
        row("H", "2026-09-01", chart_type="Hypothetical"),
    ])
    monkeypatch.setattr(db, "load_charts_by_uids", lambda uids: {"H": "H"})
    monkeypatch.setattr(engine, "exported_factors",
                        lambda profile: ([("positions", "factor", "factor", 0.0)], []))
    monkeypatch.setattr(engine, "chart_factor_vector", lambda chart, factors: [1])
    request = engine.ReconstructionRequest("Legacy", {}, date(2026, 9, 8), 1)
    with pytest.raises(ValueError, match="No eligible historical baseline charts could be loaded"):
        engine.reconstruct(request, progress=lambda _: None, cancelled=lambda: False)
