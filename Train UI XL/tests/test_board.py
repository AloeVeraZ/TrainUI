"""Measure the portrait renderer and run the same data transitions as a kiosk."""

import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from google.transit import gtfs_realtime_pb2 as pb
from PIL import ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["TRAINUI_TEST_CONFIG"] = "1"
import board
import timertest as app

spec = importlib.util.spec_from_file_location(
    "trackside", ROOT / "Train UI XL Trackside/timertest.py"
)
track = importlib.util.module_from_spec(spec)
spec.loader.exec_module(track)


def feed(now):
    f = pb.FeedMessage()
    f.header.gtfs_realtime_version = "1.0"
    f.header.timestamp = now
    for i, seconds in enumerate((-600, 10, 125, 185, 300, 360)):
        e = f.entity.add(id=str(i))
        u = e.trip_update
        u.trip.route_id = "D"
        u.trip.trip_id = str(i)
        stop = u.stop_time_update.add(stop_id="B23N")
        stop.arrival.time = now + seconds
        if i == 2:
            stop.arrival.delay = 180
        if i == 3:
            stop.schedule_relationship = stop.SKIPPED
        if i == 4:
            u.trip.schedule_relationship = u.trip.CANCELED
    return f.SerializeToString()


class Board(unittest.TestCase):
    def test_both_parsers_ignore_past_skipped_cancelled_and_expired(self):
        for runtime in (app, track):
            self.assertEqual(
                runtime.parse_arrivals(feed(5000), {"D"}, app.STOPS, 5000),
                {"B23N": [0, 2, 6], "B23S": []},
            )
            with self.assertRaises(ValueError):
                runtime.parse_arrivals(feed(5000), {"D"}, app.STOPS, 5200)

    def test_timeout_expiry_and_recovery(self):
        data = app.Data()

        def state(t):
            parts = list(data.sections(t))
            return parts[2][2][2], parts[-1][2][0]

        for now in (5000, 5300):
            value = app.predictions(feed(now), {"D"}, app.STOPS, now)
            data.accept("trains", value, None, now)
            self.assertEqual(state(now), (((0, 0), (2, 3), (6, 0)), "Live"))
            data.accept("trains", None, "Timeout", now + 40)
            self.assertEqual(state(now + 60), (((1, 3), (5, 0)), "Reconnecting"))
            self.assertEqual(state(now + 120), ((), "Stale · retrying"))
        data.accept("trains", (5500, {s: [] for s in app.STOPS}), None, 5500)
        self.assertEqual(state(5500), ((), "Live"))

    def test_platform_reports_do_not_duplicate_or_keep_old_trains(self):
        f = pb.FeedMessage.FromString(feed(5000))
        for trip, route, stop, age, status in (
            ("1", "D", "B23N", 0, 1),
            ("2", "D", "B23N", 0, 2),
            ("3", "D", "B23N", 0, 1),
            ("4", "D", "B23N", 0, 1),
            ("old", "D", "B23S", 46, 1),
            ("other", "F", "B23S", 0, 1),
            ("away", "D", "B24S", 0, 1),
            ("south", "D", "B23S", 10, 1),
        ):
            v = f.entity.add(id="vehicle" + trip).vehicle
            v.trip.trip_id = trip
            v.trip.route_id = route
            v.timestamp = 5000 - age
            v.stop_id = stop
            v.current_status = status
        _, result = app.predictions(f.SerializeToString(), {"D"}, app.STOPS, 5000)
        self.assertEqual(app.countdowns(result["B23N"], 5000), ((-1, 0), (2, 3), (6, 0)))
        self.assertEqual(app.countdowns(result["B23S"], 5000), ((-1, 0),))
        self.assertEqual(app.countdowns(result["B23S"], 5035), ())
        self.assertEqual(app.countdowns(result["B23N"], 5045), ((1, 3), (5, 0)))

    def test_approach_progress_and_prediction_expiry(self):
        for seconds, expected in (
            (300, 5),
            (240, 4),
            (180, 3),
            (120, 2),
            (60, 1),
            (30, 1),
            (29, 0),
            (0, 0),
            (-20, 0),
        ):
            self.assertEqual(app.countdowns([(5000 + seconds, 2)], 5000), ((expected, 2),))
        self.assertEqual(app.countdowns([(4979, 0)], 5000), ())
        for minute in (6, 5, 4, 3, 2, 1, 0, -1):
            with patch.object(board, "label", wraps=board.label) as labels:
                image = board.departure("N", "Manhattan", ((minute, 0),), "Live")
            text = [c.args[3] for c in labels.call_args_list]
            self.assertIn({-1: "HERE", 0: "DUE"}.get(minute, str(minute)), text)
            if minute <= 5:
                self.assertEqual(
                    image.getpixel((round(board.approach_x(minute * 60)) + 6, 161)),
                    (97, 233, 196),
                )
            else:
                self.assertEqual(image.getpixel((52, 161)), (11, 17, 27))

    def test_arrival_delay_and_departure(self):
        car = app.Approach()
        car.update((5, 0, 1300, "a"), True, 1000)
        start = car.pose(1000)
        self.assertGreater(car.pose(1001)[0], start[0])
        car.update((5, 3, 1300, "a"), True, 1001)
        held = car.pose(1001)
        self.assertTrue(held[1])
        self.assertEqual(held, car.pose(1030))
        car.update((1, 0, 1090, "a"), True, 1030)
        self.assertGreater(car.pose(1031)[0], held[0])
        car.update((0, 0, 1090, "a"), True, 1070)
        self.assertFalse(car.pose(1070)[2])
        car.update((-1, 0, 1071, "a"), True, 1071)
        for tick in range(20):
            car.pose(1071 + tick * 0.2)
        self.assertEqual(car.pose(1075)[:3], (board.DOCK, False, True))
        car.update((7, 0, 1496, "b"), True, 1076)
        self.assertEqual(car.pose(1076)[:3], (board.DOCK, False, False))
        self.assertGreater(car.pose(1077)[0], board.DOCK)
        self.assertIsNone(car.pose(1078))

    def test_eta_revision_or_timeout_does_not_launch_train(self):
        car = app.Approach()
        car.update((0, 0, 1010, "a"), True, 1000)
        car.update((2, 0, 1120, "a"), True, 1001)
        self.assertIsNone(car.leaving)
        car.update((-1, 0, 1002, "a"), True, 1002)
        car.update((5, 0, 1320, "b"), False, 1003)
        self.assertIsNone(car.leaving)
        car.update(None, False, 1004)
        self.assertIsNone(car.pose(1004))

    def test_neutral_track_and_bridge_scale(self):
        rail = board.platform()
        self.assertEqual(rail.getbbox(), (0, 15, 536, 17))
        self.assertTrue(all(r == g == b for _, (r, g, b, a) in rail.getcolors() if a))
        for delay in (0, 3):
            row = board.departure("N", "Manhattan", ((2, delay),), "Live")
            self.assertEqual(row.getpixel((525, 166)), (99, 99, 99))
        self.assertLessEqual(board.PATH_Y - board.ROAD_Y, 16)
        for name, _, y, _ in board.TRAFFIC:
            bottom = y + board.street_sprite(name).height
            if name == "ferry":
                self.assertGreater(y, 200)
            elif name in ("bike", "walk"):
                self.assertLessEqual(bottom, board.PATH_Y)
            else:
                self.assertIn(bottom, (board.ROAD_Y - 2, board.ROAD_Y))

    def test_sprite_and_water_seam(self):

        with (
            tempfile.TemporaryDirectory() as cache,
            patch.dict(os.environ, {"XDG_CACHE_HOME": cache}),
        ):
            train = board.train_sprite()
            self.assertEqual(train.size, (board.TRAIN_WIDTH, board.TRAIN_HEIGHT))
            self.assertGreater(len(train.getcolors(train.width * train.height)), 3)
            with (
                patch.dict(os.environ, {"XDG_CACHE_HOME": str(Path(cache) / "missing")}),
                patch("subprocess.run", side_effect=FileNotFoundError) as compiler,
            ):
                self.assertEqual(board.train_sprite().size, train.size)
                compiler.assert_called_once()
        for kind in ("clear", "snow", "rain", "storm", "fog"):
            scene = board.skyline(kind, "night")
            self.assertEqual(scene.crop((0, 259, 600, 260)).getcolors(), [(600, (11, 17, 27))])

    def test_train_wraps_and_sleeps(self):
        from unittest.mock import Mock

        win = Mock(
            asleep=False,
            position=598,
            frame=482,
            sky_frames=[1, 2, 3, 4],
            traffic=[],
            sky_key=("night", "clear"),
            approaches={},
            train_scale=1,
            train_left=0,
            train_y=board.TRAIN_Y,
            sprite_id=77,
        )
        app.Dashboard._move_train(win)
        win.canvas.coords.assert_called_once_with(77, 599, board.TRAIN_Y)
        win.canvas.coords.reset_mock()
        app.Dashboard._move_train(win)
        win.canvas.coords.assert_called_once_with(77, -board.TRAIN_WIDTH, board.TRAIN_Y)
        win.asleep = True
        app.Dashboard._move_train(win)
        self.assertEqual(win.position, -board.TRAIN_WIDTH)
        win.after.assert_called_with(1000, win._move_train)

    def test_cached_alerts_do_not_regress_and_recover(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "service.json"
            history = app.ServiceHistory(path)
            self.assertEqual(history.snapshot, (0, None))
            history.update((5000, ()), 5000)
            self.assertIsNone(history.last_known(5899))
            self.assertIsNotNone(history.last_known(5900))
            history.update(None, 5010)
            saved = history.last_known(5010)
            self.assertTrue(saved)
            history = app.ServiceHistory(path)
            self.assertEqual(history.snapshot, (5000, ()))
            self.assertEqual(history.last_known(5010), saved)
            history.update((4900, ("Earlier",)), 5020)
            self.assertEqual(history.snapshot, (5000, ()))
            history.update((5030, ("Signal delay",)), 5030)
            self.assertIsNone(history.last_known(5030))
            self.assertEqual(app.ServiceHistory(path).snapshot, (5030, ("Signal delay",)))
            with patch.object(app, "SERVICE_SCOPE", ["other"]):
                self.assertEqual(app.ServiceHistory(path).snapshot, (0, None))
            path.write_text("invalid")
            self.assertEqual(app.ServiceHistory(path).snapshot, (0, None))

    def test_late_first_report_uses_original_time(self):
        f = pb.FeedMessage()
        f.header.gtfs_realtime_version = "2.0"
        f.header.timestamp = 5000
        alert = f.entity.add(id="1").alert
        alert.informed_entity.add(stop_id=app.NORTH_STOP_ID)
        alert.active_period.add(start=4900, end=5100)
        alert.header_text.translation.add(text="Service delay", language="en")
        value = app.alerts(f.SerializeToString(), 7000)
        self.assertEqual(value, (5000, ("Service delay",)))
        history = app.ServiceHistory()
        history.update(value, 7000)
        self.assertTrue(history.last_known(7000))
        f.header.timestamp = 7010
        history.update(app.alerts(f.SerializeToString(), 7010), 7010)
        self.assertEqual(history.snapshot, (7010, ()))
        self.assertIsNone(history.last_known(7010))
        f.header.timestamp = 9000
        with self.assertRaises(ValueError):
            app.alerts(f.SerializeToString(), 7010)

    def test_alerts_filter_period_and_route(self):
        f = pb.FeedMessage()
        f.header.gtfs_realtime_version = "2.0"
        f.header.timestamp = 5000
        for route, start, end in (
            ("D", 0, 100),
            ("A", 4900, 5100),
            ("D", 4900, 5100),
            ("D", 5200, 5300),
        ):
            a = f.entity.add(id=route + str(start)).alert
            a.informed_entity.add(route_id=route)
            a.active_period.add(start=start, end=end)
            a.header_text.translation.add(text=f"{route} {start}", language="en")
        self.assertEqual(app.alerts(f.SerializeToString(), 5000), (5000, ("D 4900",)))

    def test_weather_expires_and_service_is_retained(self):
        data = app.Data()
        data.accept("weather", (5000, (32, "Snow", 20, 95, 73, True)), None, 5000)
        data.accept("status", (5000, ()), None, 5000)
        self.assertEqual(next(data.sections(5000))[2][3], "snow")
        for kind in ("weather", "status"):
            data.accept(kind, None, "timeout", 5020)
        parts = list(data.sections(7000))
        self.assertIsNone(parts[0][2][1])
        self.assertEqual(parts[4][2][0], ())
        self.assertTrue(parts[4][2][2])
        data.accept("status", (7010, ("Recovered",)), None, 7010)
        self.assertEqual(list(data.sections(7010))[4][2], (("Recovered",), 0, None))

    def test_ink_bounds_and_contiguous_bands(self):
        original = ImageDraw.ImageDraw.text
        boxes = []

        def draw(drawer, xy, text, *args, **kwargs):
            left, top, right, bottom = drawer.textbbox(xy, text, font=kwargs["font"])
            w, h = drawer._image.size
            self.assertTrue(
                0 <= left < right <= w and 0 <= top < bottom <= h,
                (text, left, top, right, bottom),
            )
            for x1, y1, x2, y2 in boxes:
                self.assertTrue(right <= x1 or x2 <= left or bottom <= y1 or y2 <= top, text)
            boxes.append((left, top, right, bottom))
            return original(drawer, xy, text, *args, **kwargs)

        sample = app.Data()
        sample.accept(
            "trains",
            (5000, {"B23N": [(5001, 0), (5400, 0), (5500, 0)], "B23S": [(12200, 35)]}),
            None,
            5000,
        )
        sample.accept(
            "weather",
            (5000, (-12, app.weather_text(99), 125, 100, 99, False)),
            None,
            5000,
        )
        sample.accept(
            "status",
            (5000, ("Southbound trains are delayed due to signal problems. " * 8,)),
            None,
            5000,
        )
        with patch.object(ImageDraw.ImageDraw, "text", draw):
            y = 0
            for offset, render, args in sample.sections(5000):
                self.assertEqual(offset, y)
                boxes.clear()
                im = render(*args)
                self.assertEqual(im.width, 600)
                y += im.height
            self.assertEqual(y, 1024)
            boxes.clear()
            board.service(("Signal delays. " * 15,), 0, "Dec 26 2026, 11:59 PM")
            boxes.clear()
            board.station(
                "Jackson Hts-Roosevelt Av",
                "Queens · E / F / M / R trains",
                "SIR",
                "#132d54",
                "#fff",
            )
            boxes.clear()
            for minute in (-1, 0, 1, 3, 5):
                boxes.clear()
                board.departure(
                    "N",
                    "Jackson Hts-Roosevelt Av",
                    ((minute, 6), (124, 0), (133, 0)),
                    "Live",
                )
            boxes.clear()
            board.departure(
                "S",
                "Coney Island-Stillwell Av",
                ((120, 10), (124, 0), (133, 0)),
                "Live",
            )

    def test_alert_pagination_and_weather_cache(self):
        text = "Delays at Coney Island and Bay 50 St. " * 12
        chunks = board.pages((text,))
        self.assertTrue(all(len(c) <= 3 for c in chunks))
        self.assertEqual(" ".join(line for c in chunks for line in c), text.strip())
        for kind in ("rain", "snow", "storm", "cloud", "clear", "fog"):
            self.assertIs(board.skyline(kind, "night"), board.skyline(kind, "night"))

    def test_catalog_labels_fit(self):
        catalog = json.loads((ROOT / "installer/subway_catalog.json").read_text())
        for route in catalog["routes"]:
            for stop in route["stations"]:
                for word, width, size in [(stop["station_name"], 445, 43)] + [
                    (v["label"], 326, 32) for v in stop["directions"].values()
                ]:
                    self.assertLessEqual(
                        board.fit(word, width, size, True).getlength(word), width, word
                    )

    def test_both_windows_timeout_and_recover(self):
        try:
            probe = app.tk.Tk()
            probe.withdraw()
            probe.destroy()
        except app.tk.TclError as e:
            self.skipTest(str(e))
        for runtime in (app, track):
            window = runtime.Dashboard(start_services=False, fullscreen=False, geometry="600x1024")
            window.withdraw()
            try:
                now = int(time.time())
                ready = (
                    (now, {app.STOPS[0]: [(now + 120, 0)], app.STOPS[1]: []})
                    if runtime is app
                    else {app.STOPS[0]: [2], app.STOPS[1]: []}
                )
                for error in (None, "Timeout", None):
                    window.events.put(("trains", None if error else ready, error))
                    window._drain_events()
                    if runtime is track:
                        self.assertEqual(window.north["next"].cget("text"), "--" if error else "2")
                        self.assertEqual(window.south["next"].cget("text"), "--")
                        self.assertEqual("FAILED" in window.footer.cget("text"), bool(error))
                    else:
                        window._paint()
                        self.assertEqual(len(window.images), 6)
                        before = window.images.copy()
                        window._paint()
                        self.assertEqual(before, window.images)
                        self.assertEqual(window.canvas.cget("cursor"), "none")
                if runtime is app:
                    for size in ((600, 1024), (720, 1280)):
                        window.size = size
                        window._paint()
                        self.assertEqual(len(window.canvas.find_all()), 6)
                        x, y, r, b = window.canvas.bbox("all")
                        self.assertTrue(0 <= x < r <= size[0] and 0 <= y < b <= size[1])
                    with (
                        tempfile.TemporaryDirectory() as cache,
                        patch.dict(os.environ, {"XDG_CACHE_HOME": cache}),
                    ):
                        window.events.put(("sprite", board.train_sprite(), None))
                        window._drain_events()
                        original = window.sprite_id
                        for code in (73, 63, 95, 0):
                            now = int(time.time())
                            window.data.accept(
                                "weather",
                                (now, (42, app.weather_text(code), 10, 70, code, False)),
                                None,
                                now,
                            )
                            window._paint()
                            self.assertEqual(window.sprite_id, original)
                            items = window.canvas.find_withtag("bridge")
                            self.assertEqual(
                                len(items), 2 + len(board.COLUMNS) + len(board.TRAFFIC)
                            )
                            self.assertEqual(items[1], original)
                            self.assertEqual(len(window.canvas.find_withtag("approach")), 3)
            finally:
                for callback in window.tk.call("after", "info"):
                    window.after_cancel(callback)
                window.destroy()
