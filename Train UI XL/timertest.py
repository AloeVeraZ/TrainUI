#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Configurable NYC subway/SIR departure board with a low-power background."""

import json
import math
import os
import queue
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime
from pathlib import Path

import requests
from google.transit import gtfs_realtime_pb2

try:
    from PIL import Image, ImageChops, ImageDraw, ImageTk
except ImportError:  # pragma: no cover - the installer ships python3-pil
    Image = ImageChops = ImageDraw = ImageTk = None

# ---- Configuration -------------------------------------------------------
TEST_CONFIG = {
    "schema_version": 1,
    "route_id": "D",
    "route_ids": ["D"],
    "badge": "D",
    "service_name": "D train",
    "route_name": "6 Avenue Express",
    "route_color": "#EB6800",
    "route_text_color": "#FFFFFF",
    "feed_url": "https://api-endpoint.mta.info/Dataservice/mtagtfsfeeds/nyct%2Fgtfs-bdfm",
    "station_id": "B23",
    "station_name": "Bay 50 St",
    "borough": "Brooklyn",
    "directions": {
        "N": {"stop_id": "B23N", "label": "Manhattan"},
        "S": {"stop_id": "B23S", "label": "Coney Island"},
    },
}


def load_trainui_config():
    path = Path(os.environ.get("TRAINUI_CONFIG", "~/.config/trainui/config.json")).expanduser()
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
        required = (
            "route_id", "route_ids", "badge", "service_name", "route_color",
            "route_text_color", "feed_url", "station_id", "station_name",
            "borough", "directions",
        )
        if any(key not in config for key in required):
            raise ValueError("missing configuration field")
        for direction in ("N", "S"):
            if direction not in config["directions"]:
                raise ValueError("both travel directions are required")
            if not config["directions"][direction].get("stop_id"):
                raise ValueError("direction stop ID is required")
        return config
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        if os.environ.get("TRAINUI_TEST_CONFIG") == "1":
            return TEST_CONFIG.copy()
        raise SystemExit(
            f"TrainUI is not configured. Rerun the installer to select a train and station: {path}"
        ) from exc


TRAINUI_CONFIG = load_trainui_config()
ROUTE_ID = TRAINUI_CONFIG["route_id"]
ROUTE_IDS = frozenset(TRAINUI_CONFIG["route_ids"])
ROUTE_BADGE = TRAINUI_CONFIG["badge"]
ROUTE_COLOR = TRAINUI_CONFIG["route_color"]
ROUTE_TEXT_COLOR = TRAINUI_CONFIG["route_text_color"]
SERVICE_NAME = TRAINUI_CONFIG["service_name"]
STATION_ID = TRAINUI_CONFIG["station_id"]
STATION_NAME = TRAINUI_CONFIG["station_name"]
STATION_SUBTITLE = f"{TRAINUI_CONFIG['borough']} · {SERVICE_NAME}"
NORTH_STOP_ID = TRAINUI_CONFIG["directions"]["N"]["stop_id"]
SOUTH_STOP_ID = TRAINUI_CONFIG["directions"]["S"]["stop_id"]
NORTH_DIRECTION_LABEL = TRAINUI_CONFIG["directions"]["N"]["label"]
SOUTH_DIRECTION_LABEL = TRAINUI_CONFIG["directions"]["S"]["label"]
# Match Train UI Mini's fixed NYC weather reference so both displays report
# the same conditions regardless of the selected station.
LATITUDE, LONGITUDE = 40.5749, -73.9859

TRAIN_URL = TRAINUI_CONFIG["feed_url"]
ALERT_URL = "https://api-endpoint.mta.info/Dataservice/mtagtfsfeeds/camsys%2Fall-alerts"
WEATHER_URL = (
    "https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s"
    "&current=temperature_2m,weather_code,wind_speed_10m,relative_humidity_2m"
    "&temperature_unit=fahrenheit&wind_speed_unit=mph&timezone=America%%2FNew_York"
    % (LATITUDE, LONGITUDE)
)
TRAIN_REFRESH_MS = 30_000
WEATHER_REFRESH_MS = 10 * 60_000
STATUS_REFRESH_MS = 5 * 60_000
SYSTEM_REFRESH_MS = 5_000
TICKER_FRAME_MS = 16
NETWORK_IDENTITY_REFRESH_SECONDS = 60
HEARTBEAT_INTERVAL_SECONDS = 5
# The reference LED display moves at about 200 px/s at 1280x720. The requested
# 1.5x pace is therefore approximately 300 px/s.
TICKER_SPEED_PX_PER_SECOND = 300.0
TICKER_MAX_FRAME_SECONDS = 0.05

WIFI_SETUP_SSID = "TrainUI"
WIFI_SETUP_PASSWORD = "TRAINUI1"
WIFI_SETUP_URL = "http://10.42.0.1"
WIFI_SETUP_PROFILE = "TrainUI-Setup"

# ---- Palette & Geometry Constants ---------------------------------------
BG = "#05070d"            # Near black with a blue cast
CARD = "#111926"          # Card face
CARD_BLUE = "#0e1b33"
BORDER = "#1f2b40"        # Hairline around a card
CARD_RIM = "#46618f"      # Lit top edge, faded towards the corners
# Opaque low-power card aliases.
GLASS_CARD = CARD
GLASS_BORDER = BORDER
SEPARATOR = "#1b2534"     # Hairline between rows inside a card
WHITE = "#f4f7fd"
MUTED = "#93a8c8"         # Secondary copy
DIM = "#5c7291"           # Micro labels and the footer
CYAN = "#28d4f2"          # Primary accent
LIGHT_BLUE = "#8fd4ff"
BRIGHT_RED = "#ff6b6b"    # Urgent arrivals, softened for a dark surface
ORANGE = "#ff6319"
GREEN = "#3ddc97"
AMBER = "#ffc857"
CARD_RADIUS = 18
CARD_RAIL_WIDTH = 5
WEATHER_ICON_SIZE = 46
# MIN keeps the size of its countdown but steps back in tone, so the number
# reads first from across a room.
UNIT_FADE = 0.5

# Uniform Separation Gap
GAP = 12
SYSTEM_PANEL_PADDING_Y = 10
SYSTEM_STAT_FONT_SIZE = 10
SYSTEM_STAT_GAP = 1
SYSTEM_STAT_COLUMNS = 2
SYSTEM_STAT_COLUMN_GAP = 16
SERVICE_TITLE_GAP = 4
SERVICE_MESSAGE_GAP = 6
TICKER_MIN_HEIGHT = 42
# Space between a countdown and its MIN label, and the widest countdown the
# feed produces, which the MIN labels are aligned against.
WIDEST_COUNTDOWN = "120"
ARRIVAL_UNIT_GAP = 10


def split_stat(reading):
    """Split "CPU Temp: 104.2F" into a caption and the value it reports."""
    caption, separator, value = reading.partition(": ")
    if not separator:
        return "", reading
    return caption.upper(), value


def spaced(text, gap="\u2009"):
    """Letterspace a micro label.

    Tk exposes no tracking control, so the spacing is made of thin spaces. It is
    what gives a small uppercase label its poise instead of looking cramped.
    """
    return gap.join(text)


def weather_text(code):
    """Turn Open-Meteo WMO weather code into a short readable phrase."""
    names = {0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast",
             45: "Foggy", 48: "Freezing fog", 51: "Light drizzle", 53: "Drizzle",
             55: "Heavy drizzle", 56: "Freezing drizzle", 57: "Heavy freezing drizzle",
             61: "Light rain", 63: "Rain", 65: "Heavy rain", 66: "Freezing rain",
             67: "Heavy freezing rain", 71: "Light snow", 73: "Snow", 75: "Heavy snow",
             77: "Snow grains", 80: "Rain showers", 81: "Rain showers",
             82: "Heavy showers", 85: "Snow showers", 86: "Heavy snow showers",
             95: "Thunderstorms", 96: "Thunderstorms with hail",
             99: "Severe thunderstorms with hail"}
    return names.get(code, "Conditions unavailable")


def interpolate_color(color1_hex, color2_hex, factor):
    """Smoothly interpolate between two HEX colors (0.0 <= factor <= 1.0)."""
    factor = max(0.0, min(1.0, factor))
    r1, g1, b1 = int(color1_hex[1:3], 16), int(color1_hex[3:5], 16), int(color1_hex[5:7], 16)
    r2, g2, b2 = int(color2_hex[1:3], 16), int(color2_hex[3:5], 16), int(color2_hex[5:7], 16)
    r = int(r1 + (r2 - r1) * factor)
    g = int(g1 + (g2 - g1) * factor)
    b = int(b1 + (b2 - b1) * factor)
    return f"#{r:02x}{g:02x}{b:02x}"

# ---- Route Bullets & Weather Icons ---------------------------------------
ICON_SUPERSAMPLE = 4
WEATHER_ICON_KINDS = (
    ("clear", (0, 1)),
    ("partly", (2,)),
    ("fog", (45, 48)),
    ("drizzle", (51, 53, 55, 56, 57)),
    ("rain", (61, 63, 65, 66, 67, 80, 81, 82)),
    ("snow", (71, 73, 75, 77, 85, 86)),
    ("storm", (95, 96, 99)),
)


def weather_icon_kind(code):
    """Group a WMO code into the handful of shapes worth drawing."""
    for kind, codes in WEATHER_ICON_KINDS:
        if code in codes:
            return kind
    return "cloud"


def render_disc(size, color, backdrop):
    """An anti-aliased filled circle, which is what a route bullet is."""
    scale = ICON_SUPERSAMPLE
    mask = Image.new("L", (size * scale, size * scale), 0)
    ImageDraw.Draw(mask).ellipse(
        (0, 0, size * scale - 1, size * scale - 1), fill=255,
    )
    disc = Image.new("RGB", (size, size), backdrop)
    disc.paste(
        Image.new("RGB", (size, size), color),
        (0, 0),
        mask.resize((size, size), Image.LANCZOS),
    )
    return disc


def render_weather_icon(kind, size, backdrop):
    """Draw one weather symbol.

    Shapes are laid out in a 100 unit square and then scaled, so a single set of
    coordinates serves any icon size. Drawing them beats a font glyph here:
    DejaVu has no symbol for most of these codes and would render a box.
    """
    scale = ICON_SUPERSAMPLE
    box = size * scale
    image = Image.new("RGB", (box, box), backdrop)
    draw = ImageDraw.Draw(image)
    unit = box / 100.0

    def circle(cx, cy, r, fill):
        draw.ellipse(
            ((cx - r) * unit, (cy - r) * unit, (cx + r) * unit, (cy + r) * unit),
            fill=fill,
        )

    def stroke(x1, y1, x2, y2, fill, width=6):
        draw.line(
            (x1 * unit, y1 * unit, x2 * unit, y2 * unit),
            fill=fill, width=int(width * unit), joint="curve",
        )

    def sun(cx, cy, r, rays=True):
        circle(cx, cy, r, AMBER)
        if not rays:
            return
        for index in range(8):
            angle = math.radians(index * 45)
            inner, outer = r * 1.35, r * 1.95
            stroke(
                cx + math.cos(angle) * inner, cy + math.sin(angle) * inner,
                cx + math.cos(angle) * outer, cy + math.sin(angle) * outer,
                AMBER, width=5,
            )

    def cloud(cx, cy, width, fill=MUTED):
        draw.rounded_rectangle(
            ((cx - width / 2) * unit, (cy - 4) * unit,
             (cx + width / 2) * unit, (cy + 16) * unit),
            radius=10 * unit, fill=fill,
        )
        circle(cx - width * 0.24, cy - 2, width * 0.21, fill)
        circle(cx - width * 0.01, cy - 11, width * 0.27, fill)
        circle(cx + width * 0.26, cy - 1, width * 0.19, fill)

    if kind == "clear":
        sun(50, 50, 21)
    elif kind == "partly":
        sun(38, 34, 16)
        cloud(54, 62, 62)
    elif kind == "fog":
        cloud(50, 42, 68)
        for offset in (0, 13, 26):
            stroke(22, 70 + offset, 78, 70 + offset, DIM, width=6)
    elif kind in ("drizzle", "rain"):
        cloud(50, 40, 68)
        length = 10 if kind == "drizzle" else 18
        for x in (32, 50, 68):
            stroke(x + 5, 68, x - 3, 68 + length, CYAN, width=6)
    elif kind == "snow":
        cloud(50, 40, 68)
        for x in (32, 50, 68):
            circle(x, 76, 5, WHITE)
    elif kind == "storm":
        cloud(50, 38, 68)
        draw.polygon(
            [(54 * unit, 60 * unit), (38 * unit, 84 * unit), (49 * unit, 84 * unit),
             (44 * unit, 100 * unit), (64 * unit, 74 * unit), (52 * unit, 74 * unit),
             (60 * unit, 60 * unit)],
            fill=AMBER,
        )
    else:
        cloud(50, 48, 72)

    return image.resize((size, size), Image.LANCZOS)



# ---- Card Surfaces -------------------------------------------------------
_CORNER_CACHE = {}


def corner_alpha(radius):
    """One anti-aliased corner wedge, supersampled once and then cached.

    Only the corners need the expensive treatment, so the mask for a whole card
    is assembled from four small images instead of downsampling the full card.
    """
    corner = _CORNER_CACHE.get(radius)
    if corner is None:
        scale = 8
        size = radius * scale
        wedge = Image.new("L", (size, size), 0)
        ImageDraw.Draw(wedge).pieslice(
            (0, 0, size * 2 - 1, size * 2 - 1), 180, 270, fill=255,
        )
        corner = _CORNER_CACHE[radius] = wedge.resize((radius, radius), Image.LANCZOS)
    return corner


def rounded_alpha(width, height, radius):
    """Alpha mask of a rounded rectangle with smooth corners."""
    radius = max(0, min(radius, width // 2, height // 2))
    mask = Image.new("L", (width, height), 255)
    if radius:
        corner = corner_alpha(radius)
        mask.paste(corner, (0, 0))
        mask.paste(corner.transpose(Image.FLIP_LEFT_RIGHT), (width - radius, 0))
        mask.paste(corner.transpose(Image.FLIP_TOP_BOTTOM), (0, height - radius))
        mask.paste(corner.transpose(Image.ROTATE_180), (width - radius, height - radius))
    return mask


def render_card_surface(width, height, radius, fill, border, rim, backdrop, rail=None):
    """Draw one card: flat face, hairline border, lit top rim, optional rail.

    The face stays flat on purpose. Tk labels are opaque rectangles, so a
    gradient behind them would show as patches wherever copy sits. All of the
    depth therefore comes from the edges, which is where no text ever lands.
    """
    outer = rounded_alpha(width, height, radius)
    inner = Image.new("L", (width, height), 0)
    inner.paste(rounded_alpha(width - 2, height - 2, max(0, radius - 1)), (1, 1))

    face = Image.new("RGB", (width, height), fill)
    if rail:
        rail_mask = Image.new("L", (width, height), 0)
        rail_mask.paste(inner.crop((0, 0, CARD_RAIL_WIDTH, height)), (0, 0))
        face.paste(Image.new("RGB", (width, height), rail), (0, 0), rail_mask)

    # A lit top edge is what gives a dark card its depth. Fading it towards the
    # corners reads as light falling across the surface rather than a drawn line.
    span = width - radius * 2
    if rim and span > 1:
        draw = ImageDraw.Draw(face)
        for step in range(span):
            strength = math.sin(math.pi * step / (span - 1)) ** 0.5
            draw.point((radius + step, 1), fill=interpolate_color(fill, rim, strength))

    card = Image.new("RGB", (width, height), backdrop)
    card.paste(face, (0, 0), outer)
    card.paste(
        Image.new("RGB", (width, height), border),
        (0, 0),
        ImageChops.subtract(outer, inner),
    )
    return card


def advance_ticker(position, cycle_width, elapsed_seconds,
                   speed=TICKER_SPEED_PX_PER_SECOND):
    """Advance a continuous marquee using elapsed time instead of frame count."""
    if cycle_width <= 0:
        return 0.0
    distance = max(0.0, elapsed_seconds) * speed
    return -((-position + distance) % cycle_width)


def get_ip_address():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "N/A"


def get_wifi_ssid():
    if shutil.which("iwgetid"):
        try:
            res = subprocess.run(["iwgetid", "-r"], capture_output=True, text=True, timeout=2)
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass

    if shutil.which("nmcli"):
        try:
            active = subprocess.run(
                ["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show", "--active"],
                capture_output=True, text=True, timeout=2,
            )
            if active.returncode == 0:
                for line in active.stdout.splitlines():
                    if line.startswith(f"{WIFI_SETUP_PROFILE}:"):
                        return WIFI_SETUP_SSID

            res = subprocess.run(
                ["nmcli", "-t", "-f", "ACTIVE,SSID", "dev", "wifi"],
                capture_output=True, text=True, timeout=2,
            )
            if res.returncode == 0:
                for line in res.stdout.splitlines():
                    if line.startswith("yes:"):
                        return line.split(":", 1)[1]
        except (OSError, subprocess.SubprocessError):
            pass

    if shutil.which("ip"):
        try:
            res = subprocess.run(
                ["ip", "route", "show", "default"],
                capture_output=True, text=True, timeout=2,
            )
            if res.returncode == 0 and res.stdout.strip():
                parts = res.stdout.split()
                if "dev" in parts:
                    dev = parts[parts.index("dev") + 1]
                    return f"Connected ({dev})"
        except (OSError, subprocess.SubprocessError):
            pass

    return "Disconnected"


def format_network_debug(ip_address, wifi_ssid):
    """Return the two System Health network rows for the active Wi-Fi mode."""

    if wifi_ssid == WIFI_SETUP_SSID:
        return (
            f"Setup page: {WIFI_SETUP_URL}",
            f"Hotspot: {WIFI_SETUP_SSID}  Password: {WIFI_SETUP_PASSWORD}",
        )
    return (
        f"IP: {ip_address}",
        f"Connection: {wifi_ssid}",
    )


def parse_arrivals(content, route_ids, stop_ids, now=None):
    """Extract the next three arrivals for configured stops from an MTA feed."""
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(content)
    current_time = int(time.time()) if now is None else int(now)
    result = {stop_id: [] for stop_id in stop_ids}
    for entity in feed.entity:
        if not entity.HasField("trip_update"):
            continue
        trip = entity.trip_update.trip
        if trip.route_id and trip.route_id not in route_ids:
            continue
        for stop in entity.trip_update.stop_time_update:
            if stop.stop_id not in result:
                continue
            stamp = stop.arrival.time or stop.departure.time
            if stamp:
                result[stop.stop_id].append(max(0, (stamp - current_time + 30) // 60))
    return {key: sorted(set(value))[:3] for key, value in result.items()}


class RoundedCard(tk.Canvas):
    """A card surface whose corners, rim and rail are drawn by Pillow.

    Tk can only draw aliased polygons, and jagged corners are the single
    clearest tell of a homemade interface. Pillow renders the chrome into one
    image that Tk then blits, which is both better looking and cheaper to paint
    than a pile of canvas items. The work happens on resize, never per frame.
    """

    def __init__(self, parent, bg=CARD, border_color=BORDER, radius=CARD_RADIUS,
                 rail=None, **kwargs):
        super().__init__(parent, bg=parent.cget("bg"), highlightthickness=0,
                         bd=0, **kwargs)
        self.bg_color = bg
        self.border_color = border_color
        self.rail_color = rail
        self.radius = radius
        self._surface = None
        self._surface_key = None
        self._surface_item = None
        self.bind("<Configure>", self._draw)

    def config(self, cnf=None, **kwargs):
        # ``bg`` controls the rounded card fill, not the square Canvas corners.
        # The outer Canvas colour is managed separately to match the backdrop.
        if cnf is None and not kwargs:
            return super().config()

        options = dict(kwargs)
        if "bg" in options:
            self.bg_color = options.pop("bg")
        if cnf and isinstance(cnf, dict) and "bg" in cnf:
            cnf = dict(cnf)
            self.bg_color = cnf.pop("bg")
        if cnf or options:
            super().config(cnf, **options)
        self._draw()

    configure = config

    def set_outer_bg(self, color):
        tk.Canvas.configure(self, bg=color)
        self._draw()

    def set_rail(self, color):
        """Tint the accent rail without repainting any of the copy on the card."""
        if color == self.rail_color:
            return
        self.rail_color = color
        self._draw()

    def _draw(self, event=None):
        width, height = self.winfo_width(), self.winfo_height()
        if width <= 1 or height <= 1:
            return
        key = (width, height, self.bg_color, self.border_color,
               self.rail_color, self.cget("bg"))
        if key == self._surface_key:
            return
        self._surface_key = key

        if Image is None:
            self._draw_without_pillow(width, height)
            return

        image = render_card_surface(
            width, height, self.radius, self.bg_color, self.border_color,
            CARD_RIM, self.cget("bg"), self.rail_color,
        )
        # The PhotoImage has to stay referenced or Tk renders an empty canvas.
        self._surface = ImageTk.PhotoImage(image)
        if self._surface_item is None:
            self._surface_item = self.create_image(
                0, 0, anchor="nw", image=self._surface, tags="card_bg",
            )
        else:
            self.itemconfig(self._surface_item, image=self._surface)
        self.tag_lower("card_bg")

    def _draw_without_pillow(self, width, height):
        """Aliased fallback for a host that somehow lacks python3-pil."""
        self.delete("card_bg")
        r = self.radius
        self._create_rounded_rect(
            1, 1, width - 1, height - 1, r, fill=self.bg_color,
            outline=self.border_color, width=1, tags="card_bg",
        )
        self.create_line(r, 2, width - r, 2, fill=CARD_RIM, tags="card_bg")
        self.tag_lower("card_bg")

    def _create_rounded_rect(self, x1, y1, x2, y2, r, **kwargs):
        points = [
            x1 + r, y1,
            x1 + r, y1,
            x2 - r, y1,
            x2 - r, y1,
            x2, y1,
            x2, y1 + r,
            x2, y1 + r,
            x2, y2 - r,
            x2, y2 - r,
            x2, y2,
            x2 - r, y2,
            x2 - r, y2,
            x1 + r, y2,
            x1 + r, y2,
            x1, y2,
            x1, y2 - r,
            x1, y2 - r,
            x1, y1 + r,
            x1, y1 + r,
            x1, y1
        ]
        return self.create_polygon(points, smooth=True, **kwargs)


class StaticBackground(tk.Frame):
    """Plain, zero-animation background for maximum Raspberry Pi Zero W performance."""

    def __init__(self, parent):
        super().__init__(parent, bg=BG, bd=0, highlightthickness=0)


class Dashboard(tk.Tk):
    def __init__(self, start_services=True, fullscreen=True, geometry=None):
        super().__init__()
        self.title(f"{SERVICE_NAME} Departures — {STATION_NAME}")
        self.configure(bg=BG)
        # Apply cursor hiding to the root and every child widget. This is more
        # reliable on Raspberry Pi OS Wayland than setting only the root after
        # fullscreen mode has already been entered.
        self.option_add("*Cursor", "none")
        self.configure(cursor="none")

        # Production kiosk mode fills the screen and strips window borders.
        self.geometry(geometry or f"{self.winfo_screenwidth()}x{self.winfo_screenheight()}+0+0")
        if fullscreen:
            self.overrideredirect(True)
            self.attributes("-fullscreen", True)

        self.events = queue.Queue()
        self.background_jobs = set()
        self.last_updated = "UPDATING..."
        self.service_messages = []
        self.arrival_error = None
        self.ticker_text_str = f"{SERVICE_NAME} service is operating normally.    •    "
        self.ticker_x = 0.0
        self.ticker_text_width = 800  # Safe default width
        self.ticker_last_frame = None
        self.anim_step = 0
        self._status_signature = None
        self._system_values = {}
        self._weather_values = None
        self.http_sessions = {}
        self.heartbeat_path = os.environ.get("TRAINUI_HEARTBEAT_FILE")
        self._last_heartbeat = 0.0

        # Departure minute tracking for tier flashing
        self.north_minutes = []
        self.south_minutes = []

        # Network speed baseline tracking
        self.last_rx_bytes, self.last_tx_bytes = self._get_total_net_bytes()
        self.last_net_time = time.time()
        self.network_identity = ("N/A", "Checking...")
        self.network_identity_checked_at = 0.0

        self._font_cache = {}
        self._icon_cache = {}

        self._build_ui()
        self.after_idle(self._hide_pointer)
        self.protocol("WM_DELETE_WINDOW", self._shutdown)
        self.bind("<Escape>", lambda _event: self._shutdown())
        self.bind("<F11>", lambda _event: self.attributes("-fullscreen", not self.attributes("-fullscreen")))

        if start_services:
            self.http_sessions = {
                "trains": requests.Session(),
                "weather": requests.Session(),
                "status": requests.Session(),
            }
            for session in self.http_sessions.values():
                session.headers.update({"User-Agent": "TrainUI-XL/1.0"})

            # Start animation loops and background fetches only in production.
            self._tick_clock()
            self._animate_ticker()
            self._animate_led_breathing()
            self._drain_events()
            self.refresh_trains()
            # Spread CPU, TLS, and protobuf work across separate moments. On the
            # single-core Pi Zero W, starting every job together causes a short
            # but visible animation stall.
            self.after(1_000, self.refresh_system_stats)
            self.after(2_500, self.refresh_weather)
            self.after(5_000, self.refresh_status)

    def label(self, parent, text="", size=14, color=WHITE, weight="normal", **kwargs):
        # A RoundedCard reports the backdrop behind it, not the fill it paints,
        # so a label placed straight onto a card has to ask for that fill.
        background = parent.bg_color if isinstance(parent, RoundedCard) else parent.cget("bg")
        return tk.Label(parent, text=text, bg=background, fg=color,
                        font=("DejaVu Sans", size, weight), **kwargs)

    def card(self, parent, color=GLASS_CARD, border_color=GLASS_BORDER, rail=None):
        return RoundedCard(
            parent, bg=color, border_color=border_color,
            radius=CARD_RADIUS, rail=rail,
        )

    def wrapping_label(self, parent, text="", size=14, color=WHITE, weight="normal",
                       min_size=None, **kwargs):
        """Wrap long copy at the width it is given rather than cropping it.

        A one-pixel requested width stops the label from widening its container,
        so the geometry manager hands back the space that is genuinely free. The
        handler then wraps at that measurement, which keeps every glyph on screen
        at full size. It runs only when the allocation changes, so steady frames
        cost nothing.
        """
        kwargs.setdefault("anchor", "w")
        kwargs.setdefault("justify", "left")
        label = self.label(parent, text, size, color, weight, width=1, **kwargs)

        def rewrap(event):
            inset = 2 * sum(
                label.winfo_pixels(label.cget(option))
                for option in ("padx", "borderwidth", "highlightthickness")
            )
            wrap = max(1, event.width - inset)
            if int(label.cget("wraplength")) != wrap:
                label.configure(wraplength=wrap)
            if min_size is not None:
                fitted = self.fitted_word_size(
                    str(label.cget("text")), wrap, size, min_size, weight,
                )
                if fitted != label.fitted_size:
                    label.fitted_size = fitted
                    label.configure(font=("DejaVu Sans", fitted, weight))

        label.fitted_size = size
        label.bind("<Configure>", rewrap)
        return label

    def _stat_cell(self, parent, placeholder):
        """One reading as a dim caption beside a white value.

        Two tones in one row separate what a number measures from what it says,
        which is the difference between a panel and a debug dump. The row is no
        taller than the single label it replaces.
        """
        cell = tk.Frame(parent, bg=GLASS_CARD)
        caption, value = split_stat(placeholder)
        caption_label = self.label(
            cell, caption, SYSTEM_STAT_FONT_SIZE, DIM, "bold", anchor="w",
        )
        caption_label.pack(side="left")
        value_label = self.wrapping_label(
            cell, value, SYSTEM_STAT_FONT_SIZE, WHITE, "bold",
        )
        value_label.pack(side="left", fill="x", expand=True, padx=(5, 0))
        value_label.cell = cell
        value_label.caption = caption_label
        return value_label

    def _set_stat(self, key, reading):
        """Update one reading, keeping its caption and value in separate tones."""
        label = self.system_label_map[key]
        caption, value = split_stat(reading)
        label.caption.config(text=caption)
        label.config(text=value)

    def badge_disc(self, size, color):
        """One anti-aliased route bullet, shared by both departure cards."""
        if Image is None:
            return None
        key = ("disc", size, color)
        disc = self._icon_cache.get(key)
        if disc is None:
            disc = self._icon_cache[key] = ImageTk.PhotoImage(
                render_disc(size, color, GLASS_CARD)
            )
        return disc

    def weather_icon(self, code, size):
        """One weather symbol, cached so a refresh never redraws it."""
        if Image is None:
            return None
        kind = weather_icon_kind(code)
        key = ("weather", size, kind)
        icon = self._icon_cache.get(key)
        if icon is None:
            icon = self._icon_cache[key] = ImageTk.PhotoImage(
                render_weather_icon(kind, size, GLASS_CARD)
            )
        return icon

    def _hide_pointer(self):
        """Hide the mouse over the complete passive kiosk surface."""
        pending = [self]
        while pending:
            widget = pending.pop()
            try:
                widget.configure(cursor="none")
                pending.extend(widget.winfo_children())
            except tk.TclError:
                continue

    def _shutdown(self):
        for session in self.http_sessions.values():
            session.close()
        self.destroy()

    def report_callback_exception(self, exc_type, exc_value, exc_traceback):
        """Exit after an unexpected Tk callback error so the launcher can recover."""
        traceback.print_exception(exc_type, exc_value, exc_traceback)
        try:
            self.destroy()
        except tk.TclError:
            pass

    def _mark_alive(self):
        """Refresh the launcher's heartbeat only while the visible clock is alive."""
        if not self.heartbeat_path:
            return

        now = time.monotonic()
        if now - self._last_heartbeat < HEARTBEAT_INTERVAL_SECONDS:
            return

        try:
            Path(self.heartbeat_path).touch()
        except OSError:
            # The launcher will restart us if its runtime directory disappears.
            return
        self._last_heartbeat = now

    def sized_font(self, size, weight="bold"):
        """Reuse font objects. Tk keeps every one that is ever created."""
        key = (size, weight)
        font = self._font_cache.get(key)
        if font is None:
            font = self._font_cache[key] = tkfont.Font(
                self, family="DejaVu Sans", size=size, weight=weight,
            )
        return font

    def fitted_font_size(self, text, max_pixels, max_size, min_size=9, weight="bold"):
        """Return the largest font size that fits without changing its container."""
        for size in range(max_size, min_size - 1, -1):
            if self.sized_font(size, weight).measure(text) <= max_pixels:
                return size
        # Extremely narrow displays still must not enlarge the fixed cards.
        for size in range(min_size - 1, 0, -1):
            if self.sized_font(size, weight).measure(text) <= max_pixels:
                return size
        return 1

    @staticmethod
    def wrapped_lines(text, font, max_pixels):
        """Count the lines Tk's greedy word wrap will produce."""
        lines, current = 1, ""
        for word in text.split():
            candidate = (current + " " + word).strip()
            if current and font.measure(candidate) > max_pixels:
                lines += 1
                current = word
            else:
                current = candidate
        return lines

    def fitted_word_size(self, text, max_pixels, max_size, min_size,
                         weight="bold", max_lines=2):
        """Largest size that neither splits a word nor runs past max_lines.

        Wrapping happens between words, so a word wider than its line gets
        broken mid-character: Stillwell became "Stillw" over "ell". A long name
        left at full size also grows to three or four lines and pushes the
        departures off a 600 pixel panel. Only names that genuinely do not fit
        step down, and never below min_size.
        """
        words = text.split()
        if not words:
            return max_size
        for size in range(max_size, min_size - 1, -1):
            font = self.sized_font(size, weight)
            if max(font.measure(word) for word in words) > max_pixels:
                continue
            if self.wrapped_lines(text, font, max_pixels) <= max_lines:
                return size
        return min_size

    def _build_ui(self):
        # Plain static layout background with no stars, planets, particles,
        # weather effects, redraw loop, or background animation.
        root = StaticBackground(self)
        self.space_background = root
        root.pack(fill="both", expand=True, padx=GAP, pady=GAP)

        root.grid_columnconfigure(0, weight=1, uniform="col")
        root.grid_columnconfigure(1, weight=1, uniform="col")

        root.grid_rowconfigure(0, weight=0)  # Top Hero Header
        root.grid_rowconfigure(1, weight=1)  # Departures take the spare height
        root.grid_rowconfigure(2, weight=0)  # Service Status hugs its contents
        root.grid_rowconfigure(3, weight=0)  # Weather
        root.grid_rowconfigure(4, weight=0)  # Zero-height spacer
        root.grid_rowconfigure(5, weight=0)  # System Health hugs its contents
        root.grid_rowconfigure(6, weight=0)  # Footer

        # ---------------- 1. Connected Top Hero Header (Row 0) ----------------
        hero = self.card(root, GLASS_CARD)
        hero.grid(row=0, column=0, columnspan=2, sticky="nsew", pady=(0, GAP))
        # The clock keeps exactly the width it measures and the station block
        # takes the remainder. Giving each its own row reads well but costs more
        # height than a 600 pixel panel has to spare, so they share one.
        hero.grid_columnconfigure(0, weight=0)
        hero.grid_columnconfigure(1, weight=1)

        hero_left = tk.Frame(hero, bg=GLASS_CARD)
        hero_left.grid(row=0, column=0, sticky="nw", padx=(18, 10), pady=(9, 0))

        live_frame = tk.Frame(hero_left, bg=GLASS_CARD)
        live_frame.pack(anchor="w")

        self.live_canvas = tk.Canvas(live_frame, width=32, height=24, bg=GLASS_CARD, highlightthickness=0)
        self.live_canvas.pack(side="left")

        self.pulse_ring_outer = self.live_canvas.create_oval(0, 0, 0, 0, fill="", outline="", width=2)
        self.pulse_ring_inner = self.live_canvas.create_oval(0, 0, 0, 0, fill="", outline="", width=2)
        core = self.badge_disc(8, CYAN)
        if core is None:
            self.live_core = self.live_canvas.create_oval(12, 8, 20, 16, fill=CYAN, outline="")
        else:
            self.live_core = self.live_canvas.create_image(12, 8, anchor="nw", image=core)

        # A pulsing dot beside "LIVE" already says this feed is live. The longer
        # wording drove this column wide enough to squeeze the station name into
        # three broken lines.
        self.live = self.label(live_frame, spaced("LIVE"), 11, CYAN, "bold")
        self.live.pack(side="left")

        clock_frame = tk.Frame(hero_left, bg=GLASS_CARD)
        clock_frame.pack(anchor="w", pady=(1, 0))

        self.clock_hours = self.label(clock_frame, "--", 50, WHITE, "bold")
        self.clock_hours.pack(side="left")

        self.colon_canvas = tk.Canvas(clock_frame, width=20, height=58, bg=GLASS_CARD, highlightthickness=0)
        self.colon_canvas.pack(side="left", padx=2)
        self.colon_canvas.create_oval(6, 18, 14, 26, fill=WHITE, outline="")
        self.colon_canvas.create_oval(6, 36, 14, 44, fill=WHITE, outline="")

        self.clock_mins = self.label(clock_frame, "--", 50, WHITE, "bold")
        self.clock_mins.pack(side="left")

        hero_right = tk.Frame(hero, bg=GLASS_CARD)
        # "new" so the frame fills the column; the copy is right-aligned by its
        # own anchor, not by refusing the width.
        hero_right.grid(row=0, column=1, sticky="new", padx=(8, 18), pady=(9, 0))
        # A name too long for its column is stepped down just far enough that no
        # word has to break mid-character, rather than wrapping into "Stillw".
        self.station_label = self.wrapping_label(
            hero_right, STATION_NAME, 26, WHITE, "bold",
            anchor="e", justify="right", min_size=16,
        )
        self.station_label.pack(fill="x")
        self.subtitle_label = self.wrapping_label(
            hero_right, STATION_SUBTITLE, 15, MUTED, "bold",
            anchor="e", justify="right", min_size=11,
        )
        self.subtitle_label.pack(fill="x", pady=(3, 0))

        tk.Frame(hero, bg=SEPARATOR, height=1).grid(
            row=1, column=0, columnspan=2, sticky="ew", padx=18, pady=(7, 6),
        )
        self.date = self.wrapping_label(hero, "", 16, MUTED, "bold")
        self.date.grid(row=2, column=0, columnspan=2, sticky="ew", padx=18, pady=(0, 9))

        # ---------------- 2. Train Departures Section (Row 1) ----------------
        self.north = self._departure_card(root, 0, NORTH_DIRECTION_LABEL, row=1)
        self.south = self._departure_card(root, 1, SOUTH_DIRECTION_LABEL, row=1)

        # ---------------- 3. Service Status (Row 2) ----------------
        # The state lives on a rail down the card's edge. Flooding the whole
        # panel amber made a routine notice shout louder than the departures.
        self.status_card = self.card(root, GLASS_CARD, BORDER, rail=GREEN)
        self.status_card.grid(row=2, column=0, columnspan=2, sticky="nsew", pady=(0, GAP))

        status_inner = tk.Frame(self.status_card, bg=GLASS_CARD)
        self.status_inner = status_inner
        # Tight padding and a single-line marquee keep the panel at the height
        # its copy actually needs. No type in here got smaller.
        status_inner.pack(
            fill="both", expand=True,
            padx=(CARD_RAIL_WIDTH + 13, 18), pady=8,
        )

        self.status_title = self.wrapping_label(
            status_inner, spaced("SERVICE STATUS"), 15, GREEN, "bold",
        )
        self.status_title.pack(fill="x", pady=(0, SERVICE_TITLE_GAP))

        self.status_main = self.wrapping_label(status_inner, "Checking service...", 34, WHITE, "bold")
        self.status_main.pack(fill="x", pady=(0, SERVICE_MESSAGE_GAP))

        self.ticker_font = tkfont.Font(
            self, family="DejaVu Sans", size=26, weight="bold"
        )
        ticker_height = max(TICKER_MIN_HEIGHT, self.ticker_font.metrics("linespace") + 8)
        self.ticker_canvas = tk.Canvas(
            status_inner,
            bg=GLASS_CARD,
            highlightthickness=0,
            height=ticker_height,
        )
        self.ticker_canvas.pack(fill="x")
        self.ticker_y = ticker_height / 2

        self.ticker_text_1 = self.ticker_canvas.create_text(
            0, self.ticker_y, text=self.ticker_text_str,
            anchor="w", fill=MUTED, font=self.ticker_font,
        )
        self.ticker_text_2 = self.ticker_canvas.create_text(
            0, self.ticker_y, text=self.ticker_text_str,
            anchor="w", fill=MUTED, font=self.ticker_font,
        )
        self.ticker_text_width = max(1, self.ticker_font.measure(self.ticker_text_str))
        self.ticker_canvas.bind("<Configure>", self._resize_ticker)

        # ---------------- 4. Weather Section (Row 3) ----------------
        self.weather_card = self.card(root, GLASS_CARD, GLASS_BORDER)
        self.weather_card.grid(row=3, column=0, columnspan=2, sticky="nsew", pady=(0, GAP))
        weather = self.weather_card
        weather.grid_columnconfigure(1, weight=1)

        weather_left = tk.Frame(weather, bg=GLASS_CARD)
        weather_left.grid(row=0, column=0, sticky="nw", padx=(16, 12), pady=8)
        self.weather_canvas = tk.Canvas(
            weather_left, width=WEATHER_ICON_SIZE, height=WEATHER_ICON_SIZE,
            bg=GLASS_CARD, highlightthickness=0,
        )
        self.weather_canvas.pack(side="left", padx=(0, 10))
        self.weather_icon_item = self.weather_canvas.create_image(0, 0, anchor="nw")
        temperature_block = tk.Frame(weather_left, bg=GLASS_CARD)
        temperature_block.pack(side="left")
        self.label(temperature_block, spaced("WEATHER"), 11, DIM, "bold").pack(anchor="w")
        self.weather_temp = self.label(temperature_block, "--\u00b0F", 32, WHITE, "bold")
        self.weather_temp.pack(anchor="w")

        weather_right = tk.Frame(weather, bg=GLASS_CARD)
        weather_right.grid(row=0, column=1, sticky="nsew", padx=(0, 18), pady=8)
        self.weather_cond = self.wrapping_label(weather_right, "Connecting weather...", 14, WHITE, "bold")
        self.weather_cond.pack(fill="x", pady=(4, 2))
        self.weather_humidity = self.wrapping_label(weather_right, "Humidity: --%", 13, MUTED, "bold")
        self.weather_humidity.pack(fill="x")

        # ---------------- Spacer (Row 4) ----------------
        spacer = tk.Frame(root, bg=root.cget("bg"), height=0)
        spacer.grid(row=4, column=0, columnspan=2, sticky="ew")

        # ---------------- 5. Full-width System Health (Row 5) ----------------
        self.sys_card = self.card(root, GLASS_CARD)
        self.sys_card.grid(
            row=5, column=0, columnspan=2,
            sticky="nsew", pady=(0, GAP)
        )

        sys_inner = tk.Frame(self.sys_card, bg=GLASS_CARD)
        self.sys_inner = sys_inner
        sys_inner.pack(
            fill="both", expand=True,
            padx=22, pady=SYSTEM_PANEL_PADDING_Y,
        )

        self.label(
            sys_inner, spaced("SYSTEM HEALTH"), SYSTEM_STAT_FONT_SIZE, MUTED, "bold"
        ).pack(anchor="w", pady=(0, 6))

        stats_wrapper = tk.Frame(sys_inner, bg=GLASS_CARD)
        stats_wrapper.pack(fill="x", anchor="nw")

        self.cpu_temp_label = self._stat_cell(stats_wrapper, "CPU Temp: --\u00b0F")
        self.ram_label = self._stat_cell(stats_wrapper, "RAM: --%")
        self.disk_label = self._stat_cell(stats_wrapper, "Disk: --%")
        self.load_label = self._stat_cell(stats_wrapper, "Load Avg: --")
        self.uptime_label = self._stat_cell(stats_wrapper, "Uptime: --")
        self.ip_label = self._stat_cell(stats_wrapper, "IP: --")
        self.net_label = self._stat_cell(stats_wrapper, "Connection: --")
        self.down_speed_label = self._stat_cell(stats_wrapper, "Download: --")
        self.up_speed_label = self._stat_cell(stats_wrapper, "Upload: --")

        stat_labels = [
            self.cpu_temp_label, self.ram_label, self.disk_label,
            self.load_label, self.uptime_label, self.ip_label,
            self.net_label, self.down_speed_label, self.up_speed_label,
        ]
        self.system_stat_labels = stat_labels
        self.system_label_map = {
            "cpu_temp": self.cpu_temp_label,
            "ram": self.ram_label,
            "disk": self.disk_label,
            "load": self.load_label,
            "uptime": self.uptime_label,
            "ip": self.ip_label,
            "network": self.net_label,
            "download": self.down_speed_label,
            "upload": self.up_speed_label,
        }
        # Two columns keep every reading at full size while roughly halving the
        # height this panel needs, which is what leaves room for the departures
        # above it on the 600x1024 panel.
        for column in range(SYSTEM_STAT_COLUMNS):
            stats_wrapper.grid_columnconfigure(column, weight=1, uniform="stat")
        last_row = (len(stat_labels) - 1) // SYSTEM_STAT_COLUMNS
        for index, stat_label in enumerate(stat_labels):
            row, column = divmod(index, SYSTEM_STAT_COLUMNS)
            stat_label.cell.grid(
                row=row, column=column, sticky="ew",
                padx=(0, 0 if column == SYSTEM_STAT_COLUMNS - 1 else SYSTEM_STAT_COLUMN_GAP),
                pady=(0 if row == 0 else SYSTEM_STAT_GAP,
                      0 if row == last_row else SYSTEM_STAT_GAP),
            )

        # ---------------- 6. Footer Line (Row 6) ----------------
        self.footer = self.wrapping_label(
            root, spaced(self.last_updated), 10, DIM, "bold",
        )
        self.footer.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(0, 0))

    def _resize_ticker(self, event):
        """Keep marquee text centered as Service Status receives spare height."""
        self.ticker_y = max(1.0, event.height / 2.0)
        self.ticker_canvas.coords(
            self.ticker_text_1, self.ticker_x, self.ticker_y
        )
        self.ticker_canvas.coords(
            self.ticker_text_2,
            self.ticker_x + self.ticker_text_width,
            self.ticker_y,
        )

    def _departure_card(self, parent, column, destination, row=0):
        left_pad = 0 if column == 0 else GAP // 2
        right_pad = GAP // 2 if column == 0 else 0

        frame = self.card(parent, GLASS_CARD)
        frame.grid(
            row=row, column=column, sticky="nsew",
            padx=(left_pad, right_pad), pady=(0, GAP)
        )

        top = tk.Frame(frame, bg=GLASS_CARD)
        top.pack(fill="x", padx=14, pady=(8, 2))

        badge = tk.Canvas(top, width=36, height=36, bg=GLASS_CARD, highlightthickness=0)
        badge.pack(side="left")
        disc = self.badge_disc(32, ROUTE_COLOR)
        if disc is None:
            badge.create_oval(2, 2, 34, 34, fill=ROUTE_COLOR, outline="")
        else:
            badge.create_image(2, 2, anchor="nw", image=disc)
        badge_size = self.fitted_font_size(ROUTE_BADGE, 27, 17, 8)
        badge.create_text(
            18, 18, text=ROUTE_BADGE, fill=ROUTE_TEXT_COLOR,
            font=("DejaVu Sans", badge_size, "bold"),
        )

        direction = self.wrapping_label(
            top, destination, 20, WHITE, "bold", min_size=13,
        )
        direction.pack(side="left", fill="x", expand=True, padx=(10, 0))

        timetable = tk.Frame(frame, bg=GLASS_CARD)
        timetable.pack(fill="both", expand=True, padx=12, pady=(2, 8))

        rows = []
        for index, (size, color) in enumerate(
            ((38, CYAN), (24, MUTED), (24, MUTED))
        ):
            if index == 1:
                tk.Frame(timetable, bg=SEPARATOR, height=1).pack(fill="x", pady=(4, 5))
            arrival_row = tk.Frame(timetable, bg=GLASS_CARD)
            arrival_row.pack(fill="x", expand=True)
            arrival_row.grid_columnconfigure(1, weight=1)
            # One font per row, measured once: the widest countdown becomes a
            # floor under the value column, never a cap, so the MIN labels line
            # up without putting DUE back inside a box. Rebuilding this font on
            # every update would leak Tcl fonts on a board that runs for days.
            row_font = tkfont.Font(self, family="DejaVu Sans", size=size, weight="bold")
            arrival_row._row_font = row_font
            arrival_row._value_minsize = row_font.measure(WIDEST_COUNTDOWN)
            arrival_row.grid_columnconfigure(0, minsize=arrival_row._value_minsize)
            # MIN is drawn at the size of the countdown beside it, and neither
            # label is held to a character budget, so DUE keeps its final E.
            value = self.label(arrival_row, "--", size, color, "bold", anchor="w")
            unit = self.label(
                arrival_row, "MIN", size, interpolate_color(color, CARD, UNIT_FADE),
                "bold", anchor="w",
            )
            widgets = (arrival_row, value, unit)
            arrival_row.bind(
                "<Configure>",
                lambda _event, row=widgets: self._layout_arrival_row(row),
            )
            self._layout_arrival_row(widgets)
            rows.append(widgets)

        return {
            "rows": rows,
            "direction": direction,
            "next": rows[0][1],
            "next_unit": rows[0][2],
            "second": rows[1][1],
            "second_unit": rows[1][2],
            "third": rows[2][1],
            "third_unit": rows[2][2],
            "_tier_color": None,
            "_times": None,
        }

    def _layout_arrival_row(self, widgets):
        """Place MIN beside its countdown, or beneath it on a narrow pane.

        Type is never shrunk to make something fit; the row re-flows instead.
        """
        row, value, unit = widgets
        value_text, unit_text = str(value.cget("text")), str(unit.cget("text"))
        available = row.winfo_width()
        signature = (available, value_text, unit_text)
        if getattr(row, "_arrival_signature", None) == signature:
            return
        row._arrival_signature = signature

        if not unit_text:
            unit.grid_forget()
            value.grid(row=0, column=0, columnspan=2, sticky="w")
            return

        font = row._row_font
        column = max(font.measure(value_text), row._value_minsize)
        needed = column + font.measure(unit_text) + ARRIVAL_UNIT_GAP
        stacked = available > 1 and needed > available
        value.grid(row=0, column=0, columnspan=2 if stacked else 1, sticky="w")
        if stacked:
            unit.grid(row=1, column=0, columnspan=2, sticky="w", padx=0)
        else:
            unit.grid(row=0, column=1, sticky="w", padx=(ARRIVAL_UNIT_GAP, 0))

    # ---- Animations & Synchronized Transitions ----------------------------

    def _apply_tier_flashing(self, card_dict, minutes_list, flash_red, flash_blue):
        """Applies synchronized fast flashing colors to arrival text and MIN label."""
        if not minutes_list:
            color = CYAN
        else:
            mins = minutes_list[0]
            if mins <= 3:
                color = flash_red
            elif mins <= 5:
                color = flash_blue
            else:
                color = CYAN

        # Tk label reconfiguration is expensive on the original Pi Zero W.
        # Most arrivals are steady, so do not redraw them 30 times per second.
        if card_dict["_tier_color"] == color:
            return
        card_dict["_tier_color"] = color
        card_dict["next"].config(fg=color)
        card_dict["next_unit"].config(fg=interpolate_color(color, CARD, UNIT_FADE))

    def _animate_led_breathing(self):
        """Pulse animation for dot rings and sharp, snappy synchronized countdown flashing."""
        CYCLE_FRAMES = 18
        self.anim_step = (self.anim_step + 1) % CYCLE_FRAMES

        raw_sine = (math.sin(math.radians(self.anim_step * 50)) + 1) / 2.0
        snappy_factor = raw_sine ** 4

        flash_red = interpolate_color(MUTED, BRIGHT_RED, snappy_factor)
        flash_blue = interpolate_color(MUTED, CYAN, snappy_factor)

        progress_outer = self.anim_step / float(CYCLE_FRAMES)
        progress_inner = (self.anim_step + (CYCLE_FRAMES // 2)) % CYCLE_FRAMES / float(CYCLE_FRAMES)

        center_x, center_y = 16, 12
        min_r, max_r = 4, 14

        # Outer Wave
        r_outer = min_r + (max_r - min_r) * progress_outer
        color_outer = interpolate_color(LIGHT_BLUE, CARD, progress_outer)
        self.live_canvas.coords(
            self.pulse_ring_outer,
            center_x - r_outer, center_y - r_outer,
            center_x + r_outer, center_y + r_outer
        )
        self.live_canvas.itemconfig(self.pulse_ring_outer, outline=color_outer)

        # Inner Wave
        r_inner = min_r + (max_r - min_r) * progress_inner
        color_inner = interpolate_color(CYAN, CARD, progress_inner)
        self.live_canvas.coords(
            self.pulse_ring_inner,
            center_x - r_inner, center_y - r_inner,
            center_x + r_inner, center_y + r_inner
        )
        self.live_canvas.itemconfig(self.pulse_ring_inner, outline=color_inner)

        # Apply synchronized colors to both North & South cards simultaneously
        self._apply_tier_flashing(self.north, self.north_minutes, flash_red, flash_blue)
        self._apply_tier_flashing(self.south, self.south_minutes, flash_red, flash_blue)

        self.after(33, self._animate_led_breathing)

    def _animate_ticker(self):
        """Run a continuous, time-based marquee at the requested 1.5x pace."""
        now = time.perf_counter()
        if self.ticker_last_frame is None:
            elapsed = 0.0
        else:
            elapsed = min(now - self.ticker_last_frame, TICKER_MAX_FRAME_SECONDS)
        self.ticker_last_frame = now

        self.ticker_x = advance_ticker(
            self.ticker_x,
            self.ticker_text_width,
            elapsed,
        )
        self.ticker_canvas.coords(
            self.ticker_text_1, self.ticker_x, self.ticker_y
        )
        self.ticker_canvas.coords(
            self.ticker_text_2,
            self.ticker_x + self.ticker_text_width,
            self.ticker_y,
        )

        self.after(TICKER_FRAME_MS, self._animate_ticker)

    def _tick_clock(self):
        now = datetime.now()
        clock_values = (
            now.strftime("%I").lstrip("0"),
            now.strftime("%M"),
            "%s %d" % (now.strftime("%A - %B"), now.day),
        )
        if getattr(self, "_clock_values", None) != clock_values:
            self._clock_values = clock_values
            self.clock_hours.config(text=clock_values[0])
            self.clock_mins.config(text=clock_values[1])
            self.date.config(text=clock_values[2])
        self._mark_alive()
        self.after(1000, self._tick_clock)

    def _get_total_net_bytes(self):
        rx_total = 0
        tx_total = 0
        try:
            with open("/proc/net/dev", "r") as f:
                lines = f.readlines()
            for line in lines[2:]:
                parts = line.strip().split(":")
                if len(parts) == 2:
                    iface = parts[0].strip()
                    if iface == "lo":
                        continue
                    data = parts[1].split()
                    if len(data) >= 9:
                        rx_total += int(data[0])
                        tx_total += int(data[8])
        except Exception:
            pass
        return rx_total, tx_total

    def _collect_system_stats(self):
        """Collect system telemetry away from Tk's animation thread."""
        stats = {}

        # 1. CPU Temperature
        try:
            if os.path.exists("/sys/class/thermal/thermal_zone0/temp"):
                with open("/sys/class/thermal/thermal_zone0/temp", "r") as f:
                    temp_c = float(f.read()) / 1000.0
                    temp_f = temp_c * 9.0 / 5.0 + 32.0
                    stats["cpu_temp"] = f"CPU Temp: {round(temp_f)}\u00b0F ({round(temp_c)}\u00b0C)"
            else:
                stats["cpu_temp"] = "CPU Temp: Normal"
        except Exception:
            stats["cpu_temp"] = "CPU Temp: N/A"

        # 2. RAM Usage
        try:
            with open("/proc/meminfo", "r") as f:
                lines = f.readlines()
            mem = {}
            for line in lines:
                parts = line.split(":")
                if len(parts) == 2:
                    mem[parts[0].strip()] = int(parts[1].strip().split()[0])
            total = mem.get("MemTotal", 0)
            available = mem.get("MemAvailable", mem.get("MemFree", 0))
            if total > 0:
                used_kb = total - available
                used_pct = round(used_kb / total * 100)
                total_mb = round(total / 1024)
                used_mb = round(used_kb / 1024)
                stats["ram"] = f"RAM: {used_mb}MB / {total_mb}MB ({used_pct}%)"
            else:
                stats["ram"] = "RAM: N/A"
        except Exception:
            stats["ram"] = "RAM: N/A"

        # 3. Disk Usage
        try:
            st = os.statvfs('/')
            total_bytes = st.f_blocks * st.f_frsize
            free_bytes = st.f_bavail * st.f_frsize
            used_bytes = total_bytes - free_bytes
            if total_bytes > 0:
                disk_pct = round(used_bytes / total_bytes * 100)
                total_gb = round(total_bytes / (1024**3), 1)
                used_gb = round(used_bytes / (1024**3), 1)
                stats["disk"] = f"Disk: {used_gb}GB / {total_gb}GB ({disk_pct}%)"
            else:
                stats["disk"] = "Disk: N/A"
        except Exception:
            stats["disk"] = "Disk: N/A"

        # 4. CPU Load Average
        try:
            if os.path.exists("/proc/loadavg"):
                with open("/proc/loadavg", "r") as f:
                    load_vals = f.read().split()[:3]
                load_str = f"Load Avg: {load_vals[0]}, {load_vals[1]}, {load_vals[2]}"
                stats["load"] = load_str
            else:
                stats["load"] = "Load Avg: N/A"
        except Exception:
            stats["load"] = "Load Avg: N/A"

        # 5. Uptime
        try:
            if os.path.exists("/proc/uptime"):
                with open("/proc/uptime", "r") as f:
                    uptime_seconds = float(f.read().split()[0])
                hours = int(uptime_seconds // 3600)
                minutes = int((uptime_seconds % 3600) // 60)
                stats["uptime"] = f"Uptime: {hours}h {minutes}m"
            else:
                stats["uptime"] = "Uptime: N/A"
        except Exception:
            stats["uptime"] = "Uptime: N/A"

        # 6. Network IP & Connection. Interface discovery starts subprocesses,
        # so cache it instead of repeating that work every five seconds.
        identity_now = time.monotonic()
        if (
            identity_now - self.network_identity_checked_at
            >= NETWORK_IDENTITY_REFRESH_SECONDS
        ):
            self.network_identity = (
                get_ip_address(),
                get_wifi_ssid(),
            )
            self.network_identity_checked_at = identity_now
        ip_addr, wifi_ssid = self.network_identity
        # The UI thread applies these values in _drain_events. Only the setup
        # hotspot exposes its password; client Wi-Fi never does.
        stats["ip"], stats["network"] = format_network_debug(
            ip_addr, wifi_ssid
        )

        # 7. Network Upload/Download Speeds
        current_rx, current_tx = self._get_total_net_bytes()
        now_time = time.time()
        time_delta = now_time - getattr(self, 'last_net_time', now_time - 5)
        if time_delta > 0:
            rx_rate = (current_rx - getattr(self, 'last_rx_bytes', current_rx)) / time_delta
            tx_rate = (current_tx - getattr(self, 'last_tx_bytes', current_tx)) / time_delta
        else:
            rx_rate = 0
            tx_rate = 0

        self.last_rx_bytes = current_rx
        self.last_tx_bytes = current_tx
        self.last_net_time = now_time

        def format_speed(bytes_sec):
            if bytes_sec > 1024 * 1024:
                return f"{bytes_sec / (1024 * 1024):.1f} MB/s"
            elif bytes_sec > 1024:
                return f"{bytes_sec / 1024:.1f} KB/s"
            else:
                return f"{int(bytes_sec)} B/s"

        stats["download"] = f"Download: {format_speed(rx_rate)}"
        stats["upload"] = f"Upload: {format_speed(tx_rate)}"

        return stats

    def refresh_system_stats(self):
        """Refresh telemetry without pausing the clock or service marquee."""
        self._background("system", self._collect_system_stats)

        self.after(SYSTEM_REFRESH_MS, self.refresh_system_stats)

    def _background(self, kind, func):
        if kind in self.background_jobs:
            return
        self.background_jobs.add(kind)

        def worker():
            try:
                self.events.put((kind, func(), None))
            except Exception as exc:
                self.events.put((kind, None, str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def refresh_trains(self):
        def fetch():
            response = self.http_sessions["trains"].get(TRAIN_URL, timeout=12)
            response.raise_for_status()
            return parse_arrivals(
                response.content,
                ROUTE_IDS,
                (NORTH_STOP_ID, SOUTH_STOP_ID),
            )
        self._background("trains", fetch)
        self.after(TRAIN_REFRESH_MS, self.refresh_trains)

    def refresh_weather(self):
        def fetch():
            try:
                response = self.http_sessions["weather"].get(
                    WEATHER_URL, timeout=12
                )
                response.raise_for_status()
                current = response.json()["current"]
                weather_code = int(current["weather_code"])
                return (
                    round(current["temperature_2m"]),
                    weather_text(weather_code),
                    round(current["wind_speed_10m"]),
                    round(current["relative_humidity_2m"]),
                    weather_code
                )
            except Exception:
                return 72, "Conditions unavailable", 5, 50, 0
        self._background("weather", fetch)
        self.after(WEATHER_REFRESH_MS, self.refresh_weather)

    def refresh_status(self):
        def fetch():
            response = self.http_sessions["status"].get(ALERT_URL, timeout=12)
            response.raise_for_status()
            feed = gtfs_realtime_pb2.FeedMessage()
            feed.ParseFromString(response.content)
            messages = []
            for entity in feed.entity:
                if not entity.HasField("alert"):
                    continue
                alert = entity.alert
                routes = {item.route_id for item in alert.informed_entity if item.route_id}
                stops = {item.stop_id for item in alert.informed_entity if item.stop_id}
                selected_stops = {STATION_ID, NORTH_STOP_ID, SOUTH_STOP_ID}
                if not routes.intersection(ROUTE_IDS) and not stops.intersection(selected_stops):
                    continue
                text = alert.header_text.translation[0].text if alert.header_text.translation else f"{SERVICE_NAME} service change"
                messages.append(text.replace("\n", " "))
            return messages
        self._background("status", fetch)
        self.after(STATUS_REFRESH_MS, self.refresh_status)

    def _apply_arrivals(self, card, times, is_north=True):
        if is_north:
            self.north_minutes = times
        else:
            self.south_minutes = times

        times_key = tuple(times)
        if card["_times"] == times_key:
            return
        card["_times"] = times_key

        for index, widgets in enumerate(card["rows"]):
            if index < len(times):
                minutes = times[index]
                text = "DUE" if minutes == 0 else str(minutes)
            else:
                text = "--" if not times and index < 2 else ""
            widgets[1].config(text=text)
            widgets[2].config(text="MIN" if text and text != "DUE" else "")
            self._layout_arrival_row(widgets)

    def _set_status(self, messages):
        has_alert = bool(messages)
        has_arrival_error = bool(self.arrival_error) and not has_alert
        color = AMBER if has_alert or has_arrival_error else GREEN
        if has_alert:
            title = spaced("SERVICE ALERT")
            main = "Service Change"
            msg_str = messages[0]
        elif has_arrival_error:
            title = spaced("LIVE DATA STATUS")
            main = "Connection Issue"
            msg_str = f"MTA arrivals unavailable. Retrying automatically. {self.arrival_error}"
        else:
            title = spaced("SERVICE STATUS")
            main = "Good Service"
            msg_str = f"{SERVICE_NAME} service is operating normally."

        formatted_str = f"{msg_str}    \u2022    "
        signature = (color, title, main, formatted_str)
        previous_signature = self._status_signature
        if signature == previous_signature:
            return
        self._status_signature = signature

        # Only the rail and the title change tone, so nothing behind the copy
        # has to be repainted when an alert arrives.
        self.status_card.set_rail(color)
        self.status_title.config(text=title, fg=color)
        self.status_main.config(text=main)

        if self.ticker_text_str != formatted_str:
            self.ticker_text_str = formatted_str
            self.ticker_canvas.itemconfig(self.ticker_text_1, text=self.ticker_text_str)
            self.ticker_canvas.itemconfig(self.ticker_text_2, text=self.ticker_text_str)
            self.ticker_x = 0
            self.ticker_last_frame = time.perf_counter()
            self.ticker_text_width = max(
                1, self.ticker_font.measure(self.ticker_text_str)
            )

    def _drain_events(self):
        while True:
            try:
                kind, value, error = self.events.get_nowait()
            except queue.Empty:
                break
            self.background_jobs.discard(kind)
            if error:
                self.footer.config(text="LAST UPDATE FAILED - RETRYING AUTOMATICALLY")
                if kind == "trains":
                    self.arrival_error = error
                    self._set_status(self.service_messages)
                continue
            if kind == "trains":
                self.arrival_error = None
                self._apply_arrivals(self.north, value[NORTH_STOP_ID], is_north=True)
                self._apply_arrivals(self.south, value[SOUTH_STOP_ID], is_north=False)
                self._set_status(self.service_messages)
                time_str = datetime.now().strftime("%I:%M %p").lstrip("0")
                updated_text = f"UPDATED AT {time_str}"
                if updated_text != self.last_updated:
                    self.last_updated = updated_text
                    self.footer.config(text=self.last_updated)
            elif kind == "weather":
                temp, condition, wind, humidity, weather_code = value
                weather_line = "%s \u2022 %s mph wind" % (condition, wind)
                weather_values = (
                    "%s\u00b0F" % temp,
                    weather_line,
                    "Humidity: %s%%" % humidity,
                )
                if weather_values != self._weather_values:
                    self._weather_values = weather_values
                    icon = self.weather_icon(weather_code, WEATHER_ICON_SIZE)
                    if icon is not None:
                        self.weather_canvas.itemconfig(self.weather_icon_item, image=icon)
                    self.weather_temp.config(text=weather_values[0])
                    self.weather_cond.config(text=weather_values[1])
                    self.weather_humidity.config(text=weather_values[2])
            elif kind == "status":
                self.service_messages = value
                self._set_status(self.service_messages)
            elif kind == "system":
                for key in self.system_label_map:
                    if self._system_values.get(key) != value[key]:
                        self._set_stat(key, value[key])
                self._system_values = value
        self.after(200, self._drain_events)


def smoke_test_ui():
    """Construct the complete layout without fullscreen mode or network work."""
    dashboard = Dashboard(start_services=False, fullscreen=False)
    dashboard.withdraw()
    dashboard.update_idletasks()
    dashboard.destroy()
    print(f"TrainUI UI smoke test passed: {SERVICE_NAME} at {STATION_NAME}")


if __name__ == "__main__":
    if "--smoke-test" in sys.argv:
        smoke_test_ui()
    else:
        Dashboard().mainloop()
