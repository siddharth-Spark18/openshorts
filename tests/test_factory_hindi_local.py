from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

import factory_render
import jobs_db
from owner_workspace import ClipLibrary, install


def test_hindi_project_voice_and_language_persist(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    app = FastAPI()
    install(app, 'password', ClipLibrary(tmp_path / 'library'))
    client = TestClient(app)
    client.post('/owner/login', data={'password': 'password'})
    response = client.post('/api/factory/channels', json={'name': 'Hindi', 'content_type': 'workplace_skits', 'language': 'hi'})
    assert response.status_code == 201
    channel_id = response.json()['id']
    channel = client.get('/api/factory/channels').json()['channels'][0]
    assert channel['settings']['language'] == 'hi'
    assert channel['voice_settings'] == {'provider': 'mithi', 'voice_one': 'charvi', 'voice_two': 'anirban'}
    assert client.put(f'/api/factory/channels/{channel_id}/voice', json={'provider': 'mithi', 'voice_one': 'ahana', 'voice_two': 'nakul'}).status_code == 200
    assert client.put(f'/api/factory/channels/{channel_id}/settings', json={'language': 'hi'}).status_code == 200
    assert client.get('/api/factory/channels').json()['channels'][0]['voice_settings']['voice_one'] == 'ahana'
    assert client.put(f'/api/factory/channels/{channel_id}/settings', json={'language': 'en'}).status_code == 200
    assert client.get('/api/factory/channels').json()['channels'][0]['voice_settings']['provider'] == 'kokoro'


def test_hindi_render_rejects_missing_shaping(tmp_path, monkeypatch):
    monkeypatch.setattr(factory_render.features, 'check_feature', lambda name: False)
    with pytest.raises(factory_render.RenderQualityError, match='RAQM'):
        factory_render.render('Title: छुट्टी\nAsha: मुझे छुट्टी चाहिए।', tmp_path / 'video.mp4')


def test_mithi_voice_gender_matches_portrait():
    voices = {'provider': 'mithi', 'voice_one': 'charvi', 'voice_two': 'anirban'}
    assert factory_render._voice_presentation(voices, 0) == 'woman'
    assert factory_render._voice_presentation(voices, 1) == 'man'


def test_hindi_ideas_and_scripts_use_project_language(tmp_path, monkeypatch):
    import factory_story
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    monkeypatch.setenv('GEMINI_API_KEY', 'example')
    seen = []
    monkeypatch.setattr(factory_story, 'generate_ideas', lambda style, count, key, **kw: seen.append(('ideas', kw)) or ['एक अनोखा रहस्य'])
    monkeypatch.setattr(factory_story, 'generate_script', lambda idea, key, **kw: seen.append(('script', kw)) or 'Asha: यह क्या हुआ?')
    jobs_db.init_db()
    app = FastAPI()
    install(app, 'password', ClipLibrary(tmp_path / 'library'))
    with TestClient(app) as client:
        client.post('/owner/login', data={'password': 'password'})
        project = client.post('/api/factory/channels', json={'name': 'Hindi', 'content_type': 'mystery_stories', 'language': 'hi'}).json()['id']
        idea = client.post(f'/api/factory/channels/{project}/ideas/generate', json={'count': 1}).json()['ideas'][0]['id']
        client.patch(f'/api/factory/ideas/{idea}', json={'status': 'approved'})
        assert client.post(f'/api/factory/ideas/{idea}/script').status_code == 200
    assert seen == [('ideas', {'content_type': 'mystery_stories', 'language': 'hi'}), ('script', {'content_type': 'mystery_stories', 'language': 'hi'})]


def test_hindi_skips_english_phoneme_recognizer(monkeypatch):
    monkeypatch.setattr(factory_render, '_speech_poses', lambda path, frames_per_second: [0, 1, 0])
    monkeypatch.setattr(factory_render.shutil, 'which', lambda _: pytest.fail('Hindi should not invoke Rhubarb'))
    assert factory_render._lip_sync_poses('audio.wav', 'मुझे छुट्टी चाहिए।') == [0, 2, 0]
