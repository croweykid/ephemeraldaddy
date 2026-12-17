"""Validation evidence versioning and read-only history. No prediction generation."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Mapping

from ephemeraldaddy.analysis.trait_signatures import stable_hash, trait_definition_signature

# Conservative source fingerprint: a change to scoring code invalidates historical
# comparability even when Trait JSON has not changed. No dependency on Git metadata.
_SCORING_FILES = (
    "analysis/trait_signatures.py", "analysis/trait_prediction_index.py",
    "analysis/weighted_chart_predictor.py", "analysis/prediction_context.py",
    "analysis/traits.py", "core/chart_metrics.py", "core/lilith_mode.py",
    "core/prediction_norms.py",
)


def scoring_context(snapshot=None):
    from ephemeraldaddy.core import db
    from ephemeraldaddy.core.prediction_norms import prediction_norms_reference
    root = Path(__file__).resolve().parents[1]
    sources = {}
    for relative in _SCORING_FILES:
        path = root / relative
        sources[relative] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
    try:
        from ephemeraldaddy.core.lilith_mode import current_lilith_mode
    except ImportError:
        lilith = "legacy"
    else:
        lilith = str(current_lilith_mode())
    snapshot = prediction_norms_reference() if snapshot is None else snapshot
    return {"scoring_code": stable_hash(sources), "lilith_mode": lilith,
            "db_schema": db.SCHEMA_VERSION,
            "norm_snapshot": str(snapshot.get("snapshot_id") or ""),
            "norm_content": stable_hash(snapshot.get("trait_baselines", {})),
            "database": str(db.get_db_path().resolve())}


def analysis_epoch(snapshot=None):
    from ephemeraldaddy.core import db
    from ephemeraldaddy.analysis.trait_prediction_index import global_trait_prediction_index
    return {"context": scoring_context(snapshot),
            "chart_sequence": db.latest_chart_change_sequence(),
            "index_revision": global_trait_prediction_index().revision}


def ensure_same_epoch(before):
    if before != analysis_epoch():
        raise ValueError("Prediction inputs or database changed during the scan. Run again; mixed-version evidence was not saved.")


def report_status(report, traits, context, chart_sequence):
    """Conservative comparison, not a guarantee of unchanged scores or labels."""
    if not report.get("scoring_context"):
        return "Historical — scoring version unrecorded"
    if report["scoring_context"] != context:
        return "Historical — scoring or norms changed"
    definitions = report.get("definitions") or {
        report.get("trait_uid"): report.get("definition_signature")}
    by_uid = {str(t.get("uid") or t.get("trait_uid") or ""): t for t in traits}
    if any(uid not in by_uid or trait_definition_signature(by_uid[uid]) != signature
           for uid, signature in definitions.items()):
        return "Historical — Trait changed or unavailable"
    if report.get("chart_sequence") != chart_sequence:
        return "Historical — database changed"
    return "Recorded context matches — rerun to verify"


def read_history(traits, *, selected_uid="", cancelled=lambda: False):
    from ephemeraldaddy.analysis.trait_validation import storage_directory
    from ephemeraldaddy.core import db
    context = scoring_context()
    sequence = db.latest_chart_change_sequence()
    result, errors = [], []
    for path in sorted((storage_directory() / "runs").glob("*.json"), reverse=True):
        if cancelled():
            return [], []
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(report, Mapping):
                raise ValueError("Expected a report object")
            definitions = report.get("definitions") or {}
            if selected_uid and report.get("trait_uid") != selected_uid and selected_uid not in definitions:
                continue
            result.append({"path": str(path), "created_at": report.get("created_at", ""),
                           "trait": report.get("trait", ""), "kind": report.get("kind", ""),
                           "status": report_status(report, traits, context, sequence)})
        except (OSError, ValueError, TypeError) as exc:
            errors.append(f"{path.name}: {exc}")
    result.sort(key=lambda row: row["created_at"], reverse=True)
    return result, errors


def read_report(path):
    from ephemeraldaddy.analysis.trait_validation import storage_directory
    target = Path(path).resolve()
    if target.parent != (storage_directory() / "runs").resolve() or target.suffix != ".json":
        raise ValueError("Not a local validation report.")
    return json.loads(target.read_text(encoding="utf-8"))


def export_summary(report):
    """Explicit, shareable evidence summary. No chart UIDs, tags or DB paths."""
    context = report.get("scoring_context") or {}
    if report.get("kind") != "retrieval" or not context or not report.get("definition_signature"):
        raise ValueError("Run a versioned known-match analysis before exporting a summary.")
    return {"summary_version": 1, "trait_uid": report["trait_uid"], "trait": report["trait"],
            "definition_signature": report["definition_signature"],
            "created_at": report["created_at"], "scoring_context": {
                key: context.get(key) for key in ("scoring_code", "lilith_mode", "db_schema", "norm_snapshot", "norm_content")},
            "outside_samples": report["outside_samples"],
            "eligible_count": len(report["eligible_uids"]), "scored_count": len(report["scored_uids"]),
            "reference_count": len(report["reference_uids"]), "reference_scored": report["reference_scored"],
            "results": report["results"],
            "interpretation": "Publisher-provided reference-population results; not independent scientific validation."}


def dashboard_rows(traits, *, cancelled=lambda: False):
    """Use completed reports only; do not start analytical work from Settings."""
    from ephemeraldaddy.analysis.trait_validation import storage_directory, trait_uid
    from ephemeraldaddy.core import db
    context = scoring_context()
    sequence = db.latest_chart_change_sequence()
    latest = {}
    for path in (storage_directory() / "runs").glob("*.json"):
        if cancelled():
            return []
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
            if report.get("kind") != "retrieval":
                continue
            uid = report.get("trait_uid")
            # Prefer independent retrieval; retain its precise scope and date.
            key = (bool(report.get("outside_samples")), report.get("created_at", ""))
            if uid not in latest or key > latest[uid][0]:
                latest[uid] = key, report
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    output = []
    for trait in traits:
        uid = trait_uid(trait)
        row = {"uid": uid, "name": trait["name"], "accuracy": trait.get("perceived_accuracy"),
               "lift": None, "reference": 0, "status": "Unverified", "outside": False,
               "date": "", "coverage": ""}
        if uid in latest:
            report = latest[uid][1]
            threshold = next((r for r in report.get("results", []) if r["threshold"] == 10), None)
            row.update(lift=threshold["times_chance"] if threshold else None,
                       reference=report.get("reference_scored", 0),
                       status=report_status(report, traits, context, sequence),
                       outside=bool(report.get("outside_samples")), date=report.get("created_at", ""),
                       coverage=f"{len(report.get('scored_uids', []))}/{len(report.get('eligible_uids', []))}")
        output.append(row)
    return output


def bundled_summary_for_trait(trait, catalog=None):
    """Optional publisher evidence, never merged into local review metadata.

    The release catalog is keyed by permanent Trait UID; edited definitions
    cannot inherit an unqualified validation summary. No data is fabricated.
    """
    if catalog is None:
        path = Path(__file__).with_name("default_trait_validation.json")
        if not path.is_file():
            return None
        catalog = json.loads(path.read_text(encoding="utf-8"))
    uid = str(trait.get("uid") or trait.get("trait_uid") or "")
    summary = catalog.get(uid)
    if not isinstance(summary, Mapping) or summary.get("summary_version") != 1:
        return None
    if summary.get("trait_uid") != uid:
        return None
    return {"summary": dict(summary),
            "definition_matches": summary.get("definition_signature") == trait_definition_signature(trait)}
