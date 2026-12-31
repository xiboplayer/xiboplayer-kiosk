"""A small CMS for the tests: the calls of the player API the assistant uses.

It keeps the rules of the real one (PIN, five tries, only its own media, one
programme) and can be told to fail. Run it by hand with
``python3 -m xiboplayer_kiosk.tests.fake_cms`` to try the window.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

API = "/player/api/v2"
EXTENSIONS = {"jpg": "image", "png": "image", "webp": "image", "gif": "image",
              "mp4": "video", "webm": "video", "pdf": "pdf"}


def kind_of(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG"):
        return "png"
    if data.startswith(b"GIF8"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[4:8] == b"ftyp":
        return "mp4"
    if data.startswith(b"\x1a\x45\xdf\xa3"):
        return "webm"
    return "pdf" if data.startswith(b"%PDF") else None


class FakeCms:
    """State and switches of the server; use it as a context manager."""

    def __init__(self, port: int = 0):
        self.pin: str | None = "2468"
        self.server_key, self.hardware_key = "server-key", "pwa-1"
        self.display = {"name": "Stand 14", "width": 1920, "height": 1080, "orientation": "landscape"}
        self.limits = {"maxBytes": 5_000_000, "extensions": list(EXTENSIONS)}
        self.registered, self.has_onsite, self.has_api = True, True, True
        self.media: dict[int, dict] = {}
        self.programme: dict | None = None
        self.former: list | None = None  # the one before the last change, in a list because it can be none
        self.has_chat, self.chat_works = True, True
        self.talks: list[dict] = []  # what was sent to the chat
        self.languages: list[str | None] = []  # asked for in the chat
        self.wrong, self.locked_until = 0, 0.0
        self.tokens: set[str] = set()
        self.calls: list[tuple[str, str]] = []  # (method, path below the API)
        self.pins: list[str | None] = []
        # What to do with the next calls to a path: "drop" closes the
        # connection, "drop_after" does the work and then closes it, a number
        # is a status, (status, name) an error with its name, and an Event
        # holds the call until the test has seen what the window shows.
        self.failures: dict[str, list] = {}
        self.delay = 0.0
        self.lock = threading.Lock()
        self.server = ThreadingHTTPServer(("127.0.0.1", port), self._handler())
        self.server.daemon_threads = True
        self.server.handle_error = lambda *_: None  # connections cut on purpose

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()

    def paths(self, method: str | None = None) -> list[str]:
        return [path for verb, path in self.calls if method in (None, verb)]

    def view(self) -> dict | None:
        if self.programme is None:
            return None
        items = [{**{k: self.media[i["mediaId"]][k] for k in ("mediaId", "name", "type", "size")},
                  "duration": i["duration"]} for i in self.programme["items"]]
        return {**self.programme, "items": items}

    # -- the calls ------------------------------------------------------------

    def answer(self, method: str, path: str, headers, body: bytes):
        if path == "/health" and self.has_api:
            return 200, {"version": 2, "status": "ok"}, {}
        if not self.has_api:
            return 404, None, {}
        if path == "/auth":
            data = json.loads(body)
            if data.get("serverKey") != self.server_key:
                return 403, {"error": "access_denied", "message": "Wrong key"}, {}
            token = f"token-{len(self.tokens) + 1}"
            if not self.registered or data.get("hardwareKey") != self.hardware_key:
                return 200, {"token": token, "expiresIn": 600, "displayId": None, "registered": False}, {}
            self.tokens.add(token)
            return 200, {"token": token, "expiresIn": 600, "displayId": 7}, {}
        match = re.fullmatch(r"/displays/(\d+)/onsite(/pin|/media|/link|/chat|/undo)?", path)
        if not match or not self.has_onsite:
            return 404, {"error": "not_found", "message": "Not found"}, {}
        if headers.get("Authorization", "").removeprefix("Bearer ") not in self.tokens or match[1] != "7":
            return 401, {"error": "unauthorized", "message": "Token"}, {}
        if method == "GET" and not headers.get("X-Onsite-Pin"):
            return 200, {"enabled": self.pin is not None}, {}  # without the PIN it tells nothing else
        refused = self.check_pin(headers.get("X-Onsite-Pin"))
        if refused:
            return refused
        if method == "GET":
            return 200, {"enabled": True, "display": self.display,
                         "limits": self.limits, "programme": self.view(), "undo": self.can_undo()}, {}
        return getattr(self, "do_" + (match[2] or "/" + method.lower())[1:])(headers, body)

    def check_pin(self, pin):
        self.pins.append(pin)
        if self.pin is None:
            return 409, {"error": "no_pin", "message": "No PIN"}, {}
        left = self.locked_until - time.time()
        if left > 0:
            return 423, {"error": "locked", "message": "Locked"}, {"Retry-After": str(int(left) + 1)}
        if pin != self.pin:
            self.wrong += 1
            if self.wrong >= 5:
                self.wrong, self.locked_until = 0, time.time() + 600
            return 403, {"error": "wrong_pin", "message": "Wrong PIN"}, {}
        self.wrong = 0
        return None

    def do_pin(self, _headers, _body):
        return 204, None, {}

    def do_media(self, headers, body):
        boundary = headers["Content-Type"].split("boundary=")[1].encode()
        part = body.split(b"--" + boundary)[1]
        head, data = part[2:].split(b"\r\n\r\n", 1)
        data = data[:-2]
        name = re.search(rb'name="file"; filename="([^"]*)"', head)[1].decode()
        if len(data) > self.limits["maxBytes"]:
            return 413, {"error": "too_large", "message": "Too large"}, {}
        kind = kind_of(data)
        if kind not in self.limits["extensions"]:
            return 415, {"error": "bad_type", "message": "Type"}, {}
        md5 = hashlib.md5(data).hexdigest()
        for media in self.media.values():
            if media["md5"] == md5:
                return 201, media, {}
        media_id = 100 + len(self.media)
        duration = {"image": 10, "video": 21, "pdf": 60}[EXTENSIONS[kind]]
        self.media[media_id] = {"mediaId": media_id, "name": name, "type": EXTENSIONS[kind],
                                "duration": duration, "size": len(data), "md5": md5}
        return 201, self.media[media_id], {}

    def do_put(self, _headers, body):
        data = json.loads(body)
        items = data.get("items")
        if (data.get("mode") not in ("replace", "add") or not items or len(items) > 50
                or any(i["mediaId"] not in self.media or i["duration"] < 1 for i in items)):
            return 422, {"error": "invalid", "message": "Values"}, {}
        self.change({"mode": data["mode"], "until": data["until"],
                     "updatedAt": "2026-12-30T10:00:00+01:00", "items": items})
        return 200, self.view(), {}

    def do_delete(self, _headers, _body):
        self.change(None)
        return 204, None, {}

    def change(self, programme):
        if self.programme != programme:
            self.former = [self.programme]
        self.programme = programme

    def can_undo(self) -> bool:
        return self.former is not None and all(
            item["mediaId"] in self.media for item in (self.former[0] or {"items": []})["items"])

    def do_undo(self, _headers, _body):
        """The programme from before the last change; again it does nothing more."""
        if self.former and not self.can_undo():
            return 409, {"error": "cannot_undo", "message": "A file is gone"}, {}
        if self.former:
            until = (self.former[0] or {}).get("until")
            ended = until and datetime.fromisoformat(until) < datetime.now().astimezone()
            self.programme, self.former = None if ended else self.former[0], None
        return 200, self.view() or b"null", {}

    def do_link(self, _headers, _body):
        return 201, {"url": self.url + API + "/onsite#link-token", "expiresAt": "2026-12-30T10:30:00+01:00"}, {}

    def do_chat(self, headers, body):
        """Understands very little, but answers in the form of the real one."""
        data = json.loads(body)
        self.talks.append(data)
        self.languages.append(headers.get("Accept-Language"))
        if not self.has_chat:
            return 404, {"error": "not_found", "message": "Not found"}, {}
        if not self.chat_works:
            return 503, {"error": "assistant_unavailable", "message": "No answer"}, {}
        words = data["message"].lower()
        before, action, suggestions = self.programme, "ask", []
        if any(number not in self.media for number in data["files"]):
            return 422, {"error": "invalid", "message": "Files"}, {}
        if not words:
            action, reply = "other", "Hello. Send me pictures or videos and tell me what you want."
        elif "undo" in words:
            action, reply = "undo", "Done. The screen shows what it had before."
            self.do_undo(None, None)
        elif "remove" in words:
            action, reply = "remove", "Done. What was added here is not shown any more."
            self.change(None)
        elif data["files"] or "seconds" in words and self.programme:
            seconds = int((re.findall(r"\d+", words) or [10])[0])
            numbers = data["files"] or [item["mediaId"] for item in self.programme["items"]]
            items = [{"mediaId": number, "duration": seconds if self.media[number]["type"] == "image"
                      else self.media[number]["duration"]} for number in numbers]
            sunday = "2027-01-03T22:59:59Z" if "sunday" in words else None
            action, reply = "show", (f"Done. The screen shows {len(items)} files, {seconds} seconds each, "
                                     f"{'until Sunday 3 January' if sunday else 'until someone removes them'}.")
            self.change({"mode": "replace", "until": sunday, "items": items})
        else:
            reply = "Do you want to remove what was added here, or to show it for a different time?"
            suggestions = [{"label": "Remove it", "message": "Remove what is on"},
                           {"label": "5 seconds each", "message": "5 seconds each"}]
        return 200, {"conversation": data["conversation"] or "talk-1", "language": "en", "reply": reply,
                     "action": action, "programme": self.view(), "undo": action in ("show", "remove") and self.programme != before,
                     "suggestions": suggestions}, {}

    # -- the server -----------------------------------------------------------

    def _handler(self):
        cms = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def handle_any(self):
                path = self.path.removeprefix(API)
                name = path.rsplit("/", 1)[-1]
                with cms.lock:
                    cms.calls.append((self.command, path))
                    todo = cms.failures.get(name) or [None]
                    failure = todo.pop(0)
                if failure == "drop":
                    self.close_connection = True
                    self.connection.close()
                    return
                if isinstance(failure, int):
                    # Like a proxy: answers before reading, without JSON.
                    self.reply(failure, None, {"Retry-After": "1"} if failure == 429 else {})
                    self.close_connection = True
                    return
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                time.sleep(cms.delay)
                if isinstance(failure, threading.Event):
                    failure.wait(20)
                if isinstance(failure, tuple):
                    self.reply(failure[0], {"error": failure[1], "message": "Told to"}, {})
                    return
                with cms.lock:
                    result = cms.answer(self.command, path, self.headers, body)
                if failure == "drop_after":
                    self.close_connection = True
                    self.connection.close()
                    return
                self.reply(*result)

            def reply(self, status, data, headers):
                body = data if isinstance(data, bytes) else b"" if data is None else json.dumps(data).encode()
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                if status != 204:
                    self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = do_PUT = do_DELETE = handle_any  # noqa: N815

            def log_message(self, *args):
                pass

        return Handler


if __name__ == "__main__":
    with FakeCms(8099) as fake:
        print(fake.url, flush=True)
        threading.Event().wait()
