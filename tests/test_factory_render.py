import shutil
import subprocess
import wave
from pathlib import Path

import pytest
import factory_render


def test_dialogue_parser_accepts_character_lines_and_excludes_stage_directions():
    assert factory_render.dialogue_lines('Title: The meeting\n[Office]\nBoss: Hello there.\nEmployee: (sighs) Hello.') == [
        ('Boss', 'Hello there.'), ('Employee', 'Hello.')]
    with pytest.raises(ValueError):
        factory_render.dialogue_lines('Title: Empty\n[No dialogue]')
    with pytest.raises(ValueError):
        factory_render.dialogue_lines('\n'.join(f'Boss: Line {n}' for n in range(17)))


def test_speech_poses_follow_audio_activity(tmp_path):
    path = tmp_path / 'speech.wav'
    with wave.open(str(path), 'wb') as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(8000)
        output.writeframes((b'\x00\x00' * 1000) + (b'\x00\x20' * 1000))
    assert factory_render._speech_poses(path) == [0, 1]


def test_silent_speech_is_rejected(tmp_path):
    path = tmp_path / 'silent.wav'
    with wave.open(str(path), 'wb') as output:
        output.setnchannels(1); output.setsampwidth(2); output.setframerate(8000)
        output.writeframes(b'\x00\x00' * 8000)
    with pytest.raises(factory_render.RenderQualityError, match='silent'):
        factory_render._validate_speech(path)


def test_caption_chunks_preserve_words_and_stay_short():
    text = 'The meeting could have been a short email to everyone in the office.'
    chunks = factory_render._caption_chunks(text)
    assert ' '.join(chunks) == text
    assert len(chunks) > 1 and all(len(chunk) <= 35 for chunk in chunks)
    chunks = factory_render._caption_chunks('Why? It was approved three weeks ago.')
    assert chunks[-1] == 'weeks ago.'


def test_caption_wrap_uses_constant_size_and_preserves_long_words():
    from PIL import Image, ImageDraw
    draw = ImageDraw.Draw(Image.new('RGB', (720, 1280)))
    font = factory_render._font(factory_render.CAPTION_FONT_SIZE)
    for text in ('Hi!', 'This sentence has several fairly wide words', 'W' * 80):
        chunks = factory_render._caption_chunks(text)
        assert ''.join(''.join(chunks).split()) == ''.join(text.split())
        for chunk in chunks:
            lines = factory_render._wrap_caption(chunk, draw, font)
            assert all(draw.textlength(line, font=font) <= factory_render.CAPTION_TEXT_WIDTH for line in lines)
            assert len(lines) <= 3


def test_caption_positions_hold_during_audio_pauses():
    assert factory_render._caption_positions(['hello', 'world'], [1, 0, 0, 1]) == [0, 0, 0, 1]


def test_long_silent_gap_is_rejected(tmp_path):
    path = tmp_path / 'pause.wav'
    with wave.open(str(path), 'wb') as output:
        output.setnchannels(1); output.setsampwidth(2); output.setframerate(8000)
        output.writeframes((b'\x00\x20' * 8000) + (b'\x00\x00' * 40000) + (b'\x00\x20' * 8000))
    with pytest.raises(factory_render.RenderQualityError, match='long silent gap'):
        factory_render._validate_speech(path)


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='ffmpeg unavailable')
def test_offline_render_produces_playable_video(tmp_path):
    speech = tmp_path / 'fake-speech'
    speech.write_text('''#!/usr/bin/env python3
import sys, wave
p = sys.argv[sys.argv.index('-w') + 1]
with wave.open(p, 'wb') as out:
    out.setnchannels(1); out.setsampwidth(2); out.setframerate(16000)
    out.writeframes(b'\\x00\\x20' * 16000)
''')
    speech.chmod(0o755)
    output = tmp_path / 'skit.mp4'
    factory_render.render('Boss: Welcome to work.\nWorker: Another meeting?', output, speech_command=str(speech))
    assert output.stat().st_size > 1000
    result = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                             '-of', 'default=nw=1:nk=1', str(output)], capture_output=True, text=True, check=True)
    assert float(result.stdout.strip()) >= 1


def test_kokoro_batches_lines_by_speaker_and_surfaces_failure(tmp_path, monkeypatch):
    import json
    import factory_tts
    calls = []
    def fail(command, **kwargs):
        calls.append(json.loads(kwargs['input']))
        raise subprocess.CalledProcessError(1, command)
    monkeypatch.setattr(factory_render.subprocess, 'run', fail)
    with pytest.raises(factory_tts.SpeechError, match='Kokoro'):
        factory_render.render('Boss: Hello.\nWorker: Hi.\nBoss: Welcome.', tmp_path / 'out.mp4',
            voice_settings={'provider': 'kokoro', 'voice_one': 'af_heart', 'voice_two': 'am_adam'})
    assert [item['voice'] for item in calls[0]] == ['af_heart', 'am_adam', 'af_heart']
    assert not (tmp_path / 'out.mp4').exists()


def test_character_poses_and_speaker_focus_are_visually_distinct(tmp_path):
    from PIL import Image, ImageChops

    cast = [('Boss', 0), ('Employee', 1)]
    first = tmp_path / 'first.png'
    speaking = tmp_path / 'speaking.png'
    second = tmp_path / 'second.png'
    factory_render._draw_frame(first, 'The meeting', 'Boss', 'Hello there', 0, cast=cast)
    factory_render._draw_frame(speaking, 'The meeting', 'Boss', 'Hello there', 0,
                               mouth_open=True, gesture=True, blink=True, cast=cast)
    factory_render._draw_frame(second, 'The meeting', 'Employee', 'Hello there', 1, cast=cast)
    a, b, c = (Image.open(p).convert('RGB') for p in (first, speaking, second))
    assert ImageChops.difference(a, b).getbbox() is not None
    assert ImageChops.difference(a, c).getbbox() is not None
    assert a.size == (720, 1280)


def test_lip_sync_uses_timed_shapes_and_falls_back(tmp_path, monkeypatch):
    import json
    audio = tmp_path / 'voice.wav'
    with wave.open(str(audio), 'wb') as output:
        output.setnchannels(1); output.setsampwidth(2); output.setframerate(8000)
        output.writeframes(b'\x00\x00' * 2000)
    monkeypatch.setattr(factory_render.shutil, 'which', lambda name: '/fake/rhubarb')
    def fake_run(command, **kwargs):
        assert Path(command[command.index('--dialogFile') + 1]).read_text() == 'Hello'
        return subprocess.CompletedProcess(command, 0, json.dumps({'mouthCues': [
            {'start': 0, 'end': .125, 'value': 'B'}, {'start': .125, 'end': .25, 'value': 'F'}]}), '')
    monkeypatch.setattr(factory_render.subprocess, 'run', fake_run)
    assert factory_render._lip_sync_poses(audio, 'Hello') == [1, 3]
    monkeypatch.setattr(factory_render.shutil, 'which', lambda name: None)
    assert factory_render._lip_sync_poses(audio, 'Hello') == [0, 0]


def test_emotion_directions_are_not_spoken_and_closeups_differ(tmp_path):
    from PIL import Image, ImageChops
    script = 'Title: Office\nBoss: [frustrated] Another meeting?\nEmployee: [surprised] Again?'
    assert factory_render.dialogue_lines(script) == [('Boss', 'Another meeting?'), ('Employee', 'Again?')]
    assert factory_render._line_emotions(script) == ['frustrated', 'surprised']
    cast = [('Boss', 0), ('Employee', 1)]
    wide, close = tmp_path / 'wide.png', tmp_path / 'close.png'
    factory_render._draw_frame(wide, 'Office', 'Employee', 'Again?', 1, cast=cast)
    factory_render._draw_frame(close, 'Office', 'Employee', 'Again?', 1, cast=cast, shot='close', emotion='surprised')
    assert ImageChops.difference(Image.open(wide), Image.open(close)).getbbox()


def test_new_emotions_have_distinct_visible_expressions(tmp_path):
    from PIL import Image, ImageChops
    script = 'Boss: [skeptical] Are you sure?\nWorker: [nervous] Absolutely.'
    assert factory_render._line_emotions(script) == ['skeptical', 'nervous']
    neutral, skeptical = tmp_path / 'neutral.png', tmp_path / 'skeptical.png'
    factory_render._draw_frame(neutral, 'Office', 'Boss', 'Are you sure?', 0)
    factory_render._draw_frame(skeptical, 'Office', 'Boss', 'Are you sure?', 0, emotion='skeptical')
    assert ImageChops.difference(Image.open(neutral), Image.open(skeptical)).getbbox()


def test_every_shot_draws_only_the_current_speaker(tmp_path, monkeypatch):
    drawn = []
    original = factory_render._character
    def track(draw, center, identity, active, mouth_open, gesture, blink, **kwargs):
        drawn.append((center, identity, active))
        return original(draw, center, identity, active, mouth_open, gesture, blink, **kwargs)
    monkeypatch.setattr(factory_render, '_character', track)
    cast = [('Gary', 0), ('Kevin', 1), ('Boss', 2)]
    for index, name in enumerate(('Gary', 'Kevin', 'Boss')):
        for shot in ('wide', 'close'):
            drawn.clear()
            factory_render._draw_frame(tmp_path / f'{name}-{shot}.png', 'Office', name, 'Hello', index, cast=cast, shot=shot)
            assert len(drawn) == 1
            assert drawn[0][0] == 360 and drawn[0][2]


def test_recurring_workplace_cast_keeps_voices_when_speaking_order_changes():
    maya_first = [('Maya', 'Hello.'), ('Jordan', 'Hello.')]
    jordan_first = list(reversed(maya_first))
    assert factory_render._speaker_slots(maya_first, 'workplace_skits') == {'maya': 0, 'jordan': 1}
    assert factory_render._speaker_slots(jordan_first, 'workplace_skits') == {'jordan': 1, 'maya': 0}
    # Other story types keep their existing first-speaker assignment.
    assert factory_render._speaker_slots(jordan_first, 'mystery_stories') == {'jordan': 0, 'maya': 1}


def test_character_gestures_and_voice_presentation_change_the_image(tmp_path):
    from PIL import Image, ImageChops
    neutral, gesture, other_presentation = (tmp_path / f'{n}.png' for n in ('neutral', 'gesture', 'other'))
    factory_render._draw_frame(neutral, 'Office', 'Maya', 'Hello', 0, presentation='woman')
    factory_render._draw_frame(gesture, 'Office', 'Maya', 'Hello', 0, gesture=2, presentation='woman')
    factory_render._draw_frame(other_presentation, 'Office', 'Maya', 'Hello', 0, presentation='man')
    assert ImageChops.difference(Image.open(neutral), Image.open(gesture)).getbbox()
    assert ImageChops.difference(Image.open(neutral), Image.open(other_presentation)).getbbox()


def test_workplace_settings_use_distinct_backgrounds_and_safe_fallback(tmp_path):
    from PIL import Image, ImageChops
    assert factory_render._workplace_scene('[Setting: break room]\nMaya: Hi.') == 'break room'
    assert factory_render._workplace_scene('[Setting: unknown]\nMaya: Hi.') == 'office'
    office, break_room = tmp_path / 'office.png', tmp_path / 'break.png'
    factory_render._draw_frame(office, 'Office', 'Maya', 'Hello', 0, scene='office')
    factory_render._draw_frame(break_room, 'Office', 'Maya', 'Hello', 0, scene='break room')
    assert ImageChops.difference(Image.open(office), Image.open(break_room)).getbbox()
