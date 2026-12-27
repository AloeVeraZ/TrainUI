"""Opt-in Mainline workaround for intermittent detection on a fixed HDMI panel."""

import sys
from pathlib import Path


def xl_edid(data):
    """Accept a complete EDID whose first detailed timing is the XL panel."""
    if len(data) < 128 or data[:8] != b"\x00" + b"\xff" * 6 + b"\x00":
        return False
    if len(data) != 128 * (1 + data[126]) or not any(data[54:56]):
        return False
    if any(sum(data[i:i + 128]) % 256 for i in range(0, len(data), 128)):
        return False
    width = data[56] + ((data[58] >> 4) << 8)
    height = data[59] + ((data[61] >> 4) << 8)
    return (width, height) == (1024, 600)


def configure(action, root=Path("/sys")):
    # The Zero W has one physical HDMI port. Do not change multihead setups.
    ports = list((root / "class/drm").glob("card*-HDMI-A-*"))
    if len(ports) != 1 or not ports[0].name.endswith("-HDMI-A-1"):
        raise ValueError("Expected one HDMI-A-1 connector")
    port = ports[0]
    card = port.name.split("-")[0][4:]
    override = root / "kernel/debug/dri" / card / "HDMI-A-1/edid_override"
    hotplug = root / "module/vc4/parameters/force_hotplug"
    if action == "stop":
        # Called by systemd only after a successful start.
        try:
            override.write_bytes(b"reset")
        finally:
            hotplug.write_text("0")
        return
    if action != "start":
        raise ValueError("Expected start or stop")
    if hotplug.read_text().strip() != "0" or override.read_bytes():
        raise ValueError("HDMI override already in use")
    if (root / "module/drm/parameters/edid_firmware").read_text().strip():
        raise ValueError("Existing firmware EDID setting")
    data = (port / "edid").read_bytes()
    if (port / "status").read_text().strip() != "connected" or not xl_edid(data):
        raise ValueError("No connected XL panel with a valid 1024x600 EDID")

    # Pin detection and timing data only. Never switch modes, force power on,
    # or poll the connector. The scheduled sleep and wake commands stay in charge.
    override.write_bytes(data)
    try:
        if override.read_bytes() != data:
            raise OSError("EDID readback mismatch")
        hotplug.write_text("1")
        if hotplug.read_text().strip() != "1":
            raise OSError("Hotplug setting did not take effect")
    except OSError:
        configure("stop", root)
        raise
    print("Mainline fixed panel active on HDMI-A-1 (1024x600)")


if __name__ == "__main__":
    configure(sys.argv[1])
