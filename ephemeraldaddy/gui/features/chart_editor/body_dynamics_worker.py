"""Background calculation worker for Chart Editor Body Dynamics."""

from __future__ import annotations

from PySide6.QtCore import QObject, QThread, Signal, Slot

from ephemeraldaddy.core.chart import Chart

from ephemeraldaddy.analysis.body_dynamics_reworked import calculate_planet_dynamics_scores
from ephemeraldaddy.core.lilith_mode import resolve_lilith_mode


class PlanetDynamicsWorker(QObject):
    """Compute Body Dynamics scores away from the GUI thread."""

    finished = Signal(str, tuple, object)
    failed = Signal(str, tuple, str)

    def __init__(
        self,
        request_id: str,
        signature: tuple[object, ...],
        chart: Chart,
        *, lilith_mode: str | None = None,
    ) -> None:
        super().__init__()
        self._request_id = request_id
        self._signature = signature
        self._chart = chart
        self._lilith_mode = resolve_lilith_mode(lilith_mode)

    @Slot()
    def run(self) -> None:
        try:
            if QThread.currentThread().isInterruptionRequested():
                return
            scores = calculate_planet_dynamics_scores(self._chart, lilith_mode=self._lilith_mode)
            self.finished.emit(self._request_id, self._signature, scores)
        except Exception as exc:  # pragma: no cover - defensive GUI worker path
            self.failed.emit(self._request_id, self._signature, str(exc))
