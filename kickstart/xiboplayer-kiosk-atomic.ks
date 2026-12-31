#version=F45
# Xiboplayer Kiosk, atomic: installs the image that updates itself.
#
# Boot from a Fedora netinstall and add to the kernel line:
#   inst.ks=https://raw.githubusercontent.com/xiboplayer/xiboplayer-kiosk/main/kickstart/xiboplayer-kiosk-atomic.ks
#
# The largest disk of the fastest kind is erased, the other disks are left alone.
# The xibo.* options are the ones of xiboplayer-kiosk.ks, except that Arexibo is
# not in the image. The computer has to be connected by cable for the installation.

# The image is complete: nothing is chosen or added here. The installed computer
# follows this address for its updates.
ostreecontainer --url=ghcr.io/xiboplayer/xiboplayer-kiosk:45 --transport=registry

firstboot --disable
reboot --eject

lang en_US.UTF-8
keyboard --xlayouts='us'
timezone Europe/Madrid --utc

network --bootproto=dhcp --device=link --activate --onboot=yes
network --hostname=xiboplayer-kiosk

# The account of the kiosk comes with the image, see %post
rootpw --lock

# Written by the %pre at the end of this file
%include /tmp/disk-config

bootloader --append="quiet rhgb"

%post --erroronfail
# The account and its folders, as the image makes them at the first start. They
# are needed now, and an account made by the installer would get another number.
systemd-sysusers
systemd-tmpfiles --create --prefix=/home --prefix=/var/home

# An installer that runs without a screen of its own chooses a start in text
systemctl set-default graphical.target

# The options. The same text as in xiboplayer-kiosk.ks, a test compares them.
# --- Layer 1: xibo.config_url= JSON fetch -------------------------------
CONFIG_URL=$(sed -n 's/.*xibo\.config_url=\([^ ]*\).*/\1/p' /proc/cmdline)
if [ -n "$CONFIG_URL" ]; then
    echo "preseed: fetching $CONFIG_URL"
    # curl is in the anaconda environment; jq was added to %packages.
    # --fail → non-zero on HTTP error. --max-time 30 → bounded wait.
    # --silent → no progress meter in install log. Allowlist regex:
    # alphanumerics, dot, underscore, slash, hyphen, colon, at, plus,
    # equals, space. Rejects $, backtick, ;, &, |, >, <, \, newline.
    if curl --silent --fail --max-time 30 "$CONFIG_URL" \
        | jq -r '
            to_entries[]
            | select(.value | type == "string")
            | select(.value | test("^[A-Za-z0-9._/@:+=\\- ]+$"))
            | "xibo.\(.key)=\(.value)"
        ' > /etc/xiboplayer-preseed.env 2>/dev/null; then
        echo "preseed: fetched $(wc -l < /etc/xiboplayer-preseed.env) key(s) from config_url"
    else
        echo "preseed: WARNING — config_url fetch failed or returned invalid JSON, continuing" >&2
        : > /etc/xiboplayer-preseed.env
    fi
else
    : > /etc/xiboplayer-preseed.env
fi

# --- Layer 2: USB /setup.json auto-detect (#73) -------------------------
# Scan USB-transport block devices for /setup.json at the root of the
# first filesystem, validate via jq allowlist regex, merge into the
# preseed env file. Runs with --trust because kickstart %post is the
# install-time operator-present context. First-boot reconfigure calls
# the same script without --trust (zenity confirmation dialog).
if [ -x /usr/share/xiboplayer-kiosk/xibo-usb-preseed.sh ]; then
    /usr/share/xiboplayer-kiosk/xibo-usb-preseed.sh --trust 2>&1 || true
fi

# --- Layer 3: per-field xibo.*= kernel params (override Layer 1) --------
# Walk every token on /proc/cmdline, extract anything matching xibo.KEY=VAL,
# overwrite the corresponding line in preseed.env. The xibo.config_url key
# itself is skipped — it's an instruction for Layer 1, not a value to store.
for tok in $(tr ' ' '\n' < /proc/cmdline | grep -E '^xibo\.[a-z_]+='); do
    key="${tok%%=*}"
    val="${tok#*=}"
    if [ "$key" = "xibo.config_url" ]; then
        continue
    fi
    # Remove any previous entry for this key (from Layer 1), then append.
    sed -i "/^${key//./\\.}=/d" /etc/xiboplayer-preseed.env 2>/dev/null || true
    echo "${key}=${val}" >> /etc/xiboplayer-preseed.env
done

echo "preseed: /etc/xiboplayer-preseed.env now has $(wc -l < /etc/xiboplayer-preseed.env) line(s)"

# --- _preseed_get helper (inline — no sourcing the env file) ------------
# Extracts a single key's value by exact name. Fails closed (empty string)
# if the file is missing or the key is absent. Used below + by Item A's
# xibo-zenity-lib.sh at runtime.
_preseed_get() {
    grep "^$1=" /etc/xiboplayer-preseed.env 2>/dev/null | head -1 | cut -d= -f2-
}

# --- The player ---------------------------------------------------------
PROFILE=$(_preseed_get "xibo.profile")
case "${PROFILE:=chromium}" in
    chromium|electron) ;;
    *)
        echo "preseed: WARNING: the image has no player '$PROFILE', using chromium" >&2
        PROFILE=chromium ;;
esac
bash /usr/share/xiboplayer-kiosk/xibo-set-player.sh "$PROFILE"

# --- Time zone and language ---------------------------------------------
# Written directly: timedatectl and localectl need a running system.
XIBO_TIMEZONE=$(_preseed_get "xibo.timezone")
if [ -n "$XIBO_TIMEZONE" ]; then
    if [[ "$XIBO_TIMEZONE" != *..* && -f "/usr/share/zoneinfo/$XIBO_TIMEZONE" ]]; then
        ln -sfn "../usr/share/zoneinfo/$XIBO_TIMEZONE" /etc/localtime
    else
        echo "preseed: WARNING: unknown time zone $XIBO_TIMEZONE" >&2
    fi
fi

XIBO_LOCALE=$(_preseed_get "xibo.locale")
if [ -n "$XIBO_LOCALE" ]; then
    if [[ "$XIBO_LOCALE" =~ ^[A-Za-z]+(_[A-Z]+)?(\.[A-Za-z0-9-]+)?(@[a-z]+)?$ ]]; then
        echo "LANG=$XIBO_LOCALE" > /etc/locale.conf
    else
        echo "preseed: WARNING: not a language: $XIBO_LOCALE" >&2
    fi
fi

# --- Wi-Fi, for the first start -----------------------------------------
XIBO_WIFI_SSID=$(_preseed_get "xibo.wifi_ssid")
if [ -n "$XIBO_WIFI_SSID" ]; then
    bash /usr/share/xiboplayer-kiosk/xibo-set-wifi.sh "$XIBO_WIFI_SSID" "$(_preseed_get "xibo.wifi_psk")" \
        || echo "preseed: WARNING: the Wi-Fi $XIBO_WIFI_SSID was not set" >&2
fi
# The password is in the settings of the network now, and nowhere else
sed -i '/^xibo\.wifi_psk=/d' /etc/xiboplayer-preseed.env

# --- Remote help --------------------------------------------------------
XIBO_SSH_PUBKEY=$(_preseed_get "xibo.ssh_pubkey")
if [ -n "$XIBO_SSH_PUBKEY" ]; then
    install -d -m 0700 -o xibo -g xibo /home/xibo/.ssh
    # Replace %20 with space (the most common case) and trim trailing newline.
    # Any other percent-encoding the operator used will be preserved as-is
    # in the authorized_keys line, which is harmless if it matches what the
    # client sends (it won't match if the operator made a mistake, and the
    # only symptom is "key not accepted" — fail closed, operator fixes).
    decoded=$(printf '%s' "$XIBO_SSH_PUBKEY" | sed 's/%20/ /g')
    echo "$decoded" > /home/xibo/.ssh/authorized_keys
    chmod 0600 /home/xibo/.ssh/authorized_keys
    chown xibo:xibo /home/xibo/.ssh/authorized_keys
    systemctl enable sshd.service 2>/dev/null || true
    echo "preseed: ssh pubkey installed, sshd enabled"
fi
%end

# Auto-detect install disk — "best available" heuristic.
#
# Preference order (most→least preferred bus class): NVMe > virtio > SATA.
# Within the first class that yields ANY qualifying disk, pick the LARGEST.
# Stop at the first class with a match — don't mix NVMe and SATA candidates.
#
# Rationale: kiosk hardware typically has a single internal disk that
# belongs to the fastest available bus class. When a machine has e.g. one
# NVMe + one SATA spinner, the NVMe should always win. When a machine has
# two identical NVMes (rare), the larger one wins. When a machine has only
# SATA, that's what we install on.
#
# Skipped: removable devices (SD cards, CD-ROMs), every disk connected by
# USB, disks smaller than 8 GB (too small for a kiosk image). When no disk
# is left the installation stops.
#
# Logs EVERY candidate considered to /tmp/disk-autodetect.log so the
# anaconda install log shows the full selection trail.
%pre --erroronfail
DISK=""
DISK_SIZE=0
LOG=/tmp/disk-autodetect.log
: > "$LOG"
echo "xibo disk autodetect: $(date)" >> "$LOG"

# Outer loop: bus preference order (stop at first class with any match)
for class in nvme vd sd; do
    for dev in /sys/block/${class}*; do
        [ -e "$dev" ] || continue
        name=$(basename "$dev")

        # Skip removable (USB sticks, CD-ROMs, SD cards via usb-storage)
        if [ "$(cat "$dev/removable" 2>/dev/null)" = "1" ]; then
            echo "  skip $name: removable=1" >> "$LOG"
            continue
        fi

        # Skip every other disk by USB: many of them, and some fast sticks, do
        # not say that they are removable. One of them can be the installer.
        if [[ "$(readlink -f "$dev")" == */usb[0-9]* ]]; then
            echo "  skip $name: USB" >> "$LOG"
            continue
        fi

        # Skip small disks (< 8 GB) — almost certainly not the install target
        size_bytes=$(( $(cat "$dev/size" 2>/dev/null || echo 0) * 512 ))
        if [ "$size_bytes" -lt 8000000000 ]; then
            echo "  skip $name: too small (${size_bytes} bytes)" >> "$LOG"
            continue
        fi

        rotational=$(cat "$dev/queue/rotational" 2>/dev/null || echo "?")
        echo "  candidate: $name (${size_bytes} bytes, rotational=$rotational, class=$class)" >> "$LOG"

        # Within this class, track the LARGEST qualifying disk
        if [ "$size_bytes" -gt "$DISK_SIZE" ]; then
            DISK="$name"
            DISK_SIZE="$size_bytes"
        fi
    done
    # If this class yielded a match, skip lower-priority classes
    if [ -n "$DISK" ]; then
        echo "  class $class yielded winner $DISK, stopping search" >> "$LOG"
        break
    fi
done

if [ -z "$DISK" ]; then
    echo "ERROR: No suitable install disk found" >&2
    echo "ERROR: No suitable install disk found" >> "$LOG"
    # The output of this script goes to a file, the one of the installer to the screen
    printf '\n%s\n%s\n\n' \
        "This computer has no disk to install on; disks by USB do not count." \
        "Nothing was erased. The disks seen are in $LOG" \
        > "/proc/$PPID/fd/1" 2>/dev/null || true
    # Without /tmp/disk-config the installation stops, and nothing is erased
    exit 1
fi

echo "Selected install disk: /dev/$DISK ($DISK_SIZE bytes)" >&2
echo "WINNER: $DISK ($DISK_SIZE bytes)" >> "$LOG"
cat > /tmp/disk-config << EOF
zerombr
clearpart --all --initlabel --disklabel=gpt --drives=$DISK
ignoredisk --only-use=$DISK
autopart --nolvm --nohome --type=plain --fstype=xfs
EOF
%end
