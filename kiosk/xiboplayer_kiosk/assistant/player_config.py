"""What the player on this computer already knows: its CMS and its identity.

Everything is read, never written. The Electron and Chromium players keep the
CMS in ``~/.config/xiboplayer/<player>/config.json`` and the hardware key in
the local storage of their browser; Arexibo keeps both in
``~/.local/share/xibo/cms.json``. The player runs as the same user as the
kiosk session.
"""

from __future__ import annotations

import http.client
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from ..services.status import player_status
from .webstorage import read_item

DEFAULT_API = "/player/api/v2"
_DEFAULT_PORTS = {"electron": 8765, "chromium": 8766}
_STORAGE = {
    "electron": Path("electron") / "Local Storage" / "leveldb",
    "chromium": Path("chromium") / "Default" / "Local Storage" / "leveldb",
}


class PlayerConfigError(Exception):
    """The player is not set up; ``code`` says what is missing."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code  # "no_cms" or "no_identity"


@dataclass(frozen=True)
class PlayerConfig:
    player: str
    service: str
    cms_url: str
    cms_key: str = field(repr=False)
    hardware_key: str = field(repr=False)
    display_name: str = ""
    api_path: str = DEFAULT_API


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _text(data: dict, *names: str) -> str:
    for name in names:
        value = data.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _key_from_player(port: int) -> str:
    """Ask the player itself, for the versions that answer on /info."""
    connection = http.client.HTTPConnection("localhost", port, timeout=2)
    try:
        connection.request("GET", "/info")
        response = connection.getresponse()
        if response.status != 200:
            return ""
        data = json.loads(response.read(65536))
    except (OSError, http.client.HTTPException, ValueError):
        return ""
    finally:
        connection.close()
    return _text(data, "hardwareKey") if isinstance(data, dict) else ""


def _key_from_storage(directory: Path, port: int) -> str:
    raw = read_item(directory, "xibo_global", f"http://localhost:{port}")
    try:
        data = json.loads(raw or "")
    except ValueError:
        return ""
    return _text(data, "hardwareKey") if isinstance(data, dict) else ""


def default_config_dir() -> Path:
    return Path.home() / ".config" / "xiboplayer"


def load(config_dir: Path | None = None, data_home: Path | None = None) -> PlayerConfig:
    """Read the configuration of the player chosen for this computer."""
    home = Path.home()
    config_dir = config_dir or default_config_dir()
    data_home = data_home or Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    player, service = player_status(config_dir)

    if player == "Arexibo":
        data = _read_json(data_home / "xibo" / "cms.json")
        cms_url, cms_key = _text(data, "address"), _text(data, "key")
        name = _text(data, "display_name", "displayName")
        api_path = DEFAULT_API
        find_key = lambda: _text(data, "display_id", "displayId")  # noqa: E731
    else:
        kind = "electron" if player == "Electron" else "chromium"
        data = _read_json(config_dir / kind / "config.json")
        cms_url, cms_key = _text(data, "cmsUrl"), _text(data, "cmsKey")
        name = _text(data, "displayName")
        api_path = "/" + (_text(data, "playerApiBase") or DEFAULT_API).strip("/")
        port = data.get("serverPort")
        if not isinstance(port, int) or not 0 < port < 65536:
            port = _DEFAULT_PORTS[kind]

        def find_key() -> str:
            return (
                _text(data, "hardwareKey")
                or _key_from_player(port)
                or _key_from_storage(data_home / "xiboplayer" / _STORAGE[kind], port)
            )

    if not cms_url or not cms_key:
        raise PlayerConfigError("no_cms")
    hardware_key = find_key()
    if not hardware_key:
        raise PlayerConfigError("no_identity")
    return PlayerConfig(player, service, cms_url.rstrip("/"), cms_key, hardware_key, name, api_path)
