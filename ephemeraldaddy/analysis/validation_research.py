"""Reusable graph and assessment datasets derived from saved prediction cells."""
from __future__ import annotations

import math
import random
from datetime import datetime, timezone
from statistics import median

from ephemeraldaddy.analysis import trait_validation as v
from ephemeraldaddy.analysis.validation_history import analysis_epoch, ensure_same_epoch
from ephemeraldaddy.analysis.trait_signatures import trait_definition_signature
from ephemeraldaddy.gui.features.similarities.cohort_metadata import (
    sample_uids_for_profile, antisample_uids_for_profile,
)


def load_scores(trait, *, outside=False, cancelled=lambda: False, progress=lambda _: None):
    from ephemeraldaddy.core import db
    from ephemeraldaddy.core.prediction_norms import prediction_norms_reference
    from ephemeraldaddy.analysis.trait_prediction_index import global_trait_prediction_index
    snapshot = prediction_norms_reference()
    epoch = analysis_epoch(snapshot)
    profile = trait["profile"]
    positive = v.uid_set(sample_uids_for_profile(profile))
    anti = v.uid_set(antisample_uids_for_profile(profile))
    counts = trait.get("samples") or []
    known = bool(positive) and not (counts and counts[0] > len(positive)) and not (
        len(counts) > 1 and counts[1] > len(anti))
    if outside and not known:
        raise ValueError("Original sample membership is incomplete.")
    rows = [row for row in v.eligible_population_rows()
            if not outside or row["chart_uid"] not in positive | anti]
    uids = sorted({row["chart_uid"] for row in rows})
    index = global_trait_prediction_index()
    scores = {}
    name = trait["name"]
    for start in range(0, len(uids), 512):
        if cancelled():
            return None
        for uid, result in index.results_for_uids(uids[start:start+512], [trait], snapshot=snapshot).items():
            score = result.deviations.get(name)
            if name not in result.stale_trait_names and score is not None and math.isfinite(score):
                scores[uid] = score
        progress(f"Reading saved predictions: {min(start+512, len(uids)):,}/{len(uids):,}")
    if not scores:
        raise ValueError("No current saved predictions and usable norms.")
    if cancelled():
        return None
    ensure_same_epoch(epoch)
    links = v.load_links(v.trait_uid(trait))
    reference = v.linked_population(rows, links["positive"], links["match"])
    anti_reference = v.linked_population(rows, links["anti"], "any")
    report = {"version": 2, "trait": name, "trait_uid": v.trait_uid(trait),
              "definition_signature": trait_definition_signature(trait),
              "created_at": datetime.now(timezone.utc).isoformat(), "scoring_context": epoch["context"],
              "chart_sequence": epoch["chart_sequence"], "outside_samples": outside,
              "eligible_uids": uids, "scored_uids": sorted(scores), "prediction_scores": scores,
              "reference_uids": sorted(reference), "anti_reference_uids": sorted(anti_reference),
              "sample_uids": sorted(positive), "antisample_uids": sorted(anti),
              "sample_membership_known": known, "linked_tags": links}
    return report, epoch


def decile_members(ranks, members):
    groups = [[] for _ in range(10)]
    for uid in sorted(set(members) & ranks.keys()):
        groups[min(9, int(ranks[uid] // 10))].append(uid)
    return groups


def retrieval_graph_data(report):
    ranks = v.percentiles(report["prediction_scores"])
    reference = report["reference_uids"]
    bins = decile_members(ranks, reference)
    all_bins = decile_members(ranks, ranks)
    count = sum(map(len, bins))
    n = len(ranks)
    points = [(0.0, 0.0)]
    # Cumulative curve uses the actual share of eligible scored charts, not
    # nominal deciles, because ties can make deciles uneven.
    found = selected = 0
    for observed, population in zip(reversed(bins), reversed(all_bins)):
        found += len(observed)
        selected += len(population)
        points.append((100 * selected / n, 100 * found / count if count else 0.0))
    return {"bins": bins, "expected": [count * len(b) / n for b in all_bins], "curve": points}


def cumulative_retrieval_members(graphs):
    """Pair the stored curve with its exact observed UID membership at each step.

    Repeated x-values from empty population deciles represent the same point.
    Keep the first, including the origin, rather than stacking identical targets.
    """
    found = []
    points = [(0.0, 0.0, ())]
    for (x, y), members in zip(graphs["curve"][1:], reversed(graphs["bins"])):
        found.extend(members)
        if x != points[-1][0]:
            points.append((x, y, tuple(found)))
    return points


def sample_comparison(report):
    ranks = v.percentiles(report["prediction_scores"])
    positive = set(report["sample_uids"])
    anti = set(report["antisample_uids"])
    groups = [("Original sample", positive), ("Anti-trait sample", anti),
              ("Linked positive tags", set(report["reference_uids"])),
              ("Linked anti-trait tags", set(report["anti_reference_uids"]))]
    if report["sample_membership_known"]:
        groups.append(("Linked positives outside original samples",
                       set(report["reference_uids"]) - positive - anti))
    output = []
    for name, uids in groups:
        values = sorted(ranks[uid] for uid in uids & ranks.keys())
        output.append({"name": name, "total": len(uids), "scored": len(values),
                       "median": median(values) if values else None,
                       "bins": decile_members(ranks, uids)})
    return output


def choose_review_cohort(scores, *, mode, size, seed, reference=()):
    """Freeze an assessment order independently of legacy review ratings."""
    rng = random.Random(seed)
    ranks = v.percentiles(scores)
    if mode == "stratified":
        bins = decile_members(ranks, ranks)
        for group in bins:
            rng.shuffle(group)
        # Round-robin over nonempty bins; distribute remainder without favoring
        # low ranks. Ties stay within one bin; no artificial decile splitting.
        order = list(range(10))
        rng.shuffle(order)
        chosen = []
        while len(chosen) < min(size, len(scores)):
            for i in order:
                if bins[i] and len(chosen) < size:
                    chosen.append(bins[i].pop())
    elif mode == "random":
        chosen = rng.sample(sorted(scores), min(size, len(scores)))
    elif mode == "reference":
        eligible = sorted(set(reference) & scores.keys())
        chosen = rng.sample(eligible, min(size, len(eligible)))
    elif mode in ("top", "bottom"):
        chosen = sorted(scores, key=lambda uid: ((-scores[uid] if mode == "top" else scores[uid]), uid))[:size]
    else:
        raise ValueError("Unknown assessment mode.")
    rng.shuffle(chosen)
    return chosen, {uid: ranks[uid] for uid in chosen}


def _rated_decile_rows(rows, percentiles):
    bins = [[] for _ in range(10)]
    for row in rows:
        if row["value"] is not None and row["chart_uid"] in percentiles:
            bins[min(9, int(percentiles[row["chart_uid"]] // 10))].append(row)
    return bins


def review_decile_members(entries, percentiles):
    from ephemeraldaddy.analysis.trait_reviews import normalize_accuracy_rankings
    return [[row["chart_uid"] for row in group]
            for group in _rated_decile_rows(normalize_accuracy_rankings(entries), percentiles)]


def review_results(entries, percentiles):
    from ephemeraldaddy.analysis.trait_reviews import normalize_accuracy_rankings
    rows = normalize_accuracy_rankings(entries)
    bins = [[row["value"] for row in group] for group in _rated_decile_rows(rows, percentiles)]
    values = [row["value"] for row in rows if row["value"] is not None]
    return {"mean": sum(values) / len(values) if values else None,
            "rated": len(values), "insufficient": sum(row.get("insufficient_info") is True for row in rows),
            "total": len(rows), "decile_means": [sum(b)/len(b) if b else None for b in bins],
            "decile_counts": list(map(len, bins))}


def matched_chance(report, strata, *, threshold=10):
    """Analytic randomization within fixed strata; exact expectation/variance.

    Compare unadjusted and matched chance, without claiming generational
    associations are spurious. Normal approximation only when variance > 0.
    """
    ranks = v.percentiles(report["prediction_scores"])
    reference = set(report["reference_uids"]) & ranks.keys()
    top = {uid for uid, rank in ranks.items() if rank >= 100-threshold}
    from collections import defaultdict
    groups = defaultdict(list)
    for uid in ranks:
        groups[strata.get(uid, "Unspecified")].append(uid)
    expected = variance = 0.0
    for members in groups.values():
        n = len(members)
        positive = sum(uid in reference for uid in members)
        selected = sum(uid in top for uid in members)
        p = positive / n
        expected += selected * p
        if n > 1:
            variance += selected * p * (1-p) * (n-selected)/(n-1)
    observed = len(top & reference)
    unadjusted = len(top)*len(reference)/len(ranks)
    return {"threshold": threshold, "observed": observed, "unadjusted_expected": unadjusted,
            "matched_expected": expected, "matched_variance": variance,
            "matched_upper_p_approx": .5*math.erfc((observed-expected)/math.sqrt(2*variance)) if variance else None,
            "strata_count": len(groups), "strata": strata}


def run_research(trait, *, kind, outside=False, control="decade", cancelled=lambda: False, progress=lambda _: None):
    loaded = load_scores(trait, outside=outside, cancelled=cancelled, progress=progress)
    if loaded is None:
        return None
    report, epoch = loaded
    ranks = v.percentiles(report["prediction_scores"])
    report["kind"] = kind
    if kind == "retrieval":
        if not set(report["reference_uids"]) & ranks.keys():
            raise ValueError("No scored positive reference charts. Link tags and refresh predictions.")
        report["reference_scored"] = len(set(report["reference_uids"]) & ranks.keys())
        report["results"] = v.retrieval_metrics(ranks, report["reference_uids"])
        report["graphs"] = retrieval_graph_data(report)
    elif kind == "samples":
        report["results"] = sample_comparison(report)
    elif kind == "controls":
        if not set(report["reference_uids"]) & ranks.keys():
            raise ValueError("No scored positive reference charts.")
        from ephemeraldaddy.core import db
        strata = {}
        uids = report["scored_uids"]
        for start in range(0, len(uids), 400):
            if cancelled():
                return None
            for uid, row in db.load_chart_rows_for_uids(uids[start:start+400]).items():
                row = dict(row)
                try:
                    decade = str((int(str(row.get("datetime_iso") or "")[:4]) // 10)*10)
                except ValueError:
                    decade = "Unknown decade"
                gender = str(row.get("gender") or "Unspecified").strip().casefold()
                strata[uid] = decade if control == "decade" else gender if control == "gender" else decade+" / "+gender
        report["control"] = control
        report["results"] = matched_chance(report, strata)
    else:
        raise ValueError("Unknown research tool.")
    if cancelled():
        return None
    ensure_same_epoch(epoch)
    v.save_run(report)
    return report
