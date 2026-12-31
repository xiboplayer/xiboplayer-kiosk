"""Tests for *Check this screen*."""

import pytest

from xiboplayer_kiosk.assistant import checks
from xiboplayer_kiosk.assistant.checks import State
from xiboplayer_kiosk.assistant.cms_client import CmsClient, CmsError
from xiboplayer_kiosk.assistant.player_config import PlayerConfig, PlayerConfigError
from xiboplayer_kiosk.tests.fake_cms import FakeCms

CABLE = "ethernet:connected:Wired connection 1\nloopback:connected (externally):lo\nwifi:disconnected:"


@pytest.fixture
def cms():
    with FakeCms() as server:
        yield server


def lines(cms, screen=(1920, 1080), devices=CABLE, connectivity="full", player="active", key="server-key",
          name="Hall 2", address=None, config_error=None, seen=None):
    asked = []

    def run(command):
        asked.append(command)
        if command[0] == "systemctl":
            return player
        return connectivity if "connectivity" in command else devices

    def load():
        if config_error:
            raise PlayerConfigError(config_error)
        return PlayerConfig("Electron", "xiboplayer-electron.service", address or cms.url, key, "pwa-1", name)

    found = list(checks.check(screen, seen, run=run, load=load, connect=lambda c: CmsClient(c, retry_delays=())))
    assert [line.key for line in found] == ["network", "cms", "approved", "pin", "player", "resolution"]
    assert all(line.title and line.text for line in found)
    assert all(line.panel in ("", "wifi", "cms", "timezone", "player", "displays") for line in found)
    result = {line.key: line for line in found}
    if not config_error:
        assert ["systemctl", "--user", "is-active", "xiboplayer-electron.service"] in asked
    return result


def states(found):
    return {key: line.state for key, line in found.items()}


def seen_by(cms):
    """What the CMS told after the PIN."""
    config = PlayerConfig("Electron", "xiboplayer-electron.service", cms.url, "server-key", "pwa-1")
    state = CmsClient(config, retry_delays=()).state(cms.pin)
    cms.pins.clear()
    return state


def test_everything_is_good_before_the_pin(cms):
    found = lines(cms)
    assert set(states(found).values()) == {State.GOOD}
    assert "1920 × 1080" in found["resolution"].text
    assert cms.pins == [], "looking does not use up tries of the PIN"


def test_everything_is_good(cms):
    found = lines(cms, seen=seen_by(cms))
    assert set(states(found).values()) == {State.GOOD}
    assert not any(line.panel for line in found.values())
    assert "Stand 14" in found["approved"].text and "1920 × 1080" in found["resolution"].text
    assert cms.pins == [], "looking does not use up tries of the PIN"


def test_no_network(cms):
    found = lines(cms, devices="wifi:disconnected:\nethernet:unavailable:", address="http://127.0.0.1:9")
    assert found["network"].state is State.BAD and found["network"].panel == "wifi"
    assert found["cms"].state is State.BAD and "127.0.0.1:9" in found["cms"].text
    assert found["approved"].state is found["pin"].state is State.LATER


def test_name_of_the_wifi(cms):
    assert "Fair: hall 2" in lines(cms, devices="wifi:connected:Fair\\: hall 2")["network"].text


def test_a_network_with_a_sign_in_page(cms):
    line = lines(cms, connectivity="portal")["network"]
    assert line.state is State.BAD and line.panel == "wifi"


def test_without_networkmanager(cms):
    assert lines(cms, devices=None)["network"].state is State.LATER


@pytest.mark.parametrize("error, panel", [("no_cms", "cms"), ("no_identity", "")])
def test_no_settings_yet(cms, error, panel):
    found = lines(cms, config_error=error)
    assert found["cms"].state is State.BAD and found["cms"].panel == panel
    assert cms.calls == []


def test_the_key_is_wrong(cms):
    found = lines(cms, key="other")
    assert found["cms"].state is State.BAD and found["cms"].panel == "cms"
    assert "other" not in found["cms"].text


@pytest.mark.parametrize("name", ["Hall 2", ""])
def test_not_approved(cms, name):
    cms.registered = False
    found = lines(cms, name=name)
    assert found["cms"].state is State.GOOD and found["approved"].state is State.BAD
    assert name in found["approved"].text
    assert found["pin"].state is State.LATER


def test_no_pin(cms):
    seen = seen_by(cms)
    cms.pin = None
    found = lines(cms)
    assert found["pin"].state is State.BAD and "Hall 2" in found["pin"].text
    found = lines(cms, seen=seen)
    assert found["pin"].state is State.BAD and "Stand 14" in found["pin"].text


def test_another_cms(cms):
    cms.has_onsite = False
    found = lines(cms)
    assert found["cms"].state is State.LOOK and cms.url in found["cms"].text
    assert found["approved"].state is State.GOOD and found["pin"].state is State.LATER
    cms.has_api = False
    found = lines(cms)
    assert found["cms"].state is State.LOOK and found["approved"].state is State.LATER


def test_the_cms_has_a_fault(cms):
    cms.failures["onsite"] = [500]
    found = lines(cms)
    assert found["cms"].state is State.BAD and found["approved"].state is State.GOOD


def test_the_clock_is_wrong(cms):
    class Client:
        signed_in = False

        def state(self):
            raise CmsError("tls")

    config = PlayerConfig("Electron", "x.service", "https://cms.example.com", "k", "h")
    found = {line.key: line for line in checks.check((1, 1), run=lambda c: "", load=lambda: config,
                                                     connect=lambda c: Client())}
    assert found["cms"].state is State.BAD and found["cms"].panel == "timezone"


@pytest.mark.parametrize("answer", ["inactive", "failed", "", None])
def test_the_player_does_not_run(cms, answer):
    line = lines(cms, player=answer)["player"]
    assert line.state is State.BAD and line.panel == "player" and "Electron" in line.text


@pytest.mark.parametrize("screen, state, panel", [
    ((1080, 1920), State.BAD, "displays"), ((3840, 2160), State.LOOK, "displays"), ((1920, 1080), State.GOOD, "")])
def test_resolution(cms, screen, state, panel):
    line = lines(cms, screen=screen, seen=seen_by(cms))["resolution"]
    assert (line.state, line.panel) == (state, panel)
    assert f"{screen[0]} × {screen[1]}" in line.text


def test_a_cms_without_the_resolution(cms):
    cms.display = {"name": "Stand 14", "width": None, "height": None, "orientation": None}
    assert lines(cms)["resolution"].state is State.GOOD


def test_a_command_and_what_it_says(monkeypatch, tmp_path):
    command = ["nmcli", "networking", "connectivity"]
    monkeypatch.setenv("PATH", str(tmp_path))
    assert checks._run(command) is None
    (tmp_path / "nmcli").write_text("#!/bin/sh\necho $LC_ALL $*\n")
    (tmp_path / "nmcli").chmod(0o755)
    assert checks._run(command) == "C networking connectivity"
