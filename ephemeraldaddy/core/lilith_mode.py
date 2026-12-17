"""Aggregate scoring policy; independent of Qt and astronomical storage.

Legacy body identities remain Osculating Lilith regardless of this setting.
Callers may pass an explicit mode for deterministic experiments. The process
default is configured at the GUI settings boundary, not read by core code.
"""
from __future__ import annotations

from collections.abc import Mapping, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from threading import RLock
from typing import Any

from ephemeraldaddy.core.body_identity import (
    CANONICAL_LILITH_BODIES, MEAN_LILITH, NATURAL_LILITH, OSCULATING_LILITH,
    canonicalize_semantic_body_name,
)

LILITH_MODES = (OSCULATING_LILITH, MEAN_LILITH, NATURAL_LILITH)
DEFAULT_LILITH_MODE = OSCULATING_LILITH
_selected_mode = DEFAULT_LILITH_MODE
_selection_generation = 0
_selection_lock = RLock()
_scoped_mode: ContextVar[str | None] = ContextVar("aggregate_lilith_mode", default=None)
LilithSelection = tuple[str, int]


def normalize_lilith_mode(value: object) -> str:
    mode = str(value or "").strip()
    return mode if mode in LILITH_MODES else DEFAULT_LILITH_MODE


def current_lilith_mode() -> str:
    return _selected_mode


def configure_lilith_mode(value: object) -> str:
    global _selected_mode, _selection_generation
    normalized = normalize_lilith_mode(value)
    with _selection_lock:
        if normalized != _selected_mode:
            _selected_mode = normalized
            _selection_generation += 1
        return _selected_mode


def capture_lilith_selection() -> LilithSelection:
    """Capture the selected mode and its session-local change generation."""
    with _selection_lock:
        return _selected_mode, _selection_generation


@contextmanager
def guard_lilith_selection(selection: LilithSelection) -> Iterator[bool]:
    """Serialize a short cache commit against changes to the selection."""
    with _selection_lock:
        yield selection == (_selected_mode, _selection_generation)


@contextmanager
def using_lilith_mode(mode: str) -> Iterator[None]:
    """Pin implicit core scoring calls to one job's captured mode, per context."""
    token = _scoped_mode.set(normalize_lilith_mode(mode))
    try:
        yield
    finally:
        _scoped_mode.reset(token)


def resolve_lilith_mode(mode: str | None = None) -> str:
    return (_scoped_mode.get() or current_lilith_mode()) if mode is None else normalize_lilith_mode(mode)


def lilith_is_eligible(body: object, mode: str) -> bool:
    canonical = canonicalize_semantic_body_name(body)
    return canonical not in CANONICAL_LILITH_BODIES or canonical == mode


def visible_lilith_positions(positions: Mapping[str, Any], mode: str) -> dict[str, Any]:
    return {body: value for body, value in positions.items() if lilith_is_eligible(body, mode)}


def filter_lilith_aspects(aspects: Any, mode: str) -> list[dict]:
    return [
        aspect for aspect in (aspects or [])
        if isinstance(aspect, dict)
        and lilith_is_eligible(aspect.get("p1", ""), mode)
        and lilith_is_eligible(aspect.get("p2", ""), mode)
    ]
