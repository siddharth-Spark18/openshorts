import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import factory_schedule
import factory_youtube
import jobs_db
from fastapi import FastAPI
from fastapi.testclient import TestClient
from owner_workspace import ClipLibrary, install


def test_custom_slots_reschedule_pending_pairs_and_keep_history(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    monkeypatch.setattr(factory_schedule, 'now_utc', lambda: datetime(2026, 12, 1, 4, 0, tzinfo=timezone.utc))
    jobs_db.init_db()
    project, one, two = str(uuid4()), str(uuid4()), str(uuid4())
    with jobs_db._conn() as con:
        con.execute('INSERT INTO factory_channels VALUES (?,?,?,?)', (project, 'Office', 'workplace_skits', 'now'))
        con.execute('INSERT INTO factory_project_settings VALUES (?,?,?,?)', (project, '', 2, 'automatic'))
        con.execute('INSERT INTO factory_project_schedule VALUES (?,?,?)', (project, 'Asia/Kolkata', '["09:00", "11:00"]'))
        for idea in (one, two):
            con.execute("INSERT INTO factory_ideas VALUES (?,?,?,'approved','now','now')", (idea, project, 'Office story'))
            factory_schedule.schedule_approved(con, idea, 1)
        rows = con.execute('select idea_id,platform,scheduled_at from factory_publish_queue order by scheduled_at,platform').fetchall()
        assert [(r['idea_id'], r['scheduled_at']) for r in rows] == [(one, '2026-12-01T05:30:00+00:00')]*2 + [(two, '2026-12-02T03:30:00+00:00')]*2
        factory_schedule.reschedule_pending(con, project, ['12:00', '18:00'], 'Asia/Kolkata')
        dates = [r[0] for r in con.execute('select distinct scheduled_at from factory_publish_queue order by scheduled_at')]
        assert dates == ['2026-12-01T06:30:00+00:00', '2026-12-01T12:30:00+00:00']


def test_daylight_saving_gap_is_skipped():
    now = datetime(2026, 3, 8, 5, 0, tzinfo=timezone.utc)
    slot = factory_schedule.next_slot(now, ['02:30'], 'America/New_York')
    assert slot == datetime(2026, 3, 9, 6, 30, tzinfo=timezone.utc)


def test_settings_validate_and_persist_custom_schedule(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    app = FastAPI()
    install(app, 'password', ClipLibrary(tmp_path / 'library'))
    client = TestClient(app)
    client.post('/owner/login', data={'password': 'password'})
    project = client.post('/api/factory/channels', json={'name': 'Office', 'content_type': 'workplace_skits'}).json()['id']
    url = f'/api/factory/channels/{project}/settings'
    body = {'style': '', 'daily_target': 2, 'publishing_mode': 'manual', 'schedule_times': ['09:00', '11:00'], 'schedule_timezone': 'Asia/Kolkata'}
    assert client.put(url, json=body).status_code == 200
    assert client.put(url, json={**body, 'schedule_timezone': 'Asia/Calcutta'}).json()['schedule_timezone'] == 'Asia/Kolkata'
    assert client.get('/api/factory/channels').json()['channels'][0]['settings']['schedule_times'] == ['09:00', '11:00']
    assert client.put(url, json={**body, 'schedule_times': ['09:00', '09:00']}).status_code == 400
    assert client.put(url, json={**body, 'schedule_timezone': 'Invalid/Zone'}).status_code == 400
    assert client.get('/api/factory/channels').json()['channels'][0]['settings']['schedule_timezone'] == 'Asia/Kolkata'
    assert client.put(url, json={**body, 'schedule_times': []}).status_code == 200
    assert client.get('/api/factory/channels').json()['channels'][0]['settings'].get('schedule_times', []) == []


def test_schedule_change_does_not_move_in_progress_upload(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    app = FastAPI()
    install(app, 'password', ClipLibrary(tmp_path / 'library'))
    client = TestClient(app)
    client.post('/owner/login', data={'password': 'password'})
    project = client.post('/api/factory/channels', json={'name': 'Office', 'content_type': 'workplace_skits'}).json()['id']
    with jobs_db._conn() as con:
        con.execute("insert into factory_publish_queue values (?,1,?,'youtube','2026-12-01T09:00:00+00:00','processing',NULL,'now')", (str(uuid4()),project))
    response = client.put(f'/api/factory/channels/{project}/settings', json={
        'daily_target': 1, 'publishing_mode': 'automatic', 'schedule_times': ['10:00'], 'schedule_timezone': 'Asia/Kolkata'})
    assert response.status_code == 409
    assert client.get('/api/factory/channels').json()['channels'][0]['settings']['publishing_mode'] == 'manual'


def test_custom_times_do_not_enforce_even_spacing(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    monkeypatch.setattr(factory_schedule, 'now_utc', lambda: datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc))
    jobs_db.init_db()
    project, previous, current = str(uuid4()), str(uuid4()), str(uuid4())
    with jobs_db._conn() as con:
        con.execute('insert into factory_channels values (?,?,?,?)', (project, 'Office', 'workplace_skits', 'now'))
        con.execute('insert into factory_project_settings values (?,?,?,?)', (project, '', 2, 'automatic'))
        con.execute('insert into factory_project_schedule values (?,?,?)', (project, 'UTC', '["09:00", "10:00"]'))
        for idea in (previous, current):
            con.execute("insert into factory_ideas values (?,?,?,'approved','now','now')", (idea, project, 'Office story'))
            con.execute("insert into factory_scripts values (?,?,'approved',1,'now')", (idea, 'Boss: Hello.'))
            con.execute("insert into factory_review_queue values (?,1,'approved','now')", (idea,))
        con.execute("insert into factory_publish_queue values (?,1,?,'youtube',?,'published',NULL,?)", (previous,project,'2026-12-01T09:00:00+00:00','2026-12-01T09:01:00+00:00'))
        con.execute("insert into factory_publish_queue values (?,1,?,'youtube',?,'pending',NULL,?)", (current,project,'2026-12-01T10:00:00+00:00','now'))
        con.execute("insert into factory_publications values (?,1,'youtube','published','123',NULL,?)", (previous,'2026-12-01T09:01:00+00:00'))
    factory_youtube.write_connection(tmp_path, project, {'refresh_token': 'token'})
    calls = []
    async def publish(idea_id, revision):
        calls.append(str(idea_id))
    assert asyncio.run(factory_schedule.process_next(SimpleNamespace(state=SimpleNamespace(factory_youtube_publish=publish)), SimpleNamespace(root=tmp_path)))
    assert calls == [current]


def test_one_time_override_allows_only_selected_video_on_selected_day(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    monkeypatch.setattr(factory_schedule, 'now_utc', lambda: datetime(2026, 12, 3, 14, 0, tzinfo=timezone.utc))
    jobs_db.init_db()
    project, previous, current = str(uuid4()), str(uuid4()), str(uuid4())
    with jobs_db._conn() as con:
        con.execute('insert into factory_channels values (?,?,?,?)', (project, 'Mysteries', 'mystery_stories', 'now'))
        con.execute('insert into factory_project_settings values (?,?,?,?)', (project, '', 1, 'automatic'))
        con.execute('insert into factory_project_schedule values (?,?,?)', (project, 'Asia/Kolkata', '["19:30"]'))
        for idea in (previous, current):
            con.execute("insert into factory_ideas values (?,?,?,'approved','now','now')", (idea, project, 'Mystery'))
            con.execute("insert into factory_scripts values (?,?,'approved',1,'now')", (idea, 'A: Hello.'))
            con.execute("insert into factory_review_queue values (?,1,'approved','now')", (idea,))
        con.execute("insert into factory_publications values (?,1,'youtube','published','existing',NULL,?)", (previous, '2026-12-03T07:00:00+00:00'))
        con.execute("insert into factory_publish_queue values (?,1,?,'youtube',?,'pending',NULL,'now')", (current, project, '2026-12-03T14:00:00+00:00'))
    factory_youtube.write_connection(tmp_path, project, {'refresh_token': 'token'})
    calls = []
    async def publish(idea_id, revision): calls.append(str(idea_id))
    app = SimpleNamespace(state=SimpleNamespace(factory_youtube_publish=publish))
    library = SimpleNamespace(root=tmp_path)
    assert not asyncio.run(factory_schedule.process_next(app, library))
    with jobs_db._conn() as con:
        con.execute("insert into factory_publish_once_overrides values (?,1,'youtube','2026-12-04')", (current,))
    assert not asyncio.run(factory_schedule.process_next(app, library))
    with jobs_db._conn() as con:
        con.execute("update factory_publish_once_overrides set local_date='2026-12-03' where idea_id=?", (current,))
    assert asyncio.run(factory_schedule.process_next(app, library))
    assert calls == [current]


def test_queue_persists_spaced_slots_and_only_publishes_approved(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    project, one, two = str(uuid4()), str(uuid4()), str(uuid4())
    with jobs_db._conn() as con:
        con.execute("INSERT INTO factory_channels VALUES (?,?,?,?)", (project, 'Office', 'workplace_skits', 'now'))
        con.execute("INSERT INTO factory_project_settings VALUES (?,?,?,?)", (project, '', 3, 'automatic'))
        for idea in (one, two):
            con.execute("INSERT INTO factory_ideas VALUES (?,?,?,'approved','now','now')", (idea, project, 'A funny meeting'))
            con.execute("INSERT INTO factory_scripts VALUES (?,?,'approved',1,'now')", (idea, 'Boss: Hello.'))
            con.execute("INSERT INTO factory_review_queue VALUES (?,1,'approved','now')", (idea,))
            factory_schedule.schedule_approved(con, idea, 1)
        slots = con.execute("SELECT * FROM factory_publish_queue WHERE platform='youtube' ORDER BY scheduled_at").fetchall()
        assert (datetime.fromisoformat(slots[1]['scheduled_at']) - datetime.fromisoformat(slots[0]['scheduled_at'])).total_seconds() == 8 * 3600
        factory_schedule.schedule_approved(con, one, 1)
        assert con.execute('SELECT COUNT(*) AS n FROM factory_publish_queue').fetchone()['n'] == 4
    factory_youtube.write_connection(tmp_path, project, {'refresh_token': 'token', 'channel_id': 'channel'})
    calls = []
    async def publish(idea_id, revision):
        calls.append((str(idea_id), revision))
    app = SimpleNamespace(state=SimpleNamespace(factory_youtube_publish=publish))
    library = SimpleNamespace(root=tmp_path)
    assert asyncio.run(factory_schedule.process_next(app, library))
    assert calls == [(one, 1)]
    assert not asyncio.run(factory_schedule.process_next(app, library))
    with jobs_db._conn() as con:
        assert con.execute("SELECT status FROM factory_publish_queue WHERE idea_id=? AND platform='youtube'", (one,)).fetchone()['status'] == 'published'


def test_manual_mode_and_missing_connection_do_not_publish(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    project, idea = str(uuid4()), str(uuid4())
    with jobs_db._conn() as con:
        con.execute("INSERT INTO factory_channels VALUES (?,?,?,?)", (project, 'Office', 'workplace_skits', 'now'))
        con.execute("INSERT INTO factory_project_settings VALUES (?,?,?,?)", (project, '', 1, 'automatic'))
        con.execute("INSERT INTO factory_ideas VALUES (?,?,?,'approved','now','now')", (idea, project, 'A funny meeting'))
        con.execute("INSERT INTO factory_scripts VALUES (?,?,'approved',1,'now')", (idea, 'Boss: Hello.'))
        con.execute("INSERT INTO factory_review_queue VALUES (?,1,'approved','now')", (idea,))
        factory_schedule.schedule_approved(con, idea, 1)
    app = SimpleNamespace(state=SimpleNamespace())
    library = SimpleNamespace(root=tmp_path)
    assert not asyncio.run(factory_schedule.process_next(app, library))
    factory_youtube.write_connection(tmp_path, project, {'refresh_token': 'token'})
    with jobs_db._conn() as con:
        con.execute("UPDATE factory_project_settings SET publishing_mode='manual' WHERE channel_id=?", (project,))
    assert not asyncio.run(factory_schedule.process_next(app, library))
