"""Fetch basic, current metrics for videos published by a factory project."""
import asyncio

import httpx

import factory_instagram
import factory_youtube
import jobs_db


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
                return media_id, {'likes': data.get('like_count'), 'comments': data.get('comments_count')}
        pairs = await asyncio.gather(*(load(media_id) for media_id in ids), return_exceptions=True)
    if pairs and all(isinstance(pair, BaseException) for pair in pairs):
        raise ValueError('Instagram metrics are unavailable.')
    return {pair[0]: pair[1] for pair in pairs if isinstance(pair, tuple) and pair[1] is not None}


async def fetch(root, channel_id):
    with jobs_db._conn() as con:
        rows = [dict(row) for row in con.execute(
            "SELECT p.idea_id,p.revision,p.platform,p.remote_id,p.updated_at,i.idea "
            "FROM factory_publications p JOIN factory_ideas i ON i.id=p.idea_id "
            "WHERE i.channel_id=? AND p.status='published' AND p.remote_id IS NOT NULL "
            "ORDER BY p.updated_at DESC LIMIT 50", (str(channel_id),))]
    ids = {platform: list(dict.fromkeys(str(r['remote_id']) for r in rows if r['platform'] == platform))
           for platform in ('youtube', 'instagram')}
    results = await asyncio.gather(_youtube(root, channel_id, ids['youtube']),
                                   _instagram(root, channel_id, ids['instagram']), return_exceptions=True)
    errors, metrics = {}, {}
    for platform, result in zip(('youtube', 'instagram'), results):
        if isinstance(result, BaseException):
            errors[platform] = f'Could not load {platform.title()} metrics. Check the account connection and permissions.'
            metrics[platform] = {}
        else:
            metrics[platform] = result
    for row in rows:
        row['metrics'] = metrics.get(row['platform'], {}).get(str(row['remote_id']))
    return {'publications': rows, 'errors': errors}
