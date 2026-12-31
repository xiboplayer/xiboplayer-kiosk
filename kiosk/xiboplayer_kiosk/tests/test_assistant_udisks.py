"""Tests for the USB sticks, with a UDisks2 of our own on a private bus."""

import shutil
import subprocess
import threading
from pathlib import Path

import pytest

gi = pytest.importorskip("gi")

from gi.repository import Gio, GLib  # noqa: E402

from xiboplayer_kiosk.assistant import udisks  # noqa: E402

NAME = "org.freedesktop.UDisks2"


def raw(text):
    return list(text.encode() + b"\0")


def drive(bus="usb", **more):
    return {f"{NAME}.Drive": {"ConnectionBus": bus, "Optical": False, **more}}


def part(device, drive_name="stick", mounted=(), **more):
    return {
        f"{NAME}.Block": {"Drive": f"/drives/{drive_name}", "Device": raw(device), "HintSystem": False,
                          "HintIgnore": False, "IdLabel": "PHOTOS", "IdType": "vfat", **more},
        f"{NAME}.Filesystem": {"MountPoints": [raw(place) for place in mounted]},
    }


def devices(objects):
    return [volume.device for volume in udisks.volumes(objects)]


def test_a_stick_is_found():
    found = udisks.volumes({"/drives/stick": drive(), "/block/sdb1": part("/dev/sdb1")})
    assert found == [udisks.Volume("/block/sdb1", "/dev/sdb1", "PHOTOS", "vfat")]


@pytest.mark.parametrize("objects", [
    {"/drives/stick": drive(bus=""), "/block/sda1": part("/dev/sda1")},
    {"/drives/stick": drive(Optical=True), "/block/sr0": part("/dev/sr0")},
    {"/drives/stick": drive(), "/block/sda1": part("/dev/sda1", HintSystem=True)},
    {"/drives/stick": drive(), "/block/sda1": part("/dev/sda1", HintIgnore=True)},
    {"/block/loop0": part("/dev/loop0", drive_name="none")},
    {"/drives/stick": drive(), "/block/sda": {f"{NAME}.Block": {"Drive": "/drives/stick"}}},
])
def test_what_is_not_a_stick(objects):
    assert devices(objects) == []


@pytest.mark.parametrize("place", ["/", "/boot/efi", "/var"])
def test_the_disk_the_kiosk_runs_from_is_never_offered(place):
    assert devices({
        "/drives/disk": drive(), "/block/sda1": part("/dev/sda1", "disk", mounted=[place]),
        "/block/sda2": part("/dev/sda2", "disk"),
        "/drives/stick": drive(), "/block/sdb1": part("/dev/sdb1", mounted=["/run/media/xibo/A"])}) == ["/dev/sdb1"]


SERVICE = """
<node><interface name="org.freedesktop.DBus.ObjectManager">
<method name="GetManagedObjects"><arg type="a{oa{sa{sv}}}" direction="out"/></method>
<signal name="InterfacesAdded"><arg type="o"/><arg type="a{sa{sv}}"/></signal></interface>
<interface name="org.freedesktop.UDisks2.Filesystem">
<method name="Mount"><arg type="a{sv}" direction="in"/><arg type="s" direction="out"/></method>
<method name="Unmount"><arg type="a{sv}" direction="in"/></method></interface></node>"""


class FakeUDisks:
    """Answers on a bus and remembers what it was asked."""

    def __init__(self, bus, place):
        self.bus, self.place, self.calls, self.error = bus, place, [], None
        node = Gio.DBusNodeInfo.new_for_xml(SERVICE)
        for path, interface in (("/org/freedesktop/UDisks2", node.interfaces[0]), ("/block/sdb1", node.interfaces[1])):
            bus.register_object(path, interface, self.answer, None, None)
        bus.call_sync("org.freedesktop.DBus", "/", "org.freedesktop.DBus", "RequestName",
                      GLib.Variant("(su)", (NAME, 0)), None, 0, -1, None)

    def answer(self, _bus, _sender, _path, _interface, method, arguments, invocation):
        self.calls.append((method, arguments.unpack()))
        if self.error:
            invocation.return_dbus_error(self.error, "no")
        elif method == "Mount":
            invocation.return_value(GLib.Variant("(s)", (self.place,)))
        elif method == "GetManagedObjects":
            values = {"Drive": GLib.Variant("o", "/drives/stick"), "Device": GLib.Variant("ay", b"/dev/sdb1\0"),
                      "IdLabel": GLib.Variant("s", "PHOTOS"), "IdType": GLib.Variant("s", "vfat")}
            objects = {"/drives/stick": {f"{NAME}.Drive": {"ConnectionBus": GLib.Variant("s", "usb")}},
                       "/block/sdb1": {f"{NAME}.Block": values, f"{NAME}.Filesystem": {
                           "MountPoints": GLib.Variant("aay", [])}}}
            invocation.return_value(GLib.Variant("(a{oa{sa{sv}}})", (objects,)))
        else:
            invocation.return_value(None)


@pytest.fixture
def address():
    if not shutil.which("dbus-daemon"):
        pytest.skip("dbus-daemon is not installed")
    process = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address"], stdout=subprocess.PIPE)
    yield process.stdout.readline().decode().strip()
    process.kill()
    process.wait()
    process.stdout.close()


@pytest.fixture
def service(address, tmp_path, monkeypatch):
    """The service in a thread with its own main context, and a client."""
    flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
    context, ready, kept = GLib.MainContext.new(), threading.Event(), {}
    loop = GLib.MainLoop.new(context, False)

    def run():
        context.push_thread_default()
        kept["fake"] = FakeUDisks(Gio.DBusConnection.new_for_address_sync(address, flags, None, None), str(tmp_path))
        ready.set()
        loop.run()
        context.pop_thread_default()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert ready.wait(10)
    monkeypatch.setattr(udisks, "is_safe", lambda path: True)
    yield kept["fake"], udisks.UDisks(Gio.DBusConnection.new_for_address_sync(address, flags, None, None))
    loop.quit()
    thread.join(5)


def test_the_stick_is_mounted_to_read_only_and_without_programs(service, tmp_path):
    fake, disks = service
    volume, = disks.volumes()
    assert disks.mount(volume) == (Path(tmp_path), True)
    disks.unmount(volume)
    assert fake.calls[1:] == [
        ("Mount", ({"options": "ro,noexec,nosuid,nodev", "auth.no_user_interaction": True},)),
        ("Unmount", ({"auth.no_user_interaction": True},))]


def test_a_stick_that_came_out_writable_is_not_used(service, monkeypatch):
    fake, disks = service
    volume, = disks.volumes()
    monkeypatch.setattr(udisks, "is_safe", lambda path: False)
    with pytest.raises(udisks.StickError):
        disks.mount(volume)
    assert fake.calls[-1][0] == "Unmount"


@pytest.mark.parametrize("error, code", [
    (f"{NAME}.Error.NotAuthorizedCanObtain", "not_allowed"), (f"{NAME}.Error.Failed", "failed"),
    (f"{NAME}.Error.DeviceBusy", "in_use")])
def test_errors(service, error, code):
    fake, disks = service
    volume, = disks.volumes()
    fake.error = error
    with pytest.raises(udisks.StickError) as raised:
        disks.mount(volume)
    assert raised.value.code == code


def test_a_format_that_sticks_do_not_have_is_not_mounted(service):
    fake, disks = service
    with pytest.raises(udisks.StickError) as raised:
        disks.mount(udisks.Volume("/block/sdb1", "/dev/sdb1", "", "minix"))
    assert raised.value.code == "format" and fake.calls == []


def test_a_stick_mounted_by_others_to_write_is_not_used(monkeypatch):
    monkeypatch.setattr(udisks, "is_safe", lambda path: path == "/run/media/xibo/SAFE")
    disks = udisks.UDisks(bus=object())
    assert disks.mount(udisks.Volume("/a", "/dev/sdb1", "", "vfat", "/run/media/xibo/SAFE"))[1] is False
    with pytest.raises(udisks.StickError) as raised:
        disks.mount(udisks.Volume("/a", "/dev/sdb1", "", "vfat", "/run/media/xibo/OTHER"))
    assert raised.value.code == "in_use"


def test_no_udisks_on_the_bus(address):
    flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
    disks = udisks.UDisks(Gio.DBusConnection.new_for_address_sync(address, flags, None, None))
    with pytest.raises(udisks.StickError) as raised:
        disks.volumes()
    assert raised.value.code == "no_service"


def test_the_flags_are_read_from_the_system():
    assert udisks.is_safe("/") is False
    assert udisks.is_safe("/proc") is False


class Disks:
    def __init__(self, error=None, plugged=()):
        self.calls, self.error, self.plugged = [], error, plugged

    def volumes(self):
        return list(self.plugged)

    def mount(self, volume):
        if volume.mounted:
            return Path(volume.mounted), False
        return Path("/run/media/xibo/STICK"), True

    def unmount(self, volume):
        self.calls.append(volume.path)
        if self.error:
            raise udisks.StickError(self.error)


def test_only_what_was_mounted_here_is_given_back():
    ours = udisks.Volume("/ours", "/dev/sda1", "", "vfat")
    other = udisks.Volume("/other", "/dev/sdb1", "", "vfat", "/run/media/xibo/OTHER")
    disks = Disks(plugged=[ours, other])
    mounts = udisks.Mounts(disks)
    assert mounts.open(ours) == Path("/run/media/xibo/STICK")
    # Asked again, UDisks says that it is mounted: it is still ours.
    disks.plugged = [udisks.Volume("/ours", "/dev/sda1", "", "vfat", "/run/media/xibo/STICK"), other]
    assert mounts.open(ours) == Path("/run/media/xibo/STICK")
    assert mounts.open(other) == Path("/run/media/xibo/OTHER")
    mounts.close(other)
    mounts.close_all()
    mounts.close(ours)
    assert disks.calls == ["/ours"]


def test_a_stick_that_was_pulled_out_is_no_error():
    ours = udisks.Volume("/ours", "/dev/sda1", "", "vfat")
    disks = Disks("failed", plugged=[ours])
    mounts = udisks.Mounts(disks)
    mounts.open(ours)
    mounts.close_all()
    assert disks.calls == ["/ours"]


def test_where_a_stick_is_mounted_is_asked_again_each_time():
    before = udisks.Volume("/stick", "/dev/sda1", "", "vfat", "/run/media/xibo/OLD")
    disks = Disks(plugged=[udisks.Volume("/stick", "/dev/sda1", "", "vfat")])
    assert udisks.Mounts(disks).open(before) == Path("/run/media/xibo/STICK")
    disks.plugged = []
    with pytest.raises(udisks.StickError) as raised:
        udisks.Mounts(disks).open(before)
    assert raised.value.code == "failed"
