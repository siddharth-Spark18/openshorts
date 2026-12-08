"""Customizable character profiles, scene presets, and speaker-to-voice alignment."""
import hashlib
import re
import unicodedata

import factory_tts

_REACTION_EMOTIONS = (
    'neutral', 'happy', 'excited', 'smug', 'angry', 'frustrated',
    'tired', 'exhausted', 'confused', 'awkward', 'surprised',
    'shocked', 'worried', 'skeptical', 'sad', 'nervous', 'deadpan',
)
SPEAKER_NAME_CHARCLASS = r"[\w\u0300-\u036f\u0900-\u097f\u0980-\u09ff .'\u2019-]"
SPEAKER_NAME_PATTERN = rf"[\w\u0900-\u097f]{SPEAKER_NAME_CHARCLASS}{{0,27}}"
SPEAKER_NAME_RE = re.compile(rf"^{SPEAKER_NAME_PATTERN}$")
SPEAKER_LINE_RE = re.compile(rf"^\s*({SPEAKER_NAME_PATTERN}):\s*(\S.*)$")
REACTION_LINE_RE = re.compile(
    rf"^\s*\[Reaction:\s*([\w\u0900-\u097f]{SPEAKER_NAME_CHARCLASS}{{0,27}}?)(?:\s+({'|'.join(_REACTION_EMOTIONS)}))?\s*\]\s*$",
    re.I,
)

SCENE_PRESETS = (
    'auto',
    'office',
    'break_room',
    'hallway',
    'living_room',
    'outdoor',
    'mystery',
    'studio',
)

SKIN_TONES = {
    'ivory': '#fbf8f3',
    'fair': '#f2ccb0',
    'warm': '#e0a984',
    'tan': '#c78962',
    'medium': '#a66d4d',
    'deep': '#754636',
}

HAIR_COLORS = {
    'black': '#1f232a',
    'espresso': '#3b2b24',
    'chestnut': '#5a3a29',
    'auburn': '#8a422b',
    'blonde': '#c4964c',
    'silver': '#7c8490',
}

OUTFIT_COLORS = {
    'teal': '#2d6d8c',
    'terracotta': '#d46a3e',
    'navy': '#334866',
    'sage': '#4f7a65',
    'plum': '#6f4e7c',
    'mustard': '#c48935',
    'charcoal': '#3d4551',
    'crimson': '#a84448',
}

HAIR_STYLES = ('short_part', 'long_wavy', 'bob', 'ponytail', 'curly', 'fade', 'bun')
OUTFIT_STYLES = ('polo', 'blazer', 'sweater', 'tshirt', 'kurta', 'hoodie')
ACCESSORIES = ('none', 'glasses', 'badge', 'headset')
PROPS = ('auto', 'laptop', 'mug', 'clipboard', 'phone', 'none')
PRESENTATIONS = ('auto', 'woman', 'man', 'person')

DEFAULT_CASTS = {
    ('workplace_skits', 'en'): [
        {
            'name': 'Maya',
            'role': 'practical specialist',
            'presentation': 'woman',
            'skin_tone': 'warm',
            'hair_style': 'long_wavy',
            'hair_color': 'black',
            'outfit_style': 'sweater',
            'outfit_color': 'terracotta',
            'accessory': 'none',
            'prop': 'laptop',
            'voice': '',
        },
        {
            'name': 'Jordan',
            'role': 'impatient manager',
            'presentation': 'man',
            'skin_tone': 'fair',
            'hair_style': 'short_part',
            'hair_color': 'espresso',
            'outfit_style': 'polo',
            'outfit_color': 'teal',
            'accessory': 'none',
            'prop': 'mug',
            'voice': '',
        },
        {
            'name': 'Priya',
            'role': 'practical teammate',
            'presentation': 'woman',
            'skin_tone': 'tan',
            'hair_style': 'ponytail',
            'hair_color': 'black',
            'outfit_style': 'blazer',
            'outfit_color': 'sage',
            'accessory': 'glasses',
            'prop': 'clipboard',
            'voice': '',
        },
    ],
    ('workplace_skits', 'hi'): [
        {
            'name': 'Asha',
            'role': 'practical specialist',
            'presentation': 'woman',
            'skin_tone': 'tan',
            'hair_style': 'long_wavy',
            'hair_color': 'black',
            'outfit_style': 'kurta',
            'outfit_color': 'terracotta',
            'accessory': 'none',
            'prop': 'laptop',
            'voice': '',
        },
        {
            'name': 'Ravi',
            'role': 'impatient manager',
            'presentation': 'man',
            'skin_tone': 'medium',
            'hair_style': 'short_part',
            'hair_color': 'black',
            'outfit_style': 'polo',
            'outfit_color': 'teal',
            'accessory': 'none',
            'prop': 'mug',
            'voice': '',
        },
        {
            'name': 'Meera',
            'role': 'practical teammate',
            'presentation': 'woman',
            'skin_tone': 'warm',
            'hair_style': 'bun',
            'hair_color': 'espresso',
            'outfit_style': 'blazer',
            'outfit_color': 'sage',
            'accessory': 'glasses',
            'prop': 'clipboard',
            'voice': '',
        },
    ],
    ('mystery_stories', 'en'): [
        {
            'name': 'Leo',
            'role': 'observant investigator',
            'presentation': 'man',
            'skin_tone': 'fair',
            'hair_style': 'short_part',
            'hair_color': 'black',
            'outfit_style': 'blazer',
            'outfit_color': 'navy',
            'accessory': 'none',
            'prop': 'phone',
            'voice': '',
        },
        {
            'name': 'Maya',
            'role': 'sharp-eyed witness',
            'presentation': 'woman',
            'skin_tone': 'warm',
            'hair_style': 'bob',
            'hair_color': 'espresso',
            'outfit_style': 'sweater',
            'outfit_color': 'plum',
            'accessory': 'none',
            'prop': 'clipboard',
            'voice': '',
        },
        {
            'name': 'Clara',
            'role': 'archivist',
            'presentation': 'woman',
            'skin_tone': 'fair',
            'hair_style': 'ponytail',
            'hair_color': 'auburn',
            'outfit_style': 'blazer',
            'outfit_color': 'charcoal',
            'accessory': 'glasses',
            'prop': 'none',
            'voice': '',
        },
    ],
    ('mystery_stories', 'hi'): [
        {
            'name': 'Kabir',
            'role': 'observant investigator',
            'presentation': 'man',
            'skin_tone': 'tan',
            'hair_style': 'short_part',
            'hair_color': 'black',
            'outfit_style': 'blazer',
            'outfit_color': 'navy',
            'accessory': 'none',
            'prop': 'phone',
            'voice': '',
        },
        {
            'name': 'Naina',
            'role': 'sharp-eyed witness',
            'presentation': 'woman',
            'skin_tone': 'warm',
            'hair_style': 'long_wavy',
            'hair_color': 'black',
            'outfit_style': 'kurta',
            'outfit_color': 'plum',
            'accessory': 'none',
            'prop': 'none',
            'voice': '',
        },
        {
            'name': 'Dev',
            'role': 'caretaker',
            'presentation': 'man',
            'skin_tone': 'medium',
            'hair_style': 'fade',
            'hair_color': 'silver',
            'outfit_style': 'sweater',
            'outfit_color': 'charcoal',
            'accessory': 'glasses',
            'prop': 'none',
            'voice': '',
        },
    ],
    ('custom_stories', 'en'): [
        {
            'name': 'Alex',
            'role': 'lead character',
            'presentation': 'woman',
            'skin_tone': 'warm',
            'hair_style': 'bob',
            'hair_color': 'espresso',
            'outfit_style': 'sweater',
            'outfit_color': 'terracotta',
            'accessory': 'none',
            'prop': 'mug',
            'voice': '',
        },
        {
            'name': 'Sam',
            'role': 'counterpart',
            'presentation': 'man',
            'skin_tone': 'fair',
            'hair_style': 'short_part',
            'hair_color': 'chestnut',
            'outfit_style': 'hoodie',
            'outfit_color': 'teal',
            'accessory': 'none',
            'prop': 'phone',
            'voice': '',
        },
        {
            'name': 'Riley',
            'role': 'friend',
            'presentation': 'person',
            'skin_tone': 'tan',
            'hair_style': 'curly',
            'hair_color': 'black',
            'outfit_style': 'tshirt',
            'outfit_color': 'mustard',
            'accessory': 'glasses',
            'prop': 'none',
            'voice': '',
        },
    ],
    ('custom_stories', 'hi'): [
        {
            'name': 'Asha',
            'role': 'lead character',
            'presentation': 'woman',
            'skin_tone': 'tan',
            'hair_style': 'long_wavy',
            'hair_color': 'black',
            'outfit_style': 'kurta',
            'outfit_color': 'terracotta',
            'accessory': 'none',
            'prop': 'mug',
            'voice': '',
        },
        {
            'name': 'Ravi',
            'role': 'counterpart',
            'presentation': 'man',
            'skin_tone': 'medium',
            'hair_style': 'short_part',
            'hair_color': 'black',
            'outfit_style': 'kurta',
            'outfit_color': 'teal',
            'accessory': 'none',
            'prop': 'phone',
            'voice': '',
        },
        {
            'name': 'Meera',
            'role': 'family member',
            'presentation': 'woman',
            'skin_tone': 'warm',
            'hair_style': 'bun',
            'hair_color': 'espresso',
            'outfit_style': 'kurta',
            'outfit_color': 'plum',
            'accessory': 'glasses',
            'prop': 'none',
            'voice': '',
        },
    ],
}


def valid_voices_for_provider(provider: str) -> set[str]:
    if provider == 'mithi':
        return set(factory_tts.MITHI_VOICES)
    if provider == 'kokoro':
        return set(factory_tts.KOKORO_VOICES)
    if provider == 'google':
        return set(factory_tts.VOICES)
    return set()


def default_voice_three(
    voice_settings: dict | None,
    language: str = 'en',
    presentation: str | None = None,
    extra_used: set[str] | None = None,
) -> str:
    """Pick a distinct default third voice compatible with the selected provider."""
    if not voice_settings:
        return ''
    provider = voice_settings.get('provider', 'offline')
    used = {voice_settings.get('voice_one'), voice_settings.get('voice_two')} | (extra_used or set())
    if provider == 'kokoro':
        candidates = (
            'af_bella', 'am_michael', 'bf_emma', 'bm_daniel',
            'af_sarah', 'am_puck', 'af_nova', 'am_liam',
        )
    elif provider == 'mithi':
        candidates = ('ahana', 'nakul', 'vaidehi', 'satvik', 'malini', 'vasant')
    elif provider == 'google':
        candidates = (
            ('hi-IN-Neural2-D', 'hi-IN-Neural2-C', 'hi-IN-Neural2-A', 'hi-IN-Neural2-B')
            if language == 'hi'
            else ('en-US-Neural2-C', 'en-US-Neural2-J', 'en-US-Neural2-F', 'en-US-Neural2-D')
        )
    else:
        return ''
    if presentation in {'woman', 'man'}:
        matched = next((voice for voice in candidates if voice not in used and voice_presentation(voice) == presentation), None)
        if matched:
            return matched
        matched = next((voice for voice in candidates if voice_presentation(voice) == presentation), None)
        if matched:
            return matched
    return next((voice for voice in candidates if voice not in used), candidates[0])


def voice_presentation(voice: str | None) -> str:
    """Infer character presentation from a configured voice ID."""
    value = (voice or '').strip()
    if not value:
        return 'person'
    if value.startswith(('af_', 'bf_')) or value in {
        'charvi', 'ahana', 'vaidehi', 'malini', 'jahnavi',
        'en-US-Neural2-C', 'en-US-Neural2-F', 'hi-IN-Neural2-A', 'hi-IN-Neural2-D',
    }:
        return 'woman'
    if value.startswith(('am_', 'bm_')) or value in {
        'satvik', 'anirban', 'nakul', 'vasant', 'siddhant',
        'en-US-Neural2-D', 'en-US-Neural2-J', 'hi-IN-Neural2-B', 'hi-IN-Neural2-C',
    }:
        return 'man'
    return 'person'


def default_story_profile(content_type: str = 'workplace_skits', language: str = 'en') -> dict:
    return {
        'scene_preset': 'auto',
        'captions_enabled': True,
        'music_enabled': True,
        'voice_three': '',
        'characters': [],
    }


def normalize_character(raw: dict, index: int = 0) -> dict:
    name = unicodedata.normalize('NFC', re.sub(r'\s+', ' ', str(raw.get('name') or '')).strip())[:28].strip()
    if not name:
        raise ValueError('Each character needs a name.')
    if not SPEAKER_NAME_RE.fullmatch(name):
        raise ValueError(f'Character name "{name}" contains unsupported characters.')
    role = re.sub(r'\s+', ' ', str(raw.get('role') or '')).strip()[:80]
    presentation = str(raw.get('presentation') or 'auto').strip().lower()
    if presentation not in PRESENTATIONS:
        presentation = 'auto'
    skin_tone = str(raw.get('skin_tone') or 'warm').strip().lower()
    if skin_tone not in SKIN_TONES:
        skin_tone = 'warm'
    hair_style = str(raw.get('hair_style') or ('long_wavy' if presentation == 'woman' else 'short_part')).strip().lower()
    if hair_style not in HAIR_STYLES:
        hair_style = 'short_part'
    hair_color = str(raw.get('hair_color') or 'black').strip().lower()
    if hair_color not in HAIR_COLORS:
        hair_color = 'black'
    outfit_style = str(raw.get('outfit_style') or 'polo').strip().lower()
    if outfit_style not in OUTFIT_STYLES:
        outfit_style = 'polo'
    outfit_color_keys = list(OUTFIT_COLORS)
    outfit_color = str(raw.get('outfit_color') or outfit_color_keys[index % len(outfit_color_keys)]).strip().lower()
    if outfit_color not in OUTFIT_COLORS:
        outfit_color = outfit_color_keys[index % len(outfit_color_keys)]
    accessory = str(raw.get('accessory') or 'none').strip().lower()
    if accessory not in ACCESSORIES:
        accessory = 'none'
    prop = str(raw.get('prop') or 'auto').strip().lower()
    if prop not in PROPS:
        prop = 'auto'
    voice = str(raw.get('voice') or '').strip()[:48]
    return {
        'name': name,
        'role': role,
        'presentation': presentation,
        'skin_tone': skin_tone,
        'hair_style': hair_style,
        'hair_color': hair_color,
        'outfit_style': outfit_style,
        'outfit_color': outfit_color,
        'accessory': accessory,
        'prop': prop,
        'voice': voice,
    }


def normalize_story_profile(raw: dict | None, *, provider: str = 'offline') -> dict:
    data = raw or {}
    scene_preset = str(data.get('scene_preset') or 'auto').strip().lower()
    if scene_preset not in SCENE_PRESETS:
        raise ValueError('Choose a valid scene preset.')
    captions_enabled = bool(data.get('captions_enabled', True))
    music_enabled = bool(data.get('music_enabled', True))
    voice_three = str(data.get('voice_three') or '').strip()[:48]
    allowed_voices = valid_voices_for_provider(provider)
    if voice_three and allowed_voices and voice_three not in allowed_voices:
        raise ValueError('Choose a valid third character voice for this voice engine.')
    raw_characters = data.get('characters') or []
    if not isinstance(raw_characters, list) or len(raw_characters) > 4:
        raise ValueError('Configure up to 4 characters per project.')
    characters = []
    seen_names = set()
    for idx, entry in enumerate(raw_characters):
        if not isinstance(entry, dict):
            raise ValueError('Invalid character entry.')
        char = normalize_character(entry, idx)
        key = char['name'].casefold()
        if key in seen_names:
            raise ValueError('Each character in a project must have a unique name.')
        if char['voice'] and allowed_voices and char['voice'] not in allowed_voices:
            raise ValueError(f"Choose a valid voice for {char['name']}.")
        seen_names.add(key)
        characters.append(char)
    return {
        'scene_preset': scene_preset,
        'captions_enabled': captions_enabled,
        'music_enabled': music_enabled,
        'voice_three': voice_three,
        'characters': characters,
    }


def reconcile_story_profile_for_provider(profile: dict | None, provider: str) -> dict:
    """Clear explicit character/third voices that are incompatible with the target provider."""
    data = dict(profile or {})
    allowed = valid_voices_for_provider(provider)
    voice_three = str(data.get('voice_three') or '').strip()
    if provider == 'offline' or (voice_three and allowed and voice_three not in allowed):
        data['voice_three'] = ''
    updated_chars = []
    for char in data.get('characters') or []:
        copy = dict(char)
        cvoice = str(copy.get('voice') or '').strip()
        if provider == 'offline' or (cvoice and allowed and cvoice not in allowed):
            copy['voice'] = ''
        updated_chars.append(copy)
    data['characters'] = updated_chars
    return normalize_story_profile(data, provider=provider)


def effective_characters(story_profile: dict | None, content_type: str = 'workplace_skits', language: str = 'en') -> list[dict]:
    configured = (story_profile or {}).get('characters') or []
    if configured:
        return configured
    return list(DEFAULT_CASTS.get((content_type, language), DEFAULT_CASTS[('custom_stories', language)]))


def _normalize_speaker_name(name: str) -> str:
    return unicodedata.normalize('NFC', re.sub(r'\s+', ' ', name or '').strip()).casefold()


def _match_character(speaker: str, characters: list[dict]) -> dict | None:
    key = _normalize_speaker_name(speaker)
    for char in characters:
        if _normalize_speaker_name(char['name']) == key:
            return char
    return None


def _slot_voice(
    voice_settings: dict | None,
    slot: int,
    story_profile: dict | None = None,
    language: str = 'en',
    desired_presentation: str | None = None,
    used_voices: set[str] | None = None,
) -> str | None:
    if not voice_settings or voice_settings.get('provider') not in {'kokoro', 'google', 'mithi'}:
        return None
    taken = used_voices or set()
    v1 = voice_settings.get('voice_one')
    v2 = voice_settings.get('voice_two')
    if slot in (0, 1):
        primary = v1 if slot == 0 else v2
        alternate = v2 if slot == 0 else v1
        if desired_presentation in {'woman', 'man'}:
            for cand in (primary, alternate):
                if cand and cand not in taken and voice_presentation(cand) == desired_presentation:
                    return cand
            for cand in (primary, alternate):
                if cand and voice_presentation(cand) == desired_presentation:
                    return cand
        for cand in (primary, alternate):
            if cand and cand not in taken:
                return cand
        return primary
    if slot == 2:
        configured_three = (story_profile or {}).get('voice_three') or ''
        allowed = valid_voices_for_provider(voice_settings.get('provider', ''))
        if configured_three:
            if allowed and configured_three not in allowed:
                raise factory_tts.SpeechError('Third character voice does not match the active voice provider.')
            return configured_three
        return default_voice_three(voice_settings, language, presentation=desired_presentation, extra_used=taken)
    if desired_presentation in {'woman', 'man'}:
        for cand in (v1, v2):
            if cand and cand not in taken and voice_presentation(cand) == desired_presentation:
                return cand
        for cand in (v1, v2):
            if cand and voice_presentation(cand) == desired_presentation:
                return cand
    for cand in ((v1, v2) if slot % 2 == 0 else (v2, v1)):
        if cand and cand not in taken:
            return cand
    return voice_settings.get('voice_one' if slot % 2 == 0 else 'voice_two')


def _deterministic_appearance(speaker: str, slot: int, presentation: str) -> dict:
    digest = hashlib.sha256(_normalize_speaker_name(speaker).encode('utf-8')).digest()
    skin_keys = ('fair', 'warm', 'tan', 'medium', 'deep')
    hair_colors = ('black', 'espresso', 'chestnut', 'auburn', 'silver')
    outfit_colors = ('teal', 'terracotta', 'navy', 'sage', 'plum', 'mustard', 'charcoal')
    woman_hair = ('long_wavy', 'bob', 'ponytail', 'bun', 'curly')
    man_hair = ('short_part', 'fade', 'curly')
    hair_pool = woman_hair if presentation == 'woman' else man_hair if presentation == 'man' else ('bob', 'short_part', 'curly')
    outfit_pool = ('sweater', 'blazer', 'polo', 'tshirt', 'hoodie')
    return {
        'skin_tone': skin_keys[digest[0] % len(skin_keys)],
        'hair_style': hair_pool[digest[1] % len(hair_pool)],
        'hair_color': hair_colors[digest[2] % len(hair_colors)],
        'outfit_style': outfit_pool[(digest[3] + slot) % len(outfit_pool)],
        'outfit_color': outfit_colors[(slot + digest[4] % 2) % len(outfit_colors)],
        'accessory': 'glasses' if digest[5] % 5 == 0 else 'none',
        'prop': 'none',
    }


def resolve_cast(
    lines: list[tuple[str, str]],
    *,
    content_type: str = 'workplace_skits',
    voice_settings: dict | None = None,
    story_profile: dict | None = None,
    language: str = 'en',
) -> list[dict]:
    """Resolve unique speakers to stable visual slots and consistent voices.

    Guarantees:
    - Up to 4 distinct speakers per script so anchors never overlap.
    - No character is duplicated across slots.
    - Configured characters keep their appearance and assigned voice regardless
      of speaking order in the script.
    - Default workplace Maya/Jordan cast keeps slots 0/1 across episodes.
    - Unlisted speakers receive deterministic non-overlapping visual slots and
      voice assignments aligned with their gender presentation when available.
    """
    configured = (story_profile or {}).get('characters') or []
    roster_names = []
    for speaker, _ in lines:
        key = _normalize_speaker_name(speaker)
        if not any(_normalize_speaker_name(existing) == key for existing in roster_names):
            roster_names.append(re.sub(r'\s+', ' ', speaker).strip())

    if len(roster_names) > 4:
        raise ValueError('Stories support up to 4 distinct speakers per script.')

    defaults = DEFAULT_CASTS.get((content_type, language), DEFAULT_CASTS[('custom_stories', language)])

    # Determine slot indices deterministically.
    slots: dict[str, int] = {}
    used_slots: set[int] = set()

    if configured:
        for speaker in roster_names:
            key = _normalize_speaker_name(speaker)
            matched = _match_character(speaker, configured)
            if matched is not None:
                idx = configured.index(matched)
                if idx not in used_slots:
                    slots[key] = idx
                    used_slots.add(idx)
    else:
        for speaker in roster_names:
            key = _normalize_speaker_name(speaker)
            matched = _match_character(speaker, defaults)
            if matched is not None:
                idx = defaults.index(matched)
                if idx not in used_slots:
                    slots[key] = idx
                    used_slots.add(idx)

    next_slot = 0
    for speaker in roster_names:
        key = _normalize_speaker_name(speaker)
        if key not in slots:
            while next_slot in used_slots:
                next_slot += 1
            slots[key] = next_slot
            used_slots.add(next_slot)

    provider = (voice_settings or {}).get('provider', 'offline')
    allowed_voices = valid_voices_for_provider(provider)

    resolved: list[dict] = []
    used_voices: set[str] = set()
    ordered_roster = sorted(roster_names, key=lambda name: slots[_normalize_speaker_name(name)])
    # Resolve project characters even when they do not speak in this script. Their
    # presence must not change another recurring character's voice or appearance.
    stable_cast = configured or (defaults if any(_match_character(name, defaults) for name in roster_names) else [])
    assignment_roster = [char['name'] for char in stable_cast]
    assignment_slots = {_normalize_speaker_name(char['name']): idx for idx, char in enumerate(stable_cast)}
    for speaker in ordered_roster:
        key = _normalize_speaker_name(speaker)
        if key not in assignment_slots:
            assignment_roster.append(speaker)
            assignment_slots[key] = slots[key]
    matched_by_key: dict[str, dict | None] = {}
    explicit_by_key: dict[str, str | None] = {}

    # Claim explicit character voices first so automatic slots never collide with them.
    for speaker in assignment_roster:
        key = _normalize_speaker_name(speaker)
        matched = _match_character(speaker, configured) if configured else _match_character(speaker, defaults)
        matched_by_key[key] = matched
        explicit_voice = matched.get('voice', '') if (matched and configured) else ''
        if explicit_voice:
            if allowed_voices and explicit_voice not in allowed_voices:
                raise factory_tts.SpeechError(f"Assigned voice for {speaker} is incompatible with {provider}.")
            voice = explicit_voice if provider != 'offline' else None
            explicit_by_key[key] = voice
            if voice:
                used_voices.add(voice)

    assigned_voices: dict[str, str | None] = {}
    for speaker in assignment_roster:
        key = _normalize_speaker_name(speaker)
        slot = assignment_slots[key]
        matched = matched_by_key[key]

        if key in explicit_by_key:
            voice = explicit_by_key[key]
        else:
            desired_pres = (
                matched.get('presentation')
                if (matched and matched.get('presentation') in {'woman', 'man'})
                else None
            )
            voice = _slot_voice(
                voice_settings,
                slot,
                story_profile,
                language,
                desired_presentation=desired_pres,
                used_voices=used_voices,
            )
            if voice:
                used_voices.add(voice)
        assigned_voices[key] = voice

    for speaker in ordered_roster:
        key = _normalize_speaker_name(speaker)
        slot = slots[key]
        matched = matched_by_key[key]
        voice = assigned_voices[key]

        inferred_presentation = voice_presentation(voice)
        if matched:
            pres = matched.get('presentation', 'auto')
            if pres == 'auto':
                pres = inferred_presentation
            # If the user swapped voices on default characters (no custom characters),
            # align presentation to the active voice so voice and portrait never clash.
            if not configured and voice:
                pres = inferred_presentation
            profile = {
                **matched,
                'name': speaker,
                'key': key,
                'slot': slot,
                'voice': voice,
                'presentation': pres,
            }
        else:
            pres = inferred_presentation
            profile = {
                'name': speaker,
                'key': key,
                'slot': slot,
                'role': '',
                'voice': voice,
                'presentation': pres,
                **_deterministic_appearance(speaker, slot, pres),
            }
        resolved.append(profile)

    resolved.sort(key=lambda item: item['slot'])
    return resolved


def resolve_scene(
    script: str,
    *,
    content_type: str = 'workplace_skits',
    style: str = '',
    story_profile: dict | None = None,
) -> str:
    """Resolve the scene environment without forcing office defaults on other projects."""
    preset = str((story_profile or {}).get('scene_preset') or 'auto').strip().lower()
    if preset != 'auto' and preset in SCENE_PRESETS:
        return preset

    match = re.search(r'^\s*\[Setting:\s*([^\]\n]{1,220})\]\s*$', script, re.I | re.M)
    setting = match.group(1).strip().casefold() if match else ''
    haystack = f"{setting} {style.casefold()}"

    keyword_map = (
        ('break_room', ('break room', 'breakroom', 'cafe', 'coffee', 'kitchen', 'cafeteria', 'restaurant', 'diner', 'bakery', 'tea')),
        ('hallway', ('hallway', 'corridor', 'lobby', 'elevator', 'reception', 'stairwell')),
        ('living_room', ('living room', 'home', 'house', 'apartment', 'flat', 'bedroom', 'family', 'couch', 'sofa', 'parlor', 'drawing room')),
        ('outdoor', ('outdoor', 'park', 'street', 'garden', 'balcony', 'market', 'sidewalk', 'train station', 'platform', 'beach', 'rooftop')),
        ('mystery', ('mystery', 'night', 'midnight', 'detective', 'attic', 'basement', 'library', 'study', 'fog', 'rain', 'alley', 'mansion')),
        ('studio', ('studio', 'podcast', 'classroom', 'stage', 'workshop', 'gym', 'clinic', 'lab')),
        ('office', ('office', 'desk', 'cubicle', 'conference', 'meeting room', 'workplace', 'hr', 'startup')),
    )
    for target, terms in keyword_map:
        if any(term in haystack for term in terms):
            return target

    if content_type == 'workplace_skits':
        return 'office'
    if content_type == 'mystery_stories':
        return 'mystery'
    return 'living_room'
