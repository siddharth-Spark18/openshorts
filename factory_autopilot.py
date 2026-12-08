"""Bounded project production: one original workplace skit at a time."""
import asyncio
import os
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import jobs_db
from fastapi import HTTPException
import factory_instagram
import factory_youtube


def retry_time(status, message, updated_at):
    transient = ('The story service is temporarily unavailable', 'Cloudflare image quota',
                 'Cloudflare could not generate artwork', 'Rendering was interrupted', 'Production was interrupted')
    if status == 'failed' and (message or '').startswith(transient):
        return datetime.fromisoformat(updated_at) + timedelta(minutes=30)
    return None


async def produce_next(app):
    import factory_render
    import factory_story

    key = jobs_db.get_setting('gemini_key') or os.getenv('GEMINI_API_KEY')
    if not key or app.state.factory_render_active:
        return False
    guard = getattr(app.state, 'factory_render_guard', None)
    if guard and not guard():
        return False
    with jobs_db._conn() as con:
        con.execute('BEGIN IMMEDIATE')
        stale_before = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat(timespec='seconds')
        con.execute("UPDATE factory_auto_state SET status='failed',error='Production was interrupted. Retry to continue.',updated_at=? "
                    "WHERE status='generating' AND updated_at<?", (jobs_db._utcnow(), stale_before))
        if con.execute("SELECT 1 FROM factory_auto_state WHERE status IN ('generating','rendering') LIMIT 1").fetchone():
            return False
        rows = con.execute("SELECT c.id,c.content_type,p.style,p.daily_target,COALESCE((SELECT language FROM factory_project_languages WHERE channel_id=c.id),'en') AS language,COALESCE(a.status,'idle') AS auto_status,a.updated_at AS last_attempt,a.error AS last_error "
                           "FROM factory_channels c JOIN factory_project_settings p ON p.channel_id=c.id "
                           "LEFT JOIN factory_auto_state a ON a.channel_id=c.id "
                           "WHERE c.content_type IN ('workplace_skits','mystery_stories','custom_stories') AND p.publishing_mode='automatic' ORDER BY c.created_at").fetchall()
        chosen = None
        for row in rows:
            if row['auto_status'] == 'failed':
                # A transient provider outage can outlast request-level retries.
                retry = retry_time(row['auto_status'], row['last_error'], row['last_attempt'])
                if retry is None or retry > datetime.now(timezone.utc):
                    continue
            youtube = factory_youtube.read_connection(app.state.factory_library.root, row['id'])
            instagram = factory_instagram.read_connection(app.state.factory_library.root, row['id'])
            connected = [platform for platform, ready in (('youtube', bool(youtube.get('refresh_token'))),
                         ('instagram', factory_instagram.connection_active(instagram))) if ready]
            # Without a destination nothing can leave the queue, so do not
            # spend compute or generate an unbounded backlog of skits.
            if not connected:
                continue
            buffered = con.execute("SELECT COUNT(DISTINCT idea_id) AS n FROM factory_publish_queue WHERE channel_id=? AND status IN ('pending','processing') AND platform IN (%s)" % ','.join('?' for _ in connected), (row['id'], *connected)).fetchone()['n']
            if buffered < row['daily_target']:
                chosen = row
                break
        if not chosen:
            return False
        con.execute("INSERT INTO factory_auto_state VALUES (?,'generating',NULL,?) ON CONFLICT(channel_id) DO UPDATE SET status='generating',error=NULL,updated_at=excluded.updated_at",
                    (chosen['id'], jobs_db._utcnow()))
        unfinished = con.execute("SELECT i.id FROM factory_auto_ideas a JOIN factory_ideas i ON i.id=a.idea_id "
            "JOIN factory_scripts s ON s.idea_id=i.id AND s.status='approved' "
            "LEFT JOIN factory_renders r ON r.idea_id=i.id AND r.revision=s.revision "
            "WHERE a.channel_id=? AND i.status='approved' AND r.idea_id IS NULL ORDER BY a.created_at LIMIT 1", (chosen['id'],)).fetchone()
    try:
        if unfinished:
            idea_id = unfinished['id']
        else:
            import factory_performance
            with jobs_db._conn() as con:
                refresh = con.execute('SELECT attempted_at FROM factory_performance_refresh WHERE channel_id=?', (chosen['id'],)).fetchone()
            last_refresh = refresh['attempted_at'] if refresh else 0
            now_ts = datetime.now(timezone.utc).timestamp()
            if now_ts - last_refresh >= 12 * 3600:
                with jobs_db._conn() as con:
                    con.execute('INSERT INTO factory_performance_refresh VALUES (?,?) ON CONFLICT(channel_id) DO UPDATE SET attempted_at=excluded.attempted_at', (chosen['id'], now_ts))
                try:
                    await asyncio.wait_for(factory_performance.fetch(app.state.factory_library.root, chosen['id']), timeout=30)
                except Exception as exc:
                    print(f'Performance refresh unavailable: {type(exc).__name__}')
            examples = factory_performance.feedback(chosen['id'])
            with jobs_db._conn() as con:
                recent = [r['idea'] for r in con.execute(
                    'SELECT idea FROM factory_ideas WHERE channel_id=? ORDER BY created_at DESC LIMIT 50',
                    (chosen['id'],)).fetchall()]
                story_profile = jobs_db.get_story_profile(con, chosen['id'])
            has_custom_profile = bool(
                story_profile.get('characters')
                or story_profile.get('scene_preset', 'auto') != 'auto'
                or story_profile.get('voice_three')
            )
            style = chosen['style']
            if recent:
                style += ('\n\nRecently used concepts to avoid repeating, including similar premises or twists:\n' +
                          '\n'.join('- ' + idea[:250] for idea in recent[:12]))
            if examples:
                style += ('\n\nPreviously published concepts with comparatively high engagement; '
                          'use only as inspiration for themes, do not repeat them:\n' +
                          '\n'.join('- ' + example[:400] for example in examples))
            extra_story_kwargs = {
                **({'content_type': chosen['content_type']} if chosen['content_type'] in {'mystery_stories', 'custom_stories'} else {}),
                **({'language': 'hi'} if chosen['language'] == 'hi' else {}),
                **({'story_profile': story_profile} if has_custom_profile else {}),
            }
            ideas = await asyncio.to_thread(factory_story.generate_ideas, style, 3, key, **extra_story_kwargs)
            idea = factory_story.choose_fresh_idea(ideas, recent)
            source = idea + ('\n\nDesired project style: ' + chosen['style'] if chosen['style'] else '')
            for attempt in range(3):
                script = await asyncio.to_thread(factory_story.generate_script, source, key, **extra_story_kwargs)
                try:
                    factory_story.validate_automatic_script(script, **({'language': 'hi'} if chosen['language'] == 'hi' else {}))
                    break
                except ValueError:
                    if attempt == 2:
                        raise factory_story.ScriptQualityError('Automatic production could not create a usable script after three attempts.')
            idea_id, now = str(uuid4()), jobs_db._utcnow()
            with jobs_db._conn() as con:
                con.execute('BEGIN IMMEDIATE')
                still_auto = con.execute("SELECT 1 FROM factory_project_settings WHERE channel_id=? AND publishing_mode='automatic'", (chosen['id'],)).fetchone()
                if not still_auto:
                    con.execute("UPDATE factory_auto_state SET status='idle',updated_at=? WHERE channel_id=?", (jobs_db._utcnow(), chosen['id']))
                    return False
                con.execute("INSERT INTO factory_ideas VALUES (?,?,?,'approved',?,?)", (idea_id, chosen['id'], idea, now, now))
                con.execute("INSERT INTO factory_scripts VALUES (?,?,'approved',1,?)", (idea_id, script, now))
                con.execute("INSERT INTO factory_script_languages VALUES (?,?) ON CONFLICT(idea_id) DO UPDATE SET language=excluded.language", (idea_id, chosen['language']))
                con.execute('INSERT INTO factory_auto_ideas VALUES (?,?,?)', (idea_id, chosen['id'], now))
        with jobs_db._conn() as con:
            con.execute("UPDATE factory_auto_state SET status='rendering',updated_at=? WHERE channel_id=?", (jobs_db._utcnow(), chosen['id']))
        await app.state.factory_render_skit(UUID(idea_id))
        return True
    except HTTPException as exc:
        with jobs_db._conn() as con:
            con.execute("UPDATE factory_auto_state SET status=?,error=?,updated_at=? WHERE channel_id=?",
                        ('idle' if exc.status_code == 409 else 'failed', None if exc.status_code == 409 else str(exc.detail), jobs_db._utcnow(), chosen['id']))
        return False
    except Exception as exc:
        from google.genai import errors as genai_errors
        print(f'Automatic production failed: {type(exc).__name__}')
        message = (str(exc) if isinstance(exc, factory_story.ScriptQualityError) else
                   'The story service is temporarily unavailable after several attempts. Retry production later.'
                   if (isinstance(exc, genai_errors.ServerError) or getattr(exc, 'code', None) == 429) else
                   'Automatic production stopped. Check your Gemini key, storage, and server logs, then retry.')
        with jobs_db._conn() as con:
            con.execute("UPDATE factory_auto_state SET status='failed',error=?,updated_at=? WHERE channel_id=?",
                        (message, jobs_db._utcnow(), chosen['id']))
        return False


async def worker(app, can_run):
    while True:
        if can_run():
            try:
                await produce_next(app)
            except Exception as exc:
                print(f'Automatic production worker failed: {type(exc).__name__}')
        await asyncio.sleep(30)
