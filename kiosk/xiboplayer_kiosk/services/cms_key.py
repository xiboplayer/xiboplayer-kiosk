"""Ask the CMS whether it takes the key that was just saved.

A player with a wrong key shows nothing but a black screen. The question uses
the API of the players with an identity that no display has, so the CMS
registers nothing. A CMS without that API cannot be asked and is not mentioned.
"""

from __future__ import annotations

from ..assistant.cms_client import CmsClient, CmsError
from ..assistant.player_config import DEFAULT_API, PlayerConfig
from .cms import Settings

_NOBODY = "xiboplayer-kiosk-check"


def message(settings: Settings, again_after: float = 1.0) -> str:
    """The text for the person at the computer, "" when there is nothing to tell."""
    api = "/" + (settings.api or DEFAULT_API).strip("/")
    config = PlayerConfig("", "", settings.url.rstrip("/"), settings.key, _NOBODY, api_path=api)
    try:
        CmsClient(config, retry_delays=(again_after,)).state()
    except CmsError as error:
        if error.code == "denied":
            return f"The settings are saved, but {settings.url} does not accept this key. Enter the key again."
        if error.code == "offline":
            return (
                f"The settings are saved, but {settings.url} does not answer. "
                "Check the address and the network of this computer."
            )
    return ""
