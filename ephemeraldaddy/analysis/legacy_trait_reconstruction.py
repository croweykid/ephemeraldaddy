"""Disposable, read-only reconstruction of legacy Similarities Trait samples.

Export weights are rounded differences from the historical DB prevalence, not
raw frequencies. Reconstruct a proxy baseline from surviving pre-cutoff charts;
never claim recovered membership is verified historical provenance.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from math import isfinite
from typing import Any, Callable, Mapping

LEGACY_UID_CUTOFF = date(2026, 9, 8)


@dataclass(frozen=True)
class ReconstructionRequest:
    trait_name: str
    profile: Mapping[str, Any]
    cutoff: date
    sample_size: int
    candidate_uids: tuple[str, ...] = ()
    required_uids: tuple[str, ...] = ()
    max_solutions: int = 3
    seconds_per_solution: int = 8


def historical_roster(rows, cutoff: date, *, baseline_only=False):
    """Read dated UID rows using the same eligibility as Similarities Analysis.

    Hypothetical charts can participate in a selected cohort, but never in
    the database comparison population. Placeholders cannot do either.
    """
    from ephemeraldaddy.gui.features.charts.provenance import (
        chart_row_is_non_aggregable, chart_row_is_similarity_participant,
    )

    roster = {}
    unknown = 0
    for row in rows:
        if len(row) <= 30 or not row[30] or not chart_row_is_similarity_participant(row):
            continue
        if baseline_only and chart_row_is_non_aggregable(row):
            continue
        try:
            added = date.fromisoformat(str(row[6])[:10])
        except ValueError:
            unknown += 1
            continue
        if added <= cutoff:
            roster[str(row[30]).strip().upper()] = str(row[1])
    return roster, unknown


def exported_factors(profile):
    """Use only factors whose ordinary Similarities denominator is full cohort.

    House-dependent and unsupported factors are reported, not silently scored.
    """
    from ephemeraldaddy.analysis.weighted_chart_predictor import (
        parse_position_spec, position_spec_uses_houses, parse_aspect_spec,
        aspect_spec_uses_houses, normalize_factor_value, normalize_channel_value,
    )

    factors, skipped = [], []
    categories = ("positions", "aspects", "signs", "bodies", "gates", "gate_lines", "channels",
                  "houses", "elements", "modes", "nakshatras", "centers", "authorities",
                  "profiles", "bazisigns", "genderDistribution", "hdtypes")
    for category in categories:
        entries = profile.get(category, {})
        if not isinstance(entries, Mapping):
            if entries:
                skipped.append(category + " (non-weighted format)")
            continue
        for label, weight in entries.items():
            key = None
            try:
                if isinstance(weight, bool) or not isfinite(float(weight)) or abs(float(weight)) > 100:
                    raise ValueError
                if category == "positions":
                    parsed = parse_position_spec(str(label))
                    if parsed and parsed[0] == "body_in_sign" and not position_spec_uses_houses(label):
                        key = (parsed[2], parsed[1])
                elif category == "aspects":
                    parsed = parse_aspect_spec(str(label))
                    if parsed and not aspect_spec_uses_houses(label):
                        key = (frozenset((parsed[0], parsed[2])), parsed[1])
                elif category in ("signs", "bodies"):
                    key = normalize_factor_value(str(label))
                elif category == "gates":
                    gate = int(label)
                    if 1 <= gate <= 64:
                        key = gate
                elif category == "gate_lines":
                    gate, line = (int(v) for v in str(label).split("."))
                    if 1 <= gate <= 64 and 1 <= line <= 6:
                        key = (gate, line)
                elif category == "channels":
                    key = normalize_channel_value(label)
            except (TypeError, ValueError):
                pass
            if key is None:
                skipped.append(f"{category}: {label}")
            else:
                factors.append((category, str(label), key, float(weight)))
    return factors, skipped


def chart_factor_vector(chart, factors):
    """Extract presence, not the current weighted predictor score."""
    from ephemeraldaddy.analysis.weighted_chart_predictor import (
        normalize_factor_value, active_human_design_gates, active_human_design_channels,
        calculate_dominant_sign_weights, calculate_dominant_planet_weights,
    )
    from ephemeraldaddy.core.aspect_display import aspect_is_displayable
    from ephemeraldaddy.core.chart import chart_uses_houses
    from ephemeraldaddy.core.interpretations import ZODIAC_NAMES, PLANET_ORDER, NATAL_WEIGHT

    categories = {f[0] for f in factors}
    positions = getattr(chart, "positions", {}) or {}
    uses_houses = chart_uses_houses(chart)
    active = {}
    if "positions" in categories:
        active["positions"] = {
            (normalize_factor_value(str(body)), ZODIAC_NAMES[int(float(lon) % 360 // 30)])
            for body, lon in positions.items() if lon is not None
        }
    if "aspects" in categories:
        active["aspects"] = {
            (frozenset((normalize_factor_value(str(a.get("p1", ""))),
                        normalize_factor_value(str(a.get("p2", ""))))),
             str(a.get("type", "")).strip().lower())
            for a in (getattr(chart, "aspects", None) or [])
            if aspect_is_displayable(a, use_houses=uses_houses, known_positions=positions)
        }
    def top_three(weights, order):
        return {normalize_factor_value(str(body)) for body in sorted(
            (b for b in order if float(weights.get(b, 0)) > 0),
            key=lambda b: (-float(weights[b]), order.index(b)))[:3]}
    if "signs" in categories:
        active["signs"] = top_three(getattr(chart, "dominant_sign_weights", None)
                                    or calculate_dominant_sign_weights(chart), list(ZODIAC_NAMES))
    if "bodies" in categories:
        active["bodies"] = top_three(getattr(chart, "dominant_planet_weights", None)
                                     or calculate_dominant_planet_weights(chart),
                                     [b for b in PLANET_ORDER if b not in {"AS","MC","DS","IC"} and b in NATAL_WEIGHT])
    if "gates" in categories:
        active["gates"] = active_human_design_gates(chart)
    if "channels" in categories:
        active["channels"] = active_human_design_channels(chart)
    if "gate_lines" in categories:
        # DB hydration restores separate gates and lines, not their pairings.
        # Derive the pairs from both sets of activations using the shared,
        # signature-cached HD calculation rather than a UI-populated attribute.
        from ephemeraldaddy.analysis.human_design import get_active_human_design_gates_and_lines

        _, lines = get_active_human_design_gates_and_lines(chart)
        active["gate_lines"] = {
            (int(gate), int(line))
            for gate, line in lines
            if 1 <= int(gate) <= 64 and 1 <= int(line) <= 6
        }
    return [int(key in active.get(category, set())) for category, _, key, _ in factors]


def solve_cohorts(matrix, target, sample_size, *, required=(), max_solutions=3,
                  seconds_per_solution=8, cancelled=lambda: False, progress=lambda _: None):
    """Minimize total percentage-point residual beyond rounding tolerance.

    Exact cardinality, optional fixed members, distinct alternatives. A time
    limited incumbent is explicitly labeled; no uniqueness/probability claim.
    """
    import numpy as np
    from scipy.optimize import Bounds, LinearConstraint, milp
    from scipy.sparse import csr_matrix, eye, hstack, vstack

    a = np.asarray(matrix, dtype=float)
    target = np.asarray(target, dtype=float)
    n, m = a.shape
    if not 0 < sample_size <= n or m == 0 or len(set(required)) > sample_size:
        raise ValueError("Sample size, candidate pool or factor count is invalid.")
    if target.shape != (m,) or not np.isfinite(target).all():
        raise ValueError("Invalid factor targets.")
    # One slack per factor. Both inequalities measure residual beyond ±0.5 pp.
    weights = csr_matrix(a.T * (100.0 / sample_size))
    minus_identity = -eye(m, format="csr")
    cardinality = csr_matrix([[1.0] * n + [0.0] * m])
    constraints = [LinearConstraint(cardinality, sample_size, sample_size),
                   LinearConstraint(vstack([hstack([weights, minus_identity]),
                                            hstack([-weights, minus_identity])], format="csr"),
                                    -np.inf, np.r_[target + .5, -target + .5])]
    lower = np.zeros(n + m)
    for i in required:
        lower[i] = 1
    upper = np.r_[np.ones(n), np.full(m, np.inf)]
    results = []
    termination = "Requested alternative limit reached"
    for k in range(max_solutions):
        if cancelled():
            termination = "Cancelled"
            break
        progress(f"Searching candidate cohort {k + 1} of {max_solutions}…")
        result = milp(np.r_[np.zeros(n), np.ones(m)], integrality=np.r_[np.ones(n), np.zeros(m)],
                      bounds=Bounds(lower, upper), constraints=constraints,
                      options={"time_limit": float(seconds_per_solution)})
        if cancelled():
            termination = "Cancelled"
            break
        if result.x is None:
            termination = str(result.message)
            break
        indices = tuple(int(i) for i in np.flatnonzero(result.x[:n] > .5))
        if len(indices) != sample_size or not set(required).issubset(indices):
            termination = "Solver returned no valid integer cohort"
            break
        if any(indices == item["indices"] for item in results):
            termination = "Solver repeated an earlier cohort"
            break
        observed = a[list(indices)].mean(axis=0) * 100
        residual = observed - target
        results.append({"indices": indices, "observed": observed.tolist(),
                        "mean_abs_error_pp": float(np.abs(residual).mean()),
                        "rounding_consistent": int((np.abs(residual) <= .500001).sum()),
                        "optimal_for_remaining_search": result.status == 0,
                        "solver_status": str(result.message)})
        cut = csr_matrix((np.ones(len(indices)), ([0] * len(indices), list(indices))), shape=(1, n + m))
        constraints.append(LinearConstraint(cut, -np.inf, sample_size - 1))
    return results, termination


def reconstruct(request: ReconstructionRequest, *, progress: Callable[[str], None],
                cancelled: Callable[[], bool]) -> dict[str, Any]:
    import numpy as np
    try:
        import scipy.optimize  # optional, only loaded by this maintenance tool
    except ImportError as exc:
        raise RuntimeError("Install SciPy in EphemeralDaddy's environment: python -m pip install scipy") from exc
    from ephemeraldaddy.core import db

    progress("Reading chart dates and legacy Trait factors…")
    rows = db.list_charts()
    roster, unknown_dates = historical_roster(rows, request.cutoff)
    baseline_roster, _ = historical_roster(rows, request.cutoff, baseline_only=True)
    factors, skipped = exported_factors(request.profile)
    if not factors:
        raise ValueError("No supported weighted factors in this Trait.")
    if not roster:
        raise ValueError("No eligible dated charts at this cutoff.")
    if not baseline_roster:
        raise ValueError("No eligible dated non-hypothetical charts for the historical baseline.")
    wanted = {uid.strip().upper() for uid in request.candidate_uids if uid.strip()}
    required = {uid.strip().upper() for uid in request.required_uids if uid.strip()}
    if required - set(roster) or (wanted and required - wanted):
        raise ValueError("Required UIDs must be in the pre-cutoff candidate population.")
    vectors, uids, missing = [], [], []
    all_uids = sorted(roster)
    for start in range(0, len(all_uids), 128):
        if cancelled():
            return {"cancelled": True}
        chunk = all_uids[start:start + 128]
        loaded = db.load_charts_by_uids(chunk)
        for uid in chunk:
            if cancelled():
                return {"cancelled": True}
            chart = loaded.get(uid)
            if chart is None:
                missing.append(uid)
                continue
            vectors.append(chart_factor_vector(chart, factors))
            uids.append(uid)
        progress(f"Loaded {min(start + len(chunk), len(all_uids)):,}/{len(all_uids):,} historical proxy charts")
    if not vectors:
        raise ValueError("No charts could be loaded.")
    matrix = np.asarray(vectors, dtype=np.uint8)
    # The historical baseline is independent of candidate restrictions and
    # excludes hypothetical charts, even if explicitly required in a cohort.
    baseline_indices = [i for i, uid in enumerate(uids) if uid in baseline_roster]
    if not baseline_indices:
        raise ValueError("No eligible historical baseline charts could be loaded.")
    baseline = matrix[baseline_indices].mean(axis=0) * 100
    target = baseline + np.array([factor[3] for factor in factors])
    # Impossible targets are retained as residual evidence, not clipped away.
    candidate_indices = [i for i, uid in enumerate(uids) if not wanted or uid in wanted]
    candidate_uids = [uids[i] for i in candidate_indices]
    if not required.issubset(candidate_uids):
        raise ValueError("A required chart could not be loaded.")
    if not 0 < request.sample_size <= len(candidate_indices):
        raise ValueError(f"Sample size exceeds the {len(candidate_indices)} loaded candidates or is zero.")
    solutions, termination = solve_cohorts(
        matrix[candidate_indices], target, request.sample_size,
        required=tuple(candidate_uids.index(uid) for uid in sorted(required)),
        max_solutions=request.max_solutions, seconds_per_solution=request.seconds_per_solution,
        cancelled=cancelled, progress=progress)
    if cancelled():
        return {"cancelled": True}
    for result in solutions:
        result["charts"] = [{"uid": candidate_uids[i], "name": roster[candidate_uids[i]]}
                            for i in result.pop("indices")]
    return {"trait": request.trait_name, "cutoff": request.cutoff.isoformat(),
            "sample_size": request.sample_size, "historical_proxy_count": len(baseline_indices),
            "hypothetical_charts_excluded_from_baseline": len(uids) - len(baseline_indices),
            "candidate_count": len(candidate_uids), "unknown_date_count": unknown_dates,
            "missing_chart_uids": missing, "requested_candidates_not_available": sorted(wanted - set(candidate_uids)),
            "skipped_factors": skipped, "factors": [
                {"category": f[0], "label": f[1], "exported_delta_pp": f[3],
                 "proxy_baseline_percent": float(b), "target_percent": float(t)}
                for f, b, t in zip(factors, baseline, target)],
            "solutions": solutions, "termination": termination,
            "warning": "Hypotheses only: surviving pre-cutoff non-placeholder, non-hypothetical charts/current calculations approximate the historical baseline. "
                       "Edited charts, deleted charts, unknown dates, changed algorithms, omitted factors and rounded weights may affect results. "
                       "Do not treat solver alternatives as verified provenance or membership probabilities."}
