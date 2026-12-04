import time
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import factory_instagram
import jobs_db
from owner_workspace import ClipLibrary, install


@pytest.fixture(autouse=True)
def configured_instagram_urls(monkeypatch):
    monkeypatch.setenv('INSTAGRAM_OAUTH_REDIRECT_URI', 'https://workspace.example/api/factory/instagram/callback')
    monkeypatch.setenv('FACTORY_PUBLIC_SITE_URL', 'https://workspace.example')


def test_unified_login_uses_assigned_instagram_account(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    monkeypatch.setenv('INSTAGRAM_APP_ID', '123')
    monkeypatch.setenv('INSTAGRAM_APP_SECRET', 'secret')
    monkeypatch.setenv('INSTAGRAM_CONFIG_ID', '456')
    jobs_db.init_db()
    library = ClipLibrary(tmp_path / 'library')
    app = FastAPI()
    install(app, 'password', library)
    client_type = httpx.AsyncClient

    def fake_http(**kwargs):
        def handle(request):
            assert request.url.host == 'graph.facebook.com'
            if request.url.path.endswith('/oauth/access_token'):
                assert request.url.params['redirect_uri'] == factory_instagram.redirect_uri()
                return httpx.Response(200, json={'access_token': 'private-token'})
            assert request.headers['authorization'] == 'Bearer private-token'
            if request.url.path.endswith('/assigned_instagram_accounts'):
                return httpx.Response(200, json={'data': [{'id': '100', 'username': 'office'}]})
            return httpx.Response(200, json={'client_business_id': '200'})
        return client_type(transport=httpx.MockTransport(handle), **kwargs)

    monkeypatch.setattr(factory_instagram.httpx, 'AsyncClient', fake_http)
    client = TestClient(app, follow_redirects=False)
    client.post('/owner/login', data={'password': 'password'})
    project = client.post('/api/factory/channels', json={'name': 'Office', 'content_type': 'workplace_skits'}).json()['id']
    auth = client.get(f'/api/factory/channels/{project}/instagram/connect')
    url = urlparse(auth.headers['location'])
    params = parse_qs(url.query)
    assert url.netloc == 'www.facebook.com' and params['config_id'] == ['456']
    assert client.get('/api/factory/instagram/callback', params={'state': params['state'][0], 'code': 'abc'}).status_code == 303
    connection = factory_instagram.read_connection(library.root, project)
    assert connection['user_id'] == '100' and connection['client_business_id'] == '200'
    assert factory_instagram.connection_active(connection)
    assert client.get('/api/factory/channels').json()['channels'][0]['connections']['instagram']['connected']


def test_instagram_connection_is_scoped_and_tokens_are_private(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    monkeypatch.setenv('INSTAGRAM_APP_ID', '123')
    monkeypatch.setenv('INSTAGRAM_APP_SECRET', 'secret')
    jobs_db.init_db()
    library = ClipLibrary(tmp_path / 'library')
    app = FastAPI()
    install(app, 'password', library)
    client_type = httpx.AsyncClient
    def fake_http(**kwargs):
        def handle(request):
            if request.url.host == 'api.instagram.com':
                return httpx.Response(200, json={'access_token': 'short', 'user_id': '100'})
            if request.url.path == '/access_token':
                return httpx.Response(200, json={'access_token': 'private-token', 'expires_in': 5184000})
            assert request.headers['authorization'] == 'Bearer private-token'
            return httpx.Response(200, json={'user_id': '100', 'username': 'office', 'account_type': 'BUSINESS'})
        return client_type(transport=httpx.MockTransport(handle), **kwargs)
    monkeypatch.setattr(factory_instagram.httpx, 'AsyncClient', fake_http)
    client = TestClient(app, follow_redirects=False)
    client.post('/owner/login', data={'password': 'password'})
    project = client.post('/api/factory/channels', json={'name': 'Office', 'content_type': 'workplace_skits'}).json()['id']
    auth = client.get(f'/api/factory/channels/{project}/instagram/connect')
    state = parse_qs(urlparse(auth.headers['location']).query)['state'][0]
    callback = client.get('/api/factory/instagram/callback', params={'state': state, 'code': 'abc'})
    assert callback.status_code == 303
    assert callback.headers['location'] == f'/#app?tab=factory&project={project}&view=settings'
    assert client.get('/api/factory/instagram/callback', params={'state': state, 'code': 'abc'}).status_code == 400
    result = client.get('/api/factory/channels').json()
    assert result['channels'][0]['connections']['instagram']['username'] == 'office'
    assert 'private-token' not in str(result)
    assert (library.root / '.instagram-connections' / f'{project}.json').stat().st_mode & 0o077 == 0


@pytest.mark.parametrize('unified', [False, True])
def test_instagram_publish_uses_expiring_media_grant_and_prevents_duplicates(tmp_path, monkeypatch, unified):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    library = ClipLibrary(tmp_path / 'library')
    app = FastAPI()
    install(app, 'password', library)
    client = TestClient(app, follow_redirects=False)
    client.post('/owner/login', data={'password': 'password'})
    project = client.post('/api/factory/channels', json={'name': 'Office', 'content_type': 'workplace_skits'}).json()['id']
    idea = client.post(f'/api/factory/channels/{project}/ideas', json={'idea': 'A funny meeting'}).json()['id']
    with jobs_db._conn() as con:
        con.execute("UPDATE factory_ideas SET status='approved' WHERE id=?", (idea,))
        con.execute("INSERT INTO factory_scripts VALUES (?, 'Boss: Hello.', 'approved', 2, 'now')", (idea,))
        con.execute("INSERT INTO factory_renders VALUES (?,2,'now')", (idea,))
        con.execute("INSERT INTO factory_review_queue VALUES (?,2,'approved','now')", (idea,))
    video = library.root / 'factory' / idea / '2.mp4'
    video.parent.mkdir(parents=True)
    video.write_bytes(b'video')
    factory_instagram.write_connection(library.root, project, {'access_token': 'private', 'user_id': '100',
        'auth_mode': 'unified' if unified else 'legacy', 'issued_at': time.time(),
        'expires_at': None if unified else time.time() + 30 * 86400})
    client_type, media_urls = httpx.AsyncClient, []
    def fake_http(**kwargs):
        def handle(request):
            assert request.url.host == ('graph.facebook.com' if unified else 'graph.instagram.com')
            if request.url.path.endswith('/media'):
                import json
                media_urls.append(json.loads(request.content)['video_url'])
                with jobs_db._conn() as con:
                    assert con.execute('SELECT COUNT(*) AS n FROM factory_media_grants').fetchone()['n'] == 1
                return httpx.Response(200, json={'id': '101'})
            if request.method == 'GET':
                return httpx.Response(200, json={'status_code': 'FINISHED'})
            return httpx.Response(200, json={'id': '102'})
        return client_type(transport=httpx.MockTransport(handle), **kwargs)
    monkeypatch.setattr(factory_instagram.httpx, 'AsyncClient', fake_http)
    endpoint = f'/api/factory/ideas/{idea}/instagram/publish'
    assert client.post(endpoint).json()['media_id'] == '102'
    assert client.post(endpoint).status_code == 409
    assert client.get(urlparse(media_urls[0]).path).status_code == 404
    with jobs_db._conn() as con:
        assert con.execute('SELECT COUNT(*) AS n FROM factory_media_grants').fetchone()['n'] == 0
