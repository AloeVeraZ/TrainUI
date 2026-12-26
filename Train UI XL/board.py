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
    sky = Image.new("RGB", (600, 260))
    d = ImageDraw.Draw(sky)
    rng = random.Random(72)
    for y in range(260):
        c = mix(top, horizon, (y / 195) ** 1.8) if y < 195 else mix(near, black, (y - 195) / 92)
        d.line((0, y, 600, y), c)
    if mode in ("day", "dusk", "night"):
        if phase == "night":
            for _ in range(54):
                d.point((rng.randrange(600), rng.randrange(82, 166)), "#c4d5fb")
        x, y = 366, 163 if phase == "dusk" else 127
        r = 28 if phase == "dusk" else 17
        d.ellipse((x - r, y - r, x + r, y + r), "#fff3cf")
        if phase == "night":
            d.ellipse((x - 8, y - r - 4, x + r + 6, y + 8), mix(top, horizon, 0.43))
    if mode == "storm":
        d.polygon(
            [(375, 96), (339, 134), (358, 130), (331, 183), (379, 119), (361, 123)],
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

    # Stepped towers, rooftop plant, window lights and their broken reflections.
    for layer, color in enumerate((far, near)):
        x = -5
        while x < 600:
            w = rng.randrange(10, 30)
            y = rng.randrange(135 + layer * 18, 190)
            d.rectangle((x, y, x + w, 199), color)
            if rng.random() < 0.45:
                d.rectangle((x + 3, y - 5, x + w - 4, y), color)
                d.line((x + 5, y - 10, x + 5, y), color)
            if layer:
                for a in range(x + 3, x + w - 2, 5):
                    for b in range(y + 3, 195, 6):
                        if rng.random() < 0.29:
                            d.rectangle(
                                (a, b, a + 1, b + 2),
                                mix(color, light, rng.uniform(0.22, 0.9)),
                            )
                for _ in range(11):
                    b = rng.randint(201, 242)
                    a = x + rng.randint(0, w)
                    d.line(
                        (a, b, a + rng.randint(1, 10), b),
                        mix(sky.getpixel((a % 600, b)), light, rng.uniform(0.07, 0.48)),
                    )
            x += w + rng.randrange(3)
    for x, y, w in ((192, 157, 15), (295, 109, 11), (253, 157, 17), (543, 157, 13)):
        for dy, radius in ((0, w), (18, w - 3), (26, w - 6)):
            d.rectangle((x - radius, y - dy, x + radius, 199), near)
        d.line((x, y - 42, x, y), near, 2)
        d.line((x, y - 44, x, y - 27), light)
        for a in range(x - w + 3, x + w, 5):
            d.line((a, y + 4, a, 190), mix(near, light, 0.45))
    # Suspension bridge in the foreground, with a lit deck and a row of piers.
    for start, end, low in ((-190, 78, 184), (78, 465, 181), (465, 733, 184)):
        for x in range(start, end + 1):
            t = (x - start) / (end - start)
            y = int(119 + (low - 119) * 4 * t * (1 - t))
            d.line((x, y, x, y + 2), black)
            if (x - start) % 9 == 0:
                d.line((x, y, x, 193), black)
            if (x - start) % 6 == 0:
                d.point((x, y - 1), light)
    for x in (78, 465):
        d.rectangle((x - 13, 116, x + 13, 132), black)
        for a in (x - 11, x, x + 11):
            d.rectangle((a - 2, 111, a + 2, 220), black)
        d.rectangle((x - 15, 209, x + 15, 222), black)
        d.line((x - 13, 115, x + 13, 115), light)
    d.rectangle((0, 193, 600, 200), black)
    for x in range(0, 600, 12):
        d.line((x, 192, x + 6, 192), light)
    if mode == "snow":
        d.line((0, 191, 600, 191), "#d9ebff", 2)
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
TRAIN_Y = 179
TRAIN_WIDTH, TRAIN_HEIGHT = 143, 13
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
    size = TRAIN_WIDTH, TRAIN_HEIGHT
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
        pixels = ctypes.create_string_buffer(TRAIN_WIDTH * TRAIN_HEIGHT * 3)
        if not render(pixels, len(pixels)):
            raise OSError("Train sprite dimensions changed")
        return Image.frombytes("RGB", size, pixels.raw)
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
        return train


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


def departure(direction, destination, times, state):
    im, d = band(183)
    first = times[0] if times else None
    minutes, late = first if first else (None, 0)
    here = minutes == -1
    due = minutes == 0
    soon = first and minutes <= 5
    accent = GOLD if late else MINT if soon else PAPER
    if late or (soon and minutes <= 2):
        d.rounded_rectangle((19, 11, 580, 171), radius=16, fill="#271f19" if late else "#0d292b")
    # Direction arrows point along the same vertical rail as the two stops.
    label(d, 34, 43, "↑" if direction == "N" else "↓", 22, accent, True)
    title = "NORTHBOUND" if direction == "N" else "SOUTHBOUND"
    label(d, 63, 43, title, 15, SOFT, True)
    label(d, 33, 88, destination, 32, bold=True, width=326)
    if first:
        if late:
            label(d, 558, 39, f"+{late} min delay", 17, GOLD, True, 165, "r")
        if soon:
            # Fill one interval each minute from five minutes to due.
            end = 52 + (5 - max(0, minutes)) * 100
            d.line((52, 161, 552, 161), LINE, 2)
            d.line((52, 161, end, 161), accent, 2)
            for x in range(52, 553, 100):
                r = 5 if x == end else 3
                d.ellipse((x - r, 161 - r, x + r, 161 + r), accent if x <= end else LINE)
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


def service(messages, page):
    im, d = band(163)
    color = GOLD if messages is None or messages else MINT
    title = (
        "Service unavailable"
        if messages is None
        else "Service alert"
        if messages
        else "Good service"
    )
    if messages and any("delay" in msg.lower() for msg in messages):
        title = "Service delays"
    d.ellipse((32, 35, 52, 55), fill=color)
    if not messages and messages is not None:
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
        lines = ["No active alerts for this route or station."]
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
