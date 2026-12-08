import json
import subprocess
import wave
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageChops

import factory_autopilot
import factory_cast
import factory_metadata
import factory_render
import factory_stage
import factory_story
import jobs_db
from owner_workspace import ClipLibrary, install


def test_configured_cast_preserves_character_and_voice_when_speaking_order_changes():
    profile = {
        'scene_preset': 'break_room',
        'captions_enabled': True,
        'music_enabled': True,
        'voice_three': 'af_bella',
        'characters': [
            {'name': 'Neha', 'role': 'designer', 'presentation': 'woman', 'skin_tone': 'warm',
             'hair_style': 'long_wavy', 'hair_color': 'black', 'outfit_style': 'sweater',
             'outfit_color': 'terracotta', 'accessory': 'none', 'prop': 'laptop', 'voice': 'af_heart'},
            {'name': 'Karan', 'role': 'client', 'presentation': 'man', 'skin_tone': 'fair',
             'hair_style': 'short_part', 'hair_color': 'espresso', 'outfit_style': 'polo',
             'outfit_color': 'teal', 'accessory': 'none', 'prop': 'coffee_cup', 'voice': 'am_adam'},
            {'name': 'Meera', 'role': 'friend', 'presentation': 'woman', 'skin_tone': 'tan',
             'hair_style': 'ponytail', 'hair_color': 'black', 'outfit_style': 'blazer',
             'outfit_color': 'sage', 'accessory': 'glasses', 'prop': 'clipboard', 'voice': 'af_bella'},
        ],
    }
    voices = {'provider': 'kokoro', 'voice_one': 'af_nova', 'voice_two': 'am_michael'}
    order_a = [('Neha', 'Hi.'), ('Karan', 'Hey.'), ('Meera', 'Hello.')]
    order_b = [('Karan', 'Hey.'), ('Meera', 'Hello.'), ('Neha', 'Hi.')]

    cast_a = {c['key']: c for c in factory_cast.resolve_cast(order_a, content_type='custom_stories', voice_settings=voices, story_profile=profile)}
    cast_b = {c['key']: c for c in factory_cast.resolve_cast(order_b, content_type='custom_stories', voice_settings=voices, story_profile=profile)}

    for name in ('neha', 'karan', 'meera'):
        assert cast_a[name]['slot'] == cast_b[name]['slot']
        assert cast_a[name]['voice'] == cast_b[name]['voice']
        assert cast_a[name]['presentation'] == cast_b[name]['presentation']
        assert cast_a[name]['outfit_color'] == cast_b[name]['outfit_color']

    assert cast_a['neha']['voice'] == 'af_heart'
    assert cast_a['karan']['voice'] == 'am_adam'
    assert cast_a['meera']['voice'] == 'af_bella'
    assert len({c['slot'] for c in cast_a.values()}) == 3


def test_kokoro_render_uses_character_assigned_voices_for_three_speakers(tmp_path, monkeypatch):
    calls = []

    def fake_kokoro(command, **kwargs):
        calls.append(json.loads(kwargs['input']))
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(factory_render.subprocess, 'run', fake_kokoro)
    profile = {
        'characters': [
            {'name': 'Maya', 'presentation': 'woman', 'voice': 'af_heart'},
            {'name': 'Jordan', 'presentation': 'man', 'voice': 'am_adam'},
            {'name': 'Priya', 'presentation': 'woman', 'voice': 'bf_emma'},
        ]
    }
    script = 'Jordan: First.\nPriya: Second.\nMaya: Third.\nJordan: Fourth.'
    with pytest.raises(Exception):
        factory_render.render(
            script,
            tmp_path / 'out.mp4',
            voice_settings={'provider': 'kokoro', 'voice_one': 'af_sky', 'voice_two': 'am_puck'},
            story_profile=profile,
        )
    assert [item['voice'] for item in calls[0]] == ['am_adam', 'bf_emma', 'af_heart', 'am_adam']


def test_scene_resolution_avoids_hardcoded_office_for_other_projects():
    assert factory_cast.resolve_scene('[Setting: sunny park]\nAlex: Hi.', content_type='custom_stories') == 'outdoor'
    assert factory_cast.resolve_scene('Alex: Hi.', content_type='custom_stories', style='Warm family drama at home') == 'living_room'
    assert factory_cast.resolve_scene('[Setting: office]\nAlex: Hi.', content_type='custom_stories', story_profile={'scene_preset': 'break_room'}) == 'break_room'
    assert factory_cast.resolve_scene('A: Who knocked?', content_type='mystery_stories') == 'mystery'


def test_hindi_metadata_stays_in_hindi_and_english_stays_english(monkeypatch):
    monkeypatch.setattr(factory_metadata.jobs_db, 'get_setting', lambda key: None)
    monkeypatch.delenv('GEMINI_API_KEY', raising=False)
    hi_yt = factory_metadata.generate('आइडिया', 'Title: पाँच मिनट का काम\nAsha: सुनो।', 'youtube', content_type='custom_stories', language='hi')
    hi_ig = factory_metadata.generate('आइडिया', 'Title: पाँच मिनट का काम\nAsha: सुनो।', 'instagram', content_type='workplace_skits', language='hi')
    assert 'पाँच मिनट का काम' in hi_yt['title']
    assert 'कहानी' in hi_yt['description']
    assert 'स्किट' in hi_ig['caption']

    # If Gemini returns English for a Hindi project, metadata falls back to Hindi.
    monkeypatch.setattr(factory_metadata.jobs_db, 'get_setting', lambda key: 'fake-key')
    from google import genai
    monkeypatch.setattr(genai, 'Client', lambda **kwargs: SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(
        factory_story,
        '_generate_with_retry',
        lambda client, **kwargs: SimpleNamespace(text='{"title": "English Title", "description": "English description"}'),
    )
    enforced_hi = factory_metadata.generate('आइडिया', 'Title: मेरा घर\nAsha: नमस्ते।', 'youtube', language='hi')
    assert 'मेरा घर' in enforced_hi['title']


def test_custom_stories_allows_illustrated_and_persists_story_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    app = FastAPI()
    install(app, 'password', ClipLibrary(tmp_path / 'library'))
    with TestClient(app) as client:
        client.post('/owner/login', data={'password': 'password'})
        res = client.post('/api/factory/channels', json={
            'name': 'Cafe Stories',
            'content_type': 'custom_stories',
            'visual_style': 'illustrated',
            'language': 'en',
            'style': 'Cozy cafe banter',
            'story_profile': {
                'scene_preset': 'break_room',
                'captions_enabled': False,
                'music_enabled': True,
                'characters': [
                    {'name': 'Tara', 'role': 'barista', 'presentation': 'woman', 'outfit_color': 'sage'},
                    {'name': 'Leo', 'role': 'regular', 'presentation': 'man', 'outfit_color': 'navy'},
                ],
            },
        })
        assert res.status_code == 201
        cid = res.json()['id']
        ch = client.get('/api/factory/channels', params={'project': cid}).json()['channels'][0]
        assert ch['settings']['visual_style'] == 'illustrated'
        assert ch['story_profile']['scene_preset'] == 'break_room'
        assert ch['story_profile']['captions_enabled'] is False
        assert [c['name'] for c in ch['story_profile']['characters']] == ['Tara', 'Leo']


def test_stage_renderer_places_distinct_characters_and_respects_optional_captions():
    cast = factory_cast.resolve_cast(
        [('Maya', 'Hey Jordan.'), ('Jordan', 'Wait what?')],
        content_type='workplace_skits',
        voice_settings={'provider': 'kokoro', 'voice_one': 'af_heart', 'voice_two': 'am_adam'},
    )
    with_cap = factory_stage.StageRenderer('Title', cast, 'office', captions_enabled=True)
    no_cap = factory_stage.StageRenderer('Title', cast, 'office', captions_enabled=False)

    stage = with_cap.compose_stage(active_key='maya', speaker_emotion='happy', mouth=2, gesture=1, blink=False)
    frame_a = Image.frombytes('RGB', (1080, 1920), with_cap.frame_from_stage(stage, shot='wide', focus_x=None, caption_text='Hey Jordan.'))
    frame_b = Image.frombytes('RGB', (1080, 1920), no_cap.frame_from_stage(stage, shot='wide', focus_x=None, caption_text='Hey Jordan.'))
    frame_close = Image.frombytes('RGB', (1080, 1920), with_cap.frame_from_stage(stage, shot='speaker', focus_x=with_cap.anchors[0], zoom=1.6, caption_text='Hey Jordan.'))

    assert frame_a.size == (1080, 1920)
    assert ImageChops.difference(frame_a, frame_b).getbbox() is not None
    assert ImageChops.difference(frame_a, frame_close).getbbox() is not None
    assert len(with_cap.anchors) == 2 and with_cap.anchors[0] != with_cap.anchors[1]


def test_shot_plan_produces_wide_speaker_and_reaction_shots():
    lines = [('Maya', 'Line 1'), ('Jordan', 'Line 2'), ('Maya', 'Line 3'), ('Jordan', 'Line 4')]
    emotions = ['neutral', 'angry', 'smug', 'frustrated']
    plan = factory_stage.build_shot_plan(lines, emotions, 'Maya: Line 1\nJordan: [angry] Line 2\nMaya: [smug] Line 3\nJordan: [frustrated] Line 4')
    assert plan[0]['shot'] == 'wide'
    assert any(item['shot'] == 'speaker' for item in plan)
    assert plan[-1]['end_wide_reaction'] is True


def test_byte_lru_and_tight_caption_pill_stay_within_memory_bounds():
    cache = factory_stage.ByteLRU(max_bytes=1024, max_items=2)
    cache.put('a', 'x', 600)
    cache.put('b', 'y', 600)  # evicts 'a' by byte bound
    assert cache.get('a') is None
    assert cache.total_bytes == 600
    cache.put('c', 'z', 200)
    cache.put('d', 'w', 200)  # evicts 'b' by max_items=2
    assert cache.get('b') is None
    assert cache.total_bytes <= 1024

    pill, dest_x, dest_y = factory_stage.render_caption_pill('Short test line.', scene='office')
    pill_bytes = pill.width * pill.height * len(pill.getbands())
    assert pill_bytes < 1_000_000  # tightly cropped, nowhere near 1080*1920*4 (~8.3 MB)
    assert 0 <= dest_x < factory_stage.OUT_W
    assert 0 <= dest_y < factory_stage.SAFE_CAPTION_BOTTOM_Y


def test_stalled_ffmpeg_process_is_terminated_within_timeout(tmp_path, monkeypatch):
    import os
    import signal

    pid_file = tmp_path / 'stalled.pid'
    fake_ffmpeg = tmp_path / 'fake-ffmpeg'
    fake_ffmpeg.write_text(
        '#!/bin/sh\n'
        f'echo $$ > {str(pid_file)!r}\n'
        'sleep 30\n',
        encoding='utf-8',
    )
    fake_ffmpeg.chmod(0o755)

    fake_tts = tmp_path / 'fake-tts'
    fake_tts.write_text(
        '#!/usr/bin/env python3\n'
        'import sys, wave\n'
        'out = sys.argv[sys.argv.index("-w") + 1]\n'
        'with wave.open(out, "wb") as w:\n'
        '    w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)\n'
        '    w.writeframes(b"\\x00\\x10" * 6000)\n',
        encoding='utf-8',
    )
    fake_tts.chmod(0o755)

    monkeypatch.setenv('FACTORY_FFMPEG_TIMEOUT', '1.0')
    with pytest.raises(factory_render.RenderQualityError, match='timed out|failed'):
        factory_render.render(
            'Maya: Testing timeout.\nJordan: Checking reaper.',
            tmp_path / 'out.mp4',
            speech_command=str(fake_tts),
            ffmpeg_command=str(fake_ffmpeg),
            story_profile={'captions_enabled': False, 'music_enabled': False},
        )
    assert pid_file.is_file()
    pid = int(pid_file.read_text().strip())
    # Reaped child should no longer be alive.
    alive = True
    try:
        os.kill(pid, 0)
    except OSError:
        alive = False
    else:
        os.kill(pid, signal.SIGKILL)
    assert not alive


def test_language_and_voice_provider_switches_reconcile_story_profile_atomically(tmp_path, monkeypatch):
    import factory_tts

    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    app = FastAPI()
    install(app, 'password', ClipLibrary(tmp_path / 'library'))

    with TestClient(app) as client:
        client.post('/owner/login', data={'password': 'password'})
        create_res = client.post('/api/factory/channels', json={
            'name': 'Bilingual Story',
            'content_type': 'custom_stories',
            'visual_style': 'illustrated',
            'language': 'en',
            'style': 'Warm neighborhood comedy',
            'story_profile': {
                'voice_three': 'af_bella',
                'characters': [
                    {'name': 'Maya', 'presentation': 'woman', 'voice': 'af_heart'},
                    {'name': 'Jordan', 'presentation': 'man', 'voice': 'am_adam'},
                ],
            },
        })
        assert create_res.status_code == 201
        cid = create_res.json()['id']

        # Switch language to Hindi without clearing old Kokoro character voices in request:
        # must reconcile atomically instead of failing 400.
        sw_res = client.put(f'/api/factory/channels/{cid}/settings', json={
            'name': 'Bilingual Story',
            'content_type': 'custom_stories',
            'visual_style': 'illustrated',
            'language': 'hi',
            'style': 'Warm neighborhood comedy',
            'cadence_hours': 24,
            'posts_per_day': 1,
            'autopilot': False,
            'story_profile': {
                'voice_three': 'af_bella',
                'characters': [
                    {'name': 'Maya', 'presentation': 'woman', 'voice': 'af_heart'},
                    {'name': 'Jordan', 'presentation': 'man', 'voice': 'am_adam'},
                ],
            },
        })
        assert sw_res.status_code == 200
        body = sw_res.json()
        assert body['story_profile']['voice_three'] == ''
        assert [c['voice'] for c in body['story_profile']['characters']] == ['', '']
        ch = client.get('/api/factory/channels', params={'project': cid}).json()['channels'][0]
        assert ch['voice_settings']['provider'] == 'mithi'

        # Switch directly via /voice back to kokoro with incompatible mithi character voices saved.
        client.put(f'/api/factory/channels/{cid}/settings', json={
            'name': 'Bilingual Story',
            'content_type': 'custom_stories',
            'visual_style': 'illustrated',
            'language': 'hi',
            'style': 'Warm neighborhood comedy',
            'cadence_hours': 24,
            'posts_per_day': 1,
            'autopilot': False,
            'story_profile': {
                'voice_three': 'hi_male_2',
                'characters': [
                    {'name': 'Maya', 'presentation': 'woman', 'voice': 'hi_female_1'},
                ],
            },
        })
        v_res = client.put(f'/api/factory/channels/{cid}/voice', json={
            'provider': 'kokoro',
            'voice_one': 'af_heart',
            'voice_two': 'am_adam',
            'voice_three': 'af_bella',
        })
        assert v_res.status_code == 200
        v_body = v_res.json()
        assert v_body['provider'] == 'kokoro'
        assert v_body['story_profile']['voice_three'] == 'af_bella'
        assert v_body['story_profile']['characters'][0]['voice'] == ''

    # Direct cast resolution fails loudly on incompatible explicit character voice for active provider.
    with pytest.raises(factory_tts.SpeechError):
        factory_cast.resolve_cast(
            [('Maya', 'Hello')],
            voice_settings={'provider': 'kokoro', 'voice_one': 'af_heart', 'voice_two': 'am_adam'},
            story_profile={'characters': [{'name': 'Maya', 'presentation': 'woman', 'voice': 'hi_female_1'}]},
        )


def test_motion_comic_honors_captions_and_music_toggles(tmp_path, monkeypatch):
    monkeypatch.setattr(factory_render, '_artwork_folder', lambda *a, **k: 'art')
    art_dir = tmp_path / 'art'
    art_dir.mkdir()
    for name in ('comic-0.jpg', 'comic-1.jpg', 'comic-cutaway.jpg'):
        Image.new('RGB', (64, 64), (30, 40, 60)).save(art_dir / name)

    monkeypatch.setattr(factory_render, '_validate_speech', lambda *a, **k: None)
    monkeypatch.setattr(factory_render, '_validate_video', lambda *a, **k: None)
    monkeypatch.setattr(factory_render, '_synthesize_offline_speech', lambda cmd, text, wav, *a, **k: wav.write_bytes(b'RIFF'))
    monkeypatch.setattr(factory_render, '_speech_poses', lambda wav: [1])

    segment_flags = []
    ffmpeg_cmds = []

    def fake_segment(ffmpeg_command, temp, idx, speaker, title, captions, caption_positions, wav, artwork, segment, *, reveal=0, content_type='mystery_stories', captions_enabled=True):
        segment_flags.append(captions_enabled)
        segment.write_bytes(b'seg')

    def fake_run(cmd, **kwargs):
        ffmpeg_cmds.append(cmd)
        Path_out = __import__('pathlib').Path(cmd[-1])
        Path_out.write_bytes(b'mp4')
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(factory_render, '_render_comic_segment', fake_segment)
    monkeypatch.setattr(factory_render.subprocess, 'run', fake_run)

    factory_render.render(
        'Title: Hidden Key\nMaya: Look.\nJordan: Where?',
        tmp_path / 'out.mp4',
        content_type='mystery_stories',
        visual_style='motion_comic',
        story_profile={'captions_enabled': False, 'music_enabled': False},
    )
    assert segment_flags == [False, False]
    assert not any('amix=' in ' '.join(cmd) for cmd in ffmpeg_cmds)


def test_motion_comic_sparse_cast_uses_separate_cutaway_and_character_presentation(tmp_path, monkeypatch):
    prompts = []
    fake_png = __import__('io').BytesIO()
    Image.new('RGB', (32, 32), (10, 20, 30)).save(fake_png, format='JPEG')
    fake_b64 = __import__('base64').b64encode(fake_png.getvalue()).decode()

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None):
            prompts.append(json['prompt'])
            return SimpleNamespace(
                status_code=200,
                raise_for_status=lambda: None,
                json=lambda: {'success': True, 'result': {'image': fake_b64}},
            )

    import httpx
    monkeypatch.setattr(httpx, 'Client', FakeClient)

    profile = {
        'characters': [
            {'name': 'Asha', 'role': 'analyst', 'presentation': 'woman', 'voice': 'af_heart'},
            {'name': 'Vikram', 'role': 'boss', 'presentation': 'man', 'voice': 'am_adam'},
            {'name': 'Neha', 'role': 'detective', 'presentation': 'woman', 'voice': 'af_bella'},
        ]
    }
    lines = [('Asha', 'Check this.'), ('Neha', 'Found it.')]
    voices = {'provider': 'kokoro', 'voice_one': 'af_heart', 'voice_two': 'am_adam'}
    resolved = factory_cast.resolve_cast(lines, content_type='custom_stories', voice_settings=voices, story_profile=profile)
    cast = [(c['name'], c['slot']) for c in resolved]
    art_dir = tmp_path / 'art'

    artwork = factory_render._generate_comic_art(
        '[Setting: library]\n[Clue: brass key]\nAsha: Check this.\nNeha: Found it.',
        cast,
        {'account_id': '0' * 32, 'api_token': 'tok'},
        art_dir,
        voice_settings=voices,
        content_type='custom_stories',
        resolved_cast=resolved,
    )
    assert set(artwork.keys()) == {'asha', 'neha', '__cutaway__'}
    assert (art_dir / 'comic-0.jpg').is_file()
    assert (art_dir / 'comic-2.jpg').is_file()
    assert (art_dir / 'comic-cutaway.jpg').is_file()
    assert 'woman, detective' in prompts[1]
    assert 'brass key' in prompts[2]


def test_speaker_limits_and_similar_names_and_devanagari_labels():
    # More than 4 distinct speakers is rejected cleanly.
    with pytest.raises(ValueError, match='4 distinct speakers'):
        factory_render.dialogue_lines('A: 1\nB: 2\nC: 3\nD: 4\nE: 5')
    with pytest.raises(ValueError, match='4 distinct speakers'):
        factory_cast.resolve_cast([('A', '1'), ('B', '2'), ('C', '3'), ('D', '4'), ('E', '5')])

    # Similar names ('Alex' vs 'Alex Smith') do not collapse onto the same character slot.
    profile = {
        'characters': [
            {'name': 'Alex Smith', 'presentation': 'man', 'voice': 'am_adam'},
        ]
    }
    cast = factory_cast.resolve_cast(
        [('Alex', 'Hello.'), ('Alex Smith', 'Hi there.')],
        voice_settings={'provider': 'kokoro', 'voice_one': 'af_heart', 'voice_two': 'am_adam'},
        story_profile=profile,
    )
    by_key = {c['key']: c for c in cast}
    assert by_key['alex']['slot'] != by_key['alex smith']['slot']
    assert by_key['alex smith']['voice'] == 'am_adam'

    # Devanagari labels with combining vowel marks parse across dialogue, emotions, and shot plan.
    hi_script = 'Title: दोस्त\nमाया: [surprised] नमस्ते।\n[Reaction: माया awkward]\nराहुल: ठीक है।'
    parsed = factory_render.dialogue_lines(hi_script)
    assert parsed == [('माया', 'नमस्ते।'), ('राहुल', 'ठीक है।')]
    assert factory_render._line_emotions(hi_script) == ['surprised', 'neutral']
    plan = factory_stage.build_shot_plan(parsed, ['surprised', 'neutral'], hi_script)
    assert plan[0]['reaction'] == ('माया', 'awkward')


def test_language_validation_and_long_word_wrapping(monkeypatch):
    # Story validation rejects mismatched scripts.
    with pytest.raises(ValueError, match='English'):
        factory_story.validate_script_language('Title: Good\nMaya: नमस्ते।', 'en')
    with pytest.raises(ValueError, match='Devanagari'):
        factory_story.validate_script_language('Title: English Title\nमाया: नमस्ते।', 'hi')
    assert factory_story.validate_script_language('Title: दोस्ती\nमाया: नमस्ते।', 'hi') is None

    # Metadata never copies a Hindi title into English fallback and rejects mixed-language YouTube payloads.
    monkeypatch.setattr(factory_metadata.jobs_db, 'get_setting', lambda key: None)
    monkeypatch.delenv('GEMINI_API_KEY', raising=False)
    en_fb = factory_metadata.generate('Office prank', 'Title: पाँच मिनट\nMaya: Done.', 'youtube', language='en')
    assert not any('\u0900' <= ch <= '\u097f' for ch in en_fb['title'])

    monkeypatch.setattr(factory_metadata.jobs_db, 'get_setting', lambda key: 'fake-key')
    from google import genai
    monkeypatch.setattr(genai, 'Client', lambda **kwargs: SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(
        factory_story,
        '_generate_with_retry',
        lambda client, **kwargs: SimpleNamespace(text='{"title": "दोस्ती", "description": "English body only #हिंदी"}'),
    )
    enforced = factory_metadata.generate('आइडिया', 'Title: दोस्ती\nमाया: नमस्ते।', 'youtube', language='hi')
    assert 'स्किट' in enforced['description']
    assert 'English body only' not in enforced['description']

    # Long unbroken Latin & Devanagari words stay within overlay width bounds.
    latin_title = factory_stage.render_title_overlay('A' * 60, hindi=False)
    assert latin_title.size == (factory_stage.OUT_W, 300)
    hi_pill, dest_x, _ = factory_stage.render_caption_pill('अ' * 55, scene='office', hindi=True)
    assert dest_x >= 0 and hi_pill.width <= factory_stage.OUT_W


def test_default_casts_keep_stable_slots_across_speaking_orders_for_hindi_mystery_and_custom():
    hi_voices = {'provider': 'mithi', 'voice_one': 'charvi', 'voice_two': 'anirban'}
    en_voices = {'provider': 'kokoro', 'voice_one': 'af_heart', 'voice_two': 'am_adam'}

    cases = [
        ('workplace_skits', 'hi', hi_voices, ('Asha', 'Ravi'), ('Ravi', 'Asha')),
        ('mystery_stories', 'hi', hi_voices, ('Naina', 'Kabir'), ('Kabir', 'Naina')),
        ('mystery_stories', 'en', en_voices, ('Maya', 'Leo'), ('Leo', 'Maya')),
        ('custom_stories', 'en', en_voices, ('Alex', 'Sam'), ('Sam', 'Alex')),
        ('custom_stories', 'hi', hi_voices, ('Asha', 'Ravi'), ('Ravi', 'Asha')),
    ]
    for content_type, lang, voices, order_a, order_b in cases:
        res_a = {
            c['key']: c
            for c in factory_cast.resolve_cast(
                [(order_a[0], 'First'), (order_a[1], 'Second')],
                content_type=content_type,
                voice_settings=voices,
                language=lang,
            )
        }
        res_b = {
            c['key']: c
            for c in factory_cast.resolve_cast(
                [(order_b[0], 'First'), (order_b[1], 'Second')],
                content_type=content_type,
                voice_settings=voices,
                language=lang,
            )
        }
        for name in order_a:
            key = factory_cast._normalize_speaker_name(name)
            assert res_a[key]['slot'] == res_b[key]['slot']
            assert res_a[key]['voice'] == res_b[key]['voice']
            assert res_a[key]['presentation'] == res_b[key]['presentation']

    # In Hindi workplace default, Ravi always gets anirban (man) even when speaking first.
    hi_ravi_first = {
        c['key']: c
        for c in factory_cast.resolve_cast(
            [('Ravi', 'सुबह की मीटिंग।'), ('Asha', 'हाँ तैयार हूँ।')],
            content_type='workplace_skits',
            voice_settings=hi_voices,
            language='hi',
        )
    }
    assert hi_ravi_first['ravi']['voice'] == 'anirban'
    assert hi_ravi_first['ravi']['presentation'] == 'man'
    assert hi_ravi_first['asha']['voice'] == 'charvi'
    assert hi_ravi_first['asha']['presentation'] == 'woman'


def test_unicode_apostrophes_combining_marks_and_malformed_speaker_rejection(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    app = FastAPI()
    install(app, 'password', ClipLibrary(tmp_path / 'library'))

    with TestClient(app) as client:
        client.post('/owner/login', data={'password': 'password'})
        created = client.post('/api/factory/channels', json={
            'name': 'Named Cast',
            'content_type': 'custom_stories',
            'visual_style': 'illustrated',
            'language': 'en',
            'story_profile': {
                'characters': [
                    {'name': "O'Connor", 'presentation': 'man', 'voice': 'am_adam'},
                    {'name': 'माया', 'presentation': 'woman', 'voice': 'af_heart'},
                ],
            },
        })
        assert created.status_code == 201

    script = (
        "Title: The Quote\n"
        "Maya: Wait up.\n"
        "O'Connor: I am speaking.\n"
        "[Reaction: O'Connor surprised]\n"
        "माया: नमस्ते।\n"
    )
    parsed = factory_render.dialogue_lines(script)
    assert [s for s, _ in parsed] == ['Maya', "O'Connor", 'माया']
    plan = factory_stage.build_shot_plan(parsed, ['neutral', 'neutral', 'happy'], script)
    assert plan[1]['reaction'] == ("O'Connor", 'surprised')

    cast = factory_cast.resolve_cast(
        parsed,
        content_type='custom_stories',
        voice_settings={'provider': 'kokoro', 'voice_one': 'af_nova', 'voice_two': 'am_michael'},
        story_profile={'characters': [
            {'name': "O'Connor", 'presentation': 'man', 'voice': 'am_adam'},
            {'name': 'माया', 'presentation': 'woman', 'voice': 'af_heart'},
        ]},
    )
    assert {c['key']: c['voice'] for c in cast}["o'connor"] == 'am_adam'

    # Malformed speaker lines fail loudly instead of silently losing dialogue.
    for bad in ("**Maya**: Hello.", "Bad/Name: Hi.", "Maya:   ", "Maya: [sighs]"):
        with pytest.raises(ValueError):
            factory_render.dialogue_lines(bad)


def test_scheduled_video_keeps_language_snapshot_when_project_switches_language(tmp_path, monkeypatch):
    import time
    import httpx
    import factory_instagram
    import factory_youtube

    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    lib = ClipLibrary(tmp_path / 'library')
    app = FastAPI()
    install(app, 'password', lib)
    factory_youtube.install(app, lib)
    factory_instagram.install(app, lib)

    monkeypatch.setattr(factory_render, 'render', lambda script, out, **kw: (out.parent.mkdir(parents=True, exist_ok=True), out.write_bytes(b'video')))
    seen_meta = []
    monkeypatch.setattr(factory_metadata, 'generate', lambda idea, script, platform, **kw: (seen_meta.append((platform, kw.get('language', 'en'))), {'title': 'T', 'description': 'D', 'caption': 'C'})[1])
    monkeypatch.setattr(factory_story, 'generate_script', lambda *a, **k: 'Title: Old English\nMaya: Hello there.\nJordan: Hi.')

    client_type = httpx.AsyncClient

    def fake_http(**kwargs):
        async def handle(request):
            url = str(request.url)
            if url == factory_youtube.TOKEN_URL:
                return httpx.Response(200, json={'access_token': 'access'})
            if 'googleapis.com' in url:
                if request.method == 'POST':
                    return httpx.Response(200, headers={'location': 'https://www.googleapis.com/upload/session'})
                await request.aread()
                return httpx.Response(201, json={'id': 'yt-123'})
            if request.url.path.endswith('/media'):
                return httpx.Response(200, json={'id': '101'})
            if request.method == 'GET':
                return httpx.Response(200, json={'status_code': 'FINISHED'})
            return httpx.Response(200, json={'id': '102'})
        return client_type(transport=httpx.MockTransport(handle), **kwargs)

    monkeypatch.setattr(httpx, 'AsyncClient', fake_http)
    monkeypatch.setenv('YOUTUBE_CLIENT_ID', 'client-id')
    monkeypatch.setenv('YOUTUBE_CLIENT_SECRET', 'client-secret')
    monkeypatch.setenv('FACTORY_PUBLIC_SITE_URL', 'https://example.com')

    with TestClient(app) as client:
        client.post('/owner/login', data={'password': 'password'})
        monkeypatch.setenv('GEMINI_API_KEY', 'fake-key')
        ch = client.post('/api/factory/channels', json={'name': 'Lang Test', 'content_type': 'workplace_skits', 'language': 'en'}).json()
        cid = ch['id']
        factory_youtube.write_connection(lib.root, cid, {'refresh_token': 'rt', 'channel_id': 'UC1'})
        factory_instagram.write_connection(lib.root, cid, {'access_token': 'tok', 'user_id': '100', 'auth_mode': 'unified', 'issued_at': time.time(), 'expires_at': None})
        idea_id = client.post(f'/api/factory/channels/{cid}/ideas', json={'idea': 'Office joke'}).json()['id']
        client.patch(f'/api/factory/ideas/{idea_id}', json={'status': 'approved'})
        client.post(f'/api/factory/ideas/{idea_id}/script')
        client.patch(f'/api/factory/ideas/{idea_id}/script/review', json={'status': 'approved', 'revision': 1})
        assert client.post(f'/api/factory/ideas/{idea_id}/render').status_code == 202
        for _ in range(40):
            items = client.get('/api/factory/channels', params={'project': cid}).json()['channels'][0]['ideas']
            if items[0]['render_status'] == 'completed':
                break
            time.sleep(0.05)
        assert items[0]['render_status'] == 'completed'
        rev = client.put(f'/api/factory/ideas/{idea_id}/video/review', json={'status': 'approved', 'revision': items[0]['script_revision']})
        assert rev.status_code == 200

        # Switch project language to Hindi AFTER English video was rendered/approved.
        sw = client.put(f'/api/factory/channels/{cid}/settings', json={
            'name': 'Lang Test',
            'content_type': 'workplace_skits',
            'language': 'hi',
            'style': '',
            'daily_target': 1,
            'publishing_mode': 'manual',
        })
        assert sw.status_code == 200

        # Publishing the previously rendered English video must still use English metadata!
        assert client.post(f'/api/factory/ideas/{idea_id}/youtube/publish').status_code == 200
        assert client.post(f'/api/factory/ideas/{idea_id}/instagram/publish').status_code == 200

    assert seen_meta == [('youtube', 'en'), ('instagram', 'en')]


def test_manual_script_generation_rejects_structural_defects(tmp_path, monkeypatch):
    bad_scripts = [
        'Title: Five\nA: 1.\nB: 2.\nC: 3.\nD: 4.\nE: 5.',
        'Title: Empty\n[No dialogue]',
        'Title: Too Long\nMaya: ' + ('word ' * 35),
    ]
    for bad in bad_scripts:
        client_stub = SimpleNamespace(
            models=SimpleNamespace(generate_content=lambda bad=bad, **kwargs: SimpleNamespace(text=bad)),
            close=lambda: None,
        )
        monkeypatch.setattr(factory_story.genai, 'Client', lambda **kwargs: client_stub)
        with pytest.raises(ValueError):
            factory_story.generate_script('Office joke', 'fake-key')

    # Endpoint returns 422 rather than saving an unrenderable manual script draft.
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    app = FastAPI()
    install(app, 'password', ClipLibrary(tmp_path / 'library'))
    client_stub = SimpleNamespace(
        models=SimpleNamespace(generate_content=lambda **kwargs: SimpleNamespace(text='Title: Five\nA: 1.\nB: 2.\nC: 3.\nD: 4.\nE: 5.')),
        close=lambda: None,
    )
    monkeypatch.setattr(factory_story.genai, 'Client', lambda **kwargs: client_stub)
    monkeypatch.setenv('GEMINI_API_KEY', 'fake-key')
    with TestClient(app) as client:
        client.post('/owner/login', data={'password': 'password'})
        cid = client.post('/api/factory/channels', json={'name': 'Val', 'content_type': 'workplace_skits'}).json()['id']
        idea_id = client.post(f'/api/factory/channels/{cid}/ideas', json={'idea': 'Joke'}).json()['id']
        client.patch(f'/api/factory/ideas/{idea_id}', json={'status': 'approved'})
        res = client.post(f'/api/factory/ideas/{idea_id}/script')
        assert res.status_code == 422


def test_devanagari_conjunct_grapheme_clusters_stay_intact_across_wrap_boundaries():
    assert factory_stage._grapheme_clusters('क्षमा') == ['क्ष', 'मा']
    assert factory_stage._grapheme_clusters('त्र्यंबक') == ['त्र्यं', 'ब', 'क']
    assert factory_stage._grapheme_clusters('क्\u200dष') == ['क्\u200dष']

    from PIL import ImageDraw
    draw = ImageDraw.Draw(Image.new('RGBA', (16, 16)))
    font = factory_stage.load_font(36, bold=True, hindi=True)
    conjunct_word = 'क्ष' * 10
    single_w = draw.textlength('क्ष', font=font)
    max_w = int(single_w * 3.1)
    wrapped = factory_stage._wrap_text_to_width(conjunct_word, draw, font, max_w)
    assert len(wrapped) >= 3
    for chunk in wrapped:
        assert not chunk.startswith('\u094d')
        assert not chunk.endswith('\u094d')
        assert all(c == 'क्ष' for c in factory_stage._grapheme_clusters(chunk))
    assert ''.join(wrapped) == conjunct_word


def test_default_mystery_casts_align_voices_and_presentations_in_both_languages():
    en_voices = {'provider': 'kokoro', 'voice_one': 'af_heart', 'voice_two': 'am_adam'}
    en_cast = {
        c['key']: c
        for c in factory_cast.resolve_cast(
            [('Leo', 'Look at the lock.'), ('Maya', 'Who opened it?'), ('Clara', 'Check the ledger.')],
            content_type='mystery_stories',
            voice_settings=en_voices,
            language='en',
        )
    }
    assert en_cast['leo']['slot'] == 0 and en_cast['leo']['presentation'] == 'man' and en_cast['leo']['voice'] == 'am_adam'
    assert en_cast['maya']['slot'] == 1 and en_cast['maya']['presentation'] == 'woman' and en_cast['maya']['voice'] == 'af_heart'
    assert en_cast['clara']['slot'] == 2 and en_cast['clara']['presentation'] == 'woman' and en_cast['clara']['voice'] == 'af_bella'

    hi_voices = {'provider': 'mithi', 'voice_one': 'charvi', 'voice_two': 'anirban'}
    hi_cast = {
        c['key']: c
        for c in factory_cast.resolve_cast(
            [('Naina', 'यह चाबी किसकी है?'), ('Kabir', 'ताला अंदर से बंद था।'), ('Dev', 'कमरे में कोई नहीं था।')],
            content_type='mystery_stories',
            voice_settings=hi_voices,
            language='hi',
        )
    }
    assert hi_cast['kabir']['slot'] == 0 and hi_cast['kabir']['presentation'] == 'man' and hi_cast['kabir']['voice'] == 'anirban'
    assert hi_cast['naina']['slot'] == 1 and hi_cast['naina']['presentation'] == 'woman' and hi_cast['naina']['voice'] == 'charvi'
    assert hi_cast['dev']['slot'] == 2 and hi_cast['dev']['presentation'] == 'man' and hi_cast['dev']['voice'] == 'nakul'


def test_pre_upgrade_queued_renders_backfill_language_snapshots_on_migration(tmp_path, monkeypatch):
    import sqlite3
    import httpx
    import factory_youtube

    db_path = tmp_path / 'legacy.db'
    con = sqlite3.connect(db_path)
    con.executescript("""
        CREATE TABLE factory_channels (id TEXT PRIMARY KEY, name TEXT NOT NULL, content_type TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE factory_project_languages (channel_id TEXT PRIMARY KEY, language TEXT NOT NULL DEFAULT 'en');
        CREATE TABLE factory_ideas (id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, idea TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE factory_scripts (idea_id TEXT PRIMARY KEY, script TEXT NOT NULL, status TEXT NOT NULL, revision INTEGER NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE factory_renders (idea_id TEXT PRIMARY KEY, revision INTEGER NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE factory_review_queue (idea_id TEXT PRIMARY KEY, revision INTEGER NOT NULL, status TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE factory_publications (idea_id TEXT NOT NULL, revision INTEGER NOT NULL, platform TEXT NOT NULL, status TEXT NOT NULL, remote_id TEXT, error TEXT, updated_at TEXT NOT NULL, PRIMARY KEY(idea_id,revision,platform));
    """)
    cid = '11111111-1111-1111-1111-111111111111'
    en_idea = '22222222-2222-2222-2222-222222222222'
    hi_idea = '33333333-3333-3333-3333-333333333333'
    con.execute("INSERT INTO factory_channels VALUES (?,'Legacy','workplace_skits','now')", (cid,))
    # User switched project language to Hindi AFTER queuing an English render and a Hindi render.
    con.execute("INSERT INTO factory_project_languages VALUES (?,'hi')", (cid,))
    con.execute("INSERT INTO factory_ideas VALUES (?,?,'Old English joke','approved','now','now')", (en_idea, cid))
    con.execute("INSERT INTO factory_scripts VALUES (?,'Title: Coffee\nMaya: Need coffee.\nJordan: Already brewed.','approved',1,'now')", (en_idea,))
    con.execute("INSERT INTO factory_renders VALUES (?,1,'now')", (en_idea,))
    con.execute("INSERT INTO factory_review_queue VALUES (?,1,'approved','now')", (en_idea,))
    con.execute("INSERT INTO factory_ideas VALUES (?,?,'पुराना हिंदी स्किट','approved','now','now')", (hi_idea, cid))
    con.execute("INSERT INTO factory_scripts VALUES (?,'Title: चाय\nAsha: चाय लो।\nRavi: शुक्रिया।','approved',1,'now')", (hi_idea,))
    con.execute("INSERT INTO factory_renders VALUES (?,1,'now')", (hi_idea,))
    con.commit()
    con.close()

    monkeypatch.setattr(jobs_db, '_DB_PATH', str(db_path))
    jobs_db.init_db()

    with jobs_db._conn() as migrated:
        assert migrated.execute('SELECT language FROM factory_render_languages WHERE idea_id=? AND revision=1', (en_idea,)).fetchone()['language'] == 'en'
        assert migrated.execute('SELECT language FROM factory_render_languages WHERE idea_id=? AND revision=1', (hi_idea,)).fetchone()['language'] == 'hi'

    lib = ClipLibrary(tmp_path / 'library')
    video = lib.root / 'factory' / en_idea / '1.mp4'
    video.parent.mkdir(parents=True)
    video.write_bytes(b'video')
    factory_youtube.write_connection(lib.root, cid, {'refresh_token': 'rt', 'channel_id': 'UC1'})
    app = FastAPI()
    install(app, 'password', lib)
    factory_youtube.install(app, lib)

    seen_lang = []
    monkeypatch.setattr(factory_metadata, 'generate', lambda idea, script, platform, **kw: (seen_lang.append(kw.get('language', 'en')), {'title': 'T', 'description': 'D', 'caption': 'C'})[1])

    client_type = httpx.AsyncClient

    def fake_http(**kwargs):
        async def handle(request):
            if str(request.url) == factory_youtube.TOKEN_URL:
                return httpx.Response(200, json={'access_token': 'access'})
            if request.method == 'POST':
                return httpx.Response(200, headers={'location': 'https://www.googleapis.com/upload/session'})
            await request.aread()
            return httpx.Response(201, json={'id': 'yt-1'})
        return client_type(transport=httpx.MockTransport(handle), **kwargs)

    monkeypatch.setattr(httpx, 'AsyncClient', fake_http)
    monkeypatch.setenv('YOUTUBE_CLIENT_ID', 'cid')
    monkeypatch.setenv('YOUTUBE_CLIENT_SECRET', 'csec')

    with TestClient(app) as client:
        client.post('/owner/login', data={'password': 'password'})
        res = client.post(f'/api/factory/ideas/{en_idea}/youtube/publish')
        assert res.status_code == 200
    assert seen_lang == ['en']


def test_manual_script_edits_update_language_snapshot_and_reject_mixed_scripts(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_db, '_DB_PATH', str(tmp_path / 'jobs.db'))
    jobs_db.init_db()
    app = FastAPI()
    install(app, 'password', ClipLibrary(tmp_path / 'library'))
    monkeypatch.setenv('GEMINI_API_KEY', 'fake-key')
    monkeypatch.setattr(factory_story, 'generate_script', lambda *a, **k: 'Title: चाय\nAsha: चाय ठंडी हो गई।\nRavi: फिर बनाओ।')

    with TestClient(app) as client:
        client.post('/owner/login', data={'password': 'password'})
        cid = client.post('/api/factory/channels', json={'name': 'Bilingual Edit', 'content_type': 'workplace_skits', 'language': 'hi'}).json()['id']
        idea_id = client.post(f'/api/factory/channels/{cid}/ideas', json={'idea': 'चाय का ब्रेक'}).json()['id']
        client.patch(f'/api/factory/ideas/{idea_id}', json={'status': 'approved'})
        assert client.post(f'/api/factory/ideas/{idea_id}/script').status_code == 200

        with jobs_db._conn() as con:
            assert con.execute('SELECT language FROM factory_script_languages WHERE idea_id=?', (idea_id,)).fetchone()['language'] == 'hi'

        # Rewrite Hindi script into English -> snapshot updates to 'en'.
        to_en = client.put(f'/api/factory/ideas/{idea_id}/script', json={
            'script': 'Title: Tea Break\nMaya: The tea went cold.\nJordan: Brew another cup.',
            'revision': 1,
        })
        assert to_en.status_code == 200 and to_en.json()['language'] == 'en'
        with jobs_db._conn() as con:
            assert con.execute('SELECT language FROM factory_script_languages WHERE idea_id=?', (idea_id,)).fetchone()['language'] == 'en'

        # Single stray Devanagari char inside English script is rejected 422 without corrupting snapshot.
        mixed = client.put(f'/api/factory/ideas/{idea_id}/script', json={
            'script': 'Title: Tea Break\nMaya: The tea went cold क.\nJordan: Brew another cup.',
            'revision': 2,
        })
        assert mixed.status_code == 422
        with jobs_db._conn() as con:
            assert con.execute('SELECT language FROM factory_script_languages WHERE idea_id=?', (idea_id,)).fetchone()['language'] == 'en'

        # Rewrite back to Hindi -> snapshot updates cleanly to 'hi'.
        to_hi = client.put(f'/api/factory/ideas/{idea_id}/script', json={
            'script': 'Title: नया मोड़\nAsha: फिर से शुरू करें।\nRavi: चलो।',
            'revision': 2,
        })
        assert to_hi.status_code == 200 and to_hi.json()['language'] == 'hi'
        with jobs_db._conn() as con:
            assert con.execute('SELECT language FROM factory_script_languages WHERE idea_id=?', (idea_id,)).fetchone()['language'] == 'hi'


def test_motion_comic_handles_case_equivalent_unicode_speaker_names(tmp_path, monkeypatch):
    import io
    import base64
    import httpx

    fake_jpg = io.BytesIO()
    Image.new('RGB', (64, 64), (30, 40, 60)).save(fake_jpg, format='JPEG')
    fake_b64 = base64.b64encode(fake_jpg.getvalue()).decode()

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None):
            return SimpleNamespace(
                status_code=200,
                raise_for_status=lambda: None,
                json=lambda: {'success': True, 'result': {'image': fake_b64}},
            )

    monkeypatch.setattr(httpx, 'Client', FakeClient)
    monkeypatch.setattr(factory_render, '_validate_speech', lambda *a, **k: None)
    monkeypatch.setattr(factory_render, '_validate_video', lambda *a, **k: None)
    monkeypatch.setattr(factory_render, '_synthesize_offline_speech', lambda cmd, text, wav, *a, **k: wav.write_bytes(b'RIFF'))
    monkeypatch.setattr(factory_render, '_speech_poses', lambda wav: [1])

    looked_up_speakers = []

    real_segment = factory_render._render_comic_segment

    def fake_run(cmd, **kwargs):
        __import__('pathlib').Path(cmd[-1]).write_bytes(b'mp4')
        return SimpleNamespace(returncode=0)

    def spy_segment(ffmpeg_command, temp, idx, speaker, title, captions, caption_positions, wav, artwork, segment, *, reveal=0, content_type='mystery_stories', captions_enabled=True):
        with wave.open(str(wav), 'wb') as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(b'\x00\x10' * 1200)
        real_segment(ffmpeg_command, temp, idx, speaker, title, captions, caption_positions, wav, artwork, segment, reveal=reveal, content_type=content_type, captions_enabled=captions_enabled)
        looked_up_speakers.append((speaker, factory_cast._normalize_speaker_name(speaker)))

    monkeypatch.setattr(factory_render, '_render_comic_segment', spy_segment)
    monkeypatch.setattr(factory_render.subprocess, 'run', fake_run)

    factory_render.render(
        'Title: Street Mystery\nStraße: Look closely.\nSTRASSE: Wait a minute.',
        tmp_path / 'out.mp4',
        content_type='mystery_stories',
        visual_style='motion_comic',
        image_credentials={'account_id': '0' * 32, 'api_token': 'tok'},
    )
    assert looked_up_speakers == [
        ('Straße', 'strasse'),
        ('STRASSE', 'strasse'),
    ]


def test_numeric_only_dialogue_lines_allowed_while_mixed_and_digit_only_scripts_rejected():
    # Numeric/punctuation reply inside otherwise English or Hindi dialogue passes.
    factory_story.validate_script_language(
        'Title: Tabs\nMaya: How many tabs are open?\nJordan: 42!\nMaya: Close half of them.',
        'en',
    )
    factory_story.validate_script_language(
        'Title: गिनती\nAsha: कितने बजे हैं?\nRavi: 42!\nAsha: जल्दी चलो।',
        'hi',
    )

    # Mixed-language dialogue and digit-only scripts still fail cleanly.
    with pytest.raises(ValueError):
        factory_story.validate_script_language('Title: Mixed\nMaya: Hello!\nJordan: नमस्ते।', 'en')
    with pytest.raises(ValueError):
        factory_story.validate_script_language('Title: Count\nMaya: 42!\nJordan: 100!', 'en')
    with pytest.raises(ValueError):
        factory_story.validate_script_language('Title: गिनती\nAsha: 42!\nRavi: 100!', 'hi')


def test_custom_characters_automatic_voice_selection_by_presentation():
    swapped = {'provider': 'kokoro', 'voice_one': 'am_michael', 'voice_two': 'af_bella'}
    profile = {
        'characters': [
            {'name': 'Tara', 'presentation': 'woman', 'voice': ''},
            {'name': 'Karan', 'presentation': 'man', 'voice': ''},
            {'name': 'Dev', 'presentation': 'man', 'voice': ''},
        ]
    }
    cast = {
        c['key']: c
        for c in factory_cast.resolve_cast(
            [('Tara', 'First'), ('Karan', 'Second'), ('Dev', 'Third')],
            content_type='custom_stories',
            voice_settings=swapped,
            story_profile=profile,
        )
    }
    assert cast['tara']['voice'] == 'af_bella' and cast['tara']['presentation'] == 'woman'
    assert cast['karan']['voice'] == 'am_michael' and cast['karan']['presentation'] == 'man'
    assert factory_cast.voice_presentation(cast['dev']['voice']) == 'man'
    assert cast['dev']['voice'] not in {'af_bella', 'am_michael'}

    # Explicit character voice overrides automatic presentation selection, and
    # explicit voice_three overrides third-slot fallback.
    override_profile = {
        'voice_three': 'af_sarah',
        'characters': [
            {'name': 'Tara', 'presentation': 'woman', 'voice': 'bm_daniel'},
            {'name': 'Karan', 'presentation': 'man', 'voice': ''},
            {'name': 'Dev', 'presentation': 'man', 'voice': ''},
        ],
    }
    override_cast = {
        c['key']: c
        for c in factory_cast.resolve_cast(
            [('Dev', 'Third'), ('Karan', 'Second'), ('Tara', 'First')],
            content_type='custom_stories',
            voice_settings=swapped,
            story_profile=override_profile,
        )
    }
    assert override_cast['tara']['voice'] == 'bm_daniel'
    assert override_cast['karan']['voice'] == 'am_michael'
    assert override_cast['dev']['voice'] == 'af_sarah'

    # When no matching presentation exists in voice_settings, fallback is predictable.
    all_male = {'provider': 'kokoro', 'voice_one': 'am_adam', 'voice_two': 'am_michael'}
    no_match = {
        c['key']: c
        for c in factory_cast.resolve_cast(
            [('Tara', 'Hi'), ('Karan', 'Hey')],
            content_type='custom_stories',
            voice_settings=all_male,
            story_profile={'characters': [
                {'name': 'Tara', 'presentation': 'woman', 'voice': ''},
                {'name': 'Karan', 'presentation': 'man', 'voice': ''},
            ]},
        )
    }
    assert no_match['tara']['voice'] == 'am_adam' and no_match['tara']['presentation'] == 'woman'
    assert no_match['karan']['voice'] == 'am_michael' and no_match['karan']['presentation'] == 'man'


def test_legacy_backfill_speaker_labels_ambiguous_and_revisions(tmp_path, monkeypatch):
    import sqlite3
    import httpx
    import factory_youtube

    db_path = tmp_path / 'legacy.db'
    con = sqlite3.connect(db_path)
    con.executescript("""
        CREATE TABLE factory_channels (id TEXT PRIMARY KEY, name TEXT NOT NULL, content_type TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE factory_project_languages (channel_id TEXT PRIMARY KEY, language TEXT NOT NULL DEFAULT 'en');
        CREATE TABLE factory_ideas (id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, idea TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE factory_scripts (idea_id TEXT PRIMARY KEY, script TEXT NOT NULL, status TEXT NOT NULL, revision INTEGER NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE factory_renders (idea_id TEXT PRIMARY KEY, revision INTEGER NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE factory_review_queue (idea_id TEXT PRIMARY KEY, revision INTEGER NOT NULL, status TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE factory_publications (idea_id TEXT NOT NULL, revision INTEGER NOT NULL, platform TEXT NOT NULL, status TEXT NOT NULL, remote_id TEXT, error TEXT, updated_at TEXT NOT NULL, PRIMARY KEY(idea_id,revision,platform));
    """)
    cid = '11111111-1111-1111-1111-111111111111'
    en_hi_speaker = '22222222-2222-2222-2222-222222222222'
    hi_en_speaker = '33333333-3333-3333-3333-333333333333'
    mixed_idea = '44444444-4444-4444-4444-444444444444'
    stale_rev_idea = '55555555-5555-5555-5555-555555555555'
    digits_idea = '66666666-6666-6666-6666-666666666666'

    con.execute("INSERT INTO factory_channels VALUES (?,'Legacy','workplace_skits','now')", (cid,))
    # Project currently set to 'hi', with several pre-upgrade items.
    con.execute("INSERT INTO factory_project_languages VALUES (?,'hi')", (cid,))

    # 1) Hindi speaker name with English spoken dialogue & Title -> 'en'.
    con.execute("INSERT INTO factory_ideas VALUES (?,?,'English with Hindi speaker','approved','now','now')", (en_hi_speaker, cid))
    con.execute("INSERT INTO factory_scripts VALUES (?,'Title: Quick Favors\n[Setting: office]\nमाया: Hello there.\nराहुल: Coffee is ready.','approved',1,'now')", (en_hi_speaker,))
    con.execute("INSERT INTO factory_renders VALUES (?,1,'now')", (en_hi_speaker,))
    con.execute("INSERT INTO factory_review_queue VALUES (?,1,'approved','now')", (en_hi_speaker,))

    # 2) English speaker name & English [Reaction: ...] with Hindi spoken dialogue -> 'hi'.
    con.execute("INSERT INTO factory_ideas VALUES (?,?,'Hindi with English speaker','approved','now','now')", (hi_en_speaker, cid))
    con.execute("INSERT INTO factory_scripts VALUES (?,'Title: चाय\n[Setting: break room]\nMaya: नमस्ते।\n[Reaction: Maya happy]\nJordan: ठीक है।','approved',1,'now')", (hi_en_speaker,))
    con.execute("INSERT INTO factory_renders VALUES (?,1,'now')", (hi_en_speaker,))
    con.execute("INSERT INTO factory_review_queue VALUES (?,1,'approved','now')", (hi_en_speaker,))

    # 3) Mixed dialogue and digits-only -> ambiguous/unavailable -> no fabricated snapshots.
    con.execute("INSERT INTO factory_ideas VALUES (?,?,'Mixed','approved','now','now')", (mixed_idea, cid))
    con.execute("INSERT INTO factory_scripts VALUES (?,'Title: Mix\nMaya: Hello और नमस्ते।','approved',1,'now')", (mixed_idea,))
    con.execute("INSERT INTO factory_renders VALUES (?,1,'now')", (mixed_idea,))
    con.execute("INSERT INTO factory_ideas VALUES (?,?,'Digits','approved','now','now')", (digits_idea, cid))
    con.execute("INSERT INTO factory_scripts VALUES (?,'Maya: 42!','approved',1,'now')", (digits_idea,))
    con.execute("INSERT INTO factory_renders VALUES (?,1,'now')", (digits_idea,))

    # 4) Render revision (1) differs from latest script revision (2) -> do not stamp rev 1 with rev 2's language.
    con.execute("INSERT INTO factory_ideas VALUES (?,?,'Edited after render','approved','now','now')", (stale_rev_idea, cid))
    con.execute("INSERT INTO factory_scripts VALUES (?,'Title: नया\nAsha: अब हिंदी।','approved',2,'now')", (stale_rev_idea,))
    con.execute("INSERT INTO factory_renders VALUES (?,1,'now')", (stale_rev_idea,))
    con.commit()
    con.close()

    monkeypatch.setattr(jobs_db, '_DB_PATH', str(db_path))
    jobs_db.init_db()

    with jobs_db._conn() as migrated:
        assert migrated.execute('SELECT language FROM factory_render_languages WHERE idea_id=? AND revision=1', (en_hi_speaker,)).fetchone()['language'] == 'en'
        assert migrated.execute('SELECT language FROM factory_render_languages WHERE idea_id=? AND revision=1', (hi_en_speaker,)).fetchone()['language'] == 'hi'
        assert migrated.execute('SELECT language FROM factory_script_languages WHERE idea_id=?', (mixed_idea,)).fetchone() is None
        assert migrated.execute('SELECT language FROM factory_render_languages WHERE idea_id=? AND revision=1', (mixed_idea,)).fetchone() is None
        assert migrated.execute('SELECT language FROM factory_render_languages WHERE idea_id=? AND revision=1', (digits_idea,)).fetchone() is None
        # Stale script rev 2 gets 'hi', but render rev 1 has unavailable history -> stays unpopulated.
        assert migrated.execute('SELECT language FROM factory_script_languages WHERE idea_id=?', (stale_rev_idea,)).fetchone()['language'] == 'hi'
        assert migrated.execute('SELECT language FROM factory_render_languages WHERE idea_id=? AND revision=1', (stale_rev_idea,)).fetchone() is None

        # Pre-existing established snapshot must not be overwritten on subsequent init_db() runs.
        migrated.execute("INSERT OR REPLACE INTO factory_render_languages VALUES (?,1,'en')", (stale_rev_idea,))
        migrated.commit()
    jobs_db.init_db()
    with jobs_db._conn() as after:
        assert after.execute('SELECT language FROM factory_render_languages WHERE idea_id=? AND revision=1', (stale_rev_idea,)).fetchone()['language'] == 'en'

    # Publishing both unambiguous migrated renders resolves English vs Hindi metadata accurately.
    lib = ClipLibrary(tmp_path / 'library')
    for iid in (en_hi_speaker, hi_en_speaker):
        video = lib.root / 'factory' / iid / '1.mp4'
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b'video')
    factory_youtube.write_connection(lib.root, cid, {'refresh_token': 'rt', 'channel_id': 'UC1'})
    app = FastAPI()
    install(app, 'password', lib)
    factory_youtube.install(app, lib)
    seen_lang = []
    monkeypatch.setattr(factory_metadata, 'generate', lambda idea, script, platform, **kw: (seen_lang.append((idea, kw.get('language', 'en'))), {'title': 'T', 'description': 'D', 'caption': 'C'})[1])
    client_type = httpx.AsyncClient

    def fake_http(**kwargs):
        async def handle(request):
            if str(request.url) == factory_youtube.TOKEN_URL:
                return httpx.Response(200, json={'access_token': 'access'})
            if request.method == 'POST':
                return httpx.Response(200, headers={'location': 'https://www.googleapis.com/upload/session'})
            await request.aread()
            return httpx.Response(201, json={'id': 'yt-1'})
        return client_type(transport=httpx.MockTransport(handle), **kwargs)

    monkeypatch.setattr(httpx, 'AsyncClient', fake_http)
    monkeypatch.setenv('YOUTUBE_CLIENT_ID', 'cid')
    monkeypatch.setenv('YOUTUBE_CLIENT_SECRET', 'csec')
    with TestClient(app) as client:
        client.post('/owner/login', data={'password': 'password'})
        assert client.post(f'/api/factory/ideas/{en_hi_speaker}/youtube/publish').status_code == 200
        assert client.post(f'/api/factory/ideas/{hi_en_speaker}/youtube/publish').status_code == 200
    assert seen_lang == [
        ('English with Hindi speaker', 'en'),
        ('Hindi with English speaker', 'hi'),
    ]


def test_detailed_mouth_timeline_stereo_downmix_and_mono_compat(tmp_path):
    import array

    rate = 24000
    # Stereo 2.0s WAV: 0.75s loud left-only (frames 0..17), 0.50s silent (18..29), 0.75s loud right-only (30..47).
    stereo_wav = tmp_path / 'stereo.wav'
    pcm_stereo = array.array('h')
    pcm_stereo.extend(x for _ in range(18000) for x in (3200, 0))
    pcm_stereo.extend(0 for _ in range(12000 * 2))
    pcm_stereo.extend(x for _ in range(18000) for x in (0, 3200))
    with wave.open(str(stereo_wav), 'wb') as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(pcm_stereo.tobytes())

    shapes, activity = factory_stage.detailed_mouth_timeline(stereo_wav, 'Left pause right')
    assert len(shapes) == 48 and len(activity) == 48
    assert activity[:18] == [1] * 18
    assert activity[18:30] == [0] * 12
    assert activity[30:48] == [1] * 18
    assert all(s > 0 for s in shapes[:18])
    assert all(s == 0 for s in shapes[18:30])
    assert all(s > 0 for s in shapes[30:48])

    # Mono 1.0s compatibility check: 0.5s active (0..11) + 0.5s silent (12..23).
    mono_wav = tmp_path / 'mono.wav'
    pcm_mono = array.array('h', ([3000] * 12000) + ([0] * 12000))
    with wave.open(str(mono_wav), 'wb') as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(pcm_mono.tobytes())

    m_shapes, m_activity = factory_stage.detailed_mouth_timeline(mono_wav, 'Hello')
    assert len(m_shapes) == 24 and len(m_activity) == 24
    assert m_activity[:12] == [1] * 12
    assert m_activity[12:] == [0] * 12


def test_automatic_voice_avoids_duplicate_when_unused_voice_is_available():
    swapped = {'provider': 'kokoro', 'voice_one': 'am_michael', 'voice_two': 'af_bella'}

    # Reproduction: Maya (woman) takes af_bella; Raj (auto) must take unused am_michael rather than duplicating af_bella.
    cast_two = {
        c['key']: c
        for c in factory_cast.resolve_cast(
            [('Maya', 'Hello.'), ('Raj', 'Hi Maya.')],
            content_type='custom_stories',
            voice_settings=swapped,
            story_profile={'characters': [
                {'name': 'Maya', 'presentation': 'woman', 'voice': ''},
                {'name': 'Raj', 'presentation': 'auto', 'voice': ''},
            ]},
        )
    }
    assert cast_two['maya']['voice'] == 'af_bella' and cast_two['maya']['presentation'] == 'woman'
    assert cast_two['raj']['voice'] == 'am_michael' and cast_two['raj']['presentation'] == 'man'

    # Explicit voice on slot 1 prevents slot 0 (auto) from reusing that explicit voice.
    explicit_clash = {
        c['key']: c
        for c in factory_cast.resolve_cast(
            [('Maya', 'Hello.'), ('Raj', 'Hi.')],
            content_type='custom_stories',
            voice_settings={'provider': 'kokoro', 'voice_one': 'af_heart', 'voice_two': 'am_adam'},
            story_profile={'characters': [
                {'name': 'Maya', 'presentation': 'auto', 'voice': ''},
                {'name': 'Raj', 'presentation': 'man', 'voice': 'af_heart'},
            ]},
        )
    }
    assert explicit_clash['raj']['voice'] == 'af_heart'
    assert explicit_clash['maya']['voice'] == 'am_adam'

    # 3 and 4 speakers: slots 0, 1, 2 get distinct voices; slot 3 reuses predictably only once all pool voices are used.
    cast_four = {
        c['key']: c
        for c in factory_cast.resolve_cast(
            [('Maya', '1'), ('Raj', '2'), ('Dev', '3'), ('Clara', '4')],
            content_type='custom_stories',
            voice_settings=swapped,
            story_profile={'characters': [
                {'name': 'Maya', 'presentation': 'woman', 'voice': ''},
                {'name': 'Raj', 'presentation': 'auto', 'voice': ''},
                {'name': 'Dev', 'presentation': 'man', 'voice': ''},
                {'name': 'Clara', 'presentation': 'auto', 'voice': ''},
            ]},
        )
    }
    assert cast_four['maya']['voice'] == 'af_bella'
    assert cast_four['raj']['voice'] == 'am_michael'
    assert factory_cast.voice_presentation(cast_four['dev']['voice']) == 'man'
    assert len({cast_four['maya']['voice'], cast_four['raj']['voice'], cast_four['dev']['voice']}) == 3
    assert cast_four['clara']['voice'] in {'af_bella', 'am_michael'}

    # When only one compatible female voice exists, reuse is predictable; when two exist, unused is chosen.
    reuse_women = {
        c['key']: c
        for c in factory_cast.resolve_cast(
            [('Maya', '1'), ('Priya', '2')],
            content_type='custom_stories',
            voice_settings=swapped,
            story_profile={'characters': [
                {'name': 'Maya', 'presentation': 'woman', 'voice': ''},
                {'name': 'Priya', 'presentation': 'woman', 'voice': ''},
            ]},
        )
    }
    assert reuse_women['maya']['voice'] == 'af_bella'
    assert reuse_women['priya']['voice'] == 'af_bella'

    two_women_voices = {'provider': 'kokoro', 'voice_one': 'af_heart', 'voice_two': 'af_bella'}
    distinct_women = {
        c['key']: c
        for c in factory_cast.resolve_cast(
            [('Maya', '1'), ('Priya', '2')],
            content_type='custom_stories',
            voice_settings=two_women_voices,
            story_profile={'characters': [
                {'name': 'Maya', 'presentation': 'woman', 'voice': ''},
                {'name': 'Priya', 'presentation': 'woman', 'voice': ''},
            ]},
        )
    }
    assert distinct_women['maya']['voice'] == 'af_heart'
    assert distinct_women['priya']['voice'] == 'af_bella'


def test_configured_character_voice_is_stable_when_cast_members_are_absent():
    voices = {'provider': 'kokoro', 'voice_one': 'am_michael', 'voice_two': 'af_bella'}
    profile = {'characters': [
        {'name': 'Maya', 'presentation': 'woman', 'voice': ''},
        {'name': 'Raj', 'presentation': 'auto', 'voice': ''},
    ]}
    def resolve(lines):
        return {c['key']: (c['voice'], c['presentation']) for c in factory_cast.resolve_cast(
            lines, content_type='custom_stories', voice_settings=voices, story_profile=profile)}
    together = resolve([('Maya', 'Hello'), ('Raj', 'Hi')])
    assert together['raj'] == ('am_michael', 'man')
    assert resolve([('Raj', 'Hi')])['raj'] == together['raj']
    assert resolve([('Raj', 'Hi'), ('Maya', 'Hello')]) == together


def test_closeup_draws_only_focused_character_and_extends_scene(monkeypatch):
    cast = factory_cast.resolve_cast([('Maya', 'Hi'), ('Jordan', 'Hello')])
    renderer = factory_stage.StageRenderer('Office', cast, 'office')
    drawn = []
    original = renderer._get_sprite
    def sprite(character, **kwargs):
        drawn.append(character['key'])
        return original(character, **kwargs)
    monkeypatch.setattr(renderer, '_get_sprite', sprite)
    stage = renderer.compose_stage(active_key='maya', speaker_emotion='neutral', mouth=1,
                                   gesture=0, blink=False, focus_only='maya')
    assert drawn == ['maya']
    raw = renderer.frame_from_stage(stage, shot='speaker', focus_x=renderer.anchors[0], zoom=1.45)
    frame = Image.frombytes('RGB', (factory_stage.OUT_W, factory_stage.OUT_H), raw)
    # Below the scene viewport the scene edge is continued, not replaced by a grey panel.
    assert frame.getpixel((20, factory_stage.VIEW_H + 20)) == frame.getpixel((20, factory_stage.VIEW_H - 1))
    renderer.close()


def test_interrupted_render_does_not_reuse_audio_after_resolved_voice_changes(tmp_path, monkeypatch):
    real_resolve = factory_cast.resolve_cast
    selected_voice = ['old-voice']
    synthesized = []
    def resolve(*args, **kwargs):
        cast = real_resolve(*args, **kwargs)
        for character in cast:
            character['voice'] = selected_voice[0]
        return cast
    def synthesize(command, text, wav, character, **kwargs):
        synthesized.append(character['voice'])
        wav.write_bytes(character['voice'].encode())
    def fail_render(**kwargs):
        raise RuntimeError('interrupted')
    monkeypatch.setattr(factory_cast, 'resolve_cast', resolve)
    monkeypatch.setattr(factory_render, '_synthesize_offline_speech', synthesize)
    monkeypatch.setattr(factory_render, '_validate_speech', lambda *args, **kwargs: None)
    monkeypatch.setattr(factory_render, '_render_illustrated_stage', fail_render)
    script = 'Title: Test\nMaya: Hello there.'
    with pytest.raises(RuntimeError, match='interrupted'):
        factory_render.render(script, tmp_path / 'video.mp4')
    selected_voice[0] = 'new-voice'
    monkeypatch.setattr(factory_render, '_render_illustrated_stage', lambda **kwargs: kwargs['output'].write_bytes(b'video'))
    factory_render.render(script, tmp_path / 'video.mp4')
    assert synthesized == ['old-voice', 'new-voice']


def test_unknown_legacy_language_stays_independent_of_project_language_on_both_platforms(tmp_path, monkeypatch):
    import sqlite3
    import time
    import httpx
    import factory_instagram
    import factory_youtube

    db_path = tmp_path / 'legacy_pub.db'
    con = sqlite3.connect(db_path)
    con.executescript("""
        CREATE TABLE factory_channels (id TEXT PRIMARY KEY, name TEXT NOT NULL, content_type TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE factory_project_settings (channel_id TEXT PRIMARY KEY, style TEXT NOT NULL DEFAULT '', daily_target INTEGER NOT NULL DEFAULT 1, publishing_mode TEXT NOT NULL DEFAULT 'automatic');
        CREATE TABLE factory_project_languages (channel_id TEXT PRIMARY KEY, language TEXT NOT NULL DEFAULT 'en');
        CREATE TABLE factory_ideas (id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, idea TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE factory_scripts (idea_id TEXT PRIMARY KEY, script TEXT NOT NULL, status TEXT NOT NULL, revision INTEGER NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE factory_renders (idea_id TEXT PRIMARY KEY, revision INTEGER NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE factory_review_queue (idea_id TEXT PRIMARY KEY, revision INTEGER NOT NULL, status TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE factory_publications (idea_id TEXT NOT NULL, revision INTEGER NOT NULL, platform TEXT NOT NULL, status TEXT NOT NULL, remote_id TEXT, error TEXT, updated_at TEXT NOT NULL, PRIMARY KEY(idea_id,revision,platform));
        CREATE TABLE factory_publish_queue (idea_id TEXT NOT NULL, revision INTEGER NOT NULL, channel_id TEXT NOT NULL, platform TEXT NOT NULL, scheduled_at TEXT NOT NULL, status TEXT NOT NULL, error TEXT, updated_at TEXT NOT NULL, PRIMARY KEY(idea_id,revision,platform));
    """)
    ch_hi_curr = '11111111-1111-1111-1111-111111111111'
    ch_en_curr = '22222222-2222-2222-2222-222222222222'
    mixed_en_id = '33333333-3333-3333-3333-333333333333'
    mixed_hi_id = '33333333-3333-3333-3333-333333333334'
    digit_id = '44444444-4444-4444-4444-444444444444'
    snap_hi_id = '55555555-5555-5555-5555-555555555555'

    # Channel 1 changed to 'hi' after rendering ambiguous legacy videos.
    con.execute("INSERT INTO factory_channels VALUES (?,'Legacy En->Hi','workplace_skits','now')", (ch_hi_curr,))
    con.execute("INSERT INTO factory_project_settings VALUES (?,'',1,'automatic')", (ch_hi_curr,))
    con.execute("INSERT INTO factory_project_languages VALUES (?,'hi')", (ch_hi_curr,))

    # Channel 2 changed to 'en' after establishing a 'hi' render snapshot and an ambiguous hi-majority video.
    con.execute("INSERT INTO factory_channels VALUES (?,'Legacy Hi->En','workplace_skits','now')", (ch_en_curr,))
    con.execute("INSERT INTO factory_project_settings VALUES (?,'',1,'automatic')", (ch_en_curr,))
    con.execute("INSERT INTO factory_project_languages VALUES (?,'en')", (ch_en_curr,))

    for iid, ch, script in (
        (mixed_en_id, ch_hi_curr, 'Title: Quick Mix\n[Setting: office]\nMaya: Hello दोस्त, see you tomorrow!'),
        (mixed_hi_id, ch_en_curr, 'Title: मीटिंग\n[Setting: office]\nMaya: आज ऑफिस में coffee चलें?'),
        (digit_id, ch_hi_curr, 'Maya: 42!'),
        (snap_hi_id, ch_en_curr, 'Maya: 42!'),
    ):
        con.execute("INSERT INTO factory_ideas VALUES (?,?,'Idea','approved','now','now')", (iid, ch))
        con.execute("INSERT INTO factory_scripts VALUES (?,?,'approved',1,'now')", (iid, script))
        con.execute("INSERT INTO factory_renders VALUES (?,1,'now')", (iid,))
        con.execute("INSERT INTO factory_review_queue VALUES (?,1,'approved','now')", (iid,))
    con.commit()
    con.close()

    monkeypatch.setattr(jobs_db, '_DB_PATH', str(db_path))
    jobs_db.init_db()

    # Seed established 'hi' snapshot ONLY for snap_hi_id and verify re-running init_db preserves state.
    with jobs_db._conn() as con:
        con.execute("INSERT INTO factory_render_languages VALUES (?,1,'hi')", (snap_hi_id,))
    jobs_db.init_db()
    with jobs_db._conn() as con:
        assert con.execute('SELECT language FROM factory_render_languages WHERE idea_id=? AND revision=1', (mixed_en_id,)).fetchone() is None
        assert con.execute('SELECT language FROM factory_render_languages WHERE idea_id=? AND revision=1', (mixed_hi_id,)).fetchone() is None
        assert con.execute('SELECT language FROM factory_render_languages WHERE idea_id=? AND revision=1', (digit_id,)).fetchone() is None
        assert con.execute('SELECT language FROM factory_render_languages WHERE idea_id=? AND revision=1', (snap_hi_id,)).fetchone()['language'] == 'hi'

    lib = ClipLibrary(tmp_path / 'library')
    for ch in (ch_hi_curr, ch_en_curr):
        factory_youtube.write_connection(lib.root, ch, {'refresh_token': 'rt', 'channel_id': 'UC1'})
        factory_instagram.write_connection(lib.root, ch, {'access_token': 'tok', 'user_id': '100', 'auth_mode': 'unified', 'issued_at': time.time(), 'expires_at': None})
    for iid in (mixed_en_id, mixed_hi_id, digit_id, snap_hi_id):
        video = lib.root / 'factory' / iid / '1.mp4'
        video.parent.mkdir(parents=True)
        video.write_bytes(b'video')

    app = FastAPI()
    install(app, 'password', lib)
    factory_youtube.install(app, lib)
    factory_instagram.install(app, lib)

    seen_meta = []
    monkeypatch.setattr(
        factory_metadata,
        'generate',
        lambda idea, script, platform, **kw: (seen_meta.append((platform, script, kw.get('language', 'en'))), {'title': 'T', 'description': 'D', 'caption': 'C'})[1],
    )
    client_type = httpx.AsyncClient

    def fake_http(**kwargs):
        async def handle(request):
            url = str(request.url)
            if url == factory_youtube.TOKEN_URL:
                return httpx.Response(200, json={'access_token': 'access'})
            if 'googleapis.com' in url:
                if request.method == 'POST':
                    return httpx.Response(200, headers={'location': 'https://www.googleapis.com/upload/session'})
                await request.aread()
                return httpx.Response(201, json={'id': 'yt-1'})
            if request.url.path.endswith('/media'):
                return httpx.Response(200, json={'id': '101'})
            if request.method == 'GET':
                return httpx.Response(200, json={'status_code': 'FINISHED'})
            return httpx.Response(200, json={'id': '102'})
        return client_type(transport=httpx.MockTransport(handle), **kwargs)

    monkeypatch.setattr(httpx, 'AsyncClient', fake_http)
    monkeypatch.setenv('YOUTUBE_CLIENT_ID', 'cid')
    monkeypatch.setenv('YOUTUBE_CLIENT_SECRET', 'csec')
    monkeypatch.setenv('FACTORY_PUBLIC_SITE_URL', 'https://example.com')

    with TestClient(app) as client:
        client.post('/owner/login', data={'password': 'password'})
        for iid in (mixed_en_id, mixed_hi_id, digit_id, snap_hi_id):
            assert client.post(f'/api/factory/ideas/{iid}/youtube/publish', params={'expected_revision': 1}).status_code == 200
            assert client.post(f'/api/factory/ideas/{iid}/instagram/publish', params={'expected_revision': 1}).status_code == 200

    # Mixed and digit-only ambiguous rows resolve conservatively from script content (never changed project setting)
    # on both platforms; established 'hi' snapshot stays 'hi' on both platforms despite changed 'en' project setting.
    assert [(plat, lang) for plat, _script, lang in seen_meta] == [
        ('youtube', 'en'), ('instagram', 'en'),
        ('youtube', 'hi'), ('instagram', 'hi'),
        ('youtube', 'en'), ('instagram', 'en'),
        ('youtube', 'hi'), ('instagram', 'hi'),
    ]
    # Publishing did not fabricate missing snapshot rows for ambiguous renders.
    with jobs_db._conn() as con:
        for iid in (mixed_en_id, mixed_hi_id, digit_id):
            assert con.execute('SELECT language FROM factory_render_languages WHERE idea_id=? AND revision=1', (iid,)).fetchone() is None
            assert con.execute('SELECT language FROM factory_script_languages WHERE idea_id=?', (iid,)).fetchone() is None





