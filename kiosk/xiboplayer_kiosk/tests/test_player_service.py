"""The service of the player, with a systemctl that only writes down what it is asked."""

import pytest

from xiboplayer_kiosk.services import player


@pytest.fixture
def systemctl(tmp_path, monkeypatch):
    asked, tool = tmp_path / "asked", tmp_path / "systemctl"
    tool.write_text(f'#!/bin/sh\necho "$@" >> {asked}\n[ "$2" != "$FAILS" ]\n')
    tool.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    return lambda: asked.read_text().splitlines() if asked.exists() else []


def test_restart_also_wakes_a_player_that_gave_up(systemctl):
    assert player.restart("a.service") is True
    assert systemctl() == ["--user reset-failed a.service", "--user restart --no-block a.service"]


def test_start_leaves_a_running_player_alone(systemctl):
    assert player.start("a.service") is True
    assert systemctl() == ["--user reset-failed a.service", "--user start --no-block a.service"]


def test_a_refused_restart_is_told(systemctl, monkeypatch):
    monkeypatch.setenv("FAILS", "restart")
    assert player.restart("a.service") is False


def test_nothing_to_forget_is_not_a_failure(systemctl, monkeypatch):
    monkeypatch.setenv("FAILS", "reset-failed")
    assert player.restart("a.service") is True


def test_without_systemctl(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert player.restart("a.service") is False
