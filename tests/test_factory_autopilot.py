import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

import factory_autopilot
import factory_performance
import factory_render
import factory_story
import jobs_db
from owner_workspace import ClipLibrary, install


def test_autopilot_generates_renders_and_queues_one_video(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    monkeypatch.setenv('GEMINI_API_KEY', 'key')
    monkeypatch.setattr(factory_autopilot.factory_youtube, 'read_connection', lambda root, channel: {'refresh_token': 'test'})
    monkeypatch.setattr(factory_story, 'generate_ideas', lambda style, count, key: ['A meeting that refuses to end', 'A lost lunch in the office', 'An intern learns the rules'])
    monkeypatch.setattr(factory_story, 'generate_script', lambda idea, key: 'Boss: This meeting could have been an email to the team.\nWorker: Then why did you book the room all afternoon?\nBoss: I need a meeting to write that email.\nWorker: I will put that in the meeting notes.')
    def render(script, output):
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b'video')
    monkeypatch.setattr(factory_render, 'render', render)
    jobs_db.init_db()
    app = FastAPI()
    install(app, 'password', ClipLibrary(tmp_path / 'library'))
    with TestClient(app, follow_redirects=False) as client:
        client.post('/owner/login', data={'password': 'password'})
        project = client.post('/api/factory/channels', json={'name': 'Office', 'content_type': 'workplace_skits'}).json()['id']
        client.put(f'/api/factory/channels/{project}/settings', json={'style': 'Dry humor', 'daily_target': 1, 'publishing_mode': 'automatic'})
        assert client.portal.call(factory_autopilot.produce_next, app)
        for _ in range(100):
            channel = client.get('/api/factory/channels').json()['channels'][0]
            if channel['auto_production']['status'] == 'idle':
                break
            time.sleep(.02)
        idea = channel['ideas'][0]
        assert idea['queue_status'] == 'approved'
        assert idea['schedule_status'] == 'pending'
        assert idea['instagram_schedule_status'] == 'pending'
        assert not client.portal.call(factory_autopilot.produce_next, app)
        assert len(client.get('/api/factory/channels').json()['channels'][0]['ideas']) == 1


def test_autopilot_does_not_generate_for_manual_mode(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    monkeypatch.setenv('GEMINI_API_KEY', 'key')
    jobs_db.init_db()
    app = FastAPI()
    install(app, 'password', ClipLibrary(tmp_path / 'library'))
    with TestClient(app, follow_redirects=False) as client:
        client.post('/owner/login', data={'password': 'password'})
        client.post('/api/factory/channels', json={'name': 'Office', 'content_type': 'workplace_skits'})
        assert not client.portal.call(factory_autopilot.produce_next, app)


def test_autopilot_does_not_generate_without_connected_destination(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    monkeypatch.setenv('GEMINI_API_KEY', 'key')
    jobs_db.init_db()
    app = FastAPI()
    install(app, 'password', ClipLibrary(tmp_path / 'library'))
    with TestClient(app, follow_redirects=False) as client:
        client.post('/owner/login', data={'password': 'password'})
        project = client.post('/api/factory/channels', json={'name': 'Office', 'content_type': 'workplace_skits'}).json()['id']
        client.put(f'/api/factory/channels/{project}/settings', json={'style': '', 'daily_target': 1, 'publishing_mode': 'automatic'})
        assert not client.portal.call(factory_autopilot.produce_next, app)
        assert client.get('/api/factory/channels').json()['channels'][0]['ideas'] == []


def test_autopilot_does_not_publish_unusable_scripts(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    monkeypatch.setenv('GEMINI_API_KEY', 'key')
    monkeypatch.setattr(factory_autopilot.factory_youtube, 'read_connection', lambda root, channel: {'refresh_token': 'test'})
    monkeypatch.setattr(factory_story, 'generate_ideas', lambda style, count, key: ['A long meeting', 'A lost lunch', 'A new intern'])
    calls = []
    monkeypatch.setattr(factory_story, 'generate_script', lambda idea, key: calls.append(1) or 'Boss: Hello.')
    jobs_db.init_db()
    app = FastAPI()
    install(app, 'password', ClipLibrary(tmp_path / 'library'))
    with TestClient(app, follow_redirects=False) as client:
        client.post('/owner/login', data={'password': 'password'})
        project = client.post('/api/factory/channels', json={'name': 'Office', 'content_type': 'workplace_skits'}).json()['id']
        client.put(f'/api/factory/channels/{project}/settings', json={'style': '', 'daily_target': 1, 'publishing_mode': 'automatic'})
        assert not client.portal.call(factory_autopilot.produce_next, app)
        channel = client.get('/api/factory/channels').json()['channels'][0]
        assert channel['ideas'] == []
        assert channel['auto_production']['status'] == 'failed'
        assert 'usable script' in channel['auto_production']['error']
        assert len(calls) == 3


def test_autopilot_uses_performance_as_inspiration(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    monkeypatch.setenv('GEMINI_API_KEY', 'key')
    monkeypatch.setattr(factory_autopilot.factory_youtube, 'read_connection', lambda root, channel: {'refresh_token': 'test'})
    async def refresh(*args): return {}
    monkeypatch.setattr(factory_performance, 'fetch', refresh)
    monkeypatch.setattr(factory_performance, 'feedback', lambda channel: ['The manager schedules a useless meeting'])
    styles = []
    def ideas(style, count, key):
        styles.append(style)
        return ['One good candidate idea', 'Another distinct idea', 'A third distinct idea']
    monkeypatch.setattr(factory_story, 'generate_ideas', ideas)
    monkeypatch.setattr(factory_story, 'generate_script', lambda idea, key: 'Boss: This meeting could have been an email to the team.\nWorker: Then why did you book the room all afternoon?\nBoss: I need a meeting to write that email.\nWorker: I will put that in the meeting notes.')
    def render(script, output):
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b'video')
    monkeypatch.setattr(factory_render, 'render', render)
    jobs_db.init_db()
    app = FastAPI()
    install(app, 'password', ClipLibrary(tmp_path / 'library'))
    with TestClient(app, follow_redirects=False) as client:
        client.post('/owner/login', data={'password': 'password'})
        project = client.post('/api/factory/channels', json={'name': 'Office', 'content_type': 'workplace_skits'}).json()['id']
        client.put(f'/api/factory/channels/{project}/settings', json={'style': 'Dry humor', 'daily_target': 1, 'publishing_mode': 'automatic'})
        assert client.portal.call(factory_autopilot.produce_next, app)
        assert 'Dry humor' in styles[0] and 'manager schedules' in styles[0]


def test_mystery_autopilot_uses_mystery_prompts_and_renderer(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    monkeypatch.setenv('GEMINI_API_KEY', 'key')
    monkeypatch.setattr(factory_autopilot.factory_youtube, 'read_connection', lambda root, channel: {'refresh_token': 'test'})
    seen = []
    monkeypatch.setattr(factory_story, 'generate_ideas', lambda style, count, key, **kw: seen.append(('ideas', kw)) or ['A locked room mystery', 'The silent phone call', 'The midnight train'])
    monkeypatch.setattr(factory_story, 'generate_script', lambda idea, key, **kw: seen.append(('script', kw)) or 'A: Someone left the door unlocked last night.\nB: But the only key was in my pocket.\nA: The window was open when we arrived.\nB: Then that is how they got inside.')
    def render(script, output, **kw):
        seen.append(('render', kw))
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b'video')
    monkeypatch.setattr(factory_render, 'render', render)
    jobs_db.init_db()
    app = FastAPI()
    install(app, 'password', ClipLibrary(tmp_path / 'library'))
    with TestClient(app, follow_redirects=False) as client:
        client.post('/owner/login', data={'password': 'password'})
        project = client.post('/api/factory/channels', json={'name': 'Mystery', 'content_type': 'mystery_stories'}).json()['id']
        client.put(f'/api/factory/channels/{project}/settings', json={'style': 'fiction', 'daily_target': 1, 'publishing_mode': 'automatic'})
        assert client.portal.call(factory_autopilot.produce_next, app)
        for _ in range(100):
            if any(kind == 'render' for kind, _ in seen):
                break
            time.sleep(.02)
        assert [kind for kind, _ in seen] == ['ideas', 'script', 'render']
        assert all(options['content_type'] == 'mystery_stories' for _, options in seen)


def test_mystery_autopilot_passes_selected_visual_style(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    monkeypatch.setenv('GEMINI_API_KEY', 'test-key')
    monkeypatch.setenv('CLOUDFLARE_ACCOUNT_ID', 'a' * 32)
    monkeypatch.setenv('CLOUDFLARE_WORKERS_AI_TOKEN', 'cf-key')
    monkeypatch.setattr(factory_autopilot.factory_youtube, 'read_connection', lambda root, channel: {'refresh_token': 'test'})
    monkeypatch.setattr(factory_story, 'generate_ideas', lambda *args, **kwargs: ['A locked room mystery'])
    monkeypatch.setattr(factory_story, 'generate_script', lambda *args, **kwargs: 'A: Someone left the door unlocked last night.\nB: But the only key was in my pocket.\nA: The window was open when we arrived.\nB: Then that is how they got inside.')
    seen = []
    def render(script, output, **options):
        seen.append(options)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b'video')
    monkeypatch.setattr(factory_render, 'render', render)
    jobs_db.init_db()
    app = FastAPI()
    install(app, 'password', ClipLibrary(tmp_path / 'library'))
    with TestClient(app, follow_redirects=False) as client:
        client.post('/owner/login', data={'password': 'password'})
        project = client.post('/api/factory/channels', json={'name': 'Mystery', 'content_type': 'mystery_stories', 'visual_style': 'motion_comic'}).json()['id']
        client.put(f'/api/factory/channels/{project}/settings', json={'daily_target': 1, 'publishing_mode': 'automatic'})
        assert client.portal.call(factory_autopilot.produce_next, app)
        for _ in range(100):
            if seen:
                break
            time.sleep(.02)
        assert seen and seen[0]['visual_style'] == 'motion_comic'
        assert seen[0]['image_credentials'] == {'account_id': 'a' * 32, 'api_token': 'cf-key'}
