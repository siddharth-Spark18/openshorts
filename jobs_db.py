"""Lightweight SQLite persistence for job history and projects (Fix 2 & 3).

The database lives at /app/output/jobs.db so it survives container restarts
via the existing ``./output:/app/output`` Docker volume mount.

Schema
------
jobs
    job_id       TEXT PRIMARY KEY
    status       TEXT           -- queued | processing | completed | failed
    created_at   TEXT           -- ISO-8601 UTC
    started_at   TEXT           -- NULL until the worker picks it up
    finished_at  TEXT           -- NULL until terminal state
    input_source TEXT           -- URL or original filename (best-effort)
    clip_count   INTEGER        -- NULL until completed
    project_id   TEXT           -- FK → projects.id (NULL until assigned)

projects
    id           TEXT PRIMARY KEY   -- uuid4
    name         TEXT NOT NULL
    created_at   TEXT NOT NULL      -- ISO-8601 UTC

All writes are best-effort: a failure here must never crash the main pipeline.
"""

import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Optional

# Keep the DB on the volume-mounted output dir so it outlives the container.
_DB_PATH = os.environ.get("JOBS_DB_PATH", "/app/output/jobs.db")


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def _conn():
    """Thread-safe per-call connection (WAL mode)."""
    db_dir = os.path.dirname(_DB_PATH)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    con = sqlite3.connect(_DB_PATH, timeout=10, check_same_thread=False)
    con.execute("PRAGMA journal_mode=WAL")
    con.row_factory = sqlite3.Row
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def init_db() -> None:
    """Create tables if they don't exist. Safe to call multiple times."""
    try:
        with _conn() as con:
            con.executescript("""
                CREATE TABLE IF NOT EXISTS projects (
                    id         TEXT PRIMARY KEY,
                    name       TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS jobs (
                    job_id       TEXT PRIMARY KEY,
                    status       TEXT,
                    created_at   TEXT,
                    started_at   TEXT,
                    finished_at  TEXT,
                    input_source TEXT,
                    clip_count   INTEGER,
                    project_id   TEXT REFERENCES projects(id)
                );

                CREATE TABLE IF NOT EXISTS source_channels (
                    id TEXT PRIMARY KEY,
                    url TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS source_channel_state (
                    channel_id TEXT PRIMARY KEY,
                    youtube_id TEXT,
                    checked_at TEXT,
                    error TEXT
                );

                CREATE TABLE IF NOT EXISTS source_videos (
                    video_id TEXT PRIMARY KEY,
                    channel_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    published_at TEXT,
                    discovered_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS source_videos_channel_idx
                    ON source_videos(channel_id, published_at DESC);

                CREATE TABLE IF NOT EXISTS source_video_stats (
                    video_id TEXT PRIMARY KEY,
                    views INTEGER,
                    likes INTEGER,
                    checked_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS source_auto_jobs (
                    video_id TEXT PRIMARY KEY,
                    job_id TEXT NOT NULL UNIQUE,
                    state TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    message TEXT,
                    lease_owner TEXT,
                    lease_until REAL
                );

                CREATE TABLE IF NOT EXISTS factory_clip_sources (
                    channel_id TEXT NOT NULL, video_id TEXT NOT NULL,
                    job_id TEXT NOT NULL UNIQUE, min_score REAL NOT NULL,
                    status TEXT NOT NULL, error TEXT, updated_at TEXT NOT NULL,
                    PRIMARY KEY(channel_id, video_id)
                );
                CREATE TABLE IF NOT EXISTS factory_clip_worker_lease (
                    id INTEGER PRIMARY KEY CHECK(id=1), owner TEXT NOT NULL, expires REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS factory_channels (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, content_type TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS factory_project_settings (
                    channel_id TEXT PRIMARY KEY, style TEXT NOT NULL DEFAULT '',
                    daily_target INTEGER NOT NULL DEFAULT 1,
                    publishing_mode TEXT NOT NULL DEFAULT 'manual',
                    FOREIGN KEY(channel_id) REFERENCES factory_channels(id)
                );
                CREATE TABLE IF NOT EXISTS factory_project_languages (
                    channel_id TEXT PRIMARY KEY, language TEXT NOT NULL DEFAULT 'en',
                    FOREIGN KEY(channel_id) REFERENCES factory_channels(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS factory_visual_styles (
                    channel_id TEXT PRIMARY KEY, visual_style TEXT NOT NULL DEFAULT 'illustrated',
                    FOREIGN KEY(channel_id) REFERENCES factory_channels(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS factory_project_schedule (
                    channel_id TEXT PRIMARY KEY, timezone TEXT NOT NULL, times_json TEXT NOT NULL,
                    FOREIGN KEY(channel_id) REFERENCES factory_channels(id)
                );
                CREATE TABLE IF NOT EXISTS factory_voice_settings (
                    channel_id TEXT PRIMARY KEY, provider TEXT NOT NULL DEFAULT 'offline',
                    voice_one TEXT NOT NULL DEFAULT 'en-US-Neural2-F',
                    voice_two TEXT NOT NULL DEFAULT 'en-US-Neural2-D'
                );
                CREATE TABLE IF NOT EXISTS factory_story_profiles (
                    channel_id TEXT PRIMARY KEY,
                    scene_preset TEXT NOT NULL DEFAULT 'auto',
                    captions_enabled INTEGER NOT NULL DEFAULT 1,
                    music_enabled INTEGER NOT NULL DEFAULT 1,
                    voice_three TEXT NOT NULL DEFAULT '',
                    characters_json TEXT NOT NULL DEFAULT '[]',
                    FOREIGN KEY(channel_id) REFERENCES factory_channels(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS factory_tts_usage (
                    month TEXT PRIMARY KEY, characters INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS factory_ideas (
                    id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, idea TEXT NOT NULL,
                    status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    FOREIGN KEY(channel_id) REFERENCES factory_channels(id)
                );

                CREATE TABLE IF NOT EXISTS factory_scripts (
                    idea_id TEXT PRIMARY KEY, script TEXT NOT NULL, status TEXT NOT NULL,
                    revision INTEGER NOT NULL, updated_at TEXT NOT NULL,
                    FOREIGN KEY(idea_id) REFERENCES factory_ideas(id)
                );

                CREATE TABLE IF NOT EXISTS factory_renders (
                    idea_id TEXT PRIMARY KEY, revision INTEGER NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS factory_script_languages (
                    idea_id TEXT PRIMARY KEY,
                    language TEXT NOT NULL DEFAULT 'en',
                    FOREIGN KEY(idea_id) REFERENCES factory_ideas(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS factory_render_languages (
                    idea_id TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    language TEXT NOT NULL DEFAULT 'en',
                    PRIMARY KEY(idea_id, revision)
                );

                CREATE TABLE IF NOT EXISTS factory_render_jobs (
                    idea_id TEXT PRIMARY KEY, revision INTEGER NOT NULL, status TEXT NOT NULL,
                    error TEXT, updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS factory_review_queue (
                    idea_id TEXT PRIMARY KEY, revision INTEGER NOT NULL,
                    status TEXT NOT NULL, updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS factory_publications (
                    idea_id TEXT NOT NULL, revision INTEGER NOT NULL, platform TEXT NOT NULL,
                    status TEXT NOT NULL, remote_id TEXT, error TEXT, updated_at TEXT NOT NULL,
                    PRIMARY KEY(idea_id,revision,platform)
                );

                CREATE TABLE IF NOT EXISTS factory_publish_queue (
                    idea_id TEXT NOT NULL, revision INTEGER NOT NULL, channel_id TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    scheduled_at TEXT NOT NULL, status TEXT NOT NULL, error TEXT, updated_at TEXT NOT NULL,
                    PRIMARY KEY(idea_id,revision,platform)
                );

                CREATE TABLE IF NOT EXISTS factory_publish_once_overrides (
                    idea_id TEXT NOT NULL, revision INTEGER NOT NULL, platform TEXT NOT NULL,
                    local_date TEXT NOT NULL,
                    PRIMARY KEY(idea_id, revision, platform)
                );

                CREATE TABLE IF NOT EXISTS factory_media_grants (
                    token_hash TEXT PRIMARY KEY, idea_id TEXT NOT NULL, revision INTEGER NOT NULL,
                    expires_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS factory_auto_ideas (
                    idea_id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS factory_auto_state (
                    channel_id TEXT PRIMARY KEY, status TEXT NOT NULL, error TEXT, updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS factory_performance_snapshots (
                    idea_id TEXT NOT NULL, revision INTEGER NOT NULL, platform TEXT NOT NULL,
                    metrics_json TEXT NOT NULL, observed_at TEXT NOT NULL,
                    PRIMARY KEY(idea_id, revision, platform)
                );
                CREATE TABLE IF NOT EXISTS factory_performance_refresh (
                    channel_id TEXT PRIMARY KEY, attempted_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS factory_performance_windows (
                    idea_id TEXT, revision INTEGER, platform TEXT, hours INTEGER,
                    observed_at TEXT NOT NULL, metrics_json TEXT NOT NULL,
                    PRIMARY KEY(idea_id,revision,platform,hours)
                );
                CREATE TABLE IF NOT EXISTS clip_run_profiles (
                    job_id TEXT, started_at TEXT, stage TEXT, seconds_json TEXT,
                    peak_rss_kib INTEGER, exit_code INTEGER, PRIMARY KEY(job_id,started_at)
                );
                -- Generic key-value store for persisted settings (API keys, etc.).
                CREATE TABLE IF NOT EXISTS settings (
                    key   TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
            """)
            columns = {row['name'] for row in con.execute('PRAGMA table_info(factory_publish_queue)')}
            if 'platform' not in columns:
                con.executescript("""
                    ALTER TABLE factory_publish_queue RENAME TO factory_publish_queue_v1;
                    CREATE TABLE factory_publish_queue (
                        idea_id TEXT NOT NULL, revision INTEGER NOT NULL, channel_id TEXT NOT NULL,
                        platform TEXT NOT NULL, scheduled_at TEXT NOT NULL, status TEXT NOT NULL,
                        error TEXT, updated_at TEXT NOT NULL, PRIMARY KEY(idea_id,revision,platform)
                    );
                    INSERT INTO factory_publish_queue SELECT idea_id,revision,channel_id,'youtube',scheduled_at,status,error,updated_at FROM factory_publish_queue_v1;
                    DROP TABLE factory_publish_queue_v1;
                """)
            con.execute('CREATE INDEX IF NOT EXISTS factory_queue_by_due ON factory_publish_queue(channel_id,status,scheduled_at)')
            _backfill_factory_language_snapshots(con)
        print(f"📦 jobs_db: initialised at {_DB_PATH}")
    except Exception as e:
        print(f"⚠️ jobs_db: could not initialise DB: {e}")


def extract_script_content(script: str | None) -> str:
    """Return title text and spoken dialogue bodies, excluding speaker labels and stage directions."""
    import re
    if not script or not script.strip():
        return ''
    fragments: list[str] = []
    for raw in script.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith(('[', '(', '#')):
            continue
        if ':' in raw:
            label, body = raw.split(':', 1)
            normalized_label = label.strip().lower()
            if normalized_label in {'scene', 'setting', 'narration', 'hook', 'description'}:
                continue
            cleaned = body.strip() if normalized_label == 'title' else re.sub(r'\[[^\]]*\]|\([^)]*\)', '', body).strip()
            cleaned = cleaned.strip('"')
            if cleaned:
                fragments.append(cleaned)
        else:
            cleaned = re.sub(r'\[[^\]]*\]|\([^)]*\)', '', stripped).strip().strip('"')
            if cleaned:
                fragments.append(cleaned)
    return '\n'.join(fragments)


def _infer_legacy_script_language(script: str | None) -> str | None:
    """Infer original language from title and spoken lines only, returning None when ambiguous or unavailable."""
    import re
    spoken_and_title = extract_script_content(script)
    if not spoken_and_title:
        return None
    devanagari = len(re.findall(r'[\u0900-\u097f]', spoken_and_title))
    latin = len(re.findall(r'[A-Za-z]', spoken_and_title))
    if devanagari > 0 and latin == 0:
        return 'hi'
    if latin > 0 and devanagari == 0:
        return 'en'
    return None


def _backfill_factory_language_snapshots(con) -> None:
    """Backfill language snapshots for pre-existing scripts and renders without inventing history or overwriting."""
    missing_scripts = con.execute(
        "SELECT s.idea_id, s.script "
        "FROM factory_scripts s JOIN factory_ideas i ON i.id=s.idea_id "
        "LEFT JOIN factory_script_languages sl ON sl.idea_id=s.idea_id "
        "WHERE sl.idea_id IS NULL"
    ).fetchall()
    for row in missing_scripts:
        inferred = _infer_legacy_script_language(row['script'])
        if inferred is not None:
            con.execute(
                "INSERT OR IGNORE INTO factory_script_languages (idea_id, language) VALUES (?, ?)",
                (row['idea_id'], inferred),
            )

    missing_renders = con.execute(
        "SELECT r.idea_id, r.revision, s.script, sl.language AS script_language "
        "FROM factory_renders r JOIN factory_ideas i ON i.id=r.idea_id "
        "LEFT JOIN factory_scripts s ON s.idea_id=r.idea_id AND s.revision=r.revision "
        "LEFT JOIN factory_script_languages sl ON sl.idea_id=r.idea_id AND s.revision=r.revision "
        "LEFT JOIN factory_render_languages rl ON rl.idea_id=r.idea_id AND rl.revision=r.revision "
        "WHERE rl.idea_id IS NULL"
    ).fetchall()
    for row in missing_renders:
        inferred = row['script_language'] or _infer_legacy_script_language(row['script'])
        if inferred is not None:
            con.execute(
                "INSERT OR IGNORE INTO factory_render_languages (idea_id, revision, language) VALUES (?, ?, ?)",
                (row['idea_id'], row['revision'], inferred),
            )


# ---------------------------------------------------------------------------
# Job helpers
# ---------------------------------------------------------------------------

def record_job_created(job_id: str, input_source: str = "") -> None:
    """Insert a new job row (status=queued)."""
    try:
        with _conn() as con:
            con.execute(
                "INSERT OR IGNORE INTO jobs (job_id, status, created_at, input_source) "
                "VALUES (?, 'queued', ?, ?)",
                (job_id, _utcnow(), input_source or ""),
            )
    except Exception as e:
        print(f"⚠️ jobs_db: record_job_created({job_id}): {e}")



def record_job_requeued(job_id: str) -> None:
    with _conn() as con:
        con.execute("UPDATE jobs SET status='queued', started_at=NULL, finished_at=NULL, clip_count=NULL WHERE job_id=?",
                    (job_id,))


def record_job_started(job_id: str) -> None:
    try:
        with _conn() as con:
            con.execute(
                "UPDATE jobs SET status='processing', started_at=? WHERE job_id=?",
                (_utcnow(), job_id),
            )
    except Exception as e:
        print(f"⚠️ jobs_db: record_job_started({job_id}): {e}")


def record_job_finished(job_id: str, status: str, clip_count: Optional[int] = None) -> None:
    """Call when a job reaches a terminal state (completed / failed)."""
    try:
        with _conn() as con:
            con.execute(
                "UPDATE jobs SET status=?, finished_at=?, clip_count=? WHERE job_id=?",
                (status, _utcnow(), clip_count, job_id),
            )
    except Exception as e:
        print(f"⚠️ jobs_db: record_job_finished({job_id}): {e}")


def list_jobs(limit: int = 100) -> list:
    """Return the most-recent jobs, newest first."""
    try:
        with _conn() as con:
            rows = con.execute(
                "SELECT job_id, status, created_at, started_at, finished_at, "
                "input_source, clip_count, project_id "
                "FROM jobs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]
    except Exception as e:
        print(f"⚠️ jobs_db: list_jobs: {e}")
        return []


def get_job(job_id: str) -> Optional[dict]:
    try:
        with _conn() as con:
            row = con.execute(
                "SELECT job_id, status, created_at, started_at, finished_at, "
                "input_source, clip_count, project_id FROM jobs WHERE job_id=?",
                (job_id,),
            ).fetchone()
        return dict(row) if row else None
    except Exception as e:
        print(f"⚠️ jobs_db: get_job({job_id}): {e}")
        return None


# ---------------------------------------------------------------------------
# Project helpers
# ---------------------------------------------------------------------------

def create_project(name: str) -> dict:
    """Create a new named project and return its record."""
    project_id = str(uuid.uuid4())
    now = _utcnow()
    with _conn() as con:
        con.execute(
            "INSERT INTO projects (id, name, created_at) VALUES (?, ?, ?)",
            (project_id, name, now),
        )
    return {"id": project_id, "name": name, "created_at": now}


def list_projects() -> list:
    """Return all projects, newest first, with their associated job ids."""
    try:
        with _conn() as con:
            projects = con.execute(
                "SELECT id, name, created_at FROM projects ORDER BY created_at DESC"
            ).fetchall()
            result = []
            for p in projects:
                p_dict = dict(p)
                jobs_rows = con.execute(
                    "SELECT job_id, status, created_at, clip_count "
                    "FROM jobs WHERE project_id=? ORDER BY created_at DESC",
                    (p["id"],),
                ).fetchall()
                p_dict["jobs"] = [dict(j) for j in jobs_rows]
                result.append(p_dict)
        return result
    except Exception as e:
        print(f"⚠️ jobs_db: list_projects: {e}")
        return []


def get_project(project_id: str) -> Optional[dict]:
    try:
        with _conn() as con:
            row = con.execute(
                "SELECT id, name, created_at FROM projects WHERE id=?",
                (project_id,),
            ).fetchone()
            if row is None:
                return None
            p = dict(row)
            jobs_rows = con.execute(
                "SELECT job_id, status, created_at, clip_count "
                "FROM jobs WHERE project_id=? ORDER BY created_at DESC",
                (project_id,),
            ).fetchall()
            p["jobs"] = [dict(j) for j in jobs_rows]
        return p
    except Exception as e:
        print(f"⚠️ jobs_db: get_project({project_id}): {e}")
        return None


def rename_project(project_id: str, new_name: str) -> bool:
    try:
        with _conn() as con:
            cur = con.execute(
                "UPDATE projects SET name=? WHERE id=?",
                (new_name, project_id),
            )
        return cur.rowcount > 0
    except Exception as e:
        print(f"⚠️ jobs_db: rename_project({project_id}): {e}")
        return False


def delete_project(project_id: str) -> bool:
    """Delete a project (jobs are unlinked, not deleted)."""
    try:
        with _conn() as con:
            con.execute(
                "UPDATE jobs SET project_id=NULL WHERE project_id=?",
                (project_id,),
            )
            cur = con.execute("DELETE FROM projects WHERE id=?", (project_id,))
        return cur.rowcount > 0
    except Exception as e:
        print(f"⚠️ jobs_db: delete_project({project_id}): {e}")
        return False


def assign_job_to_project(job_id: str, project_id: Optional[str]) -> bool:
    """Assign (or unassign when project_id=None) a job to a project."""
    try:
        with _conn() as con:
            cur = con.execute(
                "UPDATE jobs SET project_id=? WHERE job_id=?",
                (project_id, job_id),
            )
        return cur.rowcount > 0
    except Exception as e:
        print(f"⚠️ jobs_db: assign_job_to_project({job_id}): {e}")
        return False


# ---------------------------------------------------------------------------
# Settings helpers (API key persistence, Fix 4)
# ---------------------------------------------------------------------------

# Keys that are allowed to be stored/retrieved via the settings API.
# Keeping an allowlist prevents the endpoint from becoming a generic secret store.
ALLOWED_SETTINGS = {
    "gemini_key",
    "upload_post_key",
    "upload_user_id",
    "elevenlabs_key",
    "fal_key",
    "source_topics",
    "source_auto_enabled",
}


def get_setting(key: str) -> Optional[str]:
    """Return the stored value for key, or None."""
    if key not in ALLOWED_SETTINGS:
        return None
    try:
        with _conn() as con:
            row = con.execute(
                "SELECT value FROM settings WHERE key=?", (key,)
            ).fetchone()
        return row["value"] if row else None
    except Exception as e:
        print(f"⚠️ jobs_db: get_setting({key}): {e}")
        return None


def set_setting(key: str, value: Optional[str]) -> bool:
    """Upsert a setting. Pass value=None / empty string to clear it."""
    if key not in ALLOWED_SETTINGS:
        return False
    try:
        with _conn() as con:
            if value:
                con.execute(
                    "INSERT INTO settings (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (key, value),
                )
            else:
                con.execute("DELETE FROM settings WHERE key=?", (key,))
        return True
    except Exception as e:
        print(f"⚠️ jobs_db: set_setting({key}): {e}")
        return False



def save_settings(values: dict) -> None:
    """Save all requested settings atomically, surfacing storage errors."""
    if any(key not in ALLOWED_SETTINGS for key in values):
        raise ValueError("Unknown setting")
    with _conn() as con:
        for key, value in values.items():
            if value:
                con.execute(
                    "INSERT INTO settings (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (key, value),
                )
            else:
                con.execute("DELETE FROM settings WHERE key=?", (key,))


def get_all_settings(*, strict: bool = False) -> dict:
    """Return all stored settings as a plain dict."""
    try:
        with _conn() as con:
            rows = con.execute("SELECT key, value FROM settings").fetchall()
        return {r["key"]: r["value"] for r in rows if r["key"] in ALLOWED_SETTINGS}
    except Exception as e:
        if strict:
            raise
        print(f"⚠️ jobs_db: get_all_settings: {e}")
        return {}


def get_story_profile(con, channel_id: str) -> dict:
    """Return normalized story profile settings for a factory project."""
    import json
    row = con.execute(
        "SELECT scene_preset, captions_enabled, music_enabled, voice_three, characters_json "
        "FROM factory_story_profiles WHERE channel_id=?",
        (str(channel_id),),
    ).fetchone()
    if not row:
        return {
            "scene_preset": "auto",
            "captions_enabled": True,
            "music_enabled": True,
            "voice_three": "",
            "characters": [],
        }
    try:
        characters = json.loads(row["characters_json"] or "[]")
        if not isinstance(characters, list):
            characters = []
    except (TypeError, ValueError):
        characters = []
    return {
        "scene_preset": row["scene_preset"] or "auto",
        "captions_enabled": bool(row["captions_enabled"]),
        "music_enabled": bool(row["music_enabled"]),
        "voice_three": row["voice_three"] or "",
        "characters": characters,
    }


def save_story_profile(con, channel_id: str, profile: dict) -> None:
    """Persist normalized story profile settings for a factory project."""
    import json
    con.execute(
        "INSERT INTO factory_story_profiles "
        "(channel_id, scene_preset, captions_enabled, music_enabled, voice_three, characters_json) "
        "VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(channel_id) DO UPDATE SET "
        "scene_preset=excluded.scene_preset, "
        "captions_enabled=excluded.captions_enabled, "
        "music_enabled=excluded.music_enabled, "
        "voice_three=excluded.voice_three, "
        "characters_json=excluded.characters_json",
        (
            str(channel_id),
            profile.get("scene_preset", "auto"),
            1 if profile.get("captions_enabled", True) else 0,
            1 if profile.get("music_enabled", True) else 0,
            profile.get("voice_three", "") or "",
            json.dumps(profile.get("characters") or [], ensure_ascii=False),
        ),
    )
