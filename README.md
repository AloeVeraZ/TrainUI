# Train UI

I built a subway board for my room so I could look up and decide whether to leave now or wait for the next train. It reads the MTA's public feeds directly. No account or API key is required.

[Build Mainline](https://github.com/AloeVeraZ/TrainUI/tree/main/Train%20UI%20XL#install) · [Build Trackside](https://github.com/AloeVeraZ/TrainUI/tree/trackside/Train%20UI%20XL/Train%20UI%20XL%20Trackside#install) · [Build Mini](Train%20UI%20Mini/) · [XL CAD files](#xl-cad-files)

## V2

I kept the original Raspberry Pi Zero W, 10.1 inch screen and printed frame. The big change was deciding what I needed to see from across the room. On my board, the next train gets the most space. For a bar near New Dorp, I kept both directions side by side.

| [Mainline](https://github.com/AloeVeraZ/TrainUI/tree/main/Train%20UI%20XL) | [Trackside](https://github.com/AloeVeraZ/TrainUI/tree/trackside/Train%20UI%20XL/Train%20UI%20XL%20Trackside) |
| --- | --- |
| <a href="https://github.com/AloeVeraZ/TrainUI/tree/main/Train%20UI%20XL"><img src="assets/images/train-ui-xl.png" width="420" alt="My wall display showing a D train four minutes from Bay 50 St and a service delay"></a> | <a href="https://github.com/AloeVeraZ/TrainUI/tree/trackside/Train%20UI%20XL/Train%20UI%20XL%20Trackside"><img src="assets/images/train-ui-trackside.webp" width="322" alt="Trackside preview at New Dorp with trains toward St. George and Tottenville above a five day forecast"></a> |
| **Photo of my board.** At 9:09 PM the train to Coney Island was four minutes away. The yellow alert explained why trains were running late. | **Preview with sample arrivals.** The clock and departures stay large enough to read across the bar. Only the little train moves. |
| Choose a station and route. The sky over the Manhattan Bridge follows local weather and daylight. | Fixed to New Dorp on the Staten Island Railway. The five day forecast stays under the two columns. |
| [Mainline installer on `main`](https://github.com/AloeVeraZ/TrainUI/tree/main/Train%20UI%20XL/installer) | [Trackside installer on `trackside`](https://github.com/AloeVeraZ/TrainUI/tree/trackside/Train%20UI%20XL/Train%20UI%20XL%20Trackside/installer) |

### What changed

**An estimate and an arrival look different.** In the last five minutes, a little train moves along a gray rail based on the predicted time. It pauses on a reported delay. At two minutes, the row gets a rounded highlight. On Mainline, **DUE** means less than 30 seconds remain. **HERE** flashes only after the MTA reports a train stopped at that platform. When the next trip takes over, the train pulls away.

**A late alert feed no longer wipes out the report.** Both layouts keep the last confirmed service status and its original MTA timestamp through an outage or restart. The board labels it as last known and retries every minute. Arrival predictions expire separately, so a saved alert can't keep an old train on screen.

**The board can recover on its own.** Mainline draws the clock and station before the network connects. It reuses the skyline and moves small sprites, including a bridge train drawn by a C renderer. A watchdog restarts the app if its heartbeat stops for 45 seconds.

**Each layout follows its own branch.** The XL checks at startup and hourly. A tested dashboard update can activate at startup, during scheduled sleep or at wake time. Without a sleep schedule it waits until local midnight. A failed trial restores the previous dashboard. [How updates and rollback work](https://github.com/AloeVeraZ/TrainUI/tree/main/Train%20UI%20XL#automatic-dashboard-updates)

**Upgrading from V1?** Run the [Mainline installer](https://github.com/AloeVeraZ/TrainUI/tree/main/Train%20UI%20XL#install) or [Trackside installer](https://github.com/AloeVeraZ/TrainUI/tree/trackside/Train%20UI%20XL/Train%20UI%20XL%20Trackside#install) once, then reboot to load the new launcher. You can reuse the frame and screen.

## V1

The first XL put both directions in separate boxes above a scrolling service message, weather and system health. I could see everything up close, but long labels sometimes clipped. A frozen countdown could also look perfectly believable.

Here is the same sample trip on the original screen and on Mainline today. Both show two minutes to Manhattan and seven to Coney Island.

| V1 · Original XL | V2 · Mainline |
| --- | --- |
| <a href="https://github.com/AloeVeraZ/TrainUI/tree/e3b8258bde0b8e315d86c5d83659ca51bdf77a55/Train%20UI%20XL"><img src="assets/images/train-ui-v1.webp" width="300" alt="Original two column layout with a large system health panel"></a> | <a href="https://github.com/AloeVeraZ/TrainUI/tree/main/Train%20UI%20XL"><img src="assets/images/train-ui-mainline.webp" width="300" alt="Mainline with stacked directions and a highlighted Manhattan train on the approach rail"></a> |

[View the original V1 code](https://github.com/AloeVeraZ/TrainUI/tree/e3b8258bde0b8e315d86c5d83659ca51bdf77a55/Train%20UI%20XL)

## Choose a version

V1 and V2 describe the XL software. **Train UI Mini** is a separate build for a 2.13 inch e-paper display and an ESP32-S3. It shows arrivals, service status, temperature and time.

<a href="Train%20UI%20Mini/"><img src="assets/images/train-ui-mini.jpg" width="420" alt="Train UI Mini e-paper display"></a>

[Build the Mini](Train%20UI%20Mini/) · [XL parts](https://github.com/AloeVeraZ/TrainUI/tree/main/Train%20UI%20XL#parts) · [XL assembly guide](Train%20UI%20XL/Assembly%20Guide/)

## XL CAD files

| File | Use |
| --- | --- |
| [case for screen.step](Train%20UI%20XL/CAD/case%20for%20screen.step) | Full STEP assembly for reference and editing |
| [Only 3DP files.step](Train%20UI%20XL/CAD/Only%203DP%20files.step) | **Only the parts that need to be 3D printed** |
| [case for screen.f3z](Train%20UI%20XL/CAD/case%20for%20screen.f3z) | Editable Fusion 360 archive |

Use **Only 3DP files.step** when you only want the printable enclosure pieces. It leaves out the reference electronics and hardware from the full assembly.
