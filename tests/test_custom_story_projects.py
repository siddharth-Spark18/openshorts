from types import SimpleNamespace
import base64
import io

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

import drive_connection
import factory_metadata
import factory_render
import factory_story
import factory_youtube
import jobs_db
from owner_workspace import ClipLibrary, install


def test_custom_story_project_preserves_direction(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    app = FastAPI()
    install(app, 'password', ClipLibrary(tmp_path / 'library'))
    client = TestClient(app)
    client.post('/owner/login', data={'password': 'password'})
    response = client.post('/api/factory/channels', json={
        'name': 'Family stories', 'content_type': 'custom_stories',
        'style': 'Hindi family dramas with warm watercolor artwork',
        'visual_style': 'motion_comic', 'language': 'hi',
    })
    assert response.status_code == 201
    project = client.get('/api/factory/channels', params={'project': response.json()['id']}).json()['channels'][0]
    assert project['settings']['style'] == 'Hindi family dramas with warm watercolor artwork'
    assert project['settings']['visual_style'] == 'motion_comic'
    assert project['settings']['language'] == 'hi'


def test_custom_story_prompts_follow_project_direction(monkeypatch):
    calls = []
    def generate_content(**kwargs):
        calls.append(kwargs['contents'])
        if len(calls) == 1:
            return SimpleNamespace(text='["Two siblings discover an old letter"]')
        return SimpleNamespace(text='Title: Letter\nA: Look.\nB: It is a letter.')
    client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content), close=lambda: None)
    monkeypatch.setattr(factory_story.genai, 'Client', lambda **kwargs: client)
    direction = 'Warm watercolor family drama'
    ideas = factory_story.generate_ideas(direction, 1, 'key', content_type='custom_stories')
    factory_story.generate_script(ideas[0] + '\n' + direction, 'key', content_type='custom_stories')
    assert direction in calls[0] and direction in calls[1]
    assert '[Visual:' in calls[1]
    assert 'workplace comedy' not in calls[0]
    assert 'mystery' not in calls[1].lower()
    assert 'workplace' not in factory_metadata._fallback('Title: Letter', 'youtube', 'custom_stories')['description']


def test_oauth_callbacks_use_localhost_or_explicit_setting(monkeypatch):
    monkeypatch.delenv('DRIVE_OAUTH_REDIRECT_URI', raising=False)
    monkeypatch.delenv('YOUTUBE_OAUTH_REDIRECT_URI', raising=False)
    assert drive_connection.redirect_uri() == 'http://localhost:5175/api/drive/callback'
    assert factory_youtube.redirect_uri() == 'http://localhost:5175/api/factory/youtube/callback'
    monkeypatch.setenv('DRIVE_OAUTH_REDIRECT_URI', 'https://example.com/api/drive/callback')
    assert drive_connection.redirect_uri() == 'https://example.com/api/drive/callback'


def test_custom_artwork_uses_generated_visual_direction(tmp_path, monkeypatch):
    encoded = io.BytesIO()
    Image.new('RGB', (64, 64), 'white').save(encoded, format='JPEG')
    prompts = []
    original_client = httpx.Client

    def client(**kwargs):
        def handle(request):
            import json
            prompts.append(json.loads(request.content)['prompt'])
            return httpx.Response(200, json={'success': True, 'result': {'image': base64.b64encode(encoded.getvalue()).decode()}})
        return original_client(transport=httpx.MockTransport(handle), **kwargs)

    monkeypatch.setattr(httpx, 'Client', client)
    script = '[Setting: A sunny garden]\n[Clue: A letter]\n[Visual: Warm watercolor with soft pastel colors]\nA: Look at this.'
    factory_render._generate_comic_art(script, [('A', 0)], {'account_id': 'a' * 32, 'api_token': 'token'},
                                       tmp_path / 'art', content_type='custom_stories')
    assert all('Warm watercolor with soft pastel colors' in prompt for prompt in prompts)
    assert all('moody mystery' not in prompt for prompt in prompts)
