"""Tests for reading the configuration of the player, read-only."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from xiboplayer_kiosk.assistant import player_config
from xiboplayer_kiosk.tests.test_assistant_webstorage import batch, log, storage_key, text


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


def choose(config_dir, player, service):
    write(config_dir / "setup-result.json", {"player": player, "service": service})


def store_key(directory, key, port):
    directory.mkdir(parents=True)
    value = text(json.dumps({"hardwareKey": key}))
    (directory / "000003.log").write_bytes(
        log(batch(1, (storage_key("xibo_global", f"http://localhost:{port}"), value))))


@pytest.fixture
def places(tmp_path):
    (tmp_path / "config").mkdir()
    return tmp_path / "config", tmp_path / "data"


def test_chromium_is_the_default_player(places):
    config, data = places
    write(config / "chromium" / "config.json", {
        "cmsUrl": "https://cms.test/", "cmsKey": "server-key", "displayName": "Stand 14", "serverPort": 1})
    store_key(data / "xiboplayer" / "chromium" / "Default" / "Local Storage" / "leveldb", "pwa-123456", 1)
    found = player_config.load(config, data)
    assert (found.player, found.service) == ("Chromium", "xiboplayer-chromium.service")
    assert found.cms_url == "https://cms.test"
    assert (found.cms_key, found.hardware_key, found.display_name) == ("server-key", "pwa-123456", "Stand 14")
    assert found.api_path == "/player/api/v2"


def test_electron_with_another_api_path(places):
    config, data = places
    choose(config, "Electron", "xiboplayer-electron.service")
    write(config / "electron" / "config.json", {
        "cmsUrl": "https://cms.test", "cmsKey": "k", "playerApiBase": "/custom/v2/", "serverPort": 1})
    store_key(data / "xiboplayer" / "electron" / "Local Storage" / "leveldb", "pwa-abc", 1)
    found = player_config.load(config, data)
    assert (found.service, found.hardware_key, found.api_path) == (
        "xiboplayer-electron.service", "pwa-abc", "/custom/v2")


@pytest.mark.parametrize("name", ["display_id", "displayId"])
def test_arexibo(places, name):
    config, data = places
    choose(config, "Arexibo", "arexibo.service")
    write(data / "xibo" / "cms.json", {"address": "https://cms.test/", "key": "k", name: "xibo-1"})
    assert player_config.load(config, data).hardware_key == "xibo-1"


def test_the_key_of_the_configuration_file_counts_first(places):
    config, data = places
    write(config / "chromium" / "config.json", {
        "cmsUrl": "https://cms.test", "cmsKey": "k", "hardwareKey": "fixed-key", "serverPort": 1})
    assert player_config.load(config, data).hardware_key == "fixed-key"


def test_the_key_of_a_player_that_tells_it(places):
    class Info(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"hardwareKey": "told-key"}')

        def log_message(self, *args):
            pass

    server = HTTPServer(("localhost", 0), Info)
    threading.Thread(target=server.handle_request, daemon=True).start()
    config, data = places
    write(config / "chromium" / "config.json", {
        "cmsUrl": "https://cms.test", "cmsKey": "k", "serverPort": server.server_port})
    assert player_config.load(config, data).hardware_key == "told-key"
    server.server_close()


@pytest.mark.parametrize("content", [None, "", "[1]", "{broken", '{"cmsUrl": "", "cmsKey": ""}',
                                     '{"cmsUrl": "https://cms.test"}'])
def test_without_a_cms(places, content):
    config, data = places
    if content is not None:
        (config / "chromium").mkdir()
        (config / "chromium" / "config.json").write_text(content)
    with pytest.raises(player_config.PlayerConfigError) as error:
        player_config.load(config, data)
    assert error.value.code == "no_cms"


def test_a_player_that_never_started_has_no_identity(places):
    config, data = places
    write(config / "chromium" / "config.json", {"cmsUrl": "https://cms.test", "cmsKey": "k", "serverPort": 1})
    with pytest.raises(player_config.PlayerConfigError) as error:
        player_config.load(config, data)
    assert error.value.code == "no_identity"


def test_nothing_is_written_and_no_secret_is_shown(places):
    config, data = places
    write(config / "chromium" / "config.json", {
        "cmsUrl": "https://cms.test", "cmsKey": "server-key", "hardwareKey": "hw-key", "serverPort": 1})
    before = {path: path.read_bytes() for path in config.rglob("*") if path.is_file()}
    shown = repr(player_config.load(config, data))
    assert {path: path.read_bytes() for path in config.rglob("*") if path.is_file()} == before
    assert "server-key" not in shown and "hw-key" not in shown
