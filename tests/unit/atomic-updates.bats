#!/usr/bin/env bats
# The atomic kiosk updates itself. It may only restart the screen at night;
# in the daytime it may prepare an update, never apply it.

REPO_ROOT="$(cd "${BATS_TEST_DIRNAME}/../.." && pwd)"
CONTAINERFILE="$REPO_ROOT/atomic/Containerfile"
UNITS="$REPO_ROOT/atomic/extra/usr/lib/systemd/system"
NIGHT="$UNITS/bootc-fetch-apply-updates.timer.d/10-at-night.conf"
PREPARE="$UNITS/xiboplayer-kiosk-prepare-update"

# The values a unit file gives to one key, one per line.
values() { sed -n "s/^$2=//p" "$1"; }

@test "the update that restarts runs once a day, between 2 and 5 at night" {
    run values "$NIGHT" OnCalendar
    [ "$status" -eq 0 ]
    [ "${#lines[@]}" -eq 1 ]
    next=$(TZ=UTC systemd-analyze calendar --base-time='2027-01-01 12:00' "${lines[0]}" | sed -n 's/.*Next elapse: //p')
    [[ "$next" == *" 2027-01-02 0"[234]":"* ]]
}

@test "the random delay does not carry the restart into the morning" {
    [ "$(values "$NIGHT" RandomizedDelaySec)" = "1h" ]
}

@test "the times of the original timer, counted from the start, are removed" {
    grep -qx 'OnBootSec=' "$NIGHT"
    [ -z "$(values "$NIGHT" OnBootSec)" ]
    [ -z "$(values "$NIGHT" OnUnitInactiveSec)" ]
}

@test "a missed night is not made up for in the daytime" {
    [ "$(values "$NIGHT" Persistent)" = "false" ]
}

@test "the daytime update never restarts the screen" {
    [ "$(values "$PREPARE.service" ExecStart)" = "/usr/bin/bootc upgrade --quiet" ]
}

@test "a computer that is off at night still prepares its update" {
    [ -n "$(values "$PREPARE.timer" OnBootSec)" ]
    [ -n "$(values "$PREPARE.timer" OnUnitInactiveSec)" ]
}

@test "the units are only for the atomic kiosk" {
    [ "$(values "$PREPARE.service" ConditionPathExists)" = "/run/ostree-booted" ]
    [ "$(values "$PREPARE.timer" ConditionPathExists)" = "/run/ostree-booted" ]
}

@test "the atomic image has the units and enables both timers" {
    grep -qx 'COPY atomic/extra/ /' "$CONTAINERFILE"
    enable=$(grep 'systemctl enable .*bootc-fetch-apply-updates.timer' "$CONTAINERFILE")
    [[ "$enable" == *" xiboplayer-kiosk-prepare-update.timer"* ]]
    # A failure here would leave kiosks that never update
    [[ "$enable" != *"|| true"* ]]
}
