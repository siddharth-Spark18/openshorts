"""Private single-owner session and persistent finished-clip library."""
import hmac
import asyncio
import os
import json
import secrets
import shutil
import tempfile
import time
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4, uuid5, NAMESPACE_URL
from urllib.parse import urlsplit, quote
from pydantic import BaseModel
import re
import sqlite3
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import jobs_db
import httpx

from fastapi import File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse

COOKIE = "openshorts_owner"
SESSION_SECONDS = 12 * 3600
LOGIN_PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Sign in · OpenShorts</title>
<style>*{box-sizing:border-box}body{background:#181917;color:#eeeae3;font:16px system-ui;margin:0;
min-height:100svh;display:grid;place-items:center}main{width:min(24rem,90vw)}h1{font:36px Georgia}
label,input,button{display:block;width:100%}input,button{padding:12px;border:1px solid #89877e;
border-radius:6px;margin-top:8px;font:inherit}button{margin-top:20px;cursor:pointer;background:#e7d5a4}
p{color:#efae95}</style><main><small>OpenShorts</small><h1>Private workspace</h1>
<form method="post" action="/owner/login"><label>Password<input type="password" name="password"
autocomplete="current-password" autofocus required></label>MESSAGE<button>Sign in</button></form></main></html>"""


class ClipLibrary:
    def __init__(self, directory):
        self.root = Path(directory)
        self.root.mkdir(parents=True, exist_ok=True)

    def archive(self, job_id, job):
        if job.get("status") != "completed":
            return
        destination = self.root / str(UUID(job_id))
        if destination.exists():
            return  # Also remembers deletions when recovering a working job.
        source = Path(job["output_dir"]).resolve()
        with tempfile.TemporaryDirectory(dir=self.root, prefix=".save-") as temp:
            stage = Path(temp) / "clips"
            stage.mkdir()
            entries = []
            for clip in job["result"]["clips"]:
                name = Path(clip.get("video_url", "")).name
                path = source / name
                if path.is_symlink() or not path.is_file() or not path.stat().st_size:
                    continue
                index = len(entries)
                shutil.copyfile(path, stage / f"{index}.mp4")
                entries.append({"index": index, "title": clip.get("video_title_for_youtube_short")
                                or clip.get("title") or name, "filename": name,
                                "predicted_score": clip.get("predicted_score"),
                                "review_warning": clip.get("review_warning")})
            if entries:
                (stage / "index.json").write_text(json.dumps(entries))
                stage.rename(destination)

    def clips(self):
        rows = []
        for manifest in sorted(self.root.glob("*/index.json"),
                               key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                receipts = json.loads((manifest.parent / ".drive-receipts.json").read_text())
            except (FileNotFoundError, ValueError):
                receipts = {}
            for entry in json.loads(manifest.read_text()):
                path = manifest.parent / f"{entry['index']}.mp4"
                key = f"{manifest.parent.name}-{entry['index']}"
                receipt = receipts.get(key) or {}
                if path.is_file() or receipt.get("id"):
                    rows.append({**entry, "job_id": manifest.parent.name})
        return rows


def install(app, password, library):
    sessions = {}

    @app.middleware("http")
    async def require_owner(request: Request, call_next):
        public = {"/owner/login", "/health/ready", "/health/live", "/health/deployment"}
        media_grant = request.method in {'GET', 'HEAD'} and re.fullmatch(r'/api/factory/media/[A-Za-z0-9_-]{43}', request.url.path)
        if request.url.path not in public and not media_grant:
            token = request.cookies.get(COOKIE, "")
            if sessions.get(token, 0) <= time.monotonic():
                return JSONResponse({"detail": "Sign in to OpenShorts."}, status_code=401,
                                    headers={"X-OpenShorts-Login": "required"})
        return await call_next(request)

    @app.get("/owner/check")
    def check():
        return Response(status_code=204)

    @app.get("/owner/login")
    def login_form():
        return HTMLResponse(LOGIN_PAGE.replace("MESSAGE", ""), headers={"Cache-Control": "no-store"})

    @app.post("/owner/login")
    async def login(request: Request, password_input: str = Form(alias="password")):
        if not hmac.compare_digest(password.encode(), password_input.encode()):
            return HTMLResponse(LOGIN_PAGE.replace("MESSAGE", "<p>Incorrect password.</p>"), status_code=401)
        now = time.monotonic()
        for token in list(sessions):
            if sessions[token] <= now:
                del sessions[token]
        token = secrets.token_urlsafe(32)
        sessions[token] = now + SESSION_SECONDS
        response = RedirectResponse("/#app", status_code=303)
        response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True,
                            secure=request.url.scheme == "https", samesite="lax")
        return response

    @app.post("/owner/logout")
    async def logout(request: Request):
        sessions.pop(request.cookies.get(COOKIE, ""), None)
        response = RedirectResponse("/owner/login", status_code=303)
        response.delete_cookie(COOKIE)
        return response

    @app.get("/api/youtube-cookies")
    def cookie_status():
        path = os.environ.get("YOUTUBE_COOKIES_PATH")
        return {"configured": bool(path and Path(path).is_file())}

    @app.put("/api/youtube-cookies")
    async def save_cookies(file: UploadFile = File(...)):
        path = os.environ.get("YOUTUBE_COOKIES_PATH")
        if not path:
            raise HTTPException(503, "YouTube cookie storage is not configured.")
        contents = await file.read(1024 * 1024 + 1)
        if len(contents) > 1024 * 1024:
            raise HTTPException(400, "Cookie file must be under 1 MB.")
        try:
            lines = contents.decode("utf-8-sig").splitlines()
        except UnicodeDecodeError:
            raise HTTPException(400, "Cookie file must be UTF-8 text.")
        domains = [line.split("\t", 1)[0].removeprefix("#HttpOnly_").lstrip(".")
                   for line in lines if "\t" in line]
        if not lines or "Netscape HTTP Cookie File" not in lines[0] or not any(
            domain == "youtube.com" or domain.endswith(".youtube.com") for domain in domains
        ):
            raise HTTPException(400, "Upload a Netscape-format cookie file containing YouTube cookies.")
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as temporary:
            temporary.write(contents)
            temp_path = Path(temporary.name)
        try:
            os.chmod(temp_path, 0o600)
            os.replace(temp_path, destination)
        finally:
            temp_path.unlink(missing_ok=True)
        return {"configured": True}

    @app.delete("/api/youtube-cookies")
    def delete_cookies():
        path = os.environ.get("YOUTUBE_COOKIES_PATH")
        if path:
            Path(path).unlink(missing_ok=True)
        return Response(status_code=204)

    import drive_connection
    drive_connection.install(app, library)

    import factory_youtube
    factory_youtube.install(app, library)
    import factory_clips
    factory_clips.install(app, library)
    import factory_instagram
    factory_instagram.install(app, library)

    factory_render_lock = asyncio.Lock()
    app.state.factory_render_active = False
    app.state.factory_library = library

    def ensure_not_publishing(con, idea_id):
        if (con.execute("SELECT 1 FROM factory_publications WHERE idea_id=? AND status IN ('preparing','uploading')", (str(idea_id),)).fetchone()
                or con.execute("SELECT 1 FROM factory_publish_queue WHERE idea_id=? AND status='processing'", (str(idea_id),)).fetchone()):
            raise HTTPException(409, 'Wait for publishing to finish before changing this video.')

    class FactoryChannel(BaseModel):
        name: str
        content_type: str
        style: str = ''
        visual_style: str = 'illustrated'
        language: str = 'en'
        story_profile: dict | None = None

    class FactoryIdea(BaseModel):
        idea: str

    class FactoryIdeaStatus(BaseModel):
        status: str

    class FactoryIdeaBatch(BaseModel):
        count: int = 3

    class FactoryProjectSettings(BaseModel):
        style: str = ''
        visual_style: str | None = None
        language: str | None = None
        daily_target: int = 1
        publishing_mode: str = 'manual'
        schedule_times: list[str] | None = None
        schedule_timezone: str | None = None
        story_profile: dict | None = None

    class FactoryStoryProfile(BaseModel):
        scene_preset: str = 'auto'
        captions_enabled: bool = True
        music_enabled: bool = True
        voice_three: str = ''
        characters: list[dict] = []

    class FactoryVoiceSettings(BaseModel):
        provider: str = 'offline'
        voice_one: str = 'en-US-Neural2-F'
        voice_two: str = 'en-US-Neural2-D'
        voice_three: str | None = None

    @app.get('/api/factory/channels/{channel_id}/performance')
    async def factory_performance(channel_id: UUID):
        with jobs_db._conn() as con:
            if not con.execute('SELECT 1 FROM factory_channels WHERE id=?', (str(channel_id),)).fetchone():
                raise HTTPException(404, 'Project not found.')
        import factory_performance as performance
        return await performance.fetch(library.root, str(channel_id))

    @app.get('/api/factory/channels/{channel_id}/performance/{idea_id}/{revision}/retention')
    async def factory_retention(channel_id: UUID, idea_id: UUID, revision: int):
        import factory_performance as performance
        return await performance.youtube_retention(library.root, str(channel_id), str(idea_id), revision)

    @app.get("/api/factory/channels")
    def list_factory_channels(summary: bool = False, project: UUID | None = None):
        with jobs_db._conn() as con:
            channels = [dict(row) for row in con.execute(
                "SELECT * FROM factory_channels WHERE (? IS NULL OR id=?) ORDER BY created_at DESC, rowid DESC",
                (str(project) if project else None, str(project) if project else None))]
            for channel in channels:
                settings = con.execute("SELECT style,daily_target,publishing_mode FROM factory_project_settings WHERE channel_id=?", (channel['id'],)).fetchone()
                channel['settings'] = dict(settings) if settings else {'style': '', 'daily_target': 1, 'publishing_mode': 'manual'}
                visual = con.execute('SELECT visual_style FROM factory_visual_styles WHERE channel_id=?', (channel['id'],)).fetchone()
                channel['settings']['visual_style'] = visual['visual_style'] if visual else 'illustrated'
                language = con.execute('SELECT language FROM factory_project_languages WHERE channel_id=?', (channel['id'],)).fetchone()
                channel['settings']['language'] = language['language'] if language else 'en'
                schedule = con.execute('SELECT timezone,times_json FROM factory_project_schedule WHERE channel_id=?', (channel['id'],)).fetchone()
                if schedule:
                    channel['settings']['schedule_times'] = json.loads(schedule['times_json'])
                    channel['settings']['schedule_timezone'] = schedule['timezone']
                voice = con.execute('SELECT provider,voice_one,voice_two FROM factory_voice_settings WHERE channel_id=?', (channel['id'],)).fetchone()
                channel['voice_settings'] = dict(voice) if voice else {'provider': 'offline', 'voice_one': 'en-US-Neural2-F', 'voice_two': 'en-US-Neural2-D'}
                channel['story_profile'] = jobs_db.get_story_profile(con, channel['id'])
                connection = factory_youtube.read_connection(library.root, channel['id'])
                instagram = factory_instagram.read_connection(library.root, channel['id'])
                channel['connections'] = {'youtube': {'connected': bool(connection.get('refresh_token')),
                    'channel_title': connection.get('channel_title'), 'channel_id': connection.get('channel_id'),
                    'analytics_connected': factory_youtube.ANALYTICS_SCOPE in connection.get('scopes', []),
                    'available': all(factory_youtube.credentials())}, 'instagram': {
                        'connected': factory_instagram.connection_active(instagram),
                        'username': instagram.get('username'), 'available': all(factory_instagram.credentials())}}
                auto_state = con.execute('SELECT status,error,updated_at FROM factory_auto_state WHERE channel_id=?', (channel['id'],)).fetchone()
                channel['auto_production'] = dict(auto_state) if auto_state else {'status': 'idle', 'error': None}
                if auto_state:
                    from factory_autopilot import retry_time
                    retry = retry_time(auto_state['status'], auto_state['error'], auto_state['updated_at'])
                    if retry:
                        channel['auto_production']['retry_at'] = retry.isoformat()
                if schedule and settings and settings['publishing_mode'] == 'automatic':
                    from factory_schedule import first_uncovered
                    platforms = [key for key, value in channel['connections'].items() if value['connected']]
                    due = first_uncovered(con, channel['id'], json.loads(schedule['times_json']), schedule['timezone'], platforms)
                    channel['uncovered_at'] = due.isoformat() if due else None
                if summary:
                    counts = con.execute("SELECT count(*) AS stories,count(r.idea_id) AS ready FROM factory_ideas i "
                        "LEFT JOIN factory_scripts s ON s.idea_id=i.id AND s.status='approved' AND i.status='approved' "
                        "LEFT JOIN factory_renders r ON r.idea_id=i.id AND r.revision=s.revision WHERE i.channel_id=?",
                        (channel['id'],)).fetchone()
                    channel.update(dict(counts))
                    continue
                channel["ideas"] = [dict(row) for row in con.execute(
                    "SELECT i.*, s.script, s.status AS script_status, s.revision AS script_revision, "
                    "CASE WHEN r.revision=s.revision AND s.status='approved' AND i.status='approved' THEN 1 ELSE 0 END AS video_ready, "
                    "j.status AS render_status, j.error AS render_error, "
                    "CASE WHEN q.revision=s.revision AND s.status='approved' AND i.status='approved' THEN q.status ELSE NULL END AS queue_status, "
                    "p.status AS youtube_publication_status, p.remote_id AS youtube_video_id, p.updated_at AS youtube_published_at, "
                    "pq.status AS schedule_status, pq.scheduled_at, "
                    "ip.status AS instagram_publication_status, ip.remote_id AS instagram_media_id, ip.updated_at AS instagram_published_at, "
                    "iq.status AS instagram_schedule_status, iq.scheduled_at AS instagram_scheduled_at "
                    "FROM factory_ideas i LEFT JOIN factory_scripts s ON s.idea_id=i.id "
                    "LEFT JOIN factory_renders r ON r.idea_id=i.id "
                    "LEFT JOIN factory_render_jobs j ON j.idea_id=i.id "
                    "LEFT JOIN factory_review_queue q ON q.idea_id=i.id "
                    "LEFT JOIN factory_publications p ON p.idea_id=i.id AND p.revision=s.revision AND p.platform='youtube' "
                    "LEFT JOIN factory_publications ip ON ip.idea_id=i.id AND ip.revision=s.revision AND ip.platform='instagram' "
                    "LEFT JOIN factory_publish_queue pq ON pq.idea_id=i.id AND pq.revision=s.revision AND pq.platform='youtube' "
                    "LEFT JOIN factory_publish_queue iq ON iq.idea_id=i.id AND iq.revision=s.revision AND iq.platform='instagram' "
                    "WHERE i.channel_id=? ORDER BY i.created_at DESC, i.rowid DESC",
                    (channel["id"],))]
        return {"channels": channels}

    def _has_custom_profile(profile):
        return bool(
            profile and (
                profile.get('characters')
                or profile.get('scene_preset', 'auto') != 'auto'
                or not profile.get('captions_enabled', True)
                or not profile.get('music_enabled', True)
                or profile.get('voice_three')
            )
        )

    @app.post("/api/factory/channels", status_code=201)
    def create_factory_channel(body: FactoryChannel):
        import factory_cast
        name = body.name.strip()
        style = body.style.strip()
        if not name or len(name) > 100 or body.content_type not in {"gaming_clips", "workplace_skits", "mystery_stories", "custom_stories"} or len(style) > 2000:
            raise HTTPException(400, "Enter a valid name, content type, and creative direction (up to 2,000 characters).")
        if body.visual_style not in {'illustrated', 'motion_comic'} or (body.visual_style == 'motion_comic' and body.content_type not in {'mystery_stories', 'custom_stories'}):
            raise HTTPException(400, 'Choose a visual style supported by this project type.')
        if body.language not in {'en', 'hi'}:
            raise HTTPException(400, 'Choose English or Hindi.')
        normalized_profile = None
        if body.story_profile is not None:
            try:
                normalized_profile = factory_cast.normalize_story_profile(
                    body.story_profile,
                    provider='mithi' if body.language == 'hi' else 'offline',
                )
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
        row = {"id": str(uuid4()), "name": name, "content_type": body.content_type,
               "created_at": jobs_db._utcnow()}
        with jobs_db._conn() as con:
            con.execute("INSERT INTO factory_channels VALUES (:id,:name,:content_type,:created_at)", row)
            con.execute("INSERT INTO factory_project_settings (channel_id,style,daily_target,publishing_mode) VALUES (?,?,?,?)",
                        (row['id'], style, 1, 'manual'))
            con.execute('INSERT INTO factory_visual_styles VALUES (?,?)', (row['id'], body.visual_style))
            con.execute('INSERT INTO factory_project_languages VALUES (?,?)', (row['id'], body.language))
            if body.language == 'hi':
                con.execute('INSERT INTO factory_voice_settings VALUES (?,?,?,?)', (row['id'], 'mithi', 'charvi', 'anirban'))
            if normalized_profile is not None:
                jobs_db.save_story_profile(con, row['id'], normalized_profile)
        return row

    @app.put('/api/factory/channels/{channel_id}/settings')
    def update_factory_settings(channel_id: UUID, body: FactoryProjectSettings):
        import factory_cast
        style = body.style.strip()
        if len(style) > 2000 or not 1 <= body.daily_target <= 20 or body.publishing_mode not in {'manual', 'automatic'}:
            raise HTTPException(400, 'Choose a valid publishing mode, daily target (1–20), and style (up to 2,000 characters).')
        language_changed = False
        reconciled_profile = None
        with jobs_db._conn() as con:
            con.execute('BEGIN IMMEDIATE')
            if not con.execute('SELECT 1 FROM factory_channels WHERE id=?', (str(channel_id),)).fetchone():
                raise HTTPException(404, 'Project not found.')
            if body.language is not None:
                if body.language not in {'en', 'hi'}:
                    raise HTTPException(400, 'Choose English or Hindi.')
                previous_language = con.execute('SELECT language FROM factory_project_languages WHERE channel_id=?', (str(channel_id),)).fetchone()
                language_changed = body.language != (previous_language['language'] if previous_language else 'en')
                con.execute('INSERT INTO factory_project_languages VALUES (?,?) ON CONFLICT(channel_id) DO UPDATE SET language=excluded.language', (str(channel_id), body.language))
                voice = con.execute('SELECT provider FROM factory_voice_settings WHERE channel_id=?', (str(channel_id),)).fetchone()
                if language_changed and body.language == 'hi' and (not voice or voice['provider'] != 'mithi'):
                    con.execute("INSERT INTO factory_voice_settings VALUES (?,'mithi','charvi','anirban') ON CONFLICT(channel_id) DO UPDATE SET provider='mithi',voice_one='charvi',voice_two='anirban'", (str(channel_id),))
                elif language_changed and body.language == 'en' and voice and voice['provider'] == 'mithi':
                    con.execute("UPDATE factory_voice_settings SET provider='kokoro',voice_one='af_heart',voice_two='am_adam' WHERE channel_id=?", (str(channel_id),))
            if body.visual_style is not None:
                channel_type = con.execute('SELECT content_type FROM factory_channels WHERE id=?', (str(channel_id),)).fetchone()['content_type']
                if body.visual_style not in {'illustrated', 'motion_comic'} or (body.visual_style == 'motion_comic' and channel_type not in {'mystery_stories', 'custom_stories'}):
                    raise HTTPException(400, 'Choose a visual style supported by this project type.')
                con.execute('INSERT INTO factory_visual_styles VALUES (?,?) ON CONFLICT(channel_id) DO UPDATE SET visual_style=excluded.visual_style', (str(channel_id), body.visual_style))
            voice_row = con.execute('SELECT provider FROM factory_voice_settings WHERE channel_id=?', (str(channel_id),)).fetchone()
            effective_provider = voice_row['provider'] if voice_row else 'offline'
            if body.story_profile is not None:
                try:
                    if language_changed:
                        reconciled_profile = factory_cast.reconcile_story_profile_for_provider(body.story_profile, effective_provider)
                    else:
                        reconciled_profile = factory_cast.normalize_story_profile(body.story_profile, provider=effective_provider)
                except ValueError as exc:
                    raise HTTPException(400, str(exc)) from exc
                jobs_db.save_story_profile(con, str(channel_id), reconciled_profile)
            elif language_changed:
                existing_profile = jobs_db.get_story_profile(con, str(channel_id))
                reconciled_profile = factory_cast.reconcile_story_profile_for_provider(existing_profile, effective_provider)
                jobs_db.save_story_profile(con, str(channel_id), reconciled_profile)
            old_settings = con.execute('SELECT publishing_mode FROM factory_project_settings WHERE channel_id=?', (str(channel_id),)).fetchone()
            existing = con.execute('SELECT timezone,times_json FROM factory_project_schedule WHERE channel_id=?', (str(channel_id),)).fetchone()
            times = body.schedule_times if body.schedule_times is not None else (json.loads(existing['times_json']) if existing else [])
            zone = body.schedule_timezone or (existing['timezone'] if existing else None)
            # Some slim tzdata distributions omit this long-standing IANA alias.
            if zone == 'Asia/Calcutta':
                zone = 'Asia/Kolkata'
            if times:
                if len(times) != body.daily_target or len(set(times)) != len(times) or any(not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', t) for t in times):
                    raise HTTPException(400, 'Choose one distinct time for each video per day.')
                try:
                    ZoneInfo(zone or '')
                except (ZoneInfoNotFoundError, ValueError):
                    raise HTTPException(400, 'Choose a valid time zone.')
                times = sorted(times)
                changed = not existing or existing['timezone'] != zone or json.loads(existing['times_json']) != times
                if changed:
                    from factory_schedule import reschedule_pending
                    reschedule_pending(con, str(channel_id), times, zone)
                con.execute('INSERT INTO factory_project_schedule VALUES (?,?,?) ON CONFLICT(channel_id) DO UPDATE SET timezone=excluded.timezone,times_json=excluded.times_json', (str(channel_id), zone, json.dumps(times)))
            elif body.schedule_times is not None:
                con.execute('DELETE FROM factory_project_schedule WHERE channel_id=?', (str(channel_id),))
            con.execute('INSERT INTO factory_project_settings (channel_id,style,daily_target,publishing_mode) VALUES (?,?,?,?) '
                        'ON CONFLICT(channel_id) DO UPDATE SET style=excluded.style,daily_target=excluded.daily_target,publishing_mode=excluded.publishing_mode',
                        (str(channel_id), style, body.daily_target, body.publishing_mode))
            if body.publishing_mode == 'automatic' and (not old_settings or old_settings['publishing_mode'] != 'automatic'):
                from factory_schedule import schedule_approved
                approved = con.execute("SELECT i.id,s.revision FROM factory_ideas i JOIN factory_scripts s ON s.idea_id=i.id "
                    "JOIN factory_review_queue q ON q.idea_id=i.id AND q.revision=s.revision "
                    "WHERE i.channel_id=? AND i.status='approved' AND s.status='approved' AND q.status='approved'", (str(channel_id),)).fetchall()
                for idea in approved:
                    schedule_approved(con, idea['id'], idea['revision'], library.root)
        result = {'style': style, 'daily_target': body.daily_target, 'publishing_mode': body.publishing_mode}
        if times:
            result.update({'schedule_times': times, 'schedule_timezone': zone})
        if reconciled_profile is not None:
            result['story_profile'] = reconciled_profile
        return result

    @app.post('/api/factory/channels/{channel_id}/production/retry')
    def retry_factory_production(channel_id: UUID):
        with jobs_db._conn() as con:
            changed = con.execute("UPDATE factory_auto_state SET status='idle',error=NULL,updated_at=? WHERE channel_id=? AND status='failed'",
                                  (jobs_db._utcnow(), str(channel_id)))
            if not changed.rowcount:
                raise HTTPException(409, 'There is no failed production to retry.')
        return {'status': 'idle'}

    @app.put('/api/factory/channels/{channel_id}/story-profile')
    def update_factory_story_profile(channel_id: UUID, body: FactoryStoryProfile):
        import factory_cast
        with jobs_db._conn() as con:
            if not con.execute('SELECT 1 FROM factory_channels WHERE id=?', (str(channel_id),)).fetchone():
                raise HTTPException(404, 'Project not found.')
            voice_row = con.execute('SELECT provider FROM factory_voice_settings WHERE channel_id=?', (str(channel_id),)).fetchone()
            try:
                normalized = factory_cast.normalize_story_profile(
                    body.model_dump(),
                    provider=voice_row['provider'] if voice_row else 'offline',
                )
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            jobs_db.save_story_profile(con, str(channel_id), normalized)
        return normalized

    @app.put('/api/factory/channels/{channel_id}/voice')
    def update_factory_voice(channel_id: UUID, body: FactoryVoiceSettings):
        import factory_cast
        import factory_tts
        valid_voices = factory_tts.MITHI_VOICES if body.provider == 'mithi' else (factory_tts.KOKORO_VOICES if body.provider == 'kokoro' else factory_tts.VOICES)
        if body.provider not in {'offline', 'google', 'kokoro', 'mithi'} or body.voice_one not in valid_voices or body.voice_two not in valid_voices:
            raise HTTPException(400, 'Choose a valid voice provider and voices.')
        if body.voice_three is not None and body.voice_three.strip() and body.provider != 'offline' and body.voice_three.strip() not in valid_voices:
            raise HTTPException(400, 'Choose a valid third character voice for this voice engine.')
        with jobs_db._conn() as con:
            con.execute('BEGIN IMMEDIATE')
            if not con.execute('SELECT 1 FROM factory_channels WHERE id=?', (str(channel_id),)).fetchone():
                raise HTTPException(404, 'Project not found.')
            con.execute('INSERT INTO factory_voice_settings VALUES (?,?,?,?) ON CONFLICT(channel_id) DO UPDATE SET '
                        'provider=excluded.provider,voice_one=excluded.voice_one,voice_two=excluded.voice_two',
                        (str(channel_id), body.provider, body.voice_one, body.voice_two))
            existing_profile = jobs_db.get_story_profile(con, str(channel_id))
            if body.voice_three is not None:
                existing_profile['voice_three'] = '' if body.provider == 'offline' else body.voice_three.strip()
            updated_profile = factory_cast.reconcile_story_profile_for_provider(existing_profile, body.provider)
            jobs_db.save_story_profile(con, str(channel_id), updated_profile)
        return {'provider': body.provider, 'voice_one': body.voice_one, 'voice_two': body.voice_two, 'story_profile': updated_profile}

    @app.post("/api/factory/channels/{channel_id}/ideas", status_code=201)
    def create_factory_idea(channel_id: UUID, body: FactoryIdea):
        idea = body.idea.strip()
        if not idea or len(idea) > 2000:
            raise HTTPException(400, "Enter an idea of up to 2,000 characters.")
        now = jobs_db._utcnow()
        row = {"id": str(uuid4()), "channel_id": str(channel_id), "idea": idea,
               "status": "needs_review", "created_at": now, "updated_at": now}
        with jobs_db._conn() as con:
            if not con.execute("SELECT 1 FROM factory_channels WHERE id=?", (str(channel_id),)).fetchone():
                raise HTTPException(404, "Channel not found.")
            con.execute("INSERT INTO factory_ideas VALUES (:id,:channel_id,:idea,:status,:created_at,:updated_at)", row)
        return row

    @app.post('/api/factory/channels/{channel_id}/ideas/generate', status_code=201)
    async def generate_factory_ideas(channel_id: UUID, body: FactoryIdeaBatch):
        import factory_story
        if not 1 <= body.count <= 5:
            raise HTTPException(400, 'Choose between one and five ideas.')
        with jobs_db._conn() as con:
            channel = con.execute("SELECT c.name,c.content_type,COALESCE(p.style,'') AS style,COALESCE((SELECT language FROM factory_project_languages WHERE channel_id=c.id),'en') AS language FROM factory_channels c "
                                  "LEFT JOIN factory_project_settings p ON p.channel_id=c.id WHERE c.id=?", (str(channel_id),)).fetchone()
            story_profile = jobs_db.get_story_profile(con, str(channel_id)) if channel else None
        if not channel:
            raise HTTPException(404, 'Project not found.')
        if channel['content_type'] not in {'workplace_skits', 'mystery_stories', 'custom_stories'}:
            raise HTTPException(400, 'Idea generation is available for animated stories.')
        api_key = jobs_db.get_setting('gemini_key') or os.environ.get('GEMINI_API_KEY')
        if not api_key:
            raise HTTPException(400, 'Add a Gemini API key in Settings first.')
        try:
            ideas = await asyncio.to_thread(
                factory_story.generate_ideas,
                channel['style'],
                body.count,
                api_key,
                **{
                    **({'content_type': channel['content_type']} if channel['content_type'] in {'mystery_stories', 'custom_stories'} else {}),
                    **({'language': 'hi'} if channel['language'] == 'hi' else {}),
                    **({'story_profile': story_profile} if _has_custom_profile(story_profile) else {}),
                },
            )
        except Exception as exc:
            print(f'Idea generation failed: {type(exc).__name__}')
            raise HTTPException(502, 'Could not generate ideas. Check your Gemini connection and try again.') from exc
        now = jobs_db._utcnow()
        rows = [{'id': str(uuid4()), 'channel_id': str(channel_id), 'idea': idea, 'status': 'needs_review',
                 'created_at': now, 'updated_at': now} for idea in ideas]
        with jobs_db._conn() as con:
            con.execute('BEGIN IMMEDIATE')
            if not con.execute('SELECT 1 FROM factory_channels WHERE id=?', (str(channel_id),)).fetchone():
                raise HTTPException(404, 'Project no longer exists.')
            con.executemany('INSERT INTO factory_ideas VALUES (:id,:channel_id,:idea,:status,:created_at,:updated_at)', rows)
        return {'ideas': rows}

    @app.patch("/api/factory/ideas/{idea_id}")
    def update_factory_idea(idea_id: UUID, body: FactoryIdeaStatus):
        if body.status not in {"needs_review", "approved", "rejected"}:
            raise HTTPException(400, "Invalid review status.")
        with jobs_db._conn() as con:
            con.execute('BEGIN IMMEDIATE')
            ensure_not_publishing(con, idea_id)
            result = con.execute("UPDATE factory_ideas SET status=?, updated_at=? WHERE id=?",
                                 (body.status, jobs_db._utcnow(), str(idea_id)))
            if not result.rowcount:
                raise HTTPException(404, "Idea not found.")
            if body.status != "approved":
                con.execute("UPDATE factory_scripts SET status='needs_review',revision=revision+1,updated_at=? WHERE idea_id=?",
                            (jobs_db._utcnow(), str(idea_id)))
                con.execute("UPDATE factory_publish_queue SET status='cancelled',updated_at=? WHERE idea_id=? AND status='pending'", (jobs_db._utcnow(), str(idea_id)))
        return {"id": str(idea_id), "status": body.status}

    class FactoryScript(BaseModel):
        script: str
        revision: int
        language: Literal['en', 'hi'] | None = None

    class FactoryScriptReview(BaseModel):
        status: str
        revision: int

    @app.post("/api/factory/ideas/{idea_id}/script")
    async def generate_factory_script(idea_id: UUID):
        import factory_story
        with jobs_db._conn() as con:
            idea = con.execute(
                "SELECT i.channel_id,i.idea,i.status,c.content_type, COALESCE(p.style, '') AS style,COALESCE((SELECT language FROM factory_project_languages WHERE channel_id=c.id),'en') AS language FROM factory_ideas i "
                "JOIN factory_channels c ON c.id=i.channel_id LEFT JOIN factory_project_settings p ON p.channel_id=c.id WHERE i.id=?", (str(idea_id),)).fetchone()
            previous = con.execute("SELECT revision FROM factory_scripts WHERE idea_id=?", (str(idea_id),)).fetchone()
            story_profile = jobs_db.get_story_profile(con, idea['channel_id']) if idea else None
        if not idea:
            raise HTTPException(404, "Idea not found.")
        if idea["content_type"] not in {"workplace_skits", "mystery_stories", "custom_stories"} or idea["status"] != "approved":
            raise HTTPException(400, "Approve an animated story idea before generating its script.")
        api_key = jobs_db.get_setting("gemini_key") or os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise HTTPException(400, "Add a Gemini API key in Settings first.")
        revision = previous["revision"] if previous else 0
        try:
            prompt_idea = idea['idea']
            if idea['style']:
                prompt_idea += '\n\nDesired project style: ' + idea['style']
            script = await asyncio.to_thread(
                factory_story.generate_script,
                prompt_idea,
                api_key,
                **{
                    **({'content_type': idea['content_type']} if idea['content_type'] in {'mystery_stories', 'custom_stories'} else {}),
                    **({'language': 'hi'} if idea['language'] == 'hi' else {}),
                    **({'story_profile': story_profile} if _has_custom_profile(story_profile) else {}),
                },
            )
        except ValueError as exc:
            print(f"Script generation rejected: {exc}")
            raise HTTPException(422, str(exc)) from exc
        except Exception as exc:
            print(f"Script generation failed: {type(exc).__name__}")
            raise HTTPException(502, "Could not generate the script. Check your Gemini connection and try again.") from exc
        with jobs_db._conn() as con:
            con.execute("BEGIN IMMEDIATE")
            ensure_not_publishing(con, idea_id)
            current = con.execute("SELECT revision FROM factory_scripts WHERE idea_id=?", (str(idea_id),)).fetchone()
            still_approved = con.execute("SELECT status FROM factory_ideas WHERE id=?", (str(idea_id),)).fetchone()
            if (current["revision"] if current else 0) != revision or not still_approved or still_approved["status"] != "approved":
                raise HTTPException(409, "The idea or script changed while generating. Try again.")
            con.execute("INSERT INTO factory_scripts VALUES (?,?,?,?,?) ON CONFLICT(idea_id) DO UPDATE SET "
                        "script=excluded.script,status=excluded.status,revision=excluded.revision,updated_at=excluded.updated_at",
                        (str(idea_id), script, "needs_review", revision + 1, jobs_db._utcnow()))
            con.execute("INSERT INTO factory_script_languages VALUES (?,?) ON CONFLICT(idea_id) DO UPDATE SET language=excluded.language",
                        (str(idea_id), idea['language']))
            con.execute("UPDATE factory_publish_queue SET status='cancelled',updated_at=? WHERE idea_id=? AND status='pending'", (jobs_db._utcnow(), str(idea_id)))
        return {"script": script, "status": "needs_review", "revision": revision + 1}

    @app.put("/api/factory/ideas/{idea_id}/script")
    def edit_factory_script(idea_id: UUID, body: FactoryScript):
        import factory_story

        script = body.script.strip()
        if not script or len(script) > 12000:
            raise HTTPException(400, "Enter a script of up to 12,000 characters.")
        with jobs_db._conn() as con:
            con.execute('BEGIN IMMEDIATE')
            ensure_not_publishing(con, idea_id)
            lang_row = con.execute(
                "SELECT COALESCE((SELECT l.language FROM factory_ideas i JOIN factory_project_languages l ON l.channel_id=i.channel_id WHERE i.id=?), 'en') AS project_language",
                (str(idea_id),),
            ).fetchone()
            project_lang = lang_row['project_language'] if lang_row else 'en'
            try:
                effective_language = factory_story.infer_script_language(script, default=project_lang, explicit_language=body.language)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            result = con.execute("UPDATE factory_scripts SET script=?,status='needs_review',revision=revision+1,updated_at=? "
                                 "WHERE idea_id=? AND revision=?", (script, jobs_db._utcnow(), str(idea_id), body.revision))
            if not result.rowcount:
                raise HTTPException(409, "The script changed. Refresh and try again.")
            con.execute(
                "INSERT INTO factory_script_languages VALUES (?,?) ON CONFLICT(idea_id) DO UPDATE SET language=excluded.language",
                (str(idea_id), effective_language),
            )
            con.execute("UPDATE factory_publish_queue SET status='cancelled',updated_at=? WHERE idea_id=? AND status='pending'", (jobs_db._utcnow(), str(idea_id)))
        return {"script": script, "status": "needs_review", "revision": body.revision + 1, "language": effective_language}

    @app.patch("/api/factory/ideas/{idea_id}/script/review")
    def review_factory_script(idea_id: UUID, body: FactoryScriptReview):
        if body.status not in {"approved", "rejected", "needs_review"}:
            raise HTTPException(400, "Invalid review status.")
        with jobs_db._conn() as con:
            con.execute('BEGIN IMMEDIATE')
            ensure_not_publishing(con, idea_id)
            result = con.execute("UPDATE factory_scripts SET status=?,revision=revision+1,updated_at=? "
                                 "WHERE idea_id=? AND revision=? AND EXISTS "
                                 "(SELECT 1 FROM factory_ideas WHERE id=? AND status='approved')",
                                 (body.status, jobs_db._utcnow(), str(idea_id), body.revision, str(idea_id)))
            if not result.rowcount:
                raise HTTPException(409, "The script changed or its idea is no longer approved. Refresh and try again.")
            con.execute("UPDATE factory_publish_queue SET status='cancelled',updated_at=? WHERE idea_id=? AND status='pending'", (jobs_db._utcnow(), str(idea_id)))
        return {"status": body.status, "revision": body.revision + 1}

    async def _run_factory_skit(idea_id, revision, script, output, voice_settings, content_type, visual_style, story_profile=None, language='en'):
        import factory_render
        import factory_tts
        status, error = 'failed', 'Rendering was interrupted. Try again.'
        try:
            options = {'content_type': content_type} if content_type in {'mystery_stories', 'custom_stories'} else {}
            if visual_style == 'motion_comic':
                options['visual_style'] = visual_style
                options['image_credentials'] = {'account_id': os.environ.get('CLOUDFLARE_ACCOUNT_ID', ''), 'api_token': os.environ.get('CLOUDFLARE_WORKERS_AI_TOKEN', '')}
            if voice_settings and voice_settings['provider'] in {'google', 'kokoro', 'mithi'}:
                options['voice_settings'] = voice_settings
            if _has_custom_profile(story_profile):
                options['story_profile'] = story_profile
            if language == 'hi':
                options['language'] = 'hi'
            await asyncio.to_thread(factory_render.render, script, output, **options)
            with jobs_db._conn() as con:
                con.execute("BEGIN IMMEDIATE")
                current = con.execute("SELECT s.revision FROM factory_scripts s JOIN factory_ideas i ON i.id=s.idea_id "
                                      "WHERE s.idea_id=? AND s.status='approved' AND i.status='approved'", (idea_id,)).fetchone()
                if not current or current['revision'] != revision:
                    output.unlink(missing_ok=True)
                    error = 'The script changed during rendering. Approve it and render again.'
                else:
                    archive_id = str(uuid5(NAMESPACE_URL, f"openshorts:factory:{idea_id}:{revision}"))
                    library.archive(archive_id, {"status": "completed", "output_dir": output.parent,
                        "result": {"clips": [{"title": "Animated story" if content_type in {"mystery_stories", "custom_stories"} else "Workplace skit", "video_url": f"/videos/{archive_id}/{output.name}"}]}})
                    if not (library.root / archive_id / 'index.json').is_file():
                        raise RuntimeError("Could not save skit to the clip library")
                    con.execute("INSERT INTO factory_renders VALUES (?,?,?) ON CONFLICT(idea_id) DO UPDATE SET "
                                "revision=excluded.revision,created_at=excluded.created_at", (idea_id, revision, jobs_db._utcnow()))
                    con.execute("INSERT INTO factory_render_languages VALUES (?,?,?) ON CONFLICT(idea_id,revision) DO UPDATE SET "
                                "language=excluded.language", (idea_id, revision, language))
                    automatic = con.execute("SELECT 1 FROM factory_auto_ideas a JOIN factory_project_settings p ON p.channel_id=a.channel_id "
                        "WHERE a.idea_id=? AND p.publishing_mode='automatic'", (idea_id,)).fetchone()
                    video_review = 'approved' if automatic else 'needs_review'
                    con.execute("INSERT INTO factory_review_queue VALUES (?,?,?,?) ON CONFLICT(idea_id) DO UPDATE SET "
                                "revision=excluded.revision,status=excluded.status,updated_at=excluded.updated_at",
                                (idea_id, revision, video_review, jobs_db._utcnow()))
                    if automatic:
                        from factory_schedule import schedule_approved
                        schedule_approved(con, idea_id, revision, library.root)
                    status, error = 'completed', None
        except Exception as exc:
            print(f"Skit render failed: {type(exc).__name__}")
            error = str(exc) if isinstance(exc, (factory_tts.SpeechError, factory_render.RenderQualityError)) else 'Could not render the skit. Check server logs and try again.'
        finally:
            try:
                with jobs_db._conn() as con:
                    con.execute("UPDATE factory_render_jobs SET status=?,error=?,updated_at=? WHERE idea_id=? AND revision=?",
                                (status, error, jobs_db._utcnow(), idea_id, revision))
                    auto_idea = con.execute('SELECT channel_id FROM factory_auto_ideas WHERE idea_id=?', (idea_id,)).fetchone()
                    if auto_idea:
                        con.execute("UPDATE factory_auto_state SET status=?,error=?,updated_at=? WHERE channel_id=?",
                            ('idle' if status == 'completed' else 'failed', error, jobs_db._utcnow(), auto_idea['channel_id']))
            finally:
                app.state.factory_render_active = False

    @app.post('/api/factory/ideas/{idea_id}/artwork')
    async def upload_factory_artwork(idea_id: UUID, role: str = Form(...), file: UploadFile = File(...)):
        import io
        from PIL import Image, ImageOps, UnidentifiedImageError
        import factory_cast
        import factory_render
        async with factory_render_lock:
            if app.state.factory_render_active:
                raise HTTPException(409, 'Wait for the current render to finish.')
            with jobs_db._conn() as con:
                row = con.execute("SELECT i.channel_id,s.script,c.content_type,COALESCE((SELECT language FROM factory_script_languages WHERE idea_id=s.idea_id),(SELECT language FROM factory_project_languages WHERE channel_id=c.id),'en') AS language FROM factory_scripts s JOIN factory_ideas i ON i.id=s.idea_id JOIN factory_channels c ON c.id=i.channel_id WHERE s.idea_id=?", (str(idea_id),)).fetchone()
                voice = con.execute('SELECT v.provider,v.voice_one,v.voice_two FROM factory_voice_settings v JOIN factory_ideas i ON i.channel_id=v.channel_id WHERE i.id=?', (str(idea_id),)).fetchone()
                story_profile = jobs_db.get_story_profile(con, row['channel_id']) if row else None
            if not row or row['content_type'] not in {'mystery_stories', 'custom_stories'}:
                raise HTTPException(404, 'A mystery script is required before adding artwork.')
            try:
                lines = factory_render.dialogue_lines(row['script'])
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            resolved_cast = factory_cast.resolve_cast(
                lines,
                content_type=row['content_type'],
                voice_settings=dict(voice) if voice else None,
                story_profile=story_profile,
                language=row['language'],
            )
            if len(resolved_cast) > 3:
                raise HTTPException(400, 'Motion comic supports up to three speakers.')
            speaker_order = list(dict.fromkeys(factory_cast._normalize_speaker_name(speaker) for speaker, _ in lines))
            slot_by_key = {char['key']: char['slot'] for char in resolved_cast}
            roles = {f'speaker-{n + 1}': f"comic-{slot_by_key[key]}.jpg" for n, key in enumerate(speaker_order)}
            roles['cutaway'] = 'comic-cutaway.jpg'
            if role not in roles:
                raise HTTPException(400, 'Choose a valid speaker or establishing shot.')
            data = await file.read(10 * 1024 * 1024 + 1)
            if len(data) > 10 * 1024 * 1024:
                raise HTTPException(413, 'Choose an image smaller than 10 MB.')
            try:
                with Image.open(io.BytesIO(data)) as image:
                    if image.width * image.height > 30_000_000:
                        raise ValueError('Image too large')
                    image.load()
                    normalized = ImageOps.fit(image.convert('RGB'), (864, 1536), method=Image.Resampling.LANCZOS)
            except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError):
                raise HTTPException(400, 'Choose a valid image under 30 megapixels.')
            folder = library.root / 'factory' / str(idea_id) / factory_render._artwork_folder(
                row['script'],
                dict(voice) if voice else None,
                resolved_cast=resolved_cast if _has_custom_profile(story_profile) else None,
            )
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / roles[role]
            temporary = folder / f'.{target.name}.tmp'
            try:
                normalized.save(temporary, format='JPEG', quality=90)
                os.replace(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
            return {'ok': True, 'role': role}

    @app.post("/api/factory/ideas/{idea_id}/render", status_code=202)
    async def render_factory_skit(idea_id: UUID):
        import factory_render
        async with factory_render_lock:
            if app.state.factory_render_active:
                raise HTTPException(409, "Another skit is rendering. Try again when it finishes.")
            guard = getattr(app.state, 'factory_render_guard', None)
            if guard and not guard():
                raise HTTPException(409, "Wait for processing or deployment to finish before rendering a skit.")
            if shutil.disk_usage(library.root).free < 2 * 1024**3:
                raise HTTPException(507, 'At least 2 GB of free storage is needed to render a skit.')
            with jobs_db._conn() as con:
                con.execute('BEGIN IMMEDIATE')
                ensure_not_publishing(con, idea_id)
                row = con.execute("SELECT i.channel_id,s.script,s.revision,c.content_type,COALESCE(vs.visual_style,'illustrated') AS visual_style,COALESCE((SELECT language FROM factory_script_languages WHERE idea_id=s.idea_id),(SELECT language FROM factory_project_languages WHERE channel_id=c.id),'en') AS language FROM factory_scripts s LEFT JOIN factory_ideas vi ON vi.id=s.idea_id LEFT JOIN factory_visual_styles vs ON vs.channel_id=vi.channel_id "
                                  "JOIN factory_ideas i ON i.id=s.idea_id JOIN factory_channels c ON c.id=i.channel_id "
                                  "WHERE s.idea_id=? AND s.status='approved' AND i.status='approved'", (str(idea_id),)).fetchone()
                voice = con.execute('SELECT v.provider,v.voice_one,v.voice_two FROM factory_voice_settings v '
                                    'JOIN factory_ideas i ON i.channel_id=v.channel_id WHERE i.id=?', (str(idea_id),)).fetchone()
                story_profile = jobs_db.get_story_profile(con, row['channel_id']) if row else None
                active = con.execute("SELECT 1 FROM jobs WHERE status IN ('queued','processing') LIMIT 1").fetchone()
                if not row:
                    raise HTTPException(400, "Approve the idea and script before rendering.")
                if active:
                    raise HTTPException(409, "Wait for video processing to finish before rendering a skit.")
                try:
                    factory_render.dialogue_lines(row['script'])
                except ValueError as exc:
                    raise HTTPException(400, str(exc)) from exc
                row = dict(row)
                previous_render = con.execute('SELECT revision FROM factory_renders WHERE idea_id=?', (str(idea_id),)).fetchone()
                if previous_render and previous_render['revision'] == row['revision']:
                    row['revision'] += 1
                    con.execute('UPDATE factory_scripts SET revision=?,updated_at=? WHERE idea_id=?',
                                (row['revision'], jobs_db._utcnow(), str(idea_id)))
                con.execute("INSERT INTO factory_render_jobs VALUES (?,?,?,?,?) ON CONFLICT(idea_id) DO UPDATE SET "
                            "revision=excluded.revision,status=excluded.status,error=NULL,updated_at=excluded.updated_at",
                            (str(idea_id), row['revision'], 'processing', None, jobs_db._utcnow()))
                con.execute("UPDATE factory_review_queue SET status='needs_review',updated_at=? WHERE idea_id=? AND revision=?",
                            (jobs_db._utcnow(), str(idea_id), row['revision']))
                con.execute("UPDATE factory_publish_queue SET status='cancelled',updated_at=? WHERE idea_id=? AND status='pending'",
                            (jobs_db._utcnow(), str(idea_id)))
            app.state.factory_render_active = True
            output = library.root / 'factory' / str(idea_id) / f'{row["revision"]}.mp4'
            asyncio.create_task(_run_factory_skit(str(idea_id), row['revision'], row['script'], output, dict(voice) if voice else None, row['content_type'], row['visual_style'], story_profile=story_profile, language=row['language']))
            return {"status": "processing"}

    app.state.factory_render_skit = render_factory_skit

    @app.get("/api/factory/ideas/{idea_id}/video")
    def factory_skit_video(idea_id: UUID, inline: bool = False):
        with jobs_db._conn() as con:
            row = con.execute("SELECT r.revision FROM factory_renders r JOIN factory_scripts s ON s.idea_id=r.idea_id "
                              "JOIN factory_ideas i ON i.id=s.idea_id WHERE r.idea_id=? AND r.revision=s.revision "
                              "AND s.status='approved' AND i.status='approved'", (str(idea_id),)).fetchone()
        path = library.root / 'factory' / str(idea_id) / f'{row["revision"]}.mp4' if row else None
        if not path or not path.is_file():
            raise HTTPException(404, "No current skit video is available.")
        return FileResponse(path, media_type='video/mp4', filename='workplace-skit.mp4',
                            content_disposition_type='inline' if inline else 'attachment')

    class FactoryVideoReview(BaseModel):
        status: str
        revision: int

    @app.post('/api/factory/ideas/{idea_id}/{platform}/confirm-not-published')
    def confirm_not_published(idea_id: UUID, platform: str):
        if platform not in {'youtube', 'instagram'}:
            raise HTTPException(404, 'Unknown platform.')
        with jobs_db._conn() as con:
            con.execute('BEGIN IMMEDIATE')
            row = con.execute("SELECT p.revision FROM factory_publications p JOIN factory_scripts s "
                              "ON s.idea_id=p.idea_id AND s.revision=p.revision "
                              "WHERE p.idea_id=? AND p.platform=? AND p.status='uncertain'", (str(idea_id), platform)).fetchone()
            if not row:
                raise HTTPException(409, 'There is no uncertain upload to resolve.')
            con.execute("UPDATE factory_publications SET status='failed',error='Owner confirmed no post was published.',updated_at=? "
                        "WHERE idea_id=? AND revision=? AND platform=? AND status='uncertain'",
                        (jobs_db._utcnow(), str(idea_id), row['revision'], platform))
        return {'status': 'ready_to_retry'}

    @app.put('/api/factory/ideas/{idea_id}/video/review')
    def review_factory_video(idea_id: UUID, body: FactoryVideoReview):
        if body.status not in {'needs_review', 'approved', 'rejected'}:
            raise HTTPException(400, 'Invalid video review status.')
        with jobs_db._conn() as con:
            con.execute('BEGIN IMMEDIATE')
            ensure_not_publishing(con, idea_id)
            row = con.execute("SELECT s.revision FROM factory_scripts s JOIN factory_ideas i ON i.id=s.idea_id "
                              "JOIN factory_renders r ON r.idea_id=s.idea_id AND r.revision=s.revision "
                              "WHERE i.id=? AND i.status='approved' AND s.status='approved'", (str(idea_id),)).fetchone()
            if con.execute("SELECT 1 FROM factory_render_jobs WHERE idea_id=? AND status='processing'", (str(idea_id),)).fetchone():
                raise HTTPException(409, 'Wait for rendering to finish before reviewing this video.')
            path = library.root / 'factory' / str(idea_id) / f'{body.revision}.mp4'
            if not row or row['revision'] != body.revision or not path.is_file():
                raise HTTPException(409, 'The video is missing or out of date. Render the current approved script first.')
            con.execute('INSERT INTO factory_review_queue VALUES (?,?,?,?) ON CONFLICT(idea_id) DO UPDATE SET '
                        'revision=excluded.revision,status=excluded.status,updated_at=excluded.updated_at',
                        (str(idea_id), body.revision, body.status, jobs_db._utcnow()))
            from factory_schedule import schedule_approved
            if body.status == 'approved':
                schedule_approved(con, str(idea_id), body.revision, library.root)
            else:
                con.execute("UPDATE factory_publish_queue SET status='cancelled',updated_at=? WHERE idea_id=? AND revision=? AND status='pending'",
                            (jobs_db._utcnow(), str(idea_id), body.revision))
        return {'status': body.status, 'revision': body.revision}

    class SourceChannel(BaseModel):
        url: str

    @app.get("/api/source-channels")
    def list_source_channels():
        with jobs_db._conn() as con:
            rows = con.execute(
                "SELECT c.id, c.url, c.created_at, s.checked_at, s.error "
                "FROM source_channels c LEFT JOIN source_channel_state s ON s.channel_id=c.id "
                "ORDER BY c.created_at DESC, c.rowid DESC"
            ).fetchall()
        return {"channels": [dict(row) for row in rows]}

    @app.post("/api/source-channels", status_code=201)
    def add_source_channel(channel: SourceChannel):
        try:
            parsed = urlsplit(channel.url.strip())
            host = (parsed.hostname or "").lower()
            parts = [part for part in parsed.path.split("/") if part]
            if (parsed.scheme != "https" or host not in {"youtube.com", "www.youtube.com", "m.youtube.com"}
                    or parsed.username or parsed.password or parsed.port
                    or not parts):
                raise ValueError()
            if parts[0].startswith("@") and len(parts[0]) > 1:
                path = parts[0]
            elif len(parts) >= 2 and parts[0] in {"channel", "c", "user"}:
                path = "/".join(parts[:2])
            else:
                raise ValueError()
            if any(not re.fullmatch(r"[A-Za-z0-9_@.\-]+", part) for part in path.split("/")):
                raise ValueError()
            url = "https://www.youtube.com/" + path
        except ValueError:
            raise HTTPException(400, "Enter a YouTube channel URL, such as youtube.com/@channel.")
        channel_id = str(uuid4())
        try:
            with jobs_db._conn() as con:
                con.execute("INSERT INTO source_channels (id, url, created_at) VALUES (?, ?, ?)",
                            (channel_id, url, jobs_db._utcnow()))
        except sqlite3.IntegrityError:
            raise HTTPException(409, "That channel is already in your list.")
        return {"id": channel_id, "url": url}

    @app.delete("/api/source-channels/{channel_id}", status_code=204)
    def delete_source_channel(channel_id: UUID):
        with jobs_db._conn() as con:
            con.execute("DELETE FROM source_channel_state WHERE channel_id=?", (str(channel_id),))
            con.execute("DELETE FROM source_video_stats WHERE video_id IN "
                        "(SELECT video_id FROM source_videos WHERE channel_id=?)", (str(channel_id),))
            con.execute("DELETE FROM source_videos WHERE channel_id=?", (str(channel_id),))
            result = con.execute("DELETE FROM source_channels WHERE id=?", (str(channel_id),))
        if not result.rowcount:
            raise HTTPException(404, "Channel not found.")
        return Response(status_code=204)

    class SourceTopics(BaseModel):
        topics: str

    @app.get("/api/source-topics")
    def source_topics():
        return {"topics": jobs_db.get_setting("source_topics") or ""}

    @app.put("/api/source-topics")
    def update_source_topics(body: SourceTopics):
        topics = body.topics.strip()
        if len(topics) > 500:
            raise HTTPException(400, "Topics must be under 500 characters.")
        jobs_db.save_settings({"source_topics": topics})
        return {"topics": topics}

    class SourceAutomation(BaseModel):
        enabled: bool

    @app.get("/api/source-automation")
    def source_automation_status():
        from source_automation import enabled
        return {"enabled": enabled()}

    @app.put("/api/source-automation")
    def update_source_automation(body: SourceAutomation):
        jobs_db.save_settings({"source_auto_enabled": "1" if body.enabled else "0"})
        return {"enabled": body.enabled}

    @app.get("/api/source-videos")
    def list_source_videos():
        from source_discovery import title_matches_topics
        with jobs_db._conn() as con:
            rows = con.execute(
                "SELECT v.video_id, v.title, v.published_at, c.url AS channel_url, s.views, s.likes, "
                "a.state AS auto_state, a.message AS auto_message, a.job_id AS auto_job_id "
                "FROM source_videos v JOIN source_channels c ON c.id=v.channel_id "
                "LEFT JOIN source_video_stats s ON s.video_id=v.video_id "
                "LEFT JOIN source_auto_jobs a ON a.video_id=v.video_id "
                "ORDER BY v.published_at DESC LIMIT 100"
            ).fetchall()
        topics = jobs_db.get_setting("source_topics") or ""
        videos = [dict(row) for row in rows]
        for video in videos:
            video["topic_match"] = bool(topics and title_matches_topics(video["title"], topics))
            video["views_per_day"] = None
            if video["views"] is not None and video["published_at"]:
                try:
                    published = datetime.fromisoformat(
                        video["published_at"].replace("Z", "+00:00"))
                    age = (datetime.now(timezone.utc) - published).total_seconds()
                    video["views_per_day"] = round(video["views"] / max(age / 86400, 1))
                except (ValueError, TypeError):
                    pass
        videos.sort(key=lambda video: (video["topic_match"], video["views_per_day"] or -1,
                                       video["published_at"] or ""), reverse=True)
        return {"videos": videos,
                "statistics_configured": bool(os.environ.get("YOUTUBE_DATA_API_KEY", "").strip())}

    @app.get("/api/library")
    def list_clips():
        return library.clips()

    @app.api_route("/api/library/{job_id}/{index}", methods=["GET", "DELETE"])
    async def clip(request: Request, job_id: UUID, index: int):
        directory = library.root / str(job_id)
        path = directory / f"{index}.mp4"
        manifest = directory / "index.json"
        try:
            entries = json.loads(manifest.read_text())
            entry = next(item for item in entries if item.get("index") == index)
        except (FileNotFoundError, ValueError, StopIteration):
            raise HTTPException(404, "Clip no longer in library.")
        receipts_path = directory / ".drive-receipts.json"
        try:
            receipts = json.loads(receipts_path.read_text())
        except (FileNotFoundError, ValueError):
            receipts = {}
        receipt = receipts.get(f"{job_id}-{index}") or {}
        file_id = receipt.get("id")
        if request.method == "DELETE":
            # Removing from the app library leaves any backup in Drive.
            updated = [item for item in entries if item.get("index") != index]
            with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as temporary:
                json.dump(updated, temporary)
                temp_path = temporary.name
            os.replace(temp_path, manifest)
            path.unlink(missing_ok=True)
            return Response(status_code=204)
        if path.is_file():
            return FileResponse(path, filename=entry["filename"], media_type="video/mp4")
        if not file_id or not re.fullmatch(r"[A-Za-z0-9_-]+", file_id):
            raise HTTPException(404, "Clip no longer in library.")
        connection_path = library.root / ".drive-connection.json"
        try:
            connection = json.loads(connection_path.read_text())
        except (FileNotFoundError, ValueError):
            raise HTTPException(409, "Reconnect Google Drive to download this clip.")
        from drive_connection import refresh_access_token
        token = await refresh_access_token(connection)
        client = httpx.AsyncClient(timeout=httpx.Timeout(60, connect=20))
        headers = {"Authorization": "Bearer " + token}
        if request.headers.get("range"):
            headers["Range"] = request.headers["range"]
        try:
            upstream = await client.send(client.build_request(
                "GET", f"https://www.googleapis.com/drive/v3/files/{file_id}",
                params={"alt": "media", "supportsAllDrives": "true"}, headers=headers), stream=True)
        except httpx.HTTPError as exc:
            await client.aclose()
            raise HTTPException(502, "Could not download the clip from Google Drive.") from exc
        if upstream.status_code not in (200, 206):
            await upstream.aclose()
            await client.aclose()
            raise HTTPException(502, "Could not download the clip from Google Drive.")
        async def stream():
            try:
                async for chunk in upstream.aiter_bytes():
                    yield chunk
            finally:
                await upstream.aclose()
                await client.aclose()
        response_headers = {
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(entry["filename"], safe=""),
            "Accept-Ranges": upstream.headers.get("accept-ranges", "bytes"),
        }
        for header in ("content-length", "content-range"):
            if header in upstream.headers:
                response_headers[header] = upstream.headers[header]
        return StreamingResponse(stream(), status_code=upstream.status_code,
                                 media_type="video/mp4", headers=response_headers)
