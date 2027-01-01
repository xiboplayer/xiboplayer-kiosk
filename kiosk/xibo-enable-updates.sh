#!/bin/bash
# Turn on the nightly update. The package runs this after every installation.
#
# The timer is enabled once: at the first installation, or when a version
# without the timer is upgraded. After that the owner decides.
set -u

ROOT="${XIBO_UPDATE_ROOT:-}"
STATE="$ROOT/var/lib/xiboplayer-kiosk"
DONE="$STATE/update-timer-enabled"
ETC="$ROOT/etc/systemd/system"
TIMER=xiboplayer-kiosk-update.timer
SERVICE=xiboplayer-kiosk-update.service

# The disk images up to 0.6.4 brought their own units in /etc, which hide the
# ones of the package. Their service fails when one of the players is missing.
# A mask (a link) or a timer that the owner changed stays.
old=no
if [ -f "$ETC/$SERVICE" ] && [ ! -L "$ETC/$SERVICE" ] \
        && grep -qE '^ExecStart=/usr/bin/dnf update -y .*xibo' "$ETC/$SERVICE"; then
    old=yes
    was=$(systemctl is-enabled "$TIMER" 2>/dev/null)
    rm -f "$ETC/$SERVICE"
    if [ ! -L "$ETC/$TIMER" ] && grep -qsx 'OnCalendar=daily' "$ETC/$TIMER"; then
        rm -f "$ETC/$TIMER"
    fi
fi

mkdir -p "$STATE"
if [ "$old" = yes ]; then
    case "$was" in
        # The owner turned it off
        disabled | masked*) ;;
        # The link that enables the timer leads to the removed file.
        enabled) systemctl reenable "$TIMER" ;;
        *) systemctl preset "$TIMER" ;;
    esac
    touch "$DONE"
elif [ ! -e "$DONE" ]; then
    systemctl preset "$TIMER" && touch "$DONE"
fi

# On a running system, start with the coming night.
if [ -d /run/systemd/system ]; then
    systemctl daemon-reload
    if systemctl is-enabled --quiet "$TIMER" 2>/dev/null; then
        systemctl restart "$TIMER"
    fi
fi
exit 0
