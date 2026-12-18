"""Queue automatic alignment scoring without doing numerical work in render()."""
from __future__ import annotations
import copy
from dataclasses import dataclass
from typing import Any, Callable
from PySide6.QtCore import QObject, Qt, Signal, Slot
from ephemeraldaddy.analysis.dnd.alignment_predictions import alignment_parts, alignment_traits
from ephemeraldaddy.analysis.trait_prediction_index import global_trait_prediction_index
from ephemeraldaddy.analysis.trait_signatures import chart_prediction_signature
from ephemeraldaddy.core.lilith_mode import LilithSelection, capture_lilith_selection
from ephemeraldaddy.core.prediction_norms import prediction_norms_reference, trait_norm_signature


@dataclass(frozen=True)
class _AlignmentToken:
    chart_uid: str
    chart_signature: str
    norm_signatures: tuple[str, ...]
    selection: LilithSelection


class AlignmentRefreshController(QObject):
    completed = Signal(object, object)

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self._token: _AlignmentToken | None = None
        self._done: _AlignmentToken | None = None
        self._parts: dict[str, Any] | None = None
        self._apply: Callable[..., Any] | None = None
        self.completed.connect(self._deliver, Qt.QueuedConnection)

    def request(self, chart: Any, apply: Callable[[dict[str, Any]], None]) -> dict[str, Any] | None:
        selection = capture_lilith_selection()
        norms = prediction_norms_reference()
        token = _AlignmentToken(
            str(getattr(chart, 'chart_uid', '') or '').strip().upper(),
            chart_prediction_signature(chart, lilith_mode=selection[0]),
            tuple(trait_norm_signature(t, norms) for t in alignment_traits()),
            selection,
        )
        if capture_lilith_selection() != selection:
            self.invalidate()
            return None
        self._apply = apply
        if token == self._done:
            # This cached chart owns the view now; another chart's pending
            # completion must not run its newly installed callback.
            self._token = None
            return self._parts
        if token == self._token:
            return None
        self._token = token
        snapshot = copy.deepcopy(chart)
        def calculate() -> None:
            if capture_lilith_selection() != selection:
                return
            try:
                parts = alignment_parts(snapshot, calculate=True, selection=selection, snapshot=norms)
            except Exception:
                import logging
                logging.getLogger(__name__).exception('Automatic alignment calculation failed')
                parts = {}
            if capture_lilith_selection() != selection:
                return
            try:
                self.completed.emit(token, parts)
            except RuntimeError:
                pass
        global_trait_prediction_index().enqueue(calculate, key=('alignment-view', id(self), token))

    def invalidate(self) -> None:
        self._token = None
        self._apply = None

    @Slot(object, object)
    def _deliver(self, token: _AlignmentToken, parts: dict[str, Any]) -> None:
        if token != self._token:
            return
        # A queued Qt completion can outlast a mode change even if no new
        # chart render has requested another job (including switch-back).
        if capture_lilith_selection() != token.selection:
            self.invalidate()
            return
        norms = prediction_norms_reference()
        if tuple(trait_norm_signature(t, norms) for t in alignment_traits()) != token.norm_signatures:
            self.invalidate()
            return
        self._done = token if parts else None
        self._parts = parts if parts else None
        self._token = None
        if self._apply:
            self._apply(parts)
