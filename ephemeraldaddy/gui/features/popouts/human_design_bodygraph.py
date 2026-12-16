"""Human Design bodygraph presentation, uncertainty scan and dialog lifecycle."""
from __future__ import annotations

from collections.abc import Callable
from copy import copy
import logging

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.backend_bases import MouseEvent
from matplotlib.figure import Figure
from PySide6.QtCore import QObject, QPoint, QRunnable, QThreadPool, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import QDialog, QGridLayout, QLabel, QSizePolicy, QToolTip, QWidget

from ephemeraldaddy.analysis.time_sensitivity import (
    TimeSensitivityConfig,
    TimeSensitivityResult,
    birth_date_key_for_chart,
    compute_time_sensitivity,
    load_time_sensitivity_result_for_chart,
)
from ephemeraldaddy.core.chart import Chart
from ephemeraldaddy.core.human_design_system import HumanDesignResult

from .human_design_plot import (
    BODYGRAPH_VERTICAL_OFFSET, CENTER_HALF_HEIGHT, CENTER_HALF_WIDTH, CENTER_POSITIONS,
    GATE_PULSE_INTERVAL_MS, classify_noon_gate_certainty, draw_human_design_chart,
    gate_pulse_alpha,
)

logger = logging.getLogger(__name__)


class _GateScanSignals(QObject):
    completed = Signal(object)


class _GateScanWorker(QRunnable):
    """Use the established scan/cache API with a captured chart, never a window."""

    def __init__(self, chart: Chart, config: TimeSensitivityConfig) -> None:
        super().__init__()
        self.chart = copy(chart)
        self.config = config
        self.signals = _GateScanSignals()

    @Slot()
    def run(self) -> None:
        scan = None
        try:
            uid = str(getattr(self.chart, "chart_uid", "") or "").strip()
            date_key = birth_date_key_for_chart(self.chart)
            scan = load_time_sensitivity_result_for_chart(self.chart, self.config) if uid else None
            if (
                scan is None or scan.chart_uid != uid
                or scan.birth_date_key != date_key or scan.warnings
            ):
                scan = compute_time_sensitivity(self.chart, self.config)
                # The dialog owns a snapshot. Do not write an asynchronous result
                # back under a mutable chart UID: the editor may have changed it.
        except Exception:
            logger.exception("Unable to determine Human Design gate certainty")
            scan = None
        self.signals.completed.emit(scan)


class HumanDesignBodygraph(QWidget):
    """Own bodygraph rendering, hover/click callbacks and certainty animation."""

    def __init__(
        self, dialog: QDialog, chart: Chart, hd_result: HumanDesignResult,
        header_label: QLabel, *, chart_theme_colors: dict[str, str],
        scan_config: TimeSensitivityConfig | None,
        on_gate_selected: Callable[[int], None],
        on_center_selected: Callable[[str], None],
    ) -> None:
        super().__init__(dialog)
        self._dialog = dialog
        self._result = hd_result
        self._colors = chart_theme_colors
        self._header = header_label
        self._header_text = header_label.text()
        self._on_gate_selected = on_gate_selected
        self._on_center_selected = on_center_selected
        self._closed = False
        self._hovered_gate: int | None = None
        self._possible_gates: set[int] = set()
        self._pulsing_artists = []
        self._elapsed_ms = 0
        self._figure = Figure(figsize=(7.9, 10.9))
        self._canvas = FigureCanvas(self._figure)
        self._canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._canvas.mpl_connect("button_press_event", self._click)
        self._canvas.mpl_connect("motion_notify_event", self._hover)

        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._canvas, 0, 0)
        layout.addWidget(header_label, 0, 0, Qt.AlignLeft | Qt.AlignTop)

        self._timer = QTimer(self)
        self._timer.setInterval(GATE_PULSE_INTERVAL_MS)
        self._timer.timeout.connect(self._pulse)
        dialog.finished.connect(self._stop)
        if chart.birthtime_unknown:
            self._render(set(hd_result.active_gates), "Pulsing: provisional (checking certainty)")
            self._header.setToolTip(
                "Gate certainty uses the existing sampled Time Sensitivity scan. "
                "Activation colors, channels, centers and other properties are the selected time snapshot."
            )
            worker = _GateScanWorker(chart, scan_config or TimeSensitivityConfig())
            worker.signals.completed.connect(self._scan_completed, Qt.QueuedConnection)
            QThreadPool.globalInstance().start(worker)
        else:
            self._render(set(), "")

    def _render(self, possible: set[int], note: str) -> None:
        self._possible_gates = possible
        self._elapsed_ms = 0
        self._timer.stop()
        self._hovered_gate = None
        QToolTip.hideText()
        self._header.setText(self._header_text + ("\n" + note if note else ""))
        self._pulsing_artists = draw_human_design_chart(
            self._figure, self._result, chart_theme_colors=self._colors,
            possible_gates=possible,
        )
        if self._pulsing_artists:
            self._timer.start()
        self._canvas.draw_idle()

    @Slot(object)
    def _scan_completed(self, scan: TimeSensitivityResult | None) -> None:
        if self._closed:
            return
        possible, other, valid = classify_noon_gate_certainty(set(self._result.active_gates), scan)
        note = (
            "Steady: definite | Pulsing: possible"
            if valid else "Pulsing: provisional (certainty unavailable)"
        )
        if other:
            note += "\nOther possible gates: " + ", ".join(map(str, sorted(other)))
        self._render(possible, note)

    def _stop(self, _result: int) -> None:
        self._closed = True
        self._timer.stop()
        QToolTip.hideText()

    def _pulse(self) -> None:
        if self._closed or not self._dialog.isVisible() or self._dialog.isMinimized():
            return
        self._elapsed_ms += GATE_PULSE_INTERVAL_MS
        alpha = gate_pulse_alpha(self._elapsed_ms)
        for artist in self._pulsing_artists:
            artist.set_alpha(alpha)
        self._canvas.draw_idle()

    def _gate_at(self, event: MouseEvent) -> int | None:
        if not self._figure.axes or event.inaxes is not self._figure.axes[0]:
            return None
        for line in event.inaxes.lines:
            gid = line.get_gid() or ""
            if not gid.startswith("gate-segment:"):
                continue
            if line.contains(event)[0]:
                value = gid.split(":", 1)[1]
                if value.isdigit():
                    return int(value)
        return None

    def _click(self, event: MouseEvent) -> None:
        if event.xdata is None or event.ydata is None:
            return
        if not self._figure.axes or event.inaxes is not self._figure.axes[0]:
            return
        gate = self._gate_at(event)
        if gate is not None:
            self._on_gate_selected(gate)
            return
        for name, (x, y) in CENTER_POSITIONS.items():
            if (
                abs(event.xdata - x) <= CENTER_HALF_WIDTH
                and abs(event.ydata - (y + BODYGRAPH_VERTICAL_OFFSET)) <= CENTER_HALF_HEIGHT
            ):
                self._on_center_selected(name)
                return

    def _hover(self, event: MouseEvent) -> None:
        gate = self._gate_at(event) if event.x is not None and event.y is not None else None
        if gate == self._hovered_gate:
            return
        self._hovered_gate = gate
        if gate is None:
            QToolTip.hideText()
            return
        text = (
            "<div style='background-color:#000000;color:#ffffff;font-size:18px;"
            "font-weight:700;padding:6px 10px;border:1px solid #ffffff;border-radius:4px;'>"
            f"Gate {gate}" + (" (possible)" if gate in self._possible_gates else "") + "</div>"
        )
        QToolTip.showText(self._canvas.mapToGlobal(QPoint(int(event.x), int(event.y))), text, self._canvas)
