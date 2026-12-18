# LEGACY CHART ID WARNING: any chart_id reference in this file is transitional compatibility only; new code must use chart_uid/Chart UID and must not introduce new chart ID reliance.
# ephemeraldaddy/core/db.py

from __future__ import annotations

import json
import csv
import math
import shutil
import sqlite3
import sys
import threading
import uuid
import logging
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Iterable, List, Mapping, Tuple, Optional

from zoneinfo import ZoneInfo
from ephemeraldaddy.core.chart import (
    Chart,
    apply_time_specific_metadata_policy,
    chart_uses_houses,
    compute_unknown_sign_positions,
)
from ephemeraldaddy.core.chart_data_fields import (
    NonastralPatch,
    require_nonastral_data_fields,
)
from ephemeraldaddy.core.chart_types import (
    CHART_TYPE_EVENT,
    CHART_TYPE_HYPOTHETICAL,
    CHART_TYPE_NONHUMAN_ENTITY,
    CHART_TYPE_PARASOCIAL,
    CHART_TYPE_PERSONAL,
    CHART_TYPE_PERSONAL_TRANSIT,
    CHART_TYPE_PUBLIC_DB,
    CHART_TYPE_SYNASTRY,
    SOURCE_EVENT,
    SOURCE_HYPOTHETICAL,
    SOURCE_NONHUMAN_ENTITY,
    SOURCE_PARASOCIAL,
    SOURCE_PERSONAL,
    SOURCE_PERSONAL_TRANSIT,
    SOURCE_PUBLIC_DB,
    SOURCE_SYNASTRY,
    SOURCE_USER_SUBMITTED,
    normalize_chart_type,
)
from ephemeraldaddy.core.body_identity import CANONICAL_LILITH_BODIES
from ephemeraldaddy.core.lilith_mode import LILITH_MODES, current_lilith_mode
from ephemeraldaddy.core.interpretations import JONES_PLANETS, RELATION_TYPE, SENTIMENT_OPTIONS
from ephemeraldaddy.analysis import body_dynamics_reworked
from ephemeraldaddy.analysis.bazi_getter import UNKNOWN_BAZI_VALUE, build_bazi_chart_data
from ephemeraldaddy.core.diagnostics import report_recoverable_error

logger = logging.getLogger(__name__)


DB_DIR = Path.home() / ".ephemeraldaddy"
DB_PATH = DB_DIR / "charts.db"
BACKUP_FILENAME_PREFIX = "ephemeraldaddy_dbbackup_"
BACKUP_FILENAME_SUFFIX = ".db"
BACKUP_PACKAGE_FILENAME_SUFFIX = ".edbackup"
MAX_AUTO_BACKUPS = 10
_AUTO_BACKUP_CREATED = False
_SCHEMA_READY = False
_SCHEMA_READY_DB_PATH: Path | None = None
_SCHEMA_READY_LOCK = threading.Lock()
_TABLE_COLUMNS_CACHE: dict[tuple[Path, str, int], set[str]] = {}
_DB_SESSION_ID = uuid.uuid4().hex

BODY_DYNAMICS_ROLE_VALUES: set[str] = {"antagonist", "enabler", "escalator"}
BODY_DYNAMICS_ROLE_MODE_KEY = "__lilith_mode"

CHART_DB_EXPORT_LOCKED_COLUMNS: set[str] = {
    "auto_generated",
    "id",
    "chart_uid",
    "name",
    "datetime_iso",
    "birth_place",
    "tz_name",
    "lat",
    "lon",
    "created_at",
    "chart_type",
    "source",
    "birthtime_unknown",
    "signs_unknown",
    "unknown_signs",
    "is_placeholder",
    "is_deceased",
    "birth_month",
    "birth_day",
    "birth_year",
    "is_current",
}

CHART_EXPORT_HIDDEN_COLUMNS: set[str] = {
    "is_current",
}

CHART_EXPORT_LABEL_OVERRIDES: dict[str, str] = {
    "chart_type": "Category",
}

CHART_EXPORT_DEFAULTS: dict[str, Any] = {
    "chart_uid": "",
    "body_dynamics_roles": "",
    "alias": "",
    "from_whence": "",
    "gender": "",
    "birth_place": "",
    "tz_name": "",
    "used_utc_fallback": 0,
    "sentiments": "",
    "relationship_types": "",
    "tags": "",
    "comments": "",
    "emoji_portrait": "",
    "enneagram_type": '["0", "0"]',
    "tritype": "[0, 0, 0]",
    "mbti": '["?", "?", "?", "?"]',
    "rectification_notes": "",
    "positive_sentiment_intensity": 0,
    "negative_sentiment_intensity": 0,
    "familiarity": 0,
    "alignment_score": None,
    "cultural_contribution_score": None,
    "sexiness_score": 0,
    "matched_expectations": 0,
    "familiarity_factors": "",
    "age_when_first_met": 0,
    "year_first_encountered": None,
    "current_relationship": 1,
    "last_encounter": None,
    "data_rating": "blank",
    "social_score": 0,
    "birthtime_unknown": 0,
    "retcon_time_used": 0,
    "signs_unknown": 0,
    "unknown_signs": "",
    "retcon_hour": None,
    "retcon_minute": None,
    "rectification_range_used": 0,
    "rectification_range_start_minute": None,
    "rectification_range_end_minute": None,
    "derived_birth_data_signature": "",
    "derived_positions": "",
    "derived_retrogrades": "",
    "derived_houses": "",
    "derived_houses_po": "",
    "derived_aspects": "",
    "dominant_sign_weights": "",
    "dominant_planet_weights": "",
    "dominant_nakshatra_weights": "",
    "dominant_element_weights": "",
    "dominant_mode": "",
    "modal_distribution": "",
    "human_design_gates": "",
    "human_design_lines": "",
    "human_design_channels": "",
    "human_design_type": "",
    "human_design_authority": "",
    "human_design_profile": "",
    "bazi_year_pillar": "",
    "bazi_month_pillar": "",
    "bazi_day_pillar": "",
    "bazi_hour_pillar": "",
    "bazi_year_element": "",
    "bazi_month_element": "",
    "bazi_day_element": "",
    "bazi_hour_element": "",
    "is_placeholder": 0,
    "is_deceased": 0,
    "birth_month": 0,
    "birth_day": 0,
    "birth_year": 0,
    "death_month": 0,
    "death_day": 0,
    "death_year": 0,
    "deathtime_unknown": 0,
    "death_hour": 0,
    "death_minute": 0,
    "death_place": "",
    "is_current": 0,
    "profile_pic": "",
}


def _ensure_alignment_score_nullable(conn: sqlite3.Connection) -> None:
    row = conn.execute("PRAGMA table_info(charts)").fetchall()
    alignment_rows = [info for info in row if str(info[1]) == "alignment_score"]
    if not alignment_rows:
        return
    alignment_info = alignment_rows[0]
    alignment_not_null = bool(alignment_info[3])
    if not alignment_not_null:
        return

    conn.execute("ALTER TABLE charts RENAME TO charts_legacy_alignment_not_null")
    _create_charts_table(conn)

    legacy_columns = _table_columns(conn, "charts_legacy_alignment_not_null")
    new_table_info = conn.execute("PRAGMA table_info(charts)").fetchall()
    ordered_new_columns = [str(info[1]) for info in new_table_info]
    transferable_columns = [column for column in ordered_new_columns if column in legacy_columns]
    quoted_columns = ", ".join([f'"{column}"' for column in transferable_columns])
    conn.execute(
        f"""
        INSERT INTO charts ({quoted_columns})
        SELECT {quoted_columns}
        FROM charts_legacy_alignment_not_null
        """
    )
    conn.execute("DROP TABLE charts_legacy_alignment_not_null")
    _create_indexes(conn)


def _ensure_sentiment_metrics_nullable(conn: sqlite3.Connection) -> None:
    table_info = conn.execute("PRAGMA table_info(charts)").fetchall()
    target_columns = {
        "positive_sentiment_intensity",
        "negative_sentiment_intensity",
        "familiarity",
    }
    not_null_targets = {
        str(info[1])
        for info in table_info
        if str(info[1]) in target_columns and bool(info[3])
    }
    if not not_null_targets:
        return

    conn.execute("ALTER TABLE charts RENAME TO charts_legacy_sentiment_metrics_not_null")
    _create_charts_table(conn)

    legacy_columns = _table_columns(conn, "charts_legacy_sentiment_metrics_not_null")
    new_table_info = conn.execute("PRAGMA table_info(charts)").fetchall()
    ordered_new_columns = [str(info[1]) for info in new_table_info]
    transferable_columns = [column for column in ordered_new_columns if column in legacy_columns]
    quoted_columns = ", ".join([f'"{column}"' for column in transferable_columns])
    conn.execute(
        f"""
        INSERT INTO charts ({quoted_columns})
        SELECT {quoted_columns}
        FROM charts_legacy_sentiment_metrics_not_null
        """
    )
    conn.execute("DROP TABLE charts_legacy_sentiment_metrics_not_null")
    _create_indexes(conn)


def _normalize_chart_type(value: Optional[str]) -> str:
    """Backward-compatible private alias for existing internal call sites."""
    return normalize_chart_type(value)


def _normalize_source(value: Optional[str]) -> str:
    """Legacy alias for call sites still using `source` naming."""
    return normalize_chart_type(value)


def _is_personal_chart_type_for_age_inference(value: Optional[str]) -> bool:
    """
    Return True only for explicit personal chart types used in age inference.

    Unknown/blank chart types are intentionally excluded so that non-personal
    records are never accidentally treated as personal.
    """
    normalized = (value or "").strip().lower().replace(" ", "_")
    return normalized in {CHART_TYPE_PERSONAL, SOURCE_USER_SUBMITTED}


# UID migration rule: chart_uid is the durable app-wide chart identifier.
# The integer charts.id column is retained only as a local SQLite row key for
# ordering, joins, and bounded internal lookup adapters while older call sites
# are migrated. New cross-feature metadata, cache keys, relationships, exports,
# and user-visible references should use chart_uid instead of chart_id.
SCHEMA_VERSION = 24

CHART_UID_LENGTH = 16
UID_FINALIZATION_MIGRATION_KEY = "chart_uid_finalization_v1"

_SENTIMENT_CANONICAL_BY_KEY = {
    option.strip().lower(): option for option in SENTIMENT_OPTIONS
}

# Optional back-compat aliases used to normalize legacy renamed labels.
# Keys and values are normalized case-insensitively during processing.
DEFAULT_SENTIMENT_RENAMES: dict[str, str] = {
    "crush": "lil crush",
    "little crush": "lil crush",
}


def _table_columns_uncached(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _connection_database_path(conn: sqlite3.Connection) -> Path | None:
    try:
        row = conn.execute("PRAGMA database_list").fetchone()
    except sqlite3.Error:
        return None
    if row is None or not row[2]:
        return None
    try:
        return Path(str(row[2])).resolve()
    except OSError:
        return Path(str(row[2]))


def _active_database_path() -> Path:
    try:
        return DB_PATH.resolve()
    except OSError:
        return DB_PATH


def _connection_schema_version(conn: sqlite3.Connection) -> int | None:
    try:
        row = conn.execute("PRAGMA schema_version").fetchone()
    except sqlite3.Error:
        return None
    if row is None:
        return None
    try:
        return int(row[0])
    except (TypeError, ValueError):
        return None


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    """Return table columns, using a schema-versioned cache for the active DB."""
    connection_path = _connection_database_path(conn)
    schema_version = _connection_schema_version(conn)
    if (
        _SCHEMA_READY
        and _SCHEMA_READY_DB_PATH == DB_PATH
        and connection_path is not None
        and connection_path == _active_database_path()
        and schema_version is not None
    ):
        cache_key = (DB_PATH, table, schema_version)
        cached = _TABLE_COLUMNS_CACHE.get(cache_key)
        if cached is not None:
            return set(cached)
        _invalidate_table_columns_cache(table)
        columns = _table_columns_uncached(conn, table)
        _TABLE_COLUMNS_CACHE[cache_key] = set(columns)
        return columns
    return _table_columns_uncached(conn, table)


def _invalidate_table_columns_cache(table: str | None = None) -> None:
    if table is None:
        _TABLE_COLUMNS_CACHE.clear()
        return
    for cache_key in list(_TABLE_COLUMNS_CACHE):
        if cache_key[1] == table:
            _TABLE_COLUMNS_CACHE.pop(cache_key, None)


def _charts_table_exists(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        """
        SELECT 1
        FROM sqlite_master
        WHERE type = 'table'
          AND name = 'charts'
        """
    ).fetchone()
    return row is not None


def _normalize_chart_uid(value: Any) -> str | None:
    text = str(value or "").strip().upper()
    if not text:
        return None
    normalized = "".join(character for character in text if character.isalnum())
    if len(normalized) < 8:
        return None
    return normalized[:64]


def parse_reminds_me_of_uids(value: Any) -> list[str]:
    """Return stable chart UIDs from a legacy single UID or new JSON list value."""
    if value is None:
        return []
    candidates: list[Any]
    if isinstance(value, (list, tuple)):
        candidates = list(value)
    else:
        text = str(value or "").strip()
        if not text:
            return []
        try:
            decoded = json.loads(text)
        except (TypeError, ValueError):
            decoded = None
        if isinstance(decoded, list):
            candidates = decoded
        else:
            candidates = [text]

    normalized_uids: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        normalized_uid = _normalize_chart_uid(candidate)
        if normalized_uid is None or normalized_uid in seen:
            continue
        normalized_uids.append(normalized_uid)
        seen.add(normalized_uid)
    return normalized_uids


def serialize_reminds_me_of_uids(uids: Iterable[Any] | None) -> str:
    """Serialize Reminds Me Of chart UIDs as JSON while keeping values normalized."""
    normalized_uids = parse_reminds_me_of_uids(uids if isinstance(uids, str) else list(uids or []))
    if not normalized_uids:
        return ""
    return json.dumps(normalized_uids, separators=(",", ":"))


def _sync_reciprocal_reminds_me_of_links(
    conn: sqlite3.Connection,
    source_chart_uid: str | None,
    linked_chart_uids: Iterable[Any] | None,
) -> None:
    """Add missing reciprocal Reminds Me Of UID links for the saved chart."""
    source_uid = _normalize_chart_uid(source_chart_uid)
    if source_uid is None:
        return
    desired_uids = [
        uid
        for uid in parse_reminds_me_of_uids(linked_chart_uids)
        if uid != source_uid
    ]
    if not desired_uids:
        return

    placeholders = ",".join("?" for _uid in desired_uids)
    rows = conn.execute(
        f"SELECT chart_uid, reminds_me_of FROM charts WHERE chart_uid IN ({placeholders})",
        desired_uids,
    ).fetchall()
    for raw_uid, raw_reminds_me_of in rows:
        row_uid = _normalize_chart_uid(raw_uid)
        if row_uid is None or row_uid == source_uid:
            continue
        row_reminds_me_of = parse_reminds_me_of_uids(raw_reminds_me_of)
        if source_uid in row_reminds_me_of:
            continue
        conn.execute(
            "UPDATE charts SET reminds_me_of = ? WHERE chart_uid = ?",
            (serialize_reminds_me_of_uids([*row_reminds_me_of, source_uid]), row_uid),
        )


def _generate_chart_uid(existing_uids: set[str] | None = None) -> str:
    existing = existing_uids if existing_uids is not None else set()
    while True:
        candidate = uuid.uuid4().hex[:CHART_UID_LENGTH].upper()
        if candidate not in existing:
            existing.add(candidate)
            return candidate


def _ensure_chart_uids(conn: sqlite3.Connection) -> None:
    if not _charts_table_exists(conn):
        return
    columns = _table_columns(conn, "charts")
    if "chart_uid" not in columns:
        conn.execute("ALTER TABLE charts ADD COLUMN chart_uid TEXT")

    rows = conn.execute("SELECT id, chart_uid FROM charts ORDER BY id ASC").fetchall()
    seen: set[str] = set()
    for chart_id, raw_uid in rows:
        normalized_uid = _normalize_chart_uid(raw_uid)
        if normalized_uid is None or normalized_uid in seen:
            normalized_uid = _generate_chart_uid(seen)
        else:
            seen.add(normalized_uid)
        if normalized_uid != raw_uid:
            conn.execute(
                "UPDATE charts SET chart_uid = ? WHERE id = ?",
                (normalized_uid, int(chart_id)),
            )


def _create_charts_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS charts (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            chart_uid         TEXT,
            name              TEXT NOT NULL,
            alias             TEXT,
            from_whence       TEXT,
            gender            TEXT,
            birth_place       TEXT,
            datetime_iso      TEXT NOT NULL,
            tz_name           TEXT,
            lat               REAL NOT NULL,
            lon               REAL NOT NULL,
            used_utc_fallback INTEGER NOT NULL DEFAULT 0,
            sentiments        TEXT,
            relationship_types TEXT,
            tags              TEXT,
            reminds_me_of     TEXT,
            comments          TEXT,
            emoji_portrait    TEXT,
            enneagram_type    TEXT NOT NULL DEFAULT '["0", "0"]',
            tritype           TEXT NOT NULL DEFAULT '[0, 0, 0]',
            mbti              TEXT NOT NULL DEFAULT '["?", "?", "?", "?"]',
            quotes            TEXT,
            rectification_notes TEXT,
            biography         TEXT,
            chart_data_source TEXT,
            alternate_chart_uid TEXT,
            positive_sentiment_intensity INTEGER,
            negative_sentiment_intensity INTEGER,
            familiarity INTEGER,
            alignment_score INTEGER,
            cultural_contribution_score INTEGER,
            sexiness_score INTEGER NOT NULL DEFAULT 0,
            weirdness_score REAL,
            weirdness_formula_version INTEGER,
            weirdness_norm_signature TEXT,
            matched_expectations INTEGER NOT NULL DEFAULT 0,
            familiarity_factors TEXT,
            age_when_first_met INTEGER NOT NULL DEFAULT 0,
            year_first_encountered INTEGER,
            current_relationship INTEGER NOT NULL DEFAULT 1,
            last_encounter INTEGER,
            data_rating TEXT NOT NULL DEFAULT 'blank',
            social_score INTEGER NOT NULL DEFAULT 0,
            birthtime_unknown INTEGER NOT NULL DEFAULT 0,
            signs_unknown    INTEGER NOT NULL DEFAULT 0,
            unknown_signs    TEXT,
            retcon_time_used  INTEGER NOT NULL DEFAULT 0,
            retcon_hour       INTEGER,
            retcon_minute     INTEGER,
            rectification_range_used INTEGER NOT NULL DEFAULT 0,
            rectification_range_start_minute INTEGER,
            rectification_range_end_minute INTEGER,
            derived_birth_data_signature TEXT,
            derived_positions TEXT,
            derived_retrogrades TEXT,
            derived_houses TEXT,
            derived_houses_po TEXT,
            derived_aspects TEXT,
            dominant_sign_weights TEXT,
            dominant_planet_weights TEXT,
            dominant_nakshatra_weights TEXT,
            dominant_element_weights TEXT,
            enneagram_type_weights TEXT,
            dominant_enneagram_type INTEGER,
            top_three_enneagram_types TEXT,
            dominant_mode TEXT,
            modal_distribution TEXT,
            body_dynamics_roles TEXT,
            human_design_gates TEXT,
            human_design_lines TEXT,
            human_design_channels TEXT,
            human_design_type TEXT,
            human_design_authority TEXT,
            human_design_profile TEXT,
            bazi_year_pillar TEXT,
            bazi_month_pillar TEXT,
            bazi_day_pillar TEXT,
            bazi_hour_pillar TEXT,
            bazi_year_element TEXT,
            bazi_month_element TEXT,
            bazi_day_element TEXT,
            bazi_hour_element TEXT,
            chart_type        TEXT NOT NULL DEFAULT 'personal',
            source            TEXT NOT NULL DEFAULT 'personal',
            is_placeholder    INTEGER NOT NULL DEFAULT 0,
            is_deceased       INTEGER NOT NULL DEFAULT 0,
            birth_month       INTEGER,
            birth_day         INTEGER,
            birth_year        INTEGER,
            death_month       INTEGER,
            death_day         INTEGER,
            death_year        INTEGER,
            deathtime_unknown INTEGER NOT NULL DEFAULT 0,
            death_hour        INTEGER,
            death_minute      INTEGER,
            death_place       TEXT,
            profile_pic       TEXT,
            auto_generated    INTEGER NOT NULL DEFAULT 0,
            created_at        TEXT NOT NULL,
            is_current        INTEGER NOT NULL DEFAULT 0
        )
        """
    )
def _create_indexes(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_charts_created_at
        ON charts(created_at DESC)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_charts_is_current
        ON charts(is_current)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_charts_birth_month_day
        ON charts(birth_month, birth_day)
        """
    )
    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_charts_chart_uid
        ON charts(chart_uid)
        WHERE chart_uid IS NOT NULL AND chart_uid != ''
        """
    )


def _create_sidereal_chart_data_table(conn: sqlite3.Connection) -> None:
    """Create the rebuildable, UID-linked Sidereal D1 snapshot domain."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sidereal_chart_data (
            chart_uid                 TEXT NOT NULL,
            ayanamsha                 TEXT NOT NULL,
            ayanamsha_degrees         REAL NOT NULL,
            calculation_version       INTEGER NOT NULL,
            source_recalculation_token TEXT NOT NULL,
            positions                 TEXT NOT NULL,
            retrogrades               TEXT NOT NULL,
            ascendant                 REAL,
            mc                        REAL,
            house_cusps               TEXT,
            aspects                   TEXT NOT NULL,
            nakshatras                TEXT NOT NULL,
            updated_at                TEXT NOT NULL,
            PRIMARY KEY (chart_uid, ayanamsha)
        )
        """
    )
    conn.execute(
        """
        DELETE FROM sidereal_chart_data
        WHERE chart_uid NOT IN (
            SELECT chart_uid FROM charts WHERE chart_uid IS NOT NULL AND chart_uid != ''
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_sidereal_chart_data_token
        ON sidereal_chart_data(ayanamsha, calculation_version, source_recalculation_token)
        """
    )
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS sidereal_chart_data_parent_delete
        AFTER DELETE ON charts
        WHEN COALESCE(OLD.chart_uid, '') != ''
        BEGIN
            DELETE FROM sidereal_chart_data WHERE chart_uid = UPPER(OLD.chart_uid);
        END
        """
    )
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS sidereal_chart_data_parent_insert_guard
        BEFORE INSERT ON sidereal_chart_data
        WHEN NEW.chart_uid != UPPER(NEW.chart_uid)
          OR NOT EXISTS (
              SELECT 1 FROM charts WHERE chart_uid = NEW.chart_uid
          )
        BEGIN
            SELECT RAISE(ABORT, 'sidereal_chart_data requires an existing parent chart_uid');
        END
        """
    )
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS sidereal_chart_data_parent_update_guard
        BEFORE UPDATE OF chart_uid ON sidereal_chart_data
        WHEN NEW.chart_uid != UPPER(NEW.chart_uid)
          OR NOT EXISTS (
              SELECT 1 FROM charts WHERE chart_uid = NEW.chart_uid
          )
        BEGIN
            SELECT RAISE(ABORT, 'sidereal_chart_data requires an existing parent chart_uid');
        END
        """
    )


def _create_chart_change_log(conn: sqlite3.Connection) -> None:
    """Create the durable UID-first journal used by incremental analytics caches."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chart_change_log (
            sequence           INTEGER PRIMARY KEY AUTOINCREMENT,
            chart_uid          TEXT NOT NULL,
            change_type        TEXT NOT NULL CHECK(change_type IN ('added', 'deleted', 'astro_data_edited')),
            astro_data_changed INTEGER NOT NULL DEFAULT 1,
            session_id         TEXT NOT NULL DEFAULT '',
            changed_at         TEXT NOT NULL
        )
        """
    )
    columns = _table_columns_uncached(conn, "chart_change_log")
    if "session_id" not in columns:
        conn.execute("ALTER TABLE chart_change_log ADD COLUMN session_id TEXT NOT NULL DEFAULT ''")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS chart_change_context (singleton INTEGER PRIMARY KEY CHECK(singleton = 1), session_id TEXT NOT NULL)"
    )
    conn.execute(
        "INSERT INTO chart_change_context(singleton, session_id) VALUES(1, ?) "
        "ON CONFLICT(singleton) DO UPDATE SET session_id = excluded.session_id",
        (_DB_SESSION_ID,),
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_chart_change_log_uid_sequence "
        "ON chart_change_log(chart_uid, sequence)"
    )
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS chart_change_log_insert
        AFTER INSERT ON charts
        WHEN COALESCE(NEW.chart_uid, '') != ''
        BEGIN
            INSERT INTO chart_change_log(chart_uid, change_type, astro_data_changed, session_id, changed_at)
            VALUES(UPPER(NEW.chart_uid), 'added', 1, (SELECT session_id FROM chart_change_context WHERE singleton = 1), strftime('%Y-%m-%dT%H:%M:%fZ', 'now'));
        END
        """
    )
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS chart_change_log_uid_assignment
        AFTER UPDATE OF chart_uid ON charts
        WHEN COALESCE(OLD.chart_uid, '') = '' AND COALESCE(NEW.chart_uid, '') != ''
        BEGIN
            INSERT INTO chart_change_log(chart_uid, change_type, astro_data_changed, session_id, changed_at)
            VALUES(UPPER(NEW.chart_uid), 'added', 1, (SELECT session_id FROM chart_change_context WHERE singleton = 1), strftime('%Y-%m-%dT%H:%M:%fZ', 'now'));
        END
        """
    )
    conn.execute("DROP TRIGGER IF EXISTS chart_change_log_astro_update")
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS chart_change_log_astro_update
        AFTER UPDATE OF datetime_iso, birth_place, tz_name, lat, lon,
            birthtime_unknown, retcon_time_used, retcon_hour, retcon_minute,
            rectification_range_used, rectification_range_start_minute,
            rectification_range_end_minute, birth_month, birth_day, birth_year
        ON charts
        WHEN COALESCE(NEW.chart_uid, '') != '' AND (
            OLD.datetime_iso IS NOT NEW.datetime_iso OR
            OLD.birth_place IS NOT NEW.birth_place OR
            OLD.tz_name IS NOT NEW.tz_name OR
            OLD.lat IS NOT NEW.lat OR OLD.lon IS NOT NEW.lon OR
            OLD.birthtime_unknown IS NOT NEW.birthtime_unknown OR
            OLD.retcon_time_used IS NOT NEW.retcon_time_used OR
            OLD.retcon_hour IS NOT NEW.retcon_hour OR OLD.retcon_minute IS NOT NEW.retcon_minute OR
            OLD.rectification_range_used IS NOT NEW.rectification_range_used OR
            OLD.rectification_range_start_minute IS NOT NEW.rectification_range_start_minute OR
            OLD.rectification_range_end_minute IS NOT NEW.rectification_range_end_minute OR
            OLD.birth_month IS NOT NEW.birth_month OR OLD.birth_day IS NOT NEW.birth_day OR
            OLD.birth_year IS NOT NEW.birth_year
        )
        BEGIN
            INSERT INTO chart_change_log(chart_uid, change_type, astro_data_changed, session_id, changed_at)
            VALUES(UPPER(NEW.chart_uid), 'astro_data_edited', 1, (SELECT session_id FROM chart_change_context WHERE singleton = 1), strftime('%Y-%m-%dT%H:%M:%fZ', 'now'));
            UPDATE charts SET weirdness_formula_version = NULL, weirdness_norm_signature = NULL
            WHERE id = NEW.id;
        END
        """
    )
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS chart_change_log_delete
        AFTER DELETE ON charts
        WHEN COALESCE(OLD.chart_uid, '') != ''
        BEGIN
            INSERT INTO chart_change_log(chart_uid, change_type, astro_data_changed, session_id, changed_at)
            VALUES(UPPER(OLD.chart_uid), 'deleted', 1, (SELECT session_id FROM chart_change_context WHERE singleton = 1), strftime('%Y-%m-%dT%H:%M:%fZ', 'now'));
        END
        """
    )


def _create_duplicate_exclusions_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS duplicate_exclusions (
            chart_id_low  INTEGER NOT NULL,
            chart_id_high INTEGER NOT NULL,
            created_at    TEXT NOT NULL,
            PRIMARY KEY (chart_id_low, chart_id_high),
            CHECK (chart_id_low < chart_id_high)
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_duplicate_exclusions_low
        ON duplicate_exclusions(chart_id_low)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_duplicate_exclusions_high
        ON duplicate_exclusions(chart_id_high)
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS duplicate_exclusions_uid (
            chart_uid_low  TEXT NOT NULL,
            chart_uid_high TEXT NOT NULL,
            created_at     TEXT NOT NULL,
            PRIMARY KEY (chart_uid_low, chart_uid_high),
            CHECK (chart_uid_low < chart_uid_high)
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_duplicate_exclusions_uid_low
        ON duplicate_exclusions_uid(chart_uid_low)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_duplicate_exclusions_uid_high
        ON duplicate_exclusions_uid(chart_uid_high)
        """
    )
    if _charts_table_exists(conn):
        _ensure_chart_uids(conn)
        conn.execute(
            """
            INSERT OR IGNORE INTO duplicate_exclusions_uid (
                chart_uid_low,
                chart_uid_high,
                created_at
            )
            SELECT
                CASE
                    WHEN low.chart_uid < high.chart_uid THEN low.chart_uid
                    ELSE high.chart_uid
                END AS chart_uid_low,
                CASE
                    WHEN low.chart_uid < high.chart_uid THEN high.chart_uid
                    ELSE low.chart_uid
                END AS chart_uid_high,
                legacy.created_at
            FROM duplicate_exclusions AS legacy
            JOIN charts AS low ON low.id = legacy.chart_id_low
            JOIN charts AS high ON high.id = legacy.chart_id_high
            WHERE low.chart_uid IS NOT NULL
              AND low.chart_uid != ''
              AND high.chart_uid IS NOT NULL
              AND high.chart_uid != ''
              AND low.chart_uid != high.chart_uid
            """
        )


def _create_dnd_prediction_metadata_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chart_dnd_prediction_metadata (
            chart_uid TEXT PRIMARY KEY,
            payload TEXT NOT NULL DEFAULT '{}',
            updated_at TEXT NOT NULL DEFAULT ''
        )
        """
    )


def upsert_chart_dnd_prediction_metadata(chart_uid: str, payload: Mapping[str, Any]) -> None:
    """Persist cached Fantasy RPG prediction metadata for a chart UID."""
    normalized_uid = _normalize_chart_uid(chart_uid)
    if normalized_uid is None:
        raise ValueError(f"Invalid chart UID {chart_uid!r}")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn = _get_conn()
    try:
        with conn:
            _create_dnd_prediction_metadata_table(conn)
            conn.execute(
                """
                INSERT INTO chart_dnd_prediction_metadata (chart_uid, payload, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(chart_uid) DO UPDATE SET
                    payload = excluded.payload,
                    updated_at = excluded.updated_at
                """,
                (normalized_uid, json.dumps(dict(payload), separators=(",", ":")), now),
            )
    finally:
        conn.close()


def get_all_chart_dnd_prediction_metadata() -> dict[str, dict[str, Any]]:
    """Return all persisted Fantasy RPG prediction metadata keyed by chart UID."""
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    try:
        _create_dnd_prediction_metadata_table(conn)
        rows = conn.execute(
            """
            SELECT chart_uid, payload
            FROM chart_dnd_prediction_metadata
            """
        ).fetchall()
        metadata: dict[str, dict[str, Any]] = {}
        for row in rows:
            chart_uid = _normalize_chart_uid(str(row["chart_uid"] or ""))
            if chart_uid is None:
                continue
            try:
                payload = json.loads(str(row["payload"] or "{}"))
            except json.JSONDecodeError:
                payload = {}
            metadata[chart_uid] = payload if isinstance(payload, dict) else {}
        return metadata
    finally:
        conn.close()


def get_chart_dnd_prediction_metadata(chart_uid: str) -> dict[str, Any]:
    """Return persisted cached Fantasy RPG prediction metadata for a chart UID."""
    normalized_uid = _normalize_chart_uid(chart_uid)
    if normalized_uid is None:
        return {}
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    try:
        _create_dnd_prediction_metadata_table(conn)
        row = conn.execute(
            """
            SELECT payload
            FROM chart_dnd_prediction_metadata
            WHERE chart_uid = ?
            """,
            (normalized_uid,),
        ).fetchone()
        if row is None:
            return {}
        try:
            payload = json.loads(str(row["payload"] or "{}"))
        except json.JSONDecodeError:
            return {}
        return payload if isinstance(payload, dict) else {}
    finally:
        conn.close()



def _create_enneagram_prediction_metadata_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chart_enneagram_prediction_metadata (
            chart_uid TEXT PRIMARY KEY,
            payload TEXT NOT NULL DEFAULT '{}',
            updated_at TEXT NOT NULL DEFAULT ''
        )
        """
    )


def upsert_chart_enneagram_prediction_metadata(chart_uid: str, payload: Mapping[str, Any]) -> None:
    """Persist cached Enneagram prediction metadata for a chart UID."""
    normalized_uid = _normalize_chart_uid(chart_uid)
    if normalized_uid is None:
        raise ValueError(f"Invalid chart UID {chart_uid!r}")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn = _get_conn()
    try:
        with conn:
            _create_enneagram_prediction_metadata_table(conn)
            conn.execute(
                """
                INSERT INTO chart_enneagram_prediction_metadata (chart_uid, payload, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(chart_uid) DO UPDATE SET
                    payload = excluded.payload,
                    updated_at = excluded.updated_at
                """,
                (normalized_uid, json.dumps(dict(payload), separators=(",", ":")), now),
            )
    finally:
        conn.close()


def get_chart_enneagram_prediction_metadata(chart_uid: str) -> dict[str, Any]:
    """Return persisted cached Enneagram prediction metadata for a chart UID."""
    normalized_uid = _normalize_chart_uid(chart_uid)
    if normalized_uid is None:
        return {}
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    try:
        _create_enneagram_prediction_metadata_table(conn)
        row = conn.execute(
            """
            SELECT payload
            FROM chart_enneagram_prediction_metadata
            WHERE chart_uid = ?
            """,
            (normalized_uid,),
        ).fetchone()
        if row is None:
            return {}
        try:
            payload = json.loads(str(row["payload"] or "{}"))
        except json.JSONDecodeError:
            return {}
        return payload if isinstance(payload, dict) else {}
    finally:
        conn.close()

def _create_chart_trait_metadata_table(conn: sqlite3.Connection) -> None:
    existing_columns = _table_columns(conn, "chart_trait_metadata")
    if existing_columns and "chart_uid" not in existing_columns:
        _ensure_chart_uids(conn)
        conn.execute("ALTER TABLE chart_trait_metadata RENAME TO chart_trait_metadata_legacy")
        _invalidate_table_columns_cache("chart_trait_metadata")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS chart_trait_metadata (
                chart_uid         TEXT NOT NULL,
                trait_uid         TEXT NOT NULL DEFAULT '',
                trait_name        TEXT NOT NULL,
                direction         TEXT NOT NULL,
                likelihood        REAL NOT NULL,
                db_average        REAL NOT NULL,
                deviation         REAL NOT NULL,
                trait_signature   TEXT NOT NULL,
                norm_signature    TEXT NOT NULL,
                chart_signature   TEXT NOT NULL DEFAULT '',
                updated_at        TEXT NOT NULL,
                PRIMARY KEY (chart_uid, trait_name),
                CHECK (direction IN ('above', 'below', 'neutral'))
            )
            """
        )
        conn.execute(
            """
            INSERT OR REPLACE INTO chart_trait_metadata (
                chart_uid, trait_uid, trait_name, direction, likelihood, db_average,
                deviation, trait_signature, norm_signature, chart_signature, updated_at
            )
            SELECT charts.chart_uid, '', legacy.trait_name, legacy.direction,
                   legacy.likelihood, legacy.db_average, legacy.deviation,
                   legacy.trait_signature, legacy.norm_signature, '', legacy.updated_at
            FROM chart_trait_metadata_legacy AS legacy
            JOIN charts ON charts.id = legacy.chart_id
            WHERE charts.chart_uid IS NOT NULL AND charts.chart_uid != ''
            """
        )
        conn.execute("DROP TABLE chart_trait_metadata_legacy")
        _invalidate_table_columns_cache("chart_trait_metadata")
        existing_columns = set()
    if existing_columns and "chart_signature" not in existing_columns:
        conn.execute("ALTER TABLE chart_trait_metadata ADD COLUMN chart_signature TEXT NOT NULL DEFAULT ''")
        _invalidate_table_columns_cache("chart_trait_metadata")
        existing_columns = _table_columns(conn, "chart_trait_metadata")
    if existing_columns and "trait_uid" not in existing_columns:
        conn.execute("ALTER TABLE chart_trait_metadata ADD COLUMN trait_uid TEXT NOT NULL DEFAULT ''")
        _invalidate_table_columns_cache("chart_trait_metadata")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chart_trait_metadata (
            chart_uid         TEXT NOT NULL,
            trait_uid         TEXT NOT NULL DEFAULT '',
            trait_name        TEXT NOT NULL,
            direction         TEXT NOT NULL,
            likelihood        REAL NOT NULL,
            db_average        REAL NOT NULL,
            deviation         REAL NOT NULL,
            trait_signature   TEXT NOT NULL,
            norm_signature    TEXT NOT NULL,
            chart_signature   TEXT NOT NULL DEFAULT '',
            updated_at        TEXT NOT NULL,
            PRIMARY KEY (chart_uid, trait_name),
            CHECK (direction IN ('above', 'below', 'neutral'))
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_chart_trait_metadata_lookup
        ON chart_trait_metadata(trait_name, direction, chart_uid)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_chart_trait_metadata_uid_lookup
        ON chart_trait_metadata(trait_uid, direction, chart_uid)
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chart_trait_likelihoods (
            chart_uid       TEXT NOT NULL,
            trait_uid       TEXT NOT NULL DEFAULT '',
            trait_name      TEXT NOT NULL,
            likelihood      REAL NOT NULL,
            trait_signature TEXT NOT NULL,
            chart_signature TEXT NOT NULL,
            updated_at      TEXT NOT NULL,
            PRIMARY KEY (chart_uid, trait_uid, trait_name)
        )
        """
    )
    # A nullable checkpoint preserves older caches for worker verification.
    # New predictions stamp the exact durable astro revision they calculated.
    for table in ("chart_trait_likelihoods", "chart_trait_metadata"):
        if "astro_revision" not in _table_columns(conn, table):
            conn.execute(f"ALTER TABLE {table} ADD COLUMN astro_revision INTEGER")
            _invalidate_table_columns_cache(table)
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_chart_trait_likelihoods_chart
        ON chart_trait_likelihoods(chart_uid, chart_signature)
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS trait_baseline_snapshots (
            norm_signature  TEXT NOT NULL,
            trait_signature TEXT NOT NULL,
            trait_uid       TEXT NOT NULL DEFAULT '',
            trait_name      TEXT NOT NULL,
            db_average      REAL NOT NULL,
            chart_count     INTEGER NOT NULL DEFAULT 0,
            norm_state      TEXT NOT NULL DEFAULT '',
            updated_at      TEXT NOT NULL,
            PRIMARY KEY (norm_signature, trait_uid, trait_name)
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_trait_baseline_snapshots_lookup
        ON trait_baseline_snapshots(norm_signature, trait_signature)
        """
    )


def _prune_duplicate_exclusions(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        DELETE FROM duplicate_exclusions
        WHERE chart_id_low NOT IN (SELECT id FROM charts)
           OR chart_id_high NOT IN (SELECT id FROM charts)
        """
    )
    conn.execute(
        """
        DELETE FROM duplicate_exclusions_uid
        WHERE chart_uid_low NOT IN (SELECT chart_uid FROM charts WHERE chart_uid IS NOT NULL AND chart_uid != '')
           OR chart_uid_high NOT IN (SELECT chart_uid FROM charts WHERE chart_uid IS NOT NULL AND chart_uid != '')
        """
    )


def _create_app_migrations_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS app_migrations (
            key          TEXT PRIMARY KEY,
            applied_at   TEXT NOT NULL,
            details_json TEXT NOT NULL DEFAULT '{}'
        )
        """
    )


def _app_migration_applied(conn: sqlite3.Connection, key: str) -> bool:
    _create_app_migrations_table(conn)
    row = conn.execute(
        "SELECT 1 FROM app_migrations WHERE key = ?",
        (str(key),),
    ).fetchone()
    return row is not None


def _mark_app_migration_applied(
    conn: sqlite3.Connection,
    key: str,
    details: Mapping[str, Any] | None = None,
) -> None:
    _create_app_migrations_table(conn)
    conn.execute(
        """
        INSERT INTO app_migrations (key, applied_at, details_json)
        VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET
            applied_at = excluded.applied_at,
            details_json = excluded.details_json
        """,
        (
            str(key),
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
            json.dumps(dict(details or {}), sort_keys=True, separators=(",", ":")),
        ),
    )


def _emit_uid_finalization_status(details: Mapping[str, Any]) -> None:
    if bool(details.get("already_finalized", False)):
        message = (
            "[EphemeralDaddy UID migration] Chart UID finalization already verified; "
            "all chart identity should now be UID-authoritative."
        )
    else:
        message = (
            "[EphemeralDaddy UID migration] Chart UID finalization complete: "
            f"{int(details.get('chart_count', 0) or 0)} chart(s) verified, "
            f"{int(details.get('relationship_rows_rewritten', 0) or 0)} relationship row(s) rewritten, "
            f"{int(details.get('legacy_duplicate_exclusions_rewritten', 0) or 0)} legacy duplicate-exclusion row(s) migrated."
        )
    print(message, file=sys.stderr, flush=True)


def _chart_id_to_uid_map(conn: sqlite3.Connection) -> dict[int, str]:
    if not _charts_table_exists(conn):
        return {}
    _ensure_chart_uids(conn)
    rows = conn.execute(
        """
        SELECT id, chart_uid
        FROM charts
        WHERE chart_uid IS NOT NULL AND chart_uid != ''
        """
    ).fetchall()
    return {int(chart_id): str(chart_uid) for chart_id, chart_uid in rows if chart_uid}


def _uid_finalization_normalize_relationship_value(
    value: Any,
    *,
    chart_id_to_uid: Mapping[int, str],
) -> list[str]:
    if value is None:
        return []
    candidates: list[Any]
    if isinstance(value, (list, tuple)):
        candidates = list(value)
    else:
        text = str(value or "").strip()
        if not text:
            return []
        try:
            decoded = json.loads(text)
        except (TypeError, ValueError):
            decoded = None
        candidates = list(decoded) if isinstance(decoded, list) else [text]

    normalized: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        uid = _normalize_chart_uid(candidate)
        if uid is None:
            try:
                legacy_id = int(str(candidate).strip())
            except (TypeError, ValueError):
                legacy_id = 0
            uid = chart_id_to_uid.get(legacy_id)
        if uid is None or uid in seen:
            continue
        normalized.append(uid)
        seen.add(uid)
    return normalized


def _finalize_chart_uid_relationship_fields(conn: sqlite3.Connection) -> int:
    columns = _table_columns(conn, "charts")
    target_columns = [
        column
        for column in ("reminds_me_of", "alternate_chart_uid")
        if column in columns
    ]
    if not target_columns:
        return 0

    chart_id_to_uid = _chart_id_to_uid_map(conn)
    select_columns = ", ".join(["id", *target_columns])
    rows = conn.execute(f"SELECT {select_columns} FROM charts").fetchall()
    changed = 0
    for row in rows:
        chart_id = int(row[0])
        updates: dict[str, str] = {}
        for index, column in enumerate(target_columns, start=1):
            if column == "reminds_me_of":
                normalized_uids = [
                    uid
                    for uid in _uid_finalization_normalize_relationship_value(
                        row[index],
                        chart_id_to_uid=chart_id_to_uid,
                    )
                    if uid != chart_id_to_uid.get(chart_id)
                ]
                normalized_value = serialize_reminds_me_of_uids(normalized_uids)
            else:
                normalized_uids = _uid_finalization_normalize_relationship_value(
                    row[index],
                    chart_id_to_uid=chart_id_to_uid,
                )
                normalized_value = normalized_uids[0] if normalized_uids else ""
                if normalized_value == chart_id_to_uid.get(chart_id):
                    normalized_value = ""
            if normalized_value != (row[index] or ""):
                updates[column] = normalized_value
        if not updates:
            continue
        assignments = ", ".join(f"{column} = ?" for column in updates)
        conn.execute(
            f"UPDATE charts SET {assignments} WHERE id = ?",
            [*updates.values(), chart_id],
        )
        changed += 1
    return changed


def _validate_finalized_chart_uids(conn: sqlite3.Connection) -> None:
    if not _charts_table_exists(conn):
        return
    rows = conn.execute("SELECT id, chart_uid FROM charts ORDER BY id ASC").fetchall()
    seen: set[str] = set()
    missing_ids: list[int] = []
    duplicate_uids: set[str] = set()
    for chart_id, raw_uid in rows:
        normalized_uid = _normalize_chart_uid(raw_uid)
        if normalized_uid is None:
            missing_ids.append(int(chart_id))
            continue
        if normalized_uid in seen:
            duplicate_uids.add(normalized_uid)
        seen.add(normalized_uid)
    if missing_ids or duplicate_uids:
        raise RuntimeError(
            "Chart UID finalization failed validation: "
            f"missing IDs={missing_ids}, duplicate UIDs={sorted(duplicate_uids)}"
        )


def finalize_chart_uid_migration(conn: sqlite3.Connection) -> dict[str, Any]:
    """Run the one-release migration that makes chart UIDs authoritative."""
    _create_app_migrations_table(conn)
    if _app_migration_applied(conn, UID_FINALIZATION_MIGRATION_KEY):
        details = {"already_finalized": True}
        _emit_uid_finalization_status(details)
        return details
    if not _charts_table_exists(conn):
        details = {"already_finalized": False, "chart_count": 0}
        _mark_app_migration_applied(conn, UID_FINALIZATION_MIGRATION_KEY, details)
        _emit_uid_finalization_status(details)
        return details

    _migrate_charts_columns(conn)
    _ensure_chart_uids(conn)
    _create_indexes(conn)
    _create_duplicate_exclusions_table(conn)
    _create_chart_trait_metadata_table(conn)
    _create_dnd_prediction_metadata_table(conn)
    _create_enneagram_prediction_metadata_table(conn)

    legacy_duplicate_rows = conn.execute(
        "SELECT COUNT(*) FROM duplicate_exclusions"
    ).fetchone()
    legacy_duplicate_count = int(legacy_duplicate_rows[0] or 0) if legacy_duplicate_rows else 0
    _create_duplicate_exclusions_table(conn)
    _prune_duplicate_exclusions(conn)
    conn.execute("DELETE FROM duplicate_exclusions")
    relationship_rows_changed = _finalize_chart_uid_relationship_fields(conn)
    _prune_duplicate_exclusions(conn)
    _validate_finalized_chart_uids(conn)

    chart_count_row = conn.execute("SELECT COUNT(*) FROM charts").fetchone()
    uid_duplicate_count_row = conn.execute(
        "SELECT COUNT(*) FROM duplicate_exclusions_uid"
    ).fetchone()
    details = {
        "already_finalized": False,
        "chart_count": int(chart_count_row[0] or 0) if chart_count_row else 0,
        "legacy_duplicate_exclusions_rewritten": legacy_duplicate_count,
        "uid_duplicate_exclusions": int(uid_duplicate_count_row[0] or 0)
        if uid_duplicate_count_row
        else 0,
        "relationship_rows_rewritten": relationship_rows_changed,
    }
    _mark_app_migration_applied(conn, UID_FINALIZATION_MIGRATION_KEY, details)
    _emit_uid_finalization_status(details)
    return details


def _migrate_charts_columns(conn: sqlite3.Connection) -> None:
    columns = _table_columns(conn, "charts")
    if "auto_generated" not in columns:
        conn.execute(
            "ALTER TABLE charts ADD COLUMN auto_generated INTEGER NOT NULL DEFAULT 0"
        )
        columns.add("auto_generated")
    added_year_first_encountered = False
    added_familiarity = False
    if "chart_uid" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN chart_uid TEXT
            """
        )
    if "is_current" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN is_current INTEGER NOT NULL DEFAULT 0
            """
        )
    if "profile_pic" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN profile_pic TEXT
            """
        )
    if "alias" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN alias TEXT
            """
        )
    if "from_whence" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN from_whence TEXT
            """
        )
    if "gender" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN gender TEXT
            """
        )
    if "sentiments" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN sentiments TEXT
            """
        )
    if "birthtime_unknown" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN birthtime_unknown INTEGER NOT NULL DEFAULT 0
            """
        )
    if "relationship_types" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN relationship_types TEXT
            """
        )
    if "signs_unknown" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN signs_unknown INTEGER NOT NULL DEFAULT 0
            """
        )
    if "unknown_signs" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN unknown_signs TEXT
            """
        )
    if "tags" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN tags TEXT
            """
        )
    if "reminds_me_of" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN reminds_me_of TEXT
            """
        )
    if "comments" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN comments TEXT
            """
        )
    if "emoji_portrait" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN emoji_portrait TEXT
            """
        )
    if "enneagram_type" not in columns:
        conn.execute("ALTER TABLE charts ADD COLUMN enneagram_type TEXT NOT NULL DEFAULT '[\"0\", \"0\"]'")
    if "tritype" not in columns:
        conn.execute("ALTER TABLE charts ADD COLUMN tritype TEXT NOT NULL DEFAULT '[0, 0, 0]'")
    if "mbti" not in columns:
        conn.execute("ALTER TABLE charts ADD COLUMN mbti TEXT NOT NULL DEFAULT '[\"?\", \"?\", \"?\", \"?\"]'")
    if "quotes" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN quotes TEXT
            """
        )
    if "rectification_notes" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN rectification_notes TEXT
            """
        )
    if "biography" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN biography TEXT
            """
        )
    if "chart_data_source" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN chart_data_source TEXT
            """
        )
    if "alternate_chart_uid" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN alternate_chart_uid TEXT
            """
        )
    if "positive_sentiment_intensity" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN positive_sentiment_intensity INTEGER
            """
        )
    if "negative_sentiment_intensity" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN negative_sentiment_intensity INTEGER
            """
        )
    if "familiarity" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN familiarity INTEGER
            """
        )
        added_familiarity = True
    if "alignment_score" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN alignment_score INTEGER
            """
        )
    if "cultural_contribution_score" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN cultural_contribution_score INTEGER
            """
        )
    if "sexiness_score" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN sexiness_score INTEGER NOT NULL DEFAULT 0
            """
        )
    if "weirdness_score" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN weirdness_score REAL
            """
        )
    if "weirdness_formula_version" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN weirdness_formula_version INTEGER
            """
        )
    if "weirdness_norm_signature" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN weirdness_norm_signature TEXT
            """
        )
    if "matched_expectations" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN matched_expectations INTEGER NOT NULL DEFAULT 0
            """
        )
    #indent?
    if added_familiarity and "sentiment_confidence" in columns:
        conn.execute(
            """
            UPDATE charts
            SET familiarity = sentiment_confidence
            WHERE familiarity IS NULL
            """
        )
    if "familiarity_factors" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN familiarity_factors TEXT
            """
        )

    if "social_score" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN social_score INTEGER NOT NULL DEFAULT 0
            """
        )

    if "age_when_first_met" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN age_when_first_met INTEGER NOT NULL DEFAULT 0
            """
        )
    if "year_first_encountered" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN year_first_encountered INTEGER
            """
        )
        added_year_first_encountered = True
    if "current_relationship" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN current_relationship INTEGER NOT NULL DEFAULT 1
            """
        )
    if "last_encounter" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN last_encounter INTEGER
            """
        )
    if "data_rating" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN data_rating TEXT NOT NULL DEFAULT 'blank'
            """
        )

    conn.execute(
        """
        UPDATE charts
        SET social_score =
            (COALESCE(positive_sentiment_intensity, 1) * COALESCE(familiarity, 1))
            -
            (COALESCE(negative_sentiment_intensity, 1) * COALESCE(familiarity, 1))
        """
    )
    if "retcon_time_used" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN retcon_time_used INTEGER NOT NULL DEFAULT 0
            """
        )
        conn.execute(
            """
            UPDATE charts
            SET retcon_time_used = 1
            WHERE birthtime_unknown = 1
              AND strftime('%H:%M', datetime_iso) != '12:00'
            """
        )
    if "retcon_hour" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN retcon_hour INTEGER
            """
        )
        conn.execute(
            """
            UPDATE charts
            SET retcon_hour = CAST(strftime('%H', datetime_iso) AS INTEGER)
            WHERE datetime_iso IS NOT NULL
            """
        )
    if "retcon_minute" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN retcon_minute INTEGER
            """
        )
        conn.execute(
            """
            UPDATE charts
            SET retcon_minute = CAST(strftime('%M', datetime_iso) AS INTEGER)
            WHERE datetime_iso IS NOT NULL
            """
        )
    if "rectification_range_used" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN rectification_range_used INTEGER NOT NULL DEFAULT 0
            """
        )
    if "rectification_range_start_minute" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN rectification_range_start_minute INTEGER
            """
        )
    if "rectification_range_end_minute" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN rectification_range_end_minute INTEGER
            """
        )

    for derived_column in (
        "derived_birth_data_signature",
        "derived_positions",
        "derived_retrogrades",
        "derived_houses",
        "derived_houses_po",
        "derived_aspects",
    ):
        if derived_column not in columns:
            conn.execute(f"ALTER TABLE charts ADD COLUMN {derived_column} TEXT")

    if "dominant_sign_weights" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN dominant_sign_weights TEXT
            """
        )
    if "dominant_planet_weights" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN dominant_planet_weights TEXT
            """
        )
    if "dominant_nakshatra_weights" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN dominant_nakshatra_weights TEXT
            """
        )
    if "dominant_element_weights" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN dominant_element_weights TEXT
            """
        )
    if "enneagram_type_weights" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN enneagram_type_weights TEXT
            """
        )
    if "dominant_enneagram_type" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN dominant_enneagram_type INTEGER
            """
        )
    if "top_three_enneagram_types" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN top_three_enneagram_types TEXT
            """
        )
    if "dominant_mode" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN dominant_mode TEXT
            """
        )
    if "modal_distribution" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN modal_distribution TEXT
            """
        )
    if "body_dynamics_roles" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN body_dynamics_roles TEXT
            """
        )
    if "human_design_gates" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN human_design_gates TEXT
            """
        )
    if "human_design_lines" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN human_design_lines TEXT
            """
        )
    if "human_design_channels" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN human_design_channels TEXT
            """
        )
    if "human_design_type" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN human_design_type TEXT
            """
        )
    if "human_design_authority" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN human_design_authority TEXT
            """
        )
    if "human_design_profile" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN human_design_profile TEXT
            """
        )
    for bazi_column in (
        "bazi_year_pillar",
        "bazi_month_pillar",
        "bazi_day_pillar",
        "bazi_hour_pillar",
        "bazi_year_element",
        "bazi_month_element",
        "bazi_day_element",
        "bazi_hour_element",
    ):
        if bazi_column not in columns:
            conn.execute(
                f"""
                ALTER TABLE charts
                ADD COLUMN {bazi_column} TEXT
                """
            )

    if "chart_type" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN chart_type TEXT NOT NULL DEFAULT 'personal'
            """
        )

    if "source" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN source TEXT NOT NULL DEFAULT 'personal'
            """
        )
    if "is_placeholder" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN is_placeholder INTEGER NOT NULL DEFAULT 0
            """
        )
    if "is_deceased" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN is_deceased INTEGER NOT NULL DEFAULT 0
            """
        )
    if "birth_month" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN birth_month INTEGER
            """
        )
    if "birth_day" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN birth_day INTEGER
            """
        )
    if "birth_year" not in columns:
        conn.execute(
            """
            ALTER TABLE charts
            ADD COLUMN birth_year INTEGER
            """
        )
    if "death_month" not in columns:
        conn.execute("ALTER TABLE charts ADD COLUMN death_month INTEGER")
    if "death_day" not in columns:
        conn.execute("ALTER TABLE charts ADD COLUMN death_day INTEGER")
    if "death_year" not in columns:
        conn.execute("ALTER TABLE charts ADD COLUMN death_year INTEGER")
    if "deathtime_unknown" not in columns:
        conn.execute("ALTER TABLE charts ADD COLUMN deathtime_unknown INTEGER NOT NULL DEFAULT 0")
    if "death_hour" not in columns:
        conn.execute("ALTER TABLE charts ADD COLUMN death_hour INTEGER")
    if "death_minute" not in columns:
        conn.execute("ALTER TABLE charts ADD COLUMN death_minute INTEGER")
    if "death_place" not in columns:
        conn.execute("ALTER TABLE charts ADD COLUMN death_place TEXT")


    conn.execute(
        """
        UPDATE charts
        SET chart_type = CASE
            WHEN chart_type IS NULL OR chart_type = '' THEN source
            ELSE chart_type
        END
        WHERE chart_type IS NULL
           OR chart_type = ''
        """
    )
    conn.execute(
        """
        UPDATE charts
        SET chart_type = 'personal'
        WHERE chart_type = 'user_submitted'
        """
    )

    conn.execute(
        """
        UPDATE charts
        SET chart_type = lower(replace(trim(chart_type), ' ', '_'))
        WHERE chart_type IS NOT NULL
          AND chart_type != ''
        """
    )

    conn.execute(
        """
        UPDATE charts
        SET chart_type = 'personal'
        WHERE chart_type IS NULL
           OR chart_type = ''
        """
    )

    conn.execute(
        """
        UPDATE charts
        SET source = chart_type
        WHERE source IS NULL
           OR source = ''
           OR source != chart_type
        """
    )

    _ensure_alignment_score_nullable(conn)
    _ensure_sentiment_metrics_nullable(conn)
    _ensure_chart_uids(conn)

    if added_year_first_encountered:
        _sync_year_first_encountered_from_age(conn)


def _backfill_non_placeholder_birth_date_parts(conn: sqlite3.Connection) -> None:
    rows = conn.execute(
        """
        SELECT id, datetime_iso, birth_year, birth_month, birth_day
        FROM charts
        WHERE datetime_iso IS NOT NULL
          AND datetime_iso != ''
          AND (birth_year IS NULL OR birth_month IS NULL OR birth_day IS NULL)
          AND COALESCE(is_placeholder, 0) = 0
        """
    ).fetchall()
    if not rows:
        return

    for chart_id, datetime_iso, birth_year, birth_month, birth_day in rows:
        try:
            parsed = datetime.fromisoformat(str(datetime_iso))
        except Exception:
            continue

        resolved_year = int(birth_year) if birth_year is not None else int(parsed.year)
        resolved_month = int(birth_month) if birth_month is not None else int(parsed.month)
        resolved_day = int(birth_day) if birth_day is not None else int(parsed.day)

        conn.execute(
            """
            UPDATE charts
            SET birth_year = ?,
                birth_month = ?,
                birth_day = ?
            WHERE id = ?
            """,
            (resolved_year, resolved_month, resolved_day, int(chart_id)),
        )

def _sync_year_first_encountered_from_age(conn: sqlite3.Connection) -> None:
    rows = conn.execute(
        """
        SELECT id, age_when_first_met
        FROM charts
        WHERE year_first_encountered IS NULL
          AND age_when_first_met IS NOT NULL
          AND age_when_first_met != 0
        """
    ).fetchall()
    if not rows:
        return

    self_row = conn.execute(
        """
        SELECT birth_year, birth_month, datetime_iso
        FROM charts
        WHERE relationship_types LIKE '%self%'
        ORDER BY id ASC
        LIMIT 1
        """
    ).fetchone()
    if self_row is None:
        return

    self_birth_year, self_birth_month, self_datetime_iso = self_row
    if self_birth_year is None:
        try:
            self_birth_year = datetime.fromisoformat(str(self_datetime_iso)).year
        except Exception:
            return
    if self_birth_month is None:
        try:
            self_birth_month = datetime.fromisoformat(str(self_datetime_iso)).month
        except Exception:
            self_birth_month = 1

    now = datetime.now(timezone.utc)
    current_age = now.year - int(self_birth_year)
    if now.month < int(self_birth_month):
        current_age -= 1

    for chart_id, age_when_first_met in rows:
        try:
            age_met = int(age_when_first_met)
        except (TypeError, ValueError):
            continue
        known_duration = max(0, current_age - age_met)
        year_first_encountered = now.year - known_duration
        conn.execute(
            "UPDATE charts SET year_first_encountered = ? WHERE id = ?",
            (year_first_encountered, int(chart_id)),
        )

def _ensure_schema(conn: sqlite3.Connection) -> None:
    row = conn.execute("PRAGMA user_version").fetchone()
    user_version = int(row[0]) if row is not None else 0

    # Keep schema self-healing for legacy databases that may report a newer
    # user_version but still be missing columns from partial/failed migrations.
    if _charts_table_exists(conn):
        _migrate_charts_columns(conn)
        _backfill_non_placeholder_birth_date_parts(conn)
        _create_chart_change_log(conn)
    _create_app_migrations_table(conn)
    _create_duplicate_exclusions_table(conn)
    _create_chart_trait_metadata_table(conn)
    _create_dnd_prediction_metadata_table(conn)
    _create_enneagram_prediction_metadata_table(conn)
    if _charts_table_exists(conn):
        _create_sidereal_chart_data_table(conn)
    if _charts_table_exists(conn):
        _prune_duplicate_exclusions(conn)
    if user_version >= 20:
        finalize_chart_uid_migration(conn)

    if user_version == 0:
        if not _charts_table_exists(conn):
            _create_charts_table(conn)
        else:
            _migrate_charts_columns(conn)
        _backfill_non_placeholder_birth_date_parts(conn)
        _create_indexes(conn)
        finalize_chart_uid_migration(conn)
        _create_chart_change_log(conn)
        _create_sidereal_chart_data_table(conn)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        return

    if user_version < 1:
        _migrate_charts_columns(conn)
        conn.execute("PRAGMA user_version = 1")
        user_version = 1

    if user_version < 2:
        _create_indexes(conn)
        conn.execute("PRAGMA user_version = 2")
        user_version = 2

    if user_version < 3:
        _migrate_charts_columns(conn)
        conn.execute("PRAGMA user_version = 3")
        user_version = 3

    if user_version < 4:
        _migrate_charts_columns(conn)
        conn.execute("PRAGMA user_version = 4")
        user_version = 4

    if user_version < 5:
        _migrate_charts_columns(conn)
        conn.execute("PRAGMA user_version = 5")
        user_version = 5

    if user_version < 6:
        _migrate_charts_columns(conn)
        conn.execute("PRAGMA user_version = 6")
        user_version = 6

    if user_version < 7:
        _migrate_charts_columns(conn)
        conn.execute("PRAGMA user_version = 7")
        user_version = 7

    if user_version < 8:
        _migrate_charts_columns(conn)
        conn.execute("PRAGMA user_version = 8")
        user_version = 8

    if user_version < 9:
        _create_indexes(conn)
        conn.execute("PRAGMA user_version = 9")
        user_version = 9

    if user_version < 10:
        _migrate_charts_columns(conn)
        conn.execute("PRAGMA user_version = 10")
        user_version = 10

    if user_version < 11:
        _migrate_charts_columns(conn)
        conn.execute("PRAGMA user_version = 11")
        user_version = 11
    if user_version < 12:
        _create_duplicate_exclusions_table(conn)
        _prune_duplicate_exclusions(conn)
        conn.execute("PRAGMA user_version = 12")
        user_version = 12

    if user_version < 13:
        _migrate_charts_columns(conn)
        conn.execute("PRAGMA user_version = 13")
        user_version = 13

    if user_version < 14:
        if _charts_table_exists(conn):
            _clear_dominant_weight_caches(conn)
        conn.execute("PRAGMA user_version = 14")
        user_version = 14

    if user_version < 15:
        _migrate_charts_columns(conn)
        _ensure_chart_uids(conn)
        _create_indexes(conn)
        conn.execute("PRAGMA user_version = 15")
        user_version = 15

    if user_version < 16:
        if _charts_table_exists(conn):
            _clear_dominant_weight_caches(conn)
        conn.execute("PRAGMA user_version = 16")
        user_version = 16

    if user_version < 17:
        _create_chart_trait_metadata_table(conn)
        conn.execute("PRAGMA user_version = 17")
        user_version = 17

    if user_version < 18:
        _create_chart_trait_metadata_table(conn)
        conn.execute("PRAGMA user_version = 18")
        user_version = 18

    if user_version < 19:
        _create_duplicate_exclusions_table(conn)
        _prune_duplicate_exclusions(conn)
        conn.execute("PRAGMA user_version = 19")
        user_version = 19

    if user_version < 20:
        finalize_chart_uid_migration(conn)
        conn.execute("PRAGMA user_version = 20")
        user_version = 20

    if user_version < 21:
        _create_sidereal_chart_data_table(conn)
        conn.execute("PRAGMA user_version = 21")
        user_version = 21

    if user_version < 22:
        if _charts_table_exists(conn):
            _clear_dominant_nakshatra_weight_cache(conn)
        conn.execute("PRAGMA user_version = 22")
        user_version = 22

    if user_version < 23:
        _migrate_charts_columns(conn)
        conn.execute("PRAGMA user_version = 23")
        user_version = 23

    if user_version < 24:
        if _charts_table_exists(conn):
            _clear_dominant_weight_caches(conn)
        conn.execute("PRAGMA user_version = 24")


def _connect_raw() -> sqlite3.Connection:
    DB_DIR.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(DB_PATH)


def init_db_once(*, force: bool = False) -> None:
    """Initialize and verify the database schema once per process/DB path."""
    global _AUTO_BACKUP_CREATED, _SCHEMA_READY, _SCHEMA_READY_DB_PATH

    if not force and _SCHEMA_READY and _SCHEMA_READY_DB_PATH == DB_PATH:
        return

    with _SCHEMA_READY_LOCK:
        if not force and _SCHEMA_READY and _SCHEMA_READY_DB_PATH == DB_PATH:
            return
        _SCHEMA_READY = False
        _SCHEMA_READY_DB_PATH = None
        _invalidate_table_columns_cache()
        conn = _connect_raw()
        try:
            _ensure_schema(conn)
            conn.commit()
            if not _AUTO_BACKUP_CREATED:
                backup_database()
                _AUTO_BACKUP_CREATED = True
            _SCHEMA_READY_DB_PATH = DB_PATH
            _SCHEMA_READY = True
            schema_version = _connection_schema_version(conn)
            if schema_version is not None and _charts_table_exists(conn):
                _TABLE_COLUMNS_CACHE[(DB_PATH, "charts", schema_version)] = (
                    _table_columns_uncached(conn, "charts")
                )
        finally:
            conn.close()


def ensure_db_ready_once() -> None:
    """Compatibility alias for explicit startup database initialization."""
    init_db_once()


def refresh_db_schema_cache() -> None:
    """Force schema verification and refresh process-local DB metadata caches."""
    init_db_once(force=True)


def _get_conn() -> sqlite3.Connection:
    """Open a SQLite connection after one-time process schema verification."""
    if not _SCHEMA_READY or _SCHEMA_READY_DB_PATH != DB_PATH:
        init_db_once()
    return _connect_raw()


def get_or_calculate_sidereal_chart_data(chart: object):
    """Return the current persisted Lahiri D1 snapshot for a parent chart."""
    from ephemeraldaddy.core.sidereal_repository import SiderealChartDataRepository
    from ephemeraldaddy.core.sidereal_service import (
        SiderealCalculationRequest,
        SiderealChartDataService,
    )

    conn = _get_conn()
    try:
        service = SiderealChartDataService(SiderealChartDataRepository(conn))
        result = service.get_or_calculate(SiderealCalculationRequest.from_chart(chart))
        conn.commit()
        return result
    finally:
        conn.close()


def _connect_readonly() -> sqlite3.Connection:
    """Open a cheaper connection for read helpers after startup initialization."""
    return _get_conn()


_chart_saved_callbacks: set[Callable[[], None]] = set()


def register_chart_saved_callback(callback: Callable[[], None]) -> None:
    """Register a non-GUI post-commit observer for authoritative chart saves."""
    _chart_saved_callbacks.add(callback)


def _chart_save_committed() -> None:
    for callback in tuple(_chart_saved_callbacks):
        try:
            callback()
        except Exception:
            logger.exception("Post-save prediction refresh could not be queued")


def latest_chart_change_sequence() -> int:
    """Return the durable high-water mark for chart ranking/cache consumers."""
    conn = _connect_readonly()
    try:
        row = conn.execute("SELECT COALESCE(MAX(sequence), 0) FROM chart_change_log").fetchone()
        return int(row[0] or 0) if row else 0
    finally:
        conn.close()


def chart_changes_since(sequence: int) -> list[dict[str, Any]]:
    """Return added/deleted/astro-edited chart events after ``sequence``."""
    conn = _connect_readonly()
    try:
        rows = conn.execute(
            """
            SELECT sequence, chart_uid, change_type, astro_data_changed, session_id, changed_at
            FROM chart_change_log
            WHERE sequence > ?
            ORDER BY sequence ASC
            """,
            (max(0, int(sequence)),),
        ).fetchall()
    finally:
        conn.close()
    return [
        {
            "sequence": int(row[0]),
            "chart_uid": str(row[1] or "").strip().upper(),
            "change_type": str(row[2] or ""),
            "astro_data_changed": bool(row[3]),
            "session_id": str(row[4] or ""),
            "changed_at": str(row[5] or ""),
        }
        for row in rows
    ]


def chart_astro_revisions(chart_uids: Iterable[str]) -> dict[str, int]:
    """Read per-chart astro journal versions without hydrating any charts."""
    uids = tuple(dict.fromkeys(uid for raw in chart_uids if (uid := _normalize_chart_uid(raw))))
    revisions: dict[str, int] = {}
    if not uids:
        return revisions
    conn = _connect_readonly()
    try:
        for start in range(0, len(uids), 400):
            chunk = uids[start:start + 400]
            rows = conn.execute(
                f"""SELECT charts.chart_uid, COALESCE(MAX(changes.sequence), 0)
                    FROM charts LEFT JOIN chart_change_log AS changes
                    ON changes.chart_uid = charts.chart_uid AND changes.astro_data_changed = 1
                    WHERE charts.chart_uid IN ({','.join('?' for _ in chunk)})
                    GROUP BY charts.chart_uid""", chunk,
            )
            revisions.update((str(uid), int(revision)) for uid, revision in rows)
    finally:
        conn.close()
    return revisions


def _chart_astro_revision_matches(conn: sqlite3.Connection, chart_uid: str, expected: int) -> bool:
    """Check a score's input revision inside its guarded write transaction."""
    row = conn.execute(
        """SELECT COALESCE((SELECT MAX(sequence) FROM chart_change_log
            WHERE chart_uid = charts.chart_uid AND astro_data_changed = 1), 0)
            FROM charts WHERE chart_uid = ?""", (chart_uid,),
    ).fetchone()
    return row is not None and int(row[0]) == expected


def _serialize_sentiments(sentiments: Optional[list[str]]) -> Optional[str]:
    if not sentiments:
        return None
    return ", ".join(cat.strip() for cat in sentiments if cat.strip())


def normalize_sentiment_labels(
    sentiments: Optional[list[str]],
    renamed_labels: Optional[dict[str, str]] = None,
    keep_unknown: bool = True,
) -> list[str]:
    """Normalize sentiment labels, dedupe, and preserve first-seen order."""
    if not sentiments:
        return []

    aliases = {
        key.strip().lower(): value.strip().lower()
        for key, value in DEFAULT_SENTIMENT_RENAMES.items()
    }
    if renamed_labels:
        aliases.update(
            {
                key.strip().lower(): value.strip().lower()
                for key, value in renamed_labels.items()
                if key and value
            }
        )

    normalized: list[str] = []
    seen: set[str] = set()
    for raw_label in sentiments:
        label = (raw_label or "").strip()
        if not label:
            continue

        key = label.lower()
        key = aliases.get(key, key)
        canonical = _SENTIMENT_CANONICAL_BY_KEY.get(key)
        final_label = canonical or (label if keep_unknown else "")
        if not final_label or final_label in seen:
            continue

        normalized.append(final_label)
        seen.add(final_label)

    return normalized


def _serialize_relationship_types(
    relationship_types: Optional[list[str]],
) -> Optional[str]:
    if not relationship_types:
        return None
    return ", ".join(value.strip() for value in relationship_types if value.strip())


def _serialize_tags(tags: Optional[list[str]]) -> Optional[str]:
    if not tags:
        return None
    return ", ".join(value.strip() for value in tags if value.strip())


def _serialize_quotes(quotes: Optional[list[str]]) -> Optional[str]:
    return _serialize_string_list(quotes)


def parse_quotes(value: Optional[str]) -> list[str]:
    return _parse_string_list(value)

def _serialize_familiarity_factors(
    familiarity_factors: Optional[list[str]],
) -> Optional[str]:
    if not familiarity_factors:
        return None
    return ", ".join(value.strip() for value in familiarity_factors if value.strip())


def _json_dumps_stable(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _chart_birth_data_signature_from_values(
    *,
    datetime_iso: str | None,
    birth_place: str | None,
    lat: float | None,
    lon: float | None,
    birthtime_unknown: bool,
    retcon_time_used: bool,
    retcon_hour: int | None,
    retcon_minute: int | None,
    rectification_range_used: bool,
    rectification_range_start_minute: int | None,
    rectification_range_end_minute: int | None,
    chart_uses_houses_value: bool,
    lilith_calculation_mode: str | None = None,
) -> str:
    """Stable cache signature for saved-chart derived astrological payloads."""
    retcon_time_token = (
        [int(retcon_hour), int(retcon_minute)]
        if retcon_hour is not None and retcon_minute is not None
        else None
    )
    payload = {
        "datetime": datetime_iso or "",
        "birth_place": birth_place or "",
        "lat": round(float(lat or 0.0), 6),
        "lon": round(float(lon or 0.0), 6),
        "body_schema": "three-lilith-v1",
        "birthtime_unknown": bool(birthtime_unknown),
        "retcon_time_used": bool(retcon_time_used),
        "retcon_time": retcon_time_token,
        "rectification_range": [
            bool(rectification_range_used),
            rectification_range_start_minute,
            rectification_range_end_minute,
        ],
        "chart_uses_houses": bool(chart_uses_houses_value),
    }
    return _json_dumps_stable(payload)


def _chart_birth_data_signature(chart: Any, *, birth_place: str | None = None) -> str:
    dt_value = getattr(chart, "dt", None)
    datetime_iso = dt_value.isoformat() if dt_value is not None else None
    return _chart_birth_data_signature_from_values(
        datetime_iso=datetime_iso,
        birth_place=birth_place if birth_place is not None else getattr(chart, "birth_place", None),
        lat=getattr(chart, "lat", None),
        lon=getattr(chart, "lon", None),
        birthtime_unknown=bool(getattr(chart, "birthtime_unknown", False)),
        retcon_time_used=bool(getattr(chart, "retcon_time_used", False)),
        retcon_hour=getattr(chart, "retcon_hour", None),
        retcon_minute=getattr(chart, "retcon_minute", None),
        rectification_range_used=bool(getattr(chart, "rectification_range_used", False)),
        rectification_range_start_minute=getattr(chart, "rectification_range_start_minute", None),
        rectification_range_end_minute=getattr(chart, "rectification_range_end_minute", None),
        chart_uses_houses_value=bool(chart_uses_houses(chart)),
    )


def _serialize_derived_payload(value: Any) -> str:
    return _json_dumps_stable(value if value is not None else {})


@dataclass(frozen=True)
class _DerivedPayloadResult:
    value: Any
    valid: bool
    reason: str | None = None
    error: BaseException | None = None


def _parse_derived_payload(value: str | None, expected_type: type) -> _DerivedPayloadResult:
    if not value:
        return _DerivedPayloadResult(expected_type(), True)
    try:
        parsed = json.loads(value)
    except (json.JSONDecodeError, TypeError) as exc:
        return _DerivedPayloadResult(expected_type(), False, "malformed_json", exc)
    if not isinstance(parsed, expected_type):
        return _DerivedPayloadResult(expected_type(), False, "unexpected_payload_type")
    return _DerivedPayloadResult(parsed, True)


def _parse_derived_mapping(value: str | None) -> dict[str, Any]:
    return _parse_derived_payload(value, dict).value


def _parse_derived_list(value: str | None) -> list[Any]:
    return _parse_derived_payload(value, list).value


def _write_chart_derived_cache(conn: sqlite3.Connection, chart_id: int, chart: Any) -> None:
    """Write cache data within the caller's chart transaction."""
    columns = _table_columns(conn, "charts")
    required = {
        "derived_birth_data_signature",
        "derived_positions",
        "derived_retrogrades",
        "derived_houses",
        "derived_houses_po",
        "derived_aspects",
    }
    if not required.issubset(columns):
        return
    conn.execute(
        """
        UPDATE charts
        SET derived_birth_data_signature = ?,
            derived_positions = ?,
            derived_retrogrades = ?,
            derived_houses = ?,
            derived_houses_po = ?,
            derived_aspects = ?
        WHERE id = ?
        """,
        (
            _chart_birth_data_signature(chart, birth_place=getattr(chart, "birth_place", None)),
            _serialize_derived_payload(getattr(chart, "positions", {})),
            _serialize_derived_payload(getattr(chart, "retrogrades", {})),
            _serialize_derived_payload(getattr(chart, "houses", [])),
            _serialize_derived_payload(getattr(chart, "housesPo", [])),
            _serialize_derived_payload(getattr(chart, "aspects", [])),
            int(chart_id),
        ),
    )


def _persist_chart_derived_cache(chart_id: int, chart: Any) -> None:
    """Persist recalculated derived data so later Chart View loads can hydrate quickly."""
    with closing(_get_conn()) as conn, conn:
        _write_chart_derived_cache(conn, chart_id, chart)


def _serialize_weight_map(weights: Optional[dict[str, float]]) -> Optional[str]:
    if weights is None:
        return None
    return json.dumps(weights, sort_keys=True)

def _serialize_dominance_weight_map(weights: Optional[dict[str, float]]) -> Optional[str]:
    if not weights:
        return None
    return json.dumps({**weights, "__lilith_mode": current_lilith_mode()}, sort_keys=True)


def _parse_dominance_weight_map(value: Optional[str]) -> dict[str, float]:
    if not value:
        return {}
    try:
        payload = json.loads(value)
    except (TypeError, ValueError):
        return {}
    if not isinstance(payload, dict) or payload.get("__lilith_mode") != current_lilith_mode():
        return {}
    return _parse_weight_map(value)


def _parse_weight_map(value: Optional[str]) -> dict[str, float]:
    if not value:
        return {}
    try:
        data = json.loads(value)
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}
    parsed: dict[str, float] = {}
    for key, raw_value in data.items():
        if not isinstance(raw_value, (int, float)):
            continue
        normalized_key = str(key)
        if normalized_key == "DESC":
            normalized_key = "DS"
        parsed[normalized_key] = parsed.get(normalized_key, 0.0) + float(raw_value)
    return parsed


def _serialize_int_list(values: Optional[list[int]]) -> Optional[str]:
    if values is None:
        return None
    normalized = [int(value) for value in values if isinstance(value, int)]
    return json.dumps(normalized)


def _parse_int_list(value: Optional[str]) -> list[int]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    return [item for item in parsed if isinstance(item, int)]


def _normalize_user_enneagram_type(values) -> list[str]:
    normalized = [str(value) if str(value) in "123456789" else "0" for value in (values or [])[:2]]
    return (normalized + ["0", "0"])[:2]


def _normalize_user_tritype(values) -> list[int]:
    normalized = [int(value) if isinstance(value, int) and 1 <= value <= 9 else 0 for value in (values or [])[:3]]
    return (normalized + [0, 0, 0])[:3]


def _normalize_user_mbti(values) -> list[str]:
    choices = ("?IixeE", "?NnxsS", "?TtxfF", "?PpxjJ")
    return [str(values[index]) if index < len(values or []) and str(values[index]) in options else "?" for index, options in enumerate(choices)]


def _serialize_string_list(values: Optional[list[str]]) -> Optional[str]:
    if values is None:
        return None
    normalized = [str(value).strip() for value in values if str(value).strip()]
    return json.dumps(normalized)


def _parse_string_list(value: Optional[str]) -> list[str]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    values: list[str] = []
    for item in parsed:
        text = str(item).strip()
        if text:
            values.append(text)
    return values



def _body_dynamics_roles_mode_from_payload(raw_value: Any) -> str | None:
    """Extract mode provenance from the persisted roles JSON."""
    if isinstance(raw_value, dict):
        payload = raw_value
    else:
        try:
            payload = json.loads(str(raw_value or ""))
        except (TypeError, ValueError):
            return None
    if not isinstance(payload, dict):
        return None
    mode = payload.get(BODY_DYNAMICS_ROLE_MODE_KEY)
    return mode if mode in LILITH_MODES else None


def _parse_body_dynamics_roles(raw_value: Any) -> dict[str, str]:
    """Parse persisted Body Dynamics role metadata into canonical values."""
    if isinstance(raw_value, dict):
        items = raw_value.items()
    else:
        text = str(raw_value or "").strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
        except (TypeError, json.JSONDecodeError):
            return {}
        if not isinstance(parsed, dict):
            return {}
        items = parsed.items()

    roles: dict[str, str] = {}
    canonical_bodies = {body.casefold(): body for body in JONES_PLANETS}
    for raw_body, raw_role in items:
        body = canonical_bodies.get(str(raw_body or "").strip().casefold())
        role = _normalize_body_dynamics_role(raw_role)
        if body and role:
            roles[body] = role
    return roles


def _serialize_body_dynamics_roles(roles: Optional[dict[str, str]]) -> Optional[str]:
    """Serialize Body Dynamics role metadata using stable JONES body ordering."""
    normalized = _parse_body_dynamics_roles(roles or {})
    if not normalized:
        return None
    ordered = {
        body: normalized[body]
        for body in JONES_PLANETS
        if body in normalized
    }
    # Persist the calculation mode inside the existing JSON column. This keeps
    # old/unversioned roles detectable without a second schema column.
    ordered[BODY_DYNAMICS_ROLE_MODE_KEY] = current_lilith_mode()
    return json.dumps(ordered, ensure_ascii=False, sort_keys=False)


def _normalize_body_dynamics_role(value: Any) -> Optional[str]:
    """Normalize legacy/UI Body Dynamics labels to searchable metadata roles."""
    text = str(value or "").strip().lower().replace("_", " ").replace("-", " ")
    if not text:
        return None
    if text in BODY_DYNAMICS_ROLE_VALUES:
        return text
    if text in {"antagonizer", "antagonizing", "antagonizing influence"}:
        return "antagonist"
    if text in {"enabling", "enabling influence"}:
        return "enabler"
    if text.startswith("escalat") or " escalating" in f" {text}":
        return "escalator"
    return None


def _body_dynamics_role_from_scores(body_scores: dict[str, float] | None) -> str:
    """Classify one body's Body Dynamics scores for persistent metadata."""
    scores = body_scores or {}
    enabling = float(scores.get("enabling", 0.0))
    antagonizing = float(scores.get("antagonizing", 0.0))
    escalating = float(scores.get("escalating", 0.0))
    if escalating > enabling and escalating > antagonizing:
        return "escalator"
    if antagonizing > enabling:
        return "antagonist"
    return "enabler"


def _resolve_body_dynamics_roles(chart: Any) -> dict[str, str]:
    """Recalculate roles without relying on scores from a previous Lilith."""
    selected_mode = current_lilith_mode()
    cached_mode = getattr(chart, "_body_dynamics_roles_lilith_mode", None)
    existing_roles = _parse_body_dynamics_roles(getattr(chart, "body_dynamics_roles", None))
    if cached_mode != selected_mode and getattr(chart, "positions", None):
        # Legacy unversioned roles, and roles calculated under a different
        # apogee, cannot serve as authoritative derived classifications.
        existing_roles = {}
        chart.planet_dynamics_scores = {}
        chart._planet_dynamics_scores_signature = None
    scores = (
        (getattr(chart, "planet_dynamics_scores", None)
         if getattr(chart, "_planet_dynamics_lilith_mode", None) == selected_mode else None)
        or body_dynamics_reworked.calculate_planet_dynamics_scores(chart, lilith_mode=selected_mode)
    )

    roles: dict[str, str] = {}
    chart_positions = getattr(chart, "positions", {}) or {}
    for body in JONES_PLANETS:
        if body not in chart_positions and body not in scores:
            if body in existing_roles:
                roles[body] = existing_roles[body]
            continue
        roles[body] = _body_dynamics_role_from_scores(scores.get(body))

    if not roles:
        roles = existing_roles
    chart.body_dynamics_roles = dict(roles)
    chart._body_dynamics_roles_lilith_mode = selected_mode
    return roles


def current_body_dynamics_roles_for_chart(chart: Any) -> dict[str, str]:
    """Return only roles computed for the currently selected Lilith mode."""
    roles = _parse_body_dynamics_roles(getattr(chart, "body_dynamics_roles", None))
    if roles and getattr(chart, "_body_dynamics_roles_lilith_mode", None) == current_lilith_mode():
        return roles
    if not getattr(chart, "positions", None):
        # A metadata-only chart lacks the astronomical data to recalculate;
        # preserve legacy manually supplied roles for that case.
        return roles
    return _resolve_body_dynamics_roles(chart)


def _resolve_unknown_sign_metadata(
    chart: Any,
    *,
    birthtime_unknown: Optional[bool],
    retcon_time_used: Optional[bool],
) -> tuple[bool, list[str]]:
    resolved_birthtime_unknown = bool(
        birthtime_unknown
        if birthtime_unknown is not None
        else getattr(chart, "birthtime_unknown", False)
    )
    resolved_retcon_time_used = bool(
        retcon_time_used
        if retcon_time_used is not None
        else getattr(chart, "retcon_time_used", False)
    )
    # "Conditional indicators for unknown birth time" are factual reminders and
    # should remain available whenever birth time is marked unknown, regardless
    # of whether a rectified/retcon time is also enabled.
    if not resolved_birthtime_unknown:
        return False, []

    original_birthtime_unknown = bool(getattr(chart, "birthtime_unknown", False))
    original_retcon_time_used = bool(getattr(chart, "retcon_time_used", False))
    try:
        chart.birthtime_unknown = resolved_birthtime_unknown
        chart.retcon_time_used = resolved_retcon_time_used
        unknown_positions = compute_unknown_sign_positions(chart)
    except Exception:
        unknown_positions = []
    finally:
        chart.birthtime_unknown = original_birthtime_unknown
        chart.retcon_time_used = original_retcon_time_used

    return bool(unknown_positions), list(unknown_positions)


def _resolve_human_design_metadata(
    chart: Any,
) -> tuple[Optional[str], Optional[str], Optional[str]]:
    hd_type = str(getattr(chart, "human_design_type", "") or "").strip()
    hd_authority = str(getattr(chart, "human_design_authority", "") or "").strip()
    hd_profile = str(getattr(chart, "human_design_profile", "") or "").strip()
    if hd_type and hd_authority and hd_profile:
        return hd_type, hd_authority, hd_profile
    if not getattr(chart, "positions", None):
        return hd_type or None, hd_authority or None, hd_profile or None
    try:
        from ephemeraldaddy.analysis.human_design import build_human_design_result
        from ephemeraldaddy.analysis.human_design_reference import canonicalize_hd_authority_label

        hd_result = build_human_design_result(chart)
    except Exception:
        return hd_type or None, hd_authority or None, hd_profile or None

    resolved_type = str(getattr(hd_result, "hd_type", "") or "").strip() or hd_type
    resolved_authority = canonicalize_hd_authority_label(
        str(getattr(hd_result, "authority", "") or "").strip()
    ) or hd_authority
    resolved_profile = str(getattr(hd_result, "profile", "") or "").strip() or hd_profile
    chart.human_design_type = resolved_type
    chart.human_design_authority = resolved_authority
    chart.human_design_profile = resolved_profile
    return resolved_type or None, resolved_authority or None, resolved_profile or None


def _resolve_bazi_metadata(chart: Any) -> dict[str, Optional[str]]:
    metadata = {
        "bazi_year_pillar": str(getattr(chart, "bazi_year_pillar", "") or "").strip() or None,
        "bazi_month_pillar": str(getattr(chart, "bazi_month_pillar", "") or "").strip() or None,
        "bazi_day_pillar": str(getattr(chart, "bazi_day_pillar", "") or "").strip() or None,
        "bazi_hour_pillar": str(getattr(chart, "bazi_hour_pillar", "") or "").strip() or None,
        "bazi_year_element": str(getattr(chart, "bazi_year_element", "") or "").strip() or None,
        "bazi_month_element": str(getattr(chart, "bazi_month_element", "") or "").strip() or None,
        "bazi_day_element": str(getattr(chart, "bazi_day_element", "") or "").strip() or None,
        "bazi_hour_element": str(getattr(chart, "bazi_hour_element", "") or "").strip() or None,
    }
    if any(value for value in metadata.values()):
        return metadata
    if bool(getattr(chart, "is_placeholder", False)):
        return metadata
    dt_local = getattr(chart, "dt_local", None)
    if dt_local is None:
        chart_dt = getattr(chart, "dt", None)
        if isinstance(chart_dt, datetime):
            if chart_dt.tzinfo is not None:
                dt_local = chart_dt.astimezone(chart_dt.tzinfo).replace(tzinfo=None)
            else:
                dt_local = chart_dt
    if not isinstance(dt_local, datetime):
        return metadata
    include_hour = chart_uses_houses(chart)
    if include_hour and bool(getattr(chart, "retcon_time_used", False)):
        retcon_hour = getattr(chart, "retcon_hour", None)
        retcon_minute = getattr(chart, "retcon_minute", None)
        if retcon_hour is not None and retcon_minute is not None:
            dt_local = dt_local.replace(
                hour=int(retcon_hour),
                minute=int(retcon_minute),
                second=0,
                microsecond=0,
            )
    try:
        bazi_data = build_bazi_chart_data(dt_local, include_hour=include_hour)
    except Exception:
        return metadata
    metadata = {
        "bazi_year_pillar": str(getattr(bazi_data, "year_pillar", "") or "").strip() or None,
        "bazi_month_pillar": str(getattr(bazi_data, "month_pillar", "") or "").strip() or None,
        "bazi_day_pillar": str(getattr(bazi_data, "day_pillar", "") or "").strip() or None,
        "bazi_hour_pillar": str(getattr(bazi_data, "hour_pillar", "") or "").strip() or None,
        "bazi_year_element": str((bazi_data.five_elements_summary or {}).get("year", "") or "").strip() or None,
        "bazi_month_element": str((bazi_data.five_elements_summary or {}).get("month", "") or "").strip() or None,
        "bazi_day_element": str((bazi_data.five_elements_summary or {}).get("day", "") or "").strip() or None,
        "bazi_hour_element": str((bazi_data.five_elements_summary or {}).get("hour", "") or "").strip() or None,
    }
    for key, value in metadata.items():
        setattr(chart, key, None if value == UNKNOWN_BAZI_VALUE else value)
    return metadata

def _normalize_year_first_encountered(value: Optional[int]) -> Optional[int]:
    if value is None:
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    if 0 <= parsed <= 9999:
        return parsed
    return None


def _normalize_last_encounter(value: Optional[int]) -> Optional[int]:
    if value is None:
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    if 1900 <= parsed <= 2100:
        return parsed
    return None

def _normalize_optional_sentiment_metric(value: Optional[int]) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, str):
        normalized = value.strip().casefold()
        if normalized in {"", "blank", "none", "null", "unset", "unknown"}:
            return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    if 1 <= parsed <= 10:
        return parsed
    return None


def _normalize_sentiment_metric(value: Optional[int]) -> int:
    optional_value = _normalize_optional_sentiment_metric(value)
    return optional_value if optional_value is not None else 1


def _normalize_alignment_score(value: Optional[int]) -> Optional[int]:
    if value is None:
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return max(-10, min(10, parsed))


def _normalize_sexiness_score(value: Optional[int]) -> int:
    if value is None:
        return 0
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return 0
    return max(-10, min(10, parsed))


def _normalize_weirdness_score(value: Any) -> Optional[float]:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(parsed):
        return None
    return max(0.0, round(parsed, 2))


def _normalize_matched_expectations(value: Optional[int]) -> int:
    if value is None:
        return 0
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return 0
    return max(-10, min(10, parsed))


def calculate_social_score(
    positive_sentiment_intensity: Optional[int],
    negative_sentiment_intensity: Optional[int],
    familiarity: Optional[int],
) -> int:
    positive = _normalize_sentiment_metric(positive_sentiment_intensity)
    negative = _normalize_sentiment_metric(negative_sentiment_intensity)
    familiarity_score = _normalize_sentiment_metric(familiarity)
    return (positive * familiarity_score) - (negative * familiarity_score)


def parse_sentiments(value: Optional[str]) -> list[str]:
    if not value:
        return []
    parsed = [cat.strip() for cat in value.split(",") if cat.strip()]
    return normalize_sentiment_labels(parsed)


def cleanup_sentiments_in_database(
    renamed_labels: Optional[dict[str, str]] = None,
    max_sentiments: Optional[int] = None,
    keep_unknown: bool = True,
    create_backup: bool = True,
) -> dict[str, int]:
    """Normalize and deduplicate stored chart sentiments in-place."""
    if create_backup:
        backup_database()

    updated_rows = 0
    scanned_rows = 0
    with _get_conn() as conn:
        rows = conn.execute("SELECT id, sentiments FROM charts").fetchall()
        for row_id, raw_value in rows:
            scanned_rows += 1
            parsed = [cat.strip() for cat in (raw_value or "").split(",") if cat.strip()]
            normalized = normalize_sentiment_labels(
                parsed,
                renamed_labels=renamed_labels,
                keep_unknown=keep_unknown,
            )
            if max_sentiments is not None and max_sentiments >= 0:
                normalized = normalized[:max_sentiments]

            serialized = _serialize_sentiments(normalized)
            if serialized != raw_value:
                conn.execute(
                    "UPDATE charts SET sentiments = ? WHERE id = ?",
                    (serialized, row_id),
                )
                updated_rows += 1

    return {"rows_scanned": scanned_rows, "rows_updated": updated_rows}

def parse_relationship_types(value: Optional[str]) -> list[str]:
    if not value:
        return []
    return [value.strip() for value in value.split(",") if value.strip()]


def parse_tags(value: Optional[str]) -> list[str]:
    if not value:
        return []
    seen: set[str] = set()
    normalized: list[str] = []
    for raw_value in value.split(","):
        tag = raw_value.strip()
        if not tag:
            continue
        dedupe_key = tag.casefold()
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        normalized.append(tag)
    return normalized


def list_recognized_tags() -> list[str]:
    with _get_conn() as conn:
        rows = conn.execute("SELECT tags FROM charts").fetchall()
    deduped: dict[str, str] = {}
    for (raw_tags,) in rows:
        for tag in parse_tags(raw_tags):
            key = tag.casefold()
            if key not in deduped:
                deduped[key] = tag
    return sorted(deduped.values(), key=lambda value: value.casefold())

def add_tag_to_charts_by_uid(
    chart_uids: Iterable[str | None],
    tag_value: str,
) -> set[str]:
    """Add one tag using a single transaction and return changed chart UIDs."""
    require_nonastral_data_fields("tags")
    normalized_tag = str(tag_value or "").strip()
    if not normalized_tag:
        return set()

    normalized_uids = sorted(
        {
            normalized_uid
            for chart_uid in chart_uids
            if (normalized_uid := _normalize_chart_uid(chart_uid)) is not None
        }
    )
    if not normalized_uids:
        return set()

    changed_uids: set[str] = set()
    normalized_key = normalized_tag.casefold()

    def _apply_for_uids(conn: sqlite3.Connection, target_uids: list[str]) -> None:
        if not target_uids:
            return
        placeholders = ", ".join("?" for _ in target_uids)
        rows = conn.execute(
            f"SELECT chart_uid, tags FROM charts WHERE chart_uid IN ({placeholders})",
            tuple(target_uids),
        ).fetchall()
        for chart_uid, raw_tags in rows:
            normalized_uid = _normalize_chart_uid(chart_uid)
            if normalized_uid is None:
                continue
            existing_tags = parse_tags(raw_tags)
            if any(tag.casefold() == normalized_key for tag in existing_tags):
                continue
            existing_tags.append(normalized_tag)
            conn.execute(
                "UPDATE charts SET tags = ? WHERE chart_uid = ?",
                (_serialize_tags(existing_tags), normalized_uid),
            )
            changed_uids.add(normalized_uid)

    sqlite_variable_limit = 900
    with _get_conn() as conn:
        _ensure_chart_uids(conn)
        if len(normalized_uids) <= sqlite_variable_limit:
            _apply_for_uids(conn, normalized_uids)
            return changed_uids

        for start in range(0, len(normalized_uids), sqlite_variable_limit):
            _apply_for_uids(
                conn,
                normalized_uids[start:start + sqlite_variable_limit],
            )
    return changed_uids


def add_tag_to_charts(chart_ids: Iterable[int], tag_value: str) -> set[str]:
    """Compatibility wrapper for callers that still hold local row IDs."""
    chart_uid_map = get_chart_uid_map(chart_ids)
    return add_tag_to_charts_by_uid(chart_uid_map.values(), tag_value)


def remove_tag_from_charts_by_uid(
    chart_uids: Iterable[str | None],
    tag_value: str,
) -> set[str]:
    """Remove one tag without loading charts or rewriting derived metadata."""
    require_nonastral_data_fields("tags")
    normalized_tag_key = str(tag_value or "").strip().casefold()
    normalized_uids = sorted(
        {
            normalized_uid
            for chart_uid in chart_uids
            if (normalized_uid := _normalize_chart_uid(chart_uid)) is not None
        }
    )
    if not normalized_tag_key or not normalized_uids:
        return set()

    changed_uids: set[str] = set()
    sqlite_variable_limit = 900
    with _get_conn() as conn:
        _ensure_chart_uids(conn)
        for start in range(0, len(normalized_uids), sqlite_variable_limit):
            target_uids = normalized_uids[start:start + sqlite_variable_limit]
            placeholders = ", ".join("?" for _ in target_uids)
            rows = conn.execute(
                f"SELECT chart_uid, tags FROM charts WHERE chart_uid IN ({placeholders})",
                tuple(target_uids),
            ).fetchall()
            for chart_uid, raw_tags in rows:
                existing_tags = parse_tags(raw_tags)
                updated_tags = [
                    tag
                    for tag in existing_tags
                    if tag.casefold() != normalized_tag_key
                ]
                if len(updated_tags) == len(existing_tags):
                    continue
                normalized_uid = _normalize_chart_uid(chart_uid)
                if normalized_uid is None:
                    continue
                conn.execute(
                    "UPDATE charts SET tags = ? WHERE chart_uid = ?",
                    (_serialize_tags(updated_tags), normalized_uid),
                )
                changed_uids.add(normalized_uid)
    return changed_uids


def get_metadata_label_usage() -> dict[str, list[dict[str, int | str]]]:
    """Return sentiment, relationship, and tag labels with usage counts.

    Includes both current canonical options and any legacy labels currently stored
    in the database.
    """
    sentiment_counts: dict[str, int] = {label: 0 for label in SENTIMENT_OPTIONS}
    relationship_counts: dict[str, int] = {label: 0 for label in RELATION_TYPE}
    tag_counts: dict[str, tuple[str, int]] = {}

    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT sentiments, relationship_types, tags FROM charts"
        ).fetchall()

    for raw_sentiments, raw_relationship_types, raw_tags in rows:
        for sentiment in parse_sentiments(raw_sentiments):
            sentiment_counts[sentiment] = sentiment_counts.get(sentiment, 0) + 1
        for relationship in parse_relationship_types(raw_relationship_types):
            relationship_counts[relationship] = relationship_counts.get(relationship, 0) + 1
        for tag in parse_tags(raw_tags):
            tag_key = tag.casefold()
            if tag_key in tag_counts:
                existing_label, count = tag_counts[tag_key]
                tag_counts[tag_key] = (existing_label, count + 1)
            else:
                tag_counts[tag_key] = (tag, 1)

    def _format_rows(counts: dict[str, int]) -> list[dict[str, int | str]]:
        return [
            {"label": label, "count": counts[label]}
            for label in sorted(counts, key=lambda value: (value.lower(), value))
        ]

    return {
        "sentiments": _format_rows(sentiment_counts),
        "relationship_types": _format_rows(relationship_counts),
        "tags": [
            {"label": label, "count": count}
            for _key, (label, count) in sorted(
                tag_counts.items(),
                key=lambda item: (item[1][0].casefold(), item[1][0]),
            )
        ],
    }


def apply_metadata_label_change(
    *,
    field: str,
    old_label: str,
    new_label: Optional[str],
    create_backup: bool = True,
) -> dict[str, int]:
    """Rename or delete a sentiment/relationship label across all charts."""
    normalized_old = (old_label or "").strip()
    normalized_new = (new_label or "").strip() if new_label is not None else ""
    if not normalized_old:
        return {"rows_scanned": 0, "rows_updated": 0, "occurrences_updated": 0}

    old_key = normalized_old.casefold()

    if field == "sentiments":
        parser = parse_sentiments
        serializer = _serialize_sentiments
        column = "sentiments"
        match_casefold = False
    elif field == "relationship_types":
        parser = parse_relationship_types
        serializer = _serialize_relationship_types
        column = "relationship_types"
        match_casefold = False
    elif field == "tags":
        parser = parse_tags
        serializer = _serialize_tags
        column = "tags"
        match_casefold = True
    else:
        raise ValueError(f"Unsupported metadata field: {field}")

    if create_backup:
        backup_database()

    rows_scanned = 0
    rows_updated = 0
    occurrences_updated = 0
    with _get_conn() as conn:
        rows = conn.execute(f"SELECT id, {column} FROM charts").fetchall()
        for row_id, raw_value in rows:
            rows_scanned += 1
            parsed = parser(raw_value)
            if not parsed:
                continue

            rebuilt: list[str] = []
            seen: set[str] = set()
            row_changed = False
            for value in parsed:
                replacement = value
                matched = value.casefold() == old_key if match_casefold else value == normalized_old
                if matched:
                    occurrences_updated += 1
                    row_changed = True
                    replacement = normalized_new

                dedupe_key = replacement.casefold() if match_casefold else replacement
                if not replacement or dedupe_key in seen:
                    continue
                rebuilt.append(replacement)
                seen.add(dedupe_key)

            if not row_changed:
                continue

            conn.execute(
                f"UPDATE charts SET {column} = ? WHERE id = ?",
                (serializer(rebuilt), row_id),
            )
            rows_updated += 1

    return {
        "rows_scanned": rows_scanned,
        "rows_updated": rows_updated,
        "occurrences_updated": occurrences_updated,
    }


def _contains_self_relationship(value: Optional[str]) -> bool:
    return any(rel.lower() == "self" for rel in parse_relationship_types(value))


def find_self_tagged_chart(
    exclude_chart_id: Optional[int] = None,
) -> Optional[tuple[int, str]]:
    """Return the first chart tagged with relationship type 'self'."""
    conn = _get_conn()
    rows = conn.execute(
        "SELECT id, name, relationship_types FROM charts ORDER BY id ASC"
    ).fetchall()
    conn.close()

    for chart_id, name, relationship_types in rows:
        if exclude_chart_id is not None and int(chart_id) == int(exclude_chart_id):
            continue
        if _contains_self_relationship(relationship_types):
            return int(chart_id), str(name or f"Chart #{chart_id}")
    return None


def clear_self_tag_from_other_charts(keep_chart_id: int) -> list[int]:
    """Remove the 'self' relationship type from every chart except keep_chart_id."""
    conn = _get_conn()
    changed_ids: list[int] = []
    with conn:
        rows = conn.execute(
            "SELECT id, relationship_types FROM charts WHERE id != ?",
            (int(keep_chart_id),),
        ).fetchall()
        for chart_id, relationship_types in rows:
            parsed = parse_relationship_types(relationship_types)
            filtered = [value for value in parsed if value.lower() != "self"]
            if filtered == parsed:
                continue
            conn.execute(
                "UPDATE charts SET relationship_types = ? WHERE id = ?",
                (_serialize_relationship_types(filtered), int(chart_id)),
            )
            changed_ids.append(int(chart_id))
    conn.close()
    return changed_ids



def resolve_user_age_details(
    reference_dt: Optional[datetime] = None,
    *,
    force_inference: bool = False,
    include_all_chart_types_for_inference: bool = False,
) -> dict[str, Optional[object]]:
    """
    Resolve likely user age from database charts.

    Keys:
      - age: int | None
      - source: 'self' | 'predicted' | 'unavailable'
      - chart_name: str | None
    """
    now = reference_dt or datetime.now(timezone.utc)
    conn = _get_conn()
    rows = conn.execute(
        """
        SELECT
            name,
            relationship_types,
            birth_year,
            birth_month,
            datetime_iso,
            COALESCE(NULLIF(chart_type, ''), source, '') AS inference_chart_type
        FROM charts
        """
    ).fetchall()
    conn.close()

    alter_ages: list[int] = []
    for name, relationship_types, birth_year, birth_month, datetime_iso, inference_chart_type in rows:
        year = birth_year
        month = birth_month
        if year is None:
            try:
                parsed_dt = datetime.fromisoformat(str(datetime_iso))
                year = parsed_dt.year
                if month is None:
                    month = parsed_dt.month
            except Exception:
                continue
        if month is None:
            month = 1

        age = now.year - int(year)
        if now.month < int(month):
            age -= 1
        include_for_inference = include_all_chart_types_for_inference or (
            _is_personal_chart_type_for_age_inference(inference_chart_type)
        )

        if include_for_inference and 0 <= age <= 120:
            alter_ages.append(age)

        if _contains_self_relationship(relationship_types) and not force_inference:
            return {
                "age": max(0, int(age)),
                "source": "self",
                "chart_name": str(name or "Unnamed chart"),
            }

    if not alter_ages:
        return {"age": None, "source": "unavailable", "chart_name": None}

    from ephemeraldaddy.data.age_distribution_estimator import infer_user_age_from_alter_ages

    inferred = infer_user_age_from_alter_ages(alter_ages)
    if inferred is None:
        return {"age": None, "source": "unavailable", "chart_name": None}
    return {
        "age": int(round(inferred)),
        "source": "predicted",
        "chart_name": None,
    }

def resolve_user_age(
    reference_dt: Optional[datetime] = None,
    *,
    force_inference: bool = False,
    include_all_chart_types_for_inference: bool = False,
) -> Optional[int]:
    """Resolve likely user age from database charts."""
    details = resolve_user_age_details(
        reference_dt=reference_dt,
        force_inference=force_inference,
        include_all_chart_types_for_inference=include_all_chart_types_for_inference,
    )
    age = details.get("age")
    return int(age) if isinstance(age, int) else None

def parse_familiarity_factors(value: Optional[str]) -> list[str]:
    if not value:
        return []
    return [value.strip() for value in value.split(",") if value.strip()]

def get_db_path() -> Path:
    """Return the path to the database file."""
    return DB_PATH


def _parse_sqlite_default_value(raw_value: Any) -> Any:
    if raw_value is None:
        return None
    text = str(raw_value).strip()
    if not text:
        return None
    if text.startswith("'") and text.endswith("'") and len(text) >= 2:
        return text[1:-1]
    lowered = text.lower()
    if lowered == "null":
        return None
    if lowered in {"true", "false"}:
        return 1 if lowered == "true" else 0
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        pass
    return text


def _resolve_chart_export_reset_value(column: str, pragma_row: Any) -> Any:
    sentinel = object()
    configured = CHART_EXPORT_DEFAULTS.get(column, sentinel)
    if configured is not sentinel:
        return configured
    if pragma_row is None:
        return None
    not_null = bool(pragma_row[3])
    parsed_default = _parse_sqlite_default_value(pragma_row[4])
    if parsed_default is not None:
        return parsed_default
    return 0 if not_null else None


def list_chart_export_properties() -> list[dict[str, Any]]:
    """Return chart-table properties that can be selected during custom export."""
    conn = _get_conn()
    try:
        if not _charts_table_exists(conn):
            return []
        rows = conn.execute("PRAGMA table_info(charts)").fetchall()
    finally:
        conn.close()

    properties: list[dict[str, Any]] = []
    for row in rows:
        column_name = str(row[1])
        if not column_name:
            continue
        if column_name in CHART_EXPORT_HIDDEN_COLUMNS:
            continue
        label = CHART_EXPORT_LABEL_OVERRIDES.get(
            column_name,
            column_name.replace("_", " ").strip().title(),
        )
        properties.append(
            {
                "column": column_name,
                "label": label,
                "locked_for_db": column_name in CHART_DB_EXPORT_LOCKED_COLUMNS,
            }
        )
    return properties


def export_database_with_chart_property_selection(
    destination: Path,
    included_columns: list[str],
    included_chart_ids: list[int] | None = None,
) -> Path:
    """
    Export a DB backup and reset excluded chart properties to app defaults.
    """
    destination = Path(destination)
    selected = {str(column).strip() for column in included_columns if str(column).strip()}
    selected_chart_ids = (
        sorted({int(chart_id) for chart_id in included_chart_ids})
        if included_chart_ids is not None
        else None
    )
    backup_database(destination)

    conn = sqlite3.connect(destination)
    try:
        if not _charts_table_exists(conn):
            return destination
        pragma_rows = conn.execute("PRAGMA table_info(charts)").fetchall()
        chart_columns = {str(row[1]) for row in pragma_rows}
        editable_columns = chart_columns - CHART_DB_EXPORT_LOCKED_COLUMNS
        excluded_columns = sorted(editable_columns - selected)
        pragma_by_column = {str(row[1]): row for row in pragma_rows}
        with conn:
            if selected_chart_ids is not None:
                conn.execute("DROP TABLE IF EXISTS temp.selected_export_ids")
                conn.execute("CREATE TEMP TABLE selected_export_ids (id INTEGER PRIMARY KEY)")
                if selected_chart_ids:
                    conn.executemany(
                        "INSERT INTO selected_export_ids(id) VALUES (?)",
                        [(chart_id,) for chart_id in selected_chart_ids],
                    )
                conn.execute(
                    "DELETE FROM charts WHERE id NOT IN (SELECT id FROM selected_export_ids)"
                )
            for column in excluded_columns:
                reset_value = _resolve_chart_export_reset_value(
                    column,
                    pragma_by_column.get(column),
                )
                if selected_chart_ids is None:
                    conn.execute(f"UPDATE charts SET {column} = ?", (reset_value,))
                else:
                    conn.execute(
                        f"UPDATE charts SET {column} = ? WHERE id IN (SELECT id FROM selected_export_ids)",
                        (reset_value,),
                    )
    finally:
        conn.close()
    return destination


def export_chart_properties_csv(
    destination: Path,
    included_columns: list[str],
    included_chart_ids: list[int] | None = None,
) -> Path:
    """Export selected chart columns from DB as CSV."""
    destination = Path(destination)
    selected = [str(column).strip() for column in included_columns if str(column).strip()]
    selected_chart_ids = (
        sorted({int(chart_id) for chart_id in included_chart_ids})
        if included_chart_ids is not None
        else None
    )
    if not selected:
        raise ValueError("At least one property must be selected for CSV export.")

    conn = _get_conn()
    try:
        if not _charts_table_exists(conn):
            raise ValueError("No charts table found in the active database.")
        chart_columns = _table_columns(conn, "charts")
        final_columns = [column for column in selected if column in chart_columns]
        if not final_columns:
            raise ValueError("Selected properties are not available in the current database.")
        quoted_columns = ", ".join([f'"{column}"' for column in final_columns])
        if selected_chart_ids is None:
            rows = conn.execute(f"SELECT {quoted_columns} FROM charts ORDER BY id ASC").fetchall()
        else:
            conn.execute("DROP TABLE IF EXISTS temp.selected_export_ids")
            conn.execute("CREATE TEMP TABLE selected_export_ids (id INTEGER PRIMARY KEY)")
            if selected_chart_ids:
                conn.executemany(
                    "INSERT INTO selected_export_ids(id) VALUES (?)",
                    [(chart_id,) for chart_id in selected_chart_ids],
                )
            rows = conn.execute(
                f"SELECT {quoted_columns} FROM charts WHERE id IN (SELECT id FROM selected_export_ids) ORDER BY id ASC"
            ).fetchall()
    finally:
        conn.close()

    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(final_columns)
        for row in rows:
            writer.writerow([row[index] for index in range(len(final_columns))])
    return destination


def _timestamped_backup_paths() -> list[Path]:
    """Return timestamped app-data database backups, newest first."""
    if not DB_DIR.exists():
        return []
    return sorted(
        (
            path
            for path in DB_DIR.glob(f"{BACKUP_FILENAME_PREFIX}*{BACKUP_FILENAME_SUFFIX}")
            if path.is_file()
        ),
        key=lambda path: path.name,
        reverse=True,
    )


def _prune_timestamped_backups(max_backups: int = MAX_AUTO_BACKUPS) -> None:
    """Keep only the newest timestamped app-data database backups."""
    if max_backups < 1:
        return
    for old_backup in _timestamped_backup_paths()[max_backups:]:
        try:
            old_backup.unlink()
        except FileNotFoundError:
            pass


def backup_database(destination: Optional[Path] = None) -> Path:
    """
    Copy the database to a backup file.

    If destination is None, create a timestamped backup in DB_DIR and retain only
    the newest MAX_AUTO_BACKUPS timestamped app-data backups. Explicit
    destinations are left alone because they may be user-selected exports.
    """
    if not DB_PATH.exists():
        raise FileNotFoundError("Database file does not exist yet.")
    DB_DIR.mkdir(parents=True, exist_ok=True)
    should_prune = destination is None
    if destination is None:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        destination = DB_DIR / f"{BACKUP_FILENAME_PREFIX}{timestamp}{BACKUP_FILENAME_SUFFIX}"
    else:
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(DB_PATH, destination)
    if should_prune:
        _prune_timestamped_backups()
    return destination


def restore_database(source: Path) -> None:
    """Restore the database from a legacy .db file or full backup package."""
    global _SCHEMA_READY, _SCHEMA_READY_DB_PATH
    source = Path(source)
    if not source.exists():
        raise FileNotFoundError(f"Backup file not found: {source}")
    if source.suffix.lower() == BACKUP_PACKAGE_FILENAME_SUFFIX:
        from ephemeraldaddy.core.backups import restore_backup_package

        restore_backup_package(source)
    else:
        DB_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, DB_PATH)
    _SCHEMA_READY = False
    _SCHEMA_READY_DB_PATH = None
    _invalidate_table_columns_cache()


def append_database(
    source: Path,
    *,
    progress_callback: Callable[[str, str, str, int, int], None] | None = None,
    import_key: str | None = None,
    import_source: Path | None = None,
) -> dict[str, Any]:
    """Append charts from a legacy database or an EphemeralDaddy backup package."""
    source = Path(source)
    if not source.exists():
        raise FileNotFoundError(f"Database file not found: {source}")
    if source.suffix.lower() == BACKUP_PACKAGE_FILENAME_SUFFIX:
        from ephemeraldaddy.core.backups import (
            LEGACY_CHARTS_COMPONENT_KEY,
            pending_backup_append_key,
            staged_backup_component,
        )

        with staged_backup_component(
            source,
            LEGACY_CHARTS_COMPONENT_KEY,
            progress_callback=progress_callback,
        ) as charts_source:
            return append_database(
                charts_source,
                progress_callback=progress_callback,
                import_key=pending_backup_append_key(),
                import_source=source,
            )

    source_conn = sqlite3.connect(source)
    source_conn.row_factory = sqlite3.Row
    target_conn = _get_conn()

    issues: list[dict[str, Any]] = []
    imported = 0
    imported_uids: list[str] = []
    skipped = 0
    warned = 0

    try:
        if not _charts_table_exists(source_conn):
            raise ValueError("The selected database has no 'charts' table to append.")

        source_columns = _table_columns(source_conn, "charts")
        target_max_id_row = target_conn.execute("SELECT COALESCE(MAX(id), 0) FROM charts").fetchone()
        target_max_id = int(target_max_id_row[0] or 0) if target_max_id_row else 0
        target_uids = {
            str(row[0]).strip().upper()
            for row in target_conn.execute(
                "SELECT chart_uid FROM charts WHERE chart_uid IS NOT NULL AND chart_uid != ''"
            ).fetchall()
            if str(row[0]).strip()
        }

        source_rows = source_conn.execute("SELECT * FROM charts ORDER BY id ASC").fetchall()
        if progress_callback is not None:
            progress_callback("Database import", "appending", "charts", 0, len(source_rows))
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        source_uid_remap: dict[str, str] = {}
        pending_reminds_me_of_updates: list[tuple[int, list[str]]] = []

        with target_conn:
            target_conn.execute(
                """
                CREATE TABLE IF NOT EXISTS backup_append_log (
                    import_key TEXT PRIMARY KEY,
                    source_path TEXT NOT NULL,
                    completed_at TEXT NOT NULL,
                    result_json TEXT NOT NULL
                )
                """
            )
            if import_key:
                completed_row = target_conn.execute(
                    "SELECT result_json FROM backup_append_log WHERE import_key = ?",
                    (import_key,),
                ).fetchone()
                if completed_row is not None:
                    logger.info("Backup append %s was already committed; skipping replay.", import_key)
                    completed_result = json.loads(str(completed_row[0]))
                    completed_result["already_completed"] = True
                    return completed_result
            for row_index, row in enumerate(source_rows, start=1):
                source_id_raw = row["id"] if "id" in source_columns else row_index
                try:
                    source_id = int(source_id_raw)
                    if source_id <= 0:
                        raise ValueError
                except (TypeError, ValueError):
                    source_id = row_index
                    issues.append(
                        {
                            "chart_id": None,
                            "name": str(row["name"] or "Unnamed") if "name" in source_columns else "Unnamed",
                            "severity": "warning",
                            "error": "Invalid source chart_id; assigned a sequential fallback id.",
                        }
                    )

                new_chart_id = target_max_id + source_id
                source_chart_uid = _normalize_chart_uid(
                    row["chart_uid"] if "chart_uid" in source_columns else None
                )
                if source_chart_uid is None:
                    new_chart_uid = _generate_chart_uid(target_uids)
                    target_uids.add(new_chart_uid)
                elif source_chart_uid in target_uids:
                    new_chart_uid = _generate_chart_uid(target_uids)
                    target_uids.add(new_chart_uid)
                    warned += 1
                    issues.append(
                        {
                            "chart_id": new_chart_id,
                            "name": str(row["name"] or "Unnamed") if "name" in source_columns else "Unnamed",
                            "severity": "warning",
                            "error": (
                                "Imported chart UID collided with an existing chart; "
                                "assigned a new UID while preserving the source row data."
                            ),
                        }
                    )
                else:
                    new_chart_uid = source_chart_uid
                    target_uids.add(new_chart_uid)
                if source_chart_uid is not None:
                    source_uid_remap[source_chart_uid] = new_chart_uid

                chart_name = (
                    str(row["name"]).strip()
                    if "name" in source_columns and row["name"] is not None
                    else ""
                )
                if not chart_name:
                    chart_name = "Unnamed"
                    issues.append(
                        {
                            "chart_id": new_chart_id,
                            "name": chart_name,
                            "severity": "warning",
                            "error": "Missing name; backfilled as 'Unnamed'.",
                        }
                    )

                datetime_iso = (
                    str(row["datetime_iso"]).strip()
                    if "datetime_iso" in source_columns and row["datetime_iso"] is not None
                    else ""
                )
                if not datetime_iso:
                    skipped += 1
                    issues.append(
                        {
                            "chart_id": new_chart_id,
                            "name": chart_name,
                            "severity": "error",
                            "error": "Missing required datetime_iso; row skipped.",
                        }
                    )
                    continue

                try:
                    parsed_dt = datetime.fromisoformat(datetime_iso)
                except Exception:
                    parsed_dt = None

                lat = row["lat"] if "lat" in source_columns else None
                lon = row["lon"] if "lon" in source_columns else None
                if lat is None or lon is None:
                    skipped += 1
                    issues.append(
                        {
                            "chart_id": new_chart_id,
                            "name": chart_name,
                            "severity": "error",
                            "error": "Missing required latitude/longitude; row skipped.",
                        }
                    )
                    continue

                concerns_for_row = 0

                def _row_value(column: str, default: Any = None) -> Any:
                    return row[column] if column in source_columns else default

                birth_month = _row_value("birth_month")
                birth_day = _row_value("birth_day")
                birth_year = _row_value("birth_year")
                if parsed_dt is not None:
                    if birth_month is None:
                        birth_month = parsed_dt.month
                        concerns_for_row += 1
                    if birth_day is None:
                        birth_day = parsed_dt.day
                        concerns_for_row += 1
                    if birth_year is None:
                        birth_year = parsed_dt.year
                        concerns_for_row += 1
                elif any(value is None for value in (birth_month, birth_day, birth_year)):
                    concerns_for_row += 1

                pos_intensity = _normalize_sentiment_metric(_row_value("positive_sentiment_intensity"))
                neg_intensity = _normalize_sentiment_metric(_row_value("negative_sentiment_intensity"))
                familiarity = _normalize_sentiment_metric(_row_value("familiarity"))
                social_score = _row_value("social_score")
                if social_score is None:
                    social_score = calculate_social_score(pos_intensity, neg_intensity, familiarity)
                    concerns_for_row += 1

                resolved_chart_type = _normalize_chart_type(
                    _row_value("chart_type")
                    or _row_value("source")
                    or CHART_TYPE_PERSONAL
                )
                reminds_me_of_uids = parse_reminds_me_of_uids(_row_value("reminds_me_of"))
                if reminds_me_of_uids:
                    pending_reminds_me_of_updates.append((new_chart_id, reminds_me_of_uids))

                used_utc_fallback = int(_row_value("used_utc_fallback") or 0)
                if concerns_for_row > 0:
                    used_utc_fallback = 1
                    warned += 1
                    issues.append(
                        {
                            "chart_id": new_chart_id,
                            "name": chart_name,
                            "severity": "warning",
                            "error": "Schema/data backfill applied; row flagged with ⚠️ for review.",
                        }
                    )

                target_conn.execute(
                    """
                    INSERT INTO charts
                        (id, chart_uid, name, alias, from_whence, gender, birth_place, datetime_iso, tz_name,
                         lat, lon, used_utc_fallback, sentiments, relationship_types, tags, reminds_me_of, comments, emoji_portrait, enneagram_type, tritype, mbti, quotes, rectification_notes, biography, chart_data_source, alternate_chart_uid,
                         positive_sentiment_intensity, negative_sentiment_intensity, familiarity,
                         alignment_score, cultural_contribution_score, sexiness_score, matched_expectations, familiarity_factors, age_when_first_met, year_first_encountered, current_relationship, last_encounter, data_rating,
                         social_score, birthtime_unknown, signs_unknown, unknown_signs, retcon_time_used, retcon_hour, retcon_minute,
                         rectification_range_used, rectification_range_start_minute, rectification_range_end_minute,
                         dominant_sign_weights, dominant_planet_weights, dominant_nakshatra_weights, dominant_element_weights, dominant_mode, modal_distribution,
                         body_dynamics_roles,
                         human_design_gates, human_design_lines, human_design_channels,
                         human_design_type, human_design_authority, human_design_profile,
                         bazi_year_pillar, bazi_month_pillar, bazi_day_pillar, bazi_hour_pillar,
                         bazi_year_element, bazi_month_element, bazi_day_element, bazi_hour_element,
                         chart_type, source,
                         is_placeholder, is_deceased, birth_month, birth_day, birth_year,
                         death_month, death_day, death_year, deathtime_unknown, death_hour, death_minute, death_place,
                         created_at, is_current, auto_generated)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_chart_id,
                        new_chart_uid,
                        chart_name,
                        _row_value("alias"),
                        _row_value("from_whence"),
                        _row_value("gender"),
                        _row_value("birth_place"),
                        datetime_iso,
                        _row_value("tz_name"),
                        float(lat),
                        float(lon),
                        used_utc_fallback,
                        _row_value("sentiments"),
                        _row_value("relationship_types"),
                        _row_value("tags"),
                        serialize_reminds_me_of_uids(reminds_me_of_uids),
                        _row_value("comments"),
                        _row_value("emoji_portrait"),
                        _row_value("enneagram_type", '["0", "0"]'),
                        _row_value("tritype", "[0, 0, 0]"),
                        _row_value("mbti", '["?", "?", "?", "?" ]'),
                        _row_value("quotes"),
                        _row_value("rectification_notes"),
                        _row_value("biography"),
                        _row_value("chart_data_source"),
                        _row_value("alternate_chart_uid"),
                        pos_intensity,
                        neg_intensity,
                        familiarity,
                        _normalize_alignment_score(_row_value("alignment_score")),
                        _normalize_alignment_score(_row_value("cultural_contribution_score")),
                        _normalize_sexiness_score(_row_value("sexiness_score")),
                        _normalize_matched_expectations(_row_value("matched_expectations")),
                        _row_value("familiarity_factors"),
                        max(0, int(_row_value("age_when_first_met") or 0)),
                        _normalize_year_first_encountered(_row_value("year_first_encountered")),
                        1 if int(_row_value("current_relationship", 1) or 0) else 0,
                        _normalize_last_encounter(_row_value("last_encounter")),
                        str(_row_value("data_rating") or "blank"),
                        int(social_score),
                        int(_row_value("birthtime_unknown") or 0),
                        int(_row_value("signs_unknown") or 0),
                        _row_value("unknown_signs"),
                        int(_row_value("retcon_time_used") or 0),
                        int(_row_value("retcon_hour")) if _row_value("retcon_hour") is not None else None,
                        int(_row_value("retcon_minute")) if _row_value("retcon_minute") is not None else None,
                        int(_row_value("rectification_range_used") or 0),
                        int(_row_value("rectification_range_start_minute")) if _row_value("rectification_range_start_minute") is not None else None,
                        int(_row_value("rectification_range_end_minute")) if _row_value("rectification_range_end_minute") is not None else None,
                        _row_value("dominant_sign_weights"),
                        _row_value("dominant_planet_weights"),
                        _row_value("dominant_nakshatra_weights"),
                        _row_value("dominant_element_weights"),
                        _row_value("dominant_mode"),
                        _row_value("modal_distribution"),
                        _row_value("body_dynamics_roles"),
                        _row_value("human_design_gates"),
                        _row_value("human_design_lines"),
                        _row_value("human_design_channels"),
                        _row_value("human_design_type"),
                        _row_value("human_design_authority"),
                        _row_value("human_design_profile"),
                        _row_value("bazi_year_pillar"),
                        _row_value("bazi_month_pillar"),
                        _row_value("bazi_day_pillar"),
                        _row_value("bazi_hour_pillar"),
                        _row_value("bazi_year_element"),
                        _row_value("bazi_month_element"),
                        _row_value("bazi_day_element"),
                        _row_value("bazi_hour_element"),
                        resolved_chart_type,
                        resolved_chart_type,
                        int(_row_value("is_placeholder") or 0),
                        int(_row_value("is_deceased") or 0),
                        int(birth_month) if birth_month is not None else None,
                        int(birth_day) if birth_day is not None else None,
                        int(birth_year) if birth_year is not None else None,
                        int(_row_value("death_month")) if _row_value("death_month") is not None else None,
                        int(_row_value("death_day")) if _row_value("death_day") is not None else None,
                        int(_row_value("death_year")) if _row_value("death_year") is not None else None,
                        int(_row_value("deathtime_unknown") or 0),
                        int(_row_value("death_hour")) if _row_value("death_hour") is not None else None,
                        int(_row_value("death_minute")) if _row_value("death_minute") is not None else None,
                        _row_value("death_place"),
                        _row_value("created_at") or now_iso,
                        0,
                        int(bool(_row_value("auto_generated"))),
                    ),
                )
                imported += 1
                imported_uids.append(new_chart_uid)
                if progress_callback is not None:
                    progress_callback(
                        "Database import", "appending", "charts", row_index, len(source_rows)
                    )
            if progress_callback is not None:
                progress_callback(
                    "Database import", "appending", "charts", len(source_rows), len(source_rows)
                )
            for imported_chart_id, source_reminds_me_of_uids in pending_reminds_me_of_updates:
                remapped_uids = [
                    source_uid_remap.get(source_uid, source_uid)
                    for source_uid in source_reminds_me_of_uids
                ]
                target_conn.execute(
                    "UPDATE charts SET reminds_me_of = ? WHERE id = ?",
                    (
                        serialize_reminds_me_of_uids(remapped_uids),
                        imported_chart_id,
                    ),
                )
            result = {
                "imported": imported,
                "imported_uids": imported_uids,
                "skipped": skipped,
                "warnings": warned,
                "issues": issues,
            }
            if import_key:
                target_conn.execute(
                    """
                    INSERT INTO backup_append_log
                        (import_key, source_path, completed_at, result_json)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        import_key,
                        str(import_source or source),
                        now_iso,
                        json.dumps(result, sort_keys=True),
                    ),
                )
                logger.info(
                    "Committed backup append %s with %s imported chart(s).",
                    import_key,
                    imported,
                )
    finally:
        source_conn.close()
        target_conn.close()

    return result


def check_database_health() -> tuple[bool, str]:
    """
    Validate the database file with PRAGMA integrity_check.

    Returns (ok, message). If ok is False, message explains the error.
    """
    if not DB_PATH.exists():
        return True, ""
    try:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.execute("PRAGMA integrity_check")
        result = cur.fetchone()
        conn.close()
    except sqlite3.DatabaseError as exc:
        return False, str(exc)
    if result is None:
        return False, "Integrity check returned no result."
    status = str(result[0])
    if status.lower() != "ok":
        return False, status
    return True, ""

def save_chart(
    chart,
    birth_place: Optional[str] = None,
    sentiments: Optional[list[str]] = None,
    relationship_types: Optional[list[str]] = None,
    birthtime_unknown: Optional[bool] = None,
    retcon_time_used: Optional[bool] = None,
    dominant_sign_weights: Optional[dict[str, float]] = None,
    dominant_planet_weights: Optional[dict[str, float]] = None,
    dominant_nakshatra_weights: Optional[dict[str, float]] = None,
    chart_type: Optional[str] = None,
    source: Optional[str] = None,
    is_placeholder: Optional[bool] = None,
    is_deceased: Optional[bool] = None,
    birth_month: Optional[int] = None,
    birth_day: Optional[int] = None,
    birth_year: Optional[int] = None,
    death_month: Optional[int] = None,
    death_day: Optional[int] = None,
    death_year: Optional[int] = None,
    deathtime_unknown: Optional[bool] = None,
    death_hour: Optional[int] = None,
    death_minute: Optional[int] = None,
    death_place: Optional[str] = None,
    retcon_hour: Optional[int] = None,
    retcon_minute: Optional[int] = None,
    rectification_range_used: Optional[bool] = None,
    rectification_range_start_minute: Optional[int] = None,
    rectification_range_end_minute: Optional[int] = None,
    auto_generated: Optional[bool] = None,
) -> int:
    """
    Persist a chart to the local DB.

    Returns the new chart id.
    """
    resolved_chart_type = _normalize_chart_type(
        chart_type
        or source
        or getattr(chart, "chart_type", None)
        or getattr(chart, "source", None)
    )
    resolved_birthtime_unknown = bool(
        birthtime_unknown
        if birthtime_unknown is not None
        else bool(getattr(chart, "birthtime_unknown", False))
    )
    resolved_retcon_time_used = bool(
        retcon_time_used
        if retcon_time_used is not None
        else bool(getattr(chart, "retcon_time_used", False))
    )
    chart.birthtime_unknown = resolved_birthtime_unknown
    chart.retcon_time_used = resolved_retcon_time_used
    if retcon_hour is not None:
        chart.retcon_hour = int(retcon_hour)
    if retcon_minute is not None:
        chart.retcon_minute = int(retcon_minute)
    chart.rectification_range_used = bool(
        rectification_range_used
        if rectification_range_used is not None
        else getattr(chart, "rectification_range_used", False)
    )
    if rectification_range_start_minute is not None:
        chart.rectification_range_start_minute = int(rectification_range_start_minute)
    if rectification_range_end_minute is not None:
        chart.rectification_range_end_minute = int(rectification_range_end_minute)
    apply_time_specific_metadata_policy(chart)
    resolved_signs_unknown, resolved_unknown_signs = _resolve_unknown_sign_metadata(
        chart,
        birthtime_unknown=birthtime_unknown,
        retcon_time_used=retcon_time_used,
    )
    chart.signs_unknown = resolved_signs_unknown
    chart.unknown_signs = list(resolved_unknown_signs)
    (
        human_design_type,
        human_design_authority,
        human_design_profile,
    ) = _resolve_human_design_metadata(chart)
    bazi_metadata = _resolve_bazi_metadata(chart)
    body_dynamics_roles = _resolve_body_dynamics_roles(chart)
    conn = _get_conn()
    with closing(conn), conn:
        cur = conn.execute(
            """
            INSERT INTO charts
                (name, alias, from_whence, gender, birth_place, datetime_iso, tz_name,
                 lat, lon, used_utc_fallback, sentiments, relationship_types, tags, reminds_me_of,
                 comments,
                 emoji_portrait,
                 enneagram_type, tritype, mbti,
                 quotes,
                 rectification_notes,
                 biography,
                 chart_data_source,
                 alternate_chart_uid,
                 positive_sentiment_intensity, negative_sentiment_intensity,
                 familiarity, alignment_score, cultural_contribution_score, sexiness_score, weirdness_score, matched_expectations, familiarity_factors, age_when_first_met, year_first_encountered, current_relationship, last_encounter, data_rating, social_score,
                 birthtime_unknown,
                 signs_unknown, unknown_signs,
                 retcon_time_used, retcon_hour, retcon_minute,
                 rectification_range_used, rectification_range_start_minute, rectification_range_end_minute,
                 dominant_sign_weights, dominant_planet_weights, dominant_nakshatra_weights, dominant_element_weights, enneagram_type_weights, dominant_enneagram_type, top_three_enneagram_types, dominant_mode, modal_distribution,
                 body_dynamics_roles,
                 human_design_gates, human_design_lines, human_design_channels,
                 human_design_type, human_design_authority, human_design_profile,
                 bazi_year_pillar, bazi_month_pillar, bazi_day_pillar, bazi_hour_pillar,
                 bazi_year_element, bazi_month_element, bazi_day_element, bazi_hour_element,
                 chart_type,
                 source,
                 is_placeholder,
                 is_deceased,
                 birth_month,
                 birth_day,
                 birth_year,
                 death_month,
                 death_day,
                 death_year,
                 deathtime_unknown,
                 death_hour,
                 death_minute,
                 death_place,
                 auto_generated,
                 created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                chart.name,
                getattr(chart, "alias", None),
                getattr(chart, "from_whence", None),
                getattr(chart, "gender", None),
                birth_place,
                chart.dt.isoformat(),
                str(chart.dt.tzinfo) if chart.dt.tzinfo else None,
                chart.lat,
                chart.lon,
                1 if getattr(chart, "used_utc_fallback", False) else 0,
                _serialize_sentiments(
                    sentiments
                    if sentiments is not None
                    else getattr(chart, "sentiments", [])
                ),
                _serialize_relationship_types(
                    relationship_types
                    if relationship_types is not None
                    else getattr(chart, "relationship_types", [])
                ),
                _serialize_tags(getattr(chart, "tags", [])),
                getattr(chart, "reminds_me_of", None),
                getattr(chart, "comments", None),
                getattr(chart, "emoji_portrait", None),
                _serialize_string_list(getattr(chart, "enneagram_type", ["0", "0"])),
                _serialize_int_list(getattr(chart, "tritype", [0, 0, 0])),
                _serialize_string_list(getattr(chart, "mbti", ["?", "?", "?", "?"])),
                _serialize_quotes(getattr(chart, "quotes", [])),
                getattr(chart, "rectification_notes", None),
                getattr(chart, "biography", None),
                getattr(chart, "chart_data_source", None),
                getattr(chart, "alternate_chart_uid", None),
                _normalize_optional_sentiment_metric(
                    getattr(chart, "positive_sentiment_intensity", None)
                ),
                _normalize_optional_sentiment_metric(
                    getattr(chart, "negative_sentiment_intensity", None)
                ),
                _normalize_optional_sentiment_metric(
                    getattr(chart, "familiarity", None)
                ),
                _normalize_alignment_score(
                    getattr(chart, "alignment_score", None)
                ),
                _normalize_alignment_score(
                    getattr(chart, "cultural_contribution_score", None)
                ),
                _normalize_sexiness_score(
                    getattr(chart, "sexiness_score", None)
                ),
                _normalize_weirdness_score(getattr(chart, "weirdness_score", None)),
                _normalize_matched_expectations(
                    getattr(chart, "matched_expectations", None)
                ),
                _serialize_familiarity_factors(
                    getattr(chart, "familiarity_factors", [])
                ),
                max(0, int(getattr(chart, "age_when_first_met", 0) or 0)),
                _normalize_year_first_encountered(getattr(chart, "year_first_encountered", None)),
                1 if bool(getattr(chart, "current_relationship", True)) else 0,
                _normalize_last_encounter(getattr(chart, "last_encounter", None)),
                str(getattr(chart, "data_rating", "blank") or "blank"),
                calculate_social_score(
                    getattr(chart, "positive_sentiment_intensity", None),
                    getattr(chart, "negative_sentiment_intensity", None),
                    getattr(chart, "familiarity", None),
                ),
                int(resolved_birthtime_unknown),
                int(resolved_signs_unknown),
                _serialize_string_list(resolved_unknown_signs),
                int(resolved_retcon_time_used),
                int(retcon_hour) if retcon_hour is not None else getattr(chart, "retcon_hour", None),
                int(retcon_minute) if retcon_minute is not None else getattr(chart, "retcon_minute", None),
                int(bool(getattr(chart, "rectification_range_used", False))),
                getattr(chart, "rectification_range_start_minute", None),
                getattr(chart, "rectification_range_end_minute", None),
                _serialize_dominance_weight_map(
                    dominant_sign_weights
                    if dominant_sign_weights is not None
                    else getattr(chart, "dominant_sign_weights", None)
                ),
                _serialize_dominance_weight_map(
                    dominant_planet_weights
                    if dominant_planet_weights is not None
                    else getattr(chart, "dominant_planet_weights", None)
                ),
                _serialize_dominance_weight_map(
                    dominant_nakshatra_weights
                    if dominant_nakshatra_weights is not None
                    else getattr(chart, "dominant_nakshatra_weights", None)
                ),
                _serialize_dominance_weight_map(getattr(chart, "dominant_element_weights", None)),
                _serialize_weight_map(getattr(chart, "enneagram_type_weights", None)),
                getattr(chart, "dominant_enneagram_type", None),
                _serialize_int_list(getattr(chart, "top_three_enneagram_types", None)),
                getattr(chart, "dominant_mode", None),
                _serialize_dominance_weight_map(getattr(chart, "modal_distribution", None)),
                _serialize_body_dynamics_roles(body_dynamics_roles),
                _serialize_int_list(getattr(chart, "human_design_gates", None)),
                _serialize_int_list(getattr(chart, "human_design_lines", None)),
                _serialize_string_list(getattr(chart, "human_design_channels", None)),
                human_design_type,
                human_design_authority,
                human_design_profile,
                bazi_metadata.get("bazi_year_pillar"),
                bazi_metadata.get("bazi_month_pillar"),
                bazi_metadata.get("bazi_day_pillar"),
                bazi_metadata.get("bazi_hour_pillar"),
                bazi_metadata.get("bazi_year_element"),
                bazi_metadata.get("bazi_month_element"),
                bazi_metadata.get("bazi_day_element"),
                bazi_metadata.get("bazi_hour_element"),
                resolved_chart_type,
                resolved_chart_type,
                int(
                    is_placeholder
                    if is_placeholder is not None
                    else bool(getattr(chart, "is_placeholder", False))
                ),
                int(
                    is_deceased
                    if is_deceased is not None
                    else bool(getattr(chart, "is_deceased", False))
                ),
                birth_month,
                birth_day,
                birth_year,
                death_month if death_month is not None else getattr(chart, "death_month", None),
                death_day if death_day is not None else getattr(chart, "death_day", None),
                death_year if death_year is not None else getattr(chart, "death_year", None),
                int(deathtime_unknown if deathtime_unknown is not None else bool(getattr(chart, "deathtime_unknown", False))),
                death_hour if death_hour is not None else getattr(chart, "death_hour", None),
                death_minute if death_minute is not None else getattr(chart, "death_minute", None),
                death_place if death_place is not None else getattr(chart, "death_place", None),
                int(bool(auto_generated if auto_generated is not None else getattr(chart, "auto_generated", False))),
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
            ),
        )
        chart_id = cur.lastrowid
        chart_uid = _generate_chart_uid(
            {
                str(row[0]).strip().upper()
                for row in conn.execute(
                    "SELECT chart_uid FROM charts WHERE chart_uid IS NOT NULL AND chart_uid != ''"
                ).fetchall()
                if str(row[0]).strip()
            }
        )
        conn.execute(
            "UPDATE charts SET chart_uid = ? WHERE id = ?",
            (chart_uid, int(chart_id)),
        )
        _sync_reciprocal_reminds_me_of_links(
            conn,
            chart_uid,
            getattr(chart, "reminds_me_of", None),
        )
        if birth_place is not None:
            setattr(chart, "birth_place", birth_place)
        _write_chart_derived_cache(conn, int(chart_id), chart)
    # Publish the UID only after both the row and its cache have committed.
    setattr(chart, "chart_uid", chart_uid)
    _chart_save_committed()
    return chart_id


def find_chart_name_matches_by_birth_day(
    birth_month: Optional[int],
    birth_day: Optional[int],
) -> list[str]:
    """
    Return chart names matching the supplied birth month/day.

    Results are ordered newest-first for fast, relevant duplicate checks.
    """
    if birth_month is None or birth_day is None:
        return []

    conn = _get_conn()
    rows = conn.execute(
        """
        SELECT name
        FROM charts
        WHERE birth_month = ?
          AND birth_day = ?
        ORDER BY created_at DESC, id DESC
        """,
        (int(birth_month), int(birth_day)),
    ).fetchall()
    conn.close()
    return [str(row[0]).strip() for row in rows if row and row[0]]


def update_chart(
    chart_id: int,
    chart,
    birth_place: Optional[str] = None,
    sentiments: Optional[list[str]] = None,
    relationship_types: Optional[list[str]] = None,
    birthtime_unknown: Optional[bool] = None,
    retcon_time_used: Optional[bool] = None,
    dominant_sign_weights: Optional[dict[str, float]] = None,
    dominant_planet_weights: Optional[dict[str, float]] = None,
    dominant_nakshatra_weights: Optional[dict[str, float]] = None,
    chart_type: Optional[str] = None,
    source: Optional[str] = None,
    is_placeholder: Optional[bool] = None,
    is_deceased: Optional[bool] = None,
    birth_month: Optional[int] = None,
    birth_day: Optional[int] = None,
    birth_year: Optional[int] = None,
    death_month: Optional[int] = None,
    death_day: Optional[int] = None,
    death_year: Optional[int] = None,
    deathtime_unknown: Optional[bool] = None,
    death_hour: Optional[int] = None,
    death_minute: Optional[int] = None,
    death_place: Optional[str] = None,
    retcon_hour: Optional[int] = None,
    retcon_minute: Optional[int] = None,
    rectification_range_used: Optional[bool] = None,
    rectification_range_start_minute: Optional[int] = None,
    rectification_range_end_minute: Optional[int] = None,
) -> None:
    """Update a saved chart by id."""
    resolved_birth_place = (
        birth_place
        if birth_place is not None
        else getattr(chart, "birth_place", None)
    )
    resolved_chart_type = _normalize_chart_type(
        chart_type
        or source
        or getattr(chart, "chart_type", None)
        or getattr(chart, "source", None)
    )
    resolved_birthtime_unknown = bool(
        birthtime_unknown
        if birthtime_unknown is not None
        else bool(getattr(chart, "birthtime_unknown", False))
    )
    resolved_retcon_time_used = bool(
        retcon_time_used
        if retcon_time_used is not None
        else bool(getattr(chart, "retcon_time_used", False))
    )
    chart.birthtime_unknown = resolved_birthtime_unknown
    chart.retcon_time_used = resolved_retcon_time_used
    if retcon_hour is not None:
        chart.retcon_hour = int(retcon_hour)
    if retcon_minute is not None:
        chart.retcon_minute = int(retcon_minute)
    chart.rectification_range_used = bool(
        rectification_range_used
        if rectification_range_used is not None
        else getattr(chart, "rectification_range_used", False)
    )
    if rectification_range_start_minute is not None:
        chart.rectification_range_start_minute = int(rectification_range_start_minute)
    if rectification_range_end_minute is not None:
        chart.rectification_range_end_minute = int(rectification_range_end_minute)
    apply_time_specific_metadata_policy(chart)
    resolved_signs_unknown, resolved_unknown_signs = _resolve_unknown_sign_metadata(
        chart,
        birthtime_unknown=birthtime_unknown,
        retcon_time_used=retcon_time_used,
    )
    chart.signs_unknown = resolved_signs_unknown
    chart.unknown_signs = list(resolved_unknown_signs)
    (
        human_design_type,
        human_design_authority,
        human_design_profile,
    ) = _resolve_human_design_metadata(chart)
    bazi_metadata = _resolve_bazi_metadata(chart)
    body_dynamics_roles = _resolve_body_dynamics_roles(chart)
    conn = _get_conn()
    with conn:
        _ensure_chart_uids(conn)
        existing_uid_row = conn.execute(
            "SELECT chart_uid FROM charts WHERE id = ?",
            (int(chart_id),),
        ).fetchone()
        if existing_uid_row and existing_uid_row[0]:
            setattr(chart, "chart_uid", str(existing_uid_row[0]))
        conn.execute(
            """
            UPDATE charts
            SET name = ?,
                alias = ?,
                from_whence = ?,
                gender = ?,
                birth_place = ?,
                datetime_iso = ?,
                tz_name = ?,
                lat = ?,
                lon = ?,
                used_utc_fallback = ?,
                sentiments = ?,
                relationship_types = ?,
                tags = ?,
                reminds_me_of = ?,
                comments = ?,
                emoji_portrait = ?,
                enneagram_type = ?,
                tritype = ?,
                mbti = ?,
                quotes = ?,
                rectification_notes = ?,
                biography = ?,
                chart_data_source = ?,
                alternate_chart_uid = ?,
                positive_sentiment_intensity = ?,
                negative_sentiment_intensity = ?,
                familiarity = ?,
                alignment_score = ?,
                cultural_contribution_score = ?,
                sexiness_score = ?,
                weirdness_score = ?,
                matched_expectations = ?,
                familiarity_factors = ?,
                age_when_first_met = ?,
                year_first_encountered = ?,
                current_relationship = ?,
                last_encounter = ?,
                data_rating = ?,
                social_score = ?,
                birthtime_unknown = ?,
                signs_unknown = ?,
                unknown_signs = ?,
                retcon_time_used = ?,
                retcon_hour = ?,
                retcon_minute = ?,
                rectification_range_used = ?,
                rectification_range_start_minute = ?,
                rectification_range_end_minute = ?,
                dominant_sign_weights = ?,
                dominant_planet_weights = ?,
                dominant_nakshatra_weights = ?,
                dominant_element_weights = ?,
                enneagram_type_weights = ?,
                dominant_enneagram_type = ?,
                top_three_enneagram_types = ?,
                dominant_mode = ?,
                modal_distribution = ?,
                body_dynamics_roles = ?,
                human_design_gates = ?,
                human_design_lines = ?,
                human_design_channels = ?,
                human_design_type = ?,
                human_design_authority = ?,
                human_design_profile = ?,
                bazi_year_pillar = ?,
                bazi_month_pillar = ?,
                bazi_day_pillar = ?,
                bazi_hour_pillar = ?,
                bazi_year_element = ?,
                bazi_month_element = ?,
                bazi_day_element = ?,
                bazi_hour_element = ?,
                chart_type = ?,
                source = ?,
                is_placeholder = ?,
                is_deceased = ?,
                birth_month = ?,
                birth_day = ?,
                birth_year = ?,
                death_month = ?,
                death_day = ?,
                death_year = ?,
                deathtime_unknown = ?,
                death_hour = ?,
                death_minute = ?,
                death_place = ?
            WHERE id = ?
            """,
            (
                chart.name,
                getattr(chart, "alias", None),
                getattr(chart, "from_whence", None),
                getattr(chart, "gender", None),
                resolved_birth_place,
                chart.dt.isoformat(),
                str(chart.dt.tzinfo) if chart.dt.tzinfo else None,
                chart.lat,
                chart.lon,
                1 if getattr(chart, "used_utc_fallback", False) else 0,
                _serialize_sentiments(
                    sentiments
                    if sentiments is not None
                    else getattr(chart, "sentiments", [])
                ),
                _serialize_relationship_types(
                    relationship_types
                    if relationship_types is not None
                    else getattr(chart, "relationship_types", [])
                ),
                _serialize_tags(getattr(chart, "tags", [])),
                getattr(chart, "reminds_me_of", None),
                getattr(chart, "comments", None),
                getattr(chart, "emoji_portrait", None),
                _serialize_string_list(getattr(chart, "enneagram_type", ["0", "0"])),
                _serialize_int_list(getattr(chart, "tritype", [0, 0, 0])),
                _serialize_string_list(getattr(chart, "mbti", ["?", "?", "?", "?"])),
                _serialize_quotes(getattr(chart, "quotes", [])),
                getattr(chart, "rectification_notes", None),
                getattr(chart, "biography", None),
                getattr(chart, "chart_data_source", None),
                getattr(chart, "alternate_chart_uid", None),
                _normalize_optional_sentiment_metric(
                    getattr(chart, "positive_sentiment_intensity", None)
                ),
                _normalize_optional_sentiment_metric(
                    getattr(chart, "negative_sentiment_intensity", None)
                ),
                _normalize_optional_sentiment_metric(
                    getattr(chart, "familiarity", None)
                ),
                _normalize_alignment_score(
                    getattr(chart, "alignment_score", None)
                ),
                _normalize_alignment_score(
                    getattr(chart, "cultural_contribution_score", None)
                ),
                _normalize_sexiness_score(
                    getattr(chart, "sexiness_score", None)
                ),
                _normalize_weirdness_score(getattr(chart, "weirdness_score", None)),
                _normalize_matched_expectations(
                    getattr(chart, "matched_expectations", None)
                ),
                _serialize_familiarity_factors(
                    getattr(chart, "familiarity_factors", [])
                ),
                max(0, int(getattr(chart, "age_when_first_met", 0) or 0)),
                _normalize_year_first_encountered(getattr(chart, "year_first_encountered", None)),
                1 if bool(getattr(chart, "current_relationship", True)) else 0,
                _normalize_last_encounter(getattr(chart, "last_encounter", None)),
                str(getattr(chart, "data_rating", "blank") or "blank"),
                calculate_social_score(
                    getattr(chart, "positive_sentiment_intensity", None),
                    getattr(chart, "negative_sentiment_intensity", None),
                    getattr(chart, "familiarity", None),
                ),
                int(resolved_birthtime_unknown),
                int(resolved_signs_unknown),
                _serialize_string_list(resolved_unknown_signs),
                int(resolved_retcon_time_used),
                int(retcon_hour) if retcon_hour is not None else getattr(chart, "retcon_hour", None),
                int(retcon_minute) if retcon_minute is not None else getattr(chart, "retcon_minute", None),
                int(bool(getattr(chart, "rectification_range_used", False))),
                getattr(chart, "rectification_range_start_minute", None),
                getattr(chart, "rectification_range_end_minute", None),
                _serialize_dominance_weight_map(
                    dominant_sign_weights
                    if dominant_sign_weights is not None
                    else getattr(chart, "dominant_sign_weights", None)
                ),
                _serialize_dominance_weight_map(
                    dominant_planet_weights
                    if dominant_planet_weights is not None
                    else getattr(chart, "dominant_planet_weights", None)
                ),
                _serialize_dominance_weight_map(
                    dominant_nakshatra_weights
                    if dominant_nakshatra_weights is not None
                    else getattr(chart, "dominant_nakshatra_weights", None)
                ),
                _serialize_dominance_weight_map(getattr(chart, "dominant_element_weights", None)),
                _serialize_weight_map(getattr(chart, "enneagram_type_weights", None)),
                getattr(chart, "dominant_enneagram_type", None),
                _serialize_int_list(getattr(chart, "top_three_enneagram_types", None)),
                getattr(chart, "dominant_mode", None),
                _serialize_dominance_weight_map(getattr(chart, "modal_distribution", None)),
                _serialize_body_dynamics_roles(body_dynamics_roles),
                _serialize_int_list(getattr(chart, "human_design_gates", None)),
                _serialize_int_list(getattr(chart, "human_design_lines", None)),
                _serialize_string_list(getattr(chart, "human_design_channels", None)),
                human_design_type,
                human_design_authority,
                human_design_profile,
                bazi_metadata.get("bazi_year_pillar"),
                bazi_metadata.get("bazi_month_pillar"),
                bazi_metadata.get("bazi_day_pillar"),
                bazi_metadata.get("bazi_hour_pillar"),
                bazi_metadata.get("bazi_year_element"),
                bazi_metadata.get("bazi_month_element"),
                bazi_metadata.get("bazi_day_element"),
                bazi_metadata.get("bazi_hour_element"),
                resolved_chart_type,
                resolved_chart_type,
                int(
                    is_placeholder
                    if is_placeholder is not None
                    else bool(getattr(chart, "is_placeholder", False))
                ),
                int(
                    is_deceased
                    if is_deceased is not None
                    else bool(getattr(chart, "is_deceased", False))
                ),
                birth_month,
                birth_day,
                birth_year,
                death_month if death_month is not None else getattr(chart, "death_month", None),
                death_day if death_day is not None else getattr(chart, "death_day", None),
                death_year if death_year is not None else getattr(chart, "death_year", None),
                int(deathtime_unknown if deathtime_unknown is not None else bool(getattr(chart, "deathtime_unknown", False))),
                death_hour if death_hour is not None else getattr(chart, "death_hour", None),
                death_minute if death_minute is not None else getattr(chart, "death_minute", None),
                death_place if death_place is not None else getattr(chart, "death_place", None),
                chart_id,
            ),
        )
        _sync_reciprocal_reminds_me_of_links(
            conn,
            getattr(chart, "chart_uid", None),
            getattr(chart, "reminds_me_of", None),
        )
    if resolved_birth_place is not None:
        setattr(chart, "birth_place", resolved_birth_place)
    conn.close()
    _persist_chart_derived_cache(int(chart_id), chart)
    _chart_save_committed()


def update_chart_lightweight_metadata(chart_id: int, chart) -> None:
    """Update non-derived Chart View metadata without recalculating astrology payloads.

    This path is intentionally limited to fields that do not affect positions,
    houses, Human Design, BaZi, body dynamics, or prediction cache signatures.
    It keeps lucygoosey alias/from/notes-style saves from paying the full
    ``update_chart`` cost.
    """
    resolved_chart_type = _normalize_chart_type(
        getattr(chart, "chart_type", None) or getattr(chart, "source", None)
    )
    conn = _get_conn()
    with conn:
        _ensure_chart_uids(conn)
        existing_uid_row = conn.execute(
            "SELECT chart_uid FROM charts WHERE id = ?",
            (int(chart_id),),
        ).fetchone()
        if existing_uid_row and existing_uid_row[0]:
            setattr(chart, "chart_uid", str(existing_uid_row[0]))
        conn.execute(
            """
            UPDATE charts
            SET name = ?,
                alias = ?,
                from_whence = ?,
                gender = ?,
                sentiments = ?,
                relationship_types = ?,
                tags = ?,
                reminds_me_of = ?,
                comments = ?,
                emoji_portrait = ?,
                enneagram_type = ?,
                tritype = ?,
                mbti = ?,
                quotes = ?,
                rectification_notes = ?,
                biography = ?,
                chart_data_source = ?,
                alternate_chart_uid = ?,
                positive_sentiment_intensity = ?,
                negative_sentiment_intensity = ?,
                familiarity = ?,
                alignment_score = ?,
                cultural_contribution_score = ?,
                sexiness_score = ?,
                weirdness_score = ?,
                matched_expectations = ?,
                familiarity_factors = ?,
                age_when_first_met = ?,
                year_first_encountered = ?,
                current_relationship = ?,
                last_encounter = ?,
                data_rating = ?,
                social_score = ?,
                chart_type = ?,
                source = ?,
                is_deceased = ?,
                death_month = ?,
                death_day = ?,
                death_year = ?,
                deathtime_unknown = ?,
                death_hour = ?,
                death_minute = ?,
                death_place = ?
            WHERE id = ?
            """,
            (
                chart.name,
                getattr(chart, "alias", None),
                getattr(chart, "from_whence", None),
                getattr(chart, "gender", None),
                _serialize_sentiments(getattr(chart, "sentiments", [])),
                _serialize_relationship_types(getattr(chart, "relationship_types", [])),
                _serialize_tags(getattr(chart, "tags", [])),
                getattr(chart, "reminds_me_of", None),
                getattr(chart, "comments", None),
                getattr(chart, "emoji_portrait", None),
                _serialize_string_list(getattr(chart, "enneagram_type", ["0", "0"])),
                _serialize_int_list(getattr(chart, "tritype", [0, 0, 0])),
                _serialize_string_list(getattr(chart, "mbti", ["?", "?", "?", "?"])),
                _serialize_quotes(getattr(chart, "quotes", [])),
                getattr(chart, "rectification_notes", None),
                getattr(chart, "biography", None),
                getattr(chart, "chart_data_source", None),
                getattr(chart, "alternate_chart_uid", None),
                _normalize_optional_sentiment_metric(getattr(chart, "positive_sentiment_intensity", None)),
                _normalize_optional_sentiment_metric(getattr(chart, "negative_sentiment_intensity", None)),
                _normalize_optional_sentiment_metric(getattr(chart, "familiarity", None)),
                _normalize_alignment_score(getattr(chart, "alignment_score", None)),
                _normalize_alignment_score(getattr(chart, "cultural_contribution_score", None)),
                _normalize_sexiness_score(getattr(chart, "sexiness_score", None)),
                _normalize_weirdness_score(getattr(chart, "weirdness_score", None)),
                _normalize_matched_expectations(getattr(chart, "matched_expectations", None)),
                _serialize_familiarity_factors(getattr(chart, "familiarity_factors", [])),
                max(0, int(getattr(chart, "age_when_first_met", 0) or 0)),
                _normalize_year_first_encountered(getattr(chart, "year_first_encountered", None)),
                1 if bool(getattr(chart, "current_relationship", True)) else 0,
                _normalize_last_encounter(getattr(chart, "last_encounter", None)),
                str(getattr(chart, "data_rating", "blank") or "blank"),
                calculate_social_score(
                    getattr(chart, "positive_sentiment_intensity", None),
                    getattr(chart, "negative_sentiment_intensity", None),
                    getattr(chart, "familiarity", None),
                ),
                resolved_chart_type,
                resolved_chart_type,
                int(bool(getattr(chart, "is_deceased", False))),
                getattr(chart, "death_month", None),
                getattr(chart, "death_day", None),
                getattr(chart, "death_year", None),
                int(bool(getattr(chart, "deathtime_unknown", False))),
                getattr(chart, "death_hour", None),
                getattr(chart, "death_minute", None),
                getattr(chart, "death_place", None),
                int(chart_id),
            ),
        )
        _sync_reciprocal_reminds_me_of_links(
            conn,
            getattr(chart, "chart_uid", None),
            getattr(chart, "reminds_me_of", None),
        )
    conn.close()


def update_chart_by_uid(chart_uid: str | None, chart, **kwargs: Any) -> None:
    """Update a saved chart by stable chart UID."""
    chart_id = get_chart_id_by_uid(chart_uid)
    normalized_uid = _normalize_chart_uid(chart_uid)
    if chart_id is None or normalized_uid is None:
        raise ValueError(f"No chart with UID {chart_uid!r}")
    setattr(chart, "chart_uid", normalized_uid)
    update_chart(chart_id, chart, **kwargs)


def list_human_design_synastry_candidates():
    """Return UID-first, lightweight gate records for HD synastry ranking."""
    from ephemeraldaddy.analysis.human_design_synastry import (
        HumanDesignSynastryCandidate,
        normalize_gates,
    )

    conn = _get_conn()
    with conn:
        _ensure_chart_uids(conn)
    columns = _table_columns(conn, "charts")
    profile_select = (
        "human_design_profile"
        if "human_design_profile" in columns
        else "NULL AS human_design_profile"
    )
    rows = conn.execute(
        f"""
        SELECT chart_uid, name, alias, human_design_gates,
               birthtime_unknown, retcon_time_used, gender, source, chart_type,
               relationship_types, derived_birth_data_signature, {profile_select}
        FROM charts
        WHERE COALESCE(is_placeholder, 0) = 0
          AND LOWER(COALESCE(
                NULLIF(TRIM(chart_type), ''),
                NULLIF(TRIM(source), ''),
                ''
              )) != 'hypothetical'
          AND COALESCE(human_design_gates, '') != ''
        """
    ).fetchall()
    return [
        HumanDesignSynastryCandidate(
            chart_uid=str(row[0] or "").strip().upper(),
            name=str(row[1] or "Unnamed chart"),
            alias=str(row[2]).strip() if row[2] else None,
            gates=normalize_gates(_parse_int_list(row[3])),
            uses_houses=not bool(row[4]) or bool(row[5]),
            gender=str(row[6]).strip() if row[6] else None,
            source=str(row[7]).strip() if row[7] else None,
            chart_type=str(row[8]).strip() if row[8] else None,
            relationship_types=tuple(_parse_string_list(row[9])),
            astro_data_signature=str(row[10]).strip() if row[10] else None, #was originally row[7], got moved, make sure this doesn't cause issues.
            profile=str(row[11]).strip() if row[11] else None,
        )
        for row in rows
        if str(row[0] or "").strip()
    ]


def list_human_design_resonance_candidates():
    """Return candidates with signature-keyed, lazily backfilled gate-line activations.

    Older databases did not persist gate identity alongside HD lines.  The
    cache below derives only missing or stale rows in one batch, then reuses
    them until the chart's astronomical-data signature changes.
    """
    from dataclasses import replace

    from ephemeraldaddy.analysis.human_design import (
        get_active_human_design_gates_and_lines,
    )

    candidates = list_human_design_synastry_candidates()
    if not candidates:
        return []

    conn = _get_conn()
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS human_design_resonance_cache (
                chart_uid TEXT PRIMARY KEY,
                astro_data_signature TEXT NOT NULL,
                gate_lines TEXT NOT NULL
            )
            """
        )
        cached_rows = conn.execute(
            """
            SELECT chart_uid, astro_data_signature, gate_lines
            FROM human_design_resonance_cache
            """
        ).fetchall()

    cached_by_uid = {
        str(row[0] or "").strip().upper(): (str(row[1] or ""), str(row[2] or ""))
        for row in cached_rows
        if str(row[0] or "").strip()
    }
    candidates_by_uid = {candidate.chart_uid: candidate for candidate in candidates}
    stale_uids = [
        candidate.chart_uid
        for candidate in candidates
        if cached_by_uid.get(candidate.chart_uid, (None,))[0]
        != str(candidate.astro_data_signature or "")
    ]
    if stale_uids:
        charts_by_uid = load_charts_by_uids(stale_uids)
        backfill_rows = []
        for chart_uid in stale_uids:
            chart = charts_by_uid.get(chart_uid)
            try:
                _gates, gate_lines = get_active_human_design_gates_and_lines(chart)
            except Exception:
                gate_lines = set()
            serialized = _serialize_string_list(
                f"{gate}.{line}" for gate, line in sorted(gate_lines)
            )
            signature = str(candidates_by_uid[chart_uid].astro_data_signature or "")
            cached_by_uid[chart_uid] = (signature, serialized)
            backfill_rows.append((chart_uid, signature, serialized))
        with conn:
            conn.executemany(
                """
                INSERT INTO human_design_resonance_cache (
                    chart_uid, astro_data_signature, gate_lines
                ) VALUES (?, ?, ?)
                ON CONFLICT(chart_uid) DO UPDATE SET
                    astro_data_signature = excluded.astro_data_signature,
                    gate_lines = excluded.gate_lines
                """,
                backfill_rows,
            )

    def parse_gate_lines(serialized: str) -> frozenset[tuple[int, int]]:
        gate_lines = set()
        for value in _parse_string_list(serialized):
            try:
                gate, line = (int(part) for part in value.split(".", 1))
            except (TypeError, ValueError):
                continue
            if 1 <= gate <= 64 and 1 <= line <= 6:
                gate_lines.add((gate, line))
        return frozenset(gate_lines)

    return [
        replace(
            candidate,
            gate_lines=parse_gate_lines(cached_by_uid[candidate.chart_uid][1]),
        )
        for candidate in candidates
    ]


def list_charts() -> List[
    Tuple[
        int,
        str,
        Optional[str],
        Optional[str],
        str,
        Optional[str],
        str,
        int,
        int,
        int,
        Optional[int],
        int,
        Optional[int],
        int,
        str,
        int,
        int,
        Optional[int],
        Optional[int],
        Optional[int],
        Optional[int],
        Optional[int],
    ]
]:
    """
    Return a list of saved charts:
    (id, name, alias, gender, datetime_iso, birth_place, created_at,
    used_utc_fallback, birthtime_unknown, retcon_time_used,
    familiarity, age_when_first_met, year_first_encountered,
    social_score, chart_type, is_placeholder, is_deceased,
    birth_month, birth_day, birth_year, retcon_hour, retcon_minute,
    from_whence, data_rating, relationship_types, tags, reminds_me_of,
    dominant_sign_weights, dominant_planet_weights, dominant_mode, chart_uid,
    weirdness_score, weirdness_formula_version, weirdness_norm_signature,
    chart_uid)

    The first 22 fields are kept in their historical order for callers that
    index into the row tuple; lightweight display/filter fields are appended so
    Database View rendering can avoid hydrating full Chart objects.
    """
    conn = _get_conn()
    with conn:
        _ensure_chart_uids(conn)
    conn.row_factory = sqlite3.Row
    cur = conn.execute(
        """
        SELECT id,
               name,
               alias,
               from_whence,
               gender,
               datetime_iso,
               birth_place,
               created_at,
               used_utc_fallback,
               birthtime_unknown,
               retcon_time_used,
               familiarity,
               age_when_first_met,
               year_first_encountered,
               social_score,
               positive_sentiment_intensity,
               negative_sentiment_intensity,
               COALESCE(chart_type, source) AS chart_type,
               is_placeholder,
               is_deceased,
               birth_month,
               birth_day,
               birth_year,
               retcon_hour,
               retcon_minute,
               data_rating,
               relationship_types,
               tags,
               reminds_me_of,
               dominant_sign_weights,
               dominant_planet_weights,
               dominant_mode,
               chart_uid,
               weirdness_score,
               weirdness_formula_version,
               weirdness_norm_signature,
               auto_generated
        FROM charts
        ORDER BY created_at DESC
        """
    )
    raw_rows = cur.fetchall()
    conn.close()

    rows: List[
        Tuple[
            int,
            str,
            Optional[str],
            Optional[str],
            str,
            Optional[str],
            str,
            int,
            int,
            int,
            Optional[int],
            int,
            Optional[int],
            int,
            str,
            int,
            int,
            Optional[int],
            Optional[int],
            Optional[int],
            Optional[int],
            Optional[int],
        ]
    ] = []
    for row in raw_rows:
        normalized_familiarity = _normalize_optional_sentiment_metric(row["familiarity"])
        resolved_social_score = (
            int(row["social_score"])
            if row["social_score"] is not None
            else calculate_social_score(
                row["positive_sentiment_intensity"],
                row["negative_sentiment_intensity"],
                row["familiarity"],
            )
        )
        rows.append(
            (
                int(row["id"]),
                str(row["name"] or ""),
                row["alias"],
                row["gender"],
                str(row["datetime_iso"] or ""),
                row["birth_place"],
                str(row["created_at"] or ""),
                int(row["used_utc_fallback"] or 0),
                int(row["birthtime_unknown"] or 0),
                int(row["retcon_time_used"] or 0),
                normalized_familiarity,
                max(0, int(row["age_when_first_met"] or 0)),
                _normalize_year_first_encountered(row["year_first_encountered"]),
                resolved_social_score,
                _normalize_chart_type(row["chart_type"]),
                int(row["is_placeholder"] or 0),
                int(row["is_deceased"] or 0),
                int(row["birth_month"]) if row["birth_month"] is not None else None,
                int(row["birth_day"]) if row["birth_day"] is not None else None,
                int(row["birth_year"]) if row["birth_year"] is not None else None,
                int(row["retcon_hour"]) if row["retcon_hour"] is not None else None,
                int(row["retcon_minute"]) if row["retcon_minute"] is not None else None,
                row["from_whence"],
                str(row["data_rating"] or "blank"),
                row["relationship_types"],
                row["tags"],
                row["reminds_me_of"],
                row["dominant_sign_weights"],
                row["dominant_planet_weights"],
                row["dominant_mode"],
                row["chart_uid"],
                _normalize_weirdness_score(row["weirdness_score"]),
                int(row["weirdness_formula_version"]) if row["weirdness_formula_version"] is not None else None,
                str(row["weirdness_norm_signature"] or ""),
                row["chart_uid"],
                int(row["auto_generated"] or 0),
            )
        )
    return rows


def list_duplicate_exclusions() -> set[tuple[int, int]]:
    """Return canonical chart-id pairs explicitly marked as not duplicates."""
    uid_pairs = list_duplicate_exclusion_uids()
    if uid_pairs:
        uid_to_id = get_chart_ids_by_uid(uid for pair in uid_pairs for uid in pair)
        return {
            tuple(sorted((int(uid_to_id[left_uid]), int(uid_to_id[right_uid]))))
            for left_uid, right_uid in uid_pairs
            if left_uid in uid_to_id and right_uid in uid_to_id
        }
    conn = _get_conn()
    rows = conn.execute(
        """
        SELECT chart_id_low, chart_id_high
        FROM duplicate_exclusions
        """
    ).fetchall()
    conn.close()
    return {
        (int(chart_id_low), int(chart_id_high))
        for chart_id_low, chart_id_high in rows
        if chart_id_low is not None and chart_id_high is not None
    }


def list_duplicate_exclusion_uids() -> set[tuple[str, str]]:
    """Return canonical chart-UID pairs explicitly marked as not duplicates."""
    conn = _get_conn()
    with conn:
        _create_duplicate_exclusions_table(conn)
    rows = conn.execute(
        """
        SELECT chart_uid_low, chart_uid_high
        FROM duplicate_exclusions_uid
        """
    ).fetchall()
    conn.close()
    return {
        (str(chart_uid_low), str(chart_uid_high))
        for chart_uid_low, chart_uid_high in rows
        if chart_uid_low and chart_uid_high
    }


def save_duplicate_exclusions(chart_ids: List[int]) -> int:
    """
    Persist all pair combinations from the provided chart ids as non-duplicates.

    Returns the number of newly-inserted pairs.
    """
    normalized_ids = sorted({int(chart_id) for chart_id in chart_ids if chart_id is not None})
    if len(normalized_ids) < 2:
        return 0
    uid_map = get_chart_uid_map(normalized_ids)
    return save_duplicate_exclusions_by_uids(uid_map.values())


def save_duplicate_exclusions_by_uids(chart_uids: Iterable[str | None]) -> int:
    """
    Persist all pair combinations from the provided chart UIDs as non-duplicates.

    Returns the number of newly-inserted pairs.
    """
    normalized_uids = sorted(
        {
            normalized_uid
            for raw_uid in chart_uids
            if (normalized_uid := _normalize_chart_uid(raw_uid)) is not None
        }
    )
    if len(normalized_uids) < 2:
        return 0
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    pairs: list[tuple[str, str, str]] = []
    for index, left_uid in enumerate(normalized_uids):
        for right_uid in normalized_uids[index + 1 :]:
            pairs.append((left_uid, right_uid, now_iso))
    conn = _get_conn()
    inserted = 0
    with conn:
        _create_duplicate_exclusions_table(conn)
        uid_finalized = _app_migration_applied(conn, UID_FINALIZATION_MIGRATION_KEY)
        for left_uid, right_uid, created_at in pairs:
            if not uid_finalized:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO duplicate_exclusions (
                        chart_id_low,
                        chart_id_high,
                        created_at
                    )
                    SELECT
                        CASE WHEN low.id < high.id THEN low.id ELSE high.id END,
                        CASE WHEN low.id < high.id THEN high.id ELSE low.id END,
                        ?
                    FROM charts AS low
                    JOIN charts AS high ON high.chart_uid = ?
                    WHERE low.chart_uid = ?
                    """,
                    (created_at, right_uid, left_uid),
                )
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO duplicate_exclusions_uid (
                    chart_uid_low,
                    chart_uid_high,
                    created_at
                )
                VALUES (?, ?, ?)
                """,
                (left_uid, right_uid, created_at),
            )
            inserted += int(cursor.rowcount or 0)
    conn.close()
    return inserted


def set_current_chart_by_uid(chart_uid: str | None) -> None:
    """Mark exactly one chart as current by stable UID (or clear if None)."""
    normalized_uid = _normalize_chart_uid(chart_uid)
    conn = _get_conn()
    with conn:
        _ensure_chart_uids(conn)
        conn.execute("UPDATE charts SET is_current = 0")
        if normalized_uid is not None:
            conn.execute(
                "UPDATE charts SET is_current = 1 WHERE chart_uid = ?",
                (normalized_uid,),
            )
    conn.close()


def set_current_chart(chart_id: Optional[int]) -> None:
    """Compatibility adapter: mark current chart after resolving a local row ID to UID."""
    if chart_id is None:
        set_current_chart_by_uid(None)
        return
    set_current_chart_by_uid(get_chart_uid(int(chart_id)))


def get_current_chart_uid() -> Optional[str]:
    """Return the current chart UID, if any."""
    conn = _get_conn()
    with conn:
        _ensure_chart_uids(conn)
        cur = conn.execute(
            "SELECT chart_uid FROM charts WHERE is_current = 1 LIMIT 1"
        )
        row = cur.fetchone()
    conn.close()
    if row is None:
        return None
    return _normalize_chart_uid(row[0])


def get_current_chart_id() -> Optional[int]:
    """Compatibility adapter: return the local row ID for the current UID-backed chart."""
    current_uid = get_current_chart_uid()
    if current_uid is None:
        return None
    return get_chart_id_by_uid(current_uid)


def delete_charts(chart_ids: List[int]) -> int:
    """
    Delete charts by id.

    Returns the number of rows deleted.
    """
    if not chart_ids:
        return 0

    placeholders = ", ".join("?" for _ in chart_ids)
    conn = _get_conn()
    with conn:
        _create_chart_trait_metadata_table(conn)
        uid_rows = conn.execute(
            f"SELECT chart_uid FROM charts WHERE id IN ({placeholders})",
            chart_ids,
        ).fetchall()
        chart_uids = [str(row[0]) for row in uid_rows if row and row[0]]
        if chart_uids:
            uid_placeholders = ", ".join("?" for _ in chart_uids)
            conn.execute(
                f"DELETE FROM chart_trait_metadata WHERE chart_uid IN ({uid_placeholders})",
                chart_uids,
            )
            conn.execute(
                f"""
                DELETE FROM duplicate_exclusions_uid
                WHERE chart_uid_low IN ({uid_placeholders})
                   OR chart_uid_high IN ({uid_placeholders})
                """,
                chart_uids + chart_uids,
            )
        cur = conn.execute(
            f"DELETE FROM charts WHERE id IN ({placeholders})",
            chart_ids,
        )
        conn.execute(
            f"""
            DELETE FROM duplicate_exclusions
            WHERE chart_id_low IN ({placeholders})
               OR chart_id_high IN ({placeholders})
            """,
            chart_ids + chart_ids,
        )
    conn.close()
    return cur.rowcount


def delete_charts_by_uids(chart_uids: Iterable[str | None]) -> int:
    """Delete charts by stable chart UID.

    Returns the number of chart rows deleted. Integer-ID cleanup, such as
    duplicate exclusion pruning, is delegated to the legacy-ID delete helper
    after resolving UIDs in the current database.
    """
    chart_ids = list(get_chart_ids_by_uid(chart_uids).values())
    return delete_charts(chart_ids)


def get_chart_uid_map(chart_ids: Iterable[int] | None = None) -> dict[int, str]:
    """Return stable chart UIDs keyed by local integer chart id."""
    conn = _get_conn()
    try:
        with conn:
            _ensure_chart_uids(conn)
        if chart_ids is None:
            rows = conn.execute(
                "SELECT id, chart_uid FROM charts WHERE chart_uid IS NOT NULL AND chart_uid != ''"
            ).fetchall()
        else:
            normalized_ids = sorted(
                {
                    int(chart_id)
                    for chart_id in chart_ids
                    if chart_id is not None and str(chart_id).strip()
                }
            )
            if not normalized_ids:
                return {}
            placeholders = ", ".join("?" for _ in normalized_ids)
            rows = conn.execute(
                f"SELECT id, chart_uid FROM charts WHERE id IN ({placeholders})",
                tuple(normalized_ids),
            ).fetchall()
        return {int(chart_id): str(chart_uid) for chart_id, chart_uid in rows if chart_uid}
    finally:
        conn.close()


def get_chart_display_name_map(chart_ids: Iterable[int] | None = None) -> dict[int, str]:
    """Return human-readable chart labels keyed by local integer chart id."""
    conn = _get_conn()
    try:
        with conn:
            _ensure_chart_uids(conn)
        if chart_ids is None:
            rows = conn.execute("SELECT id, name, alias FROM charts").fetchall()
        else:
            normalized_ids = sorted({int(chart_id) for chart_id in chart_ids})
            if not normalized_ids:
                return {}
            placeholders = ", ".join("?" for _ in normalized_ids)
            rows = conn.execute(
                f"SELECT id, name, alias FROM charts WHERE id IN ({placeholders})",
                tuple(normalized_ids),
            ).fetchall()
        labels: dict[int, str] = {}
        for chart_id, name, alias in rows:
            label = str(name or alias or "").strip()
            labels[int(chart_id)] = label or f"Chart #{int(chart_id)}"
        return labels
    finally:
        conn.close()


def get_chart_uid(chart_id: int | None) -> str | None:
    if chart_id is None:
        return None
    return get_chart_uid_map([int(chart_id)]).get(int(chart_id))



def get_chart_profile_pic(chart_uid: str | None) -> str:
    """Return the persisted Photo Gallery profile picture id for a chart UID."""
    normalized_uid = _normalize_chart_uid(chart_uid)
    if normalized_uid is None:
        return ""
    conn = _get_conn()
    try:
        with conn:
            _ensure_chart_uids(conn)
        if "profile_pic" not in _table_columns(conn, "charts"):
            return ""
        row = conn.execute(
            "SELECT profile_pic FROM charts WHERE chart_uid = ?",
            (normalized_uid,),
        ).fetchone()
        return str(row[0] or "").strip() if row is not None else ""
    finally:
        conn.close()


def set_chart_profile_pic(chart_uid: str | None, profile_pic: str | int | None) -> None:
    """Persist the Photo Gallery profile picture id for a chart UID."""
    normalized_uid = _normalize_chart_uid(chart_uid)
    if normalized_uid is None:
        return
    conn = _get_conn()
    try:
        with conn:
            _ensure_chart_uids(conn)
            conn.execute(
                "UPDATE charts SET profile_pic = ? WHERE chart_uid = ?",
                (str(profile_pic or "").strip(), normalized_uid),
            )
    finally:
        conn.close()

def get_chart_id_by_uid(chart_uid: str | None) -> int | None:
    """Return the local integer row id for a stable chart UID.

    This is intended as a compatibility bridge while app-facing code migrates to
    UID-first chart references.
    """
    normalized_uid = _normalize_chart_uid(chart_uid)
    if normalized_uid is None:
        return None
    conn = _get_conn()
    try:
        with conn:
            _ensure_chart_uids(conn)
        row = conn.execute(
            "SELECT id FROM charts WHERE chart_uid = ?",
            (normalized_uid,),
        ).fetchone()
        if row is None:
            return None
        return int(row[0])
    finally:
        conn.close()


def get_chart_ids_by_uid(chart_uids: Iterable[str | None]) -> dict[str, int]:
    """Return local integer row ids keyed by normalized stable chart UID.

    UID lookups may be driven by large batch operations, so chunk the IN-query
    parameters below SQLite's common bind-variable cap instead of issuing one
    unbounded ``WHERE chart_uid IN (...)`` statement.
    """
    normalized_uids = list(
        dict.fromkeys(
            normalized_uid
            for raw_uid in chart_uids
            if (normalized_uid := _normalize_chart_uid(raw_uid)) is not None
        )
    )
    if not normalized_uids:
        return {}

    sqlite_variable_limit = 900
    resolved: dict[str, int] = {}
    conn = _get_conn()
    try:
        with conn:
            _ensure_chart_uids(conn)
        for start in range(0, len(normalized_uids), sqlite_variable_limit):
            batch_uids = normalized_uids[start:start + sqlite_variable_limit]
            placeholders = ", ".join("?" for _ in batch_uids)
            rows = conn.execute(
                f"SELECT chart_uid, id FROM charts WHERE chart_uid IN ({placeholders})",
                tuple(batch_uids),
            ).fetchall()
            resolved.update(
                {str(chart_uid): int(chart_id) for chart_uid, chart_id in rows if chart_uid}
            )
        return resolved
    finally:
        conn.close()


def find_chart_uid_by_name(name: str | None, *, exclude_chart_id: int | None = None) -> str | None:
    """Resolve a user-entered chart name, alias, or UID to a stable chart UID."""
    query = str(name or "").strip()
    if not query:
        return None
    normalized_query_uid = _normalize_chart_uid(query)
    conn = _get_conn()
    try:
        with conn:
            _ensure_chart_uids(conn)
        if normalized_query_uid is not None:
            row = conn.execute(
                """
                SELECT chart_uid
                FROM charts
                WHERE chart_uid = ?
                  AND (? IS NULL OR id != ?)
                ORDER BY id ASC
                LIMIT 1
                """,
                (normalized_query_uid, exclude_chart_id, exclude_chart_id),
            ).fetchone()
            if row and row[0]:
                return str(row[0])

        rows = conn.execute(
            """
            SELECT id, chart_uid, name, alias
            FROM charts
            WHERE chart_uid IS NOT NULL
              AND chart_uid != ''
              AND (? IS NULL OR id != ?)
            ORDER BY id ASC
            """,
            (exclude_chart_id, exclude_chart_id),
        ).fetchall()
        query_key = query.casefold()
        for _chart_id, chart_uid, chart_name, alias in rows:
            if str(chart_name or "").strip().casefold() == query_key:
                return str(chart_uid)
            if str(alias or "").strip().casefold() == query_key:
                return str(chart_uid)
        return None
    finally:
        conn.close()


def get_chart_display_name_by_uid(chart_uid: str | None) -> str:
    """Return a chart display label for a stable chart UID."""
    normalized_uid = _normalize_chart_uid(chart_uid)
    if normalized_uid is None:
        return ""
    conn = _get_conn()
    try:
        with conn:
            _ensure_chart_uids(conn)
        row = conn.execute(
            """
            SELECT id, name, alias
            FROM charts
            WHERE chart_uid = ?
            LIMIT 1
            """,
            (normalized_uid,),
        ).fetchone()
        if not row:
            return normalized_uid
        chart_id, name, alias = row
        label = str(name or alias or "").strip()
        return label or f"Chart #{int(chart_id)}"
    finally:
        conn.close()


def get_alternate_chart_uid(chart_id: int | None) -> str:
    """Return the normal chart UID linked from a hypothetical chart."""
    if chart_id is None:
        return ""
    conn = _get_conn()
    try:
        row = conn.execute(
            "SELECT alternate_chart_uid FROM charts WHERE id = ?",
            (int(chart_id),),
        ).fetchone()
        return str(row[0] or "") if row else ""
    finally:
        conn.close()


def set_alternate_chart_uid(chart_id: int, alternate_chart_uid: str | None) -> None:
    """Link a hypothetical chart to another chart UID without changing either UID."""
    normalized_uid = _normalize_chart_uid(alternate_chart_uid)
    conn = _get_conn()
    try:
        with conn:
            _ensure_chart_uids(conn)
            row = conn.execute(
                "SELECT chart_uid, COALESCE(chart_type, source) FROM charts WHERE id = ?",
                (int(chart_id),),
            ).fetchone()
            if not row:
                raise ValueError(f"No chart with id {chart_id}")
            own_uid, chart_type = row
            if normalize_chart_type(chart_type) != SOURCE_HYPOTHETICAL:
                normalized_uid = None
            if normalized_uid and normalized_uid == _normalize_chart_uid(own_uid):
                normalized_uid = None
            conn.execute(
                "UPDATE charts SET alternate_chart_uid = ? WHERE id = ?",
                (normalized_uid or "", int(chart_id)),
            )
    finally:
        conn.close()


def upsert_chart_trait_likelihoods(
    chart_uid: str,
    rows: Iterable[Mapping[str, Any]],
    *,
    chart_signature: str,
    expected_astro_revision: int | None = None,
) -> bool:
    """Persist chart-local scores, optionally guarding/checkpointing astro inputs."""
    normalized_uid = _normalize_chart_uid(chart_uid)
    if normalized_uid is None:
        raise ValueError(f"Invalid chart UID {chart_uid!r}")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    prepared: list[tuple[Any, ...]] = []
    for row in rows:
        trait_name = str(row.get("trait_name", "")).strip()
        if not trait_name:
            continue
        prepared.append(
            (
                normalized_uid,
                str(row.get("trait_uid", "") or ""),
                trait_name,
                float(row.get("likelihood", 0.0)),
                str(row.get("trait_signature", "")),
                str(chart_signature),
                now,
                expected_astro_revision,
            )
        )
    conn = _get_conn()
    try:
        with conn:
            if expected_astro_revision is not None:
                conn.execute("BEGIN IMMEDIATE")
            _create_chart_trait_metadata_table(conn)
            if expected_astro_revision is not None and not _chart_astro_revision_matches(conn, normalized_uid, expected_astro_revision):
                return False
            if prepared:
                for _chart_uid, trait_uid, trait_name, *_rest in prepared:
                    if str(trait_uid or "").strip():
                        conn.execute(
                            "DELETE FROM chart_trait_likelihoods WHERE chart_uid = ? AND trait_uid = ?",
                            (normalized_uid, str(trait_uid)),
                        )
                    else:
                        conn.execute(
                            """
                            DELETE FROM chart_trait_likelihoods
                            WHERE chart_uid = ? AND COALESCE(trait_uid, '') = '' AND trait_name = ?
                            """,
                            (normalized_uid, str(trait_name)),
                        )
                conn.executemany(
                    """
                    INSERT INTO chart_trait_likelihoods (
                        chart_uid, trait_uid, trait_name, likelihood,
                        trait_signature, chart_signature, updated_at, astro_revision
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(chart_uid, trait_uid, trait_name) DO UPDATE SET
                        likelihood = excluded.likelihood,
                        trait_signature = excluded.trait_signature,
                        chart_signature = excluded.chart_signature,
                        updated_at = excluded.updated_at,
                        astro_revision = excluded.astro_revision
                    """,
                    prepared,
                )
        return True
    finally:
        conn.close()


def get_chart_trait_likelihoods(chart_uid: str) -> list[dict[str, Any]]:
    """Return chart-local trait likelihood rows for a chart UID."""
    normalized_uid = _normalize_chart_uid(chart_uid)
    if normalized_uid is None:
        return []
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    try:
        _create_chart_trait_metadata_table(conn)
        rows = conn.execute(
            """
            SELECT trait_uid, trait_name, likelihood, trait_signature, chart_signature, updated_at
            FROM chart_trait_likelihoods
            WHERE chart_uid = ?
            ORDER BY trait_name COLLATE NOCASE
            """,
            (normalized_uid,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def upsert_trait_baseline_snapshot(
    *,
    norm_signature: str,
    trait_signature: str,
    rows: Iterable[Mapping[str, Any]],
    chart_count: int = 0,
    norm_state: Mapping[str, Any] | None = None,
) -> None:
    """Persist DB baseline averages independently from per-chart likelihoods."""
    normalized_norm_signature = str(norm_signature or "").strip()
    normalized_trait_signature = str(trait_signature or "").strip()
    if not normalized_norm_signature or not normalized_trait_signature:
        return
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        norm_state_text = json.dumps(norm_state or {}, sort_keys=True, default=str, separators=(",", ":"))
    except TypeError:
        norm_state_text = repr(norm_state or {})
    prepared: list[tuple[Any, ...]] = []
    for row in rows:
        trait_name = str(row.get("trait_name", "")).strip()
        if not trait_name:
            continue
        prepared.append(
            (
                normalized_norm_signature,
                normalized_trait_signature,
                str(row.get("trait_uid", "") or ""),
                trait_name,
                float(row.get("db_average", 0.0)),
                int(chart_count or 0),
                norm_state_text,
                now,
            )
        )
    if not prepared:
        return
    conn = _get_conn()
    try:
        with conn:
            _create_chart_trait_metadata_table(conn)
            conn.executemany(
                """
                INSERT INTO trait_baseline_snapshots (
                    norm_signature, trait_signature, trait_uid, trait_name,
                    db_average, chart_count, norm_state, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(norm_signature, trait_uid, trait_name) DO UPDATE SET
                    trait_signature = excluded.trait_signature,
                    db_average = excluded.db_average,
                    chart_count = excluded.chart_count,
                    norm_state = excluded.norm_state,
                    updated_at = excluded.updated_at
                """,
                prepared,
            )
    finally:
        conn.close()


def get_trait_baseline_snapshot(*, norm_signature: str, trait_signature: str) -> list[dict[str, Any]]:
    """Return DB baseline snapshot rows for a norm and active trait-set signature."""
    normalized_norm_signature = str(norm_signature or "").strip()
    normalized_trait_signature = str(trait_signature or "").strip()
    if not normalized_norm_signature or not normalized_trait_signature:
        return []
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    try:
        _create_chart_trait_metadata_table(conn)
        rows = conn.execute(
            """
            SELECT trait_uid, trait_name, db_average, chart_count, norm_state, updated_at
            FROM trait_baseline_snapshots
            WHERE norm_signature = ? AND trait_signature = ?
            ORDER BY trait_name COLLATE NOCASE
            """,
            (normalized_norm_signature, normalized_trait_signature),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def upsert_chart_trait_metadata(
    chart_uid: str,
    rows: Iterable[Mapping[str, Any]],
    *,
    trait_signature: str,
    norm_signature: str,
    chart_signature: str = "",
    expected_astro_revision: int | None = None,
) -> bool:
    """Persist derived rows, optionally guarding/checkpointing astro inputs."""
    normalized_uid = _normalize_chart_uid(chart_uid)
    if normalized_uid is None:
        raise ValueError(f"Invalid chart UID {chart_uid!r}")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    prepared: list[tuple[Any, ...]] = []
    for row in rows:
        trait_name = str(row.get("trait_name", "")).strip()
        if not trait_name:
            continue
        direction = str(row.get("direction", "neutral") or "neutral")
        if direction not in {"above", "below", "neutral"}:
            direction = "neutral"
        prepared.append(
            (
                normalized_uid,
                str(row.get("trait_uid", "") or ""),
                trait_name,
                direction,
                float(row.get("likelihood", 0.0)),
                float(row.get("db_average", 0.0)),
                float(row.get("deviation", 0.0)),
                str(row.get("trait_signature", trait_signature)),
                str(row.get("norm_signature", norm_signature)),
                str(chart_signature),
                now,
                expected_astro_revision,
            )
        )
    conn = _get_conn()
    try:
        with conn:
            if expected_astro_revision is not None:
                conn.execute("BEGIN IMMEDIATE")
            _create_chart_trait_metadata_table(conn)
            if expected_astro_revision is not None and not _chart_astro_revision_matches(conn, normalized_uid, expected_astro_revision):
                return False
            if prepared:
                for _uid, trait_uid, trait_name, *_rest in prepared:
                    if trait_uid:
                        conn.execute("DELETE FROM chart_trait_metadata WHERE chart_uid = ? AND trait_uid = ?", (normalized_uid, trait_uid))
                    else:
                        conn.execute("DELETE FROM chart_trait_metadata WHERE chart_uid = ? AND trait_uid = '' AND trait_name = ?", (normalized_uid, trait_name))
                conn.executemany(
                    """
                    INSERT INTO chart_trait_metadata (
                        chart_uid, trait_uid, trait_name, direction, likelihood, db_average,
                        deviation, trait_signature, norm_signature, chart_signature, updated_at, astro_revision
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(chart_uid, trait_name) DO UPDATE SET
                        trait_uid = excluded.trait_uid,
                        direction = excluded.direction,
                        likelihood = excluded.likelihood,
                        db_average = excluded.db_average,
                        deviation = excluded.deviation,
                        trait_signature = excluded.trait_signature,
                        norm_signature = excluded.norm_signature,
                        chart_signature = excluded.chart_signature,
                        updated_at = excluded.updated_at,
                        astro_revision = excluded.astro_revision
                    """,
                    prepared,
                )
        return True
    finally:
        conn.close()


def get_chart_trait_metadata(chart_uid: str) -> list[dict[str, Any]]:
    """Return persisted derived trait metadata rows for a chart UID."""
    normalized_uid = _normalize_chart_uid(chart_uid)
    if normalized_uid is None:
        return []
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    try:
        _create_chart_trait_metadata_table(conn)
        rows = conn.execute(
            """
            SELECT trait_uid, trait_name, direction, likelihood, db_average, deviation,
                   trait_signature, norm_signature, chart_signature, updated_at
            FROM chart_trait_metadata
            WHERE chart_uid = ?
            ORDER BY trait_name COLLATE NOCASE
            """,
            (normalized_uid,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def import_trait_likelihood_rows(rows: Iterable[Mapping[str, Any]]) -> frozenset[tuple[str, str]]:
    """Migrate without overwriting scores; return inserted chart/Trait UID pairs."""
    conn = _get_conn()
    inserted: set[tuple[str, str]] = set()
    try:
        with conn:
            _create_chart_trait_metadata_table(conn)
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            for row in rows:
                uid = _normalize_chart_uid(row.get("chart_uid"))
                if uid is None:
                    continue
                cursor = conn.execute("""INSERT INTO chart_trait_likelihoods(chart_uid, trait_uid, trait_name, likelihood, trait_signature, chart_signature, updated_at)
                    SELECT ?, ?, ?, ?, ?, ?, ? WHERE EXISTS(SELECT 1 FROM charts WHERE chart_uid = ?)
                    AND NOT EXISTS(SELECT 1 FROM chart_trait_likelihoods WHERE chart_uid = ? AND (trait_uid = ? OR trait_name = ?))""",
                    (uid, row["trait_uid"], row["trait_name"], row["likelihood"], row["trait_signature"], row.get("chart_signature", "legacy"), now, uid, uid, row["trait_uid"], row["trait_name"]))
                if cursor.rowcount > 0:
                    inserted.add((uid, str(row["trait_uid"])))
        return frozenset(inserted)
    finally:
        conn.close()


def trait_validation_population_rows() -> list[dict]:
    """Lightweight UID/tag/collection projection; no chart hydration."""
    conn = _get_conn()
    try:
        rows = conn.execute(
            """SELECT chart_uid, tags, source, COALESCE(chart_type, source),
                      relationship_types FROM charts
               WHERE COALESCE(is_placeholder, 0) = 0 AND chart_uid != ''"""
        )
        return [
            {"chart_uid": str(uid).strip().upper(), "tags": parse_tags(tags),
             "source": source, "chart_type": chart_type,
             "relationship_types": parse_relationship_types(relationships)}
            for uid, tags, source, chart_type, relationships in rows
        ]
    finally:
        conn.close()


def prediction_chart_uids() -> tuple[str, ...]:
    """Eligible UID roster, without hydrating charts or their calculations."""
    conn = _get_conn()
    try:
        return tuple(str(row[0]) for row in conn.execute("SELECT chart_uid FROM charts WHERE COALESCE(is_placeholder, 0) = 0 AND chart_uid != ''"))
    finally:
        conn.close()


def prediction_chart_labels(chart_uids: Iterable[str]) -> dict[str, str]:
    """Batch-load labels only, for numerical ranking presentation."""
    uids = tuple(dict.fromkeys(uid for raw in chart_uids if (uid := _normalize_chart_uid(raw))))
    result = {}
    conn = _get_conn()
    try:
        for start in range(0, len(uids), 400):
            chunk = uids[start:start + 400]
            rows = conn.execute(f"SELECT chart_uid, name FROM charts WHERE chart_uid IN ({','.join('?' for _ in chunk)}) AND COALESCE(is_placeholder, 0) = 0", chunk)
            result.update({str(uid): str(name or uid) for uid, name in rows})
    finally:
        conn.close()
    return result


def get_trait_prediction_rows_by_uids(chart_uids: Iterable[str], trait_uids: Iterable[str] | None = None, *, trait_names: Iterable[str] = ()) -> dict[str, list[dict[str, Any]]]:
    """Batch-read score and presentation caches; never load/recalculate charts."""
    uids = tuple(dict.fromkeys(uid for raw in chart_uids if (uid := _normalize_chart_uid(raw))))
    selected_traits = tuple(dict.fromkeys(str(uid).strip() for uid in (trait_uids or ()) if str(uid).strip()))
    selected_names = tuple(dict.fromkeys(str(name) for name in trait_names))
    result = {uid: [] for uid in uids}
    if not uids:
        return result
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    try:
        _create_chart_trait_metadata_table(conn)
        for start in range(0, len(uids), 400):
            chunk = uids[start:start + 400]
            scope = ','.join('?' for _ in chunk)
            # Prefer raw scores; metadata is a migration fallback for older caches.
            for table in ("chart_trait_likelihoods", "chart_trait_metadata"):
                conditions = []
                params = list(chunk)
                if selected_traits:
                    conditions.append(f"p.trait_uid IN ({','.join('?' for _ in selected_traits)})")
                    params.extend(selected_traits)
                if selected_names:
                    conditions.append(f"(COALESCE(p.trait_uid, '') = '' AND p.trait_name IN ({','.join('?' for _ in selected_names)}))")
                    params.extend(selected_names)
                predicate = " AND (" + " OR ".join(conditions) + ")" if conditions else ""
                query = f"""WITH revisions AS (
                    SELECT c.chart_uid, COALESCE(MAX(log.sequence), 0) AS current_astro_revision,
                        COALESCE(MAX(CASE WHEN log.change_type = 'astro_data_edited'
                            THEN log.sequence ELSE 0 END), 0) AS latest_astro_edit_revision
                    FROM charts c LEFT JOIN chart_change_log log
                        ON log.chart_uid = c.chart_uid AND log.astro_data_changed = 1
                    WHERE c.chart_uid IN ({scope}) GROUP BY c.chart_uid
                )
                SELECT p.chart_uid, p.trait_uid, p.trait_name, p.likelihood,
                    p.trait_signature, p.chart_signature, p.updated_at,
                    p.astro_revision AS cached_astro_revision,
                    revisions.current_astro_revision, revisions.latest_astro_edit_revision,
                    CASE WHEN COALESCE(c.birthtime_unknown, 0) = 0 OR
                        (COALESCE(c.retcon_time_used, 0) = 1 AND c.retcon_hour BETWEEN 0 AND 23
                            AND c.retcon_minute BETWEEN 0 AND 59) THEN 1 ELSE 0 END AS uses_houses
                FROM revisions JOIN {table} p ON p.chart_uid = revisions.chart_uid
                    JOIN charts c ON c.chart_uid = p.chart_uid WHERE 1 = 1{predicate}"""
                rows = conn.execute(query, params).fetchall()
                for row in rows:
                    value = dict(row)
                    if selected_traits and value["trait_uid"] and value["trait_uid"] not in selected_traits:
                        continue
                    value["cache_source"] = table
                    result[value.pop("chart_uid")].append(value)
        return result
    finally:
        conn.close()


def purge_chart_trait_metadata_for_trait(*, trait_uid: str = "", trait_name: str = "") -> int:
    """Delete persisted derived trait metadata for a removed trait across all charts."""
    normalized_uid = str(trait_uid or "").strip()
    normalized_name = str(trait_name or "").strip()
    if not normalized_uid and not normalized_name:
        return 0
    clauses: list[str] = []
    params: list[Any] = []
    if normalized_uid:
        clauses.append("trait_uid = ?")
        params.append(normalized_uid)
    if normalized_name:
        clauses.append("(trait_uid = '' AND trait_name = ?)")
        params.append(normalized_name)
    conn = _get_conn()
    try:
        with conn:
            _create_chart_trait_metadata_table(conn)
            cursor = conn.execute(
                f"DELETE FROM chart_trait_metadata WHERE {' OR '.join(clauses)}",
                tuple(params),
            )
            count = int(cursor.rowcount or 0)
            conn.execute(f"DELETE FROM chart_trait_likelihoods WHERE {' OR '.join(clauses)}", tuple(params))
            return count
    finally:
        conn.close()


def get_alternate_chart_uid_groups() -> dict[str, list[str]]:
    """Return linked UID groups keyed by a normal chart UID."""
    conn = _get_conn()
    try:
        with conn:
            _ensure_chart_uids(conn)
        rows = conn.execute(
            """
            SELECT chart_uid, alternate_chart_uid
            FROM charts
            WHERE chart_uid IS NOT NULL
              AND chart_uid != ''
              AND alternate_chart_uid IS NOT NULL
              AND alternate_chart_uid != ''
              AND COALESCE(chart_type, source) = ?
            ORDER BY id ASC
            """,
            (SOURCE_HYPOTHETICAL,),
        ).fetchall()
        groups: dict[str, list[str]] = {}
        for chart_uid, alternate_uid in rows:
            base_uid = _normalize_chart_uid(alternate_uid)
            hypo_uid = _normalize_chart_uid(chart_uid)
            if not base_uid or not hypo_uid:
                continue
            group = groups.setdefault(base_uid, [base_uid])
            if hypo_uid not in group:
                group.append(hypo_uid)
        return groups
    finally:
        conn.close()



def _new_chart_shell(
    *,
    name: str,
    dt: datetime,
    lat: float,
    lon: float,
    alias: str | None,
    from_whence: str | None,
) -> Chart:
    """Create a Chart instance without ephemeris recomputation for valid DB caches."""
    chart = Chart.__new__(Chart)
    chart.birth_place = None
    chart.sentiments = []
    chart.relationship_types = []
    chart.tags = []
    chart.reminds_me_of = ""
    chart.comments = ""
    chart.emoji_portrait = ""
    chart.enneagram_type = ["0", "0"]
    chart.tritype = [0, 0, 0]
    chart.mbti = ["?", "?", "?", "?"]
    chart.quotes = []
    chart.rectification_notes = ""
    chart.biography = ""
    chart.chart_data_source = ""
    chart.positive_sentiment_intensity = 1
    chart.negative_sentiment_intensity = 1
    chart.familiarity = 1
    chart.alignment_score = None
    chart.cultural_contribution_score = None
    chart.sexiness_score = 0
    chart.matched_expectations = 0
    chart.familiarity_factors = []
    chart.dominant_sign_weights = {}
    chart.dominant_planet_weights = {}
    chart.dominant_nakshatra_weights = {}
    chart.dominant_element_weights = {}
    chart.dominant_mode = None
    chart.traits = []
    chart.traits_above_average = []
    chart.traits_below_average = []
    chart.trait_likelihoods = {}
    chart.predicted_traits_above_avg = set()
    chart.predicted_traits_below_avg = set()
    chart.predicted_trait_deviations = {}
    chart.human_design_gates = []
    chart.human_design_lines = []
    chart.human_design_channels = []
    chart.human_design_defined_centers = []
    chart.bazi_year_pillar = ""
    chart.bazi_month_pillar = ""
    chart.bazi_day_pillar = ""
    chart.bazi_hour_pillar = ""
    chart.bazi_year_element = ""
    chart.bazi_month_element = ""
    chart.bazi_day_element = ""
    chart.bazi_hour_element = ""
    chart.age_when_first_met = 0
    chart.year_first_encountered = None
    chart.current_relationship = True
    chart.last_encounter = None
    chart.data_rating = "blank"
    chart.chart_type = "personal"
    chart.name = name
    chart.alias = alias
    chart.from_whence = from_whence
    chart.gender = None
    chart.lat = lat
    chart.lon = lon
    chart.birthtime_unknown = False
    chart.signs_unknown = False
    chart.unknown_signs = []
    chart.dt_local = dt
    chart.retcon_time_used = False
    chart.retcon_hour = None
    chart.retcon_minute = None
    chart.rectification_range_used = False
    chart.rectification_range_start_minute = None
    chart.rectification_range_end_minute = None
    chart.use_birth_time_data = True
    chart.is_deceased = False
    chart.death_month = None
    chart.death_day = None
    chart.death_year = None
    chart.deathtime_unknown = False
    chart.death_hour = None
    chart.death_minute = None
    chart.death_place = ""
    chart._explicit_tz = dt.tzinfo
    chart.used_utc_fallback = False
    chart.dt = dt
    chart.positions = {}
    chart.retrogrades = {}
    chart.housesPo = []
    chart.houses = []
    chart.aspects = []
    chart.modal_distribution = {}
    return chart

def _chart_row_projection(columns: set[str]) -> str:
    familiarity_factors_projection = (
        "familiarity_factors"
        if "familiarity_factors" in columns
        else "NULL AS familiarity_factors"
    )
    enneagram_type_weights_projection = (
        "enneagram_type_weights"
        if "enneagram_type_weights" in columns
        else "NULL AS enneagram_type_weights"
    )
    body_dynamics_roles_projection = (
        "body_dynamics_roles"
        if "body_dynamics_roles" in columns
        else "NULL AS body_dynamics_roles"
    )
    derived_birth_data_signature_projection = (
        "derived_birth_data_signature"
        if "derived_birth_data_signature" in columns
        else "NULL AS derived_birth_data_signature"
    )
    derived_positions_projection = (
        "derived_positions" if "derived_positions" in columns else "NULL AS derived_positions"
    )
    derived_retrogrades_projection = (
        "derived_retrogrades" if "derived_retrogrades" in columns else "NULL AS derived_retrogrades"
    )
    derived_houses_projection = (
        "derived_houses" if "derived_houses" in columns else "NULL AS derived_houses"
    )
    derived_houses_po_projection = (
        "derived_houses_po" if "derived_houses_po" in columns else "NULL AS derived_houses_po"
    )
    derived_aspects_projection = (
        "derived_aspects" if "derived_aspects" in columns else "NULL AS derived_aspects"
    )
    emoji_portrait_projection = "emoji_portrait" if "emoji_portrait" in columns else "NULL AS emoji_portrait"
    enneagram_type_projection = "enneagram_type" if "enneagram_type" in columns else "'[\"0\", \"0\"]' AS enneagram_type"
    tritype_projection = "tritype" if "tritype" in columns else "'[0, 0, 0]' AS tritype"
    mbti_projection = "mbti" if "mbti" in columns else "'[\"?\", \"?\", \"?\", \"?\"]' AS mbti"
    quotes_projection = "quotes" if "quotes" in columns else "NULL AS quotes"
    profile_pic_projection = "profile_pic" if "profile_pic" in columns else "NULL AS profile_pic"
    auto_generated_projection = ("auto_generated" if "auto_generated" in columns else "0 AS auto_generated")
    human_design_profile_projection = (
        "human_design_profile"
        if "human_design_profile" in columns
        else "NULL AS human_design_profile"
    )
    current_relationship_projection = (
        "current_relationship"
        if "current_relationship" in columns
        else "1 AS current_relationship"
    )
    last_encounter_projection = (
        "last_encounter" if "last_encounter" in columns else "NULL AS last_encounter"
    )
    return f"""
        chart_uid, name, alias, from_whence, gender, birth_place, datetime_iso, tz_name, lat, lon,
               used_utc_fallback, sentiments, relationship_types,
               tags, reminds_me_of, comments, {emoji_portrait_projection}, {enneagram_type_projection}, {tritype_projection}, {mbti_projection}, {quotes_projection}, rectification_notes, biography, chart_data_source, alternate_chart_uid,
               positive_sentiment_intensity, negative_sentiment_intensity,
               familiarity, alignment_score, {"cultural_contribution_score" if "cultural_contribution_score" in columns else "NULL AS cultural_contribution_score"}, sexiness_score, {"weirdness_score" if "weirdness_score" in columns else "NULL AS weirdness_score"}, matched_expectations, {familiarity_factors_projection}, age_when_first_met, year_first_encountered, {current_relationship_projection}, {last_encounter_projection}, data_rating, birthtime_unknown, signs_unknown, unknown_signs,
               retcon_time_used, retcon_hour, retcon_minute,
               rectification_range_used, rectification_range_start_minute, rectification_range_end_minute,
               {derived_birth_data_signature_projection}, {derived_positions_projection}, {derived_retrogrades_projection},
               {derived_houses_projection}, {derived_houses_po_projection}, {derived_aspects_projection},
               dominant_sign_weights, dominant_planet_weights, dominant_nakshatra_weights, dominant_element_weights, {enneagram_type_weights_projection}, dominant_enneagram_type, top_three_enneagram_types, dominant_mode, modal_distribution, {body_dynamics_roles_projection},
               human_design_gates, human_design_lines, human_design_channels,
               human_design_type, human_design_authority, {human_design_profile_projection},
               bazi_year_pillar, bazi_month_pillar, bazi_day_pillar, bazi_hour_pillar,
               bazi_year_element, bazi_month_element, bazi_day_element, bazi_hour_element,
               COALESCE(chart_type, source),
               is_placeholder, is_deceased, birth_month, birth_day, birth_year,
               death_month, death_day, death_year, deathtime_unknown, death_hour, death_minute, death_place,
               {profile_pic_projection}, {auto_generated_projection}
    """

def _chart_from_row(chart_id: int, row):
    row_values = row
    if hasattr(row, "keys") and len(row) > 0 and list(row.keys())[0] == "id":
        row_values = tuple(row)[1:]
    (
        chart_uid,
        name,
        alias,
        from_whence,
        gender,
        birth_place,
        datetime_iso,
        tz_name,
        lat,
        lon,
        used_utc_fallback,
        sentiments,
        relationship_types,
        tags,
        reminds_me_of,
        comments,
        emoji_portrait,
        enneagram_type,
        tritype,
        mbti,
        quotes,
        rectification_notes,
        biography,
        chart_data_source,
        alternate_chart_uid,
        positive_sentiment_intensity,
        negative_sentiment_intensity,
        familiarity,
        alignment_score,
        cultural_contribution_score,
        sexiness_score,
        weirdness_score,
        matched_expectations,
        familiarity_factors,
        age_when_first_met,
        year_first_encountered,
        current_relationship,
        last_encounter,
        data_rating,
        birthtime_unknown,
        signs_unknown,
        unknown_signs,
        retcon_time_used,
        retcon_hour,
        retcon_minute,
        rectification_range_used,
        rectification_range_start_minute,
        rectification_range_end_minute,
        derived_birth_data_signature,
        derived_positions,
        derived_retrogrades,
        derived_houses,
        derived_houses_po,
        derived_aspects,
        dominant_sign_weights,
        dominant_planet_weights,
        dominant_nakshatra_weights,
        dominant_element_weights,
        enneagram_type_weights,
        dominant_enneagram_type,
        top_three_enneagram_types,
        dominant_mode,
        modal_distribution,
        body_dynamics_roles,
        human_design_gates,
        human_design_lines,
        human_design_channels,
        human_design_type,
        human_design_authority,
        human_design_profile,
        bazi_year_pillar,
        bazi_month_pillar,
        bazi_day_pillar,
        bazi_hour_pillar,
        bazi_year_element,
        bazi_month_element,
        bazi_day_element,
        bazi_hour_element,
        chart_type,
        is_placeholder,
        is_deceased,
        birth_month,
        birth_day,
        birth_year,
        death_month,
        death_day,
        death_year,
        deathtime_unknown,
        death_hour,
        death_minute,
        death_place,
        profile_pic,
        auto_generated,
    ) = row_values

    if bool(is_placeholder):
        placeholder = SimpleNamespace()
        placeholder.id = int(chart_id)
        placeholder.chart_uid = str(chart_uid or "")
        placeholder.auto_generated = bool(auto_generated)
        placeholder.name = name
        placeholder.alias = alias
        placeholder.from_whence = from_whence
        placeholder.gender = gender
        placeholder.birth_place = birth_place
        placeholder.dt = datetime.fromisoformat(datetime_iso)
        placeholder.lat = lat
        placeholder.lon = lon
        placeholder.used_utc_fallback = bool(used_utc_fallback)
        placeholder.sentiments = parse_sentiments(sentiments)
        placeholder.relationship_types = parse_relationship_types(relationship_types)
        placeholder.tags = parse_tags(tags)
        placeholder.reminds_me_of = reminds_me_of or ""
        placeholder.comments = comments or ""
        placeholder.emoji_portrait = emoji_portrait or ""
        placeholder.enneagram_type = _normalize_user_enneagram_type(_parse_string_list(enneagram_type))
        placeholder.tritype = _normalize_user_tritype(_parse_int_list(tritype))
        placeholder.mbti = _normalize_user_mbti(_parse_string_list(mbti))
        placeholder.quotes = parse_quotes(quotes)
        placeholder.rectification_notes = rectification_notes or ""
        placeholder.biography = biography or ""
        placeholder.chart_data_source = chart_data_source or ""
        placeholder.alternate_chart_uid = alternate_chart_uid or ""
        placeholder.profile_pic = str(profile_pic or "").strip()
        placeholder.positive_sentiment_intensity = _normalize_optional_sentiment_metric(
            positive_sentiment_intensity
        )
        placeholder.negative_sentiment_intensity = _normalize_optional_sentiment_metric(
            negative_sentiment_intensity
        )
        normalized_familiarity = _normalize_optional_sentiment_metric(familiarity)
        placeholder.familiarity = normalized_familiarity
        placeholder.alignment_score = _normalize_alignment_score(alignment_score)
        placeholder.cultural_contribution_score = _normalize_alignment_score(cultural_contribution_score)
        placeholder.sexiness_score = _normalize_sexiness_score(sexiness_score)
        placeholder.weirdness_score = _normalize_weirdness_score(weirdness_score)
        placeholder.matched_expectations = _normalize_matched_expectations(matched_expectations)
        placeholder.sentiment_confidence = (
            normalized_familiarity if normalized_familiarity is not None else 1
        )
        placeholder.familiarity_factors = parse_familiarity_factors(
            familiarity_factors
        )
        placeholder.age_when_first_met = max(0, int(age_when_first_met or 0))
        placeholder.year_first_encountered = _normalize_year_first_encountered(year_first_encountered)
        placeholder.data_rating = str(data_rating or "blank")
        placeholder.birthtime_unknown = bool(birthtime_unknown)
        placeholder.signs_unknown = bool(signs_unknown)
        placeholder.unknown_signs = _parse_string_list(unknown_signs)
        placeholder.retcon_time_used = bool(retcon_time_used)
        placeholder.retcon_hour = int(retcon_hour) if retcon_hour is not None else None
        placeholder.retcon_minute = int(retcon_minute) if retcon_minute is not None else None
        placeholder.rectification_range_used = bool(rectification_range_used)
        placeholder.rectification_range_start_minute = (
            int(rectification_range_start_minute)
            if rectification_range_start_minute is not None
            else None
        )
        placeholder.rectification_range_end_minute = (
            int(rectification_range_end_minute)
            if rectification_range_end_minute is not None
            else None
        )
        placeholder.use_birth_time_data = chart_uses_houses(placeholder)
        placeholder.dominant_sign_weights = _parse_dominance_weight_map(dominant_sign_weights)
        placeholder.dominant_planet_weights = _parse_dominance_weight_map(dominant_planet_weights)
        placeholder.dominant_nakshatra_weights = _parse_dominance_weight_map(dominant_nakshatra_weights)
        placeholder.dominant_element_weights = _parse_dominance_weight_map(dominant_element_weights)
        placeholder.enneagram_type_weights = _parse_weight_map(enneagram_type_weights)
        placeholder.dominant_enneagram_type = int(dominant_enneagram_type) if dominant_enneagram_type is not None else None
        placeholder.top_three_enneagram_types = _parse_int_list(top_three_enneagram_types)
        placeholder.dominant_mode = str(dominant_mode).strip() if dominant_mode else None
        placeholder.modal_distribution = _parse_dominance_weight_map(modal_distribution)
        placeholder.body_dynamics_roles = _parse_body_dynamics_roles(body_dynamics_roles)
        placeholder._body_dynamics_roles_lilith_mode = _body_dynamics_roles_mode_from_payload(body_dynamics_roles)
        placeholder.human_design_gates = _parse_int_list(human_design_gates)
        placeholder.human_design_lines = _parse_int_list(human_design_lines)
        placeholder.human_design_channels = _parse_string_list(human_design_channels)
        placeholder.human_design_type = str(human_design_type).strip() if human_design_type else ""
        placeholder.human_design_authority = str(human_design_authority).strip() if human_design_authority else ""
        placeholder.human_design_profile = str(human_design_profile).strip() if human_design_profile else ""
        placeholder.bazi_year_pillar = str(bazi_year_pillar).strip() if bazi_year_pillar else ""
        placeholder.bazi_month_pillar = str(bazi_month_pillar).strip() if bazi_month_pillar else ""
        placeholder.bazi_day_pillar = str(bazi_day_pillar).strip() if bazi_day_pillar else ""
        placeholder.bazi_hour_pillar = str(bazi_hour_pillar).strip() if bazi_hour_pillar else ""
        placeholder.bazi_year_element = str(bazi_year_element).strip() if bazi_year_element else ""
        placeholder.bazi_month_element = str(bazi_month_element).strip() if bazi_month_element else ""
        placeholder.bazi_day_element = str(bazi_day_element).strip() if bazi_day_element else ""
        placeholder.bazi_hour_element = str(bazi_hour_element).strip() if bazi_hour_element else ""
        normalized_chart_type = _normalize_chart_type(chart_type)
        placeholder.chart_type = normalized_chart_type
        placeholder.source = normalized_chart_type
        placeholder.is_placeholder = True
        placeholder.is_deceased = bool(is_deceased)
        placeholder.birth_month = birth_month
        placeholder.birth_day = birth_day
        placeholder.birth_year = birth_year
        placeholder.death_month = death_month
        placeholder.death_day = death_day
        placeholder.death_year = death_year
        placeholder.deathtime_unknown = bool(deathtime_unknown)
        placeholder.death_hour = death_hour
        placeholder.death_minute = death_minute
        placeholder.death_place = death_place or ""
        placeholder.positions = {}
        placeholder.retrogrades = {}
        placeholder.houses = []
        placeholder.aspects = []
        if not isinstance(placeholder.modal_distribution, dict):
            placeholder.modal_distribution = {}
        return placeholder

    dt = datetime.fromisoformat(datetime_iso)
    # If tz info is missing but we have a tz_name, attach it:
    if tz_name and dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo(tz_name))

    expected_signature = _chart_birth_data_signature_from_values(
        datetime_iso=dt.isoformat(),
        birth_place=birth_place,
        lat=lat,
        lon=lon,
        birthtime_unknown=bool(birthtime_unknown),
        retcon_time_used=bool(retcon_time_used),
        retcon_hour=int(retcon_hour) if retcon_hour is not None else None,
        retcon_minute=int(retcon_minute) if retcon_minute is not None else None,
        rectification_range_used=bool(rectification_range_used),
        rectification_range_start_minute=(
            int(rectification_range_start_minute)
            if rectification_range_start_minute is not None
            else None
        ),
        rectification_range_end_minute=(
            int(rectification_range_end_minute)
            if rectification_range_end_minute is not None
            else None
        ),
        chart_uses_houses_value=(not bool(birthtime_unknown) or bool(retcon_time_used)),
    )
    derived_payloads = {
        "derived_positions": _parse_derived_payload(derived_positions, dict),
        "derived_retrogrades": _parse_derived_payload(derived_retrogrades, dict),
        "derived_houses": _parse_derived_payload(derived_houses, list),
        "derived_houses_po": _parse_derived_payload(derived_houses_po, list),
        "derived_aspects": _parse_derived_payload(derived_aspects, list),
    }
    invalid_payloads = {
        field: result for field, result in derived_payloads.items() if not result.valid
    }
    for field, result in invalid_payloads.items():
        report_recoverable_error(
            logger,
            "derived_cache_rejected",
            exc=result.error,
            chart_uid=str(chart_uid or ""),
            field=field,
            reason=result.reason,
            action="invalidate_and_recalculate",
        )
    can_hydrate_derived = bool(
        derived_birth_data_signature
        and str(derived_birth_data_signature) == expected_signature
        and derived_positions
        and derived_retrogrades
        and not invalid_payloads
        and CANONICAL_LILITH_BODIES
        <= set((derived_payloads["derived_positions"].value or {}).keys())
        and CANONICAL_LILITH_BODIES
        <= set((derived_payloads["derived_retrogrades"].value or {}).keys())
    )
    if can_hydrate_derived:
        chart = _new_chart_shell(
            name=name,
            dt=dt,
            lat=lat,
            lon=lon,
            alias=alias,
            from_whence=from_whence,
        )
    else:
        chart = Chart(name, dt, lat, lon, tz=None, alias=alias, from_whence=from_whence)
    chart.id = int(chart_id)
    chart.chart_uid = str(chart_uid or "")
    chart.gender = gender
    chart.birth_place = birth_place
    chart.used_utc_fallback = bool(used_utc_fallback)
    chart.sentiments = parse_sentiments(sentiments)
    chart.relationship_types = parse_relationship_types(relationship_types)
    chart.tags = parse_tags(tags)
    chart.reminds_me_of = reminds_me_of or ""
    chart.comments = comments or ""
    chart.emoji_portrait = emoji_portrait or ""
    chart.enneagram_type = _normalize_user_enneagram_type(_parse_string_list(enneagram_type))
    chart.tritype = _normalize_user_tritype(_parse_int_list(tritype))
    chart.mbti = _normalize_user_mbti(_parse_string_list(mbti))
    chart.quotes = parse_quotes(quotes)
    chart.rectification_notes = rectification_notes or ""
    chart.biography = biography or ""
    chart.chart_data_source = chart_data_source or ""
    chart.alternate_chart_uid = alternate_chart_uid or ""
    chart.profile_pic = str(profile_pic or "").strip()
    chart.auto_generated = bool(auto_generated)
    chart.positive_sentiment_intensity = _normalize_optional_sentiment_metric(
        positive_sentiment_intensity
    )
    chart.negative_sentiment_intensity = _normalize_optional_sentiment_metric(
        negative_sentiment_intensity
    )
    chart.familiarity = _normalize_optional_sentiment_metric(familiarity)
    chart.alignment_score = _normalize_alignment_score(alignment_score)
    chart.cultural_contribution_score = _normalize_alignment_score(cultural_contribution_score)
    chart.sexiness_score = _normalize_sexiness_score(sexiness_score)
    chart.weirdness_score = _normalize_weirdness_score(weirdness_score)
    chart.matched_expectations = _normalize_matched_expectations(matched_expectations)
    chart.familiarity_factors = parse_familiarity_factors(
        familiarity_factors
    )
    chart.age_when_first_met = max(0, int(age_when_first_met or 0))
    chart.year_first_encountered = _normalize_year_first_encountered(year_first_encountered)
    chart.current_relationship = bool(current_relationship)
    chart.last_encounter = _normalize_last_encounter(last_encounter)
    chart.data_rating = str(data_rating or "blank")
    chart.birthtime_unknown = bool(birthtime_unknown)
    chart.signs_unknown = bool(signs_unknown)
    chart.unknown_signs = _parse_string_list(unknown_signs)
    chart.retcon_time_used = bool(retcon_time_used)
    chart.retcon_hour = int(retcon_hour) if retcon_hour is not None else None
    chart.retcon_minute = int(retcon_minute) if retcon_minute is not None else None
    chart.rectification_range_used = bool(rectification_range_used)
    chart.rectification_range_start_minute = (
        int(rectification_range_start_minute)
        if rectification_range_start_minute is not None
        else None
    )
    chart.rectification_range_end_minute = (
        int(rectification_range_end_minute)
        if rectification_range_end_minute is not None
        else None
    )
    chart.dominant_sign_weights = _parse_dominance_weight_map(dominant_sign_weights)
    chart.dominant_planet_weights = _parse_dominance_weight_map(dominant_planet_weights)
    chart.dominant_nakshatra_weights = _parse_dominance_weight_map(dominant_nakshatra_weights)
    chart.dominant_element_weights = _parse_dominance_weight_map(dominant_element_weights)
    chart.enneagram_type_weights = _parse_weight_map(enneagram_type_weights)
    chart.dominant_enneagram_type = int(dominant_enneagram_type) if dominant_enneagram_type is not None else None
    chart.top_three_enneagram_types = _parse_int_list(top_three_enneagram_types)
    chart.dominant_mode = str(dominant_mode).strip() if dominant_mode else None
    chart.modal_distribution = _parse_dominance_weight_map(modal_distribution)
    chart.body_dynamics_roles = _parse_body_dynamics_roles(body_dynamics_roles)
    chart._body_dynamics_roles_lilith_mode = _body_dynamics_roles_mode_from_payload(body_dynamics_roles)
    chart.human_design_gates = _parse_int_list(human_design_gates)
    chart.human_design_lines = _parse_int_list(human_design_lines)
    chart.human_design_channels = _parse_string_list(human_design_channels)
    chart.human_design_type = str(human_design_type).strip() if human_design_type else ""
    chart.human_design_authority = str(human_design_authority).strip() if human_design_authority else ""
    chart.human_design_profile = str(human_design_profile).strip() if human_design_profile else ""
    chart.bazi_year_pillar = str(bazi_year_pillar).strip() if bazi_year_pillar else ""
    chart.bazi_month_pillar = str(bazi_month_pillar).strip() if bazi_month_pillar else ""
    chart.bazi_day_pillar = str(bazi_day_pillar).strip() if bazi_day_pillar else ""
    chart.bazi_hour_pillar = str(bazi_hour_pillar).strip() if bazi_hour_pillar else ""
    chart.bazi_year_element = str(bazi_year_element).strip() if bazi_year_element else ""
    chart.bazi_month_element = str(bazi_month_element).strip() if bazi_month_element else ""
    chart.bazi_day_element = str(bazi_day_element).strip() if bazi_day_element else ""
    chart.bazi_hour_element = str(bazi_hour_element).strip() if bazi_hour_element else ""
    normalized_chart_type = _normalize_chart_type(chart_type)
    chart.chart_type = normalized_chart_type
    chart.source = normalized_chart_type
    chart.is_placeholder = bool(is_placeholder)
    chart.is_deceased = bool(is_deceased)
    chart.birth_month = birth_month
    chart.birth_day = birth_day
    chart.birth_year = birth_year
    chart.death_month = death_month
    chart.death_day = death_day
    chart.death_year = death_year
    chart.deathtime_unknown = bool(deathtime_unknown)
    chart.death_hour = death_hour
    chart.death_minute = death_minute
    chart.death_place = death_place or ""
    if can_hydrate_derived:
        chart.positions = derived_payloads["derived_positions"].value
        chart.retrogrades = derived_payloads["derived_retrogrades"].value
        chart.houses = derived_payloads["derived_houses"].value
        chart.housesPo = derived_payloads["derived_houses_po"].value
        chart.aspects = derived_payloads["derived_aspects"].value
        chart.use_birth_time_data = chart_uses_houses(chart)
        if not chart.use_birth_time_data:
            # Keep unknown-time charts accurate: cached payloads may include only
            # sign-safe positions, but never house/angle data when houses are off.
            chart.houses = []
            chart.housesPo = []
    else:
        apply_time_specific_metadata_policy(chart)
        chart.use_birth_time_data = chart_uses_houses(chart)
        _persist_chart_derived_cache(int(chart_id), chart)
    return chart


def update_chart_subjective_list_by_uid(
    chart_uid: str,
    field: str,
    values: Iterable[str],
) -> None:
    """Persist one subjective list without touching derived chart metadata.

    Sentiments and relationship types cannot affect astronomical calculations.
    Keeping this deliberately narrow also prevents a checkbox edit from invoking
    the full-chart update path (HD, BaZi, body dynamics, and derived caches).
    """
    require_nonastral_data_fields(field)
    serializers = {
        "sentiments": _serialize_sentiments,
        "relationship_types": _serialize_relationship_types,
    }
    try:
        serializer = serializers[field]
    except KeyError as exc:
        raise ValueError(f"Unsupported subjective chart field: {field}") from exc

    normalized_uid = str(chart_uid or "").strip().upper()
    if not normalized_uid:
        raise ValueError("A chart UID is required")

    conn = _get_conn()
    try:
        with conn:
            _ensure_chart_uids(conn)
            cursor = conn.execute(
                f"UPDATE charts SET {field} = ? WHERE UPPER(chart_uid) = ?",
                (serializer(list(values)), normalized_uid),
            )
            if cursor.rowcount != 1:
                raise ValueError(f"No chart found for UID {normalized_uid}")
    finally:
        conn.close()


def update_charts_nonastral_fields_by_uid(
    chart_uids: Iterable[str | None],
    values: NonastralPatch,
) -> set[str]:
    """Patch nonastral fields for many charts without loading or recalculating them."""
    patch = dict(values)
    if not patch:
        return set()
    require_nonastral_data_fields(set(patch))
    normalized_uids = sorted(
        {
            normalized_uid
            for chart_uid in chart_uids
            if (normalized_uid := _normalize_chart_uid(chart_uid)) is not None
        }
    )
    if not normalized_uids:
        return set()

    serializers = {
        "sentiments": _serialize_sentiments,
        "relationship_types": _serialize_relationship_types,
        "tags": _serialize_tags,
        "quotes": _serialize_quotes,
        "familiarity_factors": _serialize_familiarity_factors,
        "enneagram_type": _serialize_string_list,
        "tritype": _serialize_int_list,
        "mbti": _serialize_string_list,
    }
    boolean_fields = {"is_placeholder", "is_deceased", "is_current"}
    protected_fields = {"id", "chart_uid", "created_at", "is_current"}

    conn = _get_conn()
    try:
        with conn:
            _ensure_chart_uids(conn)
            persisted_fields = _table_columns(conn, "charts")
            invalid_fields = set(patch) - persisted_fields
            protected_requested = set(patch) & protected_fields
            if invalid_fields or protected_requested:
                rejected = sorted(invalid_fields | protected_requested)
                raise ValueError(
                    "Unsupported nonastral chart patch fields: " + ", ".join(rejected)
                )
            columns = sorted(patch)
            serialized_values = [
                (
                    serializers[field](patch[field])
                    if field in serializers
                    else int(bool(patch[field]))
                    if field in boolean_fields
                    else patch[field]
                )
                for field in columns
            ]
            assignments = ", ".join(f"{field} = ?" for field in columns)
            existing_uids: set[str] = set()
            uid_chunk_size = max(1, 900 - len(serialized_values))
            for start in range(0, len(normalized_uids), uid_chunk_size):
                uid_chunk = normalized_uids[start:start + uid_chunk_size]
                placeholders = ", ".join("?" for _ in uid_chunk)
                existing_uids.update(
                    str(row[0])
                    for row in conn.execute(
                        f"SELECT chart_uid FROM charts WHERE chart_uid IN ({placeholders})",
                        tuple(uid_chunk),
                    ).fetchall()
                )
                conn.execute(
                    f"UPDATE charts SET {assignments} "
                    f"WHERE chart_uid IN ({placeholders})",
                    serialized_values + uid_chunk,
                )
            return existing_uids
    finally:
        conn.close()


def update_charts_nonastral_patches_by_uid(
    patches_by_uid: Mapping[str, NonastralPatch],
) -> set[str]:
    """Apply UID-specific nonastral patches in one transaction."""
    normalized_patches = {
        normalized_uid: dict(patch)
        for raw_uid, patch in patches_by_uid.items()
        if (normalized_uid := _normalize_chart_uid(raw_uid)) is not None and patch
    }
    if not normalized_patches:
        return set()
    for patch in normalized_patches.values():
        require_nonastral_data_fields(set(patch))

    serializers = {
        "sentiments": _serialize_sentiments,
        "relationship_types": _serialize_relationship_types,
        "tags": _serialize_tags,
        "quotes": _serialize_quotes,
        "familiarity_factors": _serialize_familiarity_factors,
        "enneagram_type": _serialize_string_list,
        "tritype": _serialize_int_list,
        "mbti": _serialize_string_list,
    }
    boolean_fields = {"is_placeholder", "is_deceased"}
    protected_fields = {"id", "chart_uid", "created_at", "is_current"}
    changed_uids: set[str] = set()
    conn = _get_conn()
    try:
        with conn:
            _ensure_chart_uids(conn)
            persisted_fields = _table_columns(conn, "charts")
            for chart_uid, patch in normalized_patches.items():
                invalid = (set(patch) - persisted_fields) | (set(patch) & protected_fields)
                if invalid:
                    raise ValueError(
                        "Unsupported nonastral chart patch fields: "
                        + ", ".join(sorted(invalid))
                    )
                columns = sorted(patch)
                assignments = ", ".join(f"{field} = ?" for field in columns)
                serialized_values = [
                    serializers[field](patch[field])
                    if field in serializers
                    else int(bool(patch[field]))
                    if field in boolean_fields
                    else patch[field]
                    for field in columns
                ]
                cursor = conn.execute(
                    f"UPDATE charts SET {assignments} WHERE chart_uid = ?",
                    serialized_values + [chart_uid],
                )
                if cursor.rowcount == 1:
                    changed_uids.add(chart_uid)
        return changed_uids
    finally:
        conn.close()


def update_charts_mortality_by_uid(
    chart_uids: Iterable[str | None],
    is_deceased: bool,
) -> set[str]:
    """Set mortality while preserving the invariant for an unentered death time."""
    normalized_uids = sorted(
        {
            normalized_uid
            for chart_uid in chart_uids
            if (normalized_uid := _normalize_chart_uid(chart_uid)) is not None
        }
    )
    if not normalized_uids:
        return set()

    changed_uids: set[str] = set()
    conn = _get_conn()
    try:
        with conn:
            _ensure_chart_uids(conn)
            for start in range(0, len(normalized_uids), 898):
                uid_chunk = normalized_uids[start : start + 898]
                placeholders = ", ".join("?" for _ in uid_chunk)
                changed_uids.update(
                    str(row[0])
                    for row in conn.execute(
                        f"SELECT chart_uid FROM charts WHERE chart_uid IN ({placeholders})",
                        uid_chunk,
                    ).fetchall()
                )
                conn.execute(
                    "UPDATE charts SET is_deceased = ?, "
                    "deathtime_unknown = CASE "
                    "WHEN ? AND (death_hour IS NULL OR death_minute IS NULL) THEN 1 "
                    "ELSE deathtime_unknown END "
                    f"WHERE chart_uid IN ({placeholders})",
                    [int(is_deceased), int(is_deceased), *uid_chunk],
                )
        return changed_uids
    finally:
        conn.close()


def load_chart_rows_for_ids(chart_ids: Iterable[int]) -> dict[int, sqlite3.Row]:
    """Load raw chart rows for many chart IDs using one database query."""
    unique_ids = list(dict.fromkeys(int(chart_id) for chart_id in chart_ids))
    if not unique_ids:
        return {}
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            _ensure_chart_uids(conn)
        columns = _table_columns(conn, "charts")
        projection = _chart_row_projection(columns)
        placeholders = ", ".join("?" for _ in unique_ids)
        rows = conn.execute(
            f"""
            SELECT id, {projection}
            FROM charts
            WHERE id IN ({placeholders})
            """,
            unique_ids,
        ).fetchall()
        return {int(row["id"]): row for row in rows}
    finally:
        conn.close()


def load_chart_rows_for_uids(chart_uids: Iterable[str | None]) -> dict[str, sqlite3.Row]:
    """Load raw chart rows for many stable chart UIDs using one database query."""
    unique_uids = list(
        dict.fromkeys(
            normalized_uid
            for raw_uid in chart_uids
            if (normalized_uid := _normalize_chart_uid(raw_uid)) is not None
        )
    )
    if not unique_uids:
        return {}
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            _ensure_chart_uids(conn)
        columns = _table_columns(conn, "charts")
        projection = _chart_row_projection(columns)
        placeholders = ", ".join("?" for _ in unique_uids)
        rows = conn.execute(
            f"""
            SELECT id, {projection}
            FROM charts
            WHERE chart_uid IN ({placeholders})
            """,
            unique_uids,
        ).fetchall()
        rows_by_uid = {str(row["chart_uid"]): row for row in rows if row["chart_uid"]}
        return {
            chart_uid: rows_by_uid[chart_uid]
            for chart_uid in unique_uids
            if chart_uid in rows_by_uid
        }
    finally:
        conn.close()


def load_charts(chart_ids: Iterable[int]) -> dict[int, Chart]:
    """Load many charts with a single SELECT and reconstruct them in memory."""
    rows_by_id = load_chart_rows_for_ids(chart_ids)
    return {chart_id: _chart_from_row(chart_id, row) for chart_id, row in rows_by_id.items()}


def load_charts_by_uids(chart_uids: Iterable[str | None]) -> dict[str, Chart]:
    """Load many charts by stable chart UID and reconstruct them in memory."""
    rows_by_uid = load_chart_rows_for_uids(chart_uids)
    return {
        chart_uid: _chart_from_row(int(row["id"]), row)
        for chart_uid, row in rows_by_uid.items()
    }


def load_chart(chart_id: int):
    """
    Load a chart from the DB and reconstruct a Chart instance.

    Raises ValueError if no such chart exists.
    """
    chart_id = int(chart_id)
    charts = load_charts([chart_id])
    chart = charts.get(chart_id)
    if chart is None:
        raise ValueError(f"No chart with id {chart_id}")
    return chart


def load_chart_by_uid(chart_uid: str | None):
    """
    Load a chart from the DB by stable chart UID and reconstruct a Chart instance.

    Raises ValueError if no such chart exists.
    """
    normalized_uid = _normalize_chart_uid(chart_uid)
    if normalized_uid is None:
        raise ValueError(f"No chart with UID {chart_uid!r}")
    charts = load_charts_by_uids([normalized_uid])
    chart = charts.get(normalized_uid)
    if chart is None:
        raise ValueError(f"No chart with UID {normalized_uid}")
    return chart

def load_dominant_sign_weights(
    chart_ids: list[int],
) -> dict[int, dict[str, float]]:
    if not chart_ids:
        return {}
    placeholders = ", ".join("?" for _ in chart_ids)
    conn = _get_conn()
    cur = conn.execute(
        f"""
        SELECT id, dominant_sign_weights
        FROM charts
        WHERE id IN ({placeholders})
        """,
        chart_ids,
    )
    rows = cur.fetchall()
    conn.close()
    return {
        int(row[0]): _parse_dominance_weight_map(row[1])
        for row in rows
    }


def update_chart_dominant_sign_weights(
    chart_id: int,
    dominant_sign_weights: dict[str, float],
) -> None:
    conn = _get_conn()
    with conn:
        conn.execute(
            """
            UPDATE charts
            SET dominant_sign_weights = ?
            WHERE id = ?
            """,
            (
                _serialize_dominance_weight_map(dominant_sign_weights),
                chart_id,
            ),
        )
    conn.close()


def update_chart_weirdness_score_by_uid(chart_uid: str, score: float, *, formula_version: int, norm_signature: str, expected_astro_revision: int | None = None) -> bool:
    row = get_chart_id_by_uid(chart_uid)
    return update_chart_weirdness_score(row, score, formula_version=formula_version, norm_signature=norm_signature, expected_astro_revision=expected_astro_revision) if row is not None else False


def update_chart_weirdness_score(
    chart_id: int,
    weirdness_score: Any,
    *,
    formula_version: int | None = None,
    norm_signature: str | None = None,
    expected_astro_revision: int | None = None,
) -> bool:
    """Persist Weirdness, optionally requiring an unchanged astro revision.

    A guarded write reports acceptance, including an identical current score.
    The comparison and write share a lock so a birth save cannot intervene.
    """
    normalized_score = _normalize_weirdness_score(weirdness_score)
    normalized_formula_version = int(formula_version) if formula_version is not None else None
    normalized_norm_signature = str(norm_signature or "")
    conn = _get_conn()
    try:
        with conn:
            if expected_astro_revision is not None:
                conn.execute("BEGIN IMMEDIATE")
            columns = _table_columns(conn, "charts")
            if "weirdness_score" not in columns:
                conn.execute("ALTER TABLE charts ADD COLUMN weirdness_score REAL")
                _invalidate_table_columns_cache("charts")
                columns = _table_columns(conn, "charts")
            if "weirdness_formula_version" not in columns:
                conn.execute("ALTER TABLE charts ADD COLUMN weirdness_formula_version INTEGER")
                _invalidate_table_columns_cache("charts")
                columns = _table_columns(conn, "charts")
            if "weirdness_norm_signature" not in columns:
                conn.execute("ALTER TABLE charts ADD COLUMN weirdness_norm_signature TEXT")
                _invalidate_table_columns_cache("charts")
            row = conn.execute(
                """
                SELECT weirdness_score, weirdness_formula_version, weirdness_norm_signature,
                       is_placeholder, (SELECT COALESCE(MAX(sequence), 0) FROM chart_change_log
                           WHERE chart_uid = charts.chart_uid AND astro_data_changed = 1)
                FROM charts
                WHERE id = ?
                """,
                (int(chart_id),),
            ).fetchone()
            if row is None:
                return False
            if expected_astro_revision is not None and (bool(row[3]) or int(row[4]) != expected_astro_revision):
                return False
            current_score = _normalize_weirdness_score(row[0])
            current_formula_version = int(row[1]) if row[1] is not None else None
            current_norm_signature = str(row[2] or "")
            if (
                current_score == normalized_score
                and current_formula_version == normalized_formula_version
                and current_norm_signature == normalized_norm_signature
            ):
                return expected_astro_revision is not None
            conn.execute(
                """
                UPDATE charts
                SET weirdness_score = ?,
                    weirdness_formula_version = ?,
                    weirdness_norm_signature = ?
                WHERE id = ?
                """,
                (normalized_score, normalized_formula_version, normalized_norm_signature, int(chart_id)),
            )
            return True
    finally:
        conn.close()


def _clear_dominant_weight_caches(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        UPDATE charts
        SET dominant_sign_weights = '',
            dominant_planet_weights = '',
            dominant_nakshatra_weights = '',
            dominant_element_weights = '',
            dominant_mode = NULL,
            modal_distribution = '',
            body_dynamics_roles = NULL
        """
    )


def _clear_dominant_nakshatra_weight_cache(conn: sqlite3.Connection) -> None:
    """Invalidate weights produced by the retired fixed tropical ranges."""
    conn.execute("UPDATE charts SET dominant_nakshatra_weights = ''")


def invalidate_all_dominant_weight_caches() -> None:
    """Clear cached dominant-weight blobs so downstream reads recompute them."""
    conn = _get_conn()
    with conn:
        _clear_dominant_weight_caches(conn)
    conn.close()


def backfill_unknown_time_chart_metadata(*, limit: Optional[int] = None) -> int:
    """
    Re-save non-placeholder charts where birth time is unknown and no rectified
    time is enabled, so time-specific metadata is sanitized consistently.
    """
    conn = _get_conn()
    query = """
        SELECT id
        FROM charts
        WHERE is_placeholder = 0
          AND birthtime_unknown = 1
          AND retcon_time_used = 0
        ORDER BY id ASC
    """
    if limit is not None:
        rows = conn.execute(query + " LIMIT ?", (max(0, int(limit)),)).fetchall()
    else:
        rows = conn.execute(query).fetchall()
    conn.close()

    chart_ids = [int(row[0]) for row in rows if row and row[0] is not None]
    for chart_id in chart_ids:
        chart = load_chart(chart_id)
        update_chart(
            chart_id,
            chart,
            birth_place=getattr(chart, "birth_place", None),
            sentiments=list(getattr(chart, "sentiments", []) or []),
            relationship_types=list(getattr(chart, "relationship_types", []) or []),
            birthtime_unknown=bool(getattr(chart, "birthtime_unknown", False)),
            retcon_time_used=bool(getattr(chart, "retcon_time_used", False)),
            dominant_sign_weights=dict(getattr(chart, "dominant_sign_weights", {}) or {}),
            dominant_planet_weights=dict(getattr(chart, "dominant_planet_weights", {}) or {}),
            dominant_nakshatra_weights=dict(getattr(chart, "dominant_nakshatra_weights", {}) or {}),
            chart_type=getattr(chart, "chart_type", None),
            source=getattr(chart, "source", None),
            is_placeholder=bool(getattr(chart, "is_placeholder", False)),
            is_deceased=bool(getattr(chart, "is_deceased", False)),
            birth_month=getattr(chart, "birth_month", None),
            birth_day=getattr(chart, "birth_day", None),
            birth_year=getattr(chart, "birth_year", None),
            retcon_hour=getattr(chart, "retcon_hour", None),
            retcon_minute=getattr(chart, "retcon_minute", None),
        )
    return len(chart_ids)
