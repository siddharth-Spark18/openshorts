"""Fetch basic, current metrics for videos published by a factory project."""
import asyncio
import json
import re
from datetime import datetime, timezone

import httpx

import factory_instagram
import factory_youtube
import jobs_db

ANALYTICS_URL = 'https://youtubeanalytics.googleapis.com/v2/reports'


async def _youtube(root, channel_id, ids):
    if not ids:
        return {}
    connection = factory_youtube.read_connection(root, channel_id)
    client_id, secret = factory_youtube.credentials()
    if not connection.get('refresh_token') or not client_id or not secret:
        raise ValueError('Reconnect YouTube to see its metrics.')
    async with httpx.AsyncClient(timeout=20) as http:
        token = await http.post(factory_youtube.TOKEN_URL, data={'client_id': client_id, 'client_secret': secret,
            'refresh_token': connection['refresh_token'], 'grant_type': 'refresh_token'})
        token.raise_for_status()
        response = await http.get('https://www.googleapis.com/youtube/v3/videos',
            params={'part': 'statistics', 'id': ','.join(ids)},
            headers={'Authorization': 'Bearer ' + token.json()['access_token']})
        response.raise_for_status()
        return {item['id']: {'views': item.get('statistics', {}).get('viewCount'),
                             'likes': item.get('statistics', {}).get('likeCount'),
                             'comments': item.get('statistics', {}).get('commentCount')}
                for item in response.json().get('items', [])}


async def _instagram(root, channel_id, ids):
    if not ids:
        return {}
    connection = factory_instagram.read_connection(root, channel_id)
    if not factory_instagram.connection_active(connection):
        raise ValueError('Reconnect Instagram to see its metrics.')
    host = 'graph.facebook.com/v27.0' if connection.get('auth_mode') == 'unified' else 'graph.instagram.com'
    async with httpx.AsyncClient(timeout=20) as http:
        limit = asyncio.Semaphore(5)
        async def load(media_id):
            if not media_id.isdigit():
                return media_id, None
            async with limit:
                response = await http.get(f'https://{host}/{media_id}', params={'fields': 'like_count,comments_count'},
                                          headers={'Authorization': 'Bearer ' + connection['access_token']})
                response.raise_for_status()
                data = response.json()
                metrics = {'likes': data.get('like_count'), 'comments': data.get('comments_count')}
                try:
                    insights = await http.get(f'https://{host}/{media_id}/insights',
                        params={'metric': 'views,reach,shares,saved'},
                        headers={'Authorization': 'Bearer ' + connection['access_token']})
                    insights.raise_for_status()
                    for item in insights.json().get('data', []):
                        values = item.get('values') or []
                        if values and isinstance(values[0].get('value'), (int, float)):
                            metrics[item['name']] = values[0]['value']
                except httpx.HTTPError:
                    pass  # Basic metrics remain available with limited permissions.
                return media_id, metrics
        pairs = await asyncio.gather(*(load(media_id) for media_id in ids), return_exceptions=True)
    if pairs and all(isinstance(pair, BaseException) for pair in pairs):
        raise ValueError('Instagram metrics are unavailable.')
    return {pair[0]: pair[1] for pair in pairs if isinstance(pair, tuple) and pair[1] is not None}


async def _youtube_analytics(root, channel_id, ids):
    """Fetch per-video watch metrics only when the owner has granted access."""
    connection = factory_youtube.read_connection(root, channel_id)
    if not ids or factory_youtube.ANALYTICS_SCOPE not in connection.get('scopes', []):
        return {}
    client_id, secret = factory_youtube.credentials()
    async with httpx.AsyncClient(timeout=15) as http:
        token = await http.post(factory_youtube.TOKEN_URL, data={'client_id': client_id, 'client_secret': secret,
            'refresh_token': connection['refresh_token'], 'grant_type': 'refresh_token'})
        token.raise_for_status()
        headers = {'Authorization': 'Bearer ' + token.json()['access_token']}
        limit = asyncio.Semaphore(4)
        async def load(video_id):
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', video_id):
                return video_id, None
            async with limit:
                response = await http.get(ANALYTICS_URL, headers=headers, params={
                    'ids': 'channel==MINE', 'startDate': '2005-01-01',
                    'endDate': datetime.now(timezone.utc).date().isoformat(),
                    'metrics': 'estimatedMinutesWatched,averageViewDuration,averageViewPercentage,engagedViews,subscribersGained',
                    'filters': 'video==' + video_id})
                response.raise_for_status()
                rows = response.json().get('rows', [])
                if not rows:
                    return video_id, None
                values = rows[0]
                return video_id, dict(zip(('watch_minutes', 'average_seconds', 'average_percentage', 'engaged_views', 'subscribers_gained'), values))
        pairs = await asyncio.gather(*(load(video_id) for video_id in ids[:20]), return_exceptions=True)
    if pairs and all(isinstance(pair, BaseException) for pair in pairs):
        raise ValueError('YouTube Analytics is unavailable.')
    return {pair[0]: pair[1] for pair in pairs if isinstance(pair, tuple) and pair[1] is not None}


async def youtube_retention(root, channel_id, idea_id, revision):
    """Return the audience watch ratio for a single owned publication."""
    from fastapi import HTTPException
    with jobs_db._conn() as con:
        row = con.execute("SELECT p.remote_id FROM factory_publications p JOIN factory_ideas i ON i.id=p.idea_id "
            "WHERE i.channel_id=? AND p.idea_id=? AND p.revision=? AND p.platform='youtube' AND p.status='published'",
            (str(channel_id), str(idea_id), revision)).fetchone()
    if not row or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', row['remote_id'] or ''):
        raise HTTPException(404, 'Published YouTube video not found.')
    connection = factory_youtube.read_connection(root, channel_id)
    if factory_youtube.ANALYTICS_SCOPE not in connection.get('scopes', []):
        raise HTTPException(409, 'Connect YouTube Analytics to view retention.')
    client_id, secret = factory_youtube.credentials()
    try:
        async with httpx.AsyncClient(timeout=20) as http:
            token = await http.post(factory_youtube.TOKEN_URL, data={'client_id': client_id, 'client_secret': secret,
                'refresh_token': connection['refresh_token'], 'grant_type': 'refresh_token'})
            token.raise_for_status()
            response = await http.get(ANALYTICS_URL, headers={'Authorization': 'Bearer ' + token.json()['access_token']},
                params={'ids': 'channel==MINE', 'startDate': '2005-01-01',
                        'endDate': datetime.now(timezone.utc).date().isoformat(),
                        'metrics': 'audienceWatchRatio', 'dimensions': 'elapsedVideoTimeRatio',
                        'filters': 'video==' + row['remote_id']})
            response.raise_for_status()
            points = [{'position': float(r[0]), 'ratio': float(r[1])} for r in response.json().get('rows', []) if len(r) >= 2]
            return {'points': points}
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(502, 'Retention data is unavailable. Check Analytics access or try again later.') from exc


def observation_window(published, observed):
    try:
        age = (observed - datetime.fromisoformat(published)).total_seconds() / 3600
    except (ValueError, TypeError):
        return None
    return next((hours for hours in (24, 168) if hours <= age < hours + 2), None)


async def collect_windows(root):
    while True:
        try:
            now = datetime.now(timezone.utc)
            with jobs_db._conn() as con:
                rows = con.execute("SELECT i.channel_id,p.updated_at,p.idea_id,p.platform,p.revision "
                    "FROM factory_publications p JOIN factory_ideas i ON i.id=p.idea_id "
                    "WHERE p.status='published' AND julianday(p.updated_at)>julianday('now','-8 days')").fetchall()
                due = {}
                for row in rows:
                    hours = observation_window(row['updated_at'], now)
                    if hours and not con.execute('SELECT 1 FROM factory_performance_windows WHERE idea_id=? AND revision=? AND platform=? AND hours=?',
                        (row['idea_id'], row['revision'], row['platform'], hours)).fetchone():
                        due.setdefault(row['channel_id'], set()).add(row['idea_id'])
            for channel_id, ideas in due.items():
                await fetch(root, channel_id, due_ideas=ideas)
        except Exception as exc:
            print(f'Performance observation unavailable: {type(exc).__name__}')
        await asyncio.sleep(1800)


async def fetch(root, channel_id, *, due_ideas=None):
    recent = "ORDER BY p.updated_at DESC LIMIT 50"
    params = [str(channel_id)]
    if due_ideas:
        recent = "AND p.idea_id IN (" + ','.join('?' for _ in due_ideas) + ")"
        params.extend(due_ideas)
    with jobs_db._conn() as con:
        rows = [dict(row) for row in con.execute(
            "SELECT p.idea_id,p.revision,p.platform,p.remote_id,p.updated_at,i.idea "
            "FROM factory_publications p JOIN factory_ideas i ON i.id=p.idea_id "
            "WHERE i.channel_id=? AND p.status='published' AND p.remote_id IS NOT NULL "
            + recent, params)]
    ids = {platform: list(dict.fromkeys(str(r['remote_id']) for r in rows if r['platform'] == platform))
           for platform in ('youtube', 'instagram')}
    results = await asyncio.gather(_youtube(root, channel_id, ids['youtube']),
                                   _instagram(root, channel_id, ids['instagram']),
                                   _youtube_analytics(root, channel_id, ids['youtube']), return_exceptions=True)
    errors, metrics = {}, {}
    for platform, result in zip(('youtube', 'instagram', 'youtube_analytics'), results):
        if isinstance(result, BaseException):
            errors[platform] = ('Could not load YouTube Analytics. Check that the API is enabled and the channel has granted analytics access.'
                                if platform == 'youtube_analytics' else
                                f'Could not load {platform.title()} metrics. Check the account connection and permissions.')
            metrics[platform] = {}
        else:
            metrics[platform] = result
    for row in rows:
        row['metrics'] = metrics.get(row['platform'], {}).get(str(row['remote_id']))
        if row['platform'] == 'youtube' and row['metrics'] is not None:
            row['metrics'].update(metrics['youtube_analytics'].get(str(row['remote_id']), {}))
    with jobs_db._conn() as con:
        for row in rows:
            observed = datetime.now(timezone.utc)
            hours = observation_window(row['updated_at'], observed)
            key = (row['idea_id'], row['revision'], row['platform'])
            if hours and row['metrics']:
                con.execute('INSERT OR IGNORE INTO factory_performance_windows VALUES (?,?,?,?,?,?)',
                            (*key, hours, observed.isoformat(), json.dumps(row['metrics'])))
            row['windows'] = {str(r['hours']): {'observed_at': r['observed_at'], 'metrics': json.loads(r['metrics_json'])}
                for r in con.execute('SELECT * FROM factory_performance_windows WHERE idea_id=? AND revision=? AND platform=?', key)}
            if row['metrics'] is not None:
                con.execute('INSERT INTO factory_performance_snapshots VALUES (?,?,?,?,?) '
                            'ON CONFLICT(idea_id,revision,platform) DO UPDATE SET metrics_json=excluded.metrics_json,observed_at=excluded.observed_at',
                            (row['idea_id'], row['revision'], row['platform'], json.dumps(row['metrics']), jobs_db._utcnow()))
    return {'publications': rows, 'errors': errors}


def feedback(channel_id):
    """Suggest previously engaging ideas; use watch data only when comparable."""
    with jobs_db._conn() as con:
        rows = con.execute("SELECT i.id,i.idea,s.metrics_json FROM factory_performance_snapshots s "
                           "JOIN factory_ideas i ON i.id=s.idea_id "
                           "JOIN factory_publications p ON p.idea_id=s.idea_id AND p.revision=s.revision AND p.platform=s.platform "
                           "WHERE i.channel_id=? AND s.platform='youtube' AND p.status='published' "
                           "AND s.observed_at>=datetime('now','-30 days') ORDER BY s.observed_at DESC LIMIT 50", (str(channel_id),)).fetchall()
        cohort = con.execute("SELECT i.id,i.idea,w.metrics_json FROM factory_performance_windows w "
            "JOIN factory_ideas i ON i.id=w.idea_id JOIN factory_publications p ON p.idea_id=w.idea_id AND p.platform=w.platform AND p.revision=w.revision "
            "WHERE i.channel_id=? AND w.hours=24 AND w.platform='youtube' AND p.status='published' AND w.observed_at>=datetime('now','-30 days') "
            "AND CAST(json_extract(w.metrics_json,'$.views') AS INTEGER)>=50 ORDER BY w.observed_at DESC LIMIT 50", (str(channel_id),)).fetchall()
        if len(cohort) >= 3:
            rows = cohort
    eligible, seen = [], set()
    for row in rows:
        try:
            data = json.loads(row['metrics_json'])
            if row['id'] in seen or data.get('likes') is None or data.get('comments') is None:
                continue
            views = int(data.get('views') or 0)
            if views < 50:
                continue
            seen.add(row['id'])
            engagement = (int(data['likes']) + int(data['comments'])) / views
            watch = data.get('average_percentage')
            try:
                watch = float(watch) if watch is not None else None
                if watch is not None and not 0 <= watch <= 1000:
                    watch = None
            except (ValueError, TypeError):
                watch = None
            eligible.append((engagement, watch, row['idea']))
        except (ValueError, TypeError, json.JSONDecodeError):
            continue
    if len(eligible) < 3:
        return []
    # Compare like with like: sparse Analytics data must never rank a video
    # with missing watch data as if its watch percentage were zero.
    if all(watch is not None for _, watch, _ in eligible):
        ordered = []
        for engagement, watch, idea in eligible:
            engagement_rank = sum(other[0] < engagement for other in eligible) / max(1, len(eligible) - 1)
            watch_rank = sum(other[1] < watch for other in eligible) / max(1, len(eligible) - 1)
            ordered.append(((engagement_rank + watch_rank) / 2, engagement, idea))
        return [idea for _, _, idea in sorted(ordered, reverse=True)[:3]]
    return [idea for _, _, idea in sorted(eligible, key=lambda row: row[0], reverse=True)[:3]]
