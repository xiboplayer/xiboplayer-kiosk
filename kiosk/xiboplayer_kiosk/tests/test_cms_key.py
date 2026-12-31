"""The question to the CMS whether it takes the key that was just saved."""

import socket

import pytest

from xiboplayer_kiosk.services import cms_key
from xiboplayer_kiosk.services.cms import Settings
from xiboplayer_kiosk.tests.fake_cms import FakeCms


@pytest.fixture
def server():
    with FakeCms() as fake:
        yield fake


def test_a_wrong_key_is_told_without_showing_it(server):
    text = cms_key.message(Settings(server.url + "/", "not-the-key"))
    assert "does not accept this key" in text and server.url in text
    assert "not-the-key" not in text


def test_nothing_to_tell_about_the_right_key(server):
    assert cms_key.message(Settings(server.url + "/", server.server_key)) == ""


def test_the_question_only_reads(server):
    cms_key.message(Settings(server.url + "/", server.server_key))
    assert server.calls == [("GET", "/health"), ("POST", "/auth")]


def test_another_cms_cannot_be_asked(server):
    server.has_api = False
    assert cms_key.message(Settings(server.url + "/", "any")) == ""


def test_a_cms_in_trouble_says_nothing_about_the_key(server):
    server.failures["auth"] = [500] * 9
    assert cms_key.message(Settings(server.url + "/", "any"), again_after=0) == ""


def test_an_address_where_nobody_answers():
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))  # bound, but nobody listens
        url = f"http://127.0.0.1:{taken.getsockname()[1]}/"
        text = cms_key.message(Settings(url, "secret-key"), again_after=0)
    assert "does not answer" in text and url in text
    assert "secret-key" not in text
