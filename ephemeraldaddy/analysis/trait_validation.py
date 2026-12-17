"""Read-only population validation using persisted Trait prediction scores."""
from __future__ import annotations

import json
import math
import os
import tempfile
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

from ephemeraldaddy.analysis.trait_signatures import trait_definition_signature
from ephemeraldaddy.gui.features.charts.tag_search import tag_matches_filter
from ephemeraldaddy.gui.features.similarities.cohort_metadata import (
    sample_uids_for_profile, antisample_uids_for_profile,
)


def uid_set(values):
    return {str(v).strip().upper() for v in values if str(v or "").strip()}


def trait_uid(trait):
    value = str(trait.get("uid") or trait.get("trait_uid") or "").strip()
    if not value:
        raise ValueError("Trait has no permanent UID.")
    return value


def storage_directory():
    from ephemeraldaddy.core import db
    path = db.get_db_path()
    return path.parent / (path.name + ".trait-validation")


def _read(path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as f:
            temporary = Path(f.name)
            json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)
        os.replace(temporary, path)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def _link_path(uid):
    import hashlib
    return storage_directory() / "links" / (hashlib.sha256(uid.encode()).hexdigest() + ".json")


def load_links(uid):
    return _read(_link_path(uid), {"positive": [], "anti": [], "match": "any"})


def save_links(uid, links):
    def clean(values):
        return sorted({str(v).strip() for v in values if str(v).strip()}, key=str.casefold)
    _write(_link_path(uid), {
        "positive": clean(links.get("positive", [])),
        "anti": clean(links.get("anti", [])),
        "match": "all" if links.get("match") == "all" else "any",
    })


def save_run(report):
    path = storage_directory() / "runs" / (uuid.uuid4().hex + ".json")
    _write(path, report)
    return path


def format_chart_label(row):
    name = str(row.get("name") or "Unnamed chart")
    alias = str(row.get("alias") or "").strip()
    source = str(row.get("from_whence") or "").strip()
    return name + (f" ({alias})" if alias else "") + (f" | {source}" if source else "")


def sample_roster(trait, anti=False):
    from ephemeraldaddy.core import db
    profile = trait["profile"]
    uids = uid_set(antisample_uids_for_profile(profile) if anti else sample_uids_for_profile(profile))
    rows = db.load_chart_rows_for_uids(sorted(uids))
    labels = sorted((format_chart_label(dict(row)) for row in rows.values()), key=str.casefold)
    return labels, len(uids - uid_set(rows))


def population_memberships(rows, custom_collections=(), *, with_keys=False):
    """Single metadata pass, including hierarchical tags and saved collections."""
    from ephemeraldaddy.gui.features.charts.collections import (
        DEFAULT_COLLECTION_OPTIONS, chart_belongs_to_collection,
    )
    from types import SimpleNamespace
    groups = defaultdict(set)
    labels = {}
    for row in rows:
        uid = row["chart_uid"]
        for tag in row["tags"]:
            parts = tag.split(".")
            for end in range(1, len(parts) + 1):
                name = ".".join(parts[:end])
                key = ("Tag", name.casefold())
                groups[key].add(uid)
                labels.setdefault(key, name)
        chart = SimpleNamespace(source=row["source"], chart_type=row["chart_type"],
                                relationship_types=row["relationship_types"])
        for name, cid in DEFAULT_COLLECTION_OPTIONS:
            if cid != "all" and chart_belongs_to_collection(cid, chart=chart, chart_uid=uid):
                key = ("Collection", cid)
                groups[key].add(uid)
                labels[key] = name
    eligible = {row["chart_uid"] for row in rows}
    for collection in custom_collections:
        cid = str(collection.get("id") or "")
        if not cid:
            continue
        key = ("Collection", cid)
        groups[key] = uid_set(collection.get("chart_uids", [])) & eligible
        labels[key] = str(collection.get("name") or cid)
    if with_keys:
        return [(key[0], labels[key], key[1], members) for key, members in groups.items()]
    return [(key[0], labels[key], members) for key, members in groups.items()]


def linked_population(rows, tags, match="any"):
    if not tags:
        return set()
    test = all if match == "all" else any
    return {row["chart_uid"] for row in rows if test(
        any(tag_matches_filter(t, wanted) for t in row["tags"]) for wanted in tags
    )}


def percentiles(scores):
    """Midrank percentile on [0, 100]; all equal scores give 50."""
    ordered = sorted(scores, key=scores.get)
    n = len(ordered)
    result = {}
    start = 0
    while start < n:
        end = start + 1
        while end < n and scores[ordered[end]] == scores[ordered[start]]:
            end += 1
        rank = 100 * (start + end) / (2 * n)
        result.update((uid, rank) for uid in ordered[start:end])
        start = end
    return result


def enrichment_probability(population, positive, selected, observed):
    """One-sided hypergeometric upper tail for a fixed reference set."""
    if not population or not positive or not selected:
        return None
    def log_choose(n, k):
        return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
    lo = max(observed, 0, selected - (population - positive))
    hi = min(positive, selected)
    denominator = log_choose(population, selected)
    return min(1.0, math.fsum(math.exp(log_choose(positive, x)
        + log_choose(population - positive, selected - x) - denominator)
        for x in range(lo, hi + 1)))


def retrieval_metrics(ranks, reference, thresholds=(1, 5, 10, 20, 30, 50)):
    """Use inclusive whole tie groups; report actual chance threshold size."""
    present = set(ranks) & set(reference)
    out = []
    for threshold in thresholds:
        top = {uid for uid, rank in ranks.items() if rank >= 100 - threshold}
        observed = len(top & present)
        expected = len(present) * len(top) / len(ranks) if ranks else 0
        out.append({"threshold": threshold, "top_count": len(top),
                    "observed": observed, "expected": expected,
                    "retrieval_percent": 100 * observed / len(present) if present else None,
                    "times_chance": observed / expected if expected else None,
                    "enrichment_p": enrichment_probability(len(ranks), len(present), len(top), observed)})
    return out


def association_rows(ranks, groups, minimum=20):
    """Finite-population rank mean, normal-approximation p, BH adjustment."""
    n = len(ranks)
    if n < 2:
        return []
    mean = sum(ranks.values()) / n
    variance = sum((r - mean) ** 2 for r in ranks.values()) / (n - 1)
    output = []
    for kind, name, members in groups:
        covered = set(members) & ranks.keys()
        k = len(covered)
        if k < minimum or k == n:
            continue
        avg = sum(ranks[uid] for uid in covered) / k
        se = math.sqrt(variance * (1 - k / n) / k)
        p = math.erfc(abs(avg - mean) / se / math.sqrt(2)) if se else 1.0
        output.append({"kind": kind, "name": name, "mean_percentile": avg,
                       "count": k, "population_count": len(members),
                       "p_approx": p, "uids": sorted(covered)})
    ordered = sorted(output, key=lambda r: r["p_approx"])
    adjusted = 1.0
    for i in range(len(ordered) - 1, -1, -1):
        adjusted = min(adjusted, ordered[i]["p_approx"] * len(ordered) / (i + 1))
        ordered[i]["adjusted_p_approx"] = adjusted
    return sorted(output, key=lambda r: (-abs(r["mean_percentile"] - 50), r["name"].casefold()))


def run_validation(trait, *, kind, collections=(), minimum=20, outside=False,
                   cancelled=lambda: False, progress=lambda _: None):
    """Explicit scan only. No hydration or recalculation of missing predictions."""
    from ephemeraldaddy.core import db
    from ephemeraldaddy.analysis.trait_prediction_index import global_trait_prediction_index
    profile = trait["profile"]
    original = uid_set(sample_uids_for_profile(profile))
    anti = uid_set(antisample_uids_for_profile(profile))
    samples = trait.get("samples") or []
    if outside and (not original or (samples and samples[0] > len(original))
                    or (len(samples) > 1 and samples[1] > len(anti))):
        raise ValueError("Original sample membership is incomplete; outside-sample analysis is unavailable.")
    from ephemeraldaddy.core.prediction_norms import prediction_norms_reference
    from ephemeraldaddy.analysis.validation_history import analysis_epoch, ensure_same_epoch
    snapshot = prediction_norms_reference()
    epoch = analysis_epoch(snapshot)
    progress("Reading current chart metadata…")
    rows = db.trait_validation_population_rows()
    if outside:
        rows = [r for r in rows if r["chart_uid"] not in original | anti]
    eligible = {r["chart_uid"] for r in rows}
    if not eligible:
        raise ValueError("No eligible charts.")
    links = load_links(trait_uid(trait))
    reference = linked_population(rows, links["positive"], links["match"])
    scores = {}
    uids = sorted(eligible)
    index = global_trait_prediction_index()
    name = trait["name"]
    for offset in range(0, len(uids), 512):
        if cancelled():
            return None
        results = index.results_for_uids(uids[offset:offset + 512], [trait], snapshot=snapshot)
        for uid, result in results.items():
            if (name not in result.stale_trait_names and name in result.deviations
                    and math.isfinite(result.deviations[name])):
                scores[uid] = result.deviations[name]
        progress(f"Reading saved predictions: {min(offset + 512, len(uids)):,}/{len(uids):,}")
    if not scores:
        raise ValueError("No current saved predictions. Calculate Trait predictions/DB norms first.")
    ranks = percentiles(scores)
    if cancelled():
        return None
    report = {"version": 1, "kind": kind, "trait_uid": trait_uid(trait), "trait": name,
              "definition_signature": trait_definition_signature(trait),
              "created_at": datetime.now(timezone.utc).isoformat(),
              "outside_samples": outside, "eligible_uids": uids,
              "scored_uids": sorted(scores), "prediction_scores": scores,
              "norm_snapshot_id": str(snapshot.get("snapshot_id") or ""),
              "linked_tags": links, "reference_uids": sorted(reference),
              "anti_reference_uids": sorted(linked_population(rows, links["anti"], "any")),
              "sample_uids": sorted(original), "antisample_uids": sorted(anti),
              "minimum": minimum}
    if kind == "retrieval":
        if not reference:
            raise ValueError("Link positive reference tags with matching charts first.")
        report["results"] = retrieval_metrics(ranks, reference)
        report["reference_scored"] = len(reference & ranks.keys())
        report["reference_percentiles"] = {uid: ranks[uid] for uid in sorted(reference & ranks.keys())}
    elif kind == "associations":
        progress("Comparing tags and collections…")
        groups = population_memberships(rows, collections)
        report["results"] = association_rows(ranks, groups, minimum)
        report["populations"] = [{"kind": k, "name": n, "uids": sorted(u)} for k, n, u in groups]
    else:
        raise ValueError("Unknown validation tool.")
    if cancelled():
        return None
    ensure_same_epoch(epoch)
    report["scoring_context"] = epoch["context"]
    report["chart_sequence"] = epoch["chart_sequence"]
    save_run(report)
    return report


def rank_correlation(left, right):
    """Spearman correlation using fresh midranks on the common covered charts."""
    common = sorted(left.keys() & right.keys())
    if len(common) < 2:
        return None, common
    a = percentiles({uid: left[uid] for uid in common})
    b = percentiles({uid: right[uid] for uid in common})
    av = [a[uid] - 50 for uid in common]
    bv = [b[uid] - 50 for uid in common]
    denom = math.sqrt(math.fsum(x*x for x in av) * math.fsum(y*y for y in bv))
    if not denom:
        return None, common
    return max(-1.0, min(1.0, math.fsum(x*y for x, y in zip(av, bv)) / denom)), common


def _adjust_p_values(rows):
    ordered = sorted((r for r in rows if r.get("p_approx") is not None),
                     key=lambda r: r["p_approx"])
    adjusted = 1.0
    for i in range(len(ordered) - 1, -1, -1):
        adjusted = min(adjusted, ordered[i]["p_approx"] * len(ordered) / (i + 1))
        ordered[i]["adjusted_p_approx"] = adjusted


def association_catalog(collections):
    """Read only current UID membership, with no prediction work."""
    from ephemeraldaddy.core import db
    rows = db.trait_validation_population_rows()
    return sorted(population_memberships(rows, collections, with_keys=True),
                  key=lambda group: (group[0], group[1].casefold()))


def compare_populations(traits, *, mode, focal_uid="", population=None, collections=(),
                        minimum=20, outside=False, cancelled=lambda: False,
                        progress=lambda _: None):
    """One shared batch read for cross-Trait comparisons, never warm the cache.

    Populations are frozen at scan time; rank correlation uses pairwise complete
    cases. Outside-sample mode excludes the recorded samples of BOTH Traits
    for a Trait-to-Trait comparison. Coverage is explicit in every result.
    """
    from ephemeraldaddy.core import db
    from ephemeraldaddy.analysis.trait_prediction_index import global_trait_prediction_index
    from ephemeraldaddy.core.prediction_norms import prediction_norms_reference
    if mode not in ("trait_population", "population_trait", "trait_trait"):
        raise ValueError("Unknown comparison mode.")
    by_uid = {trait_uid(t): t for t in traits}
    focal = by_uid.get(focal_uid)
    if mode != "population_trait" and focal is None:
        raise ValueError("Select a Trait.")
    if mode == "trait_population":
        report = run_validation(focal, kind="associations", collections=collections,
                                minimum=minimum, outside=outside,
                                cancelled=cancelled, progress=progress)
        return report
    if mode == "population_trait" and not population:
        raise ValueError("Select a population.")
    from ephemeraldaddy.analysis.validation_history import analysis_epoch, ensure_same_epoch
    snapshot = prediction_norms_reference()
    epoch = analysis_epoch(snapshot)
    rows = db.trait_validation_population_rows()
    eligible = {row["chart_uid"] for row in rows}
    if not eligible:
        raise ValueError("No eligible charts.")
    if mode == "population_trait":
        key_kind, key_id = population
        current = next((group for group in population_memberships(rows, collections, with_keys=True)
                        if (group[0], group[2]) == (key_kind, key_id)), None)
        if current is None:
            raise ValueError("Selected population is no longer available.")
        kind, label, _, members = current
        members = set(members) & eligible
        if not members:
            raise ValueError("The population has no eligible charts.")
    excluded, unavailable = {}, []
    for uid, trait in by_uid.items():
        profile = trait["profile"]
        positive = uid_set(sample_uids_for_profile(profile))
        anti = uid_set(antisample_uids_for_profile(profile))
        counts = trait.get("samples") or []
        if outside and (not positive or (counts and counts[0] > len(positive))
                        or (len(counts) > 1 and counts[1] > len(anti))):
            unavailable.append({"trait_uid": uid, "name": trait["name"],
                                "reason": "Original sample membership incomplete"})
            continue
        excluded[uid] = (positive | anti) if outside else set()
    if mode == "trait_trait" and focal_uid not in excluded:
        raise ValueError("Selected Trait has incomplete original sample membership.")
    selected = [t for uid, t in by_uid.items() if uid in excluded]
    if not selected:
        raise ValueError("No eligible Trait definitions.")
    # Archived Traits can still have saved predictions, but are not automatically
    # calculated. Use permanent UIDs for model identity; names are index keys.
    name_to_uid = {t["name"]: trait_uid(t) for t in selected}
    if len(name_to_uid) != len(selected):
        raise ValueError("Duplicate Trait names prevent an unambiguous prediction-index lookup.")
    scores = {uid: {} for uid in excluded}
    uids = sorted(eligible)
    index = global_trait_prediction_index()
    # Limit transient DB rows; do not hydrate charts or invoke score computation.
    for start in range(0, len(uids), 256):
        if cancelled():
            return None
        batch = index.results_for_uids(uids[start:start + 256], selected, snapshot=snapshot)
        for chart_uid, result in batch.items():
            for name, score in result.deviations.items():
                uid = name_to_uid.get(name)
                if (uid is not None and name not in result.stale_trait_names
                        and chart_uid not in excluded[uid] and math.isfinite(score)):
                    scores[uid][chart_uid] = score
        progress(f"Reading saved predictions: {min(start + 256, len(uids)):,}/{len(uids):,}")
    if not any(scores.values()):
        raise ValueError("No current saved predictions. Calculate predictions/DB norms first.")
    if mode == "trait_trait" and not scores[focal_uid]:
        raise ValueError("No current saved predictions for the selected Trait.")
    output = []
    for uid, values in scores.items():
        if cancelled():
            return None
        trait = by_uid[uid]
        if mode == "population_trait":
            ranks = percentiles(values)
            target = members - excluded[uid]
            matches = association_rows(ranks, [("Trait", trait["name"], target)], minimum)
            if not matches:
                unavailable.append({"trait_uid": uid, "name": trait["name"],
                                    "reason": "Insufficient scored reference or comparison population"})
                continue
            result = matches[0]
            result["trait_uid"] = uid
            result["eligible_count"] = len(eligible - excluded[uid])
            result["scored_count"] = len(values)
            output.append(result)
        elif uid != focal_uid:
            rho, common = rank_correlation(scores[focal_uid], values)
            if len(common) < minimum or rho is None:
                unavailable.append({"trait_uid": uid, "name": trait["name"],
                                    "reason": "Insufficient shared coverage or constant scores"})
                continue
            output.append({"kind": "Trait", "name": trait["name"], "trait_uid": uid,
                           "correlation": rho, "count": len(common),
                           "population_count": len(eligible - excluded[uid] - excluded[focal_uid]),
                           "uids": common})
    if mode == "population_trait":
        _adjust_p_values(output)
        output.sort(key=lambda r: (-abs(r["mean_percentile"] - 50), r["name"].casefold()))
    else:
        output.sort(key=lambda r: (-abs(r["correlation"]), r["name"].casefold()))
    if cancelled():
        return None
    report = {"version": 1, "kind": "associations", "mode": mode,
              "trait_uid": focal_uid if mode == "trait_trait" else "",
              "trait": focal["name"] if mode == "trait_trait" else label,
              "created_at": datetime.now(timezone.utc).isoformat(),
              "outside_samples": outside, "minimum": minimum,
              "eligible_uids": uids, "norm_snapshot_id": str(snapshot.get("snapshot_id") or ""),
              "definitions": {uid: trait_definition_signature(by_uid[uid]) for uid in scores},
              "prediction_scores_by_trait": scores,
              "excluded_sample_uids": {uid: sorted(values) for uid, values in excluded.items()},
              "unavailable_traits": unavailable, "results": output}
    if mode == "population_trait":
        report["population"] = {"kind": kind, "key": key_id, "name": label, "uids": sorted(members)}
    ensure_same_epoch(epoch)
    report["scoring_context"] = epoch["context"]
    report["chart_sequence"] = epoch["chart_sequence"]
    save_run(report)
    return report
