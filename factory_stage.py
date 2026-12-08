"""Cohesive 2x-supersampled multi-shot illustrated stage renderer (1080x1920 @ 24fps)."""
from collections import OrderedDict
from functools import lru_cache
import math
import os
from pathlib import Path
import re
import unicodedata

from PIL import Image, ImageDraw, ImageFilter, ImageFont

import factory_cast

SPEAKER_LINE_RE = factory_cast.SPEAKER_LINE_RE
REACTION_LINE_RE = factory_cast.REACTION_LINE_RE

OUT_W = 1080
OUT_H = 1920
VIEW_H = 1550       # Main scene extends behind the captions.
STAGE_W = OUT_W * 2  # 2160 (exact 2x supersampling)
STAGE_H = 2440      # Scene artwork uses fixed 2x coordinates.
FPS = 24

SAFE_TOP_CARD_Y0 = 72
SAFE_CAPTION_BOTTOM_Y = 1585  # Safely above Shorts/Reels bottom UI overlay


class ByteLRU:
    """Byte-bounded LRU cache so image intermediates never exhaust small-instance RAM."""

    def __init__(self, max_bytes: int, max_items: int = 64):
        self.max_bytes = max(1, int(max_bytes))
        self.max_items = max(1, int(max_items))
        self._items: OrderedDict[object, tuple[object, int]] = OrderedDict()
        self.total_bytes = 0

    def get(self, key):
        entry = self._items.get(key)
        if entry is None:
            return None
        self._items.move_to_end(key)
        return entry[0]

    def put(self, key, value, size_bytes: int) -> None:
        size_bytes = max(1, int(size_bytes))
        if key in self._items:
            _, old_size = self._items.pop(key)
            self.total_bytes -= old_size
        if size_bytes > self.max_bytes:
            return
        while self._items and (self.total_bytes + size_bytes > self.max_bytes or len(self._items) >= self.max_items):
            _, (_, evicted_size) = self._items.popitem(last=False)
            self.total_bytes -= evicted_size
        self._items[key] = (value, size_bytes)
        self.total_bytes += size_bytes

    def clear(self) -> None:
        self._items.clear()
        self.total_bytes = 0


def image_bytes(image: Image.Image) -> int:
    return image.width * image.height * len(image.getbands())

LOWER_BACKDROPS = {
    'office': '#5a636b',
    'break_room': '#5e564e',
    'hallway': '#596360',
    'living_room': '#5b534c',
    'outdoor': '#4c5c66',
    'mystery': '#151e2c',
    'studio': '#2f3640',
}


@lru_cache(maxsize=64)
def load_font(size: int, *, bold: bool = False, hindi: bool = False) -> ImageFont.FreeTypeFont:
    root = Path(__file__).with_name('fonts')
    if hindi:
        candidates = (
            root / 'NotoSansDevanagari.ttf',
            '/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf',
            '/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf',
            '/System/Library/Fonts/Supplemental/Devanagari Sangam MN.ttc',
        )
    elif bold:
        candidates = (
            root / 'Montserrat-ExtraBold.ttf',
            root / 'ArchivoBlack-Regular.ttf',
            '/System/Library/Fonts/Supplemental/Arial Bold.ttf',
            '/System/Library/Fonts/Helvetica.ttc',
            '/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf',
            '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
        )
    else:
        candidates = (
            root / 'Montserrat-ExtraBold.ttf',
            '/System/Library/Fonts/Helvetica.ttc',
            '/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf',
            '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
        )
    for path in candidates:
        try:
            return ImageFont.truetype(str(path), size)
        except OSError:
            pass
    return ImageFont.load_default()


def _has_devanagari(text: str) -> bool:
    return bool(re.search(r'[\u0900-\u097f]', text or ''))


def _rounded(draw: ImageDraw.ImageDraw, xy, radius: int, fill, outline=None, width: int = 1):
    draw.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)


def _draw_soft_shadow_box(
    canvas: Image.Image,
    xy: tuple[int, int, int, int],
    radius: int,
    fill,
    shadow_alpha: int = 44,
    blur: int = 16,
    dy: int = 6,
    outline=None,
    outline_width: int = 0,
):
    x0, y0, x1, y1 = xy
    pad = blur * 2 + 10
    shadow = Image.new('RGBA', (x1 - x0 + pad * 2, y1 - y0 + pad * 2), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle(
        (pad, pad + dy, pad + (x1 - x0), pad + (y1 - y0) + dy),
        radius=radius,
        fill=(15, 22, 32, shadow_alpha),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(blur))
    canvas.alpha_composite(shadow, (x0 - pad, y0 - pad))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(
        xy,
        radius=radius,
        fill=fill,
        outline=outline,
        width=outline_width,
    )


def draw_stage_backdrop(scene: str) -> Image.Image:
    """Paint a cohesive 2x-supersampled (2160x2440) scene backdrop."""
    W, H = STAGE_W, STAGE_H
    img = Image.new('RGBA', (W, H), '#ebe5d8')
    d = ImageDraw.Draw(img)
    desk_top = 2050

    if scene == 'mystery':
        d.rectangle((0, 0, W, H), fill='#162235')
        d.rectangle((0, desk_top, W, H), fill='#222b3d')
        glow = Image.new('RGBA', (W, H), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        gd.ellipse((1280, 900, 2060, 1780), fill=(235, 178, 96, 48))
        gd.ellipse((1440, 1060, 1920, 1580), fill=(245, 196, 112, 36))
        img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(70)))
        d = ImageDraw.Draw(img)
        # Window on left with moonlight beam.
        _rounded(d, (110, 620, 540, 1460), 16, '#596779', outline='#2c394b', width=6)
        d.rectangle((134, 644, 516, 1436), fill='#101c2d')
        d.ellipse((330, 710, 444, 824), fill='#ebdcb0')
        d.rectangle((320, 644, 336, 1436), fill='#596779')
        d.rectangle((134, 1020, 516, 1036), fill='#596779')
        beam = Image.new('RGBA', (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(beam).polygon([(134, 644), (516, 644), (980, desk_top), (220, desk_top)], fill=(180, 210, 245, 22))
        img = Image.alpha_composite(img, beam)
        d = ImageDraw.Draw(img)
        # Framed mystery clock in center.
        _rounded(d, (860, 650, 1300, 1030), 14, '#364458', outline='#1b2535', width=6)
        d.rectangle((886, 676, 1274, 1004), fill='#1f2c3f')
        d.ellipse((1000, 760, 1160, 920), fill='#e8dcc0', outline='#8e7856', width=6)
        d.line((1080, 840, 1080, 790), fill='#242c37', width=7)
        d.line((1080, 840, 1120, 855), fill='#242c37', width=6)
        # Tall bookshelf/doorway on right.
        _rounded(d, (1580, 620, 2030, desk_top), 14, '#313d4f', outline='#1b2432', width=6)
        d.rectangle((1614, 654, 1996, desk_top), fill='#212b3a')
        for sy in (940, 1240, 1540):
            d.rectangle((1614, sy, 1996, sy + 20), fill='#3b4759')
        # Desk at bottom.
        d.rectangle((0, desk_top, W, desk_top + 76), fill='#56463c')
        d.rectangle((0, desk_top + 76, W, H), fill='#382e28')
        return img

    if scene == 'break_room':
        d.rectangle((0, 0, W, H), fill='#efe6d8')
        d.rectangle((0, desk_top, W, H), fill='#c8b29b')
        for ty in range(1380, desk_top, 64):
            d.line((0, ty, W, ty), fill='#e2d6c4', width=3)
        _rounded(d, (80, 620, 470, 1360), 14, '#b8946e', outline='#7d5e42', width=6)
        d.rectangle((104, 644, 446, 1336), fill='#dcecf0')
        d.line((275, 644, 275, 1336), fill='#b8946e', width=10)
        d.line((104, 980, 446, 980), fill='#b8946e', width=10)
        # Chalkboard menu.
        _rounded(d, (640, 640, 1500, 1080), 16, '#8c6849', outline='#614630', width=6)
        d.rectangle((668, 668, 1472, 1052), fill='#2e3b42')
        for idx, (lx, lw, col) in enumerate((
            (720, 240, '#e8c57a'), (720, 320, '#c8d6d0'), (720, 270, '#c8d6d0'),
            (1130, 240, '#e89d7a'), (1130, 210, '#c8d6d0'),
        )):
            y = 740 + (idx % 3) * 84
            _rounded(d, (lx, y, lx + lw, y + 20), 8, col)
        # Shelves + jars.
        for sy in (810, 1020):
            _rounded(d, (1620, sy, 2050, sy + 24), 8, '#8c6849')
        _rounded(d, (1670, 680, 1770, 810), 14, '#7a9e91', outline='#3c4f48', width=5)
        _rounded(d, (1825, 700, 1925, 810), 14, '#d98a5f', outline='#573828', width=5)
        _rounded(d, (1710, 910, 1810, 1020), 14, '#e3be6c', outline='#5c4b27', width=5)
        # Counter.
        d.rectangle((0, desk_top, W, desk_top + 76), fill='#c99361')
        d.rectangle((0, desk_top + 76, W, desk_top + 94), fill='#9b6c43')
        d.rectangle((0, desk_top + 94, W, H), fill='#e8dfd1')
        for sy in (2210, 2295, 2380):
            d.line((0, sy, W, sy), fill='#d5cab9', width=4)
        _rounded(d, (75, 1830, 245, desk_top), 14, '#475763', outline='#232a30', width=6)
        _rounded(d, (108, 1875, 212, 1985), 8, '#ced9dc')
        d.polygon([(1920, 1945), (2050, 1945), (2032, desk_top), (1938, desk_top)], fill='#b8684b', outline='#42281e', width=5)
        for box in ((1885, 1765, 1970, 1950), (1950, 1720, 2030, 1950), (1995, 1785, 2075, 1950)):
            d.ellipse(box, fill='#5f8b67', outline='#2d4532', width=4)
        return img

    if scene == 'hallway':
        # Standing corridor — NO desk!
        d.rectangle((0, 0, W, H), fill='#e2e6df')
        d.rectangle((0, 2060, W, H), fill='#bfb6a8')
        d.rectangle((0, 2035, W, 2064), fill='#8e9c94')
        for dx0, dx1, knob_x in ((110, 580, 510), (1580, 2050, 1650)):
            _rounded(d, (dx0, 620, dx1, 2035), 14, '#7d928c', outline='#4d5d58', width=6)
            _rounded(d, (dx0 + 28, 652, dx1 - 28, 2010), 8, '#c6d8d2')
            d.ellipse((knob_x - 16, 1340, knob_x + 16, 1372), fill='#e8d29a', outline='#5b4f34', width=4)
        _rounded(d, (800, 640, 1360, 1020), 14, '#8c6e54', outline='#5e4937', width=6)
        d.rectangle((828, 668, 1332, 992), fill='#f7f3ea')
        d.ellipse((915, 735, 1095, 915), fill='#d97a54')
        d.polygon([(1055, 945), (1185, 730), (1295, 945)], fill='#46748c')
        d.polygon([(1940, 1930), (2060, 1930), (2044, 2038), (1956, 2038)], fill='#b0694f', outline='#3f261d', width=5)
        for box in ((1908, 1750, 1990, 1935), (1968, 1715, 2042, 1935), (2010, 1775, 2085, 1935)):
            d.ellipse(box, fill='#5d8764', outline='#2e4431', width=4)
        return img

    if scene == 'living_room':
        d.rectangle((0, 0, W, H), fill='#f2e9dc')
        d.rectangle((0, 2060, W, H), fill='#cbb79f')
        d.rectangle((0, 2036, W, 2066), fill='#9b836c')
        _rounded(d, (100, 620, 540, 1360), 14, '#8d6b4e', outline='#5a422f', width=6)
        d.rectangle((124, 644, 516, 1336), fill='#d5e8ef')
        d.line((320, 644, 320, 1336), fill='#8d6b4e', width=10)
        d.line((124, 985, 516, 985), fill='#8d6b4e', width=10)
        _rounded(d, (80, 610, 175, 1410), 18, '#c97b5d', outline='#5a3629', width=5)
        _rounded(d, (465, 610, 560, 1410), 18, '#c97b5d', outline='#5a3629', width=5)
        _rounded(d, (790, 640, 1370, 1030), 16, '#8d6b4e', outline='#5a422f', width=6)
        d.rectangle((818, 668, 1342, 1002), fill='#faf6ee')
        d.ellipse((1015, 730, 1155, 870), fill='#e8aa5b')
        d.polygon([(818, 1002), (1010, 835), (1200, 1002)], fill='#6e9678')
        d.polygon([(1040, 1002), (1220, 860), (1342, 1002)], fill='#4f755d')
        _rounded(d, (1590, 640, 2040, 2036), 14, '#8d6b4e', outline='#5a422f', width=6)
        d.rectangle((1620, 670, 2010, 2036), fill='#6b503b')
        for sy in (940, 1260, 1580):
            d.rectangle((1620, sy, 2010, sy + 22), fill='#9b7657')
        for bx, by, bw, bcol in (
            (1655, 810, 44, '#d46a3e'), (1706, 790, 40, '#4f7a65'), (1754, 820, 48, '#e0b055'),
            (1665, 1120, 46, '#3a6680'), (1720, 1138, 40, '#b85c6b'), (1860, 1120, 50, '#d46a3e'),
        ):
            shelf_bottom = 940 if by < 940 else 1260
            _rounded(d, (bx, by, bx + bw, shelf_bottom), 6, bcol, outline='#2f241c', width=4)
        # Cozy sofa back behind standing/sitting area.
        _rounded(d, (290, 1620, 1480, 2040), 46, '#6c8580', outline='#384744', width=6)
        _rounded(d, (250, 1740, 360, 2040), 30, '#5a706b', outline='#384744', width=6)
        _rounded(d, (1410, 1740, 1520, 2040), 30, '#5a706b', outline='#384744', width=6)
        return img

    if scene == 'outdoor':
        for y in range(0, 2060, 12):
            ratio = y / 2060
            r = int(166 + ratio * 62)
            g = int(208 + ratio * 34)
            b = int(232 + ratio * 14)
            d.rectangle((0, y, W, y + 12), fill=(r, g, b))
        for cx, cy, cw in ((300, 660, 280), (1440, 610, 310)):
            d.ellipse((cx, cy, cx + cw, cy + 108), fill='#ffffff')
            d.ellipse((cx + 50, cy - 40, cx + cw - 40, cy + 86), fill='#ffffff')
        d.ellipse((-200, 1580, 1200, 2240), fill='#89b08a')
        d.ellipse((860, 1540, 2360, 2240), fill='#7ba37e')
        for tx in (200, 1940):
            d.rectangle((tx - 26, 1340, tx + 26, 2040), fill='#7b5a44')
            d.ellipse((tx - 160, 960, tx + 160, 1390), fill='#5b8c61', outline='#37573b', width=5)
            d.ellipse((tx - 115, 850, tx + 115, 1160), fill='#6ea072', outline='#37573b', width=5)
        d.rectangle((0, 2040, W, H), fill='#c8c2b6')
        d.rectangle((0, 2028, W, 2046), fill='#9d9689')
        _rounded(d, (640, 1680, 1520, 1825), 16, '#9c6e4b', outline='#4d3523', width=5)
        d.rectangle((640, 1845, 1520, 1890), fill='#8a5f3f', outline='#4d3523', width=5)
        return img

    if scene == 'studio':
        d.rectangle((0, 0, W, H), fill='#2c333d')
        d.rectangle((0, desk_top, W, H), fill='#3e4754')
        _rounded(d, (500, 610, 1660, 1620), 22, '#3a424e', outline='#20262e', width=6)
        for sx in range(545, 1630, 58):
            d.rectangle((sx, 640, sx + 26, 1590), fill='#515a66')
        _rounded(d, (570, 660, 1590, 680), 8, '#e8a85a')
        d.rectangle((0, desk_top, W, desk_top + 70), fill='#4d5764')
        d.rectangle((0, desk_top + 70, W, H), fill='#252b33')
        return img

    # Default 'office': cohesive room matching the reference style!
    d.rectangle((0, 0, W, H), fill='#ede7da')
    d.rectangle((0, desk_top, W, H), fill='#cbb8a3')
    # Window on left with subtle sunlight beam.
    _rounded(d, (40, 740, 470, 1460), 14, '#aa8663', outline='#7d5e42', width=5)
    d.rectangle((64, 764, 446, 1436), fill='#deecf0')
    d.rectangle((248, 764, 264, 1436), fill='#aa8663')
    d.rectangle((64, 1096, 446, 1112), fill='#aa8663')
    beam = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(beam).polygon([(64, 764), (446, 764), (920, desk_top), (220, desk_top)], fill=(255, 250, 232, 48))
    img = Image.alpha_composite(img, beam)
    d = ImageDraw.Draw(img)

    # Framed bar chart in center.
    _rounded(d, (710, 755, 1410, 1135), 16, '#96714f', outline='#6a4e35', width=5)
    d.rectangle((738, 783, 1382, 1107), fill='#fbf8f1')
    bars = (
        (798, 945, 78, '#d97236'),
        (910, 900, 78, '#b84b39'),
        (1022, 855, 78, '#366f8c'),
        (1134, 812, 78, '#264963'),
        (1246, 875, 78, '#d89b44'),
    )
    for bx, by, bw, bcol in bars:
        _rounded(d, (bx, by, bx + bw, 1078), 8, bcol)

    # Corkboard with colorful sticky notes on right.
    _rounded(d, (1570, 770, 2115, 1210), 16, '#96714f', outline='#6a4e35', width=5)
    d.rectangle((1598, 798, 2087, 1182), fill='#d3b38d')
    _rounded(d, (1645, 830, 1795, 958), 6, '#f6e18b')
    _rounded(d, (1835, 840, 1990, 962), 6, '#f4bed0')
    _rounded(d, (2018, 832, 2078, 955), 6, '#a9cff4')
    _rounded(d, (1675, 992, 1850, 1122), 6, '#f9f8f4')
    d.line((1704, 1034, 1818, 1034), fill='#9aa2ab', width=7)
    d.line((1704, 1068, 1794, 1068), fill='#9aa2ab', width=7)
    _rounded(d, (1882, 998, 2074, 1124), 6, '#a8e3bd')

    # Continuous wooden office desk with horizontal-slatted front.
    d.rectangle((0, desk_top, W, desk_top + 72), fill='#c89362')
    d.rectangle((0, desk_top + 72, W, desk_top + 90), fill='#9c6d44')
    d.rectangle((0, desk_top + 90, W, H), fill='#eae2d2')
    for sy in (2210, 2285, 2360):
        d.line((0, sy, W, sy), fill='#d6ccb9', width=4)

    # Potted plant on far right edge of desk.
    d.polygon([(1925, 1945), (2055, 1945), (2036, desk_top), (1944, desk_top)], fill='#b8684b', outline='#3f261d', width=5)
    for box in ((1890, 1755, 1972, 1950), (1955, 1705, 2032, 1950), (1998, 1775, 2078, 1950)):
        d.ellipse(box, fill='#5d8764', outline='#2e4431', width=4)
    return img


def draw_character_sprite(
    profile: dict,
    *,
    active: bool = False,
    mouth_shape: int = 0,
    gesture: int = 0,
    blink: bool = False,
    emotion: str = 'neutral',
    seated: bool = True,
) -> Image.Image:
    """Draw a 2x-supersampled transparent RGBA sprite (520x780) for one character."""
    W, H = 520, 780
    cx = W // 2
    img = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    outline = '#23262d'
    skin = factory_cast.SKIN_TONES.get(profile.get('skin_tone', 'warm'), '#e0a984')
    hair = factory_cast.HAIR_COLORS.get(profile.get('hair_color', 'black'), '#1f232a')
    shirt = factory_cast.OUTFIT_COLORS.get(profile.get('outfit_color', 'teal'), '#2d6d8c')
    presentation = profile.get('presentation', 'person')
    hair_style = profile.get('hair_style') or ('long_wavy' if presentation == 'woman' else 'short_part')
    outfit_style = profile.get('outfit_style', 'polo')
    accessory = profile.get('accessory', 'none')

    # Head, neck, ears, and expressive face (cartoon proportions matching reference clarity).
    pose = int(gesture) % 4
    bob = -4 if (active and pose % 2 == 1) else 0
    hy = 236 + bob  # Head center Y
    ty = 368 + bob  # Torso top Y

    # Optional chair back behind seated characters.
    if seated:
        chair_col = '#dfe1dc' if presentation == 'woman' else '#9da5ae'
        _rounded(d, (cx - 122, hy + 48, cx + 122, 690), 42, chair_col, outline='#6c747e', width=4)

    # Standing legs when not behind a desk/counter.
    if not seated:
        _rounded(d, (cx - 72, 575 + bob, cx - 12, 748), 20, '#364350', outline=outline, width=4)
        _rounded(d, (cx + 12, 575 + bob, cx + 72, 748), 20, '#364350', outline=outline, width=4)
        _rounded(d, (cx - 84, 725, cx - 8, 762), 12, '#232830')
        _rounded(d, (cx + 8, 725, cx + 84, 762), 12, '#232830')

    # Back hair layer for longer styles (frames head & shoulders cleanly).
    if hair_style == 'long_wavy':
        _rounded(d, (cx - 126, hy - 118, cx + 126, hy + 205), 110, hair, outline=outline, width=5)
    elif hair_style == 'bob':
        _rounded(d, (cx - 118, hy - 114, cx + 118, hy + 130), 92, hair, outline=outline, width=5)
    elif hair_style == 'ponytail':
        _rounded(d, (cx + 50, hy - 34, cx + 134, hy + 150), 40, hair, outline=outline, width=5)
    elif hair_style == 'bun':
        d.ellipse((cx - 48, hy - 164, cx + 48, hy - 80), fill=hair, outline=outline, width=5)

    # Torso & outfit details (slightly broader shoulders for natural seated/standing silhouette).
    torso_bottom = 685 if seated else 598 + bob
    _rounded(d, (cx - 108, ty, cx + 108, torso_bottom), 54, shirt, outline=outline, width=5)

    if outfit_style == 'polo':
        d.polygon([(cx - 34, ty + 2), (cx, ty + 36), (cx - 26, ty + 52), (cx - 50, ty + 16)], fill='#f9f7f2', outline=outline, width=3)
        d.polygon([(cx + 34, ty + 2), (cx, ty + 36), (cx + 26, ty + 52), (cx + 50, ty + 16)], fill='#f9f7f2', outline=outline, width=3)
        for by in (ty + 58, ty + 88):
            d.ellipse((cx - 4, by, cx + 4, by + 8), fill='#f9f7f2')
    elif outfit_style == 'blazer':
        d.polygon([(cx - 38, ty + 4), (cx, ty + 108), (cx + 38, ty + 4)], fill='#f5f2eb', outline=outline, width=3)
        d.line((cx - 38, ty + 4, cx, ty + 108), fill=outline, width=4)
        d.line((cx + 38, ty + 4, cx, ty + 108), fill=outline, width=4)
    elif outfit_style == 'kurta':
        d.line((cx, ty + 12, cx, ty + 112), fill='#f3e3c3', width=5)
        _rounded(d, (cx - 24, ty + 2, cx + 24, ty + 24), 8, '#f3e3c3', outline=outline, width=3)
    elif outfit_style == 'hoodie':
        _rounded(d, (cx - 44, ty - 4, cx + 44, ty + 32), 16, shirt, outline=outline, width=4)
        d.line((cx - 16, ty + 28, cx - 16, ty + 78), fill='#f2efe9', width=4)
        d.line((cx + 16, ty + 28, cx + 16, ty + 78), fill='#f2efe9', width=4)

    if accessory == 'badge':
        _rounded(d, (cx + 32, ty + 58, cx + 68, ty + 82), 5, '#f2e4bd', outline=outline, width=3)

    # Smooth curved arms hugging the torso and resting naturally near desk/lap.
    arm_left = (
        (cx - 102, ty + 245),
        (cx - 126, ty + 185),
        (cx - 142, ty + 140),
        (cx - 112, ty + 210),
    )[pose if active else 0]
    arm_right = (
        (cx + 102, ty + 245),
        (cx + 116, ty + 205),
        (cx + 140, ty + 140),
        (cx + 134, ty + 172),
    )[pose if active else 0]
    for sx, sy, ex, ey in ((cx - 86, ty + 40, *arm_left), (cx + 86, ty + 40, *arm_right)):
        mx = (sx + ex) // 2 + (-22 if ex < cx else 22)
        my = (sy + ey) // 2 - 12
        d.line([(sx, sy), (mx, my), (ex, ey)], fill=outline, width=22, joint='curve')
        d.line([(sx, sy), (mx, my), (ex, ey)], fill=shirt, width=12, joint='curve')
        d.ellipse((ex - 14, ey - 14, ex + 14, ey + 14), fill=skin, outline=outline, width=4)

    # Neck + ears + larger expressive cartoon head.
    _rounded(d, (cx - 18, hy + 82, cx + 18, ty + 16), 8, skin, outline=outline, width=4)
    d.ellipse((cx - 124, hy - 14, cx - 90, hy + 30), fill=skin, outline=outline, width=4)
    d.ellipse((cx + 90, hy - 14, cx + 124, hy + 30), fill=skin, outline=outline, width=4)
    d.ellipse((cx - 110, hy - 108, cx + 110, hy + 106), fill=skin, outline=outline, width=5)

    # Hair cap.
    if hair_style in {'short_part', 'fade'}:
        d.pieslice((cx - 112, hy - 114, cx + 112, hy + 20), 185, 355, fill=hair, outline=outline, width=5)
        d.polygon([
            (cx - 106, hy - 42), (cx - 76, hy - 72), (cx - 12, hy - 80),
            (cx + 54, hy - 64), (cx + 106, hy - 38), (cx + 94, hy - 20),
            (cx + 30, hy - 50), (cx - 34, hy - 46), (cx - 92, hy - 22),
        ], fill=hair)
        if hair_style == 'short_part':
            d.arc((cx - 108, hy - 52, cx - 64, hy - 10), 175, 255, fill='#92979d', width=5)
            d.arc((cx + 64, hy - 52, cx + 108, hy - 10), 285, 5, fill='#92979d', width=5)
    elif hair_style == 'curly':
        for ox, oy, r in ((-72, -76, 42), (-24, -94, 44), (26, -94, 44), (72, -74, 42), (-94, -36, 36), (94, -36, 36)):
            d.ellipse((cx + ox - r, hy + oy - r, cx + ox + r, hy + oy + r), fill=hair, outline=outline, width=4)
    else:
        d.pieslice((cx - 114, hy - 116, cx + 114, hy + 26), 182, 358, fill=hair, outline=outline, width=5)
        for ox, oy, r in ((-68, -56, 30), (-22, -66, 32), (22, -66, 32), (68, -56, 30)):
            d.ellipse((cx + ox - r, hy + oy - r, cx + ox + r, hy + oy + r), fill=hair)
        d.arc((cx - 80, hy - 98, cx + 64, hy - 38), 200, 315, fill='#4a4e57', width=4)

    # Eyebrows.
    brow_y = hy - 32
    if emotion in {'angry', 'frustrated'}:
        d.line((cx - 54, brow_y - 10, cx - 20, brow_y + 7), fill=outline, width=6)
        d.line((cx + 20, brow_y + 7, cx + 54, brow_y - 10), fill=outline, width=6)
    elif emotion in {'worried', 'sad', 'nervous', 'awkward'}:
        d.line((cx - 54, brow_y + 7, cx - 20, brow_y - 7), fill=outline, width=6)
        d.line((cx + 20, brow_y - 7, cx + 54, brow_y + 7), fill=outline, width=6)
    elif emotion == 'skeptical':
        d.arc((cx - 56, brow_y - 18, cx - 18, brow_y + 4), 195, 345, fill=outline, width=6)
        d.line((cx + 20, brow_y + 2, cx + 54, brow_y - 1), fill=outline, width=6)
    elif emotion in {'surprised', 'excited'}:
        d.arc((cx - 56, brow_y - 18, cx - 18, brow_y + 4), 195, 345, fill=outline, width=6)
        d.arc((cx + 18, brow_y - 18, cx + 56, brow_y + 4), 195, 345, fill=outline, width=6)
    else:
        d.arc((cx - 54, brow_y - 9, cx - 18, brow_y + 9), 195, 345, fill=outline, width=5)
        d.arc((cx + 18, brow_y - 9, cx + 54, brow_y + 9), 195, 345, fill=outline, width=5)

    # Eyes.
    eye_y = hy - 5
    for ex in (-36, 36):
        if blink:
            d.arc((cx + ex - 14, eye_y - 6, cx + ex + 14, eye_y + 10), 15, 165, fill=outline, width=5)
            continue
        eh = 17 if emotion in {'surprised', 'excited', 'nervous'} else 10 if emotion in {'angry', 'frustrated', 'tired', 'skeptical'} else 14
        d.ellipse((cx + ex - 13, eye_y - eh, cx + ex + 13, eye_y + eh), fill='#ffffff', outline=outline, width=3)
        pr = 8 if emotion != 'surprised' else 6
        d.ellipse((cx + ex - pr, eye_y - pr + 1, cx + ex + pr, eye_y + pr + 1), fill='#1c2026')
        d.ellipse((cx + ex - 4, eye_y - 5, cx + ex + 1, eye_y), fill='#ffffff')
        if presentation == 'woman':
            lash_x = cx + ex - 15 if ex < 0 else cx + ex + 15
            d.line((cx + ex - (10 if ex < 0 else -10), eye_y - eh + 2, lash_x, eye_y - eh - 5), fill=outline, width=4)

    if emotion in {'tired', 'awkward'}:
        d.arc((cx - 52, eye_y + 14, cx - 20, eye_y + 27), 10, 165, fill='#9a7567', width=3)
        d.arc((cx + 20, eye_y + 14, cx + 52, eye_y + 27), 10, 165, fill='#9a7567', width=3)

    if accessory == 'glasses':
        d.ellipse((cx - 60, eye_y - 22, cx - 12, eye_y + 22), outline='#2c3440', width=4)
        d.ellipse((cx + 12, eye_y - 22, cx + 60, eye_y + 22), outline='#2c3440', width=4)
        d.line((cx - 12, eye_y, cx + 12, eye_y), fill='#2c3440', width=4)
    elif accessory == 'headset':
        d.arc((cx - 106, hy - 108, cx + 106, hy + 22), 180, 360, fill='#2b323b', width=9)
        _rounded(d, (cx - 116, hy - 22, cx - 86, hy + 32), 10, '#2b323b')
        d.line((cx - 98, hy + 28, cx - 36, hy + 54), fill='#2b323b', width=5)

    d.arc((cx - 8, hy + 5, cx + 10, hy + 30), 290, 95, fill=outline, width=4)

    if emotion == 'nervous':
        d.polygon([(cx + 70, hy - 54), (cx + 61, hy - 32), (cx + 79, hy - 32)], fill='#8fd3ea', outline='#4b8ea8', width=2)
        d.ellipse((cx + 61, hy - 38, cx + 79, hy - 22), fill='#8fd3ea')

    my = hy + 50
    lip_col = '#c63636' if presentation == 'woman' else '#5e2124'
    inner_col = '#4f161a'
    if active and mouth_shape:
        if mouth_shape == 1:
            d.ellipse((cx - 20, my - 8, cx + 20, my + 8), fill=inner_col, outline=lip_col, width=4)
        elif mouth_shape == 3:
            d.ellipse((cx - 14, my - 14, cx + 14, my + 14), fill=inner_col, outline=lip_col, width=5)
        else:
            d.ellipse((cx - 25, my - 13, cx + 25, my + 16), fill=inner_col, outline=lip_col, width=5)
            d.line((cx - 15, my - 3, cx + 15, my - 3), fill='#ffffff', width=4)
    else:
        if emotion in {'angry', 'frustrated', 'worried', 'sad'}:
            d.arc((cx - 22, my, cx + 22, my + 24), 195, 345, fill=outline, width=5)
        elif emotion == 'surprised':
            d.ellipse((cx - 12, my - 11, cx + 12, my + 11), fill=inner_col, outline=outline, width=4)
        elif emotion in {'skeptical', 'deadpan', 'awkward', 'tired'}:
            d.line((cx - 18, my + 5, cx + 18, my + (1 if emotion == 'skeptical' else 5)), fill=lip_col if presentation == 'woman' else outline, width=5)
        else:
            d.arc((cx - 22, my - 13, cx + 22, my + 15), 15, 165, fill=lip_col if presentation == 'woman' else outline, width=5)

    return img


def draw_prop(draw: ImageDraw.ImageDraw, prop: str, x: int, desk_y: int):
    """Draw a cohesive desk prop anchored near the character's desk slot (2x coords)."""
    outline = '#23262d'
    if prop == 'laptop':
        draw.polygon(
            [(x - 132, desk_y - 186), (x + 98, desk_y - 202), (x + 116, desk_y - 4), (x - 108, desk_y - 4)],
            fill='#3d4e73',
            outline=outline,
            width=5,
        )
        draw.ellipse((x - 18, desk_y - 116, x + 14, desk_y - 84), fill='#5a6c94')
        draw.rectangle((x - 116, desk_y - 16, x + 138, desk_y), fill='#2c3954', outline=outline, width=4)
    elif prop == 'mug':
        _rounded(draw, (x + 128, desk_y - 76, x + 196, desk_y), 12, '#cf5e46', outline=outline, width=5)
        d_arc = (x + 182, desk_y - 60, x + 220, desk_y - 18)
        draw.arc(d_arc, 270, 90, fill=outline, width=5)
    elif prop == 'coffee_cup':
        _rounded(draw, (x + 114, desk_y - 86, x + 186, desk_y), 10, '#faf8f3', outline=outline, width=5)
        draw.rectangle((x + 116, desk_y - 58, x + 184, desk_y - 26), fill='#d97d3e')
        _rounded(draw, (x + 106, desk_y - 98, x + 194, desk_y - 82), 6, '#e2dfd7', outline=outline, width=4)
    elif prop == 'clipboard':
        _rounded(draw, (x - 168, desk_y - 40, x - 70, desk_y), 8, '#c89b6e', outline=outline, width=4)
        _rounded(draw, (x - 136, desk_y - 48, x - 100, desk_y - 34), 4, '#8b949e', outline=outline, width=3)
    elif prop == 'phone':
        _rounded(draw, (x + 120, desk_y - 22, x + 182, desk_y), 6, '#26303d', outline=outline, width=4)


def slot_anchors(cast_count: int, scene: str) -> list[int]:
    """Return balanced 2x-stage X positions so characters never overlap or duplicate."""
    if cast_count <= 1:
        return [STAGE_W // 2]
    if cast_count == 2:
        return [600, 1560]
    if cast_count == 3:
        return [460, 1080, 1700]
    return [360, 840, 1320, 1800]


def scene_uses_desk(scene: str) -> bool:
    return scene in {'office', 'break_room', 'mystery', 'studio'}


def build_shot_plan(lines: list[tuple[str, str]], emotions: list[str], raw_script: str) -> list[dict]:
    """Create a shot plan with establishing wide, speaker closeups, and reaction beats."""
    reaction_after = {}
    dialogue_idx = -1
    for raw in raw_script.splitlines():
        react = REACTION_LINE_RE.match(raw)
        if react and dialogue_idx >= 0:
            reaction_after[dialogue_idx] = (react.group(1).strip(), (react.group(2) or 'surprised').lower())
            continue
        match = SPEAKER_LINE_RE.match(raw)
        if match and match.group(1).lower() not in {'title', 'scene', 'setting', 'narration', 'hook', 'description'}:
            spoken = re.sub(r'\[[^\]]*\]|\([^)]*\)', '', match.group(2)).strip().strip('"')
            if spoken:
                dialogue_idx += 1

    plan = []
    last_idx = len(lines) - 1
    for idx, (speaker, _) in enumerate(lines):
        emotion = emotions[idx] if idx < len(emotions) else 'neutral'
        if idx == 0:
            shot = 'wide'
        elif idx == last_idx and len(lines) >= 4:
            shot = 'speaker'
        elif idx % 4 == 3:
            shot = 'wide'
        else:
            shot = 'speaker'

        react_target = reaction_after.get(idx)
        add_end_reaction = (idx == last_idx and len(lines) >= 2)
        if not react_target and idx < last_idx and emotion in {'angry', 'surprised', 'smug'} and idx % 2 == 1:
            next_speaker = lines[idx + 1][0]
            if factory_cast._normalize_speaker_name(next_speaker) != factory_cast._normalize_speaker_name(speaker):
                react_target = (next_speaker, 'surprised' if emotion in {'angry', 'smug'} else 'awkward')
        plan.append({
            'shot': shot,
            'reaction': react_target,
            'end_wide_reaction': add_end_reaction,
        })
    return plan


def listener_emotion(speaker_emotion: str, is_ending: bool, is_speaker_last: bool) -> str:
    if is_ending:
        if is_speaker_last:
            return speaker_emotion if speaker_emotion != 'neutral' else 'smug'
        return 'worried'
    if speaker_emotion in {'angry', 'frustrated'}:
        return 'skeptical'
    if speaker_emotion == 'smug':
        return 'frustrated'
    if speaker_emotion == 'deadpan':
        return 'awkward'
    if speaker_emotion == 'excited':
        return 'happy'
    return 'deadpan'


_DEVANAGARI_VIRAMA = '\u094d'


def _is_indic_consonant(ch: str) -> bool:
    code = ord(ch)
    return (0x0915 <= code <= 0x0939) or (0x0958 <= code <= 0x095F)


def _grapheme_clusters(word: str) -> list[str]:
    """Split text into grapheme clusters, keeping Indic virama conjuncts and ZWJ sequences intact."""
    clusters: list[str] = []
    i = 0
    n = len(word)
    while i < n:
        cluster = word[i]
        i += 1
        while i < n:
            ch = word[i]
            if unicodedata.category(ch).startswith('M') or ch in ('\u200d', '\u200c'):
                prev = word[i - 1]
                cluster += ch
                i += 1
                # UAX #29 GB9c / ZWJ conjunct linking: Virama or ZWJ links the next consonant into one cluster.
                if (ch in (_DEVANAGARI_VIRAMA, '\u200d') or (ch == '\u200c' and prev == _DEVANAGARI_VIRAMA)) and i < n and _is_indic_consonant(word[i]):
                    cluster += word[i]
                    i += 1
                continue
            break
        clusters.append(cluster)
    return clusters


def _split_long_word(word: str, draw: ImageDraw.ImageDraw, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    parts: list[str] = []
    cur = ''
    for cluster in _grapheme_clusters(word):
        cand = cur + cluster
        if cur and draw.textlength(cand, font=font) > max_width:
            parts.append(cur)
            cur = cluster
        else:
            cur = cand
    if cur:
        parts.append(cur)
    return parts or [word]


def _wrap_text_to_width(
    text: str,
    draw: ImageDraw.ImageDraw,
    font: ImageFont.FreeTypeFont,
    max_width: int,
) -> list[str]:
    """Wrap text strictly within max_width, breaking oversized words by grapheme cluster."""
    lines: list[str] = []
    cur = ''
    for word in text.split():
        cand = f'{cur} {word}'.strip()
        if draw.textlength(cand, font=font) <= max_width:
            cur = cand
            continue
        if cur:
            lines.append(cur)
            cur = ''
        if draw.textlength(word, font=font) <= max_width:
            cur = word
        else:
            chunks = _split_long_word(word, draw, font, max_width)
            lines.extend(chunks[:-1])
            cur = chunks[-1]
    if cur:
        lines.append(cur)
    return lines or ['']


def _truncate_line_to_width(line: str, draw: ImageDraw.ImageDraw, font: ImageFont.FreeTypeFont, max_width: int) -> str:
    if draw.textlength(line + '…', font=font) <= max_width:
        return line.rstrip() + '…'
    clusters = _grapheme_clusters(line)
    while clusters and draw.textlength(''.join(clusters).rstrip() + '…', font=font) > max_width:
        clusters.pop()
    return (''.join(clusters).rstrip() + '…') if clusters else '…'


def render_title_overlay(title: str, hindi: bool = False) -> Image.Image:
    """Create the clean rounded top title card within Shorts & Reels safe areas."""
    overlay = Image.new('RGBA', (OUT_W, 300), (0, 0, 0, 0))
    font = load_font(38, bold=True, hindi=hindi)
    measure = ImageDraw.Draw(overlay)
    max_text_w = 840

    lines = _wrap_text_to_width(title, measure, font, max_text_w)
    if len(lines) > 2:
        lines = [lines[0], _truncate_line_to_width(lines[1], measure, font, max_text_w)]
    if not lines or lines == ['']:
        lines = ['Short Story']

    line_h = 48
    card_h = 42 + len(lines) * line_h
    y0 = SAFE_TOP_CARD_Y0
    y1 = y0 + card_h
    _draw_soft_shadow_box(overlay, (68, y0, OUT_W - 68, y1), radius=24, fill=(255, 255, 255, 248), shadow_alpha=46, blur=18, dy=6)
    draw = ImageDraw.Draw(overlay)
    for i, line in enumerate(lines):
        w = draw.textlength(line, font=font)
        draw.text(((OUT_W - w) / 2, y0 + 20 + i * line_h), line, font=font, fill='#141920')
    return overlay


def render_caption_pill(text: str, *, scene: str, hindi: bool = False) -> tuple[Image.Image, int, int]:
    """Create a tightly cropped caption pill + (x, y) placement in the safe lower-third zone."""
    scratch = ImageDraw.Draw(Image.new('RGBA', (16, 16)))
    max_text_w = 780
    chosen_font = load_font(36, bold=True, hindi=hindi)
    lines = _wrap_text_to_width(text, scratch, chosen_font, max_text_w)
    font_size = 36
    if len(lines) > 3:
        for candidate_size in (30, 26):
            candidate_font = load_font(candidate_size, bold=True, hindi=hindi)
            candidate_lines = _wrap_text_to_width(text, scratch, candidate_font, max_text_w)
            chosen_font, font_size, lines = candidate_font, candidate_size, candidate_lines
            if len(lines) <= 3:
                break
    if len(lines) > 3:
        lines = [lines[0], lines[1], _truncate_line_to_width(lines[2], scratch, chosen_font, max_text_w)]

    line_h = int(font_size * 1.28)
    longest = max((scratch.textlength(line, font=chosen_font) for line in lines), default=120)
    pill_w = max(240, min(880, int(longest) + 64))
    pill_h = 30 + len(lines) * line_h

    blur = 16
    pad = blur * 2 + 12
    crop_w = pill_w + pad * 2
    crop_h = pill_h + pad * 2
    pill = Image.new('RGBA', (crop_w, crop_h), (0, 0, 0, 0))

    is_dark = scene == 'mystery'
    bg_fill = (16, 24, 38, 242) if is_dark else (255, 255, 255, 250)
    fg_fill = '#f8f5ee' if is_dark else '#141920'
    _draw_soft_shadow_box(pill, (pad, pad, pad + pill_w, pad + pill_h), radius=20, fill=bg_fill, shadow_alpha=60, blur=blur, dy=5)
    draw = ImageDraw.Draw(pill)
    for i, line in enumerate(lines):
        w = draw.textlength(line, font=chosen_font)
        draw.text((pad + (pill_w - w) / 2, pad + 14 + i * line_h), line, font=chosen_font, fill=fg_fill)

    dest_x = (OUT_W - crop_w) // 2
    dest_y = SAFE_CAPTION_BOTTOM_Y - pill_h - pad
    return pill, dest_x, dest_y


def detailed_mouth_timeline(wav_path: Path, text: str, fps: int = FPS, rhubarb_fn=None) -> tuple[list[int], list[int]]:
    """Return (mouth_shapes, activity_flags) at 24fps for smooth lip sync and captions."""
    import array
    import sys
    import wave

    with wave.open(str(wav_path), 'rb') as voice:
        rate = voice.getframerate()
        nframes = voice.getnframes()
        nch = voice.getnchannels()
        frame_total = max(1, math.ceil(nframes * fps / rate))
        samples = array.array('h')
        samples.frombytes(voice.readframes(nframes))
        if sys.byteorder != 'little':
            samples.byteswap()

    if nch > 1:
        samples = array.array('h', (sum(samples[i:i + nch]) // nch for i in range(0, len(samples) - nch + 1, nch)))

    energies = []
    zcrs = []
    for idx in range(frame_total):
        start = round(idx * rate / fps)
        end = round((idx + 1) * rate / fps)
        chunk = samples[start:end]
        if not chunk:
            energies.append(0.0)
            zcrs.append(0.0)
            continue
        avg_amp = sum(abs(s) for s in chunk) / len(chunk)
        crosses = sum(1 for a, b in zip(chunk, chunk[1:]) if (a >= 0) != (b >= 0))
        energies.append(avg_amp)
        zcrs.append(crosses / max(1, len(chunk)))

    activity = [1 if e >= 220 else 0 for e in energies]

    if rhubarb_fn is not None and not _has_devanagari(text):
        shapes = rhubarb_fn(wav_path, text, fps)
        if shapes and len(shapes) >= frame_total:
            return shapes[:frame_total], activity

    peak = max(energies) if energies else 1.0
    peak = max(peak, 800.0)
    shapes = []
    for e, z in zip(energies, zcrs):
        if e < 220:
            shapes.append(0)
        elif e < peak * 0.28 or z > 0.24:
            shapes.append(1)
        elif z < 0.085 and e > peak * 0.45:
            shapes.append(3)
        else:
            shapes.append(2)
    return shapes, activity


def write_music_bed(duration: float, scene: str, wav_path: Path, sample_rate: int = 24000):
    """Synthesize a clean, royalty-free procedural background bed locally."""
    import array
    import sys
    import wave

    total_samples = max(1, int(math.ceil(duration * sample_rate)))
    is_moody = scene == 'mystery'
    chords = (
        ((293.66, 349.23, 440.00, 523.25), (233.08, 293.66, 349.23, 440.00), (196.00, 233.08, 293.66, 349.25), (220.00, 261.63, 329.63, 392.00))
        if is_moody
        else ((261.63, 329.63, 392.00, 493.88), (220.00, 261.63, 329.63, 392.00), (174.61, 220.00, 261.63, 329.63), (196.00, 246.94, 293.66, 392.00))
    )
    beat_sec = 2.4 if is_moody else 1.6
    beat_samples = int(beat_sec * sample_rate)
    fade_samples = min(total_samples // 4, int(0.8 * sample_rate))

    buf = array.array('h')
    two_pi = 2.0 * math.pi
    for i in range(total_samples):
        chord_idx = (i // beat_samples) % len(chords)
        pos = (i % beat_samples) / beat_samples
        env = min(1.0, pos / 0.08) * (0.55 + 0.45 * math.exp(-pos * (1.8 if is_moody else 2.6)))
        if i < fade_samples:
            env *= i / max(1, fade_samples)
        elif i > total_samples - fade_samples:
            env *= (total_samples - i) / max(1, fade_samples)
        t = i / sample_rate
        val = 0.0
        for idx, freq in enumerate(chords[chord_idx]):
            weight = 0.30 if idx == 0 else 0.22
            val += weight * math.sin(two_pi * freq * t)
            if not is_moody and idx == 1:
                sub = (pos * 2.0) % 1.0
                pluck = math.exp(-sub * 7.5) * 0.16
                val += pluck * math.sin(two_pi * freq * 2.0 * t)
        sample = max(-32767, min(32767, int(val * env * 12000)))
        buf.append(sample)

    if sys.byteorder != 'little':
        buf.byteswap()
    with wave.open(str(wav_path), 'wb') as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(sample_rate)
        out.writeframes(buf.tobytes())


class StageRenderer:
    """High-speed 24fps cohesive stage composer with byte-bounded LRU caches."""

    def __init__(self, title: str, cast: list[dict], scene: str, *, captions_enabled: bool = True, hindi: bool = False):
        if len(cast) > 4:
            raise ValueError('StageRenderer supports up to 4 characters per scene.')
        self.title = title
        self.cast = cast
        self.scene = scene
        self.captions_enabled = captions_enabled
        self.hindi = hindi
        self.seated = scene_uses_desk(scene)
        self.backdrop = draw_stage_backdrop(scene)
        self.anchors = slot_anchors(len(cast), scene)
        self.title_overlay = render_title_overlay(title, hindi=hindi)
        self.lower_color = LOWER_BACKDROPS.get(scene, '#5a636b')
        low_mem = os.getenv('LOW_MEMORY_MODE', '').strip() in {'1', 'true', 'yes'}
        self._sprite_cache = ByteLRU(16 * 1024 * 1024 if low_mem else 32 * 1024 * 1024, max_items=24 if low_mem else 48)
        self._caption_cache = ByteLRU(4 * 1024 * 1024 if low_mem else 8 * 1024 * 1024, max_items=24 if low_mem else 48)
        self._frame_base = Image.new('RGBA', (OUT_W, OUT_H), self.lower_color)

    def _get_sprite(self, char: dict, *, active: bool, mouth: int, gesture: int, blink: bool, emotion: str) -> Image.Image:
        key = (char['key'], active, mouth, gesture, blink, emotion, self.seated)
        sprite = self._sprite_cache.get(key)
        if sprite is None:
            sprite = draw_character_sprite(
                char,
                active=active,
                mouth_shape=mouth,
                gesture=gesture,
                blink=blink,
                emotion=emotion,
                seated=self.seated,
            )
            self._sprite_cache.put(key, sprite, image_bytes(sprite))
        return sprite

    def _get_caption(self, text: str) -> tuple[Image.Image, int, int]:
        cached = self._caption_cache.get(text)
        if cached is None:
            pill, dest_x, dest_y = render_caption_pill(text, scene=self.scene, hindi=self.hindi)
            cached = (pill, dest_x, dest_y)
            self._caption_cache.put(text, cached, image_bytes(pill))
        return cached

    def close(self) -> None:
        self._sprite_cache.clear()
        self._caption_cache.clear()

    def compose_stage(
        self,
        *,
        active_key: str | None,
        speaker_emotion: str,
        mouth: int,
        gesture: int,
        blink: bool,
        is_ending: bool = False,
        override_emotions: dict[str, str] | None = None,
        focus_only: str | None = None,
    ) -> Image.Image:
        """Compose all characters onto the single cohesive 2x stage without duplication."""
        stage = self.backdrop.copy()
        char_top_y = 1380 if self.seated else 1310
        desk_y = 2054

        for idx, char in enumerate(self.cast):
            if focus_only is not None and char['key'] != focus_only:
                continue
            anchor_x = self.anchors[min(idx, len(self.anchors) - 1)]
            is_speaker = char['key'] == active_key
            if override_emotions and char['key'] in override_emotions:
                emo = override_emotions[char['key']]
            elif is_speaker:
                emo = speaker_emotion
            else:
                emo = listener_emotion(speaker_emotion, is_ending=is_ending, is_speaker_last=False)

            sprite = self._get_sprite(
                char,
                active=is_speaker,
                mouth=mouth if is_speaker else 0,
                gesture=gesture if is_speaker else 0,
                blink=blink if is_speaker else (gesture % 4 == 3 and idx % 2 == 0),
                emotion=emo,
            )
            stage.alpha_composite(sprite, (anchor_x - sprite.width // 2, char_top_y))

        if self.seated:
            desk_band = self.backdrop.crop((0, 2050, STAGE_W, STAGE_H))
            stage.alpha_composite(desk_band, (0, 2050))
            draw = ImageDraw.Draw(stage)
            for idx, char in enumerate(self.cast):
                if focus_only is not None and char['key'] != focus_only:
                    continue
                anchor_x = self.anchors[min(idx, len(self.anchors) - 1)]
                prop = char.get('prop', 'auto')
                if prop == 'auto':
                    prop = 'laptop' if idx == 0 else ('coffee_cup' if idx == 1 else 'clipboard')
                if prop != 'none':
                    draw_prop(draw, prop, anchor_x, desk_y)
        return stage

    def frame_from_stage(
        self,
        stage: Image.Image,
        *,
        shot: str,
        focus_x: int | None,
        zoom: float = 1.0,
        caption_text: str | None = None,
    ) -> bytes:
        """Crop & downsample the 2x cohesive stage into a 1080x1920 RGB24 frame."""
        wide = shot == 'wide' or focus_x is None
        effective_zoom = max(1.0, min(1.04, zoom)) if wide else max(1.38, min(1.48, zoom))
        crop_h = int(STAGE_H / effective_zoom)
        crop_w = int(crop_h * OUT_W / VIEW_H)
        # Four-person wide shots need the whole stage to avoid cropping the outer speakers.
        if wide and len(self.cast) >= 4:
            crop_w = STAGE_W
            crop_h = STAGE_H
        x_center = STAGE_W // 2 if wide else focus_x
        x0 = max(0, min(STAGE_W - crop_w, int(x_center - crop_w // 2)))
        y0 = STAGE_H - crop_h if wide else max(0, STAGE_H - crop_h - 150)
        cropped = stage.crop((x0, y0, x0 + crop_w, y0 + crop_h))
        height = min(VIEW_H, round(OUT_W * crop_h / crop_w))
        viewport = cropped.resize((OUT_W, height), Image.Resampling.BILINEAR)
        if height < VIEW_H:
            extended = Image.new('RGBA', (OUT_W, VIEW_H))
            extended.paste(viewport, (0, 0))
            extended.paste(viewport.crop((0, height - 1, OUT_W, height)).resize((OUT_W, VIEW_H - height)), (0, height))
            viewport = extended

        frame = self._frame_base.copy()
        # Extend the scene's lower edge across the remaining screen instead of
        # introducing a separate solid-colour panel behind the captions.
        frame.paste(viewport.crop((0, VIEW_H - 1, OUT_W, VIEW_H)).resize((OUT_W, OUT_H - VIEW_H)), (0, VIEW_H))
        frame.paste(viewport.convert('RGB'), (0, 0))
        frame.alpha_composite(self.title_overlay, (0, 0))
        if self.captions_enabled and caption_text:
            pill, dest_x, dest_y = self._get_caption(caption_text)
            frame.alpha_composite(pill, (dest_x, dest_y))
        return frame.convert('RGB').tobytes()
