#!/usr/bin/env bash
set -uo pipefail
export PYTHONUNBUFFERED=1
XL_DIR="$(cd "$(dirname "$0")/.." && pwd)"
APP_DIR="$XL_DIR"
name=trainui
if [ "${TRAINUI_EDITION:-}" = trackside ]; then
    APP_DIR="$XL_DIR/Train UI XL Trackside"
    name=trainui-trackside
fi
TRAINUI_STATE_DIR="${XDG_STATE_HOME:-${HOME}/.local/state}/$name"
TRAINUI_LOG_FILE="${TRAINUI_LOG_FILE:-$TRAINUI_STATE_DIR/trainui.log}"
TRAINUI_LOCK_FILE="${XDG_RUNTIME_DIR:-/tmp}/$name-${UID}.lock"
TRAINUI_HEARTBEAT_FILE="${XDG_RUNTIME_DIR:-/tmp}/$name-${UID}.heartbeat"
TRAINUI_SCHEDULE_SLEEP_MARKER="/run/$name/display-sleep-v2"
export TRAINUI_HEARTBEAT_FILE

mkdir -p "$TRAINUI_STATE_DIR"
exec 9>"$TRAINUI_LOCK_FILE"
flock -n 9 || exit 0

# A dead Xwayland socket must not block startup or the keep-awake loop.
display_command() {
    timeout -k 2s 8s "$@"
}

rotate_display() {
    local display_output=""

    if [ -n "${WAYLAND_DISPLAY:-}" ] && command -v wlr-randr >/dev/null 2>&1; then
        for _ in $(seq 1 6); do
            display_output="$(display_command wlr-randr 2>/dev/null | awk '/^[^[:space:]]/ {print $1; exit}')"
            if [ -n "$display_output" ] && \
               display_command wlr-randr --output "$display_output" --transform 270 \
                   >>"$TRAINUI_LOG_FILE" 2>&1; then
                return 0
            fi
            sleep 0.25
        done
    fi

    if command -v xrandr >/dev/null 2>&1; then
        display_output="$(display_command xrandr --query 2>/dev/null | awk '/ connected/{print $1; exit}')"
        if [ -n "$display_output" ]; then
            display_command xrandr --output "$display_output" --rotate left \
                >>"$TRAINUI_LOG_FILE" 2>&1 || true
        fi
    fi
}

hide_pointer() {
    if [ -n "${DISPLAY:-}" ]; then
        local blank="$TRAINUI_STATE_DIR/blank.xbm"
        if [ ! -e "$blank" ]; then
            printf '%s\n' '#define blank_width 1' '#define blank_height 1' \
                'static unsigned char blank_bits[] = { 0x00 };' >"$blank"
        fi
        display_command xsetroot -cursor "$blank" "$blank" >/dev/null 2>&1 || true
        if command -v unclutter >/dev/null; then
            unclutter -idle 0.1 -root >/dev/null 2>&1 9>&- &
            pointer_pid=$!
        fi
    fi
}

keep_display_awake() {
    while true; do
        if [ -e "$TRAINUI_SCHEDULE_SLEEP_MARKER" ]; then
            sleep 2
            continue
        fi

        if command -v xset >/dev/null 2>&1; then
            display_command xset s off >/dev/null 2>&1 || true
            display_command xset s noblank >/dev/null 2>&1 || true
            display_command xset -dpms >/dev/null 2>&1 || true
            display_command xset dpms force on >/dev/null 2>&1 || true
        fi

        if [ -n "${WAYLAND_DISPLAY:-}" ] && command -v wlr-randr >/dev/null 2>&1; then
            display_command wlr-randr 2>/dev/null | awk '
                /^[^[:space:]]/ { output=$1 }
                /Enabled: no/ && output != "" { print output }
            ' | while IFS= read -r disabled_output; do
                display_command wlr-randr --output "$disabled_output" --on \
                    >>"$TRAINUI_LOG_FILE" 2>&1 || true
            done
        fi
        sleep 30
    done
}

if [ -f "$TRAINUI_LOG_FILE" ] && [ "$(stat -c %s "$TRAINUI_LOG_FILE")" -gt 1048576 ]; then
    mv -f "$TRAINUI_LOG_FILE" "$TRAINUI_LOG_FILE.old"
fi
printf '\n===== TrainUI startup: %s =====\n' "$(date)" >>"$TRAINUI_LOG_FILE"
hide_pointer
keep_display_awake 9>&- &
TRAINUI_DISPLAY_WATCHDOG_PID=$!

supervisor=""
cleanup() {
    if [ -n "$supervisor" ]; then
        kill "$supervisor" 2>/dev/null || true
        wait "$supervisor" 2>/dev/null || true
    fi
    kill "$TRAINUI_DISPLAY_WATCHDOG_PID" 2>/dev/null || true
    if [ -n "${pointer_pid:-}" ]; then kill "$pointer_pid" 2>/dev/null || true; fi
}
trap cleanup EXIT
trap 'exit 0' INT TERM
cd "$APP_DIR" || exit 1
rotate_display
while true; do
    "$APP_DIR/.venv/bin/python" "$XL_DIR/installer/supervisor.py" "$name" >>"$TRAINUI_LOG_FILE" 2>&1 &
    supervisor=$!
    wait "$supervisor"
    supervisor=""
    sleep 3
done
