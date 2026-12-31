#!/usr/bin/env bats
# Tests for who a keyboard shortcut runs as.

REPO_ROOT="$(cd "${BATS_TEST_DIRNAME}/../.." && pwd)"

setup() {
    export FAKE_BIN="$BATS_TEST_TMPDIR/bin" SESSION="$BATS_TEST_TMPDIR/session"
    mkdir -p "$FAKE_BIN"
    fake who 'printf "helper   ttyS0\nxibo     seat0\nxibo     tty2\n"'
    fake id 'echo 968'
    # runuser -u USER -- env NAME=VALUE... COMMAND
    fake runuser 'case "$*" in *show-environment) echo WAYLAND_DISPLAY=wayland-3 ;; *) echo "$@" ;; esac'
    fake loginctl 'case "$1" in show-seat) echo 2 ;; show-session) cat "$SESSION" ;; esac'
    printf 'Name=xibo\nType=wayland\nClass=user\n' > "$SESSION"
    export PATH="$FAKE_BIN:$PATH"
}

# fake NAME SCRIPT — a program that answers what the script says.
fake() {
    printf '#!/bin/bash\n%s\n' "$2" > "$FAKE_BIN/$1"
    chmod +x "$FAKE_BIN/$1"
}

shortcut() {
    run bash "$REPO_ROOT/kiosk/xibo-keyd-run.sh" /usr/bin/something
    [ "$status" -eq 0 ]
}

@test "a shortcut runs as the user of the screen, also when somebody else logged in first" {
    shortcut
    [[ "$output" == "-u xibo -- env "*"XDG_RUNTIME_DIR=/run/user/968 "*"WAYLAND_DISPLAY=wayland-3 /usr/bin/something" ]]
}

@test "a shortcut does not run as the login screen or as a text console" {
    fake who 'echo "xibo     tty2"'
    printf 'Name=gdm\nType=wayland\nClass=greeter\n' > "$SESSION"
    shortcut
    [[ "$output" == "-u xibo "* ]]
    printf 'Name=root\nType=tty\nClass=user\n' > "$SESSION"
    shortcut
    [[ "$output" == "-u xibo "* ]]
}

@test "a shortcut still finds the user without loginctl" {
    fake who 'echo "xibo     tty2"'
    fake loginctl 'exit 1'
    shortcut
    [[ "$output" == "-u xibo "* ]]
}
