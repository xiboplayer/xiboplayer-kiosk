"""Tests for the calls to the CMS, against a small fake one."""

import http.client
import io
import socket
import threading
import time

import pytest

from xiboplayer_kiosk.assistant.cms_client import Cancel, CmsClient, CmsError
from xiboplayer_kiosk.assistant.player_config import PlayerConfig
from xiboplayer_kiosk.tests.fake_cms import FakeCms

JPG = b"\xff\xd8\xff\xe0" + b"photo" * 1000


class Source:
    """A file to upload: a name, a size and a way to open it."""

    def __init__(self, name, data, size=None):
        self.name, self.data, self.size = name, data, len(data) if size is None else size

    def open(self):
        return io.BytesIO(self.data)


@pytest.fixture
def cms():
    with FakeCms() as server:
        yield server


def client(cms, **changes):
    values = {"cms_url": cms.url, "cms_key": "server-key", "hardware_key": "pwa-1", **changes}
    return CmsClient(PlayerConfig("Chromium", "xiboplayer-chromium.service", **values), retry_delays=(0, 0, 0))


def failure(call, *args, **kwargs):
    with pytest.raises(CmsError) as error:
        call(*args, **kwargs)
    return error.value


def test_before_the_pin_only_whether_there_is_one(cms):
    state = client(cms).state()
    assert state.enabled and not cms.pins
    assert (state.display_name, state.extensions, state.programme) == ("", (), None)


def test_state_of_the_display(cms):
    state = client(cms).state("2468")
    assert state.enabled and state.programme is None
    assert (state.display_name, state.width, state.height) == ("Stand 14", 1920, 1080)
    assert state.max_bytes == 5_000_000 and "jpg" in state.extensions


@pytest.mark.parametrize("left_out", ["display", "limits"])
def test_with_the_pin_the_whole_state_or_an_error(cms, left_out):
    """Else every file on the stick would be of a kind that the screen cannot show."""
    setattr(cms, left_out, {})
    assert failure(client(cms).state, "2468").code == "bad_answer"


def test_a_wrong_pin_tells_no_state(cms):
    assert failure(client(cms).state, "1111").code == "wrong_pin"


def test_without_a_pin_the_function_is_closed(cms):
    cms.pin = None
    assert client(cms).state().enabled is False
    assert failure(client(cms).check_pin, "1234").code == "no_pin"


def test_upload_publish_and_remove(cms):
    api, steps = client(cms), []
    media = api.upload(Source("a photo.jpg", JPG), "2468", progress=lambda sent, total: steps.append((sent, total)))
    assert (media.name, media.kind, media.size) == ("a photo.jpg", "image", len(JPG))
    assert steps[-1] == (len(JPG), len(JPG)) and steps == sorted(steps)
    programme = api.publish([(media.media_id, 15)], "replace", None, "2468")
    assert (programme.mode, programme.until) == ("replace", None)
    assert [(i.media_id, i.duration) for i in programme.items] == [(media.media_id, 15)]
    assert api.state("2468").programme == programme
    api.remove("2468")
    assert api.state("2468").programme is None


def test_the_same_file_twice_is_one_media(cms):
    api = client(cms)
    first, second = (api.upload(Source(name, JPG), "2468") for name in ("a.jpg", "b.jpg"))
    assert first.media_id == second.media_id


def test_a_name_cannot_break_the_upload(cms):
    media = client(cms).upload(Source('a"\r\nX: y.jpg', JPG), "2468")
    assert media.name == "a%22%0D%0AX: y.jpg"


def test_phone_link(cms):
    link = client(cms).link("2468")
    assert link.url.endswith("/onsite#link-token") and link.expires_at.tzinfo


def test_wrong_pin_then_locked_with_the_time_left(cms):
    api = client(cms)
    assert [failure(api.check_pin, "0000").code for _ in range(5)] == ["wrong_pin"] * 5
    locked = failure(api.check_pin, "2468")
    assert locked.code == "locked" and 590 < locked.retry_after <= 601


def test_a_pin_is_never_sent_twice_by_itself(cms):
    cms.failures["pin"] = ["drop_after"]
    assert failure(client(cms).check_pin, "0000").code == "offline"
    assert cms.pins == ["0000"]


@pytest.mark.parametrize("name", ["", "12", "123456789", "12a4", "١٢٣٤", "1234\r\nX: y"])
def test_what_is_not_a_pin_is_not_sent(cms, name):
    assert failure(client(cms).check_pin, name).code == "wrong_pin"
    assert cms.pins == []


@pytest.fixture
def no_way(monkeypatch):
    """The next connections that do not come about: lost packets, a weak Wi-Fi."""
    left, connect = [], http.client.HTTPConnection.connect

    def try_to_connect(connection):
        if left:
            raise left.pop()
        connect(connection)
    monkeypatch.setattr(http.client.HTTPConnection, "connect", try_to_connect)
    return left


@pytest.mark.parametrize("call", ["check_pin", "chat"])
def test_a_connection_that_did_not_come_about_is_tried_once_more(cms, no_way, call):
    api, waits = client(cms), []
    api.state()
    api.on_retry = lambda: waits.append(True)
    no_way.append(TimeoutError())
    api.check_pin("2468") if call == "check_pin" else api.chat(None, "Hello", (), "2468")
    assert cms.pins == ["2468"] and waits == [True]


def test_without_a_network_the_pin_does_not_wait_for_long(cms, no_way):
    api = client(cms)
    api.state()
    no_way += [TimeoutError()] * 5
    assert failure(api.check_pin, "2468").code == "offline"
    assert len(no_way) == 3 and cms.pins == []


@pytest.mark.parametrize("trouble", [["drop"], ["drop", "drop"], [503], ["drop_after"], [429]])
def test_an_upload_goes_on_after_a_lost_connection(cms, trouble):
    cms.failures["media"] = trouble
    media = client(cms).upload(Source("a.jpg", JPG), "2468")
    assert list(cms.media) == [media.media_id]


def test_a_connection_that_does_not_come_back(cms):
    cms.failures["media"] = ["drop"] * 9
    assert failure(client(cms).upload, Source("a.jpg", JPG), "2468").code == "offline"
    assert cms.paths().count("/displays/7/onsite/media") == 4


def test_no_server_at_all():
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]
    config = PlayerConfig("Chromium", "s", f"http://127.0.0.1:{port}", "k", "h")
    assert failure(CmsClient(config, retry_delays=(0,)).state).code == "offline"


@pytest.mark.parametrize("size, data, code", [(None, b"MZ program", "bad_type"), (None, JPG * 1200, "too_large")])
def test_files_the_cms_refuses(cms, size, data, code):
    assert failure(client(cms).upload, Source("a.jpg", data, size), "2468").code == code


def test_a_refusal_of_the_web_server_before_the_end_of_the_upload(cms):
    cms.failures["media"] = [413]
    assert failure(client(cms).upload, Source("a.jpg", JPG * 800), "2468").code == "too_large"


def test_a_file_that_ends_too_soon_is_not_an_upload(cms):
    assert failure(client(cms).upload, Source("a.jpg", JPG, len(JPG) + 10), "2468").code == "unreadable"
    assert cms.media == {}


def test_cancel_before_and_during_an_upload(cms):
    stop = Cancel()
    stop.set()
    assert failure(client(cms).upload, Source("a.jpg", JPG), "2468", cancel=stop).code == "cancelled"
    assert cms.paths("POST") == []

    cms.delay, stop, started = 5, Cancel(), time.monotonic()
    threading.Timer(0.3, stop.set).start()
    assert failure(client(cms).upload, Source("a.jpg", JPG), "2468", cancel=stop).code == "cancelled"
    assert time.monotonic() - started < 3


def test_a_token_that_expired_is_renewed_once(cms):
    api = client(cms)
    api.state()
    cms.tokens.clear()
    assert api.state().enabled
    assert cms.paths().count("/auth") == 2


def test_wrong_key_and_display_not_approved(cms):
    assert failure(client(cms, cms_key="other").state).code == "denied"
    cms.registered = False
    assert failure(client(cms).state).code == "not_approved"


@pytest.mark.parametrize("switch", ["has_api", "has_onsite"])
def test_a_cms_without_these_functions(cms, switch):
    setattr(cms, switch, False)
    assert failure(client(cms).state).code == "unsupported"


def test_values_the_cms_does_not_accept(cms):
    assert failure(client(cms).publish, [(999, 10)], "replace", None, "2468").code == "invalid"


def test_an_answer_that_is_not_json(cms):
    cms.failures["onsite"] = [200]
    assert failure(client(cms).state).code == "bad_answer"


def test_only_a_move_to_https_on_the_same_server_is_followed():
    api = CmsClient(PlayerConfig("Chromium", "s", "http://cms.test/x", "k", "h"))
    health = "/x/player/api/v2/health"
    assert api.moved_to("https://cms.test" + health) == "https://cms.test/x"
    for other in ("https://other.test" + health, "http://cms.test:81" + health, "https://cms.test/login",
                  "https://user@cms.test" + health, "/login", ""):
        assert api.moved_to(other) is None


def test_no_secret_in_the_errors(cms):
    error = failure(client(cms, cms_key="other-secret").state)
    assert "other-secret" not in f"{error!r} {error}"


# -- undo ---------------------------------------------------------------------


def test_undo_puts_back_what_was_there_before(cms):
    api = client(cms)
    first, second = (api.upload(Source(name, JPG + name.encode()), "2468") for name in ("a.jpg", "b.jpg"))
    assert api.state("2468").undo is False
    one = api.publish([(first.media_id, 10)], "add", None, "2468")
    api.publish([(second.media_id, 10)], "replace", None, "2468")
    assert api.state("2468").undo is True
    assert api.undo("2468") == one == api.returned
    assert api.state("2468").undo is False


def test_undo_when_there_was_nothing_before(cms):
    api = client(cms)
    media = api.upload(Source("a.jpg", JPG), "2468")
    api.publish([(media.media_id, 10)], "replace", None, "2468")
    assert api.undo("2468") is None and api.returned is None and cms.programme is None


def test_undo_can_be_repeated_when_its_answer_was_lost(cms):
    api = client(cms)
    media = api.upload(Source("a.jpg", JPG), "2468")
    api.publish([(media.media_id, 10)], "replace", None, "2468")
    cms.failures["undo"] = ["drop_after"]
    assert api.undo("2468") is None
    assert cms.paths("POST").count("/displays/7/onsite/undo") == 2


def test_undo_when_a_file_is_gone(cms):
    api = client(cms)
    first, second = (api.upload(Source(name, JPG + name.encode()), "2468") for name in ("a.jpg", "b.jpg"))
    api.publish([(first.media_id, 10)], "replace", None, "2468")
    api.publish([(second.media_id, 10)], "replace", None, "2468")
    del cms.media[first.media_id]
    assert failure(api.undo, "2468").code == "cannot_undo"


@pytest.mark.parametrize("status, name, code", [
    (413, "library_full", "library_full"), (403, "forbidden", "denied"), (503, "busy", "busy"),
    (409, "no_pin", "no_pin"), (418, "new_word", "invalid"),
])
def test_the_name_of_an_error_counts_more_than_its_status(cms, status, name, code):
    api = client(cms)
    cms.failures["media"] = [(status, name)] * 4
    assert failure(api.upload, Source("a.jpg", JPG), "2468").code == code
