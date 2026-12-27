import unittest
from pathlib import Path


XL_ROOT = Path(__file__).resolve().parents[1]
TRACKSIDE_ROOT = XL_ROOT / "Train UI XL Trackside"
TRACKSIDE_APP = TRACKSIDE_ROOT / "timertest.py"
TRACKSIDE_INSTALLER = TRACKSIDE_ROOT / "installer" / "install.sh"


class TracksideLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readme = (TRACKSIDE_ROOT / "README.md").read_text(encoding="utf-8")
        cls.app = TRACKSIDE_APP.read_text(encoding="utf-8")
        cls.installer = TRACKSIDE_INSTALLER.read_text(encoding="utf-8")
        cls.wifi = (TRACKSIDE_ROOT / "installer" / "wifi_setup.py").read_text(encoding="utf-8")
        cls.wifi_service = (
            TRACKSIDE_ROOT
            / "installer"
            / "systemd"
            / "trainui-trackside-wifi-setup.service"
        ).read_text(encoding="utf-8")

    def test_trackside_is_a_self_contained_bar_variant(self):
        self.assertIn("commissioned for a", self.readme)
        for relative_path in (
            "timertest.py",
            "requirements.txt",
            "installer/wifi_setup.py",
            "installer/power_schedule.py",
            "installer/display-power.sh",
        ):
            self.assertTrue((TRACKSIDE_ROOT / relative_path).is_file())

    def test_fixed_installation(self):
        self.assertIn("--branch trackside", self.installer)
        self.assertIn("export TRAINUI_EDITION=trackside", self.installer)
        self.assertNotIn("configure.py", self.installer)
        self.assertNotIn("TRAINUI_CONFIG", self.app)

    def test_trackside_has_large_readable_layout_and_no_service_panel(self):
        self.assertIn("TRACKSIDE_CLOCK_SIZE = 82", self.app)
        self.assertIn("TRACKSIDE_PRIMARY_TIME_SIZE = 56", self.app)
        self.assertIn("TRACKSIDE_PRIMARY_UNIT_SIZE = 56", self.app)
        self.assertIn("TRACKSIDE_SECONDARY_TIME_SIZE = 34", self.app)
        self.assertIn("TRACKSIDE_SECONDARY_UNIT_SIZE = 34", self.app)
        self.assertNotIn("self.status_card", self.app)
        self.assertNotIn("self.ticker_canvas", self.app)
        self.assertNotIn("self.ram_label", self.app)
        self.assertNotIn("self.disk_label", self.app)
        self.assertNotIn("self.load_label", self.app)

    def test_trackside_uses_five_day_forecast_and_compact_health(self):
        self.assertIn("daily=weather_code,temperature_2m_max,temperature_2m_min", self.app)
        self.assertIn("forecast_days=5", self.app)
        self.assertIn('self.system_label_map = {', self.app)
        self.assertIn('"cpu_temp": self.cpu_temp_label', self.app)
        self.assertIn('"uptime": self.uptime_label', self.app)
        self.assertIn('"ip": self.ip_label', self.app)
        self.assertIn('"network": self.net_label', self.app)
        self.assertNotIn('stats["ram"]', self.app)
        self.assertNotIn('stats["disk"]', self.app)
        self.assertNotIn('stats["load"]', self.app)
        self.assertNotIn('stats["download"]', self.app)
        self.assertNotIn('stats["upload"]', self.app)

    def test_trackside_copy_wraps_at_full_size_instead_of_being_cut(self):
        self.assertNotIn("truncate(", self.app)
        self.assertIn("def wrapping_label(", self.app)
        # Fixed character widths and frozen card heights were the two ways copy
        # used to get cropped on the portrait panel.
        self.assertNotIn(", width=3,", self.app)
        self.assertNotIn("pack_propagate(False)", self.app)
        # MIN is built from the same size as the countdown it sits beside.
        self.assertIn('value = self.label(arrival_row, "--", size, color, "bold"', self.app)
        self.assertIn('arrival_row, "MIN", size,', self.app)

    def test_trackside_installer_uses_isolated_names(self):
        self.assertIn('APP_DIR="$REPO_DIR/Train UI XL/Train UI XL Trackside"', self.installer)
        self.assertIn('TRAINUI_CONFIG_DIR="$HOME/.config/trainui-trackside"', self.installer)
        self.assertIn("trainui-trackside-wifi-setup.service", self.installer)
        self.assertIn("trainui-trackside-schedule", self.installer)
        self.assertNotIn('APP_DIR="$REPO_DIR/Train UI XL"', self.installer)

    def test_trackside_hotspot_uses_the_fifteen_second_failover(self):
        self.assertIn('HOTSPOT_SSID = "TrainUI-TS"', self.wifi)
        self.assertIn("timeout_seconds: int = 15", self.wifi)
        self.assertIn('default=15', self.wifi)
        self.assertIn("watch --timeout 15 --port 80", self.wifi_service)


if __name__ == "__main__":
    unittest.main()
