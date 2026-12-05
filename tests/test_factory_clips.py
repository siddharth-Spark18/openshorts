import json
from uuid import uuid4
import pytest

import factory_clips
import jobs_db
from owner_workspace import ClipLibrary


def test_ingest_filters_scores_and_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    channel, job = str(uuid4()), str(uuid4())
    with jobs_db._conn() as con:
        con.execute("INSERT INTO factory_channels VALUES (?, 'Gaming', 'gaming_clips', ?)", (channel, jobs_db._utcnow()))
        con.execute("INSERT INTO factory_project_settings VALUES (?, '', 2, 'automatic')", (channel,))
        con.execute("INSERT INTO factory_project_schedule VALUES (?, 'UTC', ?)", (channel, json.dumps(['08:00', '20:00'])))
    library = ClipLibrary(tmp_path / 'library')
    folder = library.root / job
    folder.mkdir()
    for i in range(3):
        (folder / f'{i}.mp4').write_bytes(b'video')
    (folder / 'index.json').write_text(json.dumps([
        {'index': 0, 'title': 'A win', 'predicted_score': 80},
        {'index': 1, 'title': 'Low score', 'predicted_score': 40},
        {'index': 2, 'title': 'Unknown', 'predicted_score': None},
    ]))
    source = {'channel_id': channel, 'video_id': 'abcdefghijk', 'job_id': job, 'min_score': 75}
    assert factory_clips.ingest(library, source)
    assert factory_clips.ingest(library, source)
    with jobs_db._conn() as con:
        assert con.execute('SELECT count(*) FROM factory_ideas').fetchone()[0] == 1
        rows = con.execute('SELECT platform,status FROM factory_publish_queue').fetchall()
        assert [(r['platform'], r['status']) for r in rows] == [('youtube', 'pending')]
        idea_id = con.execute('SELECT id FROM factory_ideas').fetchone()[0]
    assert (library.root / 'factory' / idea_id / '1.mp4').read_bytes() == b'video'


def test_source_submission_rejects_bad_urls_and_deduplicates(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    channel = str(uuid4())
    with jobs_db._conn() as con:
        con.execute("INSERT INTO factory_channels VALUES (?, 'Gaming', 'gaming_clips', ?)", (channel, jobs_db._utcnow()))
    app = FastAPI()
    factory_clips.install(app, ClipLibrary(tmp_path / 'library'))
    client = TestClient(app)
    endpoint = f'/api/factory/channels/{channel}/clip-sources'
    assert client.post(endpoint, json={'urls': ['https://example.com/watch?v=abcdefghijk']}).status_code == 400
    result = client.post(endpoint, json={'urls': ['https://youtu.be/abcdefghijk', 'https://www.youtube.com/watch?v=abcdefghijk'], 'min_score': 80})
    assert result.json() == {'added': 1, 'duplicates': 1}
    sources = client.get(endpoint).json()['sources']
    assert len(sources) == 1 and sources[0]['min_score'] == 80


@pytest.mark.asyncio
async def test_worker_submits_gaming_layout_and_marks_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    channel, job = str(uuid4()), str(uuid4())
    with jobs_db._conn() as con:
        con.execute("INSERT INTO factory_clip_sources VALUES (?, 'abcdefghijk', ?, 75, 'pending', NULL, ?)", (channel, job, jobs_db._utcnow()))
    seen = []
    async def submit(video_id, job_id, layout):
        seen.append((video_id, job_id, layout))
        jobs_db.record_job_created(job_id, input_source='https://youtu.be/abcdefghijk')
        return {'job_id': job_id}
    await factory_clips.process_one(ClipLibrary(tmp_path / 'library'), submit)
    assert seen == [('abcdefghijk', job, 'gaming')]
    jobs_db.record_job_finished(job, 'failed')
    await factory_clips.process_one(ClipLibrary(tmp_path / 'library'), submit)
    with jobs_db._conn() as con:
        assert con.execute('SELECT status FROM factory_clip_sources').fetchone()[0] == 'failed'


def test_qualifying_clip_publishes_with_gaming_metadata_once(tmp_path, monkeypatch):
    import httpx
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import factory_youtube
    from owner_workspace import install
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    monkeypatch.setenv('YOUTUBE_CLIENT_ID', 'client')
    monkeypatch.setenv('YOUTUBE_CLIENT_SECRET', 'secret')
    jobs_db.init_db()
    library = ClipLibrary(tmp_path / 'library')
    app = FastAPI()
    install(app, 'password', library)
    client = TestClient(app)
    client.post('/owner/login', data={'password': 'password'})
    channel = client.post('/api/factory/channels', json={'name': 'Gaming', 'content_type': 'gaming_clips'}).json()['id']
    factory_youtube.write_connection(library.root, channel, {'refresh_token': 'private', 'channel_id': 'destination'})
    job = str(uuid4())
    folder = library.root / job
    folder.mkdir()
    (folder / '0.mp4').write_bytes(b'clip')
    (folder / 'index.json').write_text(json.dumps([{'index': 0, 'title': 'Amazing finish', 'predicted_score': 90}]))
    factory_clips.ingest(library, {'channel_id': channel, 'job_id': job, 'video_id': 'abcdefghijk', 'min_score': 75})
    with jobs_db._conn() as con:
        idea = con.execute('SELECT id FROM factory_ideas').fetchone()[0]
    client_type = httpx.AsyncClient
    seen = []
    def fake_http(**kwargs):
        async def handle(request):
            if str(request.url) == factory_youtube.TOKEN_URL:
                return httpx.Response(200, json={'access_token': 'access'})
            if request.method == 'POST':
                seen.append(json.loads(request.content))
                return httpx.Response(200, headers={'location': 'https://www.googleapis.com/upload/session'})
            assert await request.aread() == b'clip'
            return httpx.Response(201, json={'id': 'video123'})
        return client_type(transport=httpx.MockTransport(handle), **kwargs)
    monkeypatch.setattr(factory_youtube.httpx, 'AsyncClient', fake_http)
    endpoint = f'/api/factory/ideas/{idea}/youtube/publish'
    assert client.post(endpoint).status_code == 200
    assert client.post(endpoint).status_code == 409
    assert seen[0]['snippet']['title'] == 'Amazing finish #Shorts'
    assert 'https://www.youtube.com/watch?v=abcdefghijk' in seen[0]['snippet']['description']
