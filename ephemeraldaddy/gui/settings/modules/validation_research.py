"""Validation research displays; analysis and file reads run in existing workers."""
from __future__ import annotations

import json
import random

from PySide6.QtCore import Qt, QPointF, QRectF, Slot
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton, QSpinBox,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ephemeraldaddy.analysis import validation_research as research
from ephemeraldaddy.analysis import validation_history as history
from ephemeraldaddy.analysis import trait_validation as validation
from ephemeraldaddy.gui.settings.modules.trait_validation import _TaskDialog


def _number(value, digits=2):
    return "—" if value is None else f"{value:.{digits}f}"


class ResearchPlot(QWidget):
    """Small palette-aware plot with data-point selection."""
    def __init__(self, *, title, x_label, y_label, x_max=100, y_max=100,
                 series=(), bars=False, chance=False, on_select=None, parent=None):
        super().__init__(parent)
        self.title, self.x_label, self.y_label = title, x_label, y_label
        self.x_max, self.y_max = max(x_max, 1), max(y_max, 1)
        self.series, self.bars, self.chance = series, bars, chance
        self.on_select = on_select
        self.hits = []
        self.setMinimumHeight(250)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        palette = self.palette()
        foreground = palette.text().color()
        painter.setPen(foreground)
        painter.drawText(QRectF(0, 4, self.width(), 20), Qt.AlignCenter, self.title)
        rect = QRectF(55, 30, max(1, self.width()-76), max(1, self.height()-78))
        def point(x, y):
            return QPointF(rect.left()+rect.width()*x/self.x_max,
                           rect.bottom()-rect.height()*y/self.y_max)
        for i in range(6):
            y = i*self.y_max/5
            p = point(0, y)
            painter.setPen(palette.mid().color())
            painter.drawLine(p, point(self.x_max, y))
            painter.setPen(foreground)
            painter.drawText(QRectF(0, p.y()-9, 49, 18), Qt.AlignRight|Qt.AlignVCenter, f"{y:g}")
            x = i*self.x_max/5
            p = point(x, 0)
            painter.drawText(QRectF(p.x()-26, p.y()+3, 52, 16), Qt.AlignCenter, f"{x:g}")
        painter.drawText(QRectF(rect.left(), self.height()-22, rect.width(), 20),
                         Qt.AlignCenter, self.x_label)
        painter.save()
        painter.translate(12, rect.center().y())
        painter.rotate(-90)
        painter.drawText(QRectF(-rect.height()/2, -10, rect.height(), 20), Qt.AlignCenter, self.y_label)
        painter.restore()
        if self.chance:
            painter.setPen(QPen(palette.text().color(), 1, Qt.DashLine))
            painter.drawLine(point(0, 0), point(self.x_max, self.y_max))
        self.hits = []
        for color, points, connect in self.series:
            pen = QPen(QColor(color), 2)
            painter.setPen(pen)
            painter.setBrush(QColor(color))
            previous = None
            for x, y, payload in points:
                if y is None:
                    previous = None
                    continue
                p = point(x, y)
                if self.bars and not connect:
                    width = max(2, rect.width()/self.x_max*6)
                    bar = QRectF(p.x()-width/2, p.y(), width, max(1, rect.bottom()-p.y()))
                    painter.drawRect(bar)
                    self.hits.append((bar, payload))
                else:
                    if connect and previous is not None:
                        painter.drawLine(previous, p)
                    painter.drawEllipse(p, 4, 4)
                    self.hits.append((QRectF(p.x()-8, p.y()-8, 16, 16), payload))
                    previous = p
        painter.end()

    def mousePressEvent(self, event):
        if self.on_select:
            for rect, payload in reversed(self.hits):
                if payload is not None and rect.contains(event.position()):
                    self.on_select(payload)
                    return
        super().mousePressEvent(event)


def show_members(parent, uids, title="Charts"):
    uids = tuple(uids)
    def task(cancelled, progress):
        from ephemeraldaddy.core import db
        labels = []
        for start in range(0, len(uids), 400):
            if cancelled():
                return None
            chunk = uids[start:start+400]
            rows = db.load_chart_rows_for_uids(chunk)
            labels.extend(validation.format_chart_label(dict(rows[uid])) if uid in rows
                          else f"Unavailable chart [{uid}]" for uid in chunk)
        return "\n".join(sorted(labels, key=str.casefold))
    dialog = _TaskDialog(title, task, parent)
    dialog.exec()
    dialog.deleteLater()


class ResearchDialog(_TaskDialog):
    def __init__(self, trait, kind, outside=False, control="decade", parent=None):
        self.kind = kind
        super().__init__({"retrieval": "Find Known Matches", "samples": "Compare Sample Groups",
                          "controls": "Compare Against Chance"}[kind] + " — " + trait["name"],
                         lambda cancelled, progress: research.run_research(
                             trait, kind=kind, outside=outside, control=control,
                             cancelled=cancelled, progress=progress), parent)
        self.resize(850, 750)

    @Slot(object)
    def _result(self, report):
        if report is None:
            return
        self.result_data = report
        self.status.setText(f"Automatically saved · {len(report['scored_uids']):,}/{len(report['eligible_uids']):,} eligible charts scored")
        layout = self.layout()
        lines = []
        if self.kind == "retrieval":
            graphs = report["graphs"]
            bins = graphs["bins"]
            lines.append(f"Known matches scored: {report['reference_scored']}/{len(report['reference_uids'])}")
            points = [(i*10+5, len(group), group) for i, group in enumerate(bins)]
            expected = [(i*10+5, value, None) for i, value in enumerate(graphs["expected"])]
            maximum = max([1]+[y for _,y,_ in points+expected])
            layout.insertWidget(1, ResearchPlot(title="Known matches by prediction decile (green); chance (gold)",
                x_label="Prediction percentile", y_label="Charts", y_max=maximum*1.15,
                series=[("#79b9aa", points, False), ("#c9aa73", expected, True)],
                bars=True, on_select=lambda uids: show_members(self, uids, "Known matches")))
            layout.insertWidget(2, ResearchPlot(title="Cumulative retrieval vs random chance",
                x_label="Top share of scored charts (%)", y_label="Known matches retrieved (%)",
                series=[("#bda0e4", [(x,y,None) for x,y in graphs["curve"]], True)], chance=True))
            lines.append("Threshold | found | expected | times chance | p (unadjusted)")
            for row in report["results"]:
                lines.append(f"Top {row['threshold']}% | {row['observed']} | {row['expected']:.2f} | "
                             f"{_number(row['times_chance'])}× | {_number(row['enrichment_p'], 5)}")
        elif self.kind == "samples":
            series = []
            colors = ["#bda0e4", "#ce8b87", "#79b9aa", "#c9aa73", "#87a9d7"]
            for color, group in zip(colors, report["results"]):
                points = [(i*10+5, 100*len(uids)/group["scored"] if group["scored"] else None,
                           uids) for i,uids in enumerate(group["bins"])]
                series.append((color, points, True))
                lines.append(f"{group['name']}: {group['scored']}/{group['total']} scored; median percentile {_number(group['median'])}")
            layout.insertWidget(1, ResearchPlot(title="Sample groups: percentile distributions",
                x_label="Prediction percentile", y_label="Group share (%)", series=series,
                on_select=lambda uids: show_members(self, uids)))
            if not report["sample_membership_known"]:
                lines.append("Outside-sample comparison unavailable: incomplete original membership.")
        else:
            r = report["results"]
            lines.extend([f"Control: {report['control']} · {r['strata_count']} strata",
                          f"Observed top-decile known matches: {r['observed']}",
                          f"Expected without matching: {r['unadjusted_expected']:.2f}",
                          f"Expected with matching: {r['matched_expected']:.2f}",
                          f"Matched upper-tail p (normal approximation): {_number(r['matched_upper_p_approx'], 5)}",
                          "Matched chance and unadjusted chance are complementary comparisons, not a causal verdict."])
        self.output.setPlainText("\n".join(lines))
        button = QPushButton("Copy report (JSON)")
        button.clicked.connect(lambda: QApplication.clipboard().setText(json.dumps(report, indent=2)))
        layout.insertWidget(layout.count()-1, button)


class HistoryDialog(_TaskDialog):
    def __init__(self, traits, uid="", parent=None):
        super().__init__("Previous Validation Results",
                         lambda cancelled, progress: history.read_history(
                             traits, selected_uid=uid, cancelled=cancelled), parent)
        self.resize(880, 520)
        self.rows = []

    @Slot(object)
    def _result(self, data):
        self.rows, errors = data
        self.status.setText(f"{len(self.rows)} saved runs · {len(errors)} unreadable reports")
        self.output.hide()
        table = QTableWidget(len(self.rows), 4)
        table.setHorizontalHeaderLabels(["Date (UTC)", "Trait / population", "Analysis", "Version status"])
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        for i, row in enumerate(self.rows):
            for j, key in enumerate(("created_at", "trait", "kind", "status")):
                item = QTableWidgetItem(str(row[key]))
                item.setData(Qt.UserRole, row["path"])
                table.setItem(i,j,item)
        table.setSortingEnabled(True)
        table.resizeColumnsToContents()
        self.layout().insertWidget(1,table,1)
        open_button = QPushButton("Open selected report")
        open_button.clicked.connect(lambda: self._open(table, False))
        self.layout().insertWidget(2,open_button)
        export_button = QPushButton("Export selected known-match summary…")
        export_button.clicked.connect(lambda: self._open(table, True))
        self.layout().insertWidget(3,export_button)
        if errors:
            self.output.show()
            self.output.setPlainText("\n".join(errors))

    def _open(self, table, export):
        item = table.currentItem()
        if item is None:
            return
        path = item.data(Qt.UserRole)
        if export:
            destination, _ = QFileDialog.getSaveFileName(self, "Export validation summary",
                                                         "trait-validation-summary.json", "JSON (*.json)")
            if not destination:
                return
            def task(cancelled, progress):
                from pathlib import Path
                report = history.read_report(path)
                summary = history.export_summary(report)
                if cancelled():
                    return None
                validation._write(Path(destination), summary)
                return "Exported shareable summary (no chart identities)."
        else:
            def task(cancelled, progress):
                return json.dumps(history.read_report(path), indent=2, ensure_ascii=False)
        dialog = _TaskDialog("Saved validation report", task, self)
        dialog.exec()
        dialog.deleteLater()


def launch_assessment(parent, trait, legacy_callback):
    """Preserve the legacy dialog and store new assessment runs independently."""
    config = QDialog(parent)
    config.setWindowTitle("Rate Accuracy — " + trait["name"])
    form = QFormLayout(config)
    mode = QComboBox()
    for label, key in (("Existing top predictions / saved ratings", "legacy"),
                       ("Blind stratified across deciles", "stratified"),
                       ("Random sample", "random"), ("Top predictions (new run)", "top"),
                       ("Bottom predictions", "bottom"), ("Linked positive tags", "reference")):
        mode.addItem(label, key)
    form.addRow("Assessment", mode)
    size = QSpinBox()
    size.setRange(10, 200)
    size.setValue(50)
    form.addRow("Charts", size)
    outside = QCheckBox("Exclude recorded original and anti-trait samples")
    form.addRow(outside)
    blind = QCheckBox("Hide tags and sample markers during review")
    blind.setChecked(True)
    form.addRow(blind)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.accepted.connect(config.accept)
    buttons.rejected.connect(config.reject)
    form.addRow(buttons)
    def sync():
        active = mode.currentData() != "legacy"
        for control in (size,outside,blind):
            control.setEnabled(active)
        if mode.currentData() == "stratified":
            blind.setChecked(True)
            blind.setEnabled(False)
    mode.currentIndexChanged.connect(sync)
    sync()
    if config.exec() != QDialog.Accepted:
        return
    selected = mode.currentData()
    if selected == "legacy":
        legacy_callback(trait)
        return
    sample_size, independent, hidden = size.value(), outside.isChecked(), blind.isChecked()
    seed = random.SystemRandom().randrange(2**63)
    frozen, saved = {}, []
    def query(progress, cancelled):
        loaded = research.load_scores(trait, outside=independent, cancelled=cancelled)
        if loaded is None:
            return []
        report, _ = loaded
        chosen, ranks = research.choose_review_cohort(report["prediction_scores"], mode=selected,
            size=sample_size, seed=seed, reference=report["reference_uids"])
        if not chosen:
            raise ValueError("No eligible charts in the requested assessment.")
        frozen.update(report=report, ranks=ranks, order=chosen)
        return [{"chart_uid": uid, "name": "", "value": None} for uid in chosen]
    from ephemeraldaddy.gui.settings.modules.trait_reviews import RateAccuracyDialog
    dialog = RateAccuracyDialog(trait_name=trait["name"], entries=[], query=query,
        save=lambda entries: saved.extend(dict(row) for row in entries),
        trait_profile=trait["profile"], parent=parent, assessment_mode=selected, blind=hidden)
    dialog.exec()
    dialog.deleteLater()
    if not frozen or not saved or not any(r["value"] is not None or r.get("insufficient_info") for r in saved):
        return
    def finish(cancelled, progress):
        report = frozen["report"]
        report.update(kind="assessment", mode=selected, blind=hidden, seed=seed,
                      requested_size=sample_size, cohort_uids=frozen["order"],
                      cohort_percentiles=frozen["ranks"], ratings=saved,
                      results=research.review_results(saved, frozen["ranks"]))
        validation.save_run(report)
        return report
    result = AssessmentResultsDialog("Assessment saved separately", finish, parent)
    result.exec()
    result.deleteLater()


class AssessmentResultsDialog(_TaskDialog):
    @Slot(object)
    def _result(self, report):
        if report is None:
            return
        self.result_data = report
        r = report["results"]
        self.status.setText(f"Saved independently · {_number(r['mean'])} / 5 · "
                            f"{r['rated']}/{r['total']} rated · {r['insufficient']} insufficient info")
        self.output.setPlainText("Mean rating by prediction decile; blank bins had no assessable ratings.\n"
            + "\n".join(f"{i*10}–{(i+1)*10}%: {_number(value)} ({r['decile_counts'][i]} rated)"
                        for i,value in enumerate(r["decile_means"])))
        self.layout().insertWidget(1, ResearchPlot(title="Accuracy across prediction deciles",
            x_label="Prediction percentile", y_label="Mean rating /5", y_max=5,
            series=[("#bda0e4", [(i*10+5, value, None)
                                  for i,value in enumerate(r["decile_means"])], True)]))



class DashboardDialog(_TaskDialog):
    """Aggregate evidence without silently turning historical ratings into proof."""
    def __init__(self, traits, select_trait, parent=None):
        self.select_trait = select_trait
        super().__init__("Trait release readiness",
                         lambda cancelled, progress: history.dashboard_rows(traits, cancelled=cancelled), parent)
        self.resize(920, 740)

    @Slot(object)
    def _result(self, rows):
        self.output.hide()
        self.status.setText("Legacy accuracy ratings and saved retrieval runs are separate evidence. "
                            "No automatic release verdict; historical results are not current verification.")
        table = QTableWidget(len(rows), 7)
        table.setHorizontalHeaderLabels(["Trait", "Accuracy /5", "Top 10% × chance",
            "Known matches", "Scope", "Coverage", "Version status"])
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        points, older = [], []
        for i,row in enumerate(rows):
            values = (row["name"], row["accuracy"], row["lift"], row["reference"],
                      "Outside samples" if row["outside"] else "All scored", row["coverage"], row["status"])
            for j,value in enumerate(values):
                item = QTableWidgetItem()
                if isinstance(value,(int,float)):
                    item.setData(Qt.DisplayRole,value)
                else:
                    item.setText(str(value) if value is not None else "—")
                item.setData(Qt.UserRole,row["uid"])
                table.setItem(i,j,item)
            if row["accuracy"] is not None and row["lift"] is not None:
                target = older if row["status"].startswith("Historical") else points
                target.append((row["lift"],row["accuracy"],row["uid"]))
        table.setSortingEnabled(True)
        table.resizeColumnsToContents()
        table.cellDoubleClicked.connect(lambda row,col: self._select(table.item(row,0).data(Qt.UserRole)))
        self.layout().insertWidget(1,table,1)
        maximum = max([2]+[x for x,y,uid in points+older])
        plot = ResearchPlot(title="Accuracy vs better than chance (gray: historical)",
                            x_label="Times chance (1 = chance)", y_label="Legacy perceived accuracy /5",
                            x_max=maximum*1.05,y_max=5,
                            series=[("#bda0e4",points,False),("#999999",older,False)],
                            on_select=self._select)
        self.layout().insertWidget(2,plot)
        self.result_data = rows

    def _select(self, uid):
        self.select_trait(uid)
        self.accept()
