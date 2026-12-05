"""Low-resource, offline illustrated skit renderer for the owner workspace."""
import re
import os
import array
import hashlib
import shutil
import json
import subprocess
import sys
import tempfile
import time
import wave
import unicodedata
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps, features

MAX_LINES = 16
MAX_LINE_LENGTH = 150
CAPTION_FONT_SIZE = 46
CAPTION_TEXT_WIDTH = 440


class RenderQualityError(Exception):
    """A render is incomplete or contains unusable generated speech."""


def _validate_speech(path):
    """Catch silent or malformed speech before encoding a video segment."""
    try:
        with wave.open(str(path), 'rb') as voice:
            if voice.getsampwidth() != 2 or voice.getcomptype() != 'NONE' or not voice.getnframes():
                raise ValueError('Unsupported or empty audio')
            rate = voice.getframerate()
            window = max(1, rate // 4)
            silent_windows = 0
            heard = False
            while raw := voice.readframes(window):
                samples = array.array('h')
                samples.frombytes(raw)
                if sys.byteorder != 'little':
                    samples.byteswap()
                if any(abs(sample) >= 100 for sample in samples):
                    heard = True
                    silent_windows = 0
                else:
                    silent_windows += 1
                    if silent_windows >= 20:
                        raise RenderQualityError('Generated voice contains a long silent gap. Retry the render.')
    except (OSError, EOFError, ValueError, wave.Error) as exc:
        raise RenderQualityError('Generated voice audio is missing or invalid. Retry the render.') from exc
    if not heard:
        raise RenderQualityError('Generated voice audio is silent. Retry the render or check the selected voices.')


def _validate_video(path, ffprobe_command='ffprobe'):
    """Require playable portrait video and an audio stream before archiving."""
    try:
        result = subprocess.run([ffprobe_command, '-v', 'error', '-show_streams', '-show_format',
                                 '-of', 'json', str(path)], check=True, timeout=30, capture_output=True, text=True)
        info = json.loads(result.stdout)
        video = next(s for s in info['streams'] if s.get('codec_type') == 'video')
        audio = next(s for s in info['streams'] if s.get('codec_type') == 'audio')
        duration = float(info['format']['duration'])
        if int(video['width']) >= int(video['height']) or not 1 <= duration <= 180 or not audio.get('codec_name'):
            raise ValueError('Missing stream or invalid duration')
    except (OSError, subprocess.SubprocessError, KeyError, StopIteration, TypeError, ValueError) as exc:
        raise RenderQualityError('The rendered video is incomplete or missing audio. Retry the render.') from exc


def dialogue_lines(script):
    """Extract clearly labelled dialogue; scene directions are not spoken."""
    lines = []
    for raw in script.splitlines():
        match = re.match(r'^\s*([\w][\w .-]{0,28}):\s*(\S.*)$', raw)
        if not match:
            continue
        speaker, text = match.groups()
        if speaker.lower() in {'title', 'scene', 'setting', 'narration', 'hook', 'description'}:
            continue
        text = re.sub(r'\[[^\]]*\]|\([^)]*\)', '', text).strip().strip('"')
        if text:
            if len(text) > MAX_LINE_LENGTH:
                raise ValueError(f'Keep each dialogue line under {MAX_LINE_LENGTH} characters; split long lines.')
            lines.append((speaker.strip(), text))
    if not lines or len(lines) > MAX_LINES:
        raise ValueError('Use 1–16 lines of dialogue in the form Character: dialogue.')
    return lines


def normalize_hindi(script):
    if not re.search(r'[\u0900-\u097f]', script):
        return script
    script = re.sub(r'(?<![\u0980-\u09ff])(?:ঠিক|ঠীক)(?![\u0980-\u09ff])', 'ठीक', script)
    # Bengali and Devanagari share the Indic block layout for these letters,
    # vowels and digits. Match by Unicode name to avoid unassigned positions.
    def convert(match):
        letter = match.group()
        name = unicodedata.name(letter, '').replace('BENGALI ', 'DEVANAGARI ')
        return unicodedata.lookup(name) if name in _DEVANAGARI_NAMES else letter
    return unicodedata.normalize('NFC', re.sub(r'[\u0980-\u09ff]', convert, script))


_DEVANAGARI_NAMES = {unicodedata.name(chr(i), '') for i in range(0x900, 0x980)} - {''}


@lru_cache(maxsize=48)
def _font(size):
    for path in (Path(__file__).with_name('fonts') / 'NotoSansDevanagari.ttf', '/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf', '/System/Library/Fonts/Supplemental/Devanagari Sangam MN.ttc', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', '/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf', '/System/Library/Fonts/Helvetica.ttc'):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default()


def _rounded(draw, xy, radius, fill, outline=None, width=1):
    draw.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)


def _wrap_caption(text, draw, font, max_width=CAPTION_TEXT_WIDTH):
    """Wrap at a fixed font size, splitting exceptionally long words if needed."""
    lines, current = [], ''
    for word in text.split():
        candidate = (current + ' ' + word).strip()
        if draw.textlength(candidate, font=font) <= max_width:
            current = candidate
            continue
        if current:
            lines.append(current)
            current = ''
        for char in word:
            if current and draw.textlength(current + char, font=font) > max_width:
                lines.append(current)
                current = ''
            current += char
    if current:
        lines.append(current)
    return lines or ['']


def _draw_mystery(draw):
    """An original, low-key illustrated interior for fictional mysteries."""
    draw.rectangle((0, 0, 720, 1280), fill='#182638')
    draw.rectangle((0, 660, 720, 1280), fill='#252c3b')
    draw.rectangle((37, 164, 260, 570), fill='#6d7781')
    draw.rectangle((49, 176, 248, 558), fill='#172437')
    draw.ellipse((150, 218, 216, 284), fill='#e2d4a4')
    draw.rectangle((141, 176, 151, 558), fill='#6d7781')
    draw.rectangle((49, 359, 248, 369), fill='#6d7781')
    draw.rectangle((492, 171, 680, 665), fill='#354254')
    draw.rectangle((510, 192, 662, 665), fill='#202c3c')
    draw.ellipse((626, 443, 638, 455), fill='#d4ba7c')
    draw.line((0, 660, 720, 660), fill='#6a7176', width=8)
    draw.line((0, 1080, 720, 1080), fill='#394050', width=3)


def _draw_office(draw, scene='office'):
    """A reusable scene drawn with simple vector primitives, not external assets."""
    if scene == 'break room':
        draw.rectangle((0, 0, 720, 1280), fill='#e6ded0')
        draw.rectangle((0, 655, 720, 1280), fill='#bda898')
        _rounded(draw, (28, 175, 692, 475), 12, '#b4b8ae')
        for x in (38, 198, 358, 518):
            _rounded(draw, (x, 186, x+150, 463), 6, '#d3d4c7')
            draw.line((x+137, 304, x+137, 348), fill='#7f8d85', width=4)
        draw.rectangle((0, 623, 720, 651), fill='#82796e')
        draw.rectangle((0, 651, 720, 668), fill='#e9dfd1')
        _rounded(draw, (30, 510, 140, 623), 8, '#758a83')
        _rounded(draw, (45, 524, 125, 598), 4, '#ced5c5')
        _rounded(draw, (552, 537, 675, 622), 8, '#758a83')
        draw.rectangle((0, 665, 720, 684), fill='#8f8374')
        draw.line((0, 1060, 720, 1060), fill='#a58e7e', width=3)
        return
    if scene == 'hallway':
        draw.rectangle((0, 0, 720, 1280), fill='#dce0d7')
        draw.polygon([(0, 650), (720, 650), (720, 1280), (0, 1280)], fill='#b8b0a3')
        _rounded(draw, (36, 187, 252, 652), 10, '#778d88')
        _rounded(draw, (51, 201, 237, 647), 5, '#b7c9c0')
        draw.ellipse((204, 420, 217, 433), fill='#e7d9b8')
        _rounded(draw, (475, 187, 684, 652), 10, '#8c9d94')
        _rounded(draw, (490, 201, 669, 647), 5, '#c7d2c3')
        draw.ellipse((507, 420, 520, 433), fill='#e7d9b8')
        draw.rectangle((0, 640, 720, 657), fill='#83968d')
        draw.line((0, 1100, 720, 1100), fill='#a49c90', width=3)
        return
    draw.rectangle((0, 0, 720, 1280), fill='#d7d8d2')
    draw.rectangle((0, 655, 720, 1280), fill='#b5a89a')
    # Windows, sky and a quiet city silhouette.
    _rounded(draw, (37, 158, 683, 610), 12, '#f6f3e9')
    draw.rectangle((49, 170, 671, 598), fill='#a9c6c6')
    for x, h, w in ((55, 420, 71), (126, 375, 78), (204, 453, 65), (269, 335, 91),
                    (360, 405, 71), (431, 362, 77), (508, 445, 65), (573, 395, 98)):
        draw.rectangle((x, h, x+w, 598), fill='#90acac')
        for wy in range(h+18, 590, 30):
            for wx in range(x+14, x+w-8, 22):
                draw.rectangle((wx, wy, wx+7, wy+10), fill='#b9d0ca')
    draw.rectangle((353, 170, 369, 598), fill='#f6f3e9')
    draw.rectangle((49, 372, 671, 382), fill='#f6f3e9')
    # Give the room depth without implying that either speaker is seated.
    draw.rectangle((0, 641, 720, 663), fill='#8c9690')
    draw.line((0, 1040, 720, 1040), fill='#a59889', width=3)
    draw.line((0, 1170, 720, 1170), fill='#a59889', width=3)
    _rounded(draw, (20, 666, 125, 799), 8, '#89958d')
    for y in (696, 731, 766):
        draw.line((30, y, 115, y), fill='#b9c3b5', width=4)
    _rounded(draw, (530, 676, 706, 690), 5, '#85776c')
    _rounded(draw, (552, 622, 638, 676), 6, '#344c57')
    draw.rectangle((558, 628, 632, 668), fill='#759ba0')
    # A plant gives the office some depth without covering the characters.
    draw.polygon([(610, 733), (653, 733), (646, 786), (617, 786)], fill='#a56d58')
    draw.line((632, 734, 632, 648), fill='#506e5a', width=7)
    for box in ((590, 625, 633, 676), (630, 610, 670, 664), (598, 669, 634, 707), (631, 661, 671, 704)):
        draw.ellipse(box, fill='#668b70')


def _character(draw, center, identity, active, mouth_open, gesture, blink, *, mouth_shape=None, emotion="neutral", presentation=None):
    """Draw a repeatable character; expression and gestures change per pose."""
    skins = ('#dca27d', '#ad795f', '#c18d71', '#8c5d4d')
    shirts = ('#4c6b87', '#b66756', '#717c5c', '#80647c', '#527b78', '#a4764d')
    hairs = ('#302e35', '#44332e', '#272d35', '#453531')
    skin, shirt, hair = skins[identity % 4], shirts[(identity // 4) % len(shirts)], hairs[(identity // 24) % 4]
    # Small shifts in the speaking pose make the silhouette feel less static.
    pose = int(gesture) % 4
    x = center + (4 if active and pose else 0)
    # Standing upper body and arms; gestures change while the person speaks.
    # Legs behind the torso make the neutral pose read as standing.
    _rounded(draw, (x-76, 678, x-8, 949), 22, '#384653')
    _rounded(draw, (x+8, 678, x+76, 949), 22, '#384653')
    _rounded(draw, (x-87, 926, x-8, 958), 12, '#2c343c')
    _rounded(draw, (x+8, 926, x+87, 958), 12, '#2c343c')
    _rounded(draw, (x-98, 520, x+98, 730), 40, shirt)
    draw.line((x-75, 618, x-75, 699), fill='#344d59', width=3)
    draw.line((x+75, 618, x+75, 699), fill='#344d59', width=3)
    left_end = ((x-121, 653), (x-121, 653), (x-142, 620), (x-108, 595))[pose]
    right_end = ((x+121, 665), (x+121, 628), (x+121, 653), (x+142, 620))[pose]
    draw.line((x-68, 564, *left_end), fill=shirt, width=39)
    draw.line((x+68, 564, *right_end), fill=shirt, width=39)
    for hx, hy in (left_end, right_end):
        draw.ellipse((hx-14, hy-14, hx+14, hy+16), fill=skin)
    draw.rectangle((x-22, 500, x+22, 545), fill=skin)
    if presentation == 'woman':
        # A back layer makes the silhouette distinct even in a close shot.
        draw.polygon([(x-76, 384), (x-90, 430), (x-88, 530), (x-64, 550),
                      (x-47, 494), (x+48, 494), (x+64, 550), (x+88, 530),
                      (x+90, 430), (x+76, 384)], fill=hair)
    draw.ellipse((x-85, 407, x-61, 459), fill=skin, outline='#805b50', width=2)
    draw.ellipse((x+61, 407, x+85, 459), fill=skin, outline='#805b50', width=2)
    draw.ellipse((x-75, 337, x+75, 521), fill=skin, outline='#403c3b', width=4)
    # Hair silhouettes differ, making identity stable when the speaker changes.
    short_hair = presentation == 'man' or (presentation not in {'man', 'woman'} and identity % 2 == 0)
    if short_hair:
        draw.pieslice((x-78, 322, x+78, 458), 180, 355, fill=hair)
        draw.polygon([(x-74, 383), (x-66, 352), (x-22, 331), (x+48, 347), (x+74, 379),
                      (x+57, 398), (x+8, 376), (x-26, 394)], fill=hair)
    else:
        draw.pieslice((x-83, 319, x+83, 476), 180, 355, fill=hair)
        draw.polygon([(x-75, 376), (x-72, 454), (x-60, 440), (x-53, 378), (x+58, 375),
                      (x+61, 438), (x+77, 455), (x+76, 377)], fill=hair)
    draw.arc((x-62, 329, x+55, 398), 205, 300, fill='#72635e', width=3)
    brow = 7 if emotion in {'angry', 'frustrated'} else -6 if emotion in {'surprised', 'confused', 'nervous'} else 0
    draw.line((x-42, 419-brow, x-20, 415+brow), fill=hair, width=4)
    draw.line((x+20, 415+brow, x+42, 419-brow), fill=hair, width=4)
    if emotion in {'skeptical', 'smug'}:
        draw.line((x-43, 407, x-20, 411), fill=hair, width=4)
    if emotion in {'tired', 'awkward'}:
        draw.arc((x-41, 447, x-19, 461), 5, 150, fill='#9c6f60', width=2)
        draw.arc((x+19, 447, x+41, 461), 5, 150, fill='#9c6f60', width=2)
    for eye in (-30, 30):
        if blink:
            draw.line((x+eye-7, 439, x+eye+7, 439), fill='#292d34', width=4)
        else:
            eye_height = 11 if emotion in {'surprised', 'excited', 'nervous'} else 5 if emotion in {'angry', 'frustrated', 'skeptical', 'tired'} else 8
            draw.ellipse((x+eye-9, 440-eye_height, x+eye+9, 440+eye_height), fill='#fff9ee', outline='#574942', width=2)
            draw.ellipse((x+eye-3, 436, x+eye+4, 445), fill='#292d34')
            draw.ellipse((x+eye-1, 437, x+eye+1, 439), fill='#ffffff')
    draw.arc((x-8, 441, x+8, 466), 10, 150, fill='#a56857', width=2)
    if emotion == 'nervous':
        draw.ellipse((x+48, 401, x+54, 411), fill='#9fd9e0')
    shape = mouth_shape if mouth_shape is not None else (2 if mouth_open else 0)
    if active and shape:
        half_width, height = {1: (12, 5), 2: (13, 15), 3: (7, 16)}.get(shape, (13, 15))
        draw.ellipse((x-half_width, 473, x+half_width, 473+height), fill='#522e32')
    else:
        if emotion in {'angry', 'frustrated'}:
            draw.arc((x-17, 473, x+17, 491), 190, 350, fill='#663f3a', width=3)
        else:
            draw.arc((x-17, 463, x+17, 488 if emotion in {'happy', 'excited'} else 485), 10, 170, fill='#663f3a', width=3)
    # Collar and small badge anchor the character to their role.
    draw.polygon([(x-25, 524), (x, 547), (x-22, 563), (x-42, 530)], fill='#f6f1e8')
    draw.polygon([(x+25, 524), (x, 547), (x+22, 563), (x+42, 530)], fill='#f6f1e8')
    _rounded(draw, (x+30, 581, x+57, 598), 3, '#e9dbb8')
    for y in (568, 609, 650, 691):
        draw.ellipse((x-2, y, x+2, y+4), fill='#f0e5d5')


def _voice_for_speaker(voice_settings, speaker_index):
    if not voice_settings or voice_settings.get('provider') not in {'kokoro', 'google', 'mithi'}:
        return None
    return voice_settings.get('voice_one' if speaker_index % 2 == 0 else 'voice_two')


def _speaker_slots(lines, content_type):
    """Keep the default workplace cast on the same voice across episodes."""
    names = list(dict.fromkeys(speaker.casefold() for speaker, _ in lines))
    if content_type != 'workplace_skits':
        return {name: index for index, name in enumerate(names)}
    slots = {name: {'maya': 0, 'jordan': 1}[name] for name in names if name in {'maya', 'jordan'}}
    for name in names:
        if name not in slots:
            slots[name] = next((slot for slot in range(2) if slot not in slots.values()), len(slots))
    return slots


def _voice_presentation(voice_settings, speaker_index):
    voice = _voice_for_speaker(voice_settings, speaker_index) or ''
    if voice.startswith(('af_', 'bf_')) or voice in {'charvi', 'ahana', 'vaidehi', 'malini', 'jahnavi', 'en-US-Neural2-C', 'en-US-Neural2-F', 'hi-IN-Neural2-A', 'hi-IN-Neural2-D'}:
        return 'woman'
    if voice.startswith(('am_', 'bm_')) or voice in {'satvik', 'anirban', 'nakul', 'vasant', 'siddhant', 'en-US-Neural2-D', 'en-US-Neural2-J', 'hi-IN-Neural2-B', 'hi-IN-Neural2-C'}:
        return 'man'
    return 'person'


def _artwork_folder(script, voice_settings):
    # Artwork is tied to both story and selected voice presentation. Changing
    # either must not reuse images made for a different voice assignment.
    voices = [_voice_presentation(voice_settings, index) for index in range(3)]
    key = json.dumps({'script': script, 'voices': voices}, ensure_ascii=False, sort_keys=True)
    return 'artwork-' + hashlib.sha256(key.encode('utf-8')).hexdigest()[:20]


def _art_direction(script):
    def note(label):
        match = re.search(r'^\s*\[' + label + r':\s*([^\]\n]{1,220})\]\s*$', script, re.I | re.M)
        return match.group(1).strip() if match else ''
    reveal = note('Reveal')
    return note('Setting'), note('Clue'), int(reveal) - 1 if re.fullmatch(r'[1-9]\d?', reveal) else 0


def _workplace_scene(script):
    setting = _art_direction(script)[0].casefold().strip()
    return setting if setting in {'office', 'break room', 'hallway'} else 'office'


def _generate_comic_art(script, cast, credentials, art_dir, voice_settings=None, content_type='mystery_stories'):
    """Generate and retain a small story-specific set; retries reuse completed images."""
    import base64
    import binascii
    import io
    import httpx
    account = (credentials or {}).get('account_id', '').strip()
    token = (credentials or {}).get('api_token', '').strip()
    if len(cast) > 3:
        raise RenderQualityError('Motion comic supports up to three speakers per story.')
    art_dir.mkdir(parents=True, exist_ok=True)
    # The Drive scope covers files created by this app; restore these before
    # spending new image-generation quota after a local storage loss.
    if art_dir.parent.parent.name == 'factory':
        library_root = art_dir.parents[2]
        if (library_root / '.drive-connection.json').is_file() and any(not (art_dir / f'comic-{i}.jpg').is_file() for i in range(len(cast) + 1)):
            from drive_archive import DriveArchive
            try:
                DriveArchive(library_root).restore_artwork([art_dir / f'comic-{i}.jpg' for i in range(len(cast) + 1)])
            except Exception as exc:
                raise RenderQualityError('Could not check saved artwork in Google Drive. Reconnect Drive and retry.') from exc
    artwork = {}
    endpoint = f'https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/@cf/black-forest-labs/flux-1-schnell'
    with httpx.Client(timeout=httpx.Timeout(120, connect=20), follow_redirects=False) as http:
        for speaker, index in [*cast, (None, len(cast))]:
            path = art_dir / f'comic-{index}.jpg'
            if not path.is_file():
                if not account or not token or not re.fullmatch(r'[0-9a-fA-F]{32}', account):
                    raise RenderQualityError('Add a Cloudflare account ID and Workers AI API token to use motion comics.')
                # Never give the image model dialogue or the title: it tends to
                # reproduce them as misspelled text in the final artwork.
                scene_terms = [term for term in ('office', 'telephone', 'phone', 'hotel', 'train', 'library',
                               'hospital', 'forest', 'house', 'door', 'window', 'key', 'letter', 'clock',
                               'computer', 'apartment', 'station', 'rain', 'night') if term in script.lower()]
                setting, clue, _ = _art_direction(script)
                legacy_objects = {'बालकनी': 'balcony', 'कुर्ते': 'blue kurta', 'कुर्ता': 'kurta',
                                  'फोन': 'telephone', 'घड़ी': 'clock', 'फूल': 'flower', 'फ्लैट': 'apartment'}
                scene_terms.extend(value for word, value in legacy_objects.items() if word in script)
                setting = setting or ', '.join(scene_terms[:5]) or 'an atmospheric interior at night'
                visual_note = re.search(r'^\s*\[Visual:\s*([^\]\n]{1,220})\]\s*$', script, re.I | re.M)
                visual = (visual_note.group(1).strip() if visual_note else 'cinematic illustrated animation film still') if content_type == 'custom_stories' else 'Cinematic illustrated animation film still, moody mystery, rich detail, dramatic amber and midnight blue lighting'
                prompt = (visual + ", vertical portrait framing. "
                          + ((f"One adult {_voice_presentation(voice_settings, index)}, expressive close-up, no other people. ") if speaker else
                             f"Close-up of {clue or 'an important object in the setting'}, no people. ")
                          + f"Setting elements: {setting}. "
                          + "A single full-bleed image, no text, no letters, no numbers, no subtitles, no logos, no borders.")[:2048]
                try:
                    for attempt in range(5):
                        try:
                            response = http.post(endpoint, headers={'Authorization': 'Bearer ' + token}, json={'prompt': prompt, 'steps': 4})
                        except (httpx.TimeoutException, httpx.NetworkError):
                            if attempt == 4:
                                raise
                            time.sleep(2 ** (attempt + 1))
                            continue
                        if (response.status_code != 429 and not 500 <= response.status_code < 600) or attempt == 4:
                            break
                        # Transient rate limits and server failures should not stop
                        # automatic production; keep retries bounded.
                        retry_after = response.headers.get('Retry-After', '')
                        delay = min(30, max(2 ** (attempt + 1), int(retry_after))) if retry_after.isdigit() else 2 ** (attempt + 1)
                        time.sleep(delay)
                    if response.status_code == 429:
                        raise RenderQualityError('Cloudflare image quota or rate limit reached. Wait for the allowance to reset, then retry.')
                    if response.status_code in (401, 403):
                        raise RenderQualityError('Cloudflare image access was denied. Check your account ID, API token and Workers AI access.')
                    response.raise_for_status()
                    payload = response.json()
                    encoded = (payload.get('result') or {}).get('image')
                    if not payload.get('success') or not encoded or len(encoded) > 24 * 1024 * 1024:
                        raise ValueError('Invalid image response')
                    raw = base64.b64decode(encoded, validate=True)
                    with Image.open(io.BytesIO(raw)) as image:
                        image.load()
                        normalized = ImageOps.fit(image.convert('RGB'), (864, 1536), method=Image.Resampling.LANCZOS)
                        temp_path = path.with_suffix('.tmp')
                        normalized.save(temp_path, format='JPEG', quality=90)
                        temp_path.replace(path)
                except RenderQualityError:
                    raise
                except (httpx.HTTPError, ValueError, KeyError, TypeError, binascii.Error, OSError) as exc:
                    raise RenderQualityError('Cloudflare could not generate artwork. Check the connection and try again.') from exc
            artwork[speaker.lower() if speaker else '__cutaway__'] = path
    return artwork


def _draw_frame(path, title, speaker, text, index, *, mouth_open=False, gesture=False, blink=False, cast=None, mouth_shape=None, shot="wide", emotion="neutral", content_type="workplace_skits", artwork=None, motion_phase=0, presentation=None, scene='office'):
    if artwork:
        with Image.open(artwork) as source:
            x = 40 + motion_phase * 3
            y = 35 + motion_phase * 3
            image = source.crop((x, y, x + 720, y + 1280))
        image = ImageEnhance.Brightness(image).enhance(.77)
    else:
        image = Image.new('RGB', (720, 1280))
        d = ImageDraw.Draw(image)
        if content_type == 'mystery_stories':
            _draw_mystery(d)
        else:
            _draw_office(d, scene)
        # Show only the character whose dialogue is being heard. Avoid inventing
        # seated locations or showing a listener speaking during reaction cuts.
        center = 360
        profile = int.from_bytes(hashlib.sha256(speaker.casefold().encode()).digest()[:2], 'big')
        _character(d, center, profile, True, mouth_open, gesture, blink,
                   mouth_shape=mouth_shape, emotion=emotion, presentation=presentation)
        label = speaker.strip()[:18].upper()
        bbox = d.textbbox((0, 0), label, font=_font(17))
        width = min(216, max(70, bbox[2] + 28))
        _rounded(d, (center-width//2, 263, center+width//2, 294), 13, '#273b4b')
        d.text((center-width//2+14, 269), label, font=_font(17), fill='#ffffff')
        # Alternate framing sizes while keeping the speaker centered in every shot.
        if shot == 'close':
            image = image.resize((1116, 1984), Image.Resampling.LANCZOS).crop((198, 105, 918, 1385))
        else:
            image = image.resize((864, 1536), Image.Resampling.LANCZOS).crop((72, 0, 792, 1280))
    d = ImageDraw.Draw(image)
    # Reserve the top, bottom and right edge for platform interface overlays.
    _rounded(d, (72, 150, 594, 239), 14, '#233343')
    d.text((92, 164), 'MYSTERY  /  FICTION' if content_type == 'mystery_stories' else 'OFFICE  /  SHORT STORIES', font=_font(18), fill='#e6bb77')
    title_font = _font(29)
    short_title = title.strip()
    while short_title and d.textlength(short_title, font=title_font) > 475:
        short_title = short_title[:-1]
    if short_title != title.strip():
        short_title = short_title.rstrip()[:-1] + '…'
    d.text((92, 190), short_title, font=title_font, fill='#ffffff')
    # A compact translucent backing keeps captions readable over the scene.
    font = _font(CAPTION_FONT_SIZE)
    lines = _wrap_caption(text, d, font)
    overlay = Image.new('RGBA', image.size, (0, 0, 0, 0))
    box = ImageDraw.Draw(overlay)
    line_height = 54
    top = 949 - (len(lines) * line_height + 15)
    _rounded(box, (93, top, 573, 949), 15, (12, 19, 28, 205))
    for number, line in enumerate(lines):
        width = box.textlength(line, font=font)
        box.text((333 - width / 2, top + 3 + number * line_height), line, font=font, fill='#ffffff')
    image = Image.alpha_composite(image.convert('RGBA'), overlay).convert('RGB')
    # Scale the entire composition, including captions, inside the vertical
    # frame. A softened version of the scene fills the remaining space.
    background = ImageEnhance.Brightness(image.filter(ImageFilter.GaussianBlur(35))).enhance(0.55)
    inset = image.resize((612, 1088), Image.Resampling.LANCZOS)
    background.paste(inset, ((720 - inset.width) // 2, (1280 - inset.height) // 2))
    background.save(path)

def _comic_caption_overlay(path, title, speaker, caption, content_type='mystery_stories'):
    """Keep the text fixed while the image behind it moves."""
    image = Image.new('RGBA', (720, 1280), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    _rounded(draw, (72, 150, 594, 239), 14, (12, 19, 28, 220))
    draw.text((92, 164), 'FICTION' if content_type == 'custom_stories' else 'MYSTERY / FICTION', font=_font(18), fill='#e6bb77')
    title_font = _font(29)
    label = title.strip()
    while label and draw.textlength(label, font=title_font) > 475:
        label = label[:-1]
    draw.text((92, 190), label, font=title_font, fill='white')
    font = _font(CAPTION_FONT_SIZE)
    lines = _wrap_caption(caption, draw, font)
    top = 949 - (len(lines) * 54 + 45)
    _rounded(draw, (93, top, 573, 949), 15, (12, 19, 28, 220))
    draw.text((115, top + 8), speaker.upper()[:18], font=_font(18), fill='#e6bb77')
    for number, line in enumerate(lines):
        width = draw.textlength(line, font=font)
        draw.text((333 - width / 2, top + 32 + number * 54), line, font=font, fill='white')
    image.save(path)


def _render_comic_segment(ffmpeg, temp, index, speaker, title, captions, caption_positions, wav, artwork, output, reveal=0, content_type='mystery_stories'):
    with wave.open(str(wav), 'rb') as voice:
        duration = voice.getnframes() / voice.getframerate() + .125
    fps = 24
    frame_total = max(1, round(duration * fps))
    sources = [artwork[speaker.lower()]]
    has_cutaway = index in {0, reveal} and '__cutaway__' in artwork
    if has_cutaway:
        sources.append(artwork['__cutaway__'])
    overlays = []
    for caption_index, caption in enumerate(captions):
        overlay = temp / f'{index}-caption-{caption_index}.png'
        _comic_caption_overlay(overlay, title, speaker, caption, content_type)
        overlays.append(overlay)
    command = [ffmpeg, '-v', 'error', '-y']
    for source in sources:
        command += ['-loop', '1', '-framerate', str(fps), '-i', str(source)]
    for overlay in overlays:
        command += ['-loop', '1', '-framerate', str(fps), '-i', str(overlay)]
    audio_input = len(sources) + len(overlays)
    command += ['-i', str(wav)]
    # FFmpeg performs the subpixel zoom at output frame rate; captions are
    # composited afterwards, so their size and position do not change.
    zoom = f"zoompan=z='1.00+0.10*on/{frame_total}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s=720x1280:fps={fps}"
    filters = [f'[0:v]{zoom}[base]']
    current = 'base'
    if has_cutaway:
        filters += [f'[1:v]{zoom}[cut]', f"[base][cut]overlay=enable='lt(t,{duration * .42:.4f})'[scene]"]
        current = 'scene'
    for j in range(len(overlays)):
        positions = [n for n, value in enumerate(caption_positions) if value == j]
        if not positions:
            continue
        start, end = positions[0] * .125, min(duration, (positions[-1] + 1) * .125)
        label = f'caption{j}'
        filters.append(f"[{current}][{len(sources) + j}:v]overlay=enable='gte(t,{start:.4f})*lt(t,{end:.4f})'[{label}]")
        current = label
    command += ['-filter_complex', ';'.join(filters), '-map', f'[{current}]', '-map', f'{audio_input}:a:0',
                '-t', f'{duration:.4f}', '-r', str(fps), '-c:v', 'libx264', '-preset', 'ultrafast',
                '-threads', '1', '-pix_fmt', 'yuv420p', '-c:a', 'aac',
                '-af', 'adenorm,loudnorm=I=-16:TP=-1.5:LRA=11,apad=pad_dur=0.125',
                '-ar', '24000', '-movflags', '+faststart', str(output)]
    subprocess.run(command, check=True, timeout=240, capture_output=True)


def _caption_chunks(text, limit=35):
    """Keep captions short enough to read on a vertical screen."""
    chunks, current = [], ''
    for word in text.split():
        if len(word) > min(limit, 20):
            if current:
                chunks.append(current)
                current = ''
            fragment = min(limit, 20)
            chunks.extend(word[i:i + fragment] for i in range(0, len(word), fragment))
            continue
        candidate = f'{current} {word}'.strip()
        if current and len(candidate) > limit:
            chunks.append(current)
            current = word
        else:
            current = candidate
    if current:
        chunks.append(current)
    if len(chunks) > 1 and len(chunks[-1].split()) == 1 and len(chunks[-2].split()) > 1:
        previous = chunks[-2].split()
        combined = previous[-1] + ' ' + chunks[-1]
        if len(combined) <= limit:
            chunks[-2] = ' '.join(previous[:-1])
            chunks[-1] = combined
    return chunks or [text]


def _speech_poses(path, frames_per_second=8):
    """Choose reusable mouth poses from short PCM volume windows."""
    with wave.open(str(path), 'rb') as voice:
        if voice.getsampwidth() != 2 or voice.getcomptype() != 'NONE':
            raise ValueError('Speech audio must be 16-bit PCM.')
        window = max(1, voice.getframerate() // frames_per_second)
        poses = []
        while raw := voice.readframes(window):
            samples = array.array('h')
            samples.frombytes(raw)
            if sys.byteorder != 'little':
                samples.byteswap()
            amplitude = sum(abs(sample) for sample in samples) / max(1, len(samples))
            poses.append(1 if amplitude >= 250 else 0)
    return poses or [0]


def _caption_positions(captions, activity):
    """Advance captions with audible speech and hold them through pauses."""
    if not activity:
        return []
    total = sum(len(caption) for caption in captions)
    active = sum(bool(value) for value in activity)
    progress = 0
    position = 0
    positions = []
    for index, speaking in enumerate(activity):
        if not active:
            position = index * total / len(activity)
        elif speaking:
            position = progress * total / active
        offset = position
        caption_index = 0
        while caption_index < len(captions) - 1 and offset >= len(captions[caption_index]):
            offset -= len(captions[caption_index])
            caption_index += 1
        positions.append(caption_index)
        progress += bool(speaking)
    return positions



def _lip_sync_poses(path, text, frames_per_second=8):
    """Use timed phonemes when available; retain offline amplitude fallback."""
    # Rhubarb uses an English recognizer; its phonemes are not valid for Hindi.
    if re.search(r'[\u0900-\u097f]', text):
        return [2 if pose else 0 for pose in _speech_poses(path, frames_per_second)]
    binary = shutil.which('rhubarb')
    if binary:
        try:
            with tempfile.TemporaryDirectory(prefix='lip-sync-') as directory:
                transcript = Path(directory) / 'dialogue.txt'
                transcript.write_text(text, encoding='utf-8')
                result = subprocess.run([binary, '--machineReadable', '--threads', '1',
                                         '--dialogFile', str(transcript), '--exportFormat', 'json', str(path)],
                                        capture_output=True, text=True, timeout=90, check=True)
                cues = json.loads(result.stdout)['mouthCues']
            with wave.open(str(path), 'rb') as voice:
                count = max(1, (voice.getnframes() * frames_per_second + voice.getframerate() - 1) // voice.getframerate())
            shapes = {'A': 0, 'X': 0, 'B': 1, 'C': 2, 'D': 2, 'E': 3, 'F': 3, 'G': 1, 'H': 1}
            poses = []
            cue_index = 0
            for frame in range(count):
                t = (frame + .5) / frames_per_second
                while cue_index < len(cues) and float(cues[cue_index]['end']) <= t:
                    cue_index += 1
                cue = cues[cue_index] if cue_index < len(cues) else None
                poses.append(shapes.get(cue['value'], 0) if cue and float(cue['start']) <= t else 0)
            return poses
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, json.JSONDecodeError):
            pass
    return [2 if pose else 0 for pose in _speech_poses(path, frames_per_second)]


def _line_emotions(script):
    emotions = []
    for raw in script.splitlines():
        match = re.match(r'^\s*([\w][\w .-]{0,28}):\s*(\S.*)$', raw)
        if not match or match.group(1).lower() in {'title', 'scene', 'setting', 'narration', 'hook', 'description'}:
            continue
        spoken = re.sub(r'\[[^\]]*\]|\([^)]*\)', '', match.group(2)).strip().strip('"')
        if spoken:
            direction = re.search(r'[\[(]\s*(angry|frustrated|surprised|confused|happy|excited|skeptical|awkward|tired|smug|nervous)\s*[\])]', match.group(2), re.I)
            emotions.append(direction.group(1).lower() if direction else 'neutral')
    return emotions

def _save_stage(source, destination):
    # Each private deployment admits one renderer. Links retain only finished
    # stages and never copy video bytes while holding a database transaction.
    if not destination.exists():
        os.link(source, destination)
    files = sorted(destination.parent.parent.glob('*/*'), key=lambda path: path.stat().st_mtime)
    size = sum(path.stat().st_size for path in files)
    for path in files:
        if size <= 256 * 1024 * 1024:
            break
        size -= path.stat().st_size
        path.unlink()


def render(script, output_path, *, speech_command='espeak-ng', ffmpeg_command='ffmpeg', voice_settings=None, content_type='workplace_skits', visual_style='illustrated', image_credentials=None):
    original_script = script
    script = normalize_hindi(script)
    lines = dialogue_lines(script)
    if re.search(r'[\u0900-\u097f]', script):
        if not features.check_feature('raqm'):
            raise RenderQualityError('Hindi captions require Pillow with RAQM text shaping. Install RAQM support before rendering.')
        if not (Path(__file__).with_name('fonts') / 'NotoSansDevanagari.ttf').is_file():
            raise RenderQualityError('Hindi captions require a Devanagari font. Install Noto Sans Devanagari before rendering.')
    emotions = _line_emotions(script)
    scene = _workplace_scene(script) if content_type == 'workplace_skits' else 'office'
    title_match = re.search(r'^\s*Title:\s*(.+)$', script, re.IGNORECASE | re.MULTILINE)
    title = title_match.group(1).strip().strip('"') if title_match else 'Office moments'
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='.skit-') as temporary:
        temp = Path(temporary)
        speakers = _speaker_slots(lines, content_type)
        cast = []
        for speaker, _ in lines:
            key = speaker.casefold()
            if not any(name.casefold() == key for name, _ in cast):
                cast.append((speaker, speakers[key]))
        if visual_style not in {'illustrated', 'motion_comic'} or (visual_style == 'motion_comic' and content_type not in {'mystery_stories', 'custom_stories'}) or (content_type == 'custom_stories' and visual_style != 'motion_comic'):
            raise RenderQualityError('Unsupported visual style for this project.')
        art_dir = output.parent / _artwork_folder(original_script, voice_settings)
        artwork = _generate_comic_art(script, cast, image_credentials, art_dir, voice_settings, content_type) if visual_style == 'motion_comic' else {}
        inputs = [script, voice_settings, content_type, visual_style, speech_command, ffmpeg_command,
                  hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  [hashlib.sha256(path.read_bytes()).hexdigest() for path in artwork.values()]]
        cache_root = (output.parent.parent if output.parent.parent.name == 'factory' else output.parent) / '.render-stages'
        stage = cache_root / hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
        stage.mkdir(parents=True, exist_ok=True)
        for index in range(len(lines)):
            for suffix in ('wav', 'mp4'):
                cached = stage / f'{index}.{suffix}'
                if cached.is_file():
                    os.link(cached, temp / cached.name)
        reveal = _art_direction(script)[2]
        segments = []
        if voice_settings and voice_settings['provider'] in {'kokoro', 'mithi'}:
            import factory_tts
            requests = []
            for idx, (speaker, text) in enumerate(lines):
                speaker_id = speakers[speaker.casefold()]
                voice = _voice_for_speaker(voice_settings, speaker_id)
                if voice not in (factory_tts.MITHI_VOICES if voice_settings['provider'] == 'mithi' else factory_tts.KOKORO_VOICES):
                    raise factory_tts.SpeechError('Invalid voice selection.')
                if (temp / f'{idx}.wav').exists() or (temp / f'{idx}.mp4').exists():
                    continue
                requests.append({'text': text, 'voice': voice, 'path': str(temp / f'{idx}.wav')})
            if requests:
                try:
                    subprocess.run([os.environ.get('MITHI_PYTHON', '/opt/mithi/bin/python' if Path('/opt/mithi/bin/python').is_file() else sys.executable) if voice_settings['provider'] == 'mithi' else sys.executable, str(Path(__file__).with_name('factory_mithi.py' if voice_settings['provider'] == 'mithi' else 'factory_kokoro.py'))],
                                   input=json.dumps(requests).encode(), check=True, timeout=600, capture_output=True)
                except (subprocess.SubprocessError, OSError) as exc:
                    raise factory_tts.SpeechError(f"{'Mithi' if voice_settings['provider'] == 'mithi' else 'Kokoro'} voice generation failed. Check the model installation and server memory.") from exc
        for idx, (speaker, text) in enumerate(lines):
            speaker_id = speakers[speaker.casefold()]
            wav, segment = temp / f'{idx}.wav', temp / f'{idx}.mp4'
            if segment.exists():
                segments.append(segment)
                continue
            if not wav.exists() and voice_settings and voice_settings['provider'] == 'google':
                import factory_tts
                voice = _voice_for_speaker(voice_settings, speaker_id)
                factory_tts.synthesize(text, wav, voice)
            elif not wav.exists() and (not voice_settings or voice_settings['provider'] not in {'kokoro', 'mithi'}):
                subprocess.run([speech_command, '-s', '155', '-p', str(40 + (speaker_id % 4) * 12),
                                '-w', str(wav)], input=text.encode('utf-8'), check=True, timeout=60, capture_output=True)
            _validate_speech(wav)
            _save_stage(wav, stage / wav.name)
            captions = _caption_chunks(text)
            if ''.join(''.join(captions).split()) != ''.join(text.split()):
                raise RenderQualityError('The captions could not be matched to the dialogue. Retry the render.')
            activity = _speech_poses(wav)
            # Motion comics move artwork rather than mouth shapes; amplitude
            # already provides the timing needed for caption placement.
            poses = activity if artwork else _lip_sync_poses(wav, text)
            activity = (activity + [0] * len(poses))[:len(poses)]
            caption_positions = _caption_positions(captions, activity)
            # A brief closed-mouth beat separates dialogue turns and avoids
            # abrupt voice cuts. Both streams receive the same added length.
            poses.append(0)
            caption_positions.append(len(captions) - 1)
            if artwork:
                _render_comic_segment(ffmpeg_command, temp, idx, speaker, title, captions,
                                      caption_positions, wav, artwork, segment, reveal=reveal, content_type=content_type)
                _save_stage(segment, stage / segment.name)
                segments.append(segment)
                continue
            manifest = temp / f'{idx}-poses.txt'
            frame_names = []
            rendered = {}
            for n, mouth in enumerate(poses):
                caption_index = caption_positions[n]
                gesture = (n // 8) % 4
                blink = n % 23 == 11
                # Establish the scene before alternating speaker-focused shots.
                shot = 'wide' if idx % 3 == 0 else 'close'
                phase = min(15, n * 16 // max(1, len(poses))) if artwork else 0
                key = (caption_index, mouth if not artwork else 0, gesture if not artwork else 0, blink if not artwork else False, shot, phase, bool(artwork and idx == 0 and n < len(poses) // 2))
                if key not in rendered:
                    frame = temp / f'{idx}-frame-{len(rendered)}.png'
                    _draw_frame(frame, title, speaker, captions[caption_index], speaker_id,
                                mouth_shape=mouth, gesture=gesture, blink=blink, cast=cast,
                                shot=shot, emotion=emotions[idx], content_type=content_type,
                                artwork=artwork.get('__cutaway__') if artwork and idx == 0 and n < len(poses) // 2 else artwork.get(speaker.lower()), motion_phase=phase,
                                presentation=_voice_presentation(voice_settings, speaker_id) if content_type == 'workplace_skits' else None,
                                scene=scene)
                    rendered[key] = frame.name
                frame_names.append(rendered[key])
            manifest.write_text(''.join(f"file '{name}'\nduration 0.125\n" for name in frame_names) +
                                f"file '{frame_names[-1]}'\n", encoding='utf-8')
            subprocess.run([ffmpeg_command, '-v', 'error', '-y', '-f', 'concat', '-safe', '1',
                            '-i', str(manifest), '-i', str(wav), '-r', '12', '-shortest', '-c:v', 'libx264',
                            '-preset', 'ultrafast', '-threads', '1', '-pix_fmt', 'yuv420p',
                            '-c:a', 'aac', '-af', 'adenorm,loudnorm=I=-16:TP=-1.5:LRA=11,apad=pad_dur=0.125', '-ar', '24000', '-movflags', '+faststart', str(segment)],
                           check=True, timeout=180, capture_output=True)
            _save_stage(segment, stage / segment.name)
            segments.append(segment)
        manifest = temp / 'concat.txt'
        manifest.write_text(''.join(f"file '{part.name}'\n" for part in segments), encoding='utf-8')
        complete = temp / 'complete.mp4'
        subprocess.run([ffmpeg_command, '-v', 'error', '-y', '-f', 'concat', '-safe', '1',
                        '-i', str(manifest), '-c', 'copy', '-movflags', '+faststart', str(complete)],
                       check=True, timeout=120, capture_output=True)
        _validate_video(complete)
        if visual_style == 'motion_comic':
            # A quiet generated drone adds atmosphere without external music rights.
            mixed = temp / 'complete-with-ambience.mp4'
            subprocess.run([ffmpeg_command, '-v', 'error', '-y', '-i', str(complete),
                            '-f', 'lavfi', '-i', 'sine=frequency=58:sample_rate=24000',
                            '-filter_complex', '[1:a]volume=0.09[bed];[0:a][bed]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]',
                            '-map', '0:v:0', '-map', '[a]', '-c:v', 'copy', '-c:a', 'aac',
                            '-shortest', '-movflags', '+faststart', str(mixed)],
                           check=True, timeout=120, capture_output=True)
            _validate_video(mixed)
            complete = mixed
        complete.replace(output)
        shutil.rmtree(stage, ignore_errors=True)
