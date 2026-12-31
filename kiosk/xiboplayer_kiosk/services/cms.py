"""The CMS of the player: read, complete and write its settings.

One writer per player, called after the CMS page collects URL/key/name. They
write to the player-specific config file; NO doas needed (we write into
$HOME/.config/xiboplayer/<player>/config.json owned by the xibo user).
"""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass, field, replace
from pathlib import Path
from urllib.parse import urlsplit


def _ensure_slash(url: str) -> str:
    return url if url.endswith("/") else url + "/"


@dataclass(frozen=True)
class Settings:
    """What the player knows about its CMS; empty where nothing is stored."""

    url: str = ""
    key: str = field(default="", repr=False)
    name: str = ""
    api: str = ""  # below the address, when it is not the usual one


class SettingsError(ValueError):
    """The settings cannot be saved; the text is for the person at the computer."""


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def read_for_player(player: str, config_dir: Path, data_dir: Path) -> Settings:
    """What is stored for this player. Falls back to Chromium."""
    if player == "Arexibo":
        data = _read(data_dir / "cms.json")
        found = (data.get("address"), data.get("key"), data.get("displayName"))
    else:
        data = _read(config_dir / ("electron" if player == "Electron" else "chromium") / "config.json")
        found = (data.get("cmsUrl"), data.get("cmsKey"), data.get("displayName"), data.get("playerApiBase"))
    return Settings(*(value.strip() if isinstance(value, str) else "" for value in found))


def _address(url: str) -> tuple:
    """The parts that make two addresses the same server. ValueError when it is none."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or any(c.isspace() for c in url):
        raise ValueError("not the address of a server")
    return parts.scheme, parts.hostname, parts.port or {"http": 80, "https": 443}[parts.scheme], parts.path


def complete(url: str, key: str, name: str, stored: Settings) -> Settings:
    """What to save when the person typed this; what they left empty stays as it was."""
    url, key, name = url.strip(), key.strip(), name.strip()
    if not url:
        raise SettingsError("Enter the address of the CMS. Nothing was saved.")
    url = _ensure_slash(url if "://" in url else "https://" + url)
    try:
        address = _address(url)
    except ValueError:
        raise SettingsError(f"{url} is not the address of a CMS. Nothing was saved.") from None
    if not key:
        if not stored.key:
            raise SettingsError("Enter the key of the CMS. Nothing was saved.")
        try:
            same = address == _address(_ensure_slash(stored.url))
        except ValueError:
            same = False
        if not same:
            raise SettingsError(
                "The stored key belongs to another address. Enter the key of this one. Nothing was saved."
            )
        key = stored.key
    return replace(stored, url=url, key=key, name=name or stored.name)


def _write_json(path: Path, url: str, key: str, display_name: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = _read(path)
    data["cmsUrl"] = _ensure_slash(url)
    data["cmsKey"] = key
    if display_name:
        data["displayName"] = display_name
    path.write_text(json.dumps(data, indent=2))


def write_chromium(config_dir: Path, url: str, key: str, display_name: str) -> None:
    _write_json(config_dir / "chromium" / "config.json", url, key, display_name)


def write_electron(config_dir: Path, url: str, key: str, display_name: str) -> None:
    _write_json(config_dir / "electron" / "config.json", url, key, display_name)


def write_arexibo(data_dir: Path, url: str, key: str, display_name: str) -> None:
    """Arexibo uses ~/.local/share/xibo/cms.json with a different schema."""
    data_dir.mkdir(parents=True, exist_ok=True)
    hw_key = "xibo-" + secrets.token_hex(6)
    (data_dir / "cms.json").write_text(json.dumps({
        "address": _ensure_slash(url),
        "key": key,
        "displayId": hw_key,
        "displayName": display_name or hw_key,
    }, indent=2))


def write_for_player(
    player: str,
    config_dir: Path,
    data_dir: Path,
    url: str,
    key: str,
    display_name: str,
) -> None:
    """Dispatch on current player. Falls back to Chromium."""
    if player == "Electron":
        write_electron(config_dir, url, key, display_name)
    elif player == "Arexibo":
        write_arexibo(data_dir, url, key, display_name)
    else:
        write_chromium(config_dir, url, key, display_name)


def checks_certificates(player: str, config_dir: Path) -> bool:
    """Whether the player will check the certificate of the CMS.

    Only Chromium can be told not to (relaxSslCerts). Electron uses that
    setting for media and streams, never for the CMS.
    """
    if player in ("Electron", "Arexibo"):
        return True
    return _read(config_dir / "chromium" / "config.json").get("relaxSslCerts") is not True
