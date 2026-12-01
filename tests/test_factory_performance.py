import asyncio
from uuid import uuid4

import factory_performance
import jobs_db


def test_youtube_metrics_use_project_connection(monkeypatch, tmp_path):
    calls = []
    class Response:
        def __init__(self, data): self.data = data
        def raise_for_status(self): pass
        def json(self): return self.data
    class Client:
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def post(self, url, **kwargs):
            calls.append((url, kwargs))
            return Response({'access_token': 'access'})
        async def get(self, url, **kwargs):
            calls.append((url, kwargs))
            return Response({'items': [{'id': 'abc', 'statistics': {'viewCount': '23', 'likeCount': '5'}}]})
    monkeypatch.setattr(factory_performance.httpx, 'AsyncClient', Client)
    monkeypatch.setattr(factory_performance.factory_youtube, 'read_connection', lambda *args: {'refresh_token': 'refresh'})
    monkeypatch.setattr(factory_performance.factory_youtube, 'credentials', lambda: ('client', 'secret'))
    result = asyncio.run(factory_performance._youtube(tmp_path, str(uuid4()), ['abc']))
    assert result == {'abc': {'views': '23', 'likes': '5', 'comments': None}}
    assert calls[1][1]['params'] == {'part': 'statistics', 'id': 'abc'}


def test_performance_keeps_platform_failures_separate(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    project, idea = str(uuid4()), str(uuid4())
    with jobs_db._conn() as con:
        con.execute("INSERT INTO factory_channels VALUES (?,?,'workplace_skits',?)", (project, 'Office', '2026-01-01'))
        con.execute("INSERT INTO factory_ideas VALUES (?,?,?,'approved',?,?)", (idea, project, 'A meeting', '2026-01-01', '2026-01-01'))
        con.execute("INSERT INTO factory_publications VALUES (?,1,'youtube','published','yt1',NULL,?)", (idea, '2026-01-01'))
        con.execute("INSERT INTO factory_publications VALUES (?,1,'instagram','published','123',NULL,?)", (idea, '2026-01-01'))
    async def youtube(root, channel, ids):
        assert ids == ['yt1']
        return {'yt1': {'views': '45', 'likes': '3', 'comments': None}}
    async def instagram(root, channel, ids):
        raise RuntimeError('unavailable')
    monkeypatch.setattr(factory_performance, '_youtube', youtube)
    monkeypatch.setattr(factory_performance, '_instagram', instagram)
    result = asyncio.run(factory_performance.fetch(tmp_path, project))
    by_platform = {row['platform']: row for row in result['publications']}
    assert by_platform['youtube']['metrics']['views'] == '45'
    assert by_platform['instagram']['metrics'] is None
    assert 'instagram' in result['errors'] and 'youtube' not in result['errors']
