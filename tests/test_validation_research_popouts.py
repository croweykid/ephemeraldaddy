"""Regression coverage for the UID-backed validation graph popout."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)

from PySide6.QtCore import Qt, QUrl
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QVBoxLayout

from ephemeraldaddy.gui.settings.modules import validation_research as ui


def test_graph_bar_and_label_update_same_popout_and_open_chart_by_uid(monkeypatch):
    app = QApplication.instance() or QApplication([])
    # Keep the database out of the test; deliver the worker's eventual result
    # after selecting a different bar, just as a delayed real load would.
    class Pool:
        def start(self, work):
            pass

    class PoolType:
        @staticmethod
        def globalInstance():
            return Pool()

    monkeypatch.setattr(ui, "QThreadPool", PoolType)
    opened = []
    parent = QDialog()
    layout = QVBoxLayout(parent)
    first = ui.PlotSelection("0–10%", "1 known match", ("UID_A",))
    second = ui.PlotSelection("10–20%", "2 known matches", ("UID_B", "REMOVED"))
    preview = ui.ResearchPlot(
        title="Known matches", x_label="Percentile", y_label="Count", y_max=3,
        series=[("#79b9aa", [(5, 1, first), (15, 2, second)], False)],
        bars=True, labels=[(5, "0–10%", first), (15, "10–20%", second)],
        chart_opener=opened.append, parent=parent,
    )
    layout.addWidget(preview)
    popout = ui.ResearchGraphPopout(preview, first)
    popout.show()
    app.processEvents()
    assert popout.selection == first
    assert "Loading associated" in popout.info.toPlainText()

    label, payload = popout.plot.hits[1]
    assert payload == second
    QTest.mouseClick(popout.plot, Qt.LeftButton, pos=label.center().toPoint())
    assert popout.selection == second
    popout._labels_loaded({"UID_A": "First", "UID_B": "<Second>"})
    assert "chart:UID_B" in popout.info.toHtml()
    assert "chart:UID_A" not in popout.info.toHtml()
    assert "<Second>" in popout.info.toPlainText()
    assert "1 saved chart UID" in popout.info.toPlainText()
    assert "Database deviation" not in popout.info.toPlainText()

    bar = next(rect for rect, target in popout.plot.hits[2:] if target == first)
    QTest.mouseClick(popout.plot, Qt.LeftButton, pos=bar.center().toPoint())
    assert popout.selection == first
    assert "chart:UID_A" in popout.info.toHtml()
    popout._open_link(QUrl("chart:UID_B"))
    assert not opened
    popout._open_link(QUrl("chart:UID_A"))
    assert opened == ["UID_A"]


def test_preview_click_spawns_popout_with_original_selection(monkeypatch):
    app = QApplication.instance() or QApplication([])
    target = ui.PlotSelection("Top 10%", "One retrieved match", ("UID_A",))
    plot = ui.ResearchPlot(
        title="Cumulative", x_label="Population (%)", y_label="Retrieved (%)",
        series=[("#bda0e4", [(10, 50, target)], True)],
    )
    plot.resize(800, 350)
    plot.show()
    app.processEvents()
    calls = []

    class FakePopout:
        def __init__(self, source, selected):
            calls.append((source, selected))
        def exec(self):
            return 0
        def deleteLater(self):
            pass

    monkeypatch.setattr(ui, "ResearchGraphPopout", FakePopout)
    QTest.mouseClick(plot, Qt.LeftButton, pos=plot.hits[0][0].center().toPoint())
    assert calls == [(plot, target)]
    plot.close()


@pytest.mark.parametrize("mode", ["trait_population", "population_trait", "trait_trait"])
def test_population_association_graph_drilldown(monkeypatch, mode):
    from ephemeraldaddy.gui.settings.modules import population_associations as associations

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(associations.PopulationAssociationsDialog, "_load_catalog", lambda self: None)

    class Pool:
        @staticmethod
        def globalInstance():
            return Pool()

        def start(self, work):
            pass

    monkeypatch.setattr(ui, "QThreadPool", Pool)
    opened = []
    dialog = associations.PopulationAssociationsDialog(
        traits=[], focal_uid="", collections_snapshot=lambda: [], chart_opener=opened.append,
    )
    rows = [
        {"name": "Negative", "kind": "Tag", "count": 1, "population_count": 2,
         "uids": ["UID_A"], "mean_percentile": 20, "correlation": -0.6,
         "adjusted_p_approx": 0.12},
        {"name": "Positive", "kind": "Tag", "count": 2, "population_count": 3,
         "uids": ["UID_B", "REMOVED"], "mean_percentile": 80, "correlation": 0.6,
         "adjusted_p_approx": 0.01},
        {"name": "Other", "kind": "Collection", "count": 1, "population_count": 2,
         "uids": ["UID_C"], "mean_percentile": 10, "correlation": -0.8},
    ]
    dialog.report = {"mode": mode, "trait": "Focal", "results": rows}
    dialog._filter()
    if mode == "trait_population":
        dialog.source.setCurrentIndex(1)  # Tags only; Collection must not appear.
    else:
        dialog.polarity.setCurrentIndex(0)
    dialog.table.sortItems(2, Qt.DescendingOrder)
    dialog.show()
    app.processEvents()
    # Activate the actual preview bar; its sorted visual row is not report row 0.
    calls = []
    real_popout = associations.ResearchGraphPopout

    class CapturePopout:
        def __init__(self, source, selected):
            calls.append((source, selected))

        def exec(self):
            return 0

        def deleteLater(self):
            pass

    monkeypatch.setattr(associations, "ResearchGraphPopout", CapturePopout)
    bar_rect = dialog.table.visualItemRect(dialog.table.item(0, 1))
    QTest.mouseClick(dialog.table.viewport(), Qt.LeftButton, pos=bar_rect.center())
    assert len(calls) == 1
    source, selected = calls[0]
    assert source.positions[:2] == (1, 0)
    assert selected.chart_uids == ("UID_B", "REMOVED")
    assert len(source.targets()) == (2 if mode == "trait_population" else 3)
    # Both preview entry points use the same popout workflow.
    dialog.details_button.click()
    QTest.mouseClick(dialog.table.viewport(), Qt.LeftButton,
                     pos=dialog.table.visualItemRect(dialog.table.item(1, 0)).center())
    assert [target.chart_uids for _, target in calls] == [
        ("UID_B", "REMOVED"), ("UID_B", "REMOVED"), ("UID_A",),
    ]
    monkeypatch.setattr(associations, "ResearchGraphPopout", real_popout)
    popout = real_popout(source, selected)
    popout.show()
    app.processEvents()
    assert popout.selection == selected
    assert popout.plot.item(0, 1).data(associations._BAR_ROLE) == pytest.approx(0.6)
    assert popout.plot.item(1, 1).data(associations._BAR_ROLE) == pytest.approx(-0.6)
    assert "Loading associated" in popout.info.toPlainText()
    # Select a different bar before the asynchronous label lookup completes.
    QTest.mouseClick(popout.plot.viewport(), Qt.LeftButton,
                     pos=popout.plot.visualItemRect(popout.plot.item(1, 1)).center())
    assert popout.selection.chart_uids == ("UID_A",)
    popout._labels_loaded({"UID_A": "First", "UID_B": "<Second>", "UID_C": "Other"})
    assert "chart:UID_A" in popout.info.toHtml()
    assert "chart:UID_B" not in popout.info.toHtml()
    assert ("Spearman rank correlation" if mode == "trait_trait" else
            "mean prediction percentile") in popout.info.toPlainText()
    # The label and picker select the very same graph row and information.
    QTest.mouseClick(popout.plot.viewport(), Qt.LeftButton,
                     pos=popout.plot.visualItemRect(popout.plot.item(0, 0)).center())
    assert popout.selection == selected
    assert popout.picker.currentIndex() == 0
    assert "chart:UID_B" in popout.info.toHtml()
    assert "1 saved chart UID" in popout.info.toPlainText()
    popout.picker.setCurrentIndex(1)
    assert popout.plot.currentRow() == 1
    popout._open_link(QUrl("chart:UID_B"))
    assert not opened
    popout._open_link(QUrl("chart:UID_A"))
    assert opened == ["UID_A"]
    assert dialog.result() == QDialog.Accepted


def test_population_association_receives_validation_chart_opener(monkeypatch):
    from types import SimpleNamespace
    from ephemeraldaddy.gui.settings.modules import population_associations as associations
    from ephemeraldaddy.gui.settings.modules.trait_validation import TraitValidationPanel

    opened = []
    received = []

    class FakeDialog:
        def __init__(self, **kwargs):
            received.append(kwargs)

        def exec(self):
            return 0

        def deleteLater(self):
            pass

    monkeypatch.setattr(associations, "PopulationAssociationsDialog", FakeDialog)
    panel = SimpleNamespace(traits={}, current_uid=lambda: "TRAIT",
                            collections_snapshot=lambda: [], open_chart=opened.append)
    TraitValidationPanel._analysis(panel, "associations")
    received[0]["chart_opener"]("UID_A")
    assert opened == ["UID_A"]
