"""The calls to the CMS: the content added at the screen, as this display.

Errors come as :class:`CmsError` with a short code; the window has a text for
each one. Calls that can be repeated without harm are repeated when the
connection is lost. Checking a PIN is not one of them: the CMS counts tries.
It is only tried once more when there was no connection to send it over.
"""

from __future__ import annotations

import http.client
import json
import os
import socket
import ssl
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit

from .. import i18n
from .contract import requires
from .player_config import PlayerConfig

CONNECT_TIMEOUT = 10
ANSWER_TIMEOUT = 90
RETRY_DELAYS = (2, 5, 10)
MAX_ITEMS = 50  # files in a programme
MAX_MESSAGE = 1000
MAX_SUGGESTIONS = 6
_BLOCK = 64 * 1024
_MAX_ANSWER = 1024 * 1024

_BY_STATUS = {
    401: "token", 403: "denied", 404: "unsupported", 405: "unsupported", 409: "no_pin",
    413: "too_large", 415: "bad_type", 422: "invalid", 423: "locked", 429: "busy",
}
_BY_NAME = {"wrong_pin", "no_pin", "too_large", "bad_type", "locked", "busy", "library_full", "cannot_undo",
            "assistant_unavailable"}
CODES = _BY_NAME | set(_BY_STATUS.values()) - {"token"}
_AGAIN = {"offline", "server", "busy"}


class CmsError(Exception):
    """A call that did not work.

    Codes: ``offline``, ``tls``, ``redirected``, ``unsupported``, ``denied``,
    ``not_approved``, ``wrong_pin``, ``no_pin``, ``locked``, ``too_large``,
    ``library_full``, ``bad_type``, ``invalid``, ``cannot_undo``, ``busy``,
    ``server``, ``bad_answer``,
    ``assistant_unavailable`` (only the chat), ``unreadable`` (the file, not
    the CMS), ``cancelled``.
    """

    def __init__(self, code: str, retry_after: int = 0, unsent: bool = False):
        super().__init__(code)
        self.code = code
        self.retry_after = retry_after
        self.unsent = unsent  # there was no connection, so the CMS has not seen the call


class Cancel:
    """Stops a call from another thread, also while it waits for the network."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._socket: socket.socket | None = None

    def set(self) -> None:
        with self._lock:
            self._event.set()
            self._shut()

    def is_set(self) -> bool:
        return self._event.is_set()

    def wait(self, seconds: float) -> bool:
        return self._event.wait(seconds)

    def watch(self, sock: socket.socket | None) -> None:
        with self._lock:
            self._socket = sock
            if self._event.is_set():
                self._shut()

    def _shut(self) -> None:
        if self._socket is not None:
            try:
                self._socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


@dataclass(frozen=True)
class Media:
    media_id: int
    name: str
    kind: str  # "image", "video", "pdf"
    duration: int
    size: int


@dataclass(frozen=True)
class Programme:
    mode: str  # "replace" or "add"
    until: datetime | None
    items: tuple[Media, ...]


@dataclass(frozen=True)
class DisplayState:
    enabled: bool
    display_name: str
    width: int
    height: int
    max_bytes: int
    extensions: tuple[str, ...]
    programme: Programme | None
    undo: bool = False  # what was there before the last change can be put back


@dataclass(frozen=True)
class Link:
    url: str
    expires_at: datetime | None


@dataclass(frozen=True)
class Suggestion:
    label: str
    message: str


@dataclass(frozen=True)
class Reply:
    """What the chat answers, and what is on the screen after it."""

    conversation: str
    text: str
    action: str
    programme: Programme | None
    undo: bool
    suggestions: tuple[Suggestion, ...]


def is_pin(pin: str) -> bool:
    return 4 <= len(pin) <= 8 and pin.isascii() and pin.isdigit()


def _moment(value: object) -> datetime | None:
    if not value:
        return None
    moment = datetime.fromisoformat(str(value))
    return moment if moment.tzinfo else moment.astimezone()


def _media(data: dict) -> Media:
    return Media(int(data["mediaId"]), str(data.get("name") or ""), str(data.get("type") or ""),
                 int(data.get("duration") or 0), int(data.get("size") or 0))


def _programme(data: dict | None) -> Programme | None:
    if not data:
        return None
    return Programme(str(data["mode"]), _moment(data.get("until")),
                     tuple(_media(item) for item in data.get("items") or ()))


def _reply(data: dict) -> Reply:
    if not isinstance(data["reply"], str):
        raise ValueError("no text")
    return Reply(str(data["conversation"]), data["reply"], str(data.get("action") or ""),
                 _programme(data["programme"]), data.get("undo") is True,
                 tuple(Suggestion(str(one["label"]), str(one["message"]))
                       for one in (data.get("suggestions") or ())[:MAX_SUGGESTIONS]))


def _whole(value: object) -> int:
    try:
        return max(0, int(str(value)))
    except ValueError:
        return 0


class CmsClient:
    """One display on its CMS. Not to be shared between threads at one time."""

    def __init__(self, config: PlayerConfig, retry_delays: Sequence[float] = RETRY_DELAYS):
        self._config = config
        self._base = config.cms_url
        self._retry_delays = tuple(retry_delays)
        self.on_retry: Callable[[], None] | None = None  # the connection was lost
        self._found = False
        self._token = ""
        self._display_id = 0
        self.returned: Programme | None = None  # the last programme that the CMS told

    @property
    def signed_in(self) -> bool:
        """The CMS knows this display and has approved it."""
        return bool(self._token)

    # -- the calls ------------------------------------------------------------

    def state(self, pin: str | None = None) -> DisplayState:
        """The display. Without the PIN the CMS says only whether there is one."""
        data = self._call("GET", "", pin)
        self.returned = self._parsed(_programme, data.get("programme"))
        try:
            display, limits = data.get("display") or {}, data.get("limits") or {}
            if pin is not None and not (display and limits.get("extensions")):
                raise ValueError("less than what the PIN gives a right to")
            return DisplayState(
                enabled=data["enabled"] is True,
                display_name=str(display.get("name") or ""),
                width=int(display.get("width") or 0),
                height=int(display.get("height") or 0),
                max_bytes=int(limits.get("maxBytes") or 0),
                extensions=tuple(str(e).lower().lstrip(".") for e in limits.get("extensions") or ()),
                programme=self.returned,
                undo=data.get("undo") is True,
            )
        except (AttributeError, KeyError, TypeError, ValueError):
            raise CmsError("bad_answer") from None

    def check_pin(self, pin: str) -> None:
        self._call("POST", "/pin", pin, repeat=False)

    def upload(self, source, pin: str, progress: Callable[[int, int], None] | None = None,
               cancel: Cancel | None = None) -> Media:
        """Send a file; ``source`` has ``name``, ``size`` and ``open()``."""
        name = source.name.replace('"', "%22").replace("\r", "%0D").replace("\n", "%0A")
        boundary = "xibo-" + os.urandom(16).hex()
        head = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
                "Content-Type: application/octet-stream\r\n\r\n").encode("utf-8", "replace")
        tail = f"\r\n--{boundary}--\r\n".encode()

        def body(send: Callable[[bytes], None]) -> None:
            send(head)
            sent = 0
            try:
                file = source.open()
            except OSError:
                raise CmsError("unreadable") from None
            with file:
                while sent < source.size:
                    try:
                        block = file.read(min(_BLOCK, source.size - sent))
                    except OSError:
                        block = b""
                    if not block:
                        raise CmsError("unreadable")
                    send(block)
                    sent += len(block)
                    if progress:
                        progress(sent, source.size)
            send(tail)

        data = self._call("POST", "/media", pin, body=body, length=len(head) + source.size + len(tail),
                          content_type=f"multipart/form-data; boundary={boundary}", cancel=cancel)
        return self._parsed(_media, data)

    def publish(self, items: Sequence[tuple[int, int]], mode: str, until: datetime | None, pin: str,
                cancel: Cancel | None = None) -> Programme:
        body = {
            "items": [{"mediaId": media, "duration": duration} for media, duration in items],
            "mode": mode,
            "until": until.astimezone().isoformat(timespec="seconds") if until else None,
        }
        programme = self._parsed(_programme, self._call("PUT", "", pin, json_body=body, cancel=cancel))
        if programme is None:
            raise CmsError("bad_answer")
        self.returned = programme
        return programme

    def remove(self, pin: str) -> None:
        self._call("DELETE", "", pin)
        self.returned = None

    def undo(self, pin: str) -> Programme | None:
        """Put back what was there before the last change; again it does nothing more."""
        self.returned = self._parsed(_programme, self._call("POST", "/undo", pin, can_be_null=True))
        return self.returned

    def chat(self, conversation: str | None, message: str, files: Sequence[int], pin: str,
             cancel: Cancel | None = None) -> Reply:
        """Not repeated after a lost connection, because it may have been done."""
        body = {"conversation": conversation, "message": message[:MAX_MESSAGE], "files": list(files)}
        reply = self._parsed(_reply, self._call(
            "POST", "/chat", pin, headers={"Accept-Language": i18n.tag()}, json_body=body, repeat=False, cancel=cancel))
        self.returned = reply.programme
        return reply

    def link(self, pin: str) -> Link:
        data = self._call("POST", "/link", pin)
        return self._parsed(lambda d: Link(str(d["url"]), _moment(d.get("expiresAt"))), data)

    # -- how they are made ----------------------------------------------------

    @staticmethod
    def _parsed(read: Callable, data: object):
        try:
            return read(data)
        except (AttributeError, KeyError, TypeError, ValueError):
            raise CmsError("bad_answer") from None

    def _call(self, method: str, path: str, pin: str | None = None, *, repeat: bool = True,
              cancel: Cancel | None = None, headers: dict[str, str] | None = None, **request) -> dict:
        if pin is not None and not is_pin(pin):
            raise CmsError("wrong_pin")
        cancel = cancel or Cancel()
        delays = list(self._retry_delays if repeat else self._retry_delays[:1])
        renewed = False
        while True:
            try:
                self._sign_in(cancel)
                sent = {**(headers or {}), "Authorization": f"Bearer {self._token}"}
                if pin is not None:
                    sent["X-Onsite-Pin"] = pin
                return self._send(method, f"/displays/{self._display_id}/onsite{path}", sent,
                                  cancel=cancel, **request)
            except CmsError as error:
                if cancel.is_set():
                    raise CmsError("cancelled") from None
                if error.code == "token":
                    self._token = ""
                    if renewed:
                        raise CmsError("denied") from None
                    renewed = True
                elif error.code in _AGAIN and (repeat or error.unsent) and delays:
                    if self.on_retry:
                        self.on_retry()
                    if cancel.wait(max(delays.pop(0), min(error.retry_after, 30))):
                        raise CmsError("cancelled") from None
                else:
                    raise

    def _sign_in(self, cancel: Cancel) -> None:
        if self._token:
            return
        if not self._found:
            self._find(cancel)
        body = {"serverKey": self._config.cms_key, "hardwareKey": self._config.hardware_key}
        try:
            data = self._send("POST", "/auth", {}, json_body=body, cancel=cancel)
        except CmsError as error:
            raise CmsError("denied") if error.code == "token" else error from None
        if data.get("registered") is False or not data.get("displayId"):
            raise CmsError("not_approved")
        self._display_id = self._parsed(int, data["displayId"])
        self._token = str(data.get("token") or "")
        if not self._token.isascii() or not self._token.isprintable() or not self._token:
            self._token = ""
            raise CmsError("bad_answer")

    def _find(self, cancel: Cancel) -> None:
        """Look for the API before the key of the CMS is sent to anyone."""
        for _ in range(2):
            moved: list[str] = []
            try:
                data = self._send("GET", "/health", {}, cancel=cancel, moved=moved)
            except CmsError as error:
                address = self.moved_to(moved[0]) if error.code == "redirected" and moved else None
                if address is None:
                    raise
                self._base = address
                continue
            if data.get("status") != "ok":
                raise CmsError("unsupported")
            self._found = True
            return
        raise CmsError("redirected")

    def moved_to(self, location: str) -> str | None:
        """The new base address, when the CMS only asks for https."""
        ending = self._config.api_path + "/health"
        try:
            old, new = urlsplit(self._base), urlsplit(location)
            same = old.hostname == new.hostname and new.port in (None, 443) and new.username is None
        except ValueError:
            return None
        if old.scheme == "http" and new.scheme == "https" and same and new.path == old.path + ending:
            return location.removesuffix(ending)
        return None

    def _send(self, method: str, path: str, headers: dict, *, cancel: Cancel, json_body: dict | None = None,
              body: Callable | None = None, length: int = 0, content_type: str = "",
              moved: list[str] | None = None, can_be_null: bool = False) -> dict:
        requires(method == "GET" or path == "/auth" or is_pin(headers.get("X-Onsite-Pin", "")),
                 "nothing is sent without a PIN")
        if cancel.is_set():
            raise CmsError("cancelled")
        if json_body is not None:
            content = json.dumps(json_body).encode()
            content_type, length = "application/json", len(content)
            body = lambda send: send(content)  # noqa: E731
        connection, connected = self._connection(), False
        try:
            connection.connect()
            connected = True
            connection.sock.settimeout(ANSWER_TIMEOUT)
            cancel.watch(connection.sock)
            connection.putrequest(method, self._prefix + path)
            for name, value in {"Accept": "application/json", "User-Agent": "xiboplayer-kiosk", **headers}.items():
                connection.putheader(name, value)
            if body or method in ("POST", "PUT"):
                connection.putheader("Content-Type", content_type or "application/json")
                connection.putheader("Content-Length", str(length))
            connection.endheaders()
            if body:
                try:
                    body(connection.send)
                except OSError:
                    pass  # the server may have refused the file before its end
            response = connection.getresponse()
            data = response.read(_MAX_ANSWER + 1)
            return self._read(response, data, moved, can_be_null)
        except ssl.SSLCertVerificationError:
            raise CmsError("tls") from None
        except (OSError, http.client.HTTPException):
            raise CmsError("offline", unsent=not connected) from None
        finally:
            cancel.watch(None)
            connection.close()

    def _connection(self) -> http.client.HTTPConnection:
        try:
            address = urlsplit(self._base)
            host, port = address.hostname, address.port
        except ValueError:
            host = None
        if not host or address.scheme not in ("http", "https"):
            raise CmsError("offline")
        self._prefix = address.path.rstrip("/") + self._config.api_path
        if address.scheme == "https":
            return http.client.HTTPSConnection(host, port, timeout=CONNECT_TIMEOUT,
                                               context=ssl.create_default_context())
        return http.client.HTTPConnection(host, port, timeout=CONNECT_TIMEOUT)

    @staticmethod
    def _read(response: http.client.HTTPResponse, data: bytes, moved: list[str] | None, can_be_null: bool) -> dict:
        status = response.status
        if 300 <= status < 400:
            if moved is not None:
                moved.append(response.getheader("Location") or "")
            raise CmsError("redirected")
        try:
            answer = json.loads(data) if data and len(data) <= _MAX_ANSWER else None
        except ValueError:
            answer = None
        if status < 300:
            if status == 204 or can_be_null and data.strip() == b"null":
                return {}
            if not isinstance(answer, dict):
                raise CmsError("bad_answer")
            return answer
        name = answer.get("error") if isinstance(answer, dict) else None
        code = name if name in _BY_NAME else _BY_STATUS.get(status, "server" if status >= 500 else "invalid")
        raise CmsError(code, _whole(response.getheader("Retry-After")))
