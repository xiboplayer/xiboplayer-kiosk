#!/bin/bash
# Update the xiboplayer packages of this kiosk from the package repository.
#
#   xibo-update.sh             download; at night also install, and start the
#                              player again
#   xibo-update.sh --at-start  install what was downloaded in the daytime
#
# The packages of the players restart a running player when they are installed,
# so nothing is installed in the daytime: it waits for the night or for the next
# start of the computer. Nothing else of the system is updated, except what a
# new version of our packages needs.
#
# The functions rpm_* and deb_* are called by the name of the package system.
# shellcheck disable=SC2329
set -uo pipefail

PACKAGES=(xiboplayer-release xiboplayer-kiosk xiboplayer-electron xiboplayer-chromium arexibo)
PLAYERS=(xiboplayer-electron.service xiboplayer-chromium.service arexibo.service
         xiboplayer.service xibo-player.service)
STATE="${XIBO_UPDATE_STATE:-/var/lib/xiboplayer-kiosk}"
SOURCES="${XIBO_UPDATE_SOURCES:-/etc}"
# A new version is installed and the player still has to be started again. In
# /run, because a restart of the computer does it too.
RESTART="${XIBO_UPDATE_RUN:-/run}/xiboplayer-kiosk-restart-player"
# Seconds to wait for another package manager
LOCK_WAIT=1800

say() { echo "xibo-update: $*"; }

# From 2 to 5 at night, local time.
is_night() {
    local hour
    hour=$(date +%H)
    (( 10#$hour >= 2 && 10#$hour < 5 ))
}

# Run a package manager. dnf waits for another dnf, and apt for another dpkg,
# but neither waits for every lock: try again when one is taken.
patient() {
    local log status end=$((SECONDS + LOCK_WAIT))
    log=$(mktemp) || return 1
    while :; do
        LC_ALL=C "$@" 2>&1 | tee "$log"
        status=${PIPESTATUS[0]}
        if (( status == 0 || SECONDS >= end )) \
                || ! grep -qE 'Could not get lock|create transaction lock' "$log"; then
            break
        fi
        say "another package manager is working: waiting"
        sleep 10
    done
    rm -f "$log"
    return "$status"
}

# --- Fedora ---------------------------------------------------------------

# rpm tells on its normal output that a package is not installed.
rpm_version() { rpm -q --quiet "$1" && rpm -q --qf '%{NAME} %{EVR}\n' "$1"; }

rpm_repository() { grep -rqsE "xibo-?player" "$SOURCES/yum.repos.d" --include='*.repo'; }

# Without the options a repository that does not answer is only a warning.
rpm_dnf() {
    patient dnf "$@" --assumeyes \
        --setopt=xibo-players.skip_if_unavailable=0 \
        --setopt=xibo-players.gpgcheck=1 \
        --setopt=exit_on_lock=0
}

rpm_download() { rpm_dnf upgrade --refresh --downloadonly "$@"; }
# 100: there are updates
rpm_pending() { rpm_dnf check-upgrade --cacheonly "$@" > /dev/null; [ $? -eq 100 ]; }
rpm_install() { rpm_dnf upgrade --cacheonly "$@"; }

# --- Debian and Ubuntu ----------------------------------------------------

deb_version() {
    dpkg-query -W -f '${db:Status-Status} ${Package} ${Version}\n' "$1" 2>/dev/null \
        | sed -n 's/^installed //p'
}

# The files that name our repository, one per line.
deb_sources() {
    grep -lsE "xibo-?player" "$SOURCES"/apt/sources.list "$SOURCES"/apt/sources.list.d/*.{list,sources}
}

deb_repository() { [ -n "$(deb_sources)" ]; }

deb_apt() {
    patient apt-get -y -o DPkg::Lock::Timeout="$LOCK_WAIT" \
        -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold "$@"
}

# Another repository that does not answer must not stop our updates, but ours
# must answer.
deb_refresh() {
    local file
    local -a files
    deb_apt -o APT::Update::Error-Mode=any update && return 0
    mapfile -t files < <(deb_sources)
    for file in "${files[@]}"; do
        deb_apt -o APT::Update::Error-Mode=any -o APT::Get::List-Cleanup=0 \
            -o Dir::Etc::sourcelist="$file" -o Dir::Etc::sourceparts=- update || return 1
    done
}

deb_download() { deb_refresh && deb_apt install --only-upgrade --download-only "$@"; }

deb_pending() {
    LC_ALL=C apt-get -s install --only-upgrade --no-download "$@" 2>/dev/null | grep '^Inst ' > /dev/null
}

deb_install() {
    # After a power cut in the middle of an update
    dpkg --force-confdef --force-confold --configure -a || true
    deb_apt install --only-upgrade --no-download "$@"
}

# --- Both -----------------------------------------------------------------

versions() {
    local package
    for package in "${PACKAGES[@]}"; do
        "${SYSTEM}_version" "$package"
    done
}

# Start the running players again, in every session. Most player packages do it
# themselves; the older ones do not.
restart_players() {
    local unit uid player status=0
    while read -r unit _; do
        uid=${unit#user@}
        uid=${uid%.service}
        systemctl --user -M "$uid@" daemon-reload || { status=1; continue; }
        for player in "${PLAYERS[@]}"; do
            systemctl --user -M "$uid@" is-active --quiet "$player" || continue
            say "starting $player again"
            systemctl --user -M "$uid@" restart "$player" || status=1
        done
    done < <(systemctl list-units 'user@*.service' --state=active --plain --no-legend)
    return "$status"
}

main() {
    local at_start=no before after
    local -a installed
    [ "${1:-}" = --at-start ] && at_start=yes

    # The atomic kiosk is updated as a whole image.
    [ -e /run/ostree-booted ] && return 0

    export DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1
    if [ -n "$(deb_version xiboplayer-kiosk)" ]; then
        SYSTEM=deb
    elif [ -n "$(rpm_version xiboplayer-kiosk)" ]; then
        SYSTEM=rpm
    else
        say "the package xiboplayer-kiosk is not installed"
        return 1
    fi

    mkdir -p "$STATE" || return 1
    exec 9> "$STATE/update.lock" || return 1
    flock -w "$LOCK_WAIT" 9 || { say "another update is running"; return 1; }

    before=$(versions)
    mapfile -t installed < <(cut -d' ' -f1 <<< "$before")

    if [ "$at_start" = no ]; then
        if ! "${SYSTEM}_repository"; then
            say "the package repository of xiboplayer is not set up"
            return 1
        fi
        say "looking for updates of ${installed[*]}"
        "${SYSTEM}_download" "${installed[@]}" || { say "the download failed"; return 1; }
    fi

    # Removed first: an update that fails must not delay every start.
    rm -f "$STATE/update-ready"

    if ! "${SYSTEM}_pending" "${installed[@]}"; then
        say "nothing new"
    elif [ "$at_start" = no ] && ! is_night; then
        touch "$STATE/update-ready" || return 1
        say "downloaded: installed at the next start or at night"
        return 0
    else
        touch "$RESTART" || return 1
        "${SYSTEM}_install" "${installed[@]}" || { say "the installation failed"; return 1; }
        after=$(versions)
        say "before: ${before//$'\n'/, }"
        say "now: ${after//$'\n'/, }"
        [ "$after" != "$before" ] || { say "no version changed"; return 1; }
    fi

    # At the start of the computer no player is running yet.
    if [ "$at_start" = yes ]; then
        rm -f "$RESTART"
    elif [ -e "$RESTART" ] && is_night; then
        restart_players || { say "a player did not start again"; return 1; }
        rm -f "$RESTART"
    fi
}

# One line: an update replaces this file while it runs.
main "$@"; exit
