"""On-demand visual Population Associations research window."""
from __future__ import annotations

import json

from PySide6.QtCore import Qt, QThreadPool, Slot
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFormLayout,
    QHeaderView, QHBoxLayout, QLabel, QPushButton, QRadioButton, QSpinBox,
    QStyledItemDelegate, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from ephemeraldaddy.analysis import trait_validation as validation
from ephemeraldaddy.gui.settings.modules.trait_validation import _TaskDialog, _Work

_BAR_ROLE = Qt.UserRole + 1
_ROW_ROLE = Qt.UserRole + 2


class _CenteredBarDelegate(QStyledItemDelegate):
    """Draw from a neutral midpoint; values are normalized to [-1, 1]."""
    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        value = index.data(_BAR_ROLE)
        if value is None:
            return
        painter.save()
        rect = option.rect.adjusted(5, 5, -5, -5)
        center = rect.center().x()
        half = max(0, rect.width() / 2)
        length = int(min(1.0, abs(float(value))) * half)
        painter.fillRect(rect, option.palette.midlight().color())
        if length:
            x = center if value >= 0 else center - length
            painter.fillRect(x, rect.top(), length, rect.height(),
                             QColor("#76b6a5" if value >= 0 else "#c87979"))
        painter.setPen(QPen(option.palette.text().color()))
        painter.drawLine(center, rect.top(), center, rect.bottom())
        painter.restore()


def _number_item(value):
    item = QTableWidgetItem()
    if value is None:
        item.setText("—")
    else:
        item.setData(Qt.DisplayRole, value)
    return item


class PopulationAssociationsDialog(QDialog):
    def __init__(self, *, traits, focal_uid, collections_snapshot, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Population Associations")
        self.resize(880, 680)
        self.traits = tuple(traits)
        self.collections_snapshot = collections_snapshot
        self.report = None
        self.work = None
        root = QVBoxLayout(self)
        self.modes = QButtonGroup(self)
        for index, label in enumerate((
            "Which populations are associated with this Trait?",
            "Which Traits characterize this population?",
            "Which Traits predict similar people?",
        )):
            radio = QRadioButton(label)
            self.modes.addButton(radio, index)
            root.addWidget(radio)
        self.modes.button(0 if focal_uid else 1).setChecked(True)
        self.modes.idToggled.connect(lambda _id, checked: self._mode_changed() if checked else None)
        form = QFormLayout()
        root.addLayout(form)
        self.trait = QComboBox()
        for trait in sorted(self.traits, key=lambda t: t["name"].casefold()):
            self.trait.addItem(trait["name"], validation.trait_uid(trait))
        self.trait.setCurrentIndex(max(0, self.trait.findData(focal_uid)))
        form.addRow("Selected Trait", self.trait)
        self.population = QComboBox()
        form.addRow("Selected population", self.population)
        self.minimum = QSpinBox()
        self.minimum.setRange(2, 1000000)
        self.minimum.setValue(20)
        form.addRow("Minimum scored population", self.minimum)
        self.outside = QCheckBox("Exclude recorded original and anti-trait samples")
        form.addRow(self.outside)
        options = QHBoxLayout()
        root.addLayout(options)
        self.source = QComboBox()
        self.source.addItems(["Tags & Collections", "Tags only", "Collections only"])
        options.addWidget(self.source)
        self.polarity = QComboBox()
        self.polarity.addItems(["All associations", "Higher / positive", "Lower / inverse"])
        options.addWidget(self.polarity)
        self.run_button = QPushButton("Scan database")
        self.run_button.clicked.connect(self._scan)
        options.addWidget(self.run_button)
        self.cancel_button = QPushButton("Cancel scan")
        self.cancel_button.clicked.connect(self._cancel)
        self.cancel_button.setEnabled(False)
        options.addWidget(self.cancel_button)
        self.status = QLabel("Choose a comparison, then scan on demand.")
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        self.table = QTableWidget(0, 6)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setItemDelegateForColumn(1, _CenteredBarDelegate(self.table))
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.cellDoubleClicked.connect(self._show_members)
        root.addWidget(self.table, 1)
        foot = QHBoxLayout()
        root.addLayout(foot)
        self.copy_button = QPushButton("Copy report (JSON)")
        self.copy_button.setEnabled(False)
        self.copy_button.clicked.connect(self._copy)
        foot.addWidget(self.copy_button)
        self.details_button = QPushButton("Show selected charts")
        self.details_button.setEnabled(False)
        self.details_button.clicked.connect(lambda: self._show_members(self.table.currentRow(), 0))
        foot.addWidget(self.details_button)
        foot.addStretch()
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        foot.addWidget(close)
        self.population.currentIndexChanged.connect(self._update_run_button)
        self.trait.currentIndexChanged.connect(self._update_run_button)
        self.source.currentIndexChanged.connect(self._filter)
        self.polarity.currentIndexChanged.connect(self._filter)
        self.table.itemSelectionChanged.connect(
            lambda: self.details_button.setEnabled(bool(self.table.selectedItems()) and self.work is None)
        )
        self._mode_changed()
        self._load_catalog()

    def _mode_changed(self):
        mode = self.modes.checkedId()
        self.trait.setEnabled(mode != 1 and self.work is None)
        self.population.setEnabled(mode == 1 and self.work is None)
        self.source.setEnabled(mode == 0 and self.work is None)
        self._update_run_button()

    def _update_run_button(self):
        mode = self.modes.checkedId()
        self.run_button.setEnabled(self.work is None and (
            self.population.currentIndex() >= 0 if mode == 1 else self.trait.currentIndex() >= 0
        ))

    def _begin(self, task, receiver):
        if self.work is not None:
            return
        worker = _Work(task)
        self.work = worker
        for control in (*self.modes.buttons(), self.minimum, self.outside, self.trait,
                        self.population, self.source, self.copy_button, self.details_button):
            control.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self._update_run_button()
        worker.signals.progress.connect(self.status.setText, Qt.QueuedConnection)
        worker.signals.result.connect(receiver, Qt.QueuedConnection)
        worker.signals.error.connect(self.status.setText, Qt.QueuedConnection)
        worker.signals.finished.connect(self._finished, Qt.QueuedConnection)
        QThreadPool.globalInstance().start(worker)

    def _load_catalog(self):
        collections = self.collections_snapshot()
        def load(cancelled, progress):
            return [(kind, name, key, len(members)) for kind, name, key, members
                    in validation.association_catalog(collections)]
        self._begin(load, self._catalog_loaded)

    @Slot(object)
    def _catalog_loaded(self, groups):
        self.population.clear()
        for kind, name, key, count in groups:
            self.population.addItem(f"{name} ({kind}, {count} charts)", (kind, key))
        self.status.setText("Choose a comparison, then scan on demand.")

    @Slot()
    def _finished(self):
        was_cancelled = self.work is not None and self.work.cancelled.is_set()
        self.work = None
        for control in (*self.modes.buttons(), self.minimum, self.outside):
            control.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self.copy_button.setEnabled(self.report is not None)
        self.details_button.setEnabled(bool(self.table.selectedItems()))
        self._mode_changed()
        if was_cancelled:
            self.status.setText("Cancelled. Completed reports are retained.")

    def _cancel(self):
        if self.work is not None:
            self.work.cancelled.set()
            self.status.setText("Cancelling…")
            self.cancel_button.setEnabled(False)

    def _scan(self):
        if self.work is not None:
            return
        mode = ("trait_population", "population_trait", "trait_trait")[self.modes.checkedId()]
        focal = str(self.trait.currentData() or "")
        population = self.population.currentData()
        collections = self.collections_snapshot()
        minimum, outside, traits = self.minimum.value(), self.outside.isChecked(), self.traits
        self.report = None
        self.table.setRowCount(0)
        self.status.setText("Reading saved prediction scores…")
        self._begin(lambda cancelled, progress: validation.compare_populations(
            traits, mode=mode, focal_uid=focal, population=population, collections=collections,
            minimum=minimum, outside=outside, cancelled=cancelled, progress=progress), self._loaded)

    @Slot(object)
    def _loaded(self, report):
        if report is None:
            return
        self.report = report
        self._filter()
        mode = report.get("mode", "trait_population")
        if mode == "trait_population":
            coverage = f"{len(report['scored_uids']):,}/{len(report['eligible_uids']):,} charts scored"
        else:
            coverage = f"{len(report['eligible_uids']):,} eligible charts; row-specific coverage"
        skipped = len(report.get("unavailable_traits", []))
        self.status.setText(f"{report['trait']} · {coverage} · {skipped} unavailable Traits · "
                            f"Automatically saved {report['created_at'][:19].replace('T', ' ')} UTC. "
                            "Only current saved predictions are included.")

    def _filter(self, *_):
        if not self.report:
            return
        mode = self.report.get("mode", "trait_population")
        correlation = mode == "trait_trait"
        rows = self.report["results"]
        source, polarity = self.source.currentIndex(), self.polarity.currentIndex()
        def value(row):
            return row["correlation"] if correlation else (row["mean_percentile"] - 50) / 50
        filtered = [(position, row) for position, row in enumerate(rows)
                    if (mode != "trait_population" or source == 0
                        or row["kind"] == ("Tag" if source == 1 else "Collection"))
                    and (polarity == 0 or (value(row) > 0 if polarity == 1 else value(row) < 0))]
        self.table.setSortingEnabled(False)
        self.table.setHorizontalHeaderLabels([
            "Population" if mode == "trait_population" else "Trait",
            "Inverse   |   Positive" if correlation else "0      50      100",
            "Rank correlation" if correlation else "Mean percentile",
            "Scored", "Eligible", "Adjusted p (approx.)",
        ])
        self.table.setRowCount(len(filtered))
        for i, (position, row) in enumerate(filtered):
            name = QTableWidgetItem(f"{row['name']} ({row['kind']})"
                                    if mode == "trait_population" else row["name"])
            name.setData(_ROW_ROLE, position)
            bar = QTableWidgetItem()
            bar.setData(_BAR_ROLE, value(row))
            number = row["correlation"] if correlation else row["mean_percentile"]
            for j, item in enumerate((name, bar, _number_item(round(number, 3)),
                                      _number_item(row["count"]), _number_item(row["population_count"]),
                                      _number_item(None if correlation else row.get("adjusted_p_approx")))):
                self.table.setItem(i, j, item)
        self.table.setSortingEnabled(True)
        self.table.sortItems(2, Qt.DescendingOrder)
        self.copy_button.setEnabled(self.work is None)

    def _show_members(self, row, _column):
        item = self.table.item(row, 0)
        if item is None:
            return
        position = item.data(_ROW_ROLE)
        if self.report is None or position is None:
            return
        uids = tuple(self.report["results"][position]["uids"])
        def task(cancelled, progress):
            from ephemeraldaddy.core import db
            labels = {}
            for offset in range(0, len(uids), 512):
                if cancelled():
                    return None
                labels.update(db.prediction_chart_labels(uids[offset:offset+512]))
            return "\n".join(f"{labels.get(uid, 'Unavailable chart')} [{uid}]"
                              for uid in sorted(uids, key=lambda uid: labels.get(uid, uid).casefold()))
        dialog = _TaskDialog("Associated charts — " + item.text(), task, self)
        dialog.exec()
        dialog.deleteLater()

    def _copy(self):
        if self.report is not None:
            report = self.report
            self._begin(lambda cancelled, progress: json.dumps(report, ensure_ascii=False, indent=2),
                        self._copied)

    @Slot(object)
    def _copied(self, text):
        QApplication.clipboard().setText(text)
        self.status.setText("Report copied.")

    def reject(self):
        if self.work is not None:
            self.work.cancelled.set()
        super().reject()
