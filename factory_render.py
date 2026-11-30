"""Low-resource, offline illustrated skit renderer for the owner workspace."""
import re
import array
import json
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

MAX_LINES = 16
MAX_LINE_LENGTH = 150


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


def _font(size):
    for path in ('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', '/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf', '/System/Library/Fonts/Helvetica.ttc'):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default()


def _rounded(draw, xy, radius, fill, outline=None, width=1):
    draw.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)


def _draw_office(draw):
    """A reusable scene drawn with simple vector primitives, not external assets."""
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
    # A plant gives the office some depth without covering the characters.
    draw.polygon([(610, 733), (653, 733), (646, 786), (617, 786)], fill='#a56d58')
    draw.line((632, 734, 632, 648), fill='#506e5a', width=7)
    for box in ((590, 625, 633, 676), (630, 610, 670, 664), (598, 669, 634, 707), (631, 661, 671, 704)):
        draw.ellipse(box, fill='#668b70')
    # Desk, keyboard and coffee cup.
    _rounded(draw, (18, 704, 702, 743), 9, '#69534d')
    draw.rectangle((35, 742, 686, 1280), fill='#9e7e69')
    _rounded(draw, (260, 677, 453, 707), 8, '#314451')
    draw.rectangle((283, 640, 432, 682), fill='#536a71')
    _rounded(draw, (536, 672, 564, 704), 4, '#f1e7d8')
    draw.arc((554, 677, 576, 697), 270, 90, fill='#f1e7d8', width=5)


def _character(draw, center, identity, active, mouth_open, gesture, blink):
    """Draw a repeatable character; expression and gestures change per pose."""
    skins = ('#dca27d', '#ad795f', '#c18d71', '#8c5d4d')
    shirts = ('#4c6b87', '#b66756', '#717c5c', '#80647c')
    hairs = ('#302e35', '#44332e', '#272d35', '#453531')
    skin, shirt, hair = skins[identity % 4], shirts[identity % 4], hairs[identity % 4]
    # Small shifts in the speaking pose make the silhouette feel less static.
    x = center + (4 if active and gesture else 0)
    # Seat, torso and two arms. Raised hand varies while speaking.
    _rounded(draw, (x-115, 466, x+115, 718), 39, '#5d6268')
    _rounded(draw, (x-98, 520, x+98, 709), 40, shirt)
    draw.line((x-68, 564, x-121, 653), fill=shirt, width=39)
    draw.line((x+68, 564, x+121, 628 if gesture else 665), fill=shirt, width=39)
    draw.ellipse((x-132, 639, x-105, 668), fill=skin)
    hy = 613 if gesture else 650
    draw.ellipse((x+107, hy, x+135, hy+31), fill=skin)
    draw.rectangle((x-22, 500, x+22, 545), fill=skin)
    draw.ellipse((x-75, 337, x+75, 521), fill=skin, outline='#403c3b', width=4)
    # Hair silhouettes differ, making identity stable when the speaker changes.
    if identity % 2 == 0:
        draw.pieslice((x-78, 322, x+78, 458), 180, 355, fill=hair)
        draw.polygon([(x-74, 383), (x-66, 352), (x-22, 331), (x+48, 347), (x+74, 379),
                      (x+57, 398), (x+8, 376), (x-26, 394)], fill=hair)
    else:
        draw.pieslice((x-83, 319, x+83, 476), 180, 355, fill=hair)
        draw.polygon([(x-75, 376), (x-72, 454), (x-60, 440), (x-53, 378), (x+58, 375),
                      (x+61, 438), (x+77, 455), (x+76, 377)], fill=hair)
    draw.line((x-42, 419, x-20, 415), fill=hair, width=4)
    draw.line((x+20, 415, x+42, 419), fill=hair, width=4)
    for eye in (-30, 30):
        if blink:
            draw.line((x+eye-7, 439, x+eye+7, 439), fill='#292d34', width=4)
        else:
            draw.ellipse((x+eye-5, 433, x+eye+5, 447), fill='#292d34')
    draw.arc((x-8, 441, x+8, 466), 10, 150, fill='#a56857', width=2)
    if active and mouth_open:
        draw.ellipse((x-13, 473, x+13, 488), fill='#522e32')
        draw.arc((x-8, 478, x+8, 486), 0, 180, fill='#d88b86', width=3)
    else:
        draw.arc((x-17, 463, x+17, 485), 10, 170, fill='#663f3a', width=3)
    # Collar and small badge anchor the character to their role.
    draw.polygon([(x-25, 524), (x, 547), (x-22, 563), (x-42, 530)], fill='#f6f1e8')
    draw.polygon([(x+25, 524), (x, 547), (x+22, 563), (x+42, 530)], fill='#f6f1e8')
    _rounded(draw, (x+30, 581, x+57, 598), 3, '#e9dbb8')


def _draw_frame(path, title, speaker, text, index, *, mouth_open=False, gesture=False, blink=False, cast=None):
    image = Image.new('RGB', (720, 1280))
    d = ImageDraw.Draw(image)
    _draw_office(d)
    cast = cast or [(speaker, index)]
    other = next(((name, ident) for name, ident in cast if ident != index), None)
    # Keep the two characters on consistent sides across their dialogue turns.
    participants = sorted([(speaker, index)] + ([other] if other else []), key=lambda entry: entry[1])
    for slot, (name, ident) in enumerate(participants):
        center = (220, 500)[slot] if len(participants) > 1 else 360
        active = ident == index
        if active:
            d.ellipse((center-124, 292, center+124, 645), fill='#e7ded0')
        _character(d, center, ident, active, mouth_open if active else False,
                   gesture if active else False, blink if active else False)
        label = name.strip()[:18].upper()
        bbox = d.textbbox((0, 0), label, font=_font(17))
        width = min(216, max(70, bbox[2] + 28))
        _rounded(d, (center-width//2, 263, center+width//2, 294), 13,
                 '#273b4b' if active else '#72817e')
        d.text((center-width//2+14, 269), label, font=_font(17), fill='#ffffff')
    # Fill the vertical frame with the scene while keeping the cast in view.
    image = image.resize((864, 1536), Image.Resampling.LANCZOS).crop((72, 0, 792, 1280))
    d = ImageDraw.Draw(image)
    # Branded top line and headline remain well inside vertical-video safe margins.
    _rounded(d, (42, 48, 678, 137), 14, '#233343')
    d.text((62, 62), 'OFFICE  /  SHORT STORIES', font=_font(18), fill='#e6bb77')
    title_font = _font(29)
    short_title = title.strip()
    while short_title and d.textlength(short_title, font=title_font) > 570:
        short_title = short_title[:-1]
    if short_title != title.strip():
        short_title = short_title.rstrip()[:-1] + '…'
    d.text((62, 88), short_title, font=title_font, fill='#ffffff')
    # A compact translucent backing keeps captions readable over the scene.
    font = _font(46)
    while d.textlength(text, font=font) > 500 and font.size > 14:
        font = _font(font.size - 2)
    width = int(d.textlength(text, font=font))
    overlay = Image.new('RGBA', image.size, (0, 0, 0, 0))
    box = ImageDraw.Draw(overlay)
    _rounded(box, (360 - width // 2 - 20, 938, 360 + width // 2 + 20, 1007), 15, (12, 19, 28, 205))
    box.text((360 - width // 2, 946), text, font=font, fill='#ffffff')
    image = Image.alpha_composite(image.convert('RGBA'), overlay).convert('RGB')
    image.save(path)

def _caption_chunks(text, limit=35):
    """Keep captions short enough to read on a vertical screen."""
    chunks, current = [], ''
    for word in text.split():
        candidate = f'{current} {word}'.strip()
        if current and len(candidate) > limit:
            chunks.append(current)
            current = word
        else:
            current = candidate
    if current:
        chunks.append(current)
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


def render(script, output_path, *, speech_command='espeak-ng', ffmpeg_command='ffmpeg', voice_settings=None):
    lines = dialogue_lines(script)
    title_match = re.search(r'^\s*Title:\s*(.+)$', script, re.IGNORECASE | re.MULTILINE)
    title = title_match.group(1).strip().strip('"') if title_match else 'Office moments'
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='.skit-') as temporary:
        temp = Path(temporary)
        speakers = {}
        cast = []
        for speaker, _ in lines:
            key = speaker.lower()
            if key not in speakers:
                speakers[key] = len(speakers)
                cast.append((speaker, speakers[key]))
        segments = []
        if voice_settings and voice_settings['provider'] == 'kokoro':
            import factory_tts
            voice_by_speaker = {}
            requests = []
            for idx, (speaker, text) in enumerate(lines):
                speaker_id = voice_by_speaker.setdefault(speaker.lower(), len(voice_by_speaker))
                voice = voice_settings['voice_one'] if speaker_id % 2 == 0 else voice_settings['voice_two']
                if voice not in factory_tts.KOKORO_VOICES:
                    raise factory_tts.SpeechError('Invalid Kokoro voice.')
                requests.append({'text': text, 'voice': voice, 'path': str(temp / f'{idx}.wav')})
            try:
                subprocess.run([sys.executable, str(Path(__file__).with_name('factory_kokoro.py'))],
                               input=json.dumps(requests).encode(), check=True, timeout=600, capture_output=True)
            except (subprocess.SubprocessError, OSError) as exc:
                raise factory_tts.SpeechError('Kokoro voice generation failed. Check the model installation and server memory.') from exc
        for idx, (speaker, text) in enumerate(lines):
            speaker_id = speakers.setdefault(speaker.lower(), len(speakers))
            wav, segment = temp / f'{idx}.wav', temp / f'{idx}.mp4'
            if voice_settings and voice_settings['provider'] == 'google':
                import factory_tts
                voice = voice_settings['voice_one'] if speaker_id % 2 == 0 else voice_settings['voice_two']
                factory_tts.synthesize(text, wav, voice)
            elif not voice_settings or voice_settings['provider'] != 'kokoro':
                subprocess.run([speech_command, '-s', '155', '-p', str(40 + (speaker_id % 4) * 12),
                                '-w', str(wav)], input=text.encode('utf-8'), check=True, timeout=60, capture_output=True)
            captions = _caption_chunks(text)
            frames = []
            for caption_index, caption in enumerate(captions):
                variants = [temp / f'{idx}-caption-{caption_index}-pose-{pose}.png' for pose in range(8)]
                for pose, frame in enumerate(variants):
                    _draw_frame(frame, title, speaker, caption, speaker_id,
                                mouth_open=bool(pose & 1), gesture=bool(pose & 2),
                                blink=bool(pose & 4), cast=cast)
                frames.append(variants)
            poses = _speech_poses(wav)
            manifest = temp / f'{idx}-poses.txt'
            total_weight = sum(len(caption) for caption in captions)
            frame_names = []
            for n, mouth in enumerate(poses):
                position = n * total_weight / len(poses)
                caption_index = 0
                while caption_index < len(captions) - 1 and position >= len(captions[caption_index]):
                    position -= len(captions[caption_index])
                    caption_index += 1
                pose = mouth + (2 if (n // 8) % 2 else 0) + (4 if n % 23 == 11 else 0)
                frame_names.append(frames[caption_index][pose].name)
            manifest.write_text(''.join(f"file '{name}'\nduration 0.125\n" for name in frame_names) +
                                f"file '{frame_names[-1]}'\n", encoding='utf-8')
            subprocess.run([ffmpeg_command, '-v', 'error', '-y', '-f', 'concat', '-safe', '1',
                            '-i', str(manifest), '-i', str(wav), '-r', '12', '-shortest', '-c:v', 'libx264',
                            '-preset', 'ultrafast', '-threads', '1', '-pix_fmt', 'yuv420p',
                            '-c:a', 'aac', '-af', 'adenorm,loudnorm=I=-16:TP=-1.5:LRA=11', '-ar', '24000', '-movflags', '+faststart', str(segment)],
                           check=True, timeout=180, capture_output=True)
            segments.append(segment)
        manifest = temp / 'concat.txt'
        manifest.write_text(''.join(f"file '{part.name}'\n" for part in segments), encoding='utf-8')
        complete = temp / 'complete.mp4'
        subprocess.run([ffmpeg_command, '-v', 'error', '-y', '-f', 'concat', '-safe', '1',
                        '-i', str(manifest), '-c', 'copy', '-movflags', '+faststart', str(complete)],
                       check=True, timeout=120, capture_output=True)
        complete.replace(output)
