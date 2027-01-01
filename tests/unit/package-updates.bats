#!/usr/bin/env bats
# The installed kiosk updates its own packages: in the daytime it may only
# download, because the packages of the players restart a running player.

bats_require_minimum_version 1.5.0

REPO_ROOT="$(cd "${BATS_TEST_DIRNAME}/../.." && pwd)"
UPDATE="$REPO_ROOT/kiosk/xibo-update.sh"
ENABLE="$REPO_ROOT/kiosk/xibo-enable-updates.sh"
UNITS="$REPO_ROOT/kiosk/systemd"

# The values a unit file gives to one key, one per line.
values() { sed -n "s/^$2=//p" "$1"; }

# A command that writes its name and arguments to the log, then runs its input.
fake() {
    { echo '#!/bin/bash'; echo "echo \"$1 \$*\" >> '$LOG'"; cat; } > "$BIN/$1"
    chmod +x "$BIN/$1"
}

setup() {
    [ ! -e /run/ostree-booted ] || skip "the update does nothing on an atomic system"
    BIN="$BATS_TEST_TMPDIR/bin"
    LOG="$BATS_TEST_TMPDIR/log"
    DB="$BATS_TEST_TMPDIR/installed"
    NEW="$BATS_TEST_TMPDIR/new"
    export XIBO_UPDATE_STATE="$BATS_TEST_TMPDIR/state"
    export XIBO_UPDATE_SOURCES="$BATS_TEST_TMPDIR/etc"
    export XIBO_UPDATE_RUN="$BATS_TEST_TMPDIR/run"
    export XIBO_UPDATE_ROOT="$BATS_TEST_TMPDIR/root"
    mkdir -p "$BIN" "$XIBO_UPDATE_RUN" "$XIBO_UPDATE_SOURCES/yum.repos.d" \
        "$XIBO_UPDATE_SOURCES/apt/sources.list.d" "$XIBO_UPDATE_ROOT/etc/systemd/system"
    touch "$LOG"
    export PATH="$BIN:$PATH"
    fake sleep <<< ''
    fake systemctl <<< "
case \"\$*\" in
    'list-units user@'*) echo 'user@1000.service loaded active running x' ;;
    *is-active*electron*) exit 0 ;;
    *is-active*) exit 3 ;;
    *is-enabled*) cat '$BATS_TEST_TMPDIR/enabled' 2>/dev/null ;;
    *' restart '*) exit \$(cat '$BATS_TEST_TMPDIR/restart' 2>/dev/null || echo 0) ;;
esac"
}

clock() { fake date <<< "echo $1"; }

fedora() {
    printf '[xibo-players]\n' > "$XIBO_UPDATE_SOURCES/yum.repos.d/xiboplayer.repo"
    printf 'xiboplayer-kiosk 1\nxiboplayer-electron 1\n' > "$DB"
    printf 'xiboplayer-kiosk 2\nxiboplayer-electron 1\n' > "$NEW"
    fake dpkg-query <<< 'exit 1'
    fake rpm <<< "
name=\${!#}
found=\$(grep \"^\$name \" '$DB')
case \"\$*\" in *--quiet*) [ -n \"\$found\" ]; exit ;; esac
[ -n \"\$found\" ] && echo \"\$found\" || { echo \"package \$name is not installed\"; exit 1; }"
    fake dnf <<< "
case \"\$*\" in
    *downloadonly*) exit \$(cat '$BATS_TEST_TMPDIR/broken' 2>/dev/null || echo 0) ;;
    check-upgrade*) cmp -s '$DB' '$NEW' || exit 100 ;;
    *)  if [ -e '$BATS_TEST_TMPDIR/locked' ]; then
            rm '$BATS_TEST_TMPDIR/locked'
            echo \"  - can't create transaction lock on .rpm.lock\"; exit 1
        fi
        cp '$NEW' '$DB' ;;
esac"
}

debian() {
    printf 'URIs: https://dl.xiboplayer.org/deb\n' > "$XIBO_UPDATE_SOURCES/apt/sources.list.d/xiboplayer.sources"
    printf 'xiboplayer-kiosk 1\nxiboplayer-chromium 1\n' > "$DB"
    printf 'xiboplayer-kiosk 2\nxiboplayer-chromium 1\n' > "$NEW"
    fake dpkg <<< ''
    fake dpkg-query <<< "grep \"^\${!#} \" '$DB' | sed 's/^/installed /'"
    fake apt-get <<< "
case \"\$*\" in
    *sourceparts*) exit \$(cat '$BATS_TEST_TMPDIR/broken' 2>/dev/null || echo 0) ;;
    *update) exit \$(cat '$BATS_TEST_TMPDIR/other' 2>/dev/null || echo 0) ;;
    -s*) cmp -s '$DB' '$NEW' || echo 'Inst xiboplayer-kiosk' ;;
    *download-only*) ;;
    *) cp '$NEW' '$DB' ;;
esac"
}

@test "at night the new version is installed and the running player starts again" {
    fedora; clock 03
    run "$UPDATE"
    [ "$status" -eq 0 ]
    grep -qx 'xiboplayer-kiosk 2' "$DB"
    grep -qx 'systemctl --user -M 1000@ restart xiboplayer-electron.service' "$LOG"
    run ! grep -q 'restart xiboplayer-chromium' "$LOG"
}

@test "only installed packages are named" {
    fedora; clock 03
    run "$UPDATE"
    [ "$status" -eq 0 ]
    grep -q '^dnf upgrade --cacheonly xiboplayer-kiosk xiboplayer-electron --assumeyes' "$LOG"
    run ! grep -E '^dnf .*(chromium|arexibo| package )' "$LOG"
}

@test "in the daytime it only downloads" {
    fedora
    for hour in 00 01 05 08 09 12 23; do
        clock "$hour"
        run "$UPDATE"
        [ "$status" -eq 0 ]
        grep -qx 'xiboplayer-kiosk 1' "$DB"
        [ -e "$XIBO_UPDATE_STATE/update-ready" ]
    done
    run ! grep -q ' restart ' "$LOG"
}

@test "the start of the computer installs what was downloaded, without the network" {
    fedora; clock 09
    "$UPDATE"
    : > "$LOG"
    run "$UPDATE" --at-start
    [ "$status" -eq 0 ]
    grep -qx 'xiboplayer-kiosk 2' "$DB"
    [ ! -e "$XIBO_UPDATE_STATE/update-ready" ]
    run ! grep -qE -- '--refresh| restart ' "$LOG"
}

@test "nothing new: nothing is installed and the player goes on" {
    fedora; clock 03; cp "$NEW" "$DB"
    run "$UPDATE"
    [ "$status" -eq 0 ]
    run ! grep -qE '^dnf upgrade --cacheonly| restart ' "$LOG"
    [ ! -e "$XIBO_UPDATE_STATE/update-ready" ]
}

@test "a repository that does not answer is an error" {
    fedora; clock 03; echo 1 > "$BATS_TEST_TMPDIR/broken"
    run "$UPDATE"
    [ "$status" -ne 0 ]
    grep -qx 'xiboplayer-kiosk 1' "$DB"
    grep -q 'xibo-players.skip_if_unavailable=0' "$LOG"
}

@test "a kiosk without our repository is an error" {
    fedora; clock 03; rm "$XIBO_UPDATE_SOURCES/yum.repos.d/xiboplayer.repo"
    run "$UPDATE"
    [ "$status" -ne 0 ]
    [[ "$output" == *"not set up"* ]]
}

@test "a taken lock is waited for" {
    fedora; clock 03; touch "$BATS_TEST_TMPDIR/locked"
    run "$UPDATE"
    [ "$status" -eq 0 ]
    grep -qx 'sleep 10' "$LOG"
    grep -qx 'xiboplayer-kiosk 2' "$DB"
}

@test "a player that did not start again is tried again the next time" {
    fedora; clock 03; echo 1 > "$BATS_TEST_TMPDIR/restart"
    run "$UPDATE"
    [ "$status" -ne 0 ]
    rm "$BATS_TEST_TMPDIR/restart"; : > "$LOG"
    run "$UPDATE"
    [ "$status" -eq 0 ]
    grep -q ' restart xiboplayer-electron.service' "$LOG"
    : > "$LOG"
    run "$UPDATE"
    run ! grep -q ' restart ' "$LOG"
}

@test "Debian: the new version is installed, and nothing but our packages" {
    debian; clock 03
    run "$UPDATE"
    [ "$status" -eq 0 ]
    grep -qx 'xiboplayer-kiosk 2' "$DB"
    grep -q '^apt-get .* install --only-upgrade --no-download xiboplayer-kiosk xiboplayer-chromium$' "$LOG"
    run ! grep -qE '^apt-get .*(upgrade$|dist-upgrade|unauthenticated)' "$LOG"
}

@test "Debian: another repository that does not answer does not stop ours" {
    debian; clock 03; echo 100 > "$BATS_TEST_TMPDIR/other"
    run "$UPDATE"
    [ "$status" -eq 0 ]
    grep -qx 'xiboplayer-kiosk 2' "$DB"
}

@test "Debian: our repository that does not answer is an error" {
    debian; clock 03; echo 100 > "$BATS_TEST_TMPDIR/other"; echo 100 > "$BATS_TEST_TMPDIR/broken"
    run "$UPDATE"
    [ "$status" -ne 0 ]
    grep -qx 'xiboplayer-kiosk 1' "$DB"
}

@test "the timer runs at night, and after the start when the night was missed" {
    run values "$UNITS/xiboplayer-kiosk-update.timer" OnCalendar
    [ "$output" = "*-*-* 03:30:00" ]
    [ "$(values "$UNITS/xiboplayer-kiosk-update.timer" RandomizedDelaySec)" = "1h" ]
    [ "$(values "$UNITS/xiboplayer-kiosk-update.timer" Persistent)" = "true" ]
}

@test "the units do nothing on the atomic kiosk" {
    for unit in "$UNITS"/*.service "$UNITS"/*.timer; do
        values "$unit" ConditionPathExists | grep -qx '!/run/ostree-booted'
    done
}

@test "the update at the start runs before the screen, and only with a download" {
    unit="$UNITS/xiboplayer-kiosk-update-at-start.service"
    [[ "$(values "$unit" Before)" == *display-manager.service* ]]
    values "$unit" ConditionPathExists | grep -qx /var/lib/xiboplayer-kiosk/update-ready
}

@test "the timer is enabled once: what the owner decides later stays" {
    run "$ENABLE"
    [ "$(grep -c '^systemctl preset xiboplayer-kiosk-update.timer' "$LOG")" -eq 1 ]
    run "$ENABLE"
    [ "$(grep -c '^systemctl preset' "$LOG")" -eq 1 ]
    run ! grep -q '^systemctl enable' "$LOG"
}

# The units that the disk images up to 0.6.4 had in /etc
old_units() {
    printf '[Service]\nExecStart=/usr/bin/dnf update -y xiboplayer-kiosk arexibo\n' \
        > "$XIBO_UPDATE_ROOT/etc/systemd/system/xiboplayer-kiosk-update.service"
    printf '[Timer]\nOnCalendar=daily\n' \
        > "$XIBO_UPDATE_ROOT/etc/systemd/system/xiboplayer-kiosk-update.timer"
}

@test "the old units in /etc go away and the timer stays enabled" {
    old_units; echo enabled > "$BATS_TEST_TMPDIR/enabled"
    run "$ENABLE"
    [ -z "$(ls "$XIBO_UPDATE_ROOT/etc/systemd/system")" ]
    grep -qx 'systemctl reenable xiboplayer-kiosk-update.timer' "$LOG"
}

@test "an old timer that the owner turned off stays off" {
    old_units; echo disabled > "$BATS_TEST_TMPDIR/enabled"
    run "$ENABLE"
    [ -z "$(ls "$XIBO_UPDATE_ROOT/etc/systemd/system")" ]
    run ! grep -qE '^systemctl (reenable|preset|enable)' "$LOG"
}

@test "an own service or a mask of the owner stays" {
    etc="$XIBO_UPDATE_ROOT/etc/systemd/system"
    printf '[Service]\nExecStart=/opt/mine\n' > "$etc/xiboplayer-kiosk-update.service"
    ln -s /dev/null "$etc/xiboplayer-kiosk-update.timer"
    run "$ENABLE"
    grep -q /opt/mine "$etc/xiboplayer-kiosk-update.service"
    [ -L "$etc/xiboplayer-kiosk-update.timer" ]
}

@test "both packages have the units and turn the timer on" {
    for build in "$REPO_ROOT/rpm/xiboplayer-kiosk.spec" "$REPO_ROOT/deb/build-deb.sh"; do
        grep -q 'install -m644 kiosk/systemd/\*.service kiosk/systemd/\*.timer' "$build"
        grep -qE '^[^#]*/xibo-enable-updates.sh \|\| ' "$build"
    done
    # One source only: a copy in /etc would hide the units of the package
    run ! grep -rq kiosk-update "$REPO_ROOT/mkosi-extra"
}
