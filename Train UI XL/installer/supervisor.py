"""Watch the desktop app and activate complete, tested GitHub snapshots as its user."""

import hashlib
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

from power_schedule import CONFIG_PATH, read_config, schedule_is_sleeping

BASE = Path(__file__).resolve().parents[1]
STATE = Path.home() / ".local/state/trainui/releases"
FILES = ("timertest.py", "board.py", "stations.json", "requirements.txt")
REMOTE_DIR = "Train%20UI%20XL/"
EDITION = os.getenv("TRAINUI_EDITION") or "mainline"
BRANCH = {"mainline": "main", "trackside": "trackside"}[EDITION]
if EDITION == "trackside":
    BASE = BASE / "Train UI XL Trackside"
    STATE = Path.home() / ".local/state/trainui-trackside/releases"
    FILES = ("timertest.py", "requirements.txt")
    REMOTE_DIR += "Train%20UI%20XL%20Trackside/"
    CONFIG_PATH = Path("/etc/trainui-trackside/power-schedule.json")
REPO = "AloeVeraZ/TrainUI"
HEARTBEAT_TIMEOUT = 45
TRIAL_SECONDS = 75
CHECK_INTERVAL = 3600


def allowed(now, schedule, boot=False):
    if boot:
        return True
    if not schedule or not schedule.get("enabled"):
        return now.hour == 0 and now.minute < 10
    try:
        clock = now.strftime("%H:%M")
        return clock == schedule["wake_time"] or schedule_is_sleeping(
            clock, schedule["sleep_time"], schedule["wake_time"]
        )
    except (ValueError, KeyError, AttributeError):
        return False


def download(url, accept="application/octet-stream"):
    import urllib.request

    request = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "TrainUI-XL"})
    with urllib.request.urlopen(request, timeout=15) as response:
        content = response.read(1024 * 1024 + 1)
        if not 0 < len(content) <= 1024 * 1024:
            raise ValueError("Unexpected update size")
        return content


def revision(name):
    try:
        text = (STATE / name).read_text().strip()
        return text if re.fullmatch("[0-9a-f]{40}", text) else ""
    except OSError:
        return ""


def record(name, value):
    path = STATE / name
    if not value:
        path.unlink(missing_ok=True)
    elif revision(name) != value:
        temp = STATE / (name + ".new")
        with temp.open("w") as f:
            f.write(value + "\n")
            f.flush()
            os.fsync(f.fileno())
        temp.replace(path)


def directory(sha):
    return STATE / sha if sha else BASE


def check():
    """Runs in a separate, time-bounded process. Never touch the live installation."""
    sha = (
        download(f"https://api.github.com/repos/{REPO}/commits/{BRANCH}", "application/vnd.github.sha")
        .decode()
        .strip()
    )
    if not re.fullmatch("[a-f0-9]{40}", sha):
        raise ValueError(f"Invalid {BRANCH} revision")
    if sha in (revision("active"), revision("bad"), revision("unchanged")):
        record("pending", "")
        return
    if sha == revision("pending") and directory(sha).is_dir():
        return
    # An upstream revert must invalidate an older queued deployment.
    record("pending", "")
    cleanup()
    url = f"https://raw.githubusercontent.com/{REPO}/{sha}/{REMOTE_DIR}"
    payload = {name: download(url + name) for name in FILES}
    if payload["requirements.txt"] != (BASE / "requirements.txt").read_bytes():
        record("pending", "")
        raise ValueError("New dependencies require the installer")
    active = directory(revision("active"))
    if all((active / name).read_bytes() == value for name, value in payload.items()):
        record("pending", "")
        record("unchanged", sha)
        return
    with tempfile.TemporaryDirectory(dir=STATE, prefix="stage-") as temp:
        stage = Path(temp)
        for name, content in payload.items():
            (stage / name).write_bytes(content)
        subprocess.run(
            [sys.executable, str(stage / "timertest.py"), "--smoke-test"],
            check=True,
            cwd=stage,
            timeout=35,
        )
        target = directory(sha)
        if target.exists():
            shutil.rmtree(target)
        stage.rename(target)
    record("pending", sha)
    print("Staged", sha)


def initialize():
    STATE.mkdir(parents=True, exist_ok=True)
    # An explicit installer upgrade takes precedence over any cached release.
    baseline = hashlib.sha256(b"".join((BASE / name).read_bytes() for name in FILES)).hexdigest()[
        :40
    ]
    if revision("base") != baseline:
        for name in ("active", "pending", "bad", "unchanged", "trial"):
            record(name, "")
        record("base", baseline)
    if revision("trial") and revision("trial") == revision("active"):
        record("trial", "")
        record("pending", "")
    if revision("trial"):
        # Power was lost before the trial completed. Start with the known good app.
        record("bad", revision("trial"))
        record("pending", "")
        record("trial", "")
    for name in ("active", "pending"):
        sha = revision(name)
        if sha and not all((directory(sha) / item).is_file() for item in FILES):
            record(name, "")
    cleanup()


def cleanup():
    keep = {revision("active"), revision("pending")}
    for path in STATE.iterdir():
        if path.name not in keep and (
            path.name.startswith("stage-") or re.fullmatch("[a-f0-9]{40}", path.name)
        ):
            shutil.rmtree(path, ignore_errors=True)


def stop(proc):
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def launch(sha, heartbeat):
    heartbeat.unlink(missing_ok=True)
    path = directory(sha)
    print("Starting", sha or "installed dashboard")
    return subprocess.Popen([sys.executable, str(path / "timertest.py")], cwd=path)


def finish_trial(sha, healthy):
    if healthy:
        record("active", sha)
        record("unchanged", "")
        print("Activated", sha)
    else:
        record("bad", sha)
        print("Rolled back", sha)
    record("pending", "")
    record("trial", "")
    cleanup()


def display_stalled():
    """Only a hung X request establishes a stall. Auth and setup errors do not."""
    if not os.environ.get("DISPLAY"):
        return False
    try:
        subprocess.run(["xset", "q"], timeout=8, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return True
    except OSError:
        pass
    return False


def recover_display():
    """Opt in only on a dedicated auto-login kiosk. Limit resets across sessions."""
    if not CONFIG_PATH.with_name("recover-display").is_file():
        return
    marker = STATE / "display-restart"
    try:
        if marker.exists() and time.time() - marker.stat().st_mtime < 900:
            return
        marker.touch()
        print("Restarting stalled kiosk desktop")
        subprocess.run(["sudo", "-n", "systemctl", "--no-block", "restart",
                        "display-manager.service", CONFIG_PATH.parent.name + "-schedule-sync.service"],
                       check=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as exc:
        print("Display recovery failed:", exc)


def supervise():
    heartbeat = Path(os.environ["TRAINUI_HEARTBEAT_FILE"])
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    initialize()
    boot = time.monotonic()
    checked = boot
    next_check = boot + 5
    # A staged snapshot can be activated immediately even on an offline boot.
    trial = revision("pending")
    app = checker = None
    failures = stalls = 0
    try:
        while True:
            now = time.monotonic()
            if app is None:
                if trial:
                    record("trial", trial)
                app = launch(trial or revision("active"), heartbeat)
                started = last_seen = now
                previous = None
            try:
                modified = heartbeat.stat().st_mtime_ns
                if previous != modified:
                    previous, last_seen = modified, now
                    stalls = 0
            except FileNotFoundError:
                pass
            if app.poll() is not None or now - last_seen > HEARTBEAT_TIMEOUT:
                print("App exited or clock stopped")
                stop(app)
                app = None
                # Restarting Tk cannot repair a blocked Xwayland server. Keep
                # the current release and retry any interrupted trial on login.
                if display_stalled():
                    print("Display probe timed out, preserving dashboard release")
                    stalls += 1
                    if trial:
                        record("trial", "")
                    if stalls >= 2:
                        recover_display()
                    time.sleep(3)
                    continue
                stalls = 0
                failures += 1
                if trial:
                    finish_trial(trial, False)
                    trial = ""
                elif failures >= 3 and revision("active"):
                    record("bad", revision("active"))
                    record("active", "")
                    record("unchanged", "")
                time.sleep(3)
                continue
            if now - started >= TRIAL_SECONDS and now - last_seen < 10:
                failures = 0
                if trial:
                    finish_trial(trial, True)
                    trial = ""
            if checker:
                if now - checked > 140:
                    stop(checker)
                if checker.poll() is not None:
                    if checker.returncode:
                        next_check = now + (60 if now - boot < 180 else CHECK_INTERVAL)
                    checker = None
            pending = revision("pending") if not trial and not checker else ""
            if pending and allowed(datetime.now(), read_config(CONFIG_PATH), now - boot < 240):
                trial = pending
                stop(app)
                app = None
                continue
            if not checker and not trial and now >= next_check:
                checker = subprocess.Popen([sys.executable, __file__, "--check"])
                checked, next_check = now, now + CHECK_INTERVAL
            time.sleep(2)
    finally:
        stop(checker)
        stop(app)
        heartbeat.unlink(missing_ok=True)


if __name__ == "__main__":
    if "--check" in sys.argv:
        try:
            check()
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            print("Update deferred:", exc)
            sys.exit(1)
    else:
        supervise()
