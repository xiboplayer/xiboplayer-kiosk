"""What the window says about errors, files and dates, in the words of its user."""

from __future__ import annotations

from datetime import datetime

from ..i18n import _, ngettext
from .cms_client import MAX_ITEMS, Programme
from .filetypes import MAX_PIXELS, Problem
from .stick import StickFile


def size(count: int) -> str:
    for unit in ("B", "KB", "MB"):
        if count < 1000:
            return f"{count:.0f} {unit}"
        count /= 1000
    return f"{count:.1f} GB"


def seconds(count: int) -> str:
    if count >= 60 and count % 60 == 0:
        return ngettext("{count} minute", "{count} minutes", count // 60).format(count=count // 60)
    return ngettext("{count} second", "{count} seconds", count).format(count=count)


def until(moment: datetime | None, now: datetime) -> str:
    if moment is None:
        return _("Until it is removed")
    moment = moment.astimezone(now.tzinfo)
    whole_day = (moment.hour, moment.minute) == (23, 59)
    days = (moment.date() - now.date()).days
    if whole_day and days == 0:
        return _("Until the end of today")
    if whole_day and days == 1:
        return _("Until the end of tomorrow")
    # Translators: weekday, day and month, see strftime. xgettext:no-python-format
    day = moment.strftime(_("%A %-d %B"))
    if whole_day:
        return _("Until the end of {day}").format(day=day)
    return _("Until {day} at {time}").format(day=day, time=f"{moment:%H:%M}")


def about_file(file: StickFile, max_bytes: int, screen: tuple[int, int]) -> str:
    """The line below the name: what it is, or why it cannot be shown."""
    info, problem = file.info, file.problem
    if problem is Problem.TYPE:
        if info.extension:
            return _("The screen cannot show {type} files.").format(type=info.extension.upper())
        return _("Not a picture, video or PDF that the screen can show.")
    if problem is Problem.EMPTY:
        return _("The file is empty.")
    if problem is Problem.SIZE:
        return _("Too large: {size}. The limit is {limit}.").format(size=size(file.size), limit=size(max_bytes))
    if problem is Problem.PIXELS:
        return _("Too many pixels: {width} × {height}. The limit is {limit} megapixels.").format(
            width=info.width, height=info.height, limit=MAX_PIXELS // 1_000_000)
    if problem is Problem.DAMAGED:
        return _("The file is damaged or not complete.")
    if problem is Problem.CODEC:
        return _("The screen cannot play this kind of video. Save it as MP4 (H.264).")
    if problem is Problem.HEAVY:
        return _("The video is {width} × {height}, more than this screen ({screen}). It may not play smoothly.").format(
            width=info.width, height=info.height, screen=f"{screen[0]} × {screen[1]}")
    if problem is Problem.UNREADABLE:
        return _("The file cannot be read.")
    kind = {"image": _("Picture"), "video": _("Video")}.get(info.kind, _("PDF"))
    pixels = f"{info.width} × {info.height}" if info.width and info.height else ""
    return " · ".join(part for part in (kind, pixels, size(file.size)) if part)


def about_refused(code: str, max_bytes: int) -> str:
    """Why the CMS or the stick kept back one file, while the others went on."""
    if code == "too_large":
        return _("Too large for the CMS. The limit is {limit}.").format(limit=size(max_bytes))
    if code == "bad_type":
        return _("The CMS does not accept this kind of file.")
    if code == "unreadable":
        return _("The file cannot be read.")
    return _("The CMS did not accept this file.")


def minutes_left(wait: float) -> str:
    minutes = max(1, int(-(-wait // 60)))
    return ngettext("Too many wrong PINs. Try again in {count} minute.",
                    "Too many wrong PINs. Try again in {count} minutes.", minutes).format(count=minutes)


def about_error(code: str, address: str) -> tuple[str, str]:
    """Title and explanation of an error that stops everything."""
    if code in ("offline", "redirected"):
        return _("The CMS cannot be reached"), _("There is no answer from {address}. "
                                                 "Check the network.").format(address=address)
    if code == "tls":
        return _("The CMS cannot be reached"), _("The certificate of {address} is not valid, "
                                                 "or this computer has a wrong date.").format(address=address)
    if code == "unsupported":
        return _("Not possible with this CMS"), _("Content cannot be added here with this CMS. "
                                                  "Add it at {address}.").format(address=address)
    if code == "no_cms":
        return _("No CMS is set"), _("This computer does not know yet where its content comes from.")
    if code == "no_identity":
        return _("The player is not ready"), _("The player has not contacted its CMS yet. "
                                               "Start the player and look here again in a minute.")
    if code == "denied":
        return _("The CMS does not accept this computer"), _("The key of the CMS on this computer is not right.")
    if code == "not_approved":
        return _("This display is not approved yet"), _("In the CMS, open Displays and authorise the new display.")
    if code == "stick_gone":
        return _("The USB stick was removed"), _("Plug it in again to go on.")
    if code == "nothing_left":
        return _("Nothing was added"), _("None of the files could be used.")
    if code == "too_many":
        return _("These are too many files"), _("{limit} files at most can be shown. Choose fewer, "
                                                 "or replace what was added before.").format(limit=MAX_ITEMS)
    if code == "library_full":
        return _("The CMS has no more room"), _("Ask the person who runs the CMS to make room.")
    if code == "cannot_undo":
        return _("This cannot be undone"), _("The content was changed again, or one of the files is not "
                                             "in the CMS any more.")
    if code == "busy":
        return _("The CMS is busy"), _("Try again in a minute.")
    if code == "invalid":
        return _("The CMS did not accept the change"), _("Try again, or add the content at {address}.").format(address=address)
    if code == "assistant_unavailable":
        return _("This does not work with words now"), _("Go on with the buttons, they do the same.")
    if code == "stopped":
        return _("Something went wrong here"), _("The assistant stopped before it did something wrong. "
                                                 "Close it and start again.")
    return _("The CMS has a problem"), _("{address} answers with an error. Try again later, "
                                         "or tell the person who runs the CMS.").format(address=address)


def unchanged() -> str:
    return _("The content on the screen has not changed.")


def about_stick(code: str) -> tuple[str, str]:
    if code == "format":
        return _("This USB stick cannot be read"), _("Its format is not known here. Use a stick formatted "
                                                     "as FAT32, exFAT or NTFS.")
    if code == "no_service":
        return _("USB sticks cannot be read"), _("This computer has no program to open them. "
                                                 "Use a phone to add content.")
    if code == "not_allowed":
        return _("USB sticks cannot be read"), _("This computer does not allow it. Use a phone to add content.")
    if code == "in_use":
        return _("This USB stick is in use"), _("Another program has opened it. Take it out and plug it in again.")
    return _("This USB stick cannot be read"), _("Take it out and plug it in again, or try another one.")


def about_programme(programme: Programme, now: datetime) -> str:
    count = len(programme.items)
    files = ngettext("{count} file", "{count} files", count).format(count=count)
    return f"{files} · {until(programme.until, now)}"


def tries_again(code: str) -> bool:
    """True when the same thing can work a moment later."""
    return code not in ("unsupported", "no_cms", "nothing_left", "too_many", "cannot_undo", "assistant_unavailable",
                        "stopped")
