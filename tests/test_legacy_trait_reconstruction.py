"""Regression coverage for the disposable legacy Trait reconstruction tool."""
from datetime import date

import pytest

from ephemeraldaddy.analysis.legacy_trait_reconstruction import (
    historical_roster, solve_cohorts,
)


def row(uid, added, placeholder=False):
    result = [None] * 31
    result[1] = uid
    result[6] = added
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
