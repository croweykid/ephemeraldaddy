"""Temporary Developer Tools UI for reconstructing missing Trait sample UIDs."""
from __future__ import annotations

import json
import re
from datetime import date
from threading import Event

from PySide6.QtCore import QDate, QThread, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDateEdit, QDialog, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout,
)

from ephemeraldaddy.analysis.legacy_trait_reconstruction import (
    LEGACY_UID_CUTOFF, ReconstructionRequest, reconstruct,
)


class _ReconstructionWorker(QThread):
    result_ready = Signal(object)
    failed = Signal(str)
    progress = Signal(str)

    def __init__(self, request=None, parent=None):
        super().__init__(parent)
        self.request = request
        self.cancelled = Event()

    def run(self):
        try:
            if self.request is None:
                from ephemeraldaddy.analysis.traits import list_traits
                result = list_traits(active_only=False)
            else:
                result = reconstruct(self.request, progress=self.progress.emit,
                                     cancelled=self.cancelled.is_set)
            if not self.cancelled.is_set():
                self.result_ready.emit(result)
        except Exception as exc:
            if not self.cancelled.is_set():
                self.failed.emit(str(exc))


class LegacyTraitReconstructionDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Legacy Trait Sample Reconstruction")
        self.resize(820, 680)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._worker = None
        self._traits = []
        self._report = None
        root = QVBoxLayout(self)
        intro = QLabel(
            "Recover candidate original cohorts from legacy Similarities export weights. "
            "The default cutoff is September 8, 2026, when chart UID provenance was introduced. "
            "Use an earlier known creation date when available. Results are hypotheses, not verified provenance. "
            "No Trait or chart is modified."
        )
        intro.setWordWrap(True)
        root.addWidget(intro)
        form = QFormLayout()
        root.addLayout(form)
        self.trait = QComboBox()
        self.trait.currentIndexChanged.connect(self._select_trait)
        form.addRow("Legacy Trait:", self.trait)
        self.cutoff = QDateEdit(QDate(2026, 9, 8))
        self.cutoff.setCalendarPopup(True)
        self.cutoff.setDisplayFormat("yyyy-MM-dd")
        form.addRow("Date added on or before:", self.cutoff)
        self.size = QSpinBox()
        self.size.setRange(0, 100000)
        self.size.setSpecialValueText("Unknown — enter size")
        form.addRow("Original positive sample size:", self.size)
        self.candidates = QLineEdit()
        self.candidates.setPlaceholderText("Optional UID list; blank = all pre-cutoff charts")
        form.addRow("Restrict candidates:", self.candidates)
        self.required = QLineEdit()
        self.required.setPlaceholderText("Optional known original chart UIDs")
        form.addRow("Require members:", self.required)
        self.alternatives = QSpinBox()
        self.alternatives.setRange(1, 10)
        self.alternatives.setValue(3)
        form.addRow("Maximum distinct cohorts:", self.alternatives)
        self.seconds = QSpinBox()
        self.seconds.setRange(1, 60)
        self.seconds.setValue(8)
        form.addRow("Solver seconds per cohort:", self.seconds)
        controls = QHBoxLayout()
        root.addLayout(controls)
        self.start = QPushButton("Reconstruct sample")
        self.start.clicked.connect(self._start)
        controls.addWidget(self.start)
        self.cancel = QPushButton("Cancel")
        self.cancel.clicked.connect(self._cancel)
        controls.addWidget(self.cancel)
        self.copy_report = QPushButton("Copy report (JSON)")
        self.copy_report.clicked.connect(self._copy_report)
        controls.addWidget(self.copy_report)
        self.copy_report.setEnabled(False)
        self.status = QLabel("Loading Trait files…")
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        root.addWidget(self.output, 1)
        self.solution = QComboBox()
        self.copy_uids = QPushButton("Copy selected cohort UIDs")
        self.copy_uids.clicked.connect(self._copy_uids)
        self.copy_uids.setEnabled(False)
        footer = QHBoxLayout()
        footer.addWidget(self.solution, 1)
        footer.addWidget(self.copy_uids)
        root.addLayout(footer)
        self._launch(None)

    def _launch(self, request):
        self._set_busy(True)
        worker = _ReconstructionWorker(request, self)
        self._worker = worker
        worker.progress.connect(self.status.setText)
        worker.result_ready.connect(self._accept_result)
        worker.failed.connect(self._failure)
        worker.finished.connect(self._finished)
        worker.start()

    def _set_busy(self, busy):
        for control in (self.trait, self.cutoff, self.size, self.candidates, self.required,
                        self.alternatives, self.seconds, self.start):
            control.setEnabled(not busy)
        self.cancel.setEnabled(busy)
        if not busy:
            self.start.setEnabled(self.trait.currentIndex() >= 0)

    @Slot()
    def _cancel(self):
        if self._worker is not None:
            self._worker.cancelled.set()
            self.status.setText("Cancelling; an active solver call must return first.")
            self.cancel.setEnabled(False)

    @Slot()
    def _finished(self):
        worker = self._worker
        self._worker = None
        if worker is not None:
            if worker.cancelled.is_set():
                self.status.setText("Cancelled. No Trait data was changed.")
            worker.deleteLater()
        self._set_busy(False)

    @Slot(str)
    def _failure(self, message):
        self.status.setText("Could not reconstruct: " + message)

    @Slot(object)
    def _accept_result(self, result):
        if isinstance(result, list):
            self._traits = sorted(
                (t for t in result if not (t.get("profile", {}).get("sample_uids")
                                          or t.get("profile", {}).get("chartUIDs"))),
                key=lambda t: t["name"].casefold())
            for i, item in enumerate(self._traits):
                self.trait.addItem(item["name"], i)
            self.status.setText(f"{len(self._traits)} Traits without recorded positive sample UIDs.")
            return
        if result.get("cancelled"):
            return
        self._report = result
        self.solution.clear()
        lines = [result["warning"], "", f"Trait: {result['trait']}",
                 f"Cutoff: {result['cutoff']} | sample: {result['sample_size']}",
                 f"Historical baseline charts: {result['historical_proxy_count']:,} | candidates: {result['candidate_count']:,}",
                 f"Loaded hypothetical charts excluded from baseline: {result['hypothetical_charts_excluded_from_baseline']:,}",
                 f"Unknown dates excluded: {result['unknown_date_count']}; missing charts: {len(result['missing_chart_uids'])}",
                 f"Factors used: {len(result['factors'])}; skipped: {len(result['skipped_factors'])}",
                 f"Search termination: {result['termination']}", ""]
        if result["requested_candidates_not_available"]:
            lines.append("Requested UIDs not available: " + ", ".join(result["requested_candidates_not_available"]))
        for i, cohort in enumerate(result["solutions"], 1):
            label = f"Cohort {i} — mean error {cohort['mean_abs_error_pp']:.2f} pp"
            self.solution.addItem(label, i - 1)
            lines.extend([label, f"Rounding-consistent factors: {cohort['rounding_consistent']}/{len(result['factors'])}",
                          f"Solver: {cohort['solver_status']}",
                          *[f"  {c['name']}  [{c['uid']}]" for c in cohort["charts"]],
                          "Factor: target vs observed (%)"])
            for factor, value in zip(result["factors"], cohort["observed"]):
                lines.append(f"  {factor['category']}: {factor['label']} — {factor['target_percent']:.2f} vs {value:.2f}")
            lines.append("")
        if result["skipped_factors"]:
            lines.extend(["Skipped factors (not used as evidence):", *result["skipped_factors"]])
        self.output.setPlainText("\n".join(lines))
        self.copy_report.setEnabled(True)
        self.copy_uids.setEnabled(bool(result["solutions"]))
        self.status.setText(f"Found {len(result['solutions'])} candidate cohorts. Review before using any UID.")

    @Slot(int)
    def _select_trait(self, index):
        if index < 0:
            return
        item = self._traits[index]
        samples = item.get("samples", [])
        self.size.setValue(int(samples[0]) if samples and samples[0] > 0 else 0)
        cutoff = LEGACY_UID_CUTOFF
        try:
            cutoff = min(cutoff, date.fromisoformat(str(item["profile"].get("exported_at", ""))[:10]))
        except ValueError:
            pass
        self.cutoff.setDate(QDate(cutoff.year, cutoff.month, cutoff.day))
        if not samples or not samples[0]:
            self.status.setText("Original sample size unknown; supply a plausible size before running.")

    @staticmethod
    def _uids(text):
        return tuple(dict.fromkeys(v.upper() for v in re.split(r"[,;\s]+", text.strip()) if v))

    @Slot()
    def _start(self):
        if self._worker is not None or self.trait.currentIndex() < 0:
            return
        if self.size.value() < 1:
            self.status.setText("Enter the original positive sample size before running.")
            return
        item = self._traits[self.trait.currentIndex()]
        self._report = None
        self.output.clear()
        self.solution.clear()
        self.copy_report.setEnabled(False)
        self.copy_uids.setEnabled(False)
        self.status.setText("Preparing historical cohort search…")
        cutoff = self.cutoff.date()
        request = ReconstructionRequest(
            item["name"], dict(item["profile"]), date(cutoff.year(), cutoff.month(), cutoff.day()),
            self.size.value(), self._uids(self.candidates.text()), self._uids(self.required.text()),
            self.alternatives.value(), self.seconds.value())
        self._launch(request)

    @Slot()
    def _copy_report(self):
        if self._report is not None:
            QApplication.clipboard().setText(json.dumps(self._report, indent=2, ensure_ascii=False))

    @Slot()
    def _copy_uids(self):
        index = self.solution.currentData()
        if self._report is not None and index is not None:
            uids = [c["uid"] for c in self._report["solutions"][index]["charts"]]
            QApplication.clipboard().setText(json.dumps(uids))

    def reject(self):
        if self._worker is not None:
            self._cancel()
            return
        super().reject()

    def closeEvent(self, event):
        if self._worker is not None:
            self._cancel()
            event.ignore()
        else:
            super().closeEvent(event)


def add_legacy_trait_reconstruction_tool(section_layout):
    """Single removable Developer Tools registration, no window dependencies."""
    button = QPushButton("Reconstruct Legacy Trait Samples…")
    button.setToolTip("Read-only historical sample search; optional SciPy solver.")
    def open_tool():
        dialog = LegacyTraitReconstructionDialog(button.window())
        dialog.open()
    button.clicked.connect(open_tool)
    section_layout.addWidget(button)
    return button
