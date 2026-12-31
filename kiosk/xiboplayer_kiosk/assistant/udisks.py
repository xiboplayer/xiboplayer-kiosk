"""USB sticks, through UDisks2: found and mounted as the user of the session.

The stick is always mounted for reading only, and nothing on it can be run.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from gi.repository import Gio, GLib

_NAME = "org.freedesktop.UDisks2"
_ROOT = "/org/freedesktop/UDisks2"
_FILESYSTEM = f"{_NAME}.Filesystem"
MOUNT_OPTIONS = "ro,noexec,nosuid,nodev"
_FORMATS = {"vfat", "exfat", "ntfs", "ext2", "ext3", "ext4"}
_USER_MOUNTS = ("/run/media/", "/media/", "/mnt/")
_NEEDED_FLAGS = os.ST_RDONLY | os.ST_NOEXEC | os.ST_NOSUID | os.ST_NODEV


class StickError(Exception):
    """Codes: ``no_service``, ``not_allowed``, ``format``, ``in_use``, ``failed``."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Volume:
    path: str  # of the object in UDisks2
    device: str  # /dev/sdb1
    label: str
    format: str
    mounted: str = ""


def _text(value: object) -> str:
    return bytes(value or b"").rstrip(b"\0").decode("utf-8", "replace") if isinstance(value, (bytes, list)) else ""


def volumes(objects: dict) -> list[Volume]:
    """The file systems on USB sticks and cards, from the objects of UDisks2.

    A drive with a part of the running system is never one of them: the kiosk
    can be started from a USB disk.
    """
    found: dict[str, list[Volume]] = {}
    system = set()
    for path, interfaces in objects.items():
        block, files = interfaces.get(f"{_NAME}.Block"), interfaces.get(_FILESYSTEM)
        if not block or files is None:
            continue
        drive_path = block.get("Drive", "/")
        drive = objects.get(drive_path, {}).get(f"{_NAME}.Drive", {})
        places = [_text(place) for place in files.get("MountPoints", ())]
        if any(not place.startswith(_USER_MOUNTS) for place in places):
            system.add(drive_path)
        usb = drive.get("ConnectionBus") in ("usb", "sdio")
        if not usb or drive.get("Optical") or block.get("HintSystem") or block.get("HintIgnore"):
            continue
        found.setdefault(drive_path, []).append(Volume(
            path, _text(block.get("Device")), str(block.get("IdLabel") or ""), str(block.get("IdType") or ""),
            places[0] if places else ""))
    return sorted((v for drive, parts in found.items() if drive not in system for v in parts),
                  key=lambda v: v.device)


def is_safe(path: str) -> bool:
    """True when what is mounted there is read-only and cannot run anything."""
    return os.statvfs(path).f_flag & _NEEDED_FLAGS == _NEEDED_FLAGS


class UDisks:
    def __init__(self, bus: Gio.DBusConnection | None = None):
        self._bus = bus
        self._signals: list[int] = []

    def _connection(self) -> Gio.DBusConnection:
        if self._bus is None:
            self._bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        return self._bus

    def _call(self, path: str, interface: str, method: str, arguments: GLib.Variant | None, timeout: int):
        try:
            return self._connection().call_sync(_NAME, path, interface, method, arguments, None,
                                                Gio.DBusCallFlags.NONE, timeout, None).unpack()
        except GLib.Error as error:
            name = Gio.DBusError.get_remote_error(error) or ""
            if ".NotAuthorized" in name:
                raise StickError("not_allowed") from None
            if name.endswith((".ServiceUnknown", ".NameHasNoOwner")) or not name:
                raise StickError("no_service") from None
            raise StickError("in_use" if name.endswith(".DeviceBusy") else "failed") from None

    def volumes(self) -> list[Volume]:
        objects = self._call(_ROOT, "org.freedesktop.DBus.ObjectManager", "GetManagedObjects", None, 10_000)[0]
        return volumes(objects)

    def mount(self, volume: Volume) -> tuple[Path, bool]:
        """Where the stick is, and True when it was mounted by this call."""
        if volume.mounted:
            if not is_safe(volume.mounted):
                raise StickError("in_use")
            return Path(volume.mounted), False
        if volume.format not in _FORMATS:
            raise StickError("format")
        options = GLib.Variant("(a{sv})", ({"options": GLib.Variant("s", MOUNT_OPTIONS),
                                            "auth.no_user_interaction": GLib.Variant("b", True)},))
        path = self._call(volume.path, _FILESYSTEM, "Mount", options, 30_000)[0]
        if not is_safe(path):
            self.unmount(volume)
            raise StickError("failed")
        return Path(path), True

    def unmount(self, volume: Volume) -> None:
        options = GLib.Variant("(a{sv})", ({"auth.no_user_interaction": GLib.Variant("b", True)},))
        self._call(volume.path, _FILESYSTEM, "Unmount", options, 30_000)

    def watch(self, changed: Callable[[], None]) -> None:
        """Call ``changed`` when something is plugged in or taken out."""
        for signal in ("InterfacesAdded", "InterfacesRemoved"):
            self._signals.append(self._connection().signal_subscribe(
                _NAME, "org.freedesktop.DBus.ObjectManager", signal, _ROOT, None, Gio.DBusSignalFlags.NONE,
                lambda *_: changed()))

    def stop(self) -> None:
        while self._signals:
            self._connection().signal_unsubscribe(self._signals.pop())


class Mounts:
    """Opens sticks and remembers which ones to give back afterwards."""

    def __init__(self, disks: UDisks):
        self.disks = disks
        self._ours: dict[str, Volume] = {}

    def open(self, volume: Volume) -> Path:
        # The list that it was chosen from can be older than the last mount.
        now = next((other for other in self.disks.volumes() if other.path == volume.path), None)
        if now is None:
            raise StickError("failed")
        path, by_us = self.disks.mount(now)
        if by_us:
            self._ours[volume.path] = volume
        return path

    def close(self, volume: Volume) -> None:
        if self._ours.pop(volume.path, None):
            try:
                self.disks.unmount(volume)
            except StickError:
                pass  # it was pulled out, or it stays until it is; nothing was written

    def close_all(self) -> None:
        for volume in list(self._ours.values()):
            self.close(volume)
