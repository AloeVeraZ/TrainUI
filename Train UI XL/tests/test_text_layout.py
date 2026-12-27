"""Render the Trackside board with real Tk and prove that no text is cut off.

The display is a 1024x600 panel rotated 270 degrees, so the app lays out at
600x1024. Every check here uses real font metrics against a real widget tree;
nothing is mocked, because clipping only ever shows up in the measurements.

Run with a desktop session, or on a headless Linux box with::

    xvfb-run -a python3 -m unittest discover -s "Train UI XL/tests"

Set TRAINUI_REQUIRE_TK=1 wherever a display is guaranteed, and a missing Tk
becomes a failure instead of a skip.
"""

import importlib.util
import os
import sys
import types
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

try:
    import tkinter as tk
    import tkinter.font as tkfont
except ImportError:  # pragma: no cover - environment without Tk
    tk = None


XL_ROOT = Path(__file__).resolve().parents[1]
RUNTIMES = {
    # The XL renderer uses measured Pillow bands, tested in test_board.py.
    "trackside": XL_ROOT / "Train UI XL Trackside" / "timertest.py",
}
# The rotated panel, and one larger screen for headroom.
GEOMETRIES = ("600x1024", "720x1280")
# Raspberry Pi OS reports about 1.33; a bare X server reports 1.0.
SCALINGS = (1.0, 4 / 3)
LABEL_OPTIONS = (
    "text", "font", "wraplength", "padx", "pady",
    "borderwidth", "highlightthickness", "justify",
)


def use_panel_fonts():
    """Make this process see the same DejaVu the panel uses, if it is missing.

    Raspberry Pi OS ships fonts-dejavu-core. A developer machine without it
    silently substitutes a narrower face, which hides the overflow these tests
    exist to catch. matplotlib carries the same TTFs, so they are registered for
    this process only; nothing is installed system-wide.
    """
    if tk is None:
        return False
    probe = tk.Tk()
    probe.withdraw()
    try:
        if any("DejaVu Sans" == family for family in tkfont.families(probe)):
            return True
    finally:
        probe.destroy()
    if not sys.platform.startswith("win"):
        return False
    try:
        import ctypes
        import glob
        import matplotlib
    except ImportError:
        return False
    pattern = os.path.join(
        os.path.dirname(matplotlib.__file__),
        "mpl-data", "fonts", "ttf", "DejaVuSans*.ttf",
    )
    private = 0x10
    for font_path in glob.glob(pattern):
        ctypes.windll.gdi32.AddFontResourceExW(ctypes.c_wchar_p(font_path), private, 0)
    probe = tk.Tk()
    probe.withdraw()
    try:
        return any("DejaVu Sans" == family for family in tkfont.families(probe))
    finally:
        probe.destroy()


def load_runtime(name, path):
    """Import a board without needing the network packages it ships with."""
    try:
        import requests  # noqa: F401
    except ImportError:
        sys.modules.setdefault("requests", types.ModuleType("requests"))
    try:
        from google.transit import gtfs_realtime_pb2  # noqa: F401
    except ImportError:
        google = sys.modules.setdefault("google", types.ModuleType("google"))
        transit = sys.modules.setdefault("google.transit", types.ModuleType("google.transit"))
        protobuf = sys.modules.setdefault(
            "google.transit.gtfs_realtime_pb2",
            types.ModuleType("google.transit.gtfs_realtime_pb2"),
        )
        google.transit = transit
        transit.gtfs_realtime_pb2 = protobuf

    spec = importlib.util.spec_from_file_location("layout_" + name, path)
    runtime = importlib.util.module_from_spec(spec)
    with mock.patch.dict(os.environ, {"TRAINUI_TEST_CONFIG": "1"}):
        spec.loader.exec_module(runtime)
    return runtime


class TextLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            if tk is None:
                raise RuntimeError("Python was built without tkinter")
            probe = tk.Tk()
            probe.withdraw()
            probe.destroy()
        except Exception as error:
            if os.environ.get("TRAINUI_REQUIRE_TK") == "1":
                raise RuntimeError("Real Tk is required for the layout tests") from error
            raise unittest.SkipTest(f"A working Tk display is required: {error}")
        cls.panel_fonts = use_panel_fonts()
        if not cls.panel_fonts and os.environ.get("TRAINUI_REQUIRE_TK") == "1":
            raise RuntimeError("fonts-dejavu-core is required to measure the real layout")
        cls.runtimes = {name: load_runtime(name, path) for name, path in RUNTIMES.items()}

    @contextmanager
    def dashboard(self, runtime, dimensions, scaling, long_copy=False):
        """Build one board at a fixed size and fill it with worst-case copy."""
        original_init = tk.Tk.__init__

        def scaled_init(root, *args, **kwargs):
            original_init(root, *args, **kwargs)
            root.tk.call("tk", "scaling", scaling)

        copy = {
            "STATION_NAME": "Jackson Hts-Roosevelt Av" if long_copy else runtime.STATION_NAME,
            "STATION_SUBTITLE": "Queens · E / F / M / R trains" if long_copy else runtime.STATION_SUBTITLE,
            "NORTH_DIRECTION_LABEL": "Forest Hills-71 Av" if long_copy else runtime.NORTH_DIRECTION_LABEL,
            "SOUTH_DIRECTION_LABEL": "Coney Island-Stillwell Av" if long_copy else runtime.SOUTH_DIRECTION_LABEL,
        }
        with mock.patch.object(tk.Tk, "__init__", scaled_init), \
                mock.patch.multiple(runtime, **copy):
            app = runtime.Dashboard(
                start_services=False, fullscreen=False, geometry=dimensions,
            )
        # The window has to be mapped for geometry to be real, but a fully
        # transparent one avoids flashing over a developer's desktop.
        app.attributes("-alpha", 0)
        try:
            app.clock_hours.config(text="11")
            app.clock_mins.config(text="58")
            app.date.config(text="Wednesday - September 16")
            app.footer.config(text="UPDATED AT 11:58 PM")
            # 0 renders as DUE, which is the widest arrival string, and 120 is
            # the widest countdown the feed produces.
            app._apply_arrivals(app.north, [0, 99, 120], is_north=True)
            app._apply_arrivals(app.south, [120, 0, 7], is_north=False)
            condition = "Thunderstorm with heavy hail" if long_copy else "Partly cloudy"
            if hasattr(app, "forecast_rows"):
                weather = [(day, condition, 101, -12, 99)
                           for day in ("Wed", "Thu", "Fri", "Sat", "Sun")]
            else:
                weather = (101, condition, 125, 100, 99)
                app._set_status(
                    ["No [F] train service in both directions between these stations."]
                )
            app.events.put(("weather", weather, None))
            app._drain_events()
            self.settle(app)
            yield app, condition
        finally:
            for after_id in app.tk.call("after", "info"):
                app.after_cancel(after_id)
            app.destroy()

    @staticmethod
    def settle(app):
        # Configure handlers set wrap lengths and, for names too long for their
        # column, a fitted font size. Each can request one more layout pass, so
        # settle until the geometry stops moving rather than guessing a count.
        # No network work or animation loop runs in this fixture.
        previous = None
        for _ in range(12):
            app.update()
            current = [
                (str(widget), widget.winfo_reqwidth(), widget.winfo_reqheight())
                for widget in app.winfo_children()
            ]
            if current == previous:
                return
            previous = current

    def assert_all_text_visible(self, app):
        pending = list(app.winfo_children())
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if not isinstance(widget, tk.Label) or not str(widget.cget("text")):
                continue
            text = str(widget.cget("text"))
            with self.subTest(text=text, widget=str(widget)):
                self.assertTrue(widget.winfo_ismapped(), f"Hidden text: {text!r}")
                # A character-count width understates what a label needs -- DUE
                # in a width=3 numeric field is exactly how the E used to get
                # sliced off. An unconstrained twin measures the real glyphs.
                options = {name: widget.cget(name) for name in LABEL_OPTIONS}
                twin = tk.Label(app, **options)
                needed = (twin.winfo_reqwidth(), twin.winfo_reqheight())
                twin.destroy()
                self.assertGreaterEqual(
                    widget.winfo_width(), needed[0], f"Cut off horizontally: {text!r}"
                )
                self.assertGreaterEqual(
                    widget.winfo_height(), needed[1], f"Cut off vertically: {text!r}"
                )
                # A correctly sized label can still be cropped by an ancestor.
                left, top = widget.winfo_rootx(), widget.winfo_rooty()
                right = left + widget.winfo_width()
                bottom = top + widget.winfo_height()
                ancestor = widget.master
                while ancestor is not None:
                    edge_left, edge_top = ancestor.winfo_rootx(), ancestor.winfo_rooty()
                    self.assertGreaterEqual(left, edge_left, f"Past the left of {ancestor}: {text!r}")
                    self.assertGreaterEqual(top, edge_top, f"Past the top of {ancestor}: {text!r}")
                    self.assertLessEqual(
                        right, edge_left + ancestor.winfo_width(),
                        f"Past the right of {ancestor}: {text!r}",
                    )
                    self.assertLessEqual(
                        bottom, edge_top + ancestor.winfo_height(),
                        f"Past the bottom of {ancestor}: {text!r}",
                    )
                    ancestor = ancestor.master

    def assert_min_matches_its_countdown(self, app):
        """MIN is drawn at the size of its number, one step back in tone."""
        for card in (app.north, app.south):
            for value_key, unit_key in (
                ("next", "next_unit"), ("second", "second_unit"), ("third", "third_unit"),
            ):
                value, unit = card[value_key], card[unit_key]
                self.assertEqual(
                    tkfont.Font(root=app, font=value.cget("font")).actual(),
                    tkfont.Font(root=app, font=unit.cget("font")).actual(),
                )
                # Same size, quieter colour, so the number reads first.
                self.assertNotEqual(str(value.cget("fg")), str(unit.cget("fg")))

    def test_every_board_keeps_all_of_its_text_on_screen(self):
        for name, runtime in self.runtimes.items():
            for dimensions in GEOMETRIES:
                for scaling in SCALINGS:
                    for long_copy in (False, True):
                        with self.subTest(board=name, size=dimensions,
                                          scaling=scaling, long_copy=long_copy):
                            with self.dashboard(runtime, dimensions, scaling, long_copy) as (app, condition):
                                self.assert_all_text_visible(app)
                                self.assert_min_matches_its_countdown(app)

    def test_weather_and_alert_copy_arrive_complete(self):
        """Nothing is abbreviated on the way to the screen."""
        for name, runtime in self.runtimes.items():
            with self.subTest(board=name):
                with self.dashboard(runtime, "600x1024", 4 / 3, long_copy=True) as (app, condition):
                    if hasattr(app, "forecast_rows"):
                        for _day, condition_label, _temperature, _icon in app.forecast_rows:
                            self.assertEqual(condition, condition_label.cget("text"))
                    else:
                        self.assertIn(condition, app.weather_cond.cget("text"))
                        self.assertIn("125 mph wind", app.weather_cond.cget("text"))
                        # The marquee sits inside its canvas rather than
                        # overflowing the panel it shares with the alert copy.
                        box = app.ticker_canvas.bbox(app.ticker_text_1)
                        self.assertGreaterEqual(box[1], 0)
                        self.assertLessEqual(box[3], app.ticker_canvas.winfo_height())

    def test_trackside_status_and_approach_colors(self):
        runtime = self.runtimes["trackside"]
        with self.dashboard(runtime, "600x1024", 4 / 3) as (app, _):
            for error in (None, "Timeout", None):
                value = {runtime.NORTH_STOP_ID: [5, 12], runtime.SOUTH_STOP_ID: [6, 15]}
                app.events.put(("trains", None if error else value, error))
                app._drain_events()
                status_color = runtime.AMBER if error else runtime.MINT
                self.assertEqual(app.live_canvas.itemcget(app.live_core, "fill"), status_color)
                self.assertEqual(str(app.live.cget("fg")), status_color)
                self.assertEqual(str(app.north["next"].cget("fg")),
                                 runtime.DIM if error else runtime.MINT)
                self.assertEqual(str(app.south["next"].cget("fg")),
                                 runtime.DIM if error else runtime.WHITE)
                self.assertEqual(len(app.live_canvas.find_all()), 1)
            app._apply_arrivals(app.north, [0, 7])
            self.assertEqual(str(app.north["next"].cget("fg")), runtime.MINT)
            self.assertEqual(app.north["next"].cget("text"), "DUE")

    def test_train_and_saved_status_use_existing_space(self):
        runtime = self.runtimes["trackside"]
        with self.dashboard(runtime, "600x1024", 4 / 3) as (app, _):
            train = app.north["train"]
            def layout():
                return [(w.winfo_x(), w.winfo_y(), w.winfo_width(), w.winfo_height())
                        for w in (app.north["next"], app.south["next"], app.footer,
                                  app.forecast_rows[0][0], app.cpu_temp_label)]
            original = layout()
            self.assertEqual(app.north["panel"].bg_color, runtime.APPROACH_FILL)
            self.assertEqual(app.south["panel"].bg_color, runtime.BG)
            self.assertEqual(app.weather_card.bg_color, runtime.BG)
            app._apply_arrivals(app.north,[3,99,120])
            self.assertEqual(app.north["panel"].bg_color, runtime.BG)
            app._apply_arrivals(app.north,[0,99,120])
            now = int(runtime.time.time())
            app.events.put(("status", (now - 1200, ("SIR delays",)), None))
            app._drain_events()
            self.assertIn("LAST KNOWN SIR DELAYS", app.footer.cget("text"))
            train.show_trip((now+360,False,"a"))
            self.assertFalse(train.winfo_manager())
            train.show_trip((now+180,False,"a"))
            self.settle(app)
            self.assertEqual(train.winfo_manager(),"place")
            self.assertEqual(layout(),original)
            old_x=train.x
            train.show_trip((now+60,True,"a"))
            self.assertEqual(train.x,old_x)
            train.show_trip(None)
            self.assertFalse(train.winfo_manager())
            app.events.put(("status",(now,()),None))
            app._drain_events()
            self.assertIn("GOOD SERVICE", app.footer.cget("text"))
            self.assertNotIn("LAST KNOWN",app.footer.cget("text"))

    def test_due_is_never_shortened_to_fit(self):
        for name, runtime in self.runtimes.items():
            with self.subTest(board=name):
                with self.dashboard(runtime, "600x1024", 4 / 3) as (app, _condition):
                    app._apply_arrivals(app.north, [0], is_north=True)
                    self.settle(app)
                    self.assertEqual("DUE", app.north["next"].cget("text"))
                    # DUE stands on its own; a bare MIN beside it would be wrong.
                    self.assertEqual("", app.north["next_unit"].cget("text"))
                    self.assert_all_text_visible(app)

    def test_repeated_arrival_updates_do_not_leak_tcl_fonts(self):
        """These boards run for days, so per-update font objects would pile up."""
        for name, runtime in self.runtimes.items():
            with self.subTest(board=name):
                with self.dashboard(runtime, "600x1024", 4 / 3) as (app, _condition):
                    before = len(app.tk.call("font", "names"))
                    for minute in range(1, 41):
                        app._apply_arrivals(
                            app.north, [minute, minute + 5, minute + 9], is_north=True,
                        )
                        app._apply_arrivals(
                            app.south, [0, minute, minute + 3], is_north=False,
                        )
                    self.settle(app)
                    self.assertEqual(before, len(app.tk.call("font", "names")))

if __name__ == "__main__":
    unittest.main()
