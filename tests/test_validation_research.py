"""Focused regressions for the additional Trait validation tools."""
from datetime import datetime, timezone
from types import SimpleNamespace

from ephemeraldaddy.analysis import validation_research as research
from ephemeraldaddy.analysis import validation_history as history
from ephemeraldaddy.analysis.trait_signatures import trait_definition_signature


def test_deciles_keep_ties_and_cumulative_curve_uses_actual_coverage():
    report = {"prediction_scores": {"a": 1, "b": 1, "c": 1, "d": 3},
              "reference_uids": ["a", "d", "missing"]}
    graph = research.retrieval_graph_data(report)
    assert graph["bins"][3] == ["a"]
    assert graph["bins"][8] == ["d"]
    assert graph["expected"][3] == 1.5
    assert (25.0, 50.0) in graph["curve"]
    assert graph["curve"][-1] == (100.0, 100.0)
    assert research.cumulative_retrieval_members(graph) == [
        (0.0, 0.0, ()), (25.0, 50.0, ("d",)), (100.0, 100.0, ("d", "a")),
    ]


def test_stratified_selection_is_reproducible_and_balanced():
    scores = {str(i): i for i in range(100)}
    cohort, ranks = research.choose_review_cohort(scores, mode="stratified", size=20, seed=11)
    assert len(set(cohort)) == 20
    assert [sum(int(ranks[u] // 10) == d for u in cohort) for d in range(10)] == [2]*10
    assert research.choose_review_cohort(scores, mode="stratified", size=20, seed=11)[0] == cohort


def test_reference_selection_does_not_use_unscored_uids():
    cohort, _ = research.choose_review_cohort({"a": 1, "b": 2}, mode="reference",
                                             size=20, seed=1, reference=["b", "missing"])
    assert cohort == ["b"]


def test_review_results_leave_insufficient_and_blank_out_of_mean():
    entries = [{"chart_uid": "A", "value": 5},
               {"chart_uid": "B", "value": None, "insufficient_info": True},
               {"chart_uid": "C", "value": None}]
    result = research.review_results(entries, {"A": 95, "B": 50, "C": 5})
    assert result["mean"] == 5
    assert result["rated"] == 1
    assert result["insufficient"] == 1
    assert result["total"] == 3
    assert result["decile_means"][9] == 5
    members = research.review_decile_members(entries, {"A": 95, "B": 50, "C": 5})
    assert members[9] == ["A"]
    assert sum(map(len, members)) == 1


def test_matched_chance_handles_degenerate_strata_without_false_significance():
    report = {"prediction_scores": {"A": 1, "B": 2, "C": 3, "D": 4},
              "reference_uids": ["C", "D"]}
    result = research.matched_chance(report, {"A": "old", "B": "old", "C": "new", "D": "new"},
                                      threshold=50)
    assert result["observed"] == 2
    assert result["unadjusted_expected"] == 1
    assert result["matched_expected"] == 2
    assert result["matched_upper_p_approx"] is None


def test_version_change_never_marks_old_validation_current():
    trait = {"uid": "one", "profile": {"signs": {"Aries": 1}}}
    report = {"trait_uid": "one", "definition_signature": trait_definition_signature(trait),
              "scoring_context": {"scoring_policy": 1, "zodiac": "tropical", "lilith_mode": "legacy"},
              "chart_sequence": 3}
    assert "scoring or norms changed" in history.report_status(
        report, [trait], dict(report["scoring_context"], lilith_mode="mean"), 3)
    assert "scoring or norms changed" in history.report_status(
        report, [trait], dict(report["scoring_context"], scoring_policy=2), 3)
    assert "scoring or norms changed" in history.report_status(
        report, [trait], dict(report["scoring_context"], zodiac="sidereal", ayanamsha="lahiri"), 3)
    assert "database changed" in history.report_status(
        report, [trait], report["scoring_context"], 4)
    assert "unrecorded" in history.report_status({}, [trait], {}, 3)
    assert "unrecorded" in history.report_status(
        dict(report, scoring_context={"scoring_code": "old-source-hash"}), [trait], report["scoring_context"], 3)
    assert "rerun to verify" in history.report_status(report, [trait], report["scoring_context"], 3)


def test_shareable_summary_contains_no_local_chart_identities():
    report = {"kind": "retrieval", "trait_uid": "one", "trait": "Example", "created_at": "2026-12-17",
              "definition_signature": "signature", "scoring_context": {"database": "private/path",
                  "lilith_mode": "mean", "scoring_policy": 2, "zodiac": "tropical"}, "outside_samples": True, "eligible_uids": ["PRIVATE"],
              "scored_uids": ["PRIVATE"], "reference_uids": ["PRIVATE"], "reference_scored": 1,
              "results": [{"threshold": 10, "times_chance": 2}]}
    result = history.export_summary(report)
    assert "PRIVATE" not in str(result)
    assert "private/path" not in str(result)
    assert result["reference_count"] == 1
    assert result["scoring_context"]["scoring_policy"] == 2
    assert result["scoring_context"]["zodiac"] == "tropical"


def test_bundled_evidence_matches_definition_not_name():
    trait = {"uid": "one", "name": "Renamed", "profile": {"signs": {"Aries": 1}}}
    catalog = {"one": {"summary_version": 1, "trait_uid": "one",
                       "definition_signature": trait_definition_signature(trait)}}
    assert history.bundled_summary_for_trait(trait, catalog)["definition_matches"]
    trait["profile"]["signs"]["Aries"] = 2
    assert not history.bundled_summary_for_trait(trait, catalog)["definition_matches"]
