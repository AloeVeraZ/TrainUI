# Train UI XL Trackside

## V2 at New Dorp

Trackside was commissioned for a bar near New Dorp on the Staten Island Railway. The installer skips route and station selection.
The two columns always point toward St. George and Tottenville.

<a href="#what-is-different"><img src="../../assets/images/train-ui-trackside.webp" width="350" alt="New Dorp preview with a St. George train two minutes away"></a>

*Preview with sample arrivals. The board uses the [XL hardware](../README.md#parts)
and the [Trackside branch](https://github.com/AloeVeraZ/TrainUI/tree/trackside/Train%20UI%20XL/Train%20UI%20XL%20Trackside) for its software.*

## What is different

- The clock and date are enlarged for viewing across a room, with responsive
  sizing so the full weekday and month remain readable.
- Departure numbers and their `MIN` labels are enlarged to the largest size
  that fits each portrait card without clipping.
- The live indicator stays steady. Mint marks the next train when it is five
  minutes away or closer. Amber indicates an offline feed. The board has no
  flashing countdowns or animated background. Only a miniature train moves
  along the existing divider during the final five minutes. It pauses for
  a reported delay and leaves as the next trip replaces a due train. The
  background stays open until a direction reaches two minutes or DUE. Only
  that direction receives a rounded highlight.
- The five-day forecast stays in place. The existing footer shows the SIR
  service summary. On a timeout or an alert feed at least 15 minutes old,
  it marks the last known status with the original MTA update time and retries
  every minute. This report survives restarts in
  `~/.local/state/trainui-trackside/service.json`. The live indicator and train
  times use the separate arrivals feed. Outdated predictions are cleared.
- System health is compact and stays at the bottom with only CPU temperature,
  uptime, IP address, and Wi-Fi connection.

The Trackside installer uses separate application, configuration, log, Wi-Fi,
schedule, and systemd names so it does not overwrite a regular Train UI XL
installation. Its setup hotspot is **TrainUI-TS** with password
**TRAINUI1** at `http://10.42.0.1`.

## Install

Use Raspberry Pi OS 32-bit with Desktop, enable SSH, add the 2.4 GHz network in
Raspberry Pi Imager, and run this as the normal Pi user:

```bash
curl -fsSL https://raw.githubusercontent.com/AloeVeraZ/TrainUI/trackside/Train%20UI%20XL/Train%20UI%20XL%20Trackside/installer/install.sh | bash
```

Trackside always shows New Dorp on the Staten Island Railway. Answer `Y` or `N` for daily display sleep.
Enter times as exactly four digits in 24-hour `HHMM` format: `2300` is 11:00
PM, `0800` is 8:00 AM, and `2400` is midnight.

## Automatic updates

After upgrading an older installation, reboot once to load the new launcher.
Trackside downloads its dashboard only from the `trackside` branch and follows [the XL update schedule](../README.md#automatic-dashboard-updates)
using its own runtime, schedule and release history. Its installer includes the
shared launcher and supervisor from the parent XL installer directory.

## Commands

```bash
# Update Trackside, or review the sleep schedule
curl -fsSL https://raw.githubusercontent.com/AloeVeraZ/TrainUI/trackside/Train%20UI%20XL/Train%20UI%20XL%20Trackside/installer/install.sh | bash

# Change only the Trackside display schedule
trainui-trackside-schedule

# View the Trackside log
tail -f "$HOME/TrainUI-Trackside/Train UI XL/Train UI XL Trackside/trainui-trackside.log"
```

Scheduled sleep powers down only the display. The logged-in desktop and
Trackside app remain active, so wake time returns directly to the dashboard.

## Hardware and assembly

Use the shared [parts and CAD files](../README.md) and the
[step-by-step assembly guide](../Assembly%20Guide/). The enclosure, screen,
Raspberry Pi Zero W orientation, power wiring, and fasteners are unchanged.
