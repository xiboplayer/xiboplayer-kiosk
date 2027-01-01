# xiboplayer-kiosk

Turn any PC or Raspberry Pi into a digital signage kiosk. Download a ready-made image, flash it to a USB stick or SD card, boot and connect to your Xibo CMS.

**[Download kiosk images](https://github.com/xiboplayer/xiboplayer-kiosk/releases/latest)** | **[Installation guide](https://www.xiboplayer.org/downloads/)** | **[First-boot guide](https://www.xiboplayer.org/guide/first-boot)**

### Images

| Image | Arch | Size | Download | Use case |
|-------|------|------|----------|----------|
| **Kickstart (traditional installer)** | | | | |
| Netinstall ISO | x86_64 | 1.1GB | [xiboplayer-kiosk-netinstall_x86_64.iso](https://images.xiboplayer.org/xiboplayer-kiosk/0.6.4/xiboplayer-kiosk-netinstall_0.6.4_x86_64.iso) | Lightweight installer, downloads from Fedora mirrors. Always gets latest packages. |
| Netinstall ISO | aarch64 | 1.1GB | [xiboplayer-kiosk-netinstall_aarch64.iso](https://images.xiboplayer.org/xiboplayer-kiosk/0.6.4/xiboplayer-kiosk-netinstall_0.6.4_aarch64.iso) | Same for ARM64 machines with UEFI firmware. |
| **Disk images (ready to boot, no installer)** | | | | |
| QCOW2 | x86_64 | 1.7GB | [xiboplayer-kiosk_x86_64.qcow2](https://images.xiboplayer.org/xiboplayer-kiosk/0.6.4/xiboplayer-kiosk_0.6.4_x86_64.qcow2) | Virtual machines (QEMU/KVM, Proxmox, Gnome Boxes). Import and boot — no installation step. The machine must use UEFI firmware, not BIOS. |
| QCOW2 | aarch64 | ~1.7GB | [xiboplayer-kiosk_aarch64.qcow2](https://images.xiboplayer.org/xiboplayer-kiosk/0.6.4/xiboplayer-kiosk_0.6.4_aarch64.qcow2) | ARM64 virtual machines. |
| Raw disk | x86_64 | 1.1GB | [xiboplayer-kiosk_x86_64.raw.xz](https://images.xiboplayer.org/xiboplayer-kiosk/0.6.4/xiboplayer-kiosk_0.6.4_x86_64.raw.xz) | Write to SSD/eMMC: `xz -d *.raw.xz && dd if=*.raw of=/dev/sdX`. Industrial/embedded. UEFI only. |
| Raw disk | aarch64 | ~1.1GB | [xiboplayer-kiosk_aarch64.raw.xz](https://images.xiboplayer.org/xiboplayer-kiosk/0.6.4/xiboplayer-kiosk_0.6.4_aarch64.raw.xz) | **Raspberry Pi 4 and 5 SD card**: `xz -d *.raw.xz && sudo dd if=*.raw of=/dev/mmcblkX bs=4M status=progress`. Also ARM64 machines with UEFI firmware. |
| **Atomic (immutable OS, container-native updates)** | | | | |
| Atomic ISO | x86_64 | ~3.1GB | [xiboplayer-kiosk-atomic_x86_64.iso](https://images.xiboplayer.org/xiboplayer-kiosk-atomic/atomic-20261231/xiboplayer-kiosk-atomic_20261231_x86_64.iso) | Immutable Fedora bootc kiosk. `bootc upgrade` with instant rollback. Best for fleet deployments. |
| Atomic ISO | aarch64 | ~2.9GB | [xiboplayer-kiosk-atomic_aarch64.iso](https://images.xiboplayer.org/xiboplayer-kiosk-atomic/atomic-20261231/xiboplayer-kiosk-atomic_20261231_aarch64.iso) | Same for ARM64 machines with UEFI firmware. |
| OCI Container | multi-arch | — | `ghcr.io/xiboplayer/xiboplayer-kiosk:45` | Pull with podman/docker. Base for custom images or `bootc switch` from existing Fedora. |
| **Network boot (no USB/SD card needed)** | | | | |
| iPXE BIOS | x86 | 400KB | [xiboplayer-ipxe-bios.img](https://dl.xiboplayer.org/ipxe/xiboplayer-ipxe-bios.img) | Legacy BIOS PCs. Flash to USB or embed in PXE ROM. Boots from network, shows install menu. |
| iPXE UEFI | x86_64 | 1.1MB | [xiboplayer-ipxe-uefi-x86_64.img](https://dl.xiboplayer.org/ipxe/xiboplayer-ipxe-uefi-x86_64.img) | Modern UEFI PCs. Chainload from existing PXE or flash to USB. |
| iPXE UEFI | aarch64 | 1.1MB | [xiboplayer-ipxe-uefi-aarch64.img](https://dl.xiboplayer.org/ipxe/xiboplayer-ipxe-uefi-aarch64.img) | ARM64 machines with UEFI firmware. |
| iPXE script | any | 5KB | [boot.ipxe](https://dl.xiboplayer.org/ipxe/boot.ipxe) | Boot menu script. Auto-detects arch. `chain https://dl.xiboplayer.org/ipxe/boot.ipxe` |

The disk images (QCOW2 and raw) start only on UEFI. In a virtual machine choose UEFI as the firmware: QEMU needs OVMF, Proxmox needs "OVMF (UEFI)" and an EFI disk. For an old PC that has only BIOS, use the netinstall ISO.

### Raspberry Pi

For a Raspberry Pi 4, 5 or 500, or a Compute Module 5 on Raspberry Pi's CM5 IO board, use the raw disk image for aarch64, from release 0.6.5 on. Write it to a microSD card of 32 GB or more (the image is 16 GiB, and a card sold as 16 GB is a little too small) with `dd`, Raspberry Pi Imager or balenaEtcher, put the card in the Pi and switch it on. The Pi needs no UEFI firmware and no change to its settings. On the first boot the system grows to fill the card. A Compute Module 5 with built-in storage has no card: it needs 32 GB or more. Fit jumper J2 on the IO board, connect it over USB, make the storage visible with Raspberry Pi's `rpiboot`, and write the image to it with one of the same tools. A Compute Module 5 without Wi-Fi can take up to a minute longer to restart or switch off.

A Raspberry Pi 5 can also start from an NVMe drive: write the image to the drive instead of a card. The Pi's own boot order must include NVMe; set it with `raspi-config` or `rpi-eeprom-config` from Raspberry Pi OS. An NVMe adapter that is not a HAT+ also needs `PCIE_PROBE=1` there. Starting from a USB disk or stick is not supported on a Pi 5. We have started the image in an emulated Raspberry Pi 4 only, not on a real Raspberry Pi of any model yet.

The other ARM64 downloads (netinstall ISO, atomic ISO, iPXE) are for machines with UEFI firmware. If the image does not start on your Pi, tell us in [#57](https://github.com/xiboplayer/xiboplayer-kiosk/issues/57), with the model and what the screen shows.

### Quick start

| I want to... | Download |
|--------------|----------|
| Install on a PC with USB stick, no internet | [Atomic ISO x86_64](https://images.xiboplayer.org/xiboplayer-kiosk-atomic/atomic-20261231/xiboplayer-kiosk-atomic_20261231_x86_64.iso) |
| Install on a Raspberry Pi 4, 5 or 500 | [Raw disk aarch64](https://github.com/xiboplayer/xiboplayer-kiosk/releases/latest), written to an SD card: see [Raspberry Pi](#raspberry-pi) |
| Test in a VM quickly | [QCOW2 x86_64](https://github.com/xiboplayer/xiboplayer-kiosk/releases/latest) — import into Gnome Boxes |
| Deploy 50 identical kiosks with fleet updates | [Atomic ISO](https://images.xiboplayer.org/xiboplayer-kiosk-atomic/atomic-20261231/xiboplayer-kiosk-atomic_20261231_x86_64.iso) + `bootc upgrade` |
| Network boot a room of PCs | [iPXE UEFI](https://dl.xiboplayer.org/ipxe/xiboplayer-ipxe-uefi-x86_64.img) + [boot.ipxe](https://dl.xiboplayer.org/ipxe/boot.ipxe) |
| Rebase existing Fedora to kiosk | `bootc switch ghcr.io/xiboplayer/xiboplayer-kiosk:45` |
| Install on existing Fedora via RPM | `sudo dnf install xiboplayer-release && sudo dnf install xiboplayer-kiosk xiboplayer-chromium` |
| Install on Ubuntu/Debian | See [downloads page](https://www.xiboplayer.org/downloads/) |

**[Download images](https://github.com/xiboplayer/xiboplayer-kiosk/releases/latest)** — Default login at the computer itself: `xibo` / `xibo` — change your password after first boot. Over the network (ssh) only a key enters, see `xibo.ssh_pubkey=` below.

### What's included

All images ship with: xiboplayer-electron + xiboplayer-chromium + arexibo, VLC + mpv + ffmpeg (full codecs) + RPM Fusion plugins, GDM autologin → gnome-kiosk → player selection wizard, VA-API GPU acceleration + mesa-dri fallback, WiFi auto-reconnect + connectivity health-check, Secure Boot chain + GPG-signed packages, iPXE boot profile selection (`xibo.profile=electron|chromium|full`), bootc atomic updates + instant rollback (Atomic images).

---

## Features

- **First-boot registration wizard** — single-window Python + GTK4 + libadwaita wizard with sidebar categories (Language / Keyboard / Wi-Fi / Timezone / Player / CMS / Settings) and inline content panels (`Adw.NavigationSplitView`). Ctrl+R re-opens it in reconfigure mode
- **Session holder** — keeps GNOME Kiosk alive with health monitoring and auto-restart
- **Systemd user service** — manages the player process with resource limits
- **Keyboard shortcuts** — Ctrl+I (show IP/status), Ctrl+R (reconfigure CMS), Ctrl+N (screen assistant)
- **Screen assistant** — plug in a USB stick or press Ctrl+N to add photos, videos and PDFs at the screen itself, with a PIN, while the present content keeps playing. Also checks the screen step by step. In English, Catalan and Spanish. Needs a CMS with the on-site interface
- **Dunst notifications** — persistent status overlay for connection state
- **Player-agnostic** — works with any Xibo player via the alternatives system

## Player Selection (alternatives)

The player binary is managed via the Linux alternatives system (`/usr/bin/xiboplayer`). Each player package registers itself with a priority:

```bash
# xiboplayer-electron (priority 30 — highest = default)
sudo alternatives --install /usr/bin/xiboplayer xiboplayer /usr/bin/xiboplayer-electron 20

# xiboplayer-chromium (priority 20)
sudo alternatives --install /usr/bin/xiboplayer xiboplayer /usr/bin/xiboplayer-chromium 30

# arexibo (priority 10)
sudo alternatives --install /usr/bin/xiboplayer xiboplayer /usr/bin/arexibo 10
```

Switch the active player:

```bash
sudo alternatives --config xiboplayer
```

## Installation

### Fedora (RPM)

```bash
sudo dnf install \
  https://dl.xiboplayer.org/rpm/fedora/45/noarch/xiboplayer-release-45-8.fc45.noarch.rpm
sudo dnf install xiboplayer-kiosk

# Install a player (pick one)
sudo dnf install xiboplayer-chromium  # Chromium-based (recommended)
sudo dnf install xiboplayer-electron  # Electron-based
sudo dnf install arexibo              # Rust-based native player
```

### Ubuntu/Debian (DEB)

```bash
curl -fsSL https://dl.xiboplayer.org/deb/DEB-GPG-KEY-xiboplayer | \
  sudo gpg --dearmor -o /usr/share/keyrings/xiboplayer.gpg
echo "deb [signed-by=/usr/share/keyrings/xiboplayer.gpg] https://dl.xiboplayer.org/deb/ubuntu/24.04 ./" | \
  sudo tee /etc/apt/sources.list.d/xiboplayer.list
sudo apt update && sudo apt install xiboplayer-kiosk
```

### Kickstart (automated install)

Boot from Fedora netinstall and add to kernel command line:

```
inst.ks=https://raw.githubusercontent.com/xiboplayer/xiboplayer-kiosk/main/kickstart/xiboplayer-kiosk.ks
```

For the kiosk that updates as a whole image, use `xiboplayer-kiosk-atomic.ks` instead:

```
inst.ks=https://raw.githubusercontent.com/xiboplayer/xiboplayer-kiosk/main/kickstart/xiboplayer-kiosk-atomic.ks
```

Both erase one disk, the largest of the fastest kind (NVMe, then virtio, then SATA), and leave the other disks alone. The atomic kiosk has Chromium and Electron, not Arexibo, and has to be installed with a network cable. It downloads a new version during the day and restarts into it between 03:30 and 04:30.

Options for the same line, all of them optional. What is missing is asked in the first window:

| Option | Meaning |
|---|---|
| `xibo.cms_url=` `xibo.cms_key=` `xibo.display_name=` | the CMS, its key and the name of this screen |
| `xibo.profile=` | `chromium` (default) or `electron`; the normal kiosk also has `arexibo` |
| `xibo.timezone=` `xibo.locale=` | for example `Europe/Paris` and `ca_ES.UTF-8` |
| `xibo.wifi_ssid=` `xibo.wifi_psk=` | the Wi-Fi for later, without spaces |
| `xibo.ssh_pubkey=` | a public key that may enter as `xibo`, with `%20` for each space |
| `xibo.config_url=` | the address of a `setup.json` with these options, without the `xibo.` |

A `setup.json` at the root of a USB stick works too. The kernel line wins over the stick, and the stick over `xibo.config_url`.

## Updates

Every kiosk updates itself from our package repository, at night between 3:30 and 4:30 local time. Only the xiboplayer packages are updated, and the player starts again with the new version. A kiosk that is off at night downloads the update in the daytime, without touching the screen, and installs it the next time it starts. The atomic kiosk updates its whole image instead, also at night.

```bash
systemctl list-timers xiboplayer-kiosk-update.timer          # when the next one runs
journalctl -u xiboplayer-kiosk-update                        # what the last ones did
sudo systemctl disable --now xiboplayer-kiosk-update.timer   # turn it off; an update keeps it off
```

## Certificate of the CMS

The players only connect to a CMS whose certificate this computer trusts. A certificate from a public authority such as Let's Encrypt needs nothing. The setup window tells you when the certificate of the address you typed is not accepted, and why.

**Your own certificate, at install time.** Put the certificate at the root of the USB stick, next to `setup.json`, and name it there:

```json
{
  "cms_url": "https://cms.example.lan",
  "cms_key": "your-key",
  "cms_certificate": "authority.crt"
}
```

**On an installed computer**, as an administrator:

```bash
sudo /usr/share/xiboplayer-kiosk/xibo-trust-certificate.sh authority.crt
```

Restart the computer afterwards: on Debian and Ubuntu the browser gets the certificate when the session starts. PEM (one or more certificates) and DER files are accepted. If the system does not accept the certificate, nothing is changed.

**To make your own certificates** for a CMS in a private network, create an authority once, then sign the certificate of the CMS with it:

```bash
# The authority: keep authority.key safe, never copy it to a screen
openssl req -x509 -newkey rsa:3072 -nodes -days 3650 -subj "/CN=My screens" \
  -addext keyUsage=critical,keyCertSign,cRLSign -keyout authority.key -out authority.crt

# The certificate of the CMS, for the name in its address
openssl req -newkey rsa:3072 -nodes -subj "/CN=cms.example.lan" -keyout cms.key -out cms.csr
printf 'subjectAltName=DNS:cms.example.lan\nbasicConstraints=critical,CA:FALSE\nextendedKeyUsage=serverAuth\n' > cms.ext
openssl x509 -req -in cms.csr -CA authority.crt -CAkey authority.key -CAcreateserial \
  -days 397 -extfile cms.ext -out cms.crt
```

The web server of the CMS uses `cms.crt` and `cms.key`; the screens get `authority.crt`.

## Files Installed

| File | Location | Purpose |
|------|----------|---------|
| `xiboplayer-kiosk-session` | `/usr/share/xiboplayer-kiosk/` | Dispatcher — invoked by xibo's `~/.local/bin/gnome-kiosk-script` wrapper |
| `gnome-kiosk-script.xibo.sh` | `/usr/share/xiboplayer-kiosk/` | Session holder with health monitoring |
| `gnome-kiosk-script.xibo-init.sh` | `/usr/share/xiboplayer-kiosk/` | First-boot CMS registration wizard |
| `xibo-player.service` | `~/.config/systemd/user/` | Systemd user service for the player |
| `xibo-keyd-run.sh` | `/usr/share/xiboplayer-kiosk/` | Keyboard shortcut bridge (keyd→user session) |
| `xibo-show-ip.sh` | `/usr/share/xiboplayer-kiosk/` | Ctrl+I: show IP/CMS/status |
| `xibo-reconfigure` | `/usr/share/xiboplayer-kiosk/` | Ctrl+R: settings window (network, CMS, player, time zone) |
| `xibo-assistant` | `/usr/share/xiboplayer-kiosk/` | Ctrl+N or a USB stick: screen assistant |
| `xibo-trust-certificate.sh` | `/usr/share/xiboplayer-kiosk/` | Install the certificate of the CMS (administrator) |
| `xibo-browser-certificates.sh` | `/usr/share/xiboplayer-kiosk/` | Debian, Ubuntu: give that certificate to the browser too (session start) |
| `xibo-update.sh` | `/usr/share/xiboplayer-kiosk/` | Nightly update of the xiboplayer packages |
| `xibo-enable-updates.sh` | `/usr/share/xiboplayer-kiosk/` | Turns the nightly update on, once |
| `keyd-xibo.conf` | `/etc/keyd/xibo.conf` | Keyboard shortcut definitions |
| `dunstrc` | `/usr/share/xiboplayer-kiosk/` | Notification daemon configuration |
| `gnome-kiosk-script` | `/etc/skel/.local/bin/` | Dispatcher installed for new users |

## For Player Package Maintainers

To make your player work with xiboplayer-kiosk, your package must:

1. Install a binary that accepts `--allow-offline <data-dir>` arguments
2. Register with the alternatives system in your package scripts:

**RPM (`%post` / `%postun`):**
```
%post
alternatives --install /usr/bin/xiboplayer xiboplayer /usr/bin/yourplayer 20

%postun
if [ $1 -eq 0 ]; then
    alternatives --remove xiboplayer /usr/bin/yourplayer
fi
```

**DEB (`postinst` / `prerm`):**
```
# postinst
update-alternatives --install /usr/bin/xiboplayer xiboplayer /usr/bin/yourplayer 20

# prerm
update-alternatives --remove xiboplayer /usr/bin/yourplayer
```

## FPS monitoring

Both Electron and Chromium support an optional Chrome DevTools Protocol port for monitoring FPS, memory and renderer performance. Not enabled by default.

**Enable:**
```bash
# Chromium (port 9222)
systemctl --user set-environment XIBOPLAYER_DEBUG_PORT=9222
systemctl --user restart xiboplayer-chromium

# Electron (port 9223)
systemctl --user set-environment XIBOPLAYER_DEBUG_PORT=9223
systemctl --user restart xiboplayer-electron
```

**Disable:**
```bash
systemctl --user unset-environment XIBOPLAYER_DEBUG_PORT
systemctl --user restart xiboplayer-chromium  # or xiboplayer-electron
```

The port binds to `127.0.0.1` only — not accessible from the network. Query via `http://localhost:9222/json` for targets and `Performance.getMetrics` for FPS, heap size and layout counts.

## License

AGPLv3+ — see [LICENSE](LICENSE)
