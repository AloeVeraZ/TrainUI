"""Configurable NYC subway/SIR departure board with a low-power background."""

import json
import os
import queue
import shutil
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
import traceback
from datetime import datetime
from pathlib import Path

from PIL import ImageTk

import board


def panel_photo(image, master=None):
    # Older Pillow builds can segfault when their Tk 8 bridge is loaded by Tk 9.
    # Use Tk's native binary PPM reader there. Pi OS Tk 8 keeps the fast path.
    if tk.TkVersion >= 9:
        header = f"P6\n{image.width} {image.height}\n255\n".encode()
        pixels = image.convert("RGB").tobytes()
        return tk.PhotoImage(master=master, data=header + pixels, format="PPM")
    return ImageTk.PhotoImage(image, master=master)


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
            "route_id",
            "route_ids",
            "badge",
            "service_name",
            "route_color",
            "route_text_color",
            "feed_url",
            "station_id",
            "station_name",
            "borough",
            "directions",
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
STOPS = (NORTH_STOP_ID, SOUTH_STOP_ID)
LOCATIONS = json.loads(Path(__file__).with_name("stations.json").read_text())
LATITUDE, LONGITUDE = LOCATIONS.get(STATION_ID, (40.5749, -73.9859))
# Overrides stay on this device even when the installer refreshes its station.
WEATHER_CONFIG = (
    Path(os.environ.get("TRAINUI_CONFIG", "~/.config/trainui/config.json"))
    .expanduser()
    .with_name("weather.json")
)
try:
    location = json.loads(WEATHER_CONFIG.read_text())
    lat, lon = float(location["latitude"]), float(location["longitude"])
    if abs(lat) <= 90 and abs(lon) <= 180:
        LATITUDE, LONGITUDE = lat, lon
except (ValueError, KeyError, OSError, TypeError):
    pass

TRAIN_URL = TRAINUI_CONFIG["feed_url"]
ALERT_URL = "https://api-endpoint.mta.info/Dataservice/mtagtfsfeeds/camsys%2Fall-alerts"
WEATHER_URL = (
    f"https://api.open-meteo.com/v1/forecast?latitude={LATITUDE}&longitude={LONGITUDE}"
    "&current=temperature_2m,weather_code,wind_speed_10m,relative_humidity_2m,is_day"
    "&temperature_unit=fahrenheit&wind_speed_unit=mph&timezone=auto"
    "&daily=sunrise,sunset&forecast_days=1&timeformat=unixtime"
)
HEARTBEAT_INTERVAL_SECONDS = 5
TRAIN_TTL = 120
REFRESH = {"trains": 30, "weather": 600, "status": 180, "system": 60}

WIFI_SETUP_SSID = "TrainUI"
WIFI_SETUP_PASSWORD = "TRAINUI1"
WIFI_SETUP_URL = "http://10.42.0.1"
WIFI_SETUP_PROFILE = "TrainUI-Setup"


# ---- Palette & Geometry Constants ---------------------------------------
def weather_text(code):
    """Turn Open-Meteo WMO weather code into a short readable phrase."""
    names = {
        0: "Clear",
        1: "Mostly clear",
        2: "Partly cloudy",
        3: "Overcast",
        45: "Foggy",
        48: "Freezing fog",
        51: "Light drizzle",
        53: "Drizzle",
        55: "Heavy drizzle",
        56: "Freezing drizzle",
        57: "Heavy freezing drizzle",
        61: "Light rain",
        63: "Rain",
        65: "Heavy rain",
        66: "Freezing rain",
        67: "Heavy freezing rain",
        71: "Light snow",
        73: "Snow",
        75: "Heavy snow",
        77: "Snow grains",
        80: "Rain showers",
        81: "Rain showers",
        82: "Heavy showers",
        85: "Snow showers",
        86: "Heavy snow showers",
        95: "Thunderstorms",
        96: "Thunderstorms with hail",
        99: "Severe thunderstorms with hail",
    }
    return names.get(code, "Conditions unavailable")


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


def get_ip_address():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return "N/A"


def get_wifi_ssid():
    if shutil.which("iwgetid"):
        try:
            res = subprocess.run(
                ["iwgetid", "-r"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass

    if shutil.which("nmcli"):
        try:
            active = subprocess.run(
                ["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show", "--active"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            if active.returncode == 0:
                for line in active.stdout.splitlines():
                    if line.startswith(f"{WIFI_SETUP_PROFILE}:"):
                        return WIFI_SETUP_SSID

            res = subprocess.run(
                ["nmcli", "-t", "-f", "ACTIVE,SSID", "dev", "wifi"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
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
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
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


def read_feed(content, now, ttl):
    from google.transit import gtfs_realtime_pb2 as pb

    feed = pb.FeedMessage.FromString(content)
    stamp = feed.header.timestamp
    if not feed.IsInitialized() or not stamp or not -90 <= now - stamp < ttl:
        raise ValueError("Invalid or expired GTFS feed")
    return feed


def predictions(content, route_ids, stop_ids, now):
    """Keep absolute times. A delay must be reported, never inferred from headways."""
    feed = read_feed(content, now, TRAIN_TTL)
    result = {stop: [] for stop in stop_ids}
    # The trip estimate alone cannot tell us that a train has stopped.
    stopped = {}
    for entity in feed.entity:
        if entity.is_deleted or not entity.HasField("vehicle"):
            continue
        vehicle = entity.vehicle
        if (
            vehicle.trip.route_id in route_ids
            and vehicle.stop_id in result
            and vehicle.trip.trip_id
            and vehicle.current_status == vehicle.STOPPED_AT
        ):
            observed = vehicle.timestamp or feed.header.timestamp
            if -5 <= now - observed < 45:
                stopped[vehicle.trip.trip_id, vehicle.stop_id] = observed
    for entity in feed.entity:
        if entity.is_deleted or not entity.HasField("trip_update"):
            continue
        update = entity.trip_update
        trip = update.trip
        if trip.route_id not in route_ids:
            continue
        if trip.schedule_relationship == trip.CANCELED:
            for stop_id in result:
                stopped.pop((trip.trip_id, stop_id), None)
            continue
        for stop in update.stop_time_update:
            if stop.stop_id not in result:
                continue
            if stop.schedule_relationship in (stop.SKIPPED, stop.NO_DATA):
                stopped.pop((trip.trip_id, stop.stop_id), None)
                continue
            event = stop.arrival if stop.arrival.time else stop.departure
            seconds = event.delay if event.HasField("delay") else update.delay
            delay = max(0, seconds // 60)
            observed = stopped.pop((trip.trip_id, stop.stop_id), None)
            if observed is not None:
                result[stop.stop_id].append((observed, delay, True))
            elif event.time >= now - 20:
                result[stop.stop_id].append((event.time, delay))
    # A train may disappear from the upcoming stops while it is at the platform.
    for (_, stop_id), observed in stopped.items():
        result[stop_id].append((observed, 0, True))
    return feed.header.timestamp, {k: sorted(v) for k, v in result.items()}


def countdowns(times, now):
    here, upcoming = [], []
    for prediction in times:
        stamp, delay = prediction[:2]
        if len(prediction) == 3 and prediction[2]:
            if -5 <= now - stamp < 45:
                here.append((-1, delay))
        elif stamp >= now - 20:
            upcoming.append((max(0, (stamp - int(now) + 30) // 60), delay))
    return tuple((here + upcoming)[:3])


def parse_arrivals(content, route_ids, stop_ids, now=None):
    now = time.time() if now is None else now
    _, stops = predictions(content, route_ids, stop_ids, now)
    return {k: [max(0, m) for m, _ in countdowns(v, now)] for k, v in stops.items()}


def alerts(content, now):
    feed = read_feed(content, now, 900)
    messages = []
    for entity in feed.entity:
        if entity.is_deleted or not entity.HasField("alert"):
            continue
        alert = entity.alert
        if alert.active_period and not any(
            p.start <= now and (not p.end or p.end > now) for p in alert.active_period
        ):
            continue
        if not any(
            i.route_id in ROUTE_IDS or i.stop_id in (*STOPS, STATION_ID)
            for i in alert.informed_entity
        ):
            continue
        translations = alert.header_text.translation
        text = next(
            (t.text for t in translations if t.language in ("en", "")),
            translations[0].text if translations else f"{SERVICE_NAME} service change",
        )
        messages.append(" ".join(text.split()))
    return feed.header.timestamp, tuple(dict.fromkeys(messages))


def system_info():
    ip, network = format_network_debug(get_ip_address(), get_wifi_ssid())
    if network.startswith("Hotspot:"):
        return network, ip
    stats = []
    try:
        temp = int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000
        stats.append(f"CPU {temp:.0f}°C")
        mem = {
            key: int(value.split()[0])
            for key, value in (
                line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines()
            )
        }
        stats.append(f"RAM {100 * (1 - mem['MemAvailable'] / mem['MemTotal']):.0f}%")
        disk = shutil.disk_usage("/")
        stats.append(f"Disk {100 * disk.used / disk.total:.0f}%")
        minutes = int(float(Path("/proc/uptime").read_text().split()[0])) // 60
        stats.append(f"Up {minutes // 60}h {minutes % 60}m")
    except (OSError, ValueError, KeyError):
        pass
    return f"{network}   ·   {ip}", "    ·    ".join(stats)


class Data:
    def __init__(self):
        self.latest = {}
        self.errors = set()
        self.alert_start = 0

    def accept(self, kind, value, error, now):
        if error:
            self.errors.add(kind)
            return
        self.errors.discard(kind)
        if kind == "status" and self.latest.get(kind, (0, None))[1] != value[1]:
            self.alert_start = now
        self.latest[kind] = value

    def get(self, kind, now, ttl):
        stamp, data = self.latest.get(kind, (0, None))
        return data if -90 <= now - stamp < ttl else None

    def sections(self, now):
        dt = datetime.fromtimestamp(now).replace(second=0, microsecond=0)
        trains = self.get("trains", now, TRAIN_TTL)
        stamp = self.latest.get("trains", (0, None))[0]
        state = "Connecting…" if not stamp else "Live"
        if stamp and trains is None:
            state = "Stale · retrying"
        elif "trains" in self.errors:
            state = "Reconnecting" if stamp else "Offline · retrying"
        weather = self.get("weather", now, 1800)
        kind = weather_icon_kind(weather[4]) if weather else "clear"
        day = weather[5] if weather else 6 <= dt.hour < 19
        phase = "day" if day else "night"
        if weather and len(weather) > 6 and any(abs(now - event) < 2400 for event in weather[6]):
            phase = "dusk"
        yield 0, board.header, (dt, weather[:5] if weather else None, phase, kind)
        subtitle = (
            TRAINUI_CONFIG["borough"] + "  ·  " + (TRAINUI_CONFIG.get("route_name") or SERVICE_NAME)
        )
        yield (
            260,
            board.station,
            (STATION_NAME, subtitle, ROUTE_BADGE, ROUTE_COLOR, ROUTE_TEXT_COLOR),
        )
        for y, direction, stop, name in (
            (384, "N", NORTH_STOP_ID, NORTH_DIRECTION_LABEL),
            (567, "S", SOUTH_STOP_ID, SOUTH_DIRECTION_LABEL),
        ):
            times = countdowns(trains[stop], now) if trains else ()
            yield y, board.departure, (direction, name, times, state)
        messages = self.get("status", now, 900)
        count = len(board.pages(messages)) if messages else 1
        yield (
            750,
            board.service,
            (messages, int((now - self.alert_start) // 10) % count),
        )
        updated = "Waiting for MTA"
        if stamp:
            updated = "Updated " + datetime.fromtimestamp(stamp).strftime("%I:%M %p").lstrip("0")
        yield 913, board.footer, (state, updated, self.latest.get("system", (0, ()))[1])


class Dashboard(tk.Tk):
    def __init__(self, start_services=True, fullscreen=True, geometry=None):
        super().__init__()
        self.title(f"{SERVICE_NAME} Departures — {STATION_NAME}")
        self.configure(bg=board.INK, cursor="none")
        self.option_add("*Cursor", "none")
        self.geometry(geometry or f"{self.winfo_screenwidth()}x{self.winfo_screenheight()}+0+0")
        if fullscreen:
            self.overrideredirect(True)
            self.attributes("-fullscreen", True)
        self.canvas = tk.Canvas(self, bg=board.INK, cursor="none", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self._resize)
        if fullscreen and sys.platform.startswith("linux"):
            # XWayland can retain the desktop arrow until the first motion.
            self.after(
                350,
                lambda: self.canvas.event_generate(
                    "<Motion>",
                    warp=True,
                    x=self.canvas.winfo_width() - 1,
                    y=self.canvas.winfo_height() - 1,
                ),
            )
        self.bind("<Escape>", lambda _: self.destroy())
        self.heartbeat_path = os.environ.get("TRAINUI_HEARTBEAT_FILE")
        self._last_heartbeat = 0
        self.data = Data()
        self.images = {}
        self.sprite = self.sprite_id = self.train = None
        self.asleep = False
        self.position = 116
        self.size = (600, 1024)
        self.events = queue.Queue()
        self.sessions = {}
        if start_services:
            self.after_idle(self._tick_clock)
            self.after(1000, self._start_bridge)
            for kind, delay in (
                ("trains", 10),
                ("system", 1000),
                ("weather", 2500),
                ("status", 5000),
            ):
                self.after(delay, self._start, kind)
            self.after(500, self._drain_events)

    def _resize(self, event):
        self.size = (event.width, event.height)
        self._paint()

    def _paint(self):
        width, height = self.size
        scale = min(width / 600, height / 1024)
        if scale < 0.1:
            return
        for y, render, args in self.data.sections(time.time()):
            key = (self.size, args)
            if y in self.images and self.images[y][0] == key:
                continue
            image = render(*args)
            if scale != 1:
                image = image.resize(
                    (
                        round(600 * scale),
                        round((y + image.height) * scale) - round(y * scale),
                    )
                )
            photo = panel_photo(image, self)
            if y in self.images:
                self.canvas.delete(self.images[y][2])
            item = self.canvas.create_image(
                (width - image.width) // 2,
                (height - round(1024 * scale)) // 2 + round(y * scale),
                anchor="nw",
                image=photo,
            )
            self.images[y] = key, photo, item
            if y == 0:
                self._place_train()

    def _start_bridge(self):
        def prepare():
            self.events.put(("sprite", board.train_sprite(), None))

        threading.Thread(target=prepare, daemon=True).start()

    def _place_train(self):
        width, height = self.size
        scale = min(width / 600, height / 1024)
        if self.train is None or scale < 0.1:
            return
        if self.sprite_id is not None and self.sprite_size == self.size:
            self.canvas.tag_raise("bridge")
            return
        self.sprite_size = self.size
        self.canvas.delete("bridge")
        sprite = self.train
        if scale != 1:
            sprite = sprite.resize(tuple(round(n * scale) for n in sprite.size))
        self.sprite = panel_photo(sprite, self)
        left = (width - round(600 * scale)) // 2
        y = (height - round(1024 * scale)) // 2 + round(board.TRAIN_Y * scale)
        self.train_left, self.train_y, self.train_scale = left, y, scale
        self.sprite_id = self.canvas.create_image(
            left + round(self.position * scale),
            y,
            anchor="nw",
            image=self.sprite,
            tags="bridge",
        )
        # The carriage lights pass behind the bridge towers. These six narrow
        # masks stay fixed for the whole crossing.
        for tower in (78, 465):
            for x in (tower - 11, tower, tower + 11):
                self.canvas.create_rectangle(
                    left + round((x - 2) * scale),
                    y,
                    left + round((x + 3) * scale),
                    y + sprite.height,
                    fill=board.INK,
                    outline="",
                    tags="bridge",
                )

    def _move_train(self):
        # One pixel per tick at native resolution. No frame queue on a busy Pi.
        if self.asleep or not self.winfo_ismapped() or self.sprite_id is None:
            self.after(1000, self._move_train)
            return
        self.position += 1
        if self.position >= 600:
            self.position = -board.TRAIN_WIDTH
        if self.position == -board.TRAIN_WIDTH or self.train_scale != 1:
            self.canvas.coords(
                self.sprite_id,
                self.train_left + round(self.position * self.train_scale),
                self.train_y,
            )
        else:
            self.canvas.move(self.sprite_id, 1, 0)
        self.after(62, self._move_train)

    def _tick_clock(self):
        self.asleep = os.path.exists("/run/trainui/display-sleep-v2")
        self._paint()
        self._mark_alive()
        self.after(1000, self._tick_clock)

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

    def _fetch(self, kind):
        if kind == "system":
            return time.time(), system_info()
        # Defer TLS and protobuf imports until the board is visible.
        import requests

        if kind not in self.sessions:
            self.sessions[kind] = requests.Session()
        url = {"trains": TRAIN_URL, "weather": WEATHER_URL, "status": ALERT_URL}[kind]
        response = self.sessions[kind].get(url, timeout=(4, 9))
        response.raise_for_status()
        now = time.time()
        if kind == "trains":
            return predictions(response.content, ROUTE_IDS, STOPS, now)
        if kind == "status":
            return alerts(response.content, now)
        result = response.json()
        current = result["current"]
        if not -900 <= now - current["time"] <= 1800:
            raise ValueError("Weather observation expired")
        sun = tuple(
            result["daily"][event][0]
            for event in ("sunrise", "sunset")
            if result["daily"][event][0] is not None
        )
        code = int(current["weather_code"])
        return now, (
            round(current["temperature_2m"]),
            weather_text(code),
            round(current["wind_speed_10m"]),
            round(current["relative_humidity_2m"]),
            code,
            bool(current["is_day"]),
            sun,
        )

    def _start(self, kind):
        def worker():
            try:
                self.events.put((kind, self._fetch(kind), None))
            except Exception as exc:  # noqa: BLE001 - isolate each provider and retry
                self.events.put((kind, None, type(exc).__name__))

        threading.Thread(target=worker, daemon=True).start()

    def _drain_events(self):
        while True:
            try:
                kind, value, error = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "sprite":
                self.train = value
                self._place_train()
                self._move_train()
                continue
            if bool(error) != (kind in self.data.errors):
                print(kind, error or "recovered")
            self.data.accept(kind, value, error, time.time())
            interval = REFRESH[kind]
            if error:
                interval = 15 if kind == "trains" else 60
            self.after(interval * 1000, self._start, kind)
        self.after(500, self._drain_events)


if __name__ == "__main__":
    if "--smoke-test" in sys.argv:
        import requests  # noqa: F401
        from google.transit import gtfs_realtime_pb2  # noqa: F401

        for _, render, args in Data().sections(time.time()):
            render(*args)
        print("TrainUI render check passed")
    else:
        Dashboard().mainloop()
