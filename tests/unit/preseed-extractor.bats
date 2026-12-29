#!/usr/bin/env bats
# Tests for the kickstart %post preseed parser and the preseed env
# security contract.

REPO_ROOT="$(cd "${BATS_TEST_DIRNAME}/../.." && pwd)"
KS="$REPO_ROOT/kickstart/xiboplayer-kiosk.ks"

@test "kickstart extracts xibo.* params from /proc/cmdline" {
    grep -qE 'xibo\\\.\[a-z_\]\+=' "$KS"
}

@test "kickstart writes to /etc/xiboplayer-preseed.env" {
    grep -q '/etc/xiboplayer-preseed.env' "$KS"
}

@test "preseed file is never sourced by any script (grep+cut only)" {
    # Critical security property. If this fails, a future maintainer
    # has introduced a sourcing regression — grep the reason.
    ! grep -rE '^\s*source\s+[^#]*xiboplayer-preseed' \
        "$REPO_ROOT/kiosk" "$REPO_ROOT/kickstart" 2>/dev/null
    ! grep -rE '^\s*\.\s+[^#]*xiboplayer-preseed' \
        "$REPO_ROOT/kiosk" 2>/dev/null
}

@test "preseed env keys use xibo.* namespace" {
    grep -qE 'xibo\.(profile|cms_url|cms_key|display_name|timezone|locale|wifi_ssid|wifi_psk|config_url|ssh_pubkey)' "$KS"
}

@test "xibo.config_url= triggers curl+jq fetch" {
    grep -qE 'xibo\\\.config_url' "$KS"
    grep -qE 'curl.*jq|jq.*<' "$KS"
}

@test "kickstart contains the best-available-disk heuristic (#68)" {
    grep -qE 'nvme|best.available|preferred|class' "$KS"
    grep -qE 'disk-autodetect|DISK_SIZE' "$KS"
}

@test "kickstart %pre WiFi TUI (#72) is guarded by entry conditions" {
    # The TUI must be skipped when wired is up, preseeded, or no hw
    grep -qE 'ethernet:connected|xibo\\\.wifi_ssid.*proc/cmdline|dev status.*wifi' "$KS"
}

@test "kickstart %post calls xibo-usb-preseed.sh with --trust (#73)" {
    grep -qE 'xibo-usb-preseed\.sh.*--trust' "$KS"
}

@test "kickstart doas.conf uses script-specific permits (#67 security)" {
    # The blanket timedatectl/localectl permits were replaced in #67
    ! grep -qE '^permit nopass xibo cmd timedatectl$' "$KS"
    ! grep -qE '^permit nopass xibo cmd localectl$' "$KS"
    grep -q 'xibo-set-timezone.sh' "$KS"
    grep -q 'xibo-set-locale.sh' "$KS"
}

@test "kickstart has no active (non-comment) reference to the Python wizard" {
    # #71 removed the cp xiboplayer-setup.desktop block entirely. Comments
    # documenting the historical removal are OK; active code referencing
    # the deleted file would break the install.
    ! grep -v '^#' "$KS" | grep -q 'xiboplayer-setup\.desktop'
    ! grep -v '^#' "$KS" | grep -q 'xiboplayer-setup\.py'
}

@test "AccountsService: xibo user defaults to the kiosk session, not vanilla GNOME" {
    # Regression guard for #91 — 0.4.25 through 0.4.29 shipped with
    # Session=gnome in both the kickstart and mkosi-extra AccountsService
    # config files, which stranded every install in vanilla GNOME instead
    # of gnome-kiosk-script-wayland. Reason: #71 deleted the Python wizard
    # that was supposed to flip Session= at first boot but forgot to also
    # flip this default.
    #
    # Both files MUST set Session=gnome-kiosk-script-wayland and MUST NOT
    # have a bare `Session=gnome` line anywhere.

    # Kickstart %post heredoc
    grep -q '^Session=gnome-kiosk-script-wayland' "$KS"
    ! grep -qE '^Session=gnome$' "$KS"

    # mkosi-extra overlay (mkosi + atomic/bootc build paths)
    local MKOSI_FILE="$REPO_ROOT/mkosi-extra/var/lib/AccountsService/users/xibo"
    [ -f "$MKOSI_FILE" ]
    grep -q '^Session=gnome-kiosk-script-wayland$' "$MKOSI_FILE"
    ! grep -qE '^Session=gnome$' "$MKOSI_FILE"
}

@test "atomic/mkosi: xibo's session script is the kiosk dispatcher, not Fedora's /etc/skel demo" {
    # The kickstart writes its own wrapper (#153). The atomic and mkosi images
    # get the script from tmpfiles.d, which used to copy the gnome-text-editor
    # demo from /etc/skel and left the screen grey.
    local TMPFILES="$REPO_ROOT/mkosi-extra/usr/lib/tmpfiles.d/xiboplayer-kiosk.conf"
    run grep -v '^#' "$TMPFILES"
    [[ "$output" != *"/etc/skel"* ]]
    grep -qE '^L\+ /home/xibo/\.local/bin/gnome-kiosk-script .* /usr/share/xiboplayer-kiosk/xiboplayer-kiosk-session$' "$TMPFILES"
    grep -qE '^d /home/xibo/\.config 0755 xibo xibo' "$TMPFILES"
}

@test "first-boot script only copies files the package ships" {
    # It runs under set -e: a cp of the deleted xiboplayer-setup.desktop
    # stopped it before the chown, leaving ~/.config owned by root.
    local FIRSTBOOT="$REPO_ROOT/mkosi-extra/usr/local/bin/xiboplayer-kiosk-firstboot.sh"
    run grep -v '^#' "$FIRSTBOOT"
    [[ "$output" != *"xiboplayer-setup"* ]]
}

@test "mkosi: xdg-user-dirs-gtk is not removed, since gnome-shell and gdm go with it" {
    ! grep -qE '^[[:space:]]*xdg-user-dirs-gtk[[:space:]]*$' "$REPO_ROOT/mkosi.conf"
    grep -q '^enabled=False$' "$REPO_ROOT/mkosi-extra/etc/xdg/user-dirs.conf"
    [ -x "$REPO_ROOT/mkosi.finalize" ]
}

@test "mkosi: packages that Fedora only recommends, but the kiosk needs, are listed" {
    # mkosi skips weak dependencies. Without systemd-pam there is no graphical
    # session, without kernel-modules there is no Wi-Fi or sound.
    grep -qE '^    systemd-pam$' "$REPO_ROOT/mkosi.conf"
    grep -qE '^    kernel-modules$' "$REPO_ROOT/mkosi.conf"
    for p in amd-gpu intel-gpu atheros brcmfmac mt7xxx realtek; do
        grep -qE "^    $p-firmware$" "$REPO_ROOT/mkosi.conf"
    done
}

@test "first boot: a wizard that crashes is shown again, one that finishes is not" {
    block="$(sed -n '/^FIRST_BOOT_SENTINEL=/,/^fi$/p' "$REPO_ROOT/kiosk/gnome-kiosk-script.xibo.sh")"
    [ -n "$block" ]
    logger() { cat >/dev/null; }
    XIBO_KIOSK_DIR="$BATS_TEST_TMPDIR" XIBO_DATA_DIR="$BATS_TEST_TMPDIR"
    printf '#!/bin/sh\nexit 1\n' > "$BATS_TEST_TMPDIR/xibo-first-boot"
    chmod +x "$BATS_TEST_TMPDIR/xibo-first-boot"
    eval "$block"
    [ ! -e "$BATS_TEST_TMPDIR/first-boot-done" ]
    printf '#!/bin/sh\nexit 0\n' > "$BATS_TEST_TMPDIR/xibo-first-boot"
    eval "$block"
    [ -e "$BATS_TEST_TMPDIR/first-boot-done" ]
}
