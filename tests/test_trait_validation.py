from math import isclose

from ephemeraldaddy.analysis import trait_validation as v


def test_tied_percentiles_do_not_depend_on_uid_order():
    ranks = v.percentiles({"B": 1, "A": 1, "C": 3, "D": 4})
    assert ranks == {"A": 25, "B": 25, "C": 62.5, "D": 87.5}
    assert v.percentiles({"A": 3, "B": 3}) == {"A": 50, "B": 50}


def test_chance_uses_actual_selected_count_and_only_scored_references():
    ranks = v.percentiles({str(i): i for i in range(10)})
    result = v.retrieval_metrics(ranks, {"8", "9", "missing"}, (20,))[0]
    assert result["observed"] == 2
    assert result["top_count"] == 2
    assert result["expected"] == .4
    assert result["times_chance"] == 5
    assert isclose(result["enrichment_p"], 1 / 45)


def test_linked_tags_use_hierarchy_and_and_or():
    rows = [
        {"chart_uid": "A", "tags": ["Art.Painting", "Music"]},
        {"chart_uid": "B", "tags": ["art"]},
        {"chart_uid": "C", "tags": ["Martial Arts"]},
    ]
    assert v.linked_population(rows, ["ART", "Music"]) == {"A", "B"}
    assert v.linked_population(rows, ["art", "Music"], "all") == {"A"}
    assert v.linked_population(rows, [], "all") == set()


def test_association_coverage_and_multiple_testing():
    ranks = v.percentiles({str(i): i for i in range(100)})
    results = v.association_rows(ranks, [
        ("Tag", "High", {"95", "96", "97", "98", "99", "missing"}),
        ("Tag", "Low", {"0", "1", "2", "3", "4"}),
        ("Tag", "Tiny", {"1"}),
    ], minimum=5)
    assert {row["name"] for row in results} == {"High", "Low"}
    high = next(row for row in results if row["name"] == "High")
    assert high["count"] == 5 and high["population_count"] == 6
    assert high["mean_percentile"] == 97.5
    assert high["adjusted_p_approx"] >= high["p_approx"]


def test_format_label_omits_absent_fields():
    assert v.format_chart_label({"name": "A", "alias": "B", "from_whence": "C"}) == "A (B) | C"
    assert v.format_chart_label({"name": "A"}) == "A"


def test_local_tag_links_and_immutable_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(v, "storage_directory", lambda: tmp_path)
    v.save_links("TRAIT", {"positive": ["Art", "Music"], "match": "all"})
    first = v.save_run({"version": 1, "results": [1]})
    second = v.save_run({"version": 1, "results": [2]})
    assert first != second
    assert v.load_links("TRAIT") == {"positive": ["Art", "Music"], "anti": [], "match": "all"}
    assert v._read(first, {})["results"] == [1]


def test_trait_correlation_uses_only_shared_coverage_and_preserves_ties():
    left = {"A": 1, "B": 1, "C": 4, "D": 5, "only_left": 100}
    right = {"A": 7, "B": 7, "C": 2, "D": 1, "only_right": 100}
    rho, common = v.rank_correlation(left, right)
    assert common == ["A", "B", "C", "D"]
    assert isclose(rho, -1.0)
    assert v.rank_correlation(left, {uid: 1 for uid in left})[0] is None


def test_population_keys_resolve_hierarchical_tags_without_duplicate_charts():
    rows = [
        {"chart_uid": "A", "tags": ["Art.Painting", "art.Sculpture"], "source": "personal",
         "chart_type": "personal", "relationship_types": []},
        {"chart_uid": "B", "tags": ["art"], "source": "personal",
         "chart_type": "personal", "relationship_types": []},
    ]
    groups = v.population_memberships(rows, [{"id": "art_collection", "name": "Art",
                                              "chart_uids": ["A"]}], with_keys=True)
    tag = next(g for g in groups if g[0] == "Tag" and g[2] == "art")
    collection = next(g for g in groups if g[0] == "Collection" and g[2] == "art_collection")
    assert tag[3] == {"A", "B"}
    assert collection[3] == {"A"}
