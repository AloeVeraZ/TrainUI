#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Trackside departure board for New Dorp on the Staten Island Railway."""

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

def panel_photo(image, master=None):
    # Older Pillow builds can segfault when their Tk 8 bridge is loaded by Tk 9.
    # Use Tk's native binary PPM reader there. Pi OS Tk 8 keeps the fast path.
    if tk.TkVersion >= 9:
        header = f"P6\n{image.width} {image.height}\n255\n".encode()
        pixels = image.convert("RGB").tobytes()
        return tk.PhotoImage(master=master, data=header + pixels, format="PPM")
    return ImageTk.PhotoImage(image, master=master)


# The bar is beside New Dorp. Never read a legacy station selection here.
ROUTE_IDS = frozenset({"SI"})
ROUTE_BADGE = "SIR"
ROUTE_COLOR = "#08179C"
ROUTE_TEXT_COLOR = "#FFFFFF"
SERVICE_NAME = "Staten Island Railway"
STATION_NAME = "New Dorp"
STATION_SUBTITLE = SERVICE_NAME
NORTH_STOP_ID, SOUTH_STOP_ID = "S22N", "S22S"
NORTH_DIRECTION_LABEL, SOUTH_DIRECTION_LABEL = "St. George", "Tottenville"
LATITUDE, LONGITUDE = 40.57348, -74.11721
TRAIN_URL = "https://api-endpoint.mta.info/Dataservice/mtagtfsfeeds/nyct%2Fgtfs-si"
WEATHER_URL = (
    "https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s"
    "&daily=weather_code,temperature_2m_max,temperature_2m_min"
    "&forecast_days=5"
    "&temperature_unit=fahrenheit&timezone=America%%2FNew_York"
    % (LATITUDE, LONGITUDE)
)
TRAIN_REFRESH_MS = 30_000
WEATHER_REFRESH_MS = 10 * 60_000
SYSTEM_REFRESH_MS = 5_000
NETWORK_IDENTITY_REFRESH_SECONDS = 60
HEARTBEAT_INTERVAL_SECONDS = 5

WIFI_SETUP_SSID = "TrainUI-TS"
WIFI_SETUP_PASSWORD = "TRAINUI1"
WIFI_SETUP_URL = "http://10.42.0.1"
WIFI_SETUP_PROFILE = "TrainUI-Trackside-Setup"

# ---- Palette & Geometry Constants ---------------------------------------
# Use the XL palette with flat surfaces and restrained accents for the bar.
BG = "#0b111b"
APPROACH_FILL = "#0d292b"
GLASS_CARD = BG
GLASS_BORDER = BG
SEPARATOR = "#304053"
WHITE = "#f6f8fc"
MUTED = "#b6c6d9"
DIM = "#92a7be"
MINT = "#61e9c4"
AMBER = "#ffbf6a"
RAIN = "#8abbd6"
CARD_RADIUS = 14
CARD_RAIL_WIDTH = 5
WEATHER_ICON_SIZE = 28
# MIN keeps the size of its countdown but steps back in tone, so the number
# reads first from across a room.
UNIT_FADE = 0.32

# Uniform Separation Gap
GAP = 9
SYSTEM_PANEL_PADDING_Y = 10
SYSTEM_STAT_FONT_SIZE = 10
SYSTEM_STAT_GAP = 1
SYSTEM_STAT_COLUMNS = 2
SYSTEM_STAT_COLUMN_GAP = 16

# Trackside is designed to be read across a room.
TRACKSIDE_CLOCK_SIZE = 82
TRACKSIDE_DATE_SIZE = 20
TRACKSIDE_PRIMARY_TIME_SIZE = 56
TRACKSIDE_SECONDARY_TIME_SIZE = 34
TRACKSIDE_PRIMARY_UNIT_SIZE = 56
TRACKSIDE_SECONDARY_UNIT_SIZE = 34
TRACKSIDE_SYSTEM_FONT_SIZE = 10
# Space between a countdown and its MIN label, and the widest countdown the
# feed produces, which the MIN labels are aligned against.
WIDEST_COUNTDOWN = "120"
ARRIVAL_UNIT_GAP = 12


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


def format_long_date(value):
    """Return a readable date with an ordinal day (for example, September 4th)."""
    day = value.day
    if 10 <= day % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    return f"{value.strftime('%A')} - {value.strftime('%B')} {day}{suffix}"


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
            stroke(x + 5, 68, x - 3, 68 + length, RAIN, width=6)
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


def render_card_surface(width, height, radius, fill, border, backdrop, rail=None):
    """A flat face and fine border keep the background continuous behind opaque labels."""
    outer = rounded_alpha(width, height, radius)
    inner = Image.new("L", (width, height), 0)
    inner.paste(rounded_alpha(width - 2, height - 2, max(0, radius - 1)), (1, 1))

    face = Image.new("RGB", (width, height), fill)
    if rail:
        rail_mask = Image.new("L", (width, height), 0)
        rail_mask.paste(inner.crop((0, 0, CARD_RAIL_WIDTH, height)), (0, 0))
        face.paste(Image.new("RGB", (width, height), rail), (0, 0), rail_mask)

    card = Image.new("RGB", (width, height), backdrop)
    card.paste(face, (0, 0), outer)
    card.paste(
        Image.new("RGB", (width, height), border),
        (0, 0),
        ImageChops.subtract(outer, inner),
    )
    return card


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


ALERT_URL = "https://api-endpoint.mta.info/Dataservice/mtagtfsfeeds/camsys%2Fall-alerts"
STATION_ID = "S22"


# Included in the dashboard script so existing updaters can install it in one release.
SERVICE_TTL = 900
SERVICE_SCOPE = [sorted(ROUTE_IDS), STATION_ID, NORTH_STOP_ID, SOUTH_STOP_ID]
SERVICE_FILE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "trainui-trackside" / "service.json"


def alerts(content, now):
    feed = gtfs_realtime_pb2.FeedMessage.FromString(content)
    stamp = feed.header.timestamp
    if (not feed.IsInitialized() or not stamp or stamp > now + 90
            or feed.header.incrementality != feed.header.FULL_DATASET):
        raise ValueError("Invalid service snapshot")
    # A delayed response can still tell us what was in effect when it was issued.
    at = stamp if now-stamp >= SERVICE_TTL else now
    messages = []
    for entity in feed.entity:
        if entity.is_deleted or not entity.HasField("alert"):
            continue
        alert = entity.alert
        if alert.active_period and not any(
            p.start <= at and (not p.end or p.end > at) for p in alert.active_period
        ):
            continue
        if not any(
            i.route_id in ROUTE_IDS or i.stop_id in (NORTH_STOP_ID, SOUTH_STOP_ID, STATION_ID)
            for i in alert.informed_entity
        ):
            continue
        translations = alert.header_text.translation
        text = next(
            (t.text for t in translations if t.language in ("en", "")),
            translations[0].text if translations else f"{SERVICE_NAME} service change",
        )
        messages.append(" ".join(text.split()) or f"{SERVICE_NAME} service change")
    return stamp, tuple(dict.fromkeys(messages))


class ServiceHistory:
    """Keep the original feed time, including for an explicit all-clear."""

    def __init__(self, path=None):
        self.path = path
        self.snapshot = (0, None)
        self.confirmed = False
        if path is None:
            return
        try:
            scope, stamp, messages = json.loads(path.read_text())
            if (scope == SERVICE_SCOPE and type(stamp) is int and 0 < stamp <= time.time()+90
                    and isinstance(messages, list) and all(isinstance(m,str) for m in messages)):
                self.snapshot = (stamp,tuple(messages))
        except (OSError, ValueError, TypeError):
            pass

    def update(self, value, now):
        self.confirmed = False
        if not value:
            return
        stamp, messages = value
        if not 0 < stamp <= now + 90 or stamp < self.snapshot[0]:
            return
        self.confirmed = now-stamp < SERVICE_TTL
        if value == self.snapshot or (not self.confirmed and stamp == self.snapshot[0]):
            return
        self.snapshot = value
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps([SERVICE_SCOPE, stamp, messages]))
            temp.replace(self.path)
        except OSError:
            # An unwritable SD card must not prevent in-memory recovery.
            pass

    def last_known(self, now):
        stamp, messages = self.snapshot
        if messages is None or (self.confirmed and -90 <= now-stamp < SERVICE_TTL):
            return None
        dt = datetime.fromtimestamp(stamp)
        date = dt.strftime("%b %d" if dt.year == datetime.fromtimestamp(now).year else "%b %d %Y")
        return date + ", " + dt.strftime("%I:%M %p").lstrip("0")



def parse_arrivals(content, route_ids, stop_ids, now=None, *, with_trips=False):
    """Extract the next three arrivals for configured stops from an MTA feed."""
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(content)
    current_time = int(time.time()) if now is None else int(now)
    if not feed.IsInitialized() or not -90 <= current_time - feed.header.timestamp < 120:
        raise ValueError("Stale or invalid arrivals")
    result = {stop_id: [] for stop_id in stop_ids}
    leaders = {}
    for entity in feed.entity:
        if entity.is_deleted or not entity.HasField("trip_update"):
            continue
        trip = entity.trip_update.trip
        if trip.route_id not in route_ids or trip.schedule_relationship == trip.CANCELED:
            continue
        for stop in entity.trip_update.stop_time_update:
            if stop.stop_id not in result or stop.schedule_relationship in (stop.SKIPPED, stop.NO_DATA):
                continue
            event = stop.arrival if stop.arrival.time else stop.departure
            stamp = event.time
            if stamp >= current_time - 20:
                result[stop.stop_id].append(max(0, (stamp - current_time + 30) // 60))
                if stop.stop_id not in leaders or stamp < leaders[stop.stop_id][0]:
                    delay = event.delay if event.HasField("delay") else entity.trip_update.delay
                    leaders[stop.stop_id] = (stamp, delay >= 60, trip.trip_id)
    times = {key: sorted(set(value))[:3] for key, value in result.items()}
    return (times, leaders) if with_trips else times


class MiniTrain(tk.Canvas):
    """A small overlay on the existing separator. It never requests layout space."""
    WIDTH = 46

    def __init__(self, parent, divider):
        super().__init__(parent, height=8, width=self.WIDTH, bg=GLASS_CARD, highlightthickness=0)
        self.divider = divider
        self.trip = self.x = self.exit_start = None
        self.docked = False
        for left in (0, 16, 32):
            self.create_rectangle(left, 0, left + 14, 7, fill="#cedce9", outline="")
            for offset in (2, 6, 10):
                self.create_rectangle(left+offset, 2, left+offset+3, 4, fill="#293e52", outline="")
            self.create_rectangle(left, 5, left+14, 7, fill=MINT, outline="")
            for offset in (2, 10):
                self.create_rectangle(left+offset, 7, left+offset+2, 8, fill=MUTED, outline="")

    def show_trip(self, trip):
        if trip is None:
            self.exit_start = self.x = None
            self.place_forget()
        elif self.trip and trip[2] != self.trip[2]:
            if self.docked and self.x is not None:
                self.exit_start = time.monotonic()
                self.exit_x = self.x
            self.x = None
        self.trip = trip
        self.docked = False
        self.draw_train()

    def draw_train(self):
        width = self.divider.winfo_width()
        if self.trip is None or width < self.WIDTH:
            return
        if self.exit_start is not None:
            progress = (time.monotonic()-self.exit_start)/1.2
            if progress < 1:
                self.place(in_=self.divider, x=round(self.exit_x+(width-self.exit_x)*progress**2), y=-8)
                return
            self.exit_start = None
        stamp, delayed, _ = self.trip
        seconds = stamp - int(time.time())
        if seconds >= 330 or seconds < -20:
            self.place_forget()
            return
        end = width - self.WIDTH
        target = round(end*min(1,(330-seconds)/301))
        if self.x is None:
            self.x = target
        elif not delayed:
            self.x = min(end, max(self.x, min(self.x+2,target)))
        self.docked = seconds < 30
        self.place(in_=self.divider, x=self.x, y=-8)



class RoundedCard(tk.Canvas):
    """A card surface whose corners, border and rail are drawn by Pillow.

    Tk can only draw aliased polygons, and jagged corners are the single
    clearest tell of a homemade interface. Pillow renders the chrome into one
    image that Tk then blits, which is both better looking and cheaper to paint
    than a pile of canvas items. The work happens on resize, never per frame.
    """

    def __init__(self, parent, bg=BG, border_color=BG, radius=CARD_RADIUS,
                 rail=None, **kwargs):
        super().__init__(parent, bg=parent.cget("bg"), highlightthickness=0,
                         bd=0, **kwargs)
        self.bg_color = bg
        self.border_color = border_color
        self.rail_color = rail
        self.radius = radius
        self.rule = None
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
        if self.bg_color == self.cget("bg") and not self.rail_color:
            self.delete("card_bg")
            self._surface = self._surface_item = None
            if self.rule:
                y = height - 2 if self.rule == "bottom" else 0
                self.create_line(14,y,width-14,y,fill=WHITE if y else SEPARATOR,
                                 width=2 if y else 1,tags="card_bg")
            return

        if Image is None:
            self._draw_without_pillow(width, height)
            return

        image = render_card_surface(
            width, height, self.radius, self.bg_color, self.border_color,
            self.cget("bg"), self.rail_color,
        )
        # The PhotoImage has to stay referenced or Tk renders an empty canvas.
        self._surface = panel_photo(image)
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
        # Type that is measured up front has to be measured against the panel
        # the board will really run on, not the desktop that happens to host it.
        self.layout_width = int(geometry.split("x", 1)[0]) if geometry else self.winfo_screenwidth()
        if fullscreen:
            self.overrideredirect(True)
            self.attributes("-fullscreen", True)

        self.events = queue.Queue()
        self.background_jobs = set()
        self.service = ServiceHistory(SERVICE_FILE if start_services else None)
        self.last_updated = "UPDATING..."
        self.arrival_time = None
        self.arrival_error = None
        self._system_values = {}
        self._weather_values = None
        self.http_sessions = {}
        self.heartbeat_path = os.environ.get("TRAINUI_HEARTBEAT_FILE")
        self._last_heartbeat = 0.0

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
                session.headers.update({"User-Agent": "TrainUI-XL-Trackside/1.0"})

            # Keep the clock and background fetches independent.
            self._tick_clock()
            self._drain_events()
            self.refresh_trains()
            self.after(1000, self._move_trains)
            # Spread CPU, TLS, and protobuf work across separate moments. On the
            # single-core Pi Zero W, starting every job together causes a short
            # but visible delay.
            self.after(1_000, self.refresh_system_stats)
            self.after(2_500, self.refresh_weather)
            self.after(5_000, self.refresh_service)

    def label(self, parent, text="", size=14, color=WHITE, weight="normal", **kwargs):
        # Card padding already supplies the breathing room. Tk's own label
        # border and padding would otherwise cost several forecast rows on the
        # portrait panel.
        kwargs.setdefault("borderwidth", 0)
        kwargs.setdefault("padx", 0)
        kwargs.setdefault("pady", 0)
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
        label = self.label(
            parent, text, size, color, weight, width=1,
            wraplength=max(100, self.layout_width - 72), **kwargs
        )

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
            cell, caption, TRACKSIDE_SYSTEM_FONT_SIZE, DIM, "bold", anchor="w",
        )
        caption_label.pack(side="left")
        value_label = self.wrapping_label(
            cell, value, TRACKSIDE_SYSTEM_FONT_SIZE, WHITE, "bold",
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

    def badge_disc(self, size, color, backdrop=BG):
        """One anti-aliased route bullet, shared by both departure cards."""
        if Image is None:
            return None
        key = ("disc", size, color, backdrop)
        disc = self._icon_cache.get(key)
        if disc is None:
            disc = self._icon_cache[key] = panel_photo(
                render_disc(size, color, backdrop)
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
            icon = self._icon_cache[key] = panel_photo(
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
        root.grid_rowconfigure(1, weight=0)  # Departures
        root.grid_rowconfigure(2, weight=1)  # Five-day weather gets spare height
        root.grid_rowconfigure(3, weight=0)  # Compact system health
        root.grid_rowconfigure(4, weight=0)  # Footer

        # ---------------- 1. Connected Top Hero Header (Row 0) ----------------
        hero = self.card(root, GLASS_CARD)
        hero.rule = "bottom"
        hero.grid(row=0, column=0, columnspan=2, sticky="nsew", pady=(0, GAP))
        # The clock keeps exactly the width it measures and the station block
        # takes the remainder. Giving each its own row reads well but costs more
        # height than a 600 pixel panel has to spare, so they share one.
        hero.grid_columnconfigure(0, weight=0)
        hero.grid_columnconfigure(1, weight=1)

        hero_left = tk.Frame(hero, bg=GLASS_CARD)
        hero_left.grid(row=0, column=0, sticky="nw", padx=(14, 10), pady=(9, 0))

        live_frame = tk.Frame(hero_left, bg=GLASS_CARD)
        live_frame.pack(anchor="w")

        self.live_canvas = tk.Canvas(live_frame, width=32, height=24, bg=GLASS_CARD, highlightthickness=0)
        self.live_canvas.pack(side="left")

        self.live_core = self.live_canvas.create_oval(12, 8, 20, 16, fill=DIM, outline="")
        self.live = self.label(live_frame, spaced("SYNC"), 11, DIM, "bold")
        self.live.pack(side="left")

        clock_width = max(220, self.layout_width * 3 // 5 - 72)
        # The frame follows the digits rather than clamping them, so no part of
        # the hour or the minutes can be cut off.
        clock_frame = tk.Frame(hero_left, bg=GLASS_CARD)
        clock_frame.pack(anchor="w", pady=(1, 0))

        colon_width = max(20, TRACKSIDE_CLOCK_SIZE // 2)
        digit_width = max(72, (clock_width - colon_width - 8) // 2)
        clock_size = self.fitted_font_size(
            "88", digit_width, TRACKSIDE_CLOCK_SIZE, 48,
        )
        self.clock_hours = self.label(clock_frame, "--", clock_size, WHITE, "bold")
        self.clock_hours.pack(side="left")

        clock_font = self.sized_font(clock_size)
        colon_height = clock_font.metrics("linespace") + 4
        colon_width = max(16, clock_font.measure(":"))
        self.colon_canvas = tk.Canvas(clock_frame, width=colon_width, height=colon_height, bg=GLASS_CARD, highlightthickness=0)
        self.colon_canvas.pack(side="left", padx=2)
        dot = max(7, clock_size // 10)
        center_x = colon_width // 2
        self.colon_canvas.create_oval(center_x - dot // 2, colon_height // 3 - dot // 2,
                                      center_x + dot // 2, colon_height // 3 + dot // 2,
                                      fill=WHITE, outline="")
        self.colon_canvas.create_oval(center_x - dot // 2, colon_height * 2 // 3 - dot // 2,
                                      center_x + dot // 2, colon_height * 2 // 3 + dot // 2,
                                      fill=WHITE, outline="")

        self.clock_mins = self.label(clock_frame, "--", clock_size, WHITE, "bold")
        self.clock_mins.pack(side="left")

        hero_right = tk.Frame(hero, bg=GLASS_CARD)
        # "new" so the frame fills the column; the copy is right-aligned by its
        # own anchor, not by refusing the width.
        hero_right.grid(row=0, column=1, sticky="new", padx=(8, 14), pady=(9, 0))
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
            row=1, column=0, columnspan=2, sticky="ew", padx=14, pady=(7, 6),
        )
        self.date = self.wrapping_label(hero, "", TRACKSIDE_DATE_SIZE, MUTED, "bold")
        self.date.grid(row=2, column=0, columnspan=2, sticky="ew", padx=14, pady=(0, 9))

        # ---------------- 2. Train Departures Section (Row 1) ----------------
        self.north = self._departure_card(root, 0, NORTH_DIRECTION_LABEL, row=1)
        self.south = self._departure_card(root, 1, SOUTH_DIRECTION_LABEL, row=1)

        # ---------------- 3. Five-day Weather Forecast (Row 2) ----------------
        self.weather_card = self.card(root, GLASS_CARD, GLASS_BORDER)
        self.weather_card.rule = "top"
        self.weather_card.grid(row=2, column=0, columnspan=2, sticky="nsew", pady=(0, GAP))
        weather_inner = tk.Frame(self.weather_card, bg=GLASS_CARD)
        weather_inner.pack(fill="both", expand=True, padx=14, pady=8)
        self.weather_heading = self.wrapping_label(weather_inner, spaced("WEATHER — 5 DAY FORECAST"), 18, DIM, "bold")
        self.weather_heading.pack(fill="x", pady=(0, 4))
        self.forecast_rows = []
        day_font = tkfont.Font(self, family="DejaVu Sans", size=18, weight="bold")
        day_width = day_font.measure("Wed")
        for _index in range(5):
            row_frame = tk.Frame(weather_inner, bg=GLASS_CARD)
            row_frame.pack(fill="x", expand=True, pady=2)
            # The day and the temperature keep the width they measure; the
            # condition takes the rest and wraps inside it.
            row_frame.grid_columnconfigure(2, weight=1)
            row_frame.grid_columnconfigure(1, minsize=day_width)
            icon_canvas = tk.Canvas(
                row_frame, width=WEATHER_ICON_SIZE, height=WEATHER_ICON_SIZE,
                bg=GLASS_CARD, highlightthickness=0,
            )
            icon_canvas.grid(row=0, column=0, sticky="nw", padx=(0, 8))
            icon_canvas.item = icon_canvas.create_image(0, 0, anchor="nw")
            day_label = self.label(row_frame, "---", 18, WHITE, "bold", anchor="w")
            day_label.grid(row=0, column=1, sticky="nw")
            condition_label = self.wrapping_label(row_frame, "Loading...", 14, MUTED, "bold")
            condition_label.grid(row=0, column=2, sticky="new", padx=(10, 6))
            temperature_label = self.label(row_frame, "-- / --°F", 20, WHITE, "bold", anchor="e")
            temperature_label.grid(row=0, column=3, sticky="ne")
            self.forecast_rows.append(
                (day_label, condition_label, temperature_label, icon_canvas)
            )

        # ---------------- 4. Compact System Health (Row 3) ----------------
        self.sys_card = self.card(root, GLASS_CARD)
        self.sys_card.rule = "top"
        self.sys_card.grid(
            row=3, column=0, columnspan=2,
            sticky="nsew", pady=(0, GAP)
        )

        sys_inner = tk.Frame(self.sys_card, bg=GLASS_CARD)
        self.sys_inner = sys_inner
        sys_inner.pack(
            fill="both", expand=True,
            padx=22, pady=SYSTEM_PANEL_PADDING_Y,
        )

        self.label(
            sys_inner, spaced("SYSTEM HEALTH"), TRACKSIDE_SYSTEM_FONT_SIZE, MUTED, "bold"
        ).pack(anchor="w", pady=(0, 6))

        stats_wrapper = tk.Frame(sys_inner, bg=GLASS_CARD)
        stats_wrapper.pack(fill="x", anchor="nw")

        self.cpu_temp_label = self._stat_cell(stats_wrapper, "CPU Temp: --\u00b0F")
        self.uptime_label = self._stat_cell(stats_wrapper, "Uptime: --")
        self.ip_label = self._stat_cell(stats_wrapper, "IP: --")
        self.net_label = self._stat_cell(stats_wrapper, "Connection: --")

        stat_labels = [
            self.cpu_temp_label, self.uptime_label, self.ip_label, self.net_label,
        ]
        self.system_stat_labels = stat_labels
        self.system_label_map = {
            "cpu_temp": self.cpu_temp_label,
            "uptime": self.uptime_label,
            "ip": self.ip_label,
            "network": self.net_label,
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

        # ---------------- 5. Footer Line (Row 4) ----------------
        self.footer = self.wrapping_label(
            root, spaced(self.last_updated), 10, DIM, "bold",
        )
        self.footer.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(0, 0))

    def _departure_card(self, parent, column, destination, row=0):
        left_pad = 0 if column == 0 else GAP // 2
        right_pad = GAP // 2 if column == 0 else 0

        frame = self.card(parent, GLASS_CARD)
        frame.grid(
            row=row, column=column, sticky="nsew",
            padx=(left_pad, right_pad), pady=(0, GAP)
        )

        top = tk.Frame(frame, bg=GLASS_CARD)
        top.pack(fill="x", padx=10, pady=(8, 2))
        top.grid_columnconfigure(1, weight=1)

        badge = tk.Canvas(top, width=36, height=36, bg=GLASS_CARD, highlightthickness=0)
        badge.grid(row=0, column=0, sticky="nw")
        disc = self.badge_disc(32, ROUTE_COLOR)
        if disc is None:
            badge.create_oval(2, 2, 34, 34, fill=ROUTE_COLOR, outline="")
        else:
            badge.create_image(2, 2, anchor="nw", image=disc, tags="badge")
        badge_size = self.fitted_font_size(ROUTE_BADGE, 27, 17, 8)
        badge.create_text(
            18, 18, text=ROUTE_BADGE, fill=ROUTE_TEXT_COLOR,
            font=("DejaVu Sans", badge_size, "bold"),
        )

        direction = self.wrapping_label(
            top, destination, 20, WHITE, "bold", min_size=13,
        )
        direction.grid(row=0, column=1, sticky="new", padx=(8, 0))

        timetable = tk.Frame(frame, bg=GLASS_CARD)
        timetable.pack(fill="both", expand=True, padx=10, pady=(2, 8))

        available_width = max(180, self.layout_width // 2 - 44)
        # DUE is never shown beside MIN, so the widest line that has to fit is
        # the longest countdown plus its unit.
        widest_line = WIDEST_COUNTDOWN + " MIN"
        primary_size = self.fitted_font_size(
            widest_line, available_width - 12,
            TRACKSIDE_PRIMARY_TIME_SIZE, 32,
        )
        secondary_size = self.fitted_font_size(
            widest_line, available_width - 12,
            TRACKSIDE_SECONDARY_TIME_SIZE, 22,
        )

        rows = []
        for index, (size, color) in enumerate((
            (primary_size, WHITE), (secondary_size, MUTED), (secondary_size, MUTED),
        )):
            if index == 1:
                divider = tk.Frame(timetable, bg=SEPARATOR, height=1)
                divider.pack(fill="x", pady=(4, 5))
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
                arrival_row, "MIN", size, interpolate_color(color, BG, UNIT_FADE),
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
            "train": MiniTrain(timetable, divider),
            "panel": frame,
            "badge": badge,
            "direction": direction,
            "next": rows[0][1],
            "next_unit": rows[0][2],
            "second": rows[1][1],
            "second_unit": rows[1][2],
            "third": rows[2][1],
            "third_unit": rows[2][2],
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

    def _set_feed_status(self, text, color):
        """Keep the status dot and label in sync without a repeating animation."""
        self.live.config(text=spaced(text), fg=color)
        self.live_canvas.itemconfig(self.live_core, fill=color)

    def _tick_clock(self):
        now = datetime.now()
        clock_values = (
            now.strftime("%I").lstrip("0"),
            now.strftime("%M"),
            format_long_date(now),
        )
        if getattr(self, "_clock_values", None) != clock_values:
            self._clock_values = clock_values
            self.clock_hours.config(text=clock_values[0])
            self.clock_mins.config(text=clock_values[1])
            self.date.config(text=clock_values[2])
        self._service_footer()
        self._mark_alive()
        self.after(1000, self._tick_clock)

    def _collect_system_stats(self):
        """Collect only the compact Trackside telemetry shown on screen."""
        stats = {}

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

        # Interface discovery starts subprocesses, so cache it.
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

        return stats

    def refresh_system_stats(self):
        """Refresh telemetry without pausing the clock or departures."""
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

    def _move_trains(self):
        interval = 1000
        if self.winfo_ismapped() and not os.path.exists("/run/trainui-trackside/display-sleep-v2"):
            for card in (self.north, self.south):
                train = card["train"]
                train.draw_train()
                if train.exit_start is not None:
                    interval = 70
                elif train.trip and interval > 500:
                    interval = 500
        self.after(interval, self._move_trains)

    def refresh_trains(self):
        def fetch():
            response = self.http_sessions["trains"].get(TRAIN_URL, timeout=12)
            response.raise_for_status()
            return parse_arrivals(
                response.content,
                ROUTE_IDS,
                (NORTH_STOP_ID, SOUTH_STOP_ID), with_trips=True,
            )
        self._background("trains", fetch)
        self.after(TRAIN_REFRESH_MS, self.refresh_trains)

    def refresh_service(self):
        def fetch():
            response = self.http_sessions["status"].get(ALERT_URL, timeout=12)
            response.raise_for_status()
            return alerts(response.content, time.time())
        self._background("status", fetch)

    def _service_footer(self):
        """Use the existing single line. The header dot tracks arrivals only."""
        stamp, messages = self.service.snapshot
        saved = self.service.last_known(time.time())
        if messages is None:
            text = "UPDATED AT " + self.arrival_time if self.arrival_time else "CHECKING SERVICE"
        else:
            summary = "GOOD SERVICE"
            if messages:
                summary = "DELAYS" if any("delay" in m.lower() for m in messages) else "SERVICE ALERT"
            when = saved or datetime.fromtimestamp(stamp).strftime("%I:%M %p").lstrip("0")
            prefix = "LAST KNOWN " if saved else ""
            text = f"{prefix}SIR {summary}   ·   UPDATED {when.upper()}"
        if self.arrival_error:
            text = "ARRIVALS OFFLINE   ·   " + text.replace("UPDATED ", "").replace("LAST KNOWN ", "LAST ")
        if text != self.last_updated:
            self.last_updated = text
            self.footer.config(text=text, fg=AMBER if saved or messages or self.arrival_error else DIM)

    def refresh_weather(self):
        def fetch():
            try:
                response = self.http_sessions["weather"].get(
                    WEATHER_URL, timeout=12
                )
                response.raise_for_status()
                daily = response.json()["daily"]
                forecast = []
                for index, date_value in enumerate(daily["time"][:5]):
                    weather_code = int(daily["weather_code"][index])
                    day = datetime.strptime(date_value, "%Y-%m-%d").strftime("%a")
                    forecast.append((
                        day,
                        weather_text(weather_code),
                        round(daily["temperature_2m_max"][index]),
                        round(daily["temperature_2m_min"][index]),
                        weather_code,
                    ))
                return forecast
            except Exception:
                return [("---", "Conditions unavailable", "--", "--", 0)] * 5
        self._background("weather", fetch)
        self.after(WEATHER_REFRESH_MS, self.refresh_weather)

    def _highlight(self, card, approaching):
        """Change only the paint, keeping every measured text and grid position."""
        panel = card["panel"]
        fill = APPROACH_FILL if approaching else BG
        if panel.bg_color == fill:
            return
        panel.border_color = fill
        panel.config(bg=fill)
        pending = panel.winfo_children()
        while pending:
            child = pending.pop()
            if child is not card["train"].divider:
                child.configure(bg=fill)
            pending.extend(child.winfo_children())
        disc = self.badge_disc(32, ROUTE_COLOR, fill)
        if disc is not None:
            card["badge"].itemconfigure("badge", image=disc)

    def _apply_arrivals(self, card, times, is_north=True):
        times_key = tuple(times)
        if card["_times"] == times_key:
            return
        card["_times"] = times_key
        self._highlight(card, bool(times) and times[0] <= 2)
        # Keep the next departure prominent from across the room. Only
        # approaching trains get the XL mint accent. Empty rows stay neutral.
        color = DIM if not times else MINT if times[0] <= 5 else WHITE
        card["next"].config(fg=color)
        card["next_unit"].config(fg=interpolate_color(color, card["panel"].bg_color, UNIT_FADE))

        for index, widgets in enumerate(card["rows"]):
            if index < len(times):
                minutes = times[index]
                text = "DUE" if minutes == 0 else str(minutes)
            else:
                text = "--" if not times and index < 2 else ""
            widgets[1].config(text=text)
            widgets[2].config(text="MIN" if text and text != "DUE" else "")
            self._layout_arrival_row(widgets)

    def _drain_events(self):
        while True:
            try:
                kind, value, error = self.events.get_nowait()
            except queue.Empty:
                break
            self.background_jobs.discard(kind)
            if kind == "status":
                self.service.update(None if error else value, time.time())
                self._service_footer()
                self.after(180_000 if self.service.confirmed else 60_000, self.refresh_service)
                continue
            if error:
                if kind == "trains":
                    self._set_feed_status("OFFLINE", AMBER)
                    self.arrival_error = error
                    self._service_footer()
                    self.north["train"].show_trip(None)
                    self.south["train"].show_trip(None)
                    self._apply_arrivals(self.north, [], is_north=True)
                    self._apply_arrivals(self.south, [], is_north=False)
                continue
            if kind == "trains":
                self._set_feed_status("LIVE", MINT)
                self.arrival_error = None
                value, leaders = value if isinstance(value,tuple) else (value,{})
                self.north["train"].show_trip(leaders.get(NORTH_STOP_ID))
                self.south["train"].show_trip(leaders.get(SOUTH_STOP_ID))
                self._apply_arrivals(self.north, value[NORTH_STOP_ID], is_north=True)
                self._apply_arrivals(self.south, value[SOUTH_STOP_ID], is_north=False)
                self.arrival_time = datetime.now().strftime("%I:%M %p").lstrip("0")
                self._service_footer()
            elif kind == "weather":
                if value != self._weather_values:
                    self._weather_values = value
                    for row_widgets, forecast in zip(self.forecast_rows, value):
                        day_label, condition_label, temperature_label, icon_canvas = row_widgets
                        day, condition, high, low, weather_code = forecast
                        condition_label.config(text=condition)
                        icon = self.weather_icon(weather_code, WEATHER_ICON_SIZE)
                        if icon is not None:
                            icon_canvas.itemconfig(icon_canvas.item, image=icon)
                        temperature_label.config(text=f"{high} / {low}\u00b0F")
                        day_label.config(text=day)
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
