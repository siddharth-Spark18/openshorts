"""Durable, single-claim queue for approved social videos."""
import asyncio
import json
from datetime import datetime, timedelta, timezone
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException

import factory_youtube
import factory_instagram
import jobs_db


def now_utc():
    return datetime.now(timezone.utc)


def next_slot(after, times, zone_name):
    """Return the first real local-time slot strictly after the given instant."""
    zone = ZoneInfo(zone_name)
    local_date = after.astimezone(zone).date()
    for offset in range(370):
        day = local_date + timedelta(days=offset)
        for value in times:
            hour, minute = map(int, value.split(':'))
            local = datetime(day.year, day.month, day.day, hour, minute, tzinfo=zone)
            utc = local.astimezone(timezone.utc)
            if utc.astimezone(zone).replace(tzinfo=None) != local.replace(tzinfo=None):
                continue  # This local time is skipped by a daylight-saving transition.
            if utc > after:
                return utc
    raise ValueError('No valid schedule slot found')


def reschedule_pending(con, channel_id, times, zone_name):
    """Keep each pending video's platforms together without touching published posts."""
    if con.execute("select 1 from factory_publish_queue where channel_id=? and status='processing'", (channel_id,)).fetchone():
        raise HTTPException(409, 'Wait for the current upload to finish before changing the schedule.')
    rows = con.execute("select idea_id,revision,min(scheduled_at) as due from factory_publish_queue "
                       "where channel_id=? and status='pending' group by idea_id,revision order by due,idea_id", (channel_id,)).fetchall()
    cursor = now_utc()
    for row in rows:
        cursor = next_slot(cursor, times, zone_name)
        con.execute("update factory_publish_queue set scheduled_at=?,updated_at=? where channel_id=? and idea_id=? and revision=? and status='pending'",
                    (cursor.isoformat(), jobs_db._utcnow(), channel_id, row['idea_id'], row['revision']))


def first_uncovered(con, channel_id, times, zone_name, platforms=('youtube', 'instagram')):
    if not platforms:
        return None
    marks = ','.join('?' for _ in platforms)
    rows = con.execute(f"SELECT DISTINCT scheduled_at FROM factory_publish_queue WHERE channel_id=? "
                       f"AND platform IN ({marks}) AND status IN ('pending','processing') AND scheduled_at>=?",
                       (channel_id, *platforms, now_utc().isoformat()))
    occupied = {datetime.fromisoformat(row[0]) for row in rows}
    cursor = next_slot(now_utc(), times, zone_name)
    while cursor in occupied:
        cursor = next_slot(cursor, times, zone_name)
    return cursor


def hold_overdue_on_connect(channel_id, platform):
    with jobs_db._conn() as con:
        con.execute("UPDATE factory_publish_queue SET status='held',updated_at=? WHERE channel_id=? "
                    "AND platform=? AND status='pending' AND scheduled_at<?",
                    (jobs_db._utcnow(), str(channel_id), platform, now_utc().isoformat()))


def schedule_approved(con, idea_id, revision, root=None, only_platform=None):
    row = con.execute("SELECT i.channel_id,p.daily_target,p.publishing_mode,c.content_type FROM factory_ideas i "
                      "JOIN factory_project_settings p ON p.channel_id=i.channel_id "
                      "JOIN factory_channels c ON c.id=i.channel_id WHERE i.id=?", (idea_id,)).fetchone()
    if not row or row['publishing_mode'] != 'automatic':
        return
    if row['content_type'] == 'gaming_clips':
        only_platform = 'youtube'
    custom = con.execute('select timezone,times_json from factory_project_schedule where channel_id=?', (row['channel_id'],)).fetchone()
    paired_due = None
    if custom:
        existing_pair = con.execute("select min(scheduled_at) from factory_publish_queue where idea_id=? and revision=? and status='pending'", (idea_id, revision)).fetchone()[0]
        if existing_pair:
            paired_due = datetime.fromisoformat(existing_pair)
        else:
            platforms = (only_platform,) if only_platform else ('youtube', 'instagram')
            if root is not None:
                platforms = [platform for platform, connected in (
                    ('youtube', factory_youtube.read_connection(root, row['channel_id']).get('refresh_token')),
                    ('instagram', factory_instagram.connection_active(factory_instagram.read_connection(root, row['channel_id']))))
                    if connected and (not only_platform or platform == only_platform)] or platforms
            paired_due = first_uncovered(con, row['channel_id'], json.loads(custom['times_json']), custom['timezone'], platforms)
    for platform in ((only_platform,) if only_platform else ('youtube', 'instagram')):
        if custom and con.execute("select 1 from factory_publications where idea_id=? and platform=? and status in ('published','preparing','uploading','uncertain')", (idea_id, platform)).fetchone():
            continue
        publication = con.execute('SELECT status FROM factory_publications WHERE idea_id=? AND revision=? AND platform=?',
                                  (idea_id, revision, platform)).fetchone()
        if publication and publication['status'] in {'published', 'preparing', 'uploading', 'uncertain'}:
            continue
        existing = con.execute("SELECT status FROM factory_publish_queue WHERE idea_id=? AND revision=? AND platform=?", (idea_id, revision, platform)).fetchone()
        if existing and existing['status'] != 'cancelled':
            continue
        latest = con.execute("SELECT MAX(CASE WHEN status='published' THEN updated_at ELSE scheduled_at END) AS last FROM factory_publish_queue WHERE channel_id=? AND platform=? AND status IN ('pending','processing','published')", (row['channel_id'], platform)).fetchone()['last']
        due = paired_due if custom else now_utc()
        if latest and not custom:
            due = max(due, datetime.fromisoformat(latest) + timedelta(hours=24 / row['daily_target']))
        con.execute("INSERT INTO factory_publish_queue VALUES (?,?,?,?,?,'pending',NULL,?) "
                    "ON CONFLICT(idea_id,revision,platform) DO UPDATE SET scheduled_at=excluded.scheduled_at,status='pending',error=NULL,updated_at=excluded.updated_at "
                    "WHERE factory_publish_queue.status='cancelled'", (idea_id, revision, row['channel_id'], platform, due.isoformat(), jobs_db._utcnow()))


async def process_next(app, library):
    with jobs_db._conn() as con:
        con.execute('BEGIN IMMEDIATE')
        rows = con.execute("SELECT q.*,p.daily_target,ps.timezone as schedule_timezone FROM factory_publish_queue q "
            "JOIN factory_project_settings p ON p.channel_id=q.channel_id "
            "LEFT JOIN factory_project_schedule ps ON ps.channel_id=q.channel_id "
            "JOIN factory_ideas i ON i.id=q.idea_id AND i.status='approved' "
            "JOIN factory_scripts s ON s.idea_id=i.id AND s.revision=q.revision AND s.status='approved' "
            "JOIN factory_review_queue r ON r.idea_id=i.id AND r.revision=q.revision AND r.status='approved' "
            "WHERE q.status='pending' AND p.publishing_mode='automatic' AND q.scheduled_at<=? "
            "ORDER BY q.scheduled_at", (now_utc().isoformat(),)).fetchall()
        chosen = None
        for row in rows:
            connection = (factory_youtube.read_connection(library.root, row['channel_id']) if row['platform'] == 'youtube'
                          else factory_instagram.read_connection(library.root, row['channel_id']))
            if not (connection.get('refresh_token') if row['platform'] == 'youtube' else factory_instagram.connection_active(connection)):
                continue
            last = con.execute("SELECT MAX(updated_at) AS last FROM factory_publish_queue WHERE channel_id=? AND platform=? AND status='published'", (row['channel_id'], row['platform'])).fetchone()['last']
            if last and not row['schedule_timezone'] and datetime.fromisoformat(last) + timedelta(hours=24 / row['daily_target']) > now_utc():
                continue
            if row['schedule_timezone']:
                zone = ZoneInfo(row['schedule_timezone'])
                today = now_utc().astimezone(zone).date()
                published = con.execute("select p.updated_at from factory_publications p join factory_ideas i on i.id=p.idea_id where i.channel_id=? and p.platform=? and p.status='published'", (row['channel_id'], row['platform'])).fetchall()
                if sum(datetime.fromisoformat(p['updated_at']).astimezone(zone).date() == today for p in published) >= row['daily_target']:
                    override = con.execute("SELECT 1 FROM factory_publish_once_overrides WHERE idea_id=? AND revision=? AND platform=? AND local_date=?",
                                           (row['idea_id'], row['revision'], row['platform'], today.isoformat())).fetchone()
                    if not override:
                        continue
            chosen = row
            break
        if not chosen:
            return False
        con.execute("UPDATE factory_publish_queue SET status='processing',updated_at=? WHERE idea_id=? AND revision=? AND platform=? AND status='pending'",
                    (jobs_db._utcnow(), chosen['idea_id'], chosen['revision'], chosen['platform']))
    try:
        publisher = app.state.factory_youtube_publish if chosen['platform'] == 'youtube' else app.state.factory_instagram_publish
        await publisher(UUID(chosen['idea_id']), chosen['revision'])
        status, error = 'published', None
    except HTTPException as exc:
        if exc.status_code == 503 and getattr(app.state, 'factory_deploy_paused', lambda: False)():
            status, error = 'pending', None
        else:
            status, error = 'failed', str(exc.detail)
    except Exception:
        status, error = 'failed', 'Publishing was interrupted. Check the destination account.'
    with jobs_db._conn() as con:
        con.execute("UPDATE factory_publish_queue SET status=?,error=?,updated_at=? WHERE idea_id=? AND revision=? AND platform=? AND status='processing'",
                    (status, error, jobs_db._utcnow(), chosen['idea_id'], chosen['revision'], chosen['platform']))
    return True


async def worker(app, library, can_run):
    while True:
        if can_run():
            try:
                await process_next(app, library)
            except Exception as exc:
                print(f'Factory queue error: {type(exc).__name__}')
        await asyncio.sleep(30)
