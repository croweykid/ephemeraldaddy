"""Regression tests for Alignment's asynchronous provenance and rendered cache."""
import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtCore", exc_type=ImportError)
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication

from ephemeraldaddy.core.lilith_mode import (
    capture_lilith_selection, configure_lilith_mode, current_lilith_mode,
)
from ephemeraldaddy.analysis.trait_signatures import trait_scoring_policy_prefix
from ephemeraldaddy.gui.features.predictions import alignment_refresh as refresh


def _parts(score=80.):
    return {name: {"chart": score, "database": 50., "deviation": score-50.}
            for name in ("good", "evil", "lawful", "chaotic")}


@pytest.fixture
def controller(monkeypatch):
    app = QApplication.instance() or QApplication([])
    jobs = []
    calculations = []
    results = _parts()

    def calculate(chart, *, calculate, selection, snapshot):
        assert selection == capture_lilith_selection()
        calculations.append(selection)
        return results

    monkeypatch.setattr(refresh, "global_trait_prediction_index", lambda: SimpleNamespace(
        enqueue=lambda job, *, key: jobs.append((job, key))))
    monkeypatch.setattr(refresh, "prediction_norms_reference", lambda: {"norms": 1})
    monkeypatch.setattr(refresh, "alignment_traits", lambda: [{"uid": "one"}])
    monkeypatch.setattr(refresh, "trait_norm_signature", lambda trait, snapshot: str(snapshot))
    monkeypatch.setattr(refresh, "chart_prediction_signature",
                        lambda chart, *, lilith_mode: f"{lilith_mode}:{chart.chart_uid}")
    monkeypatch.setattr(refresh, "alignment_parts", calculate)
    parent = QObject()
    instance = refresh.AlignmentRefreshController(parent)
    previous = current_lilith_mode()
    configure_lilith_mode("Osculating Lilith")
    try:
        yield app, instance, jobs, calculations, results
    finally:
        instance.invalidate()
        app.processEvents()
        configure_lilith_mode(previous)


def test_queued_alignment_jobs_and_cache_are_generation_scoped(controller):
    app, instance, jobs, calculations, results = controller
    chart = SimpleNamespace(chart_uid="UID_TEST")
    delivered = []
    instance.request(chart, delivered.append)
    old_job, old_key = jobs[-1]
    configure_lilith_mode("Mean Lilith")
    configure_lilith_mode("Osculating Lilith")
    old_job()
    app.processEvents()
    assert not calculations and not delivered

    assert instance.request(chart, delivered.append) is None
    new_job, new_key = jobs[-1]
    assert new_key != old_key
    new_job()
    app.processEvents()
    assert delivered == [results]
    assert instance.request(chart, delivered.append) == results
    assert len(jobs) == 2

    configure_lilith_mode("Mean Lilith")
    configure_lilith_mode("Osculating Lilith")
    assert instance.request(chart, delivered.append) is None
    assert len(jobs) == 3


@pytest.mark.parametrize("switch_back", [False, True])
def test_alignment_completion_already_queued_in_qt_is_discarded(controller, switch_back):
    app, instance, jobs, calculations, results = controller
    delivered = []
    chart = SimpleNamespace(chart_uid="UID_TEST")
    instance.request(chart, delivered.append)
    jobs[-1][0]()  # emit completion; queued connection has not delivered it yet
    configure_lilith_mode("Mean Lilith")
    if switch_back:
        configure_lilith_mode("Osculating Lilith")
    app.processEvents()
    assert not delivered
    assert instance.request(chart, delivered.append) is None
    jobs[-1][0]()
    app.processEvents()
    assert delivered == [results]


def test_alignment_render_does_not_restore_legacy_or_other_policy_payload(monkeypatch):
    from ephemeraldaddy.analysis.dnd import alignment_predictions as alignment
    from ephemeraldaddy.gui.features.charts import dnd_predictions_core as core
    from ephemeraldaddy.core import prediction_norms
    monkeypatch.setattr(prediction_norms, "prediction_norms_reference", lambda: {})
    owner = SimpleNamespace()
    chart = SimpleNamespace(chart_uid="ALIGNMENT_TEST_UID")
    monkeypatch.setattr(core, "default_chart_uses_houses", lambda chart: True)
    monkeypatch.setattr(core, "_dnd_alignment_norms_token", lambda owner, **kwargs: "norm")
    previous = current_lilith_mode()
    try:
        configure_lilith_mode("Osculating Lilith")
        old_payload = {"chart_uid": chart.chart_uid, "parts": _parts(60),
                       "key": core._dnd_alignment_cache_key(owner, chart),
                       "scoring_policy": trait_scoring_policy_prefix()}
        configure_lilith_mode("Mean Lilith")
        chart._dnd_alignment_score_parts_cache = old_payload
        owner._dnd_alignment_prediction_view_cache = {core._chart_prediction_cache_identity(chart): old_payload}
        legacy = dict(old_payload)
        legacy.pop("scoring_policy")
        monkeypatch.setattr(core, "_load_persisted_dnd_prediction_payload",
                            lambda chart: {"alignment": legacy})
        calls = []
        def read(chart, *, calculate, selection, snapshot):
            calls.append((calculate, selection))
            return {}
        monkeypatch.setattr(alignment, "alignment_parts", read)
        assert core._dnd_alignment_score_parts(owner, chart, allow_stale=True) == {}
        assert calls == [(False, capture_lilith_selection())]

        fresh = _parts(90)
        monkeypatch.setattr(alignment, "alignment_parts",
                            lambda chart, **kwargs: fresh)
        monkeypatch.setattr(core, "_persist_dnd_prediction_payload", lambda *a: None)
        assert core._dnd_alignment_score_parts(owner, chart, allow_stale=True) == fresh
        assert chart._dnd_alignment_score_parts_cache["scoring_policy"] == trait_scoring_policy_prefix()
        # Within the same calculation policy, manual-rerender may still show
        # a saved chart's stale values pending explicit chart-data refresh.
        chart.birth_date = "changed"
        monkeypatch.setattr(alignment, "alignment_parts",
                            lambda *a, **kw: pytest.fail("same-policy stale view recomputed"))
        assert core._dnd_alignment_score_parts(owner, chart, allow_stale=True) == fresh
    finally:
        configure_lilith_mode(previous)
