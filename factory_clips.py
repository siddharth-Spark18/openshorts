"""Durable YouTube source ingestion for gaming projects."""
import asyncio
import json
import math
import re
import shutil
import time
from pathlib import Path
from uuid import UUID, uuid4, uuid5, NAMESPACE_URL

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import jobs_db
import factory_schedule
from source_automation import video_id_from_url


class Sources(BaseModel):
    urls: list[str]
    min_score: float = 75


def install(app, library):
    @app.post('/api/factory/channels/{channel_id}/clip-sources')
    def submit(channel_id: UUID, body: Sources):
        if not math.isfinite(body.min_score) or not 0 <= body.min_score <= 100 or not 1 <= len(body.urls) <= 100:
            raise HTTPException(400, 'Choose a score from 0 to 100 and provide 1 to 100 YouTube URLs.')
        ids = [video_id_from_url(url.strip()) for url in body.urls]
        if any(not vid or not re.fullmatch(r'[A-Za-z0-9_-]{11}', vid) for vid in ids):
            raise HTTPException(400, 'One or more YouTube video URLs are invalid.')
        now = jobs_db._utcnow()
        with jobs_db._conn() as con:
            con.execute('BEGIN IMMEDIATE')
            row = con.execute('SELECT content_type FROM factory_channels WHERE id=?', (str(channel_id),)).fetchone()
            if not row or row['content_type'] != 'gaming_clips':
                raise HTTPException(404, 'Gaming project not found.')
            count = 0
            for video_id in dict.fromkeys(ids):
                cursor = con.execute("INSERT OR IGNORE INTO factory_clip_sources VALUES (?,?,?,?, 'pending',NULL,?)",
                                     (str(channel_id), video_id, str(uuid4()), body.min_score, now))
                count += cursor.rowcount
        return {'added': count, 'duplicates': len(ids) - count}

    @app.get('/api/factory/channels/{channel_id}/clip-sources')
    def list_sources(channel_id: UUID):
        with jobs_db._conn() as con:
            rows = con.execute('SELECT video_id,job_id,min_score,status,error,updated_at FROM factory_clip_sources WHERE channel_id=? ORDER BY updated_at DESC', (str(channel_id),)).fetchall()
        return {'sources': [dict(row) for row in rows]}

    @app.post('/api/factory/channels/{channel_id}/clip-sources/{video_id}/retry')
    def retry(channel_id: UUID, video_id: str):
        with jobs_db._conn() as con:
            # A fresh job avoids replaying a previous completed or failed process.
            cur = con.execute("UPDATE factory_clip_sources SET status='pending',job_id=?,error=NULL,updated_at=? WHERE channel_id=? AND video_id=? AND status='failed'", (str(uuid4()), jobs_db._utcnow(), str(channel_id), video_id))
            if not cur.rowcount:
                raise HTTPException(409, 'This source is not awaiting a retry.')
        return {'status': 'pending'}


def ingest(library, source):
    """Create stable project records only after durable library files exist."""
    manifest = Path(library.root) / source['job_id'] / 'index.json'
    if not manifest.is_file():
        return False
    clips = json.loads(manifest.read_text())
    for clip in clips:
        try:
            score = float(clip.get('predicted_score'))
        except (ValueError, TypeError):
            continue
        if not math.isfinite(score) or not 0 <= score <= 100 or score < source['min_score']:
            continue
        index = int(clip['index'])
        if index < 0:
            continue
        path = manifest.parent / f'{index}.mp4'
        if not path.is_file() or not path.stat().st_size:
            continue
        idea_id = str(uuid5(NAMESPACE_URL, f"openshorts-clip:{source['channel_id']}:{source['video_id']}:{index}"))
        destination = Path(library.root) / 'factory' / idea_id
        destination.mkdir(parents=True, exist_ok=True)
        target = destination / '1.mp4'
        if not target.exists():
            temp = destination / '1.mp4.tmp'
            shutil.copyfile(path, temp)
            temp.replace(target)
        title = re.sub(r'\s+', ' ', str(clip.get('title') or 'Gaming highlight')).strip()[:100]
        source_url = f"https://www.youtube.com/watch?v={source['video_id']}"
        description = f'{title}\n\nSource: {source_url}\n\n#Gaming #Shorts'
        now = jobs_db._utcnow()
        with jobs_db._conn() as con:
            con.execute('BEGIN IMMEDIATE')
            if not con.execute('SELECT 1 FROM factory_channels WHERE id=?', (source['channel_id'],)).fetchone():
                return True
            con.execute("INSERT OR IGNORE INTO factory_ideas VALUES (?,?,?,'approved',?,?)", (idea_id, source['channel_id'], title, now, now))
            con.execute("INSERT OR IGNORE INTO factory_scripts VALUES (?,?,'approved',1,?)", (idea_id, description, now))
            con.execute('INSERT OR IGNORE INTO factory_renders VALUES (?,1,?)', (idea_id, now))
            con.execute("INSERT OR IGNORE INTO factory_review_queue VALUES (?,1,'approved',?)", (idea_id, now))
            factory_schedule.schedule_approved(con, idea_id, 1, library.root, only_platform='youtube')
    return True


async def process_one(library, submit):
    with jobs_db._conn() as con:
        rows = con.execute("SELECT * FROM factory_clip_sources WHERE status IN ('pending','submitted') ORDER BY updated_at").fetchall()
    for row in rows:
        source = dict(row)
        record = jobs_db.get_job(source['job_id'])
        if record and record['status'] == 'completed':
            if await asyncio.to_thread(ingest, library, source):
                with jobs_db._conn() as con:
                    con.execute("UPDATE factory_clip_sources SET status='completed',error=NULL,updated_at=? WHERE channel_id=? AND video_id=?", (jobs_db._utcnow(), source['channel_id'], source['video_id']))
            continue
        if record and record['status'] == 'failed':
            with jobs_db._conn() as con:
                con.execute("UPDATE factory_clip_sources SET status='failed',error='Processing failed. Check the job and retry.',updated_at=? WHERE channel_id=? AND video_id=?", (jobs_db._utcnow(), source['channel_id'], source['video_id']))
            continue
        if record:
            continue
        with jobs_db._conn() as con:
            if con.execute("SELECT 1 FROM jobs WHERE status IN ('queued','processing') LIMIT 1").fetchone():
                return
        try:
            result = await submit(source['video_id'], source['job_id'], 'gaming')
            if isinstance(result, JSONResponse):
                raise ValueError('Source needs attention before processing.')
            with jobs_db._conn() as con:
                con.execute("UPDATE factory_clip_sources SET status='submitted',updated_at=? WHERE channel_id=? AND video_id=?", (jobs_db._utcnow(), source['channel_id'], source['video_id']))
        except Exception:
            with jobs_db._conn() as con:
                con.execute("UPDATE factory_clip_sources SET status='failed',error='Could not start processing. Check the source and retry.',updated_at=? WHERE channel_id=? AND video_id=?", (jobs_db._utcnow(), source['channel_id'], source['video_id']))
        return


async def worker(library, submit, can_run):
    while True:
        if can_run():
            owner = str(uuid4())
            acquired = False
            try:
                with jobs_db._conn() as con:
                    con.execute('BEGIN IMMEDIATE')
                    con.execute('DELETE FROM factory_clip_worker_lease WHERE expires < ?', (time.time(),))
                    acquired = bool(con.execute('INSERT OR IGNORE INTO factory_clip_worker_lease VALUES (1,?,?)', (owner, time.time() + 1800)).rowcount)
                if acquired:
                    await process_one(library, submit)
            except Exception as exc:
                print(f'Clipping queue error: {type(exc).__name__}')
            finally:
                if acquired:
                    with jobs_db._conn() as con:
                        con.execute('DELETE FROM factory_clip_worker_lease WHERE owner=?', (owner,))
        await asyncio.sleep(10)
