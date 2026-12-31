"""What the program is started with."""

import sys

import pytest

from xiboplayer_kiosk import __main__ as program
from xiboplayer_kiosk import app
from xiboplayer_kiosk.assistant import app as assistant


class _App:
    def __init__(self, *args, **kwargs):
        _App.made = (args, kwargs)

    def run(self, arguments=None):
        _App.arguments = arguments
        return 0


@pytest.fixture(autouse=True)
def no_windows(monkeypatch):
    monkeypatch.setattr(app, "KioskApp", _App)
    monkeypatch.setattr(assistant, "AssistantApp", _App)
    _App.made = _App.arguments = None


def _start(monkeypatch, *arguments):
    monkeypatch.setattr(sys, "argv", ["xiboplayer_kiosk", *arguments])
    return program.main()


def test_the_assistant_gets_its_own_options(monkeypatch):
    assert _start(monkeypatch, "--assistant", "--plugged", "--device=/dev/x") == 0
    assert _App.arguments == ["xibo-assistant", "--plugged", "--device=/dev/x"]


def test_reconfigure_opens_at_a_panel(monkeypatch):
    _start(monkeypatch, "--mode=reconfigure", "--panel=wifi")
    assert "wifi" in [*_App.made[0], *_App.made[1].values()]


def test_an_unknown_panel_is_refused(monkeypatch):
    with pytest.raises(SystemExit):
        _start(monkeypatch, "--mode=reconfigure", "--panel=desktop")


def test_every_panel_is_a_method_of_the_app(monkeypatch):
    monkeypatch.undo()
    assert all(callable(getattr(app.KioskApp, name)) for name in app.PANELS.values())


def test_options_of_the_assistant():
    assert vars(assistant.options([])) == {"device": "", "plugged": False}
    assert vars(assistant.options(["--plugged", "--device", "/x"])) == {"device": "/x", "plugged": True}
