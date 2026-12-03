import io
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

import factory_render
import jobs_db
from owner_workspace import ClipLibrary, install


def test_project_visual_style_round_trip_and_validation(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    app = FastAPI()
    install(app, 'password', ClipLibrary(tmp_path / 'library'))
    with TestClient(app) as client:
        client.post('/owner/login', data={'password': 'password'})
        created = client.post('/api/factory/channels', json={
            'name': 'Mystery', 'content_type': 'mystery_stories', 'visual_style': 'motion_comic'})
        assert created.status_code == 201
        project_id = created.json()['id']
        assert client.get('/api/factory/channels').json()['channels'][0]['settings']['visual_style'] == 'motion_comic'
        saved = client.put(f'/api/factory/channels/{project_id}/settings', json={
            'style': '', 'daily_target': 1, 'publishing_mode': 'manual', 'visual_style': 'illustrated'})
        assert saved.status_code == 200
        assert client.get('/api/factory/channels').json()['channels'][0]['settings']['visual_style'] == 'illustrated'
        invalid = client.post('/api/factory/channels', json={
            'name': 'Office', 'content_type': 'workplace_skits', 'visual_style': 'motion_comic'})
        assert invalid.status_code == 400


def test_comic_art_generates_speakers_and_story_cutaway(tmp_path, monkeypatch):
    import base64
    import httpx
    data = io.BytesIO()
    Image.new('RGB', (100, 200), 'navy').save(data, format='PNG')
    requests = []
    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={'success': True, 'result': {'image': base64.b64encode(data.getvalue()).decode()}})
    original_client = httpx.Client
    monkeypatch.setattr(httpx, 'Client', lambda **kwargs: original_client(transport=httpx.MockTransport(handler), **kwargs))
    creds = {'account_id': 'a' * 32, 'api_token': 'fake'}
    result = factory_render._generate_comic_art('A mysterious phone rings', [('Leo', 0)], creds, tmp_path)
    assert set(result) == {'leo', '__cutaway__'}
    assert len(requests) == 2 and b'phone' in requests[1].content
    with Image.open(result['leo']) as picture:
        assert picture.size == (864, 1536)
    factory_render._generate_comic_art('A mysterious phone rings', [('Leo', 0)], {}, tmp_path)
    assert len(requests) == 2
    with pytest.raises(factory_render.RenderQualityError, match='Cloudflare account ID'):
        factory_render._generate_comic_art('story', [('Leo', 0)], {}, tmp_path / 'new')


def test_cloudflare_quota_does_not_fall_back(tmp_path, monkeypatch):
    import httpx
    monkeypatch.setattr(factory_render.time, 'sleep', lambda _: None)
    original = httpx.Client
    monkeypatch.setattr(httpx, 'Client', lambda **kwargs: original(transport=httpx.MockTransport(lambda req: httpx.Response(429)), **kwargs))
    with pytest.raises(factory_render.RenderQualityError, match='quota or rate limit'):
        factory_render._generate_comic_art('story', [('Leo', 0)], {'account_id': 'a' * 32, 'api_token': 'fake'}, tmp_path)


def test_story_artwork_import_requires_valid_image_and_reuses_script_key(tmp_path, monkeypatch):
    import hashlib
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    app = FastAPI()
    library = ClipLibrary(tmp_path / 'library')
    install(app, 'password', library)
    script = 'Title: Mystery\nLeo: Hello.\nMaya: Who is there?'
    with TestClient(app) as client:
        client.post('/owner/login', data={'password': 'password'})
        project = client.post('/api/factory/channels', json={'name': 'M', 'content_type': 'mystery_stories'}).json()['id']
        idea = client.post(f'/api/factory/channels/{project}/ideas', json={'idea': 'A strange sound'}).json()['id']
        with jobs_db._conn() as con:
            con.execute("INSERT INTO factory_scripts VALUES (?,?,'draft',1,?)", (idea, script, jobs_db._utcnow()))
        data = io.BytesIO()
        Image.new('RGB', (100, 200), 'blue').save(data, format='PNG')
        response = client.post(f'/api/factory/ideas/{idea}/artwork', data={'role': 'speaker-2'}, files={'file': ('flow.png', data.getvalue(), 'image/png')})
        assert response.status_code == 200
        folder = library.root / 'factory' / idea / factory_render._artwork_folder(script, None)
        assert (folder / 'comic-1.jpg').is_file()
        assert client.post(f'/api/factory/ideas/{idea}/artwork', data={'role': 'cutaway'}, files={'file': ('bad.png', b'bad', 'image/png')}).status_code == 400


def test_artwork_tracks_assigned_voice_and_changes_cache_when_voices_swap():
    settings = {'provider': 'kokoro', 'voice_one': 'af_heart', 'voice_two': 'am_adam'}
    swapped = {'provider': 'kokoro', 'voice_one': 'am_adam', 'voice_two': 'af_heart'}
    assert factory_render._voice_presentation(settings, 0) == 'woman'
    assert factory_render._voice_presentation(settings, 1) == 'man'
    assert factory_render._voice_presentation(settings, 2) == 'woman'
    assert factory_render._artwork_folder('A: Hello', settings) != factory_render._artwork_folder('A: Hello', swapped)
    assert factory_render._voice_presentation(None, 0) == 'person'


def test_cloudflare_transient_rate_limit_is_retried(tmp_path, monkeypatch):
    import base64
    import httpx
    data = io.BytesIO()
    Image.new('RGB', (100, 200), 'navy').save(data, format='PNG')
    calls = []
    def handle(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(429, headers={'Retry-After': '3'})
        return httpx.Response(200, json={'success': True, 'result': {'image': base64.b64encode(data.getvalue()).decode()}})
    delays = []
    monkeypatch.setattr(factory_render.time, 'sleep', delays.append)
    original = httpx.Client
    monkeypatch.setattr(httpx, 'Client', lambda **kwargs: original(transport=httpx.MockTransport(handle), **kwargs))
    result = factory_render._generate_comic_art('A phone rings', [('Leo', 0)], {'account_id': 'a' * 32, 'api_token': 'fake'}, tmp_path)
    assert set(result) == {'leo', '__cutaway__'}
    assert len(calls) == 3 and delays == [3]


def test_cloudflare_transient_server_error_is_retried(tmp_path, monkeypatch):
    import base64
    import httpx
    data = io.BytesIO()
    Image.new('RGB', (100, 200), 'navy').save(data, format='PNG')
    calls = []
    def handle(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(503)
        return httpx.Response(200, json={'success': True, 'result': {'image': base64.b64encode(data.getvalue()).decode()}})
    delays = []
    monkeypatch.setattr(factory_render.time, 'sleep', delays.append)
    original = httpx.Client
    monkeypatch.setattr(httpx, 'Client', lambda **kwargs: original(transport=httpx.MockTransport(handle), **kwargs))
    result = factory_render._generate_comic_art('A phone rings', [('Leo', 0)], {'account_id': 'a' * 32, 'api_token': 'fake'}, tmp_path)
    assert set(result) == {'leo', '__cutaway__'}
    assert len(calls) == 3 and delays == [2]
