<div align="center">

# Train UI XL

### V2 Mainline

[![Platform](https://img.shields.io/badge/Platform-Raspberry_Pi_OS-c51a4a?style=flat-square&logo=raspberrypi&logoColor=white)](https://www.raspberrypi.com/software/)
[![Code](https://img.shields.io/badge/Code-Python-3776ab?style=flat-square&logo=python&logoColor=white)](timertest.py)
[![Data](https://img.shields.io/badge/Data-MTA_Realtime-2563eb?style=flat-square)](https://www.mta.info/developers)

<a href="#overview"><img src="../assets/images/train-ui-xl.png" width="420" alt="My V2 board at Bay 50 St with a four minute Coney Island train and a delay alert"></a>

[Parts](#parts) • [CAD](#cad-files) • [Assembly](Assembly%20Guide/) • [Install](#install) • [Commands](#commands)

</div>

---

## Overview

This guide follows [Mainline on `main`](https://github.com/AloeVeraZ/TrainUI/tree/main/Train%20UI%20XL). The photo shows my V2 board running at Bay 50 St. [Compare V2 and V1](../README.md#v1) or [install Trackside for New Dorp](https://github.com/AloeVeraZ/TrainUI/tree/trackside/Train%20UI%20XL/Train%20UI%20XL%20Trackside#install).

I built Train UI XL around a Raspberry Pi Zero W and a 10.1-inch screen. It shows arrivals, service alerts, weather, time, and Pi health, then starts itself whenever the Pi boots.

The portrait dashboard uses a 600 × 1024 canvas. The clock and station appear before
the network connects. The skyline shows a stylized Manhattan Bridge with cars on
the upper deck, a train and paths below, and a ferry on the river. The scenery
is decorative and pauses during scheduled sleep. Weather and daylight follow
the station forecast and observation.

During the last five minutes, a small train approaches the platform according
to the ETA. It pauses on a reported delay. Mint becomes a full highlight
at two minutes. Amber marks a reported delay or an active advisory. DUE means the
prediction is less than 30 seconds away, with a 20-second grace period. HERE requires
a recent STOPPED_AT observation at that platform and expires after 45 seconds.
HERE pulses as the doors open. When a new trip takes over after DUE or HERE,
the previous train rolls off the display. Positions illustrate timing.

A small C renderer builds the bridge train once. Tk moves cached
sprites at up to 16 frames per second. The first run compiles
the bundled C source at low priority in the background and caches the library under
`~/.cache/trainui/`. A built-in Pillow sprite keeps the animation running on systems
without a compiler. The weather scene is cached separately.

Delay minutes only appear when supplied by the feed. Long service alerts advance a page
every ten seconds. Arrivals expire two minutes after the feed timestamp.

Service alerts have their own timestamp. If a request fails or the MTA service feed
is 15 minutes old, the panel shows the last known report and its original local
date and time. It retries once a minute. A first delayed response can supply
a historical report. Without a report, the panel stays in the checking state.
The last report for the selected route and station survives restarts in
`~/.local/state/trainui/service.json`. The footer tracks arrivals separately.

Weather comes from [Open-Meteo](https://open-meteo.com/) at the selected station.
The coordinate lookup in `stations.json` uses stop positions from the
[MTA subway GTFS feed](https://rrgtfsfeeds.s3.amazonaws.com/gtfs_subway.zip).
To show the weather somewhere else, put a file called `weather.json` next to the
station's `config.json`, for example in `~/.config/trainui/`, then restart the app.

```json
{"latitude": 40.58884, "longitude": -73.98377}
```

### Trackside edition

[Trackside](https://github.com/AloeVeraZ/TrainUI/tree/trackside/Train%20UI%20XL/Train%20UI%20XL%20Trackside) uses the same enclosure and its own installer.
It always shows New Dorp on the Staten Island Railway, with St. George and
Tottenville side by side. The forecast stays below the departures. Only the
approach train moves. Trackside downloads updates from `trackside`.

> [!WARNING]
> This build needs soldering. Keep power disconnected. Feed the cut Micro-USB cable through the printed back **before soldering**, verify polarity with a multimeter, solder red to `V` and black to `G`, insulate every unused wire, and check for a `V`–`G` short before power-up.

## Parts

This is the bill of materials for the XL build.

| Qty. | Core part |
| ---: | --- |
| 1 | Original Raspberry Pi Zero W |
| 1 | 10.1-inch 1024 × 600 HDMI display |
| 1 | MicroSD card |
| 1 | Stable 5V power supply |

### Cables and hardware

<table>
  <tr>
    <td width="33%" valign="top" align="center">
      <a href="https://www.amazon.com/dp/B0G5YZJLVZ"><img src="Assembly%20Guide/images/parts/usb-c-to-micro-usb-adapter.jpg" width="240" alt="USB-C female to Micro-USB male adapter cable"></a><br>
      <strong><a href="https://www.amazon.com/dp/B0G5YZJLVZ">USB-C to Micro-USB adapter lead</a></strong><br>
      Becomes the internal Pi power lead.
    </td>
    <td width="33%" valign="top" align="center">
      <a href="https://www.amazon.com/dp/B0CNGV7FQJ"><img src="Assembly%20Guide/images/parts/angled-mini-hdmi-cable.jpg" width="240" alt="Angled HDMI to mini-HDMI cable"></a><br>
      <strong><a href="https://www.amazon.com/dp/B0CNGV7FQJ">90-degree HDMI to mini-HDMI cable</a></strong><br>
      Connects the Pi to the screen.
    </td>
    <td width="33%" valign="top" align="center">
      <a href="https://www.amazon.com/dp/B0D5V3TZLB"><img src="Assembly%20Guide/images/parts/heat-set-inserts.jpg" width="240" alt="M2 through M5 heat-set insert kit"></a><br>
      <strong><a href="https://www.amazon.com/dp/B0D5V3TZLB">M2–M5 heat-set inserts</a></strong><br>
      Adds metal threads to the printed parts.
    </td>
  </tr>
  <tr>
    <td width="33%" valign="top" align="center">
      <a href="https://www.amazon.com/dp/B0F3WVBGCP"><img src="Assembly%20Guide/images/parts/usb-c-panel-mount.jpg" width="240" alt="USB-C female panel-mount socket boards"></a><br>
      <strong><a href="https://www.amazon.com/dp/B0F3WVBGCP">USB-C panel-mount socket</a></strong><br>
      Becomes the outside power inlet.
    </td>
    <td width="33%" valign="top" align="center">
      <a href="https://www.amazon.com/dp/B0F87W7P59"><img src="Assembly%20Guide/images/parts/micro-usb-cable.jpg" width="240" alt="Short 90-degree Micro-USB male-to-male cable"></a><br>
      <strong><a href="https://www.amazon.com/dp/B0F87W7P59">Short 90-degree Micro-USB cable</a></strong><br>
      Keeps the internal power run compact.
    </td>
    <td width="33%" valign="top" align="center">
      <a href="https://www.amazon.com/dp/B0FF4TDYKZ"><img src="Assembly%20Guide/images/parts/countersunk-fasteners.jpg" width="240" alt="Countersunk M2, M2.5, and M3 fastener assortment"></a><br>
      <strong><a href="https://www.amazon.com/dp/B0FF4TDYKZ">Countersunk fasteners</a></strong><br>
      Holds low-profile parts flush.
    </td>
  </tr>
  <tr>
    <td colspan="3" align="center">
      <table width="67%">
        <tr>
          <td width="50%" valign="top" align="center">
            <a href="https://www.amazon.com/dp/B0FGJ9FRGQ"><img src="Assembly%20Guide/images/parts/m3-fasteners.jpg" width="240" alt="M3 socket-head screw, nut, and washer assortment"></a><br>
            <strong><a href="https://www.amazon.com/dp/B0FGJ9FRGQ">M3 socket-head fasteners</a></strong><br>
            Use four M3 × 25 mm screws to close the case.
          </td>
          <td width="50%" valign="top" align="center">
            <a href="https://www.amazon.com/dp/B07ZH9GJWP"><img src="Assembly%20Guide/images/parts/self-tapping-screws.jpg" width="240" alt="Small black self-tapping screw assortment"></a><br>
            <strong><a href="https://www.amazon.com/dp/B07ZH9GJWP">Small self-tapping screws</a></strong><br>
            Secures light internal parts.
          </td>
        </tr>
      </table>
    </td>
  </tr>
</table>

**Tools:** soldering iron, wire cutters, wire strippers, multimeter, heat-shrink, heat-set tip, and matching hand tools.

## CAD files

| File | Use |
| --- | --- |
| [case for screen.step](CAD/case%20for%20screen.step) | Complete STEP assembly |
| [Only 3DP files.step](CAD/Only%203DP%20files.step) | **3D-printed parts only** |
| [case for screen.f3z](CAD/case%20for%20screen.f3z) | Editable Fusion 360 archive |

If you only want to slice or print the enclosure, download **Only 3DP files.step**. The full STEP and Fusion archive also include reference assembly content.

## Assembly

The [step-by-step assembly guide](Assembly%20Guide/) covers the faceplate, screen, Pi, power inlet, wiring, and final enclosure.

## Install

1. Use [Raspberry Pi Imager](https://www.raspberrypi.com/software/) to install Raspberry Pi OS 32-bit with Desktop.
2. Add 2.4 GHz Wi-Fi, enable SSH, and create your user.
3. Connect the screen, SSH into the Pi, and run:

```bash
curl -fsSL https://raw.githubusercontent.com/AloeVeraZ/TrainUI/main/Train%20UI%20XL/installer/install.sh | bash
```

Choose a train and station, then answer `Y` or `N` for daily display sleep. Enter exactly four digits in 24-hour `HHMM` format: `2300` is 11:00 PM, `0800` is 8:00 AM, and `2400` is midnight. The installer then sets automatic startup and Wi-Fi recovery and reboots.

If the Pi stays offline for 30 seconds, join **TrainUI** with password **TRAINUI1** and open `http://10.42.0.1`. The screen shows these setup details only while the hotspot is active.

## Update, change stations, or change sleep time

Run the same command again. Normal reruns use the fast update path: they download only the small XL runtime files, skip unchanged system setup, and do not reboot. You can change both the train/station and daily sleep times during the update:

```bash
curl -fsSL https://raw.githubusercontent.com/AloeVeraZ/TrainUI/main/Train%20UI%20XL/installer/install.sh | bash
```

## Automatic dashboard updates

Devices running a previous installer need the updated installer once, followed by
one reboot so the desktop loads the new launcher. Set the Pi's local time zone
with `raspi-config`. The regular XL, XL image and Trackside share a supervisor.
Each installation checks `AloeVeraZ/TrainUI` at startup and every hour.
Mainline and the XL image follow `main`. The [New Dorp Trackside installer](https://github.com/AloeVeraZ/TrainUI/tree/trackside/Train%20UI%20XL/Train%20UI%20XL%20Trackside)
and its updater follow `trackside`. Run that installer once and reboot to migrate
a bar display from the earlier shared channel. Publish dashboard changes to the
matching branch. Apply shared launcher fixes to both branches.

- The last working dashboard starts independently of Wi-Fi. A previously staged
  version can start offline. A new version found in the first four minutes of
  startup can take effect immediately.
- After startup, a tested update waits for the configured sleep interval or the
  wake minute. With sleep disabled, it activates between 00:00 and 00:10 local
  time. Only the dashboard process restarts.
- The supervisor fetches a fixed list of files over HTTPS at one GitHub commit.
  It checks that the requirements match and smoke-tests the candidate as the
  desktop user. The visible clock must keep advancing through a 75-second trial.
  An early crash, missing heartbeat for 45 seconds or interrupted trial restores
  the previous app. A rejected commit stays blocked until a different build.
- The XL runtime includes `timertest.py`, `board.py` and `stations.json`. Trackside
  has its own `timertest.py`. Neither updater modifies the local checkout, system
  services, station selection or sleep schedule. New dependencies, launcher changes
  and system setup still require the installer. Protect write access to both branches
  because a published runtime runs as the Pi desktop user.
- Look in `~/.local/state/trainui/releases/` for the pending and active revision
  files. Trackside uses `~/.local/state/trainui-trackside/releases/`. An absent
  active revision means the installed copy is in use. The Pi image writes logs
  to `~/.local/state/trainui/trainui.log`.

## Commands

```bash
# Update TrainUI, change the station, and review the sleep schedule
curl -fsSL https://raw.githubusercontent.com/AloeVeraZ/TrainUI/main/Train%20UI%20XL/installer/install.sh | bash

# Change only the daily display sleep schedule
trainui-schedule

# View the log
tail -f "$HOME/TrainUI/Train UI XL/trainui.log"

# Check Wi-Fi setup
systemctl status trainui-wifi-setup.service
sudo journalctl -u trainui-wifi-setup.service --since today

```

Scheduled sleep powers down only the display. The desktop stays logged in and TrainUI keeps running, so wake time returns directly to the dashboard instead of a login screen.

## Quick fixes

| Problem | Check |
| --- | --- |
| SSH fails | Try the Pi's IP address and confirm SSH is enabled. |
| Screen stays blank | Let Raspberry Pi OS reach the desktop, then check the log. |
| Wi-Fi fails | Use 2.4 GHz, or join the setup hotspot after 30 seconds. |
| Rotation is wrong | Mount the screen at 270 degrees and rerun the installer. |

### Brief HDMI blackouts on a fixed Mainline panel

If the picture drops for a second while the app keeps running, check the
display cable, power supply and kernel log. Repeated HDMI or ELD messages
at the same time as a blackout can point to display detection. They do
not establish that the panel itself is healthy.

For a Pi Zero W dedicated to a single 1024 × 600 HDMI screen, this optional
service tells the kernel to skip repeated connection checks on HDMI-A-1.
It reuses the panel's own display timings.
It reads and validates the attached panel's EDID at each boot. It leaves the
mode, rotation and scheduled sleep commands alone. The service needs the
Raspberry Pi VC4 driver and the DRM debug interface. It refuses an invalid
panel, multiple HDMI ports or a preexisting override.

From a checkout of the `main` branch, run these commands in `Train UI XL`.
The dashboard updater cannot install a system service.

```bash
sudo install -D -m 0644 installer/fixed_panel.py /usr/local/lib/trainui/fixed_panel.py
sudo install -m 0644 installer/systemd/trainui-fixed-panel.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now trainui-fixed-panel.service
systemctl status trainui-fixed-panel.service
```

Before changing screens, run `sudo systemctl disable --now trainui-fixed-panel.service`
and reboot to resume automatic display detection.
This workaround cannot correct a loose cable or a power interruption.

### Frozen clock on a dedicated XL kiosk

If the clock stops, compare `timedatectl` with the dashboard log and check
`journalctl -k -b` for Xwayland faults. After a missed heartbeat or app exit,
the supervisor gives `xset q` eight seconds to respond. A timeout keeps the
release eligible for retry. A responsive display retains normal app rollback.

On a **dedicated Pi with desktop auto-login**, you can also enable desktop
recovery after two consecutive stalls. This ends every graphical session on
the Pi and reapplies the display schedule, at most once per 15 minutes.
It needs working noninteractive sudo for the systemctl command and the
installed schedule service. Leave it disabled on a shared desktop.

Update the installer files first (hourly dashboard downloads omit them).
For Mainline run `sudo touch /etc/trainui/recover-display`. For Trackside run
`sudo touch /etc/trainui-trackside/recover-display`. Remove that file to
disable resets. The recovery handles a stuck display server. A kernel hang
can still require a power cycle.

## Development

```bash
python3 -m unittest discover -s tests -v
python3 tests/validate_live_feeds.py
python3 timertest.py --smoke-test
```
