import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from installer.fixed_panel import configure, xl_edid


class FixedPanelTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.edid = bytearray(256)
        self.edid[1:7] = b"\xff" * 6
        self.edid[54:62] = bytes([1, 1, 0, 0, 64, 88, 0, 32])
        self.edid[126] = 1
        self.edid[127] = -sum(self.edid) % 256
        self.hotplug = self.file("module/vc4/parameters/force_hotplug", b"0\n")
        self.override = self.file("kernel/debug/dri/0/HDMI-A-1/edid_override", b"")
        self.file("module/drm/parameters/edid_firmware", b"\n")
        self.file("class/drm/card0-HDMI-A-1/status", b"connected\n")
        self.file("class/drm/card0-HDMI-A-1/edid", self.edid)

    def file(self, name, data):
        f = self.root / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
        return f

    def test_apply_and_restore(self):
        configure("start", self.root)
        self.assertEqual(self.hotplug.read_text(), "1")
        self.assertEqual(self.override.read_bytes(), self.edid)
        configure("stop", self.root)
        self.assertEqual(self.hotplug.read_text(), "0")
        self.assertEqual(self.override.read_bytes(), b"reset")

    def test_reject_corruption_truncation_and_wrong_resolution(self):
        self.assertFalse(xl_edid(self.edid[:128]))
        self.edid[-1] = 1
        self.assertFalse(xl_edid(self.edid))
        self.edid[-1] = 0
        self.edid[56] += 1
        self.edid[127] -= 1
        self.assertFalse(xl_edid(self.edid))

    def test_preserve_overrides(self):
        self.override.write_bytes(b"owner")
        with self.assertRaises(ValueError):
            configure("start", self.root)
        self.assertEqual(self.override.read_bytes(), b"owner")
        self.assertEqual(self.hotplug.read_text(), "0\n")

    def test_rollback_on_mismatched_readback(self):
        with patch.object(Path, "read_bytes", side_effect=[b"", bytes(self.edid), b"bad"]):
            with self.assertRaises(OSError):
                configure("start", self.root)
        self.assertEqual(self.override.read_bytes(), b"reset")
        self.assertEqual(self.hotplug.read_text(), "0")

    def test_skip_multiple_outputs(self):
        self.file("class/drm/card0-HDMI-A-2/status", b"connected")
        with self.assertRaises(ValueError):
            configure("start", self.root)
        self.assertEqual(self.override.read_bytes(), b"")
