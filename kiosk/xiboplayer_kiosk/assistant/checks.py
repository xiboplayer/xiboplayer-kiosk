"""*Check this screen*: what is needed before content can be shown.

Each line says how it is, what to do about it, and which existing panel
solves it. Nothing is changed here.
"""

from __future__ import annotations

import enum
import os
import re
import subprocess
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import datetime

from ..i18n import _
from ..services import status
from . import player_config
from .cms_client import CmsClient, CmsError, DisplayState
from .contract import requires
from .player_config import PlayerConfig, PlayerConfigError


_LOOKS = {("nmcli", "-t", "-f"), ("nmcli", "networking", "connectivity"), ("systemctl", "--user", "is-active")}


class State(enum.Enum):
    GOOD = "good"
    LOOK = "look"  # works, with something to know
    BAD = "bad"
    LATER = "later"  # cannot be said until another line is solved


@dataclass(frozen=True)
class Line:
    key: str
    state: State
    title: str
    text: str
    panel: str = ""  # wifi, cms, timezone, player or displays


def _run(command: list[str]) -> str | None:
    """What a command says, or None when it is not there."""
    requires(tuple(command[:3]) in _LOOKS, "the player and the network are only looked at")
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=10, check=False,
                              env={**os.environ, "LC_ALL": "C"}).stdout.strip()
    except (OSError, subprocess.TimeoutExpired, UnicodeDecodeError):
        return None


def check(screen: tuple[int, int], seen: DisplayState | None = None, *, run: Callable[[list[str]], str | None] = _run,
          load: Callable[[], PlayerConfig] = player_config.load,
          connect: Callable[[PlayerConfig], CmsClient] = lambda config: CmsClient(config, retry_delays=(1,)),
          ) -> Iterator[Line]:
    """The lines, one by one, because some need a moment.

    ``seen`` is what the CMS told after the PIN; here it is asked without one.
    """
    yield _network(run)
    problem, config, state, known = "", None, None, False
    try:
        config = load()
    except PlayerConfigError as error:
        problem = error.code
    if config:
        client = connect(config)
        try:
            state = client.state()
            if seen:
                state = replace(seen, enabled=state.enabled)
        except CmsError as error:
            problem = error.code
        known = client.signed_in
    yield _cms(problem, config, known)
    yield _approved(problem, config, state, known)
    yield _pin(state, config)
    yield _player(run, config)
    yield _resolution(screen, state)


def _network(run: Callable) -> Line:
    title = _("Network")
    devices = run(["nmcli", "-t", "-f", "TYPE,STATE,CONNECTION", "device", "status"])
    if devices is None:
        return Line("network", State.LATER, title, _("Not known. The next line says whether the CMS can be reached."))
    used = {}
    for line in devices.splitlines():
        kind, state, name = (re.split(r"(?<!\\):", line, maxsplit=2) + ["", ""])[:3]
        if state == "connected":
            used.setdefault(kind, re.sub(r"\\(.)", r"\1", name))
    if not {"ethernet", "wifi", "gsm"} & used.keys():
        return Line("network", State.BAD, title,
                    _("Not connected. Plug in a network cable or choose a Wi-Fi network."), "wifi")
    if run(["nmcli", "networking", "connectivity"]) == "portal":
        return Line("network", State.BAD, title,
                    _("This network asks to sign in on a web page first. Use another network, "
                      "or ask for access without that page."), "wifi")
    if "ethernet" in used:
        return Line("network", State.GOOD, title, _("Connected by cable."))
    if "wifi" in used:
        return Line("network", State.GOOD, title, _("Connected to the Wi-Fi network {name}.").format(name=used["wifi"]))
    return Line("network", State.GOOD, title, _("Connected to the mobile network."))


def _cms(problem: str, config: PlayerConfig | None, known: bool) -> Line:
    title = _("CMS")
    address = config.cms_url if config else ""
    if problem == "no_cms":
        return Line("cms", State.BAD, title, _("No CMS is set. Enter its address and key."), "cms")
    if problem == "no_identity":
        return Line("cms", State.BAD, title, _("The player has not contacted its CMS yet. "
                                               "Start the player and look here again in a minute."))
    if problem == "tls":
        return Line("cms", State.BAD, title,
                    _("The certificate of {address} is not valid. This computer has the time {time}: "
                      "if that is wrong, correct the time zone.").format(
                          address=address, time=f"{datetime.now():%Y-%m-%d %H:%M}"), "timezone")
    if problem == "denied":
        return Line("cms", State.BAD, title, _("{address} does not accept the key of this computer. "
                                               "Enter the key again.").format(address=address), "cms")
    if problem == "unsupported":
        return Line("cms", State.LOOK, title,
                    _("Content cannot be added here with this CMS. Add it at {address}.").format(address=address),
                    "" if known else "cms")
    if problem in ("", "not_approved"):
        return Line("cms", State.GOOD, title, _("Connected to {address}.").format(address=address))
    if problem in ("server", "busy", "bad_answer", "invalid"):
        return Line("cms", State.BAD, title, _("{address} answers with an error. Try again later, "
                                               "or tell the person who runs the CMS.").format(address=address))
    return Line("cms", State.BAD, title, _("{address} cannot be reached. Check the network and the address.").format(
        address=address), "cms")


def _approved(problem: str, config: PlayerConfig | None, state: DisplayState | None, known: bool) -> Line:
    title = _("Display in the CMS")
    if problem == "not_approved":
        if config.display_name:
            text = _("Not approved yet. In the CMS, open Displays and authorise “{name}”.").format(name=config.display_name)
        else:
            text = _("Not approved yet. In the CMS, open Displays and authorise the new display.")
        return Line("approved", State.BAD, title, text)
    if state and state.display_name:
        return Line("approved", State.GOOD, title, _("Approved, with the name “{name}”.").format(name=state.display_name))
    if state or known:
        return Line("approved", State.GOOD, title, _("Approved."))
    return Line("approved", State.LATER, title, _("Known when the CMS can be reached."))


def _pin(state: DisplayState | None, config: PlayerConfig | None) -> Line:
    title = _("PIN")
    if state is None:
        return Line("pin", State.LATER, title, _("Known when the CMS can be reached."))
    if state.enabled:
        return Line("pin", State.GOOD, title, _("Set. Content can be added at the screen."))
    return Line("pin", State.BAD, title, how_to_set_a_pin(state.display_name or config.display_name))


def how_to_set_a_pin(display_name: str) -> str:
    if display_name:
        return _("No PIN is set, so nobody can add content here. In the CMS, open Displays, edit “{name}” "
                 "and give it a PIN of 4 to 8 digits.").format(name=display_name)
    return _("No PIN is set, so nobody can add content here. In the CMS, open Displays, edit this display "
             "and give it a PIN of 4 to 8 digits.")


def _player(run: Callable, config: PlayerConfig | None) -> Line:
    title = _("Player")
    name, service = (config.player, config.service) if config else status.player_status(player_config.default_config_dir())
    answer = run(["systemctl", "--user", "is-active", service])
    if answer in ("active", "activating", "reloading"):
        return Line("player", State.GOOD, title, _("{player} is running.").format(player=name))
    return Line("player", State.BAD, title, _("{player} is not running. Restart the computer, "
                                              "or choose the player again.").format(player=name), "player")


def _resolution(screen: tuple[int, int], state: DisplayState | None) -> Line:
    title = _("Resolution")
    width, height = screen
    here = f"{width} × {height}"
    if not state or not state.width or not state.height:
        return Line("resolution", State.GOOD, title, here)
    there = f"{state.width} × {state.height}"
    if (width, height) == (state.width, state.height):
        return Line("resolution", State.GOOD, title, _("{size}, the same as in the CMS.").format(size=here))
    if (width > height) != (state.width > state.height):
        return Line("resolution", State.BAD, title,
                    _("The screen is turned: it is {here} and the CMS has {there}. Turn it in the settings, "
                      "or correct the display in the CMS.").format(here=here, there=there), "displays")
    return Line("resolution", State.LOOK, title,
                _("The screen is {here} and the CMS has {there}. The content is scaled to fit.").format(
                    here=here, there=there), "displays")
