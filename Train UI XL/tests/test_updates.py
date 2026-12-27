"""Exercise release transactions in a private directory without changing the installed app."""

import os
import runpy
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "installer"))
import supervisor as su


class Updates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        for context in (
            patch.object(su, "STATE", self.tmp / "releases"),
            patch.dict(
                os.environ, {"TRAINUI_TEST_CONFIG": "1", "TRAINUI_CONFIG": str(self.tmp / "config")}
            ),
        ):
            context.start()
            self.addCleanup(context.stop)
        su.initialize()
        self.sha = "a" * 40
        self.payload = {name: (su.BASE / name).read_bytes() for name in su.FILES}

    def check(self):
        def remote(url, *_):
            if url.endswith("/commits/main"):
                return self.sha.encode()
            self.assertIn("/" + self.sha + "/", url)
            return self.payload[url.split("/")[-1]]

        with patch.object(su, "download", remote):
            su.check()

    def test_edition_channels(self):
        for edition, branch, name, folder in (
            ("mainline", "main", "trainui", "Train%20UI%20XL/"),
            ("trackside", "trackside", "trainui-trackside",
             "Train%20UI%20XL/Train%20UI%20XL%20Trackside/"),
        ):
            with patch.dict(os.environ, {"TRAINUI_EDITION": edition, "HOME": str(self.tmp)}):
                runtime = runpy.run_path(su.__file__)
                self.assertEqual(runtime["STATE"], self.tmp / ".local/state" / name / "releases")
                self.assertEqual(runtime["REMOTE_DIR"], folder)
                runtime["initialize"]()
                with patch.dict(runtime["check"].__globals__, download=lambda url, *_: (
                    self.sha.encode() if url == f"https://api.github.com/repos/{su.REPO}/commits/{branch}"
                    else self.fail(url)
                )):
                    runtime["record"]("active", self.sha)
                    runtime["check"]()
        with patch.dict(os.environ, {"TRAINUI_EDITION": "typo"}), self.assertRaises(KeyError):
            runpy.run_path(su.__file__)

    def test_local_maintenance_windows(self):
        schedule = {"enabled": True, "sleep_time": "23:30", "wake_time": "07:15"}

        def allowed(h, m, s=schedule, boot=False):
            return su.allowed(datetime(2026, 12, 26, h, m), s, boot)

        self.assertTrue(allowed(23, 30))
        self.assertTrue(allowed(2, 0))
        self.assertTrue(allowed(7, 15))
        self.assertFalse(allowed(7, 16))
        self.assertTrue(allowed(12, 0, boot=True))
        self.assertTrue(allowed(0, 2, None))
        self.assertFalse(allowed(12, 0, {"enabled": False}))
        self.assertTrue(allowed(13, 0, dict(schedule, sleep_time="12:00", wake_time="14:00")))
        self.assertEqual(su.CHECK_INTERVAL, 3600)

    def test_commit_pinned_candidate_and_promotion(self):
        self.check()
        self.assertFalse(su.revision("pending"))
        self.sha = "b" * 40
        self.payload["board.py"] += b"\n# new art\n"
        self.check()
        self.assertEqual(su.revision("pending"), self.sha)
        self.assertFalse(su.revision("active"))
        su.finish_trial(self.sha, True)
        su.initialize()
        self.assertEqual(su.revision("active"), self.sha)
        self.assertFalse(su.revision("pending"))
        previous = self.sha
        self.sha = "c" * 40
        self.payload["board.py"] += b"# changed again\n"
        self.check()
        su.finish_trial(self.sha, False)
        self.check()
        self.assertFalse(su.revision("pending"))
        self.assertEqual(su.revision("active"), previous)
        self.assertTrue(su.directory(previous).exists())

    def test_rejected_or_incomplete_updates_do_not_switch(self):
        with (
            patch.object(su, "download", side_effect=TimeoutError),
            self.assertRaises(TimeoutError),
        ):
            su.check()
        self.sha = "../bad revision"
        with self.assertRaises(ValueError):
            self.check()
        self.sha = "c" * 40
        self.payload["requirements.txt"] += b"new dependency"
        with self.assertRaises(ValueError):
            self.check()
        self.payload["requirements.txt"] = (su.BASE / "requirements.txt").read_bytes()
        self.payload["timertest.py"] = b"raise SystemExit(1)"
        with self.assertRaises(su.subprocess.CalledProcessError):
            self.check()
        self.assertFalse(su.revision("active"))
        self.assertFalse(su.revision("pending"))
        self.assertFalse(su.directory(self.sha).exists())

    def test_power_loss_during_trial(self):
        su.record("pending", self.sha)
        su.record("trial", self.sha)
        su.initialize()
        self.assertFalse(su.revision("pending"))
        self.assertEqual(su.revision("bad"), self.sha)
        self.assertEqual(su.directory(su.revision("active")), su.BASE)

    def test_boot_frozen_trial_recovers_without_network(self):
        beat = self.tmp / "heartbeat"
        clock = [0]
        starts = []

        class Finished(Exception):
            pass

        def launch(sha, path):
            starts.append(sha)
            if len(starts) == 2:
                raise Finished
            return type("Frozen", (), {"poll": lambda _: None})()

        def advance(seconds):
            clock[0] += seconds

        folder = su.directory(self.sha)
        folder.mkdir()
        for name in su.FILES:
            (folder / name).write_bytes(self.payload[name])
        su.record("pending", self.sha)
        with (
            patch.dict(os.environ, {"TRAINUI_HEARTBEAT_FILE": str(beat)}),
            patch.object(su, "launch", side_effect=launch),
            patch.object(su, "stop"),
            patch.object(su.time, "monotonic", side_effect=lambda: clock[0]),
            patch.object(su.time, "sleep", side_effect=advance),
            self.assertRaises(Finished),
        ):
            su.supervise()
        self.assertEqual(starts, [self.sha, ""])
        self.assertEqual(su.revision("bad"), self.sha)
