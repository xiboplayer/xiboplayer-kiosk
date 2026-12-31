#!/usr/bin/env bats
# Tests for kickstart/xiboplayer-kiosk-atomic.ks. The scripts of the kickstart
# are really run, with their paths moved into a folder of the test.

REPO_ROOT="$(cd "${BATS_TEST_DIRNAME}/../.." && pwd)"
KS="$REPO_ROOT/kickstart/xiboplayer-kiosk-atomic.ks"
NORMAL="$REPO_ROOT/kickstart/xiboplayer-kiosk.ks"

# The words of the kickstart, without comments and scripts
commands() { awk '/^%(pre|post)/{s=1} !s && !/^#/ && NF; /^%end/{s=0}' "$KS"; }

# FILE START END: the lines from START to the first END after it
part() { awk -v a="$2" -v b="$3" '!p && index($0,a)==1 {p=1} p {print} p && $0==b {exit}' "$1"; }

# The disk %pre is the one that starts with DISK=""
disk_script() {
    awk '/^%pre/{p=1; s=""; next} /^%end/{if (p && s ~ /DISK=""/) printf "%s", s; p=0} p{s=s $0 "\n"}' "$1"
}

moved() { # reads a script, writes it with its paths under $R
    sed -E "s#(^|[^A-Za-z0-9_./-])/(etc|proc|home|sys/block|tmp|usr/share|usr/bin/xiboplayer)#\1$R/\2#g"
}

stub() { # NAME [BODY]
    printf '#!/bin/bash\necho "%s $*" >> "%s"\n%s\n' "$1" "$R/calls" "${2:-}" > "$R/stubs/$1"
    chmod +x "$R/stubs/$1"
}

setup() {
    R="$BATS_TEST_TMPDIR/root"
    mkdir -p "$R"/{stubs,etc,proc/sys/kernel/random,home,tmp,sys/block,usr/bin} \
        "$R/usr/share/xiboplayer-kiosk" "$R/usr/share/zoneinfo/Europe"
    touch "$R/calls" "$R/usr/share/zoneinfo/Europe/Paris"
    echo 11111111-2222-3333-4444-555555555555 > "$R/proc/sys/kernel/random/uuid"
    for p in chromium electron; do
        printf '#!/bin/sh\n' > "$R/usr/bin/xiboplayer-$p"; chmod +x "$R/usr/bin/xiboplayer-$p"
    done
    for s in xibo-set-player.sh xibo-set-wifi.sh; do
        moved < "$REPO_ROOT/kiosk/$s" > "$R/usr/share/xiboplayer-kiosk/$s"
        chmod +x "$R/usr/share/xiboplayer-kiosk/$s"
    done
    printf '#!/bin/bash\necho "usb $*" >> "%s"\n' "$R/calls" > "$R/usr/share/xiboplayer-kiosk/xibo-usb-preseed.sh"
    chmod +x "$R/usr/share/xiboplayer-kiosk/xibo-usb-preseed.sh"
    stub systemd-sysusers
    stub systemd-tmpfiles "mkdir -p '$R/home/xibo/.config/xiboplayer'"
    stub alternatives; stub chown; stub runuser; stub nmcli; stub dnf 'exit 1'
    stub systemctl; stub timedatectl 'exit 1'; stub localectl 'exit 1'
    stub curl "cat '$R/setup.json'"
    # The user of the kiosk does not exist here
    stub install 'a=(); while [ $# -gt 0 ]; do case "$1" in -o|-g) shift 2;; *) a+=("$1"); shift;; esac; done; /usr/bin/install "${a[@]}"'
}

post() { # KERNEL-OPTION...
    echo "BOOT_IMAGE=vmlinuz inst.ks=https://example.org/k.ks $*" > "$R/proc/cmdline"
    awk '/^%post/{p=1; next} /^%end/{p=0} p' "$KS" | moved > "$R/post.sh"
    [ -s "$R/post.sh" ]
    PATH="$R/stubs:$PATH" run bash "$R/post.sh"
}

called() { grep -qF -- "$1" "$R/calls"; }

block() { # NAME BYTES REMOVABLE
    mkdir -p "$R/sys/block/$1/queue"
    echo $(($2 / 512)) > "$R/sys/block/$1/size"
    echo "$3" > "$R/sys/block/$1/removable"
    echo 0 > "$R/sys/block/$1/queue/rotational"
}

usb_block() { # NAME BYTES: a disk by USB that does not say it is removable
    local real="$R/sys/devices/pci0000:00/0000:00:14.0/usb2/2-1/2-1:1.0/host6/target6:0:0/6:0:0:0/block"
    mkdir -p "$real"
    block "$1" "$2" 0
    mv "$R/sys/block/$1" "$real/$1"
    ln -s "$real/$1" "$R/sys/block/$1"
}

choose_disk() {
    disk_script "$KS" | moved > "$R/pre.sh"
    [ -s "$R/pre.sh" ]
    run bash "$R/pre.sh"
}

# --- what is installed ------------------------------------------------------

@test "it installs the published image of the Fedora the image is built on" {
    fedora=$(sed -n 's/^FROM .*fedora-bootc:\([0-9]*\).*/\1/p' "$REPO_ROOT/atomic/Containerfile")
    [ "$(commands | grep ^ostreecontainer)" = \
      "ostreecontainer --url=ghcr.io/xiboplayer/xiboplayer-kiosk:$fedora --transport=registry" ]
    head -1 "$KS" | grep -qx "#version=F$fedora"
}

@test "it installs no packages: the image is complete" {
    [ -s "$KS" ]
    ! commands | grep -qE '^(%packages|url|repo) *'
    ! grep -v '^ *#' "$KS" | grep -qw dnf
}

@test "the installer accepts it" {
    command -v ksvalidator >/dev/null || skip "ksvalidator is not installed"
    printf 'zerombr\n' > "$BATS_TEST_TMPDIR/disk-config"
    sed "s#/tmp/disk-config\$#$BATS_TEST_TMPDIR/disk-config#" "$KS" > "$BATS_TEST_TMPDIR/k.ks"
    run ksvalidator -v F45 "$BATS_TEST_TMPDIR/k.ks"
    [ "$status" -eq 0 ]
}

@test "it stays the same as the normal kickstart where it does the same" {
    [ -n "$(disk_script "$NORMAL")" ]
    [ "$(disk_script "$KS")" = "$(disk_script "$NORMAL")" ]
    from='# --- Layer 1:'
    [ -n "$(part "$NORMAL" "$from" '}')" ]
    [ "$(part "$KS" "$from" '}')" = "$(part "$NORMAL" "$from" '}')" ]
    from='XIBO_SSH_PUBKEY='
    [ -n "$(part "$NORMAL" "$from" fi)" ]
    [ "$(part "$KS" "$from" fi)" = "$(part "$NORMAL" "$from" fi)" ]
}

# --- the disk ---------------------------------------------------------------

@test "only the chosen disk is erased: the largest, never a removable one" {
    block sda 64000000000 1; block vda 20000000000 0; block vdb 40000000000 0
    choose_disk
    [ "$status" -eq 0 ]
    grep -qx 'ignoredisk --only-use=vdb' "$R/tmp/disk-config"
    grep -qx 'clearpart --all --initlabel --disklabel=gpt --drives=vdb' "$R/tmp/disk-config"
    ! grep -qE 'vda|sda' "$R/tmp/disk-config"
}

@test "an NVMe disk goes before a larger SATA one" {
    block sda 4000000000000 0; block nvme0n1 256000000000 0
    choose_disk
    grep -qx 'ignoredisk --only-use=nvme0n1' "$R/tmp/disk-config"
}

@test "a disk by USB is never chosen, even a larger one that is not marked removable" {
    usb_block sda 2000000000000; block sdb 128000000000 0
    choose_disk
    [ "$status" -eq 0 ]
    grep -qx 'ignoredisk --only-use=sdb' "$R/tmp/disk-config"
    grep -q 'skip sda: USB' "$R/tmp/disk-autodetect.log"
}

@test "without a disk to install on, the installation stops and nothing is erased" {
    usb_block sda 2000000000000; block sdb 64000000000 1; block vda 4000000000 0
    choose_disk
    [ "$status" -ne 0 ]
    [[ "$output" == *"No suitable install disk found"* ]]
    [ ! -e "$R/tmp/disk-config" ]
}

@test "the reason why the installation stops is told on the screen" {
    usb_block sda 2000000000000
    choose_disk
    sed -i "s#$R/proc/#/proc/#" "$R/pre.sh"     # the real one: it is about the calling program
    # The installer keeps the output of the script in a file
    run bash -c 'bash "$1" > /dev/null 2>&1; exit $?' - "$R/pre.sh"
    [ "$status" -ne 0 ]
    [[ "$output" == *"no disk to install on"*"disks by USB do not count"* ]]
}

@test "both kickstarts choose the disk in the same way" {
    diff <(disk_script "$REPO_ROOT/kickstart/xiboplayer-kiosk.ks") <(disk_script "$KS")
}

# --- the account and the player ---------------------------------------------

@test "the account and its folders are the ones of the image" {
    post
    [ "$status" -eq 0 ]
    called systemd-sysusers
    called 'systemd-tmpfiles --create'
    # Made before anything is written in them
    [ "$(grep -nm1 systemd-sysusers "$R/calls" | cut -d: -f1)" -lt "$(grep -nm1 systemd-tmpfiles "$R/calls" | cut -d: -f1)" ]
    [ "$(grep -nm1 systemd-tmpfiles "$R/calls" | cut -d: -f1)" -lt "$(grep -nm1 chown "$R/calls" | cut -d: -f1)" ]
    ! commands | grep -q '^user '
}

@test "the player is Chromium unless another is asked for" {
    post
    called "alternatives --set xiboplayer $R/usr/bin/xiboplayer-chromium"
    [ "$(jq -r .service "$R/home/xibo/.config/xiboplayer/setup-result.json")" = xiboplayer-chromium.service ]
}

@test "xibo.profile=electron starts the Electron player" {
    post xibo.profile=electron
    called "alternatives --set xiboplayer $R/usr/bin/xiboplayer-electron"
    [ "$(jq -r .player "$R/home/xibo/.config/xiboplayer/setup-result.json")" = Electron ]
}

@test "a player the image does not have becomes Chromium, and it says so" {
    post xibo.profile=arexibo
    [ "$status" -eq 0 ]
    [[ "$output" == *"WARNING"*arexibo* ]]
    called "alternatives --set xiboplayer $R/usr/bin/xiboplayer-chromium"
}

# --- the options ------------------------------------------------------------

@test "the first window finds the CMS of the kernel line, before the one of config_url" {
    echo '{"cms_url":"https://old.example.org","display_name":"Hall 1"}' > "$R/setup.json"
    post xibo.config_url=https://example.org/setup.json xibo.cms_url=https://cms.example.org xibo.cms_key=abc
    [ "$status" -eq 0 ]
    [ "$(sort "$R/etc/xiboplayer-preseed.env")" = $'xibo.cms_key=abc\nxibo.cms_url=https://cms.example.org\nxibo.display_name=Hall 1' ]
    called 'usb --trust'
}

@test "it starts with the player on the screen, not with a text login" {
    post
    [ "$status" -eq 0 ]
    called 'systemctl set-default graphical.target'
    # The installer turns skipx into a start without a screen
    ! commands | grep -q '^skipx'
}

@test "the time zone and the language are set without a running system" {
    post xibo.timezone=Europe/Paris xibo.locale=ca_ES.UTF-8
    [ "$status" -eq 0 ]
    [ "$(readlink "$R/etc/localtime")" = ../usr/share/zoneinfo/Europe/Paris ]
    [ "$(cat "$R/etc/locale.conf")" = LANG=ca_ES.UTF-8 ]
}

@test "a time zone or a language that cannot be is left out, and it says so" {
    echo LANG=en_US.UTF-8 > "$R/etc/locale.conf"
    for zone in Europe/Nowhere ../../../etc/passwd Europe; do
        post "xibo.timezone=$zone" 'xibo.locale=$(id)'
        [ "$status" -eq 0 ]
        [ ! -L "$R/etc/localtime" ]
        [[ "$output" == *"WARNING"*"$zone"* ]]
        [ "$(cat "$R/etc/locale.conf")" = LANG=en_US.UTF-8 ]
    done
}

@test "the Wi-Fi is ready for the first start, and its password is only there" {
    post xibo.wifi_ssid=Hall xibo.wifi_psk=correct-horse
    [ "$status" -eq 0 ]
    file="$R/etc/NetworkManager/system-connections/Hall.nmconnection"
    grep -qx 'psk=correct-horse' "$file"
    [ "$(stat -c %a "$file")" = 600 ]
    grep -qx 'xibo.wifi_ssid=Hall' "$R/etc/xiboplayer-preseed.env"
    ! grep -q correct-horse "$R/etc/xiboplayer-preseed.env"
    [[ "$output" != *correct-horse* ]]
}

@test "the SSH key of the kernel line may enter" {
    post xibo.ssh_pubkey=ssh-ed25519%20AAAAC3Nza%20operator@example.org
    [ "$status" -eq 0 ]
    [ "$(cat "$R/home/xibo/.ssh/authorized_keys")" = 'ssh-ed25519 AAAAC3Nza operator@example.org' ]
    [ "$(stat -c %a "$R/home/xibo/.ssh/authorized_keys")" = 600 ]
}

# --- how it is offered ------------------------------------------------------

@test "the network menu offers it, and every entry names a kickstart that exists" {
    menu="$REPO_ROOT/ipxe/boot.ipxe"
    grep -q 'inst.ks=${ks-base}/xiboplayer-kiosk-atomic.ks' "$menu"
    for f in $(grep -oE 'inst\.ks=\$\{ks-base\}/[^ ]+' "$menu" | sed 's#.*/##' | sort -u); do
        [ -f "$REPO_ROOT/kickstart/$f" ]
    done
    # Every line of the menu goes to a label
    for l in $(awk '$1=="item"{print $2}' "$menu"); do grep -qx ":$l" "$menu"; done
}

# download.fedoraproject.org sends each computer to a mirror of its choice, and
# the installer waits minutes for one that does not answer.
@test "every entry of the network menu takes the installer from Fedora's own server" {
    menu="$REPO_ROOT/ipxe/boot.ipxe"
    [ "$(grep -c '^kernel ' "$menu")" -ge 3 ]
    run grep -c '^kernel .* inst\.stage2=${installer} ' "$menu"
    [ "$output" -eq "$(grep -c '^kernel ' "$menu")" ]
    grep -qxF 'set installer https://dl.fedoraproject.org/pub/fedora/linux/releases/45/Everything/${arch}/os' "$menu"
}
