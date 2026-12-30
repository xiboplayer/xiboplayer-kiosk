#!/usr/bin/env bats
# Tests for how the screen assistant is started: Ctrl+N and a USB stick.

REPO_ROOT="$(cd "${BATS_TEST_DIRNAME}/../.." && pwd)"

setup() {
    export FAKE_BIN="$BATS_TEST_TMPDIR/bin" CALLS="$BATS_TEST_TMPDIR/calls"
    mkdir -p "$FAKE_BIN"
    : > "$CALLS"
    fake systemd-run 0
    fake python3 0
    export PATH="$FAKE_BIN:$PATH"
}

# fake NAME STATUS — a program that only writes down how it was called.
fake() {
    printf '#!/bin/bash\nprintf "%%s" "%s" >> "$CALLS"\nprintf " <%%s>" "$@" >> "$CALLS"\necho >> "$CALLS"\nexit %s\n' \
        "$1" "$2" > "$FAKE_BIN/$1"
    chmod +x "$FAKE_BIN/$1"
}

@test "xibo-assistant runs under the systemd instance of the user" {
    run bash "$REPO_ROOT/kiosk/xibo-assistant"
    [ "$status" -eq 0 ]
    grep -q '^systemd-run <--user> .*<--> <python3> <-m> <xiboplayer_kiosk> <--assistant>$' "$CALLS"
    ! grep -q '^python3' "$CALLS"
}

@test "xibo-assistant passes on the stick and the display, and nothing that is not set" {
    unset DISPLAY
    WAYLAND_DISPLAY=wayland-7 run bash "$REPO_ROOT/kiosk/xibo-assistant" --plugged --device "/org/a b"
    [ "$status" -eq 0 ]
    grep -q '<--setenv=WAYLAND_DISPLAY>.*<--assistant> <--plugged> <--device> </org/a b>$' "$CALLS"
    ! grep -q '<--setenv=DISPLAY>' "$CALLS"
}

@test "xibo-assistant starts by itself when systemd-run does not work" {
    fake systemd-run 1
    run bash "$REPO_ROOT/kiosk/xibo-assistant" --plugged
    [ "$status" -eq 0 ]
    grep -q '^python3 <-m> <xiboplayer_kiosk> <--assistant> <--plugged>$' "$CALLS"
}

@test "Ctrl+N opens the assistant in the session of the kiosk user" {
    grep -qx 'n = command(/usr/share/xiboplayer-kiosk/xibo-keyd-run.sh /usr/share/xiboplayer-kiosk/xibo-assistant)' \
        "$REPO_ROOT/kiosk/keyd-xibo.conf"
}

@test "no key of the kiosk has two meanings" {
    repeated=$(grep -oE '^[a-z] = ' "$REPO_ROOT/kiosk/keyd-xibo.conf" | sort | uniq -d)
    [ -z "$repeated" ]
}

@test "sticks are watched after the first boot and beside the health check" {
    script="$REPO_ROOT/kiosk/gnome-kiosk-script.xibo.sh"
    line() { grep -n "$1" "$script" | head -1 | cut -d: -f1; }
    first_boot=$(line 'first-boot-done')
    watcher=$(line 'xiboplayer_kiosk.assistant.watcher')
    health=$(line '^while true; do')
    [ "$first_boot" -lt "$watcher" ] && [ "$watcher" -lt "$health" ]
    sed -n "$((watcher + 1))p" "$script" | grep -q '&$'
}

@test "the session leaves USB sticks to the assistant, which opens them to read only" {
    defaults="$REPO_ROOT/mkosi-extra/usr/share/glib-2.0/schemas/90_xiboplayer-kiosk.gschema.override"
    sed -n '/^\[org.gnome.desktop.media-handling\]/,/^\[/p' "$defaults" | grep -qx 'automount=false'
    script="$REPO_ROOT/kiosk/gnome-kiosk-script.xibo.sh"
    setting=$(grep -n '^gsettings set org.gnome.desktop.media-handling automount false$' "$script" | cut -d: -f1)
    watcher=$(grep -n 'xiboplayer_kiosk.assistant.watcher' "$script" | head -1 | cut -d: -f1)
    [ "$setting" -lt "$watcher" ]
}
