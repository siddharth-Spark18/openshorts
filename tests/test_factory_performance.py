import asyncio
import json
from uuid import uuid4

import factory_performance
import jobs_db
import pytest
from fastapi import HTTPException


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


def test_analytics_is_optional_and_preserves_missing_results(tmp_path, monkeypatch):
    calls = []
    class Response:
        def __init__(self, data): self.data = data
        def raise_for_status(self): pass
        def json(self): return self.data
    class Client:
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def post(self, url, **kwargs): return Response({'access_token': 'access'})
        async def get(self, url, **kwargs):
            calls.append(kwargs['params'])
            return Response({'rows': [[12.5, 19, 54.2, 36, 2]]})
    monkeypatch.setattr(factory_performance.httpx, 'AsyncClient', Client)
    monkeypatch.setattr(factory_performance.factory_youtube, 'credentials', lambda: ('client', 'secret'))
    monkeypatch.setattr(factory_performance.factory_youtube, 'read_connection', lambda *args: {'refresh_token': 'refresh'})
    assert asyncio.run(factory_performance._youtube_analytics(tmp_path, uuid4(), ['abc'])) == {}
    monkeypatch.setattr(factory_performance.factory_youtube, 'read_connection', lambda *args: {'refresh_token': 'refresh', 'scopes': [factory_performance.factory_youtube.ANALYTICS_SCOPE]})
    result = asyncio.run(factory_performance._youtube_analytics(tmp_path, uuid4(), ['abc']))
    assert result['abc']['average_percentage'] == 54.2
    assert result['abc']['subscribers_gained'] == 2
    assert 'subscribersGained' in calls[0]['metrics'].split(',')
    assert calls[0]['filters'] == 'video==abc'


def test_feedback_requires_three_videos_with_enough_views(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    project = str(uuid4())
    with jobs_db._conn() as con:
        con.execute("INSERT INTO factory_channels VALUES (?,?,'workplace_skits',?)", (project, 'Office', '2026-01-01'))
        for n in range(3):
            idea = str(uuid4())
            con.execute("INSERT INTO factory_ideas VALUES (?,?,?,'approved',?,?)", (idea, project, f'Idea {n}', '2026-01-01', '2026-01-01'))
            con.execute("INSERT INTO factory_publications VALUES (?,1,'youtube','published',?,NULL,?)", (idea, str(n), '2026-01-01'))
            con.execute("INSERT INTO factory_performance_snapshots VALUES (?,1,'youtube',?,?)", (idea, json.dumps({'views': 100, 'likes': n + 1, 'comments': 0}), jobs_db._utcnow()))
    assert factory_performance.feedback(project) == ['Idea 2', 'Idea 1', 'Idea 0']


def test_retention_requires_ownership_and_analytics_permission(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    project, idea = str(uuid4()), str(uuid4())
    with jobs_db._conn() as con:
        con.execute("INSERT INTO factory_channels VALUES (?,?,'workplace_skits',?)", (project, 'Office', '2026-01-01'))
        con.execute("INSERT INTO factory_ideas VALUES (?,?,?,'approved',?,?)", (idea, project, 'Meeting', '2026-01-01', '2026-01-01'))
        con.execute("INSERT INTO factory_publications VALUES (?,1,'youtube','published','abc',NULL,?)", (idea, '2026-01-01'))
    monkeypatch.setattr(factory_performance.factory_youtube, 'read_connection', lambda *args: {})
    with pytest.raises(HTTPException) as missing_scope:
        asyncio.run(factory_performance.youtube_retention(tmp_path, project, idea, 1))
    assert missing_scope.value.status_code == 409
    with pytest.raises(HTTPException) as wrong_project:
        asyncio.run(factory_performance.youtube_retention(tmp_path, uuid4(), idea, 1))
    assert wrong_project.value.status_code == 404


def test_feedback_uses_watch_percentage_only_when_all_videos_have_it(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    project = str(uuid4())
    ideas = []
    with jobs_db._conn() as con:
        con.execute("INSERT INTO factory_channels VALUES (?,?,'mystery_stories',?)", (project, 'Mystery', '2026-01-01'))
        for n, (likes, watched) in enumerate([(30, 10), (20, 90), (10, 80), (5, 70)]):
            idea = str(uuid4()); ideas.append(idea)
            con.execute("INSERT INTO factory_ideas VALUES (?,?,?,'approved',?,?)", (idea, project, f'Idea {n}', '2026-01-01', '2026-01-01'))
            con.execute("INSERT INTO factory_publications VALUES (?,1,'youtube','published',?,NULL,?)", (idea, str(n), '2026-01-01'))
            con.execute("INSERT INTO factory_performance_snapshots VALUES (?,1,'youtube',?,?)", (idea, json.dumps({'views': 100, 'likes': likes, 'comments': 0, 'average_percentage': watched}), jobs_db._utcnow()))
    assert factory_performance.feedback(project)[0] == 'Idea 1'
    with jobs_db._conn() as con:
        con.execute("UPDATE factory_performance_snapshots SET metrics_json=? WHERE idea_id=?", (json.dumps({'views': 100, 'likes': 30, 'comments': 0}), ideas[0]))
    assert factory_performance.feedback(project)[0] == 'Idea 0'
