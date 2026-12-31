"""A stick with pictures opens the assistant; anything else does nothing."""

from pathlib import Path

import pytest

from xiboplayer_kiosk.assistant import udisks, watcher
from xiboplayer_kiosk.tests import media_samples as samples

A = udisks.Volume("/a", "/dev/sda1", "A", "vfat")
B = udisks.Volume("/b", "/dev/sdb1", "B", "vfat")


class Disks:
    def __init__(self, *plugged, root=None, error=""):
        self.plugged, self.root, self.error = list(plugged), root, error
        self.changed, self.given_back = None, []

    def volumes(self):
        return list(self.plugged)

    def watch(self, changed):
        if self.error == "no_service":
            raise udisks.StickError("no_service")
        self.changed = changed

    def mount(self, volume):
        if self.error:
            raise udisks.StickError(self.error)
        return self.root, True

    def unmount(self, volume):
        self.given_back.append(volume.path)


def test_only_what_is_plugged_in_later_opens_the_assistant():
    disks, started = Disks(A), []
    watch = watcher.Watch(disks, started.append)
    watch.start()
    disks.changed()
    assert started == []
    disks.plugged.append(B)
    disks.changed()
    disks.changed()
    assert started == ["/b"]


def test_the_same_stick_opens_it_each_time_it_is_plugged_in():
    disks, started = Disks(), []
    watch = watcher.Watch(disks, started.append)
    watch.start()
    for _time in range(2):
        disks.plugged = [A]
        disks.changed()
        disks.plugged = []
        disks.changed()
    assert started == ["/a", "/a"]


def test_a_failed_question_forgets_nothing():
    disks, started = Disks(A), []
    watch = watcher.Watch(disks, started.append)
    watch.start()

    def fails():
        raise udisks.StickError("failed")
    working, disks.volumes = disks.volumes, fails
    disks.changed()
    disks.volumes = working
    disks.changed()
    assert started == []


def test_without_udisks_there_is_nothing_to_watch():
    with pytest.raises(udisks.StickError):
        watcher.Watch(Disks(error="no_service"), print).start()


@pytest.mark.parametrize("name, content, worth", [
    ("photo.png", samples.png(4, 4), True),
    ("letter.txt", b"hello", False),
])
def test_the_stick_is_looked_at_and_given_back(tmp_path, name, content, worth):
    (tmp_path / name).write_bytes(content)
    disks = Disks(A, root=tmp_path)
    assert watcher.is_worth_opening(disks, "/a") is worth
    assert disks.given_back == ["/a"]


@pytest.mark.parametrize("error, worth", [("format", True), ("not_allowed", False), ("no_service", False),
                                          ("failed", False), ("in_use", False)])
def test_a_stick_that_cannot_be_read(error, worth):
    """An unknown format is worth a word: whoever plugged it in waits for something."""
    assert watcher.is_worth_opening(Disks(A, error=error, root=Path("/nowhere")), "/a") is worth


def test_a_stick_that_is_gone_again():
    assert watcher.is_worth_opening(Disks(B), "/a") is False
