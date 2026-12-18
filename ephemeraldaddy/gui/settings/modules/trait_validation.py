"""Traits Settings validation UI; expensive reads/analyses belong to workers."""
from __future__ import annotations

import json
from threading import Event

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
    QPushButton, QSpinBox, QSplitter, QTabWidget, QVBoxLayout, QWidget,
)

from ephemeraldaddy.analysis import trait_validation as validation
from ephemeraldaddy.gui.features.similarities.cohort_metadata import (
    sample_uids_for_profile, antisample_uids_for_profile,
)


class _Signals(QObject):
    result = Signal(object)
    error = Signal(str)
    progress = Signal(str)
    finished = Signal()


class _Work(QRunnable):
    def __init__(self, task):
        super().__init__()
        self.task = task
        self.signals = _Signals()
        self.cancelled = Event()

    def run(self):
        try:
            result = self.task(self.cancelled.is_set, self.signals.progress.emit)
            if not self.cancelled.is_set():
                self.signals.result.emit(result)
        except Exception as exc:
            if not self.cancelled.is_set():
                self.signals.error.emit(str(exc))
        finally:
            self.signals.finished.emit()


class _TaskDialog(QDialog):
    """Worker owns only plain inputs, not the Settings window."""
    def __init__(self, title, task, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(720, 500)
        self.result_data = None
        root = QVBoxLayout(self)
        self.status = QLabel("Preparing…")
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        root.addWidget(self.output, 1)
        self.close_button = QPushButton("Cancel")
        self.close_button.clicked.connect(self.reject)
        root.addWidget(self.close_button)
        self.work = _Work(task)
        self.work.signals.progress.connect(self.status.setText, Qt.QueuedConnection)
        self.work.signals.result.connect(self._result, Qt.QueuedConnection)
        self.work.signals.error.connect(self._error, Qt.QueuedConnection)
        self.work.signals.finished.connect(self._finished, Qt.QueuedConnection)
        QThreadPool.globalInstance().start(self.work)

    @Slot(object)
    def _result(self, result):
        self.result_data = result
        self.status.setText("Completed")
        self.output.setPlainText(str(result))

    @Slot(str)
    def _error(self, message):
        self.status.setText(message)

    @Slot()
    def _finished(self):
        self.close_button.setText("Close")

    def reject(self):
        self.work.cancelled.set()
        super().reject()


class _TagDialog(QDialog):
    def __init__(self, trait, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Link Tags to " + trait["name"])
        self.resize(680, 520)
        self.uid = validation.trait_uid(trait)
        root = QVBoxLayout(self)
        root.addWidget(QLabel("Reference tags do not change predictions or original samples."))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search available tags…")
        root.addWidget(self.search)
        columns = QHBoxLayout()
        root.addLayout(columns, 1)
        self.lists = []
        for title in ("Positive reference tags", "Anti-trait reference tags"):
            col = QVBoxLayout()
            col.addWidget(QLabel(title))
            widget = QListWidget()
            col.addWidget(widget)
            columns.addLayout(col)
            self.lists.append(widget)
        self.match = QComboBox()
        self.match.addItem("Match any positive tag (OR)", "any")
        self.match.addItem("Match all positive tags (AND)", "all")
        root.addWidget(self.match)
        self.status = QLabel("Reading tags…")
        root.addWidget(self.status)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self._save)
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(QDialogButtonBox.Save).setEnabled(False)
        root.addWidget(self.buttons)
        self.search.textChanged.connect(self._filter)
        uid = self.uid

        def load(cancelled, progress):
            from ephemeraldaddy.core import db
            rows = validation.eligible_population_rows()
            counts = {}
            for row in rows:
                if cancelled():
                    return None
                per_chart = {}
                for t in row["tags"]:
                    parts = t.split(".")
                    for i in range(1, len(parts) + 1):
                        tag = ".".join(parts[:i])
                        per_chart.setdefault(tag.casefold(), tag)
                for key, tag in per_chart.items():
                    counts.setdefault(key, [tag, 0])[1] += 1
            return counts, validation.load_links(uid)

        self.work = _Work(load)
        self.work.signals.result.connect(self._loaded, Qt.QueuedConnection)
        self.work.signals.error.connect(self.status.setText, Qt.QueuedConnection)
        QThreadPool.globalInstance().start(self.work)

    @Slot(object)
    def _loaded(self, result):
        if result is None:
            return
        counts, links = result
        for widget, key in zip(self.lists, ("positive", "anti")):
            selected = {tag.casefold(): tag for tag in links[key]}
            all_keys = set(counts) | set(selected)
            for tag_key in sorted(all_keys):
                tag, count = counts.get(tag_key, (selected.get(tag_key), 0))
                item = QListWidgetItem(f"{tag}  ({count} charts)")
                item.setData(Qt.UserRole, tag)
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if tag_key in selected else Qt.Unchecked)
                widget.addItem(item)
        self.match.setCurrentIndex(max(0, self.match.findData(links["match"])))
        self.status.setText("Membership is resolved from current tags when an analysis runs.")
        self.buttons.button(QDialogButtonBox.Save).setEnabled(True)
        self._filter(self.search.text())

    def _filter(self, text):
        for widget in self.lists:
            for i in range(widget.count()):
                item = widget.item(i)
                item.setHidden(text.casefold() not in item.text().casefold())

    def _save(self):
        links = {"match": self.match.currentData()}
        for widget, key in zip(self.lists, ("positive", "anti")):
            links[key] = [widget.item(i).data(Qt.UserRole) for i in range(widget.count())
                          if widget.item(i).checkState() == Qt.Checked]
        try:
            validation.save_links(self.uid, links)
        except Exception as exc:
            QMessageBox.warning(self, "Could not save links", str(exc))
            return
        self.accept()

    def reject(self):
        self.work.cancelled.set()
        super().reject()


class _AnalysisDialog(_TaskDialog):
    def __init__(self, title, task, parent=None):
        super().__init__(title, task, parent)
        self.copy_button = QPushButton("Copy results (JSON)")
        self.copy_button.setEnabled(False)
        self.copy_button.clicked.connect(self._copy)
        self.layout().insertWidget(2, self.copy_button)

    @Slot(object)
    def _result(self, report):
        if report is None:
            return
        self.result_data = report
        lines = [f"{report['trait']} — {report['created_at']}",
                 f"Current predictions: {len(report['scored_uids']):,} / {len(report['eligible_uids']):,} eligible charts",
                 "Missing or stale predictions are excluded, not scored as zero.",
                 "Results apply to the covered population only.", ""]
        if report["kind"] == "retrieval":
            lines += [f"Known matches covered: {report['reference_scored']} / {len(report['reference_uids'])}",
                      "Top percentile | found | expected by chance | better than chance"]
            for r in report["results"]:
                ratio = "—" if r["times_chance"] is None else f"{r['times_chance']:.2f}×"
                lines.append(f"Top {r['threshold']:2}% | {r['observed']} | {r['expected']:.2f} | {ratio}")
        else:
            lines += ["Population | mean prediction percentile | scored / total | adjusted p (approx.)"]
            for r in report["results"]:
                lines.append(f"{r['kind']}: {r['name']} | {r['mean_percentile']:.1f} | "
                             f"{r['count']}/{r['population_count']} | {r['adjusted_p_approx']:.4g}")
        self.output.setPlainText("\n".join(lines))
        self.status.setText("Completed — automatically saved")
        self.copy_button.setEnabled(True)

    def _copy(self):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(json.dumps(self.result_data, indent=2, ensure_ascii=False))


class TraitValidationPanel(QWidget):
    def __init__(self, *, rate_trait, collections_snapshot, parent=None, open_chart=None):
        super().__init__(parent)
        self.rate_trait = rate_trait
        self.open_chart = open_chart
        self.collections_snapshot = collections_snapshot
        self.traits = {}
        self.work = None
        root = QVBoxLayout(self)
        split = QSplitter(Qt.Horizontal)
        root.addWidget(split, 1)
        left = QWidget()
        ll = QVBoxLayout(left)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find trait…")
        ll.addWidget(self.search)
        self.roster = QListWidget()
        ll.addWidget(self.roster, 1)
        self.archived = QCheckBox("Show archived")
        ll.addWidget(self.archived)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        ll.addWidget(refresh)
        split.addWidget(left)
        right = QWidget()
        rl = QVBoxLayout(right)
        self.title = QLabel("All Traits")
        self.title.setTextFormat(Qt.PlainText)
        font = self.title.font()
        font.setBold(True)
        font.setPointSize(font.pointSize() + 3)
        self.title.setFont(font)
        rl.addWidget(self.title)
        self.description = QLabel()
        self.description.setTextFormat(Qt.PlainText)
        self.description.setWordWrap(True)
        rl.addWidget(self.description)
        self.sample = QPushButton()
        self.anti = QPushButton()
        self.sample.clicked.connect(lambda: self._sample(False))
        self.anti.clicked.connect(lambda: self._sample(True))
        rl.addWidget(self.sample)
        rl.addWidget(self.anti)
        self.rating = QLabel()
        rl.addWidget(self.rating)
        self.publisher = QLabel()
        self.publisher.setWordWrap(True)
        self.publisher.setTextFormat(Qt.PlainText)
        rl.addWidget(self.publisher)
        self.links = QPushButton("Link Tags…")
        self.links.clicked.connect(self._link)
        rl.addWidget(self.links)
        self.tools = []
        for label, callback in (
            ("Population Associations", lambda: self._analysis("associations")),
            ("Find Known Matches", lambda: self._analysis("retrieval")),
            ("Rate Accuracy", self._rate),
            ("Compare Sample Groups", lambda: self._research("samples")),
            ("Compare Against Chance", lambda: self._research("controls")),
        ):
            button = QPushButton(label + "…")
            button.clicked.connect(callback)
            rl.addWidget(button)
            self.tools.append(button)
        self.history_button = QPushButton("Previous Results…")
        self.history_button.clicked.connect(self._history)
        rl.addWidget(self.history_button)
        self.dashboard_button = QPushButton("Release readiness / comparative performance…")
        self.dashboard_button.clicked.connect(self._dashboard)
        rl.addWidget(self.dashboard_button)
        self.status = QLabel("Select a Trait to investigate its predictions.")
        self.status.setWordWrap(True)
        rl.addWidget(self.status)
        rl.addStretch()
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        self.search.textChanged.connect(self._rebuild)
        self.archived.toggled.connect(self._rebuild)
        self.roster.currentItemChanged.connect(self._selected)
        self._selected()

    def refresh(self):
        if self.work is not None:
            return
        def load(cancelled, progress):
            from ephemeraldaddy.analysis.traits import list_traits
            from ephemeraldaddy.analysis.validation_history import bundled_summary_for_trait
            traits = list_traits()
            for trait in traits:
                try:
                    trait["_publisher_validation"] = bundled_summary_for_trait(trait)
                except (OSError, ValueError, TypeError, AttributeError):
                    trait["_publisher_validation"] = None
            return traits
        self.status.setText("Loading Traits…")
        self.work = _Work(load)
        self.work.signals.result.connect(self._loaded, Qt.QueuedConnection)
        self.work.signals.error.connect(self.status.setText, Qt.QueuedConnection)
        self.work.signals.finished.connect(self._finished, Qt.QueuedConnection)
        QThreadPool.globalInstance().start(self.work)

    @Slot()
    def _finished(self):
        self.work = None

    @Slot(object)
    def _loaded(self, traits):
        self.traits = {validation.trait_uid(t): t for t in traits}
        self._rebuild()
        self.status.setText("Select a Trait to investigate its predictions.")

    def _rebuild(self, *_):
        current = self.current_uid()
        self.roster.blockSignals(True)
        self.roster.clear()
        all_item = QListWidgetItem("All Traits")
        all_item.setData(Qt.UserRole, "")
        self.roster.addItem(all_item)
        selected = all_item
        for uid, trait in sorted(self.traits.items(), key=lambda pair: pair[1]["name"].casefold()):
            if trait.get("archived") and not self.archived.isChecked():
                continue
            if self.search.text().casefold() not in trait["name"].casefold():
                continue
            item = QListWidgetItem(trait["name"] + (" (archived)" if trait.get("archived") else ""))
            item.setData(Qt.UserRole, uid)
            self.roster.addItem(item)
            if current == uid:
                selected = item
        self.roster.setCurrentItem(selected)
        self.roster.blockSignals(False)
        self._selected()

    def current_uid(self):
        item = self.roster.currentItem()
        return str(item.data(Qt.UserRole) or "") if item else ""

    def current_trait(self):
        return self.traits.get(self.current_uid())

    def _selected(self, *_):
        trait = self.current_trait()
        self.title.setText(trait["name"] if trait else "All Traits")
        self.description.setText(trait.get("description", "") if trait else
                                 f"{len(self.traits)} Traits. Select an individual Trait to run an analysis.")
        for control in (self.sample, self.anti, self.links, *self.tools[1:]):
            control.setVisible(trait is not None)
        # Population → Traits is also available from the All Traits roster.
        self.tools[0].setVisible(bool(self.traits))
        self.rating.setVisible(trait is not None)
        self.publisher.hide()
        self.dashboard_button.setVisible(trait is None)
        self.dashboard_button.setEnabled(bool(self.traits))
        self.history_button.setEnabled(bool(self.traits))
        if not trait:
            return
        profile = trait["profile"]
        for button, uids, index, label in (
            (self.sample, sample_uids_for_profile(profile), 0, "Original sample"),
            (self.anti, antisample_uids_for_profile(profile), 1, "Anti-trait sample"),
        ):
            known = len(validation.uid_set(uids))
            samples = trait.get("samples") or []
            count = samples[index] if len(samples) > index else None
            button.setText(f"{label}: {count if count is not None else known or 'Unknown'}"
                           + (f" ({known} recorded UIDs)" if known else " — membership unknown"))
            button.setEnabled(bool(known))
        accuracy = trait.get("perceived_accuracy")
        self.rating.setText("Perceived accuracy: " + (f"{accuracy:.2f} / 5" if accuracy is not None else "Unrated"))
        publisher = trait.get("_publisher_validation")
        if publisher:
            summary = publisher["summary"]
            matches = publisher["definition_matches"]
            self.publisher.setText("Publisher research — " + ("matching Trait definition" if matches else "earlier Trait definition")
                + f" · {summary.get('reference_scored', 0)} documented charts scored · {summary.get('created_at', '')[:10]}."
                + " Separate from your local validation; scoring context may differ.")
            self.publisher.show()
        self.links.setText("Link Tag(s) to " + trait["name"])

    def _sample(self, anti):
        trait = self.current_trait()
        if not trait:
            return
        def task(cancelled, progress):
            labels, missing = validation.sample_roster(trait, anti=anti)
            return "\n".join(labels + [f"\n{missing} unresolved chart UIDs"])
        dialog = _TaskDialog("Sample charts — " + trait["name"], task, self)
        dialog.exec()
        dialog.deleteLater()

    def _link(self):
        trait = self.current_trait()
        if trait:
            dialog = _TagDialog(trait, self)
            dialog.exec()
            dialog.deleteLater()

    def _rate(self):
        trait = self.current_trait()
        if trait:
            from ephemeraldaddy.gui.settings.modules.validation_research import launch_assessment
            launch_assessment(self, trait, self.rate_trait, chart_opener=self.open_chart)
            self.refresh()

    def _analysis(self, kind):
        if kind == "associations":
            from ephemeraldaddy.gui.settings.modules.population_associations import PopulationAssociationsDialog
            dialog = PopulationAssociationsDialog(
                traits=[t for t in self.traits.values()
                        if not t.get("archived") or validation.trait_uid(t) == self.current_uid()
                        or self.archived.isChecked()],
                focal_uid=self.current_uid(), collections_snapshot=self.collections_snapshot, parent=self,
                chart_opener=self.open_chart,
            )
            dialog.exec()
            dialog.deleteLater()
            return
        self._research(kind)

    def _research(self, kind):
        trait = self.current_trait()
        if not trait:
            return
        config = QDialog(self)
        config.setWindowTitle("Analysis options — " + trait["name"])
        layout = QFormLayout(config)
        outside = QCheckBox("Exclude recorded original and anti-trait samples")
        if kind != "samples":
            layout.addRow(outside)
        control = QComboBox()
        for label, key in (("Birth decade", "decade"), ("Recorded gender", "gender"),
                           ("Birth decade + recorded gender", "both")):
            control.addItem(label, key)
        if kind == "controls":
            layout.addRow("Compare within", control)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(config.accept)
        buttons.rejected.connect(config.reject)
        layout.addRow(buttons)
        if config.exec() != QDialog.Accepted:
            return
        from ephemeraldaddy.gui.settings.modules.validation_research import ResearchDialog
        dialog = ResearchDialog(trait, kind, outside.isChecked() if kind != "samples" else False,
                                control.currentData(), self, chart_opener=self.open_chart)
        dialog.exec()
        dialog.deleteLater()

    def _history(self):
        from ephemeraldaddy.gui.settings.modules.validation_research import HistoryDialog
        dialog = HistoryDialog(tuple(self.traits.values()), self.current_uid(), self)
        dialog.exec()
        dialog.deleteLater()

    def _dashboard(self):
        from ephemeraldaddy.gui.settings.modules.validation_research import DashboardDialog
        traits = tuple(t for t in self.traits.values()
                       if self.archived.isChecked() or not t.get("archived"))
        dialog = DashboardDialog(traits, self._select_uid, self)
        dialog.exec()
        dialog.deleteLater()

    def _select_uid(self, uid):
        self.search.clear()
        for i in range(self.roster.count()):
            if self.roster.item(i).data(Qt.UserRole) == uid:
                self.roster.setCurrentRow(i)
                break


def populate_traits_tabs(owner, section_layout):
    """Composition boundary: preserve the existing Manager and policy controls."""
    from ephemeraldaddy.gui.features.settings.traits import populate_traits_settings_layout
    from ephemeraldaddy.gui.features.settings.traits_manager import rate_trait_accuracy
    tabs = QTabWidget()
    manager = QWidget(tabs)
    layout = QVBoxLayout(manager)
    populate_traits_settings_layout(owner, layout)
    tabs.addTab(manager, "Manager")

    def collections_snapshot():
        raw = owner._settings.value("manage_charts/custom_collections", "[]")
        try:
            values = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError:
            return []
        return [entry for entry in values if isinstance(entry, dict)] if isinstance(values, list) else []

    def open_chart(uid):
        # Same UID-based Chart Editor navigation used by Database Analytics.
        route = getattr(owner, "_on_similar_chart_link_activated", None)
        if callable(route):
            route(uid, transition_to_chart_view=True)
        else:
            owner.load_chart_by_uid(uid, from_chart_link=True)

    panel = TraitValidationPanel(rate_trait=lambda trait: rate_trait_accuracy(owner, trait),
                                 collections_snapshot=collections_snapshot, parent=tabs,
                                 open_chart=open_chart)
    tabs.addTab(panel, "Validation")
    tabs.currentChanged.connect(lambda index: panel.refresh() if index == 1 else None)
    section_layout.addWidget(tabs, 1)
    manager_list = owner._traits_list_widget
    link_button = QPushButton("Link Tags…")
    layout.addWidget(link_button)

    def link_selected():
        from ephemeraldaddy.gui.features.settings.traits_manager import _selected_trait_metadata
        trait = _selected_trait_metadata(owner)
        if trait:
            dialog = _TagDialog(trait, manager)
            dialog.exec()
            dialog.deleteLater()

    def sync_link():
        selected = manager_list.selectedItems()
        link_button.setEnabled(bool(selected))
        link_button.setText("Link Tag(s) to " + str(selected[0].data(Qt.UserRole + 5))
                            if selected else "Link Tags…")
    link_button.clicked.connect(link_selected)
    manager_list.itemSelectionChanged.connect(sync_link)
    sync_link()
    return tabs
