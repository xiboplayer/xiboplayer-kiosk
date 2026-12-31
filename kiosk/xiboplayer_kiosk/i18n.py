"""The language of the assistant: the one of the kiosk.

Translations are the usual gettext files of the domain ``xiboplayer-kiosk``;
their sources are in ``kiosk/po``. The language comes from the environment
and, when a shortcut started the program without one, from the setting of
the computer.
"""

from __future__ import annotations

import gettext as _gettext
import locale
import os
from pathlib import Path

from .services import status

DOMAIN = "xiboplayer-kiosk"
LOCALE_DIR = Path(os.environ.get("XIBO_LOCALE_DIR") or "/usr/share/locale")

_texts: _gettext.NullTranslations = _gettext.NullTranslations()


def _(text: str) -> str:
    return _texts.gettext(text)


def ngettext(one: str, many: str, number: int) -> str:
    return _texts.ngettext(one, many, number)


def N_(text: str) -> str:  # noqa: N802
    """Mark a text for translation where it cannot be translated yet."""
    return text


def tag() -> str:
    """The language of the texts, for whoever has to answer in the same one."""
    return _texts.info().get("language") or "en"


def language(environment: dict[str, str]) -> str:
    """The first setting that says something, in the order of gettext."""
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = environment.get(name, "")
        if value and value not in ("C", "POSIX", "C.UTF-8", "C.utf8"):
            return value
    return status.locale_status()


def setup(directory: Path = LOCALE_DIR) -> None:
    """Choose the language; call it before GTK starts."""
    global _texts
    chosen = language(dict(os.environ))
    os.environ.setdefault("LANG", chosen)
    if os.environ["LANG"] in ("", "C", "POSIX", "C.UTF-8", "C.utf8"):
        os.environ["LANG"] = chosen
    try:
        locale.setlocale(locale.LC_ALL, "")
    except locale.Error:
        pass  # the dates stay in English
    wanted = [part for part in os.environ.get("LANGUAGE", "").split(":") if part] or [chosen]
    # Texts are written in English: asked for first, it needs no file.
    if wanted[0].split("_")[0].split(".")[0] in ("en", "C", "POSIX"):
        _texts = _gettext.NullTranslations()
    else:
        _texts = _gettext.translation(DOMAIN, directory, languages=wanted, fallback=True)
