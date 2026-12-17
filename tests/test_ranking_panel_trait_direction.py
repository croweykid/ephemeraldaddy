"""Regression coverage for the Database View trait ranking direction."""
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

from ephemeraldaddy.gui import ranking_panel_core as core


SIGNATURE = (("Trait", "#abcdef", "profile"),)
UIDS = ("A", "B", "C", "D")
SCORES = {"A": 90.0, "B": 10.0, "C": 10.0, "D": 60.0}
NAMES = {"A": "High", "B": "Zulu", "C": "Alpha", "D": "Middle"}


class RankingHarness(core.RankingsPanelMixin):
    bottom = False

    def _rankings_trait_is_bottom(self):
        return self.bottom

    def _get_chart_for_filter(self, chart_id):
        return SimpleNamespace(name=NAMES[UIDS[chart_id - 1]])

    def _is_placeholder_chart(self, chart):
        return False

    def _traits_distribution_chart_tokens(self):
        return {uid: "current" for uid in UIDS}

    def _traits_distribution_chart_uid_by_id(self):
        return {index: uid for index, uid in enumerate(UIDS, 1)}


@pytest.fixture
def ranking(monkeypatch):
    monkeypatch.setattr(core, "get_chart_ids_by_uid", lambda uids: {
        uid: UIDS.index(uid) + 1 for uid in uids
    })
    monkeypatch.setattr(core.db, "latest_chart_change_sequence", lambda: 1)
    monkeypatch.setattr(core.db, "chart_changes_since", lambda sequence: [])
    owner = RankingHarness()
    owner._traits_distribution_chart_likelihood_cache = {
        (0, SIGNATURE, uid): {"Trait": score}
        for uid, score in SCORES.items()
    }
    owner._traits_distribution_individual_profile_token_cache = {
        ("profile", uid): "current" for uid in UIDS
    }
    return owner


def query(owner, *, least=False, complete=True, limit=2):
    return owner._rankings_traits_chart_rankings(
        chart_uids=UIDS,
        trait_signature=SIGNATURE,
        selected_trait_name="Trait",
        database_values={"Trait": 0.5},
        limit=limit,
        cache_complete=complete,
        least=least,
    )


def test_bottom_ranks_entire_population_before_limiting(ranking):
    assert [row["chart_uid"] for row in query(ranking, least=True, complete=False)] == ["C", "B"]
    assert [row["chart_uid"] for row in query(ranking, complete=False)] == ["A", "D"]


def test_switch_direction_reuses_full_sorted_cache(ranking):
    assert [row["chart_uid"] for row in query(ranking)] == ["A", "D"]
    assert [row["chart_uid"] for row in query(ranking, least=True)] == ["C", "B"]
    assert [row["chart_uid"] for row in query(ranking)] == ["A", "D"]
    assert len(ranking._rankings_traits_sorted_order_cache) == 1


def test_bottom_first_does_not_change_default_accuracy_review_order(ranking):
    query(ranking, least=True)
    assert [row["chart_uid"] for row in query(ranking, limit=None)] == ["A", "D", "C", "B"]


def test_visible_limits_are_independent_by_direction(ranking):
    assert ranking._rankings_trait_visible_limit("Trait") == 10
    ranking._rankings_trait_visible_limits[(False, "Trait")] = 30
    ranking.bottom = True
    assert ranking._rankings_trait_visible_limit("Trait") == 10
    ranking._rankings_trait_visible_limits[(True, "Trait")] = 20
    ranking.bottom = False
    assert ranking._rankings_trait_visible_limit("Trait") == 30
    ranking.bottom = True
    assert ranking._rankings_trait_visible_limit("Trait") == 20


def test_display_uses_selected_direction(ranking):
    ranking.bottom = True
    rows, has_more = ranking._rankings_traits_rows_for_display(
        chart_uids=UIDS,
        trait_signature=SIGNATURE,
        selected_trait_name="Trait",
        database_values={"Trait": 0.5},
        cache_complete=True,
    )
    assert [row["chart_uid"] for row in rows] == ["C", "B", "D", "A"]
    assert not has_more


def test_heading_uses_actual_direction_and_count(ranking):
    ranking._render_traits_distribution_rankings_html = lambda *args, **kwargs: "Top 10 <b>Trait</b>"
    rows = query(ranking, least=True)
    ranking.bottom = True
    assert ranking._render_rankings_traits_html(
        "Trait", rows, cache_warmed=True, parsed_percent=100,
    ) == "Bottom 2 <b>Trait</b>"
