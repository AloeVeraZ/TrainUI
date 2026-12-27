"""Portrait departure board. Each band is redrawn only when its inputs change."""

import os
import random
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw, ImageFont

INK = "#0b111b"
PAPER = "#f6f8fc"
SOFT = "#b6c6d9"
QUIET = "#92a7be"
MINT = "#61e9c4"
GOLD = "#ffbf6a"
LINE = "#2b3747"
FONT_DIR = Path(os.environ.get("TRAINUI_FONTS", "/usr/share/fonts/truetype/dejavu"))


@lru_cache(maxsize=64)
def font(size, bold=False):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    path = FONT_DIR / name
    if not path.exists() and Path("/System/Library/Fonts/Supplemental").exists():
        path = Path("/System/Library/Fonts/Supplemental") / (
            "Arial Bold.ttf" if bold else "Arial.ttf"
        )
    return ImageFont.truetype(
        str(path) if path.is_file() else name,
        size,
        layout_engine=ImageFont.Layout.BASIC,
    )


def fit(text, width, size, bold=False):
    face = font(size, bold)
    while face.getlength(text) > width and size > 8:
        size = min(size - 1, int(size * width / face.getlength(text)))
        face = font(max(size, 8), bold)
    return face


def label(draw, x, y, text, size, color=PAPER, bold=False, width=540, align="l"):
    face = fit(text, width, size, bold)
    # Center the actual ink, including descenders and degree symbols.
    left, top, right, bottom = face.getbbox(text)
    dx = {"l": left, "m": (right + left) / 2, "r": right}[align]
    draw.text((round(x - dx), round(y - (top + bottom) / 2)), text, font=face, fill=color)
    return right - left


def mix(a, b, f):
    return tuple(round(i + (j - i) * f) for i, j in zip(a, b))


# Sky, glow, far and near shore, light reflecting off the river.
PALETTES = {
    "day": ("#103d62", "#9bddf5", "#6398b9", "#305b7c", "#ffe5ab"),
    "dusk": ("#212952", "#ff996d", "#935c77", "#4a405e", "#ffdc9d"),
    "night": ("#0a1634", "#4263a0", "#294379", "#182a4c", "#ffd794"),
    "cloud": ("#243952", "#acc3ce", "#71889c", "#425b73", "#e2e4d6"),
    "fog": ("#34475e", "#d5dedf", "#a9bbc4", "#8294a4", "#e9f4ff"),
    "rain": ("#0a2339", "#6299a9", "#41687f", "#224359", "#ffc27f"),
    "snow": ("#273961", "#c4d9ec", "#8da8ca", "#526d96", "#ffce95"),
    "storm": ("#1e1842", "#a496d6", "#655f95", "#34355c", "#fbd3a0"),
}


TOWERS = (116, 484)
ROAD_Y = 168
TRAIN_Y = ROAD_Y + 3
TRAIN_WIDTH, TRAIN_HEIGHT = 91, 8
PATH_Y = TRAIN_Y + TRAIN_HEIGHT + 3
# The front of each steel column briefly hides vehicles crossing the towers.
COLUMNS = tuple(x + dx for x in TOWERS for dx in (-6, 5))
STEEL = "#152437"


@lru_cache(maxsize=2)
def suspension(daylight):
    """Supersample just the cable lines and latticework once per lighting state."""
    art = Image.new("RGBA", (1200, 216))
    pen = ImageDraw.Draw(art)
    rim = "#69859d" if daylight else "#496b8d"
    glow = "#dae3ea" if daylight else "#ffdc9c"

    def line(points, color, width=1):
        pen.line([(round(x * 2), round((y - 106) * 2)) for x, y in points], color, width)

    # The side spans continue past the edges of this view.
    left, right = TOWERS
    for start, end in ((left - 310, left), (left, right), (right, right + 310)):
        points = []
        for x in range(max(0, start), min(end, 600) + 1):
            t = (x - start) / (end - start)
            y = 118 + 4 * t * (1 - t) * (37 if start == left else 44)
            points.append((x, y))
            if (x - start) % 8 == 0:
                line([(x, y), (x, ROAD_Y)], STEEL)
                line([(x - 0.5, y - 1.5), (x + 0.5, y - 1.5)], glow, 2)
        line(points, STEEL, 3)
        line([(x, y + 2) for x, y in points], rim)

    for x in TOWERS:
        # Open steel bents, paired finials and tapered masonry footings.
        for y in (121, 132, 143, 154, 185, 194):
            line([(x - 5, y), (x + 5, y + 10), (x - 5, y + 10), (x + 5, y)], STEEL, 2)
            line([(x - 5, y + 1), (x + 5, y + 1)], rim)
        for a in (x - 5.5, x + 5.5):
            line([(a, 115), (a, 205)], INK, 6)
            line([(a - 1, 116), (a - 1, 204)], rim, 2)
            line([(a + 1, 116), (a + 1, 204)], STEEL, 2)
            line([(a - 2, 116), (a + 2, 116)], STEEL, 4)
            line([(a, 111), (a, 115)], STEEL, 3)
            line([(a - 0.5, 111), (a + 0.5, 111)], "#ff795e", 3)
        line([(x - 7, 119), (x + 7, 119)], INK, 7)
        line([(x - 7, 117), (x + 7, 117)], rim, 2)
        line([(x - 3, 119), (x + 3, 119)], glow)
        for y, w in ((204, 8), (207, 9), (210, 10)):
            line([(x - w, y), (x + w, y)], STEEL if y == 204 else INK, 6)
            line([(x - w, y - 1), (x + w, y - 1)], rim)
    return art.resize((600, 108), Image.Resampling.LANCZOS)


def draw_span(sky, phase, snow):
    d = ImageDraw.Draw(sky)
    light = "#ffe0a2" if phase != "day" else "#c7d9e5"
    # A glimpse of the far shore through the open space under the lower deck.
    rng = random.Random(347)
    for x in range(0, 600, 7):
        h = rng.randrange(2, 12)
        d.rectangle((x, 200 - h, x + 6, 200), rng.choice(("#18283e", "#223956", "#142137")))
        y = rng.randrange(201, 224)
        if rng.random() < 0.67:
            d.line((x, 198, x + 1, 198), light)
            d.line((x, y, x + 2, y), "#797064")
    structure = suspension(phase == "day")
    sky.paste(structure, (0, 106), structure)
    d.rectangle((0, ROAD_Y - 2, 599, PATH_Y + 1), STEEL)
    d.line((0, ROAD_Y - 2, 599, ROAD_Y - 2), "#617d98")
    d.line((0, ROAD_Y, 599, ROAD_Y), "#e6f4ff" if snow else "#8ba1b2")
    d.rectangle((0, TRAIN_Y, 599, TRAIN_Y + TRAIN_HEIGHT - 1), "#101923")
    d.line((0, PATH_Y, 599, PATH_Y), "#647f99")
    for x in range(0, 600, 12):
        d.line((x, TRAIN_Y, x + 6, TRAIN_Y + 7, x + 12, TRAIN_Y), "#304963")
        d.line((x, TRAIN_Y + 8, x + 3, TRAIN_Y + 8), "#698196")
        d.line((x, ROAD_Y + 1, x + 1, ROAD_Y + 1), light)
    for x in COLUMNS:
        d.rectangle((x, 157, x + 1, PATH_Y + 1), STEEL)
    for x in TOWERS:
        for y, w in ((214, 8), (217, 4), (222, 6), (226, 2)):
            d.line((x - w, y, x + w, y), STEEL)


@lru_cache(maxsize=2)
def skyline(kind, phase):
    """Draw the East River once per weather transition. No remote art or video."""
    mode = {"drizzle": "rain", "partly": phase}.get(kind, kind)
    if mode not in PALETTES:
        mode = phase
    top, horizon, far, near, light = map(ImageColor.getrgb, PALETTES[mode])
    black = ImageColor.getrgb(INK)
    if phase == "night" and mode != phase:
        horizon, far, near = (mix(c, black, 0.42) for c in (horizon, far, near))
        top = mix(top, (5, 13, 39), 0.48)
        horizon = mix(horizon, (71, 112, 182), 0.38)
        light = (255, 211, 142)
    sky = Image.new("RGB", (600, 260))
    d = ImageDraw.Draw(sky)
    rng = random.Random(72)
    for y in range(260):
        c = mix(top, horizon, (y / 195) ** 1.8) if y < 195 else mix(near, black, (y - 195) / 92)
        d.line((0, y, 600, y), c)
    if mode in ("day", "dusk", "night"):
        if phase == "night":
            for _ in range(54):
                d.point((rng.randrange(600), rng.randrange(106, 166)), "#c4d5fb")
        x, y = 352, 128 if phase == "dusk" else 114
        r = 20 if phase == "dusk" else 14
        d.ellipse((x - r, y - r, x + r, y + r), "#fff3cf")
        if phase == "night":
            d.ellipse((x - 8, y - r - 4, x + r + 6, y + 8), mix(top, horizon, 0.43))
    if mode == "storm":
        d.polygon(
            [(358, 92), (339, 134), (358, 130), (331, 183), (371, 119), (361, 123)],
            "#fcf4ff",
        )
        d.line([(356, 116), (335, 119), (318, 136)], "#dfd8fd", 2)
    if kind == "partly":
        for left, y, width in ((334, 136, 61), (312, 143, 95), (404, 126, 33)):
            d.rounded_rectangle((left, y, left + width, y + 9), 4, mix(horizon, light, 0.55))
    for _ in range(22):
        x, y = rng.randrange(-40, 610), rng.randrange(105, 180)
        d.line(
            (x, y, x + rng.randrange(18, 112), y),
            mix(top, horizon, (y / 195) ** 1.8 + 0.1),
            rng.randrange(1, 4),
        )

    # The stepped skyline and lit river are cached for each weather transition.
    for layer, color in enumerate((far, near)):
        x = -5
        while x < 600:
            w = rng.randrange(10, 30)
            y = rng.randrange(115 + layer * 10, 160)
            facade = mix(color, horizon, rng.random() * 0.19)
            d.rectangle((x, y, x + w, 199), facade)
            if rng.random() < 0.5:
                d.rectangle((x + 3, y - 5, x + w - 4, y), facade)
                d.line((x + 5, y - 10, x + 5, y), facade)
            d.line((x + w, y, x + w, 165), mix(facade, horizon, 0.42))
            for a in range(x + 3, x + w - 2, 5):
                for b in range(y + 3, 168, 5):
                    if rng.random() < (0.43 if phase == "night" else 0.18):
                        d.rectangle(
                            (a, b, a + 1, b + 1), mix(facade, light, rng.uniform(0.22, 0.85))
                        )
            x += w + rng.randrange(3)

    for x, y, w in ((181, 131, 15), (297, 98, 12), (250, 134, 17), (541, 137, 13)):
        for dy, radius in ((0, w), (11, w - 3), (18, w - 6)):
            d.rectangle((x - radius, y - dy, x + radius, 165), near)
            d.line((x - radius, y - dy, x + radius, y - dy), mix(horizon, light, 0.48))
        mast = max(y - 36, 108) if x != 297 else y - 36
        d.line((x, mast + 2, x, y - 18), near, 2)
        d.line((x, mast, x, y - 16), light)
        for a in range(x - w + 3, x + w, 4):
            for b in range(y + 3, 160, 4):
                d.line((a, b, a, b + 1), mix(near, light, rng.uniform(0.18, 0.95)))
    for x in range(0, 600, 13):
        glint = rng.choice((light, horizon, (167, 204, 247), (243, 143, 110)))
        for _ in range(14):
            y = rng.randint(202, 247)
            a = x + rng.randint(-5, 5)
            d.line(
                (a, y, a + rng.randint(1, 10), y),
                mix(sky.getpixel((a % 600, y)), glint, rng.uniform(0.05, 0.60) * (249 - y) / 49),
            )
    if mode == "fog":
        # Low cloud hides distant buildings before the foreground span.
        veil = Image.new("L", (1, 260))
        veil.putdata([round(210 * max(0, 1 - abs(y - 148) / 45)) for y in range(260)])
        sky.paste(horizon, (0, 0, 600, 260), veil.resize(sky.size))

    draw_span(sky, phase, mode == "snow")

    if mode in ("snow", "rain", "storm"):
        for _ in range(175 if kind != "drizzle" else 65):
            x, y = rng.randrange(600), rng.randrange(112, 240)
            c = mix(sky.getpixel((x, y)), (232, 246, 255), rng.uniform(0.25, 0.95))
            if mode == "snow":
                r = rng.choice((0, 1, 1, 2))
                d.ellipse((x - r, y - r, x + r + 1, y + r + 1), c)
            else:
                d.line((x, y, x - 3, y + rng.randrange(6, 15)), c)
    shade = Image.new("L", (1, 260))
    # Ease both the water and the last reflections into the station background.
    depth = [max(0, (y - 201) / 58) for y in range(260)]
    shade.putdata([round(255 * t * t * (3 - 2 * t)) for t in depth])
    sky.paste(INK, (0, 0, 600, 260), shade.resize(sky.size))
    return sky


# Keep the C source inside the existing four-file update transaction.
# Render one opaque sprite, then let Tk's C canvas move that same image.
_BRIDGE_C = r"""
typedef unsigned char byte;

int train(byte *rgb, int length) {
    if (length != 143 * 13 * 3) return 0;
    for (int y = 1; y <= 13; ++y) {
        for (int x = 0; x < 143; ++x) {
            byte *pixel = rgb + ((y - 1) * 143 + x) * 3;
            int col = x % 36;
            unsigned color = 0x101923;
            if (y == 13 && col > 1 && col < 33 && col != 6 && col != 28) color = 0x526477;
            if (y >= 2 && y <= 11 && col >= 1 && col <= 33) {
                color = y == 2 ? 0xf1f5f6 : (y < 9 ? 0xc7d2db : 0xed6935);
                if (y >= 3 && y <= 7 && col >= 3 && col <= 30 && (col - 3) % 6 < 4)
                    color = (y == 4 || y == 5) ? 0xffdc97 : 0x152637;
                if (x >= 141 && y >= 8 && y <= 10) color = 0xfff7c0;
                if (x <= 2 && y >= 8 && y <= 10) color = 0xff4430;
            }
            pixel[0] = color >> 16; pixel[1] = color >> 8;
            pixel[2] = color;
        }
    }
    return 1;
}
"""


def train_sprite():
    """Compile at low priority once per source and architecture, off the UI thread."""
    import ctypes
    import hashlib
    import platform
    import subprocess
    import tempfile

    source = _BRIDGE_C.encode()
    key = hashlib.sha256(source).hexdigest()[:20]
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "trainui"
    target = cache / f"bridge-{platform.machine()}-{key}.so"
    size = (143, 13)  # Native renderer resolution, reduced once for the distant span.
    try:
        if not target.is_file():
            cache.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=cache) as tmp:
                library = Path(tmp) / "bridge.so"
                subprocess.run(
                    [
                        "nice",
                        "-n",
                        "15",
                        "cc",
                        "-O1",
                        "-shared",
                        "-fPIC",
                        "-x",
                        "c",
                        "-",
                        "-o",
                        str(library),
                    ],
                    input=source,
                    check=True,
                    timeout=60,
                    capture_output=True,
                )
                library.replace(target)
        render = ctypes.CDLL(str(target)).train
        render.argtypes = (ctypes.c_void_p, ctypes.c_int)
        render.restype = ctypes.c_int
        pixels = ctypes.create_string_buffer(size[0] * size[1] * 3)
        if not render(pixels, len(pixels)):
            raise OSError("Train sprite dimensions changed")
        train = Image.frombytes("RGB", size, pixels.raw)
    except (OSError, subprocess.SubprocessError, AttributeError) as exc:
        # A minimal OS may lack a compiler. Keep motion and all feed data.
        print("Using portable train sprite:", type(exc).__name__)
        train = Image.new("RGB", size, INK)
        draw = ImageDraw.Draw(train)
        for x in range(0, 144, 36):
            draw.rounded_rectangle((x, 0, x + 34, 12), 2, "#d6dae1", INK)
            draw.rectangle((x + 1, 9, x + 33, 11), "#ed6935")
            for win in range(x + 3, x + 32, 6):
                draw.rectangle((win, 3, win + 3, 7), INK)
                draw.line((win, 4, win + 2, 4), "#ffdc97")
    return train.resize((TRAIN_WIDTH, TRAIN_HEIGHT), Image.Resampling.LANCZOS)


def header(now, weather, phase, kind):
    im = skyline(kind, phase).copy()
    d = ImageDraw.Draw(im)
    width = label(d, 26, 51, now.strftime("%I:%M").lstrip("0"), 65, bold=True, width=215)
    label(d, 36 + width, 67, now.strftime("%p"), 18, bold=True)
    label(d, 30, 92, now.strftime("%A, %B %d").replace(" 0", " "), 19, width=262)
    if weather:
        temp, text, wind, humidity, _ = weather
        label(d, 570, 33, f"{temp}°F", 34, bold=True, align="r")
        label(d, 570, 70, text, 20, bold=True, width=245, align="r")
        label(d, 570, 96, f"{wind} mph wind  ·  {humidity}% RH", 15, align="r")
    else:
        label(d, 570, 50, "Weather unavailable", 18, width=235, align="r")
    return im


def band(height):
    im = Image.new("RGB", (600, height), INK)
    return im, ImageDraw.Draw(im)


def station(name, subtitle, badge, color, foreground):
    im, d = band(124)
    scale = 3
    disc = Image.new("RGB", (78 * scale, 78 * scale), INK)
    ImageDraw.Draw(disc).ellipse((0, 0, 78 * scale - 1, 78 * scale - 1), color)
    im.paste(disc.resize((78, 78), Image.Resampling.LANCZOS), (30, 14))
    label(d, 69, 53, badge, 49, foreground, True, 65, "m")
    label(d, 127, 35, name, 43, bold=True, width=445)
    label(d, 129, 80, subtitle, 20, SOFT, width=441)
    d.rectangle((30, 119, 569, 122), PAPER)
    return im


# Each tuple describes a loop in panel pixels: sprite, start, height, pixels/sec.
TRAFFIC = (
    ("sedan", 221, ROAD_Y - 8, -20),
    ("van", 392, ROAD_Y - 8, -20),
    ("blue", 12, ROAD_Y - 8, -20),
    ("taxi", 132, ROAD_Y - 6, 24),
    ("pickup", 340, ROAD_Y - 6, 24),
    ("car", 528, ROAD_Y - 6, 24),
    ("bike", 124, PATH_Y - 9, 8),
    ("walk", 372, PATH_Y - 8, -3),
    ("walk", 356, PATH_Y - 8, -3),
    ("ferry", 206, 215, 6),
)


@lru_cache(maxsize=24)
def street_sprite(name, frame=0):
    if name == "ferry":
        im = Image.new("RGBA", (47, 15))
        d = ImageDraw.Draw(im)
        d.polygon([(9, 6), (46, 6), (40, 10), (14, 10)], "#ea7848")
        d.rectangle((13, 2, 39, 5), "#e7e4d9")
        d.rectangle((31, 0, 36, 2), "#e7e4d9")
        for x in range(15, 39, 4):
            d.line((x, 4, x + 2, 4), "#57433c")
        d.line((frame * 3, 10, 13, 10), "#a1bdd2")
        d.line((8 - frame * 4, 12, 23, 12), "#607791")
        d.line((24 + frame * 4, 14, 37, 14), "#925858")
        return im.resize((37, 12), Image.Resampling.LANCZOS)
    if name in ("walk", "bike"):
        im = Image.new("RGBA", (17, 14))
        d = ImageDraw.Draw(im)
        if name == "bike":
            for x in (0, 10):
                d.ellipse((x, 7, x + 6, 13), outline="#aecae0")
            d.line((3, 10, 6, 6, 9, 10, 13, 6, 13, 10), MINT)
            d.line((6, 6, 10, 2, 12, 6), GOLD, 2)
            d.line((6, 6, 10, 7, 8 + frame * 2, 11), PAPER)
            d.rectangle((10, 0, 12, 2), PAPER)
        else:
            d.line((7 - frame * 2, 13, 8, 7, 9 + frame * 2, 13), SOFT)
            d.rectangle((7, 4, 9, 8), "#ff9468")
            d.rectangle((7, 0, 9, 2), "#ffdfb4")
        return im.resize((10, 8), Image.Resampling.LANCZOS)
    im = Image.new("RGBA", (24, 10))
    d = ImageDraw.Draw(im)
    color = {
        "taxi": "#ffb428",
        "car": "#f46559",
        "blue": "#62c8e3",
        "pickup": "#afbfcf",
        "van": "#edf1ee",
        "sedan": "#8ca9ca",
    }[name]
    d.rounded_rectangle((0, 4, 23, 8), 2, color)
    d.rounded_rectangle((9 if name == "pickup" else 2, 1, 18, 6), 2, color)
    d.rectangle((12, 2, 16, 4), "#162643")
    if name not in ("pickup", "van"):
        d.rectangle((5, 2, 10, 4), "#233456")
    if name == "taxi":
        d.line((9, 0, 12, 0), "#fff1ae")
    d.rectangle((21, 5, 23, 6), "#fffee4")
    d.line((0, 5, 0, 6), "#ff4c3d")
    for x in (4, 17):
        d.ellipse((x - 1, 6, x + 2, 9), INK)
        d.point((x, 8), SOFT)
    im = im.resize((15, 6), Image.Resampling.LANCZOS)
    return im.transpose(Image.Transpose.FLIP_LEFT_RIGHT) if name in ("van", "sedan", "blue") else im


@lru_cache(maxsize=16)
def atmosphere(kind, phase, frame):
    # Only the narrow strip between the type and the roadway changes.
    im = Image.new("RGBA", (600, 47))
    d = ImageDraw.Draw(im)
    rng = random.Random(100)
    if kind == "fog":
        for x, y in ((-40, 12), (145, 25), (355, 4), (489, 31)):
            dx = (0, 5, 10, 5)[frame]
            d.rounded_rectangle((x + dx, y, x + 153 + dx, y + 5), 3, (195, 217, 239, 65))
    elif kind in ("rain", "storm", "drizzle", "snow"):
        for _ in range(28 if kind == "drizzle" else 80):
            x, y = rng.randrange(600), rng.randrange(47)
            if kind == "snow":
                x, y = x + frame, (y + frame * 2) % 47
                d.rectangle((x, y, x + 1, y + 1), "#f7fcff")
            else:
                x, y = x - frame * 2, (y + frame * 6) % 47
                d.line((x, y, x - 2, y + 6), "#b5cde4")
    elif phase != "day":
        for x in (288, 292, 296, 300, 304, 172, 176, 180, 184, 188):
            y = (1 if x > 200 else 30) + rng.randrange(5) * 4
            if (frame + x // 4) % 4 < 2:
                d.line((x, y, x, y + 1), "#ffe6aa")
    return im


DOCK = 449
CAR_LENGTH = 94


def approach_x(seconds):
    # The feed rounds up to five at 329 seconds and reads DUE under 30.
    return 34 + (DOCK - 34) * max(0, min(1, (330 - seconds) / 301))


@lru_cache(maxsize=1)
def platform():
    """Keep the rail neutral in every service state."""
    im = Image.new("RGBA", (536, 19))
    d = ImageDraw.Draw(im)
    d.line((0, 15, 535, 15), "#636363")
    for x in range(1, 536, 8):
        d.line((x, 16, x + 3, 16), "#373737")
    return im


@lru_cache(maxsize=8)
def subway(late, doors, frame):
    im = Image.new("RGBA", (CAR_LENGTH, 15))
    d = ImageDraw.Draw(im)
    accent = GOLD if late else MINT
    d.line((0, 10, 93, 10), SOFT)
    for x in (0, 32, 64):
        d.rounded_rectangle((x, 0, x + 29, 12), 3, "#cedce9")
        d.line((x + 3, 0, x + 26, 0), PAPER)
        d.rectangle((x + 1, 9, x + 28, 11), accent)
        for a in (3, 9, 15, 21):
            d.rectangle((x + a, 3, x + a + 4, 7), "#182337")
            d.rectangle((x + a + 1, 4, x + a + 3, 5), "#ffdd94")
        d.rectangle((x + 12, 2, x + 16, 12), "#fff0b9" if doors else "#708599")
        if not doors:
            d.line((x + 14, 2, x + 14, 12), INK)
        for a in (5, 22):
            d.rectangle((x + a - 1, 12, x + a + 3, 14), "#414f63")
            d.point((x + a + frame, 13), PAPER)
    d.rectangle((0, 8, 1, 10), "#ff6349")
    d.rectangle((91, 8, 93, 10), "#fffbae")
    return im


def here_flash():
    im = Image.new("RGBA", (188, 68))
    label(ImageDraw.Draw(im), 183, 34, "HERE", 61, PAPER, True, 181, "r")
    return im


def departure(direction, destination, times, state, static=True):
    im, d = band(183)
    first = times[0] if times else None
    minutes, late = first if first else (None, 0)
    here = minutes == -1
    due = minutes == 0
    soon = first and minutes <= 5
    accent = MINT if here else GOLD if late else MINT if soon else PAPER
    if late or (soon and minutes <= 2):
        d.rounded_rectangle(
            (19, 11, 580, 175), radius=16, fill="#271f19" if late and not here else "#0d292b"
        )
    # Direction arrows point along the same vertical rail as the two stops.
    label(d, 34, 43, "↑" if direction == "N" else "↓", 22, accent, True)
    title = "NORTHBOUND" if direction == "N" else "SOUTHBOUND"
    label(d, 63, 43, title, 15, SOFT, True)
    label(d, 33, 88, destination, 32, bold=True, width=326)
    if first:
        if late:
            label(d, 558, 39, f"+{late} min delay", 17, GOLD, True, 165, "r")
        if soon and static:
            rail = platform()
            train = subway(bool(late and not here), here, 0)
            im.paste(rail, (32, 151), rail)
            im.paste(train, (round(approach_x(minutes * 60)), 151), train)
        if due or here:
            label(d, 558, 91, "HERE" if here else "DUE", 61, accent, True, 181, "r")
        else:
            label(d, 558, 83, str(minutes), 78, accent, True, 178, "r")
            label(d, 556, 139, "MIN", 18, SOFT, True, align="r")
        following = "    ·    ".join(
            ("Here" if m == -1 else "Due" if not m else f"{m} min")
            + ("  +" + str(delay) if delay else "")
            for m, delay in times[1:3]
        )
        if following:
            label(d, 34, 137, "Then", 19, QUIET)
            label(d, 96, 137, following, 21, SOFT, True, 300)
        else:
            label(d, 34, 137, "No later arrivals listed", 19, QUIET)
    else:
        label(d, 34, 137, "No arrivals listed" if state == "Live" else state, 19, SOFT)
        label(d, 554, 93, "—", 49, QUIET, align="r")
    d.line((30, 182, 569, 182), LINE, 2)
    return im


@lru_cache(maxsize=4)
def pages(messages):
    """Paginate alerts by measured width, preserving all words even on long feeds."""
    lines = []
    face = font(20)
    for message in messages:
        line = ""
        for word in message.split():
            candidate = (line + " " + word).strip()
            if face.getlength(candidate) > 534 and line:
                lines.append(line)
                line = ""
            line = (line + " " + word).strip()
        if line:
            lines.append(line)
    return [lines[i : i + 3] for i in range(0, len(lines), 3)] or [[]]


def service(messages, page, last_known=None):
    im, d = band(163)
    color = GOLD if messages else SOFT if last_known or messages is None else MINT
    title = (
        "Service status" if messages is None else "Service alert" if messages else "Good service"
    )
    if messages and any("delay" in msg.lower() for msg in messages):
        title = "Service delays"
    if last_known:
        label(d, 32, 16, f"LAST KNOWN   ·   Updated {last_known}", 16, GOLD, True, 535)
    d.ellipse((32, 35, 52, 55), fill=color)
    if last_known or messages is None:
        d.line([(42, 39), (42, 45), (47, 48)], INK, 2)
    elif not messages:
        d.line([(37, 45), (41, 49), (48, 41)], INK, 3)
    else:
        label(d, 42, 45, "!", 16, INK, True, align="m")
    label(d, 67, 45, title, 27, color, True)
    if messages is None:
        lines = ["Checking for service changes…"]
    elif messages:
        chunks = pages(messages)
        lines = chunks[page % len(chunks)]
        if len(chunks) > 1:
            label(
                d,
                569,
                45,
                f"{1 + page % len(chunks)} / {len(chunks)}",
                17,
                QUIET,
                align="r",
            )
    else:
        lines = [
            "No alerts reported at that time."
            if last_known
            else "No active alerts for this route or station."
        ]
    for i, line in enumerate(lines):
        label(d, 32, 85 + 28 * i, line, 20, SOFT)
    return im


def footer(state, updated, system):
    im, d = band(111)
    d.line((30, 0, 569, 0), LINE, 2)
    color = MINT if state == "Live" else GOLD
    d.ellipse((32, 27, 42, 37), color)
    label(d, 54, 32, state, 17, color, True, 245)
    label(d, 568, 32, updated, 17, SOFT, width=260, align="r")
    for y, line in zip((64, 88), system):
        label(d, 32, y, line, 16, QUIET, width=536)
    return im
