"""Fantasy RPG alignment through the shared Trait engine and static norms."""
from __future__ import annotations
from typing import Any, Mapping
from ephemeraldaddy.analysis.dnd.dnd_definitions import DND_ALIGNMENTS
from ephemeraldaddy.analysis.trait_prediction_index import global_trait_prediction_index
from ephemeraldaddy.core.prediction_norms import trait_norm_values, prediction_norms_reference
from ephemeraldaddy.core.chart import chart_uses_houses
from ephemeraldaddy.core.lilith_mode import LilithSelection, capture_lilith_selection
from ephemeraldaddy.analysis.trait_signatures import chart_prediction_signature


def alignment_traits() -> list[dict[str, Any]]:
    items = []
    for key in ('good', 'evil', 'lawful', 'chaotic'):
        definition = DND_ALIGNMENTS.get(key, {})
        label = str(definition.get('label') or key.title()).strip()
        profile = {name: value for name, value in definition.items() if name not in {'label', 'name', 'confidence', 'color', 'motivation', 'description', 'quotes', 'samples', 'archived'}}
        items.append({'uid': f'dnd_alignment_{key}', 'name': label, 'profile': profile})
    return items


def alignment_parts(
    chart: Any, *, calculate: bool = False,
    selection: LilithSelection | None = None,
    snapshot: Mapping[str, Any] | None = None,
) -> dict[str, dict[str, float]]:
    if chart is None:
        return {}
    selection = selection if selection is not None else capture_lilith_selection()
    if capture_lilith_selection() != selection:
        return {}
    snapshot = snapshot if snapshot is not None else prediction_norms_reference()
    traits = alignment_traits()
    index = global_trait_prediction_index()
    uid = str(getattr(chart, 'chart_uid', '') or '').strip().upper()
    if calculate:
        # The shared scorer captures the original chart signature and forwards
        # both provenance fields to persistence. Unsaved charts are scored only.
        scores = index.score_chart(chart, traits, persist=bool(uid),
                                   selection=selection, snapshot=snapshot)
    else:
        signature = chart_prediction_signature(chart, lilith_mode=selection[0])
        cached = index.results_for_uids(
            [uid], traits, snapshot=snapshot, chart_signatures={uid: signature},
        ).get(uid) if uid else None
        scores = {name: value for name, value in cached.likelihoods.items()
                  if name not in cached.stale_trait_names} if cached else {}
    averages = trait_norm_values(traits, snapshot, include_houses=chart_uses_houses(chart))
    if capture_lilith_selection() != selection:
        return {}
    # The two net alignment coordinates need all four component scores and
    # their baselines. An omitted/stale axis is unknown, not zero deviation.
    if any(trait["name"] not in scores or trait["name"] not in averages for trait in traits):
        return {}
    return {name.casefold(): {'chart': value, 'database': averages[name], 'deviation': value - averages[name]}
            for name, value in scores.items() if name in averages}
