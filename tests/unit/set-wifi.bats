#!/usr/bin/env bats
# Tests for kiosk/xibo-set-wifi.sh — the NetworkManager keyfile writer.

REPO_ROOT="$(cd "${BATS_TEST_DIRNAME}/../.." && pwd)"

@test "xibo-set-wifi.sh exits non-zero with no SSID" {
    run bash "$REPO_ROOT/kiosk/xibo-set-wifi.sh"
    [ "$status" -ne 0 ]
}

# Runs the real script, with its folder, nmcli and chown replaced: set_wifi SSID [PASSWORD]
set_wifi() {
    R="$BATS_TEST_TMPDIR/root"; mkdir -p "$R/bin" "$R/etc"
    printf '#!/bin/sh\n' | tee "$R/bin/nmcli" > "$R/bin/chown"; chmod +x "$R"/bin/*
    sed "s#/etc\([/ ]\)#$R/etc\1#g" "$REPO_ROOT/kiosk/xibo-set-wifi.sh" > "$R/set-wifi.sh"
    PATH="$R/bin:$PATH" run bash "$R/set-wifi.sh" "$@"
}

written() { find "$R/etc" -type f | grep -q .; }

# The check of the first window of the kickstart: kickstart_check VALUE
kickstart_check() {
    awk '/^_validate_nm_string\(\) \{/{p=1} p{print} p && /^}/{exit}' \
        "$REPO_ROOT/kickstart/xiboplayer-kiosk.ks" > "$BATS_TEST_TMPDIR/check.sh"
    [ -s "$BATS_TEST_TMPDIR/check.sh" ]
    run bash -c '. "$1"; _validate_nm_string SSID "$2"' _ "$BATS_TEST_TMPDIR/check.sh" "$1"
}

@test "an ordinary network is written, also with accents, spaces and brackets" {
    for name in Hall 'Cafè del Mar' 'Sala [2]' "L'Hospitalet 5G"; do
        rm -rf "$BATS_TEST_TMPDIR/root"
        set_wifi "$name" 'correct horse [1] ñ'
        [ "$status" -eq 0 ]
        [[ "$output" != *"Invalid regular expression"* ]]
        written
        kickstart_check "$name"
        [ "$status" -eq 0 ]
        [ -z "$output" ]
    done
}

@test "a name or a password with a control character is refused, and nothing is written" {
    for bad in $'Hall\nautoconnect=false' $'Hall\n' $'Hall\tx' $'Hall\rx' $'Hall\x1bx' $'Hall\x7fx'; do
        set_wifi "$bad" correct-horse
        [ "$status" -eq 2 ]
        ! written || false
        set_wifi Hall "$bad"
        [ "$status" -eq 2 ]
        ! written || false
        kickstart_check "$bad"
        [ "$status" -ne 0 ]
    done
}

@test "a name with the head of a section of the file is refused" {
    for bad in '[connection]' 'x[wifi-security]'; do
        set_wifi "$bad" correct-horse
        [ "$status" -eq 2 ]
        ! written || false
        kickstart_check "$bad"
        [ "$status" -ne 0 ]
    done
}

@test "xibo-set-wifi.sh writes keyfile with 0600 permissions" {
    grep -q 'chmod 600' "$REPO_ROOT/kiosk/xibo-set-wifi.sh"
}

@test "xibo-set-wifi.sh umasks 077 before writing" {
    grep -q 'umask 077' "$REPO_ROOT/kiosk/xibo-set-wifi.sh"
}

@test "xibo-set-wifi.sh uses nmcli by id, not by filename" {
    grep -q 'nmcli connection up "\$SSID"' "$REPO_ROOT/kiosk/xibo-set-wifi.sh"
}

@test "xibo-set-wifi.sh never passes psk on nmcli cli argument" {
    # The leak window we're closing — psk must NEVER appear adjacent
    # to an nmcli command line. Excludes comment lines (the script's
    # header block explains WHY this is forbidden).
    ! grep -v '^#' "$REPO_ROOT/kiosk/xibo-set-wifi.sh" \
        | grep -v '^\s*#' \
        | grep -E 'nmcli.*password[= ]'
}

@test "xibo-set-wifi.sh sanitises SSID for filename" {
    grep -q "tr -c '\[:alnum:\]._-' '_'" "$REPO_ROOT/kiosk/xibo-set-wifi.sh"
}

@test "kickstart never passes the PSK on an nmcli cli argument" {
    ! grep -v '^#' "$REPO_ROOT/kickstart/xiboplayer-kiosk.ks" \
        | grep -v '^\s*#' \
        | grep -E 'nmcli.*password[= ]'
}
