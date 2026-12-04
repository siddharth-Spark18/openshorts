from datetime import datetime, timezone, timedelta
import sqlite3
from uuid import uuid4

import factory_performance
import factory_render
import factory_schedule
import jobs_db
from ops.private_backup import snapshot


def test_hindi_mixed_script_and_art_directions():
    script = 'Title: घड़ी\n[Setting: locked balcony]\n[Clue: red flower]\n[Reveal: 2]\nMaya: ठीक ঠিক नौ बजे।\nAjay: फिर?'
    normalized = factory_render.normalize_hindi(script)
    assert factory_render.dialogue_lines(normalized) == [('Maya', 'ठीक ठीक नौ बजे।'), ('Ajay', 'फिर?')]
    assert factory_render._art_direction(script) == ('locked balcony', 'red flower', 1)
    font = factory_render._font(32)
    missing = bytes(font.getmask(chr(0x10ffff)))
    assert all(bytes(font.getmask(ch)) != missing for ch in 'हकMS')


def test_immediate_upload_frees_its_slot_even_with_disconnected_counterpart(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    now = datetime(2026, 12, 4, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(factory_schedule, 'now_utc', lambda: now)
    due = now.replace(hour=14)
    with jobs_db._conn() as con:
        for platform, status in [('youtube', 'published'), ('instagram', 'pending')]:
            con.execute('INSERT INTO factory_publish_queue VALUES (?,1,?,?,?,?,NULL,?)',
                        ('story', 'project', platform, due.isoformat(), status, now.isoformat()))
        assert factory_schedule.first_uncovered(con, 'project', ['19:30'], 'Asia/Kolkata', ['youtube']) == due
    monkeypatch.setattr(factory_schedule, 'now_utc', lambda: due + timedelta(hours=1))
    factory_schedule.hold_overdue_on_connect('project', 'instagram')
    with jobs_db._conn() as con:
        assert con.execute("SELECT status FROM factory_publish_queue WHERE platform='instagram'").fetchone()[0] == 'held'


def test_fixed_age_observations_do_not_backfill_with_lifetime_figures():
    start = datetime.now(timezone.utc)
    for age, expected in [(23, None), (25, 24), (48, None), (169, 168), (200, None)]:
        assert factory_performance.observation_window(start.isoformat(), start + timedelta(hours=age)) == expected


def test_restore_private_project_and_library(tmp_path, monkeypatch):
    db = tmp_path / 'jobs.db'
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(db))
    jobs_db.init_db()
    library = tmp_path / 'library'
    channel = str(uuid4())
    with jobs_db._conn() as con:
        con.execute('INSERT INTO factory_channels VALUES (?,?,?,?)',(channel,'Mysteries','mystery_stories','now'))
    folder = library / '.youtube-connections'
    folder.mkdir(parents=True)
    (folder / (channel + '.json')).write_text('{"refresh_token":"fixture"}')
    (library / 'sample.mp4').write_bytes(b'video fixture')
    backups = tmp_path / 'private'
    snapshot(db, library, backups)
    saved = next(backups.iterdir())
    with sqlite3.connect(saved / 'jobs.db') as restored:
        assert restored.execute('SELECT id FROM factory_channels').fetchone()[0] == channel
    assert (saved / 'library' / 'sample.mp4').read_bytes() == b'video fixture'
    assert (saved / 'library' / '.youtube-connections' / (channel + '.json')).is_file()


def test_temporary_outage_resumes_but_credentials_require_attention():
    from factory_autopilot import retry_time
    start = datetime.now(timezone.utc)
    assert retry_time('failed', 'The story service is temporarily unavailable.', start.isoformat()) == start + timedelta(minutes=30)
    assert retry_time('failed', 'Cloudflare image access was denied.', start.isoformat()) is None
