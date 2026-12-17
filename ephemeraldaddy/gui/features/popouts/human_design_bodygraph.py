"""Human Design bodygraph presentation, uncertainty scan and dialog lifecycle."""
from __future__ import annotations

from collections.abc import Callable
from copy import copy
import logging

from PySide6.QtGui import QColor, QFont, QPainter, QPalette
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.backend_bases import MouseEvent
from matplotlib.figure import Figure
from PySide6.QtCore import QObject, QPoint, QRunnable, QThreadPool, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QSizePolicy, QSlider,
    QStyle, QStyleOptionSlider, QToolButton, QToolTip, QVBoxLayout, QWidget,
)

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
    possible_center_definitions, pulse_artist_alpha,
)

from .human_design_timeline import (
    DAY_END, bodygraph_render_key, initial_minute, initial_preview_cache,
    original_result_minute, preview_at_minute, preview_progresses_toward_target,
    should_animate_uncertainty, time_label,
    timeline_color, timeline_expanded_by_default,
)

logger = logging.getLogger(__name__)


class _HourglassSlider(QSlider):
    """Use Qt's native slider hit testing with a small painted emoji handle."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(Qt.Horizontal, parent)
        self.setRange(0, DAY_END)
        self.setSingleStep(1)
        self.setPageStep(60)
        self.setMinimumHeight(28)
        self.setAccessibleName("Hypothetical local birth time")
        self.setStyleSheet(
            "QSlider::groove:horizontal {height: 4px; background: rgba(255,255,255,100);}"
            "QSlider::handle:horizontal {width: 20px; margin: -9px 0; background: transparent;}"
        )

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        handle = self.style().subControlRect(
            QStyle.CC_Slider, option, QStyle.SC_SliderHandle, self,
        )
        painter = QPainter(self)
        font = QFont(self.font())
        font.setPixelSize(16)
        painter.setFont(font)
        painter.drawText(handle, Qt.AlignCenter, "⏳")
        painter.end()


class _PreviewSignals(QObject):
    completed = Signal(int, object, str)


class _PreviewWorker(QRunnable):
    def __init__(self, chart: Chart, minute: int) -> None:
        super().__init__()
        self.chart = copy(chart)
        self.minute = minute
        self.signals = _PreviewSignals()

    @Slot()
    def run(self) -> None:
        try:
            result = preview_at_minute(self.chart, self.minute)
        except Exception as exc:
            self.signals.completed.emit(self.minute, None, str(exc))
        else:
            self.signals.completed.emit(self.minute, result, "")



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
        on_gate_selected: Callable[[int, HumanDesignResult, Chart], None],
        on_center_selected: Callable[[str, HumanDesignResult], None],
    ) -> None:
        super().__init__(dialog)
        self._dialog = dialog
        self._result = hd_result
        self._original_chart = copy(chart)
        self._display_chart = self._original_chart
        self._baseline_minute = initial_minute(chart)
        self._original_minute = original_result_minute(chart, hd_result)
        self._display_minute = self._original_minute
        self._requested_minute = self._baseline_minute
        self._preview_cache = initial_preview_cache(self._original_chart, hd_result)
        self._animate_centers = timeline_expanded_by_default(chart)
        self._preview_busy = False
        self._scan_started = False
        self._scan_result = None
        self._scan_config = scan_config or TimeSensitivityConfig()
        self._base_colors = dict(chart_theme_colors)
        self._colors = dict(chart_theme_colors)
        self._original_palette = dialog.palette()
        self._original_autofill = dialog.autoFillBackground()
        self._header = header_label
        # Compact metadata stays above the canvas, never over the Head center.
        self._header_text = "  ·  ".join(header_label.text().splitlines())
        header_label.setTextFormat(Qt.PlainText)
        header_label.setWordWrap(True)
        header_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._on_gate_selected = on_gate_selected
        self._on_center_selected = on_center_selected
        self._closed = False
        self._hovered_gate: int | None = None
        self._possible_gates: set[int] = set()
        self._pulsing_artists = []
        self._render_key = None
        self._elapsed_ms = 0
        self._figure = Figure(figsize=(7.9, 10.9))
        self._canvas = FigureCanvas(self._figure)
        self._canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._canvas.mpl_connect("button_press_event", self._click)
        self._canvas.mpl_connect("motion_notify_event", self._hover)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        overlay = QWidget(self)
        overlay_layout = QVBoxLayout(overlay)
        overlay_layout.setContentsMargins(0, 0, 0, 0)
        overlay_layout.setSpacing(3)
        self._timeline_toggle = QToolButton(overlay)
        self._timeline_toggle.setText("⏳")
        self._timeline_toggle.setCheckable(True)
        self._timeline_toggle.setToolTip("Show/hide hypothetical birth-time timeline")
        self._timeline_toggle.setAccessibleName("Show or hide birth-time timeline")
        font = self._timeline_toggle.font()
        font.setPixelSize(16)
        self._timeline_toggle.setFont(font)
        overlay_layout.addWidget(self._timeline_toggle, 0, Qt.AlignLeft)
        self._timeline = QWidget(overlay)
        timeline_layout = QVBoxLayout(self._timeline)
        timeline_layout.setContentsMargins(4, 0, 4, 0)
        timeline_layout.setSpacing(2)
        controls = QHBoxLayout()
        self._time_text = QLabel(time_label(self._baseline_minute), self._timeline)
        controls.addWidget(self._time_text)
        controls.addStretch()
        reset = QToolButton(self._timeline)
        reset.setText("Reset")
        reset.setToolTip("Return to the initial timeline time")
        reset.clicked.connect(self._reset_preview)
        controls.addWidget(reset)
        timeline_layout.addLayout(controls)
        self._slider = _HourglassSlider(self._timeline)
        self._slider.setValue(self._baseline_minute)
        timeline_layout.addWidget(self._slider)
        endpoints = QHBoxLayout()
        for text in ("00:00", "12:00", "23:59"):
            endpoints.addWidget(QLabel(text, self._timeline))
            if text != "23:59":
                endpoints.addStretch()
        timeline_layout.addLayout(endpoints)
        self._timeline.setMinimumWidth(240)
        overlay_layout.addWidget(self._timeline)
        overlay_layout.addWidget(header_label)
        layout.addWidget(overlay, 0)
        layout.addSpacing(6)
        layout.addWidget(self._canvas, 1)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(40)
        self._preview_timer.timeout.connect(self._start_preview)
        self._slider.valueChanged.connect(self._request_preview)
        self._slider.sliderReleased.connect(self._finish_drag)
        expanded = timeline_expanded_by_default(chart)
        self._timeline.setVisible(expanded)
        self._timeline_toggle.setChecked(expanded)
        self._timeline_toggle.toggled.connect(self._toggle_timeline)

        self._timer = QTimer(self)
        self._timer.setInterval(GATE_PULSE_INTERVAL_MS)
        self._timer.timeout.connect(self._pulse)
        dialog.finished.connect(self._stop)
        self._header.setToolTip(
            "Open timeline: exact selected-time activations, without uncertainty animation. "
            "Closed timeline: possible activations use the sampled Time Sensitivity scan."
        )
        self._refresh_certainty()
        if expanded:
            self._apply_background(self._baseline_minute)
        if self._baseline_minute not in self._preview_cache:
            self._request_preview(self._baseline_minute)

    def _reset_preview(self) -> None:
        if self._slider.value() == self._baseline_minute:
            self._request_preview(self._baseline_minute)
        else:
            self._slider.setValue(self._baseline_minute)

    def _start_certainty_scan(self) -> None:
        if self._scan_started:
            return
        self._scan_started = True
        worker = _GateScanWorker(self._original_chart, self._scan_config)
        worker.signals.completed.connect(self._scan_completed, Qt.QueuedConnection)
        QThreadPool.globalInstance().start(worker)

    def _toggle_timeline(self, expanded: bool) -> None:
        self._timeline.setVisible(expanded)
        if expanded:
            self._timer.stop()
            self._apply_background(self._requested_minute)
        elif self._requested_minute == self._baseline_minute:
            self._colors = dict(self._base_colors)
            self._dialog.setPalette(self._original_palette)
            self._dialog.setAutoFillBackground(self._original_autofill)
            self._figure.patch.set_facecolor(self._colors["background"])
            if self._figure.axes:
                self._figure.axes[0].set_facecolor(self._colors["background"])
            self._canvas.draw_idle()
        self._refresh_certainty()

    def _apply_background(self, minute: int) -> None:
        color = timeline_color(minute)
        self._colors["background"] = color
        palette = self._dialog.palette()
        palette.setColor(QPalette.Window, QColor(color))
        self._dialog.setPalette(palette)
        self._dialog.setAutoFillBackground(True)
        self._figure.patch.set_facecolor(color)
        if self._figure.axes:
            self._figure.axes[0].set_facecolor(color)
        self._canvas.draw_idle()

    def _request_preview(self, minute: int) -> None:
        if self._closed:
            return
        self._requested_minute = minute
        self._apply_background(minute)
        self._time_text.setText(time_label(minute))
        if minute in self._preview_cache:
            self._preview_timer.stop()
            self._show_preview(minute, self._preview_cache[minute])
        else:
            self._time_text.setText(
                time_label(minute) + " · calculating… (showing " + time_label(self._display_minute) + ")"
            )
            self._queue_preview()

    def _queue_preview(self) -> None:
        # Throttle, not debounce: continuous movement must not reset the clock.
        if not self._preview_busy and not self._preview_timer.isActive():
            self._preview_timer.start()

    def _finish_drag(self) -> None:
        self._preview_timer.stop()
        self._start_preview()

    def _start_preview(self) -> None:
        if self._closed or self._preview_busy:
            return
        minute = self._requested_minute
        if minute in self._preview_cache:
            return
        self._preview_busy = True
        worker = _PreviewWorker(self._original_chart, minute)
        worker.signals.completed.connect(self._preview_completed, Qt.QueuedConnection)
        QThreadPool.globalInstance().start(worker)

    @Slot(int, object, str)
    def _preview_completed(self, minute: int, result: object, error: str) -> None:
        self._preview_busy = False
        if self._closed:
            return
        if result is not None:
            self._preview_cache[minute] = result
        if minute == self._requested_minute:
            if result is not None:
                self._show_preview(minute, result)
            else:
                self._time_text.setText(
                    time_label(minute) + " · unavailable (showing " + time_label(self._display_minute) + ")"
                )
                self._time_text.setToolTip(error)
        else:
            # While dragging, useful intermediate snapshots may be displayed.
            # Never show one past the target, on reversal, or after release.
            if (
                result is not None and self._timeline_toggle.isChecked()
                and self._slider.isSliderDown()
                and self._requested_minute not in self._preview_cache
                and preview_progresses_toward_target(
                    self._display_minute, minute, self._requested_minute
                )
            ):
                self._show_preview(minute, result)
            if self._requested_minute not in self._preview_cache:
                self._start_preview()

    def _show_preview(self, minute: int, result: tuple[Chart, HumanDesignResult]) -> None:
        self._display_minute = minute
        self._display_chart, self._result = result
        if minute == self._requested_minute:
            self._time_text.setText(time_label(minute))
        else:
            self._time_text.setText(
                time_label(self._requested_minute) + " · calculating… (showing " + time_label(minute) + ")"
            )
        self._time_text.setToolTip("")
        self._refresh_certainty()

    def _refresh_certainty(self) -> None:
        preview = self._display_minute != self._original_minute
        timeline_open = self._timeline_toggle.isChecked()
        if not should_animate_uncertainty(
            timeline_open=timeline_open, birthtime_unknown=self._original_chart.birthtime_unknown,
            hypothetical=preview,
        ):
            note = ""
            if timeline_open or preview:
                note = (
                    f"Bodygraph: {time_label(self._display_minute)} (time preview, not saved)\n"
                    f"{self._result.hd_type} | {self._result.authority} | {self._result.profile}\n"
                    "Other panels/export: original chart"
                )
            self._render(set(), note)
            return
        self._start_certainty_scan()
        possible, other, valid = classify_noon_gate_certainty(set(self._result.active_gates), self._scan_result)
        note = (
            "Steady: definite | Pulsing: possible"
            if valid else "Pulsing: provisional (certainty unavailable)"
        )
        if other:
            note += "\nOther possible gates: " + ", ".join(map(str, sorted(other)))
        centers = (
            possible_center_definitions(set(self._result.defined_centers), self._scan_result)
            if self._animate_centers else set()
        )
        if centers:
            note += "\nPulsing centers: possible definitions"
        if self._original_chart.birthtime_unknown and not preview:
            note = f"Bodygraph time: {time_label(self._display_minute)} (provisional)\n" + note
        if preview:
            note = (
                f"Preview: {time_label(self._display_minute)} (not saved)\n"
                f"{self._result.hd_type} | {self._result.authority} | {self._result.profile}\n"
                "Other panels/export: original chart\n" + note
            )
        self._render(possible, note, possible_centers=centers)

    def _render(self, possible: set[int], note: str, *, possible_centers: set[str] | None = None) -> None:
        self._possible_gates = possible
        self._hovered_gate = None
        QToolTip.hideText()
        header = self._header_text + ("\n" + note if note else "")
        if self._header.text() != header:
            self._header.setText(header)
        key = bodygraph_render_key(self._result, possible, possible_centers or set())
        if key == self._render_key:
            return
        self._render_key = key
        self._elapsed_ms = 0
        self._timer.stop()
        self._pulsing_artists = draw_human_design_chart(
            self._figure, self._result, chart_theme_colors=self._colors,
            possible_gates=possible, possible_centers=possible_centers,
        )
        if self._pulsing_artists and not self._timeline_toggle.isChecked():
            self._timer.start()
        self._canvas.draw_idle()

    @Slot(object)
    def _scan_completed(self, scan: TimeSensitivityResult | None) -> None:
        if self._closed:
            return
        self._scan_result = scan
        if not self._timeline_toggle.isChecked():
            self._refresh_certainty()

    def _stop(self, _result: int) -> None:
        self._closed = True
        self._preview_timer.stop()
        self._timer.stop()
        QToolTip.hideText()

    def _pulse(self) -> None:
        if (self._closed or self._timeline_toggle.isChecked()
                or not self._dialog.isVisible() or self._dialog.isMinimized()):
            return
        self._elapsed_ms += GATE_PULSE_INTERVAL_MS
        for artist in self._pulsing_artists:
            artist.set_alpha(pulse_artist_alpha(artist, self._elapsed_ms))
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
            self._on_gate_selected(gate, self._result, self._display_chart)
            return
        for name, (x, y) in CENTER_POSITIONS.items():
            if (
                abs(event.xdata - x) <= CENTER_HALF_WIDTH
                and abs(event.ydata - (y + BODYGRAPH_VERTICAL_OFFSET)) <= CENTER_HALF_HEIGHT
            ):
                self._on_center_selected(name, self._result)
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
