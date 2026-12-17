# Three-Lilith aggregate calculation policy

Supersedes the implementation approach of PR #2318, preserving its feature intent and review findings. Branch base: `922748e3a9f3b5dd9fac0c31153c18b39de9a3be`.

## Identity and storage

- Legacy semantic **Lilith**, **Llilith**, and **True Lilith** always mean **Osculating Lilith**, regardless of the aggregate selection. Explicit Mean/Natural identities stay distinct. Do not relabel ambiguous historic stored coordinates; the existing manual one-time astronomy migration remains authoritative.
- All three coordinates and explicit position/aspect criteria stay available. Aggregate dominance and prevalence use only the selected apogee; default Osculating.
- Settings owns persistence; core calculations accept an explicit mode and do not import Qt. Existing callers can use the configured default. The transitional default can be retired when every workflow captures and passes its calculation context.
- Schema 24 invalidates derived dominance metadata; version 23 retains its existing chart-column migration. No database-wide ephemeris calculation.
- Chart reports show the selected apogee; raw JSON export retains all three.

## Ownership and validation

Canonical owners: core/chart_metrics.py, analysis/body_dynamics_reworked.py, analysis/prediction_context.py, gui/settings/modules/astrology*.py, chart_editor/body_dynamics_worker.py. Existing window callbacks orchestrate cache invalidation and targeted refresh; no new row-ID workflow interfaces. Explicit reference body labels are mode-independent.

Tests cover projection equality, mode provenance, alias identity, unknown-time behavior, exports and worker mode capture. Existing Trait likelihood signatures include the aggregate policy version and mode so old scores are stale.

## Release gates

This port requires execution of focused and broad regression tests, visual verification of settings and live refresh, audit of remaining independently implemented aggregate consumers, in-flight database/trait worker and persisted cache writes, and timing benchmarks. Existing bundled and personal population norm snapshots were generated under previous scoring policies; do not treat them as recalibrated. Regenerate/validate affected reference distributions and Trait validation results explicitly against the chosen Lilith mode before release. Do not automatically regenerate a whole database during startup or settings changes. No performance measurement or runtime suite execution has been performed in the connector environment.
