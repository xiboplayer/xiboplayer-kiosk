"""Tests for services.cms — player config writers.

These are the functions previously implemented as zlib_write_chromium_config,
zlib_write_electron_config, zlib_write_arexibo_cms_json in xibo-zenity-lib.sh.
Each writer produces a JSON file at a player-specific path; tests verify the
file layout, URL normalisation (trailing slash), and merge-with-existing-json
behaviour.
"""

import json

import pytest

from xiboplayer_kiosk.services import cms


def test_chromium_writes_expected_keys(tmp_path):
    cms.write_chromium(tmp_path, "https://cms.test", "KEY", "Kiosk-1")
    data = json.loads((tmp_path / "chromium" / "config.json").read_text())
    assert data["cmsUrl"] == "https://cms.test/"
    assert data["cmsKey"] == "KEY"
    assert data["displayName"] == "Kiosk-1"


def test_chromium_adds_trailing_slash_if_missing(tmp_path):
    cms.write_chromium(tmp_path, "https://cms.test", "K", "D")
    data = json.loads((tmp_path / "chromium" / "config.json").read_text())
    assert data["cmsUrl"].endswith("/")


def test_chromium_preserves_trailing_slash(tmp_path):
    cms.write_chromium(tmp_path, "https://cms.test/", "K", "D")
    data = json.loads((tmp_path / "chromium" / "config.json").read_text())
    assert data["cmsUrl"] == "https://cms.test/"


def test_chromium_merges_with_existing_config(tmp_path):
    (tmp_path / "chromium").mkdir()
    (tmp_path / "chromium" / "config.json").write_text(
        json.dumps({"customSetting": "preserved", "cmsUrl": "old"}),
    )
    cms.write_chromium(tmp_path, "https://new/", "K", "D")
    data = json.loads((tmp_path / "chromium" / "config.json").read_text())
    assert data["customSetting"] == "preserved"  # merge preserved non-CMS keys
    assert data["cmsUrl"] == "https://new/"


def test_electron_writes_expected_keys(tmp_path):
    cms.write_electron(tmp_path, "https://cms.test/", "K", "D")
    data = json.loads((tmp_path / "electron" / "config.json").read_text())
    assert data["cmsUrl"] == "https://cms.test/"


def test_arexibo_generates_hwkey(tmp_path):
    cms.write_arexibo(tmp_path, "https://cms.test/", "K", "My-Kiosk")
    data = json.loads((tmp_path / "cms.json").read_text())
    assert data["address"] == "https://cms.test/"
    assert data["displayId"].startswith("xibo-")
    assert len(data["displayId"]) == len("xibo-") + 12  # 6 hex bytes = 12 chars
    assert data["displayName"] == "My-Kiosk"


def test_arexibo_uses_hwkey_as_displayname_when_empty(tmp_path):
    cms.write_arexibo(tmp_path, "https://cms.test/", "K", "")
    data = json.loads((tmp_path / "cms.json").read_text())
    assert data["displayName"] == data["displayId"]


def test_write_for_player_dispatches_chromium(tmp_path):
    cms.write_for_player("Chromium", tmp_path, tmp_path, "https://cms/", "K", "D")
    assert (tmp_path / "chromium" / "config.json").exists()
    assert not (tmp_path / "electron" / "config.json").exists()


def test_write_for_player_dispatches_electron(tmp_path):
    cms.write_for_player("Electron", tmp_path, tmp_path, "https://cms/", "K", "D")
    assert (tmp_path / "electron" / "config.json").exists()


def test_write_for_player_dispatches_arexibo(tmp_path):
    cms.write_for_player("Arexibo", tmp_path, tmp_path, "https://cms/", "K", "D")
    assert (tmp_path / "cms.json").exists()


def test_write_for_player_unknown_falls_back_to_chromium(tmp_path):
    cms.write_for_player("Unknown", tmp_path, tmp_path, "https://cms/", "K", "D")
    assert (tmp_path / "chromium" / "config.json").exists()


@pytest.mark.parametrize(
    ("player", "settings", "expected"),
    [
        ("Chromium", '{"relaxSslCerts": true}', False),
        ("Unknown", '{"relaxSslCerts": true}', False),
        ("Chromium", '{"relaxSslCerts": false}', True),
        ("Chromium", '{"relaxSslCerts": "true"}', True),
        ("Chromium", "{}", True),
        ("Chromium", "[]", True),
        ("Chromium", "not json", True),
        ("Chromium", None, True),
        ("Electron", '{"relaxSslCerts": true}', True),
        ("Arexibo", '{"relaxSslCerts": true}', True),
    ],
)
def test_checks_certificates(tmp_path, player, settings, expected):
    for folder in ("chromium", "electron"):
        (tmp_path / folder).mkdir()
        if settings is not None:
            (tmp_path / folder / "config.json").write_text(settings)
    assert cms.checks_certificates(player, tmp_path) is expected


@pytest.mark.parametrize("player", ["Electron", "Chromium", "Arexibo"])
def test_reads_back_what_was_saved(tmp_path, player):
    cms.write_for_player(player, tmp_path, tmp_path, "https://cms.test/", "KEY", "Stand 14")
    stored = cms.read_for_player(player, tmp_path, tmp_path)
    assert (stored.url, stored.key, stored.name) == ("https://cms.test/", "KEY", "Stand 14")
    assert "KEY" not in repr(stored)


@pytest.mark.parametrize("content", [None, "not json", "[]", '{"cmsUrl": 5, "cmsKey": null}'])
def test_nothing_stored_reads_as_empty(tmp_path, content):
    (tmp_path / "electron").mkdir()
    if content is not None:
        (tmp_path / "electron" / "config.json").write_text(content)
    assert cms.read_for_player("Electron", tmp_path, tmp_path) == cms.Settings()


STORED = cms.Settings("https://cms.test/", "KEY", "Stand 14")


@pytest.mark.parametrize("url", ["https://cms.test/", "https://cms.test", " https://CMS.test ", "cms.test"])
def test_an_empty_key_keeps_the_stored_one_of_the_same_address(url):
    assert cms.complete(url, "", "", STORED).key == "KEY"


def test_an_empty_name_keeps_the_stored_one():
    assert cms.complete("https://cms.test/", "NEW", " ", STORED).name == "Stand 14"


def test_a_typed_key_takes_the_place_of_the_stored_one():
    assert cms.complete("https://cms.test/", " NEW ", "", STORED).key == "NEW"


@pytest.mark.parametrize(
    ("url", "key", "stored"),
    [
        ("", "K", cms.Settings()),
        ("   ", "K", STORED),
        ("https://", "K", STORED),
        ("ftp://cms.test/", "K", STORED),
        ("https://cms test/", "K", STORED),
        ("https://cms.test:port/", "K", STORED),
        ("https://cms.test/", "", cms.Settings()),
        ("https://other.test/", "", STORED),  # the key of one server is not sent to another
        ("http://cms.test/", "", STORED),
    ],
)
def test_incomplete_settings_are_refused_with_a_text(url, key, stored):
    with pytest.raises(cms.SettingsError) as refused:
        cms.complete(url, key, "", stored)
    assert str(refused.value)
    assert "KEY" not in str(refused.value)


@pytest.mark.parametrize(
    ("typed", "saved"),
    [
        ("cms.test", "https://cms.test/"),
        ("cms.test:8443/xibo", "https://cms.test:8443/xibo/"),
        ("http://10.0.0.5", "http://10.0.0.5/"),
        ("https://cms.test/", "https://cms.test/"),
    ],
)
def test_the_address_is_completed(typed, saved):
    assert cms.complete(typed, "K", "", cms.Settings()).url == saved


@pytest.mark.parametrize("player", ["Electron", "Chromium"])
def test_a_damaged_file_does_not_stop_saving(tmp_path, player):
    path = tmp_path / player.lower() / "config.json"
    path.parent.mkdir()
    path.write_text("[]")
    cms.write_for_player(player, tmp_path, tmp_path, "https://cms.test/", "K", "D")
    assert json.loads(path.read_text())["cmsKey"] == "K"
