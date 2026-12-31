"""What always holds, each one broken on purpose."""

import os
from dataclasses import replace

import pytest

from xiboplayer_kiosk.assistant import checks, stick
from xiboplayer_kiosk.assistant.cms_client import CmsClient, CmsError, Programme
from xiboplayer_kiosk.assistant.contract import ContractViolation, ensures, requires
from xiboplayer_kiosk.assistant.flow import Sending, Session
from xiboplayer_kiosk.assistant.player_config import PlayerConfig
from xiboplayer_kiosk.tests import media_samples as samples
from xiboplayer_kiosk.tests.fake_cms import FakeCms


@pytest.fixture
def cms():
    with FakeCms() as server:
        yield server


@pytest.fixture
def client(cms):
    return CmsClient(PlayerConfig("Chromium", "xiboplayer-chromium.service", cms.url, "server-key", "pwa-1"),
                     retry_delays=())


@pytest.fixture
def session(client):
    session = Session(client)
    session.open()
    session.unlock("2468")
    return session


@pytest.fixture
def files(tmp_path):
    for number in range(1, 4):
        (tmp_path / f"{number}.png").write_bytes(samples.png(100 + number, 50))
    return stick.scan(tmp_path, ("png",), 5_000_000, (1920, 1080)).files


@pytest.mark.parametrize("condition", [requires, ensures])
def test_a_condition_stops_the_step_and_is_in_the_log(condition, capsys):
    condition(True, "all is well")
    with pytest.raises(ContractViolation):
        condition(False, "water is wet")
    assert "water is wet" in capsys.readouterr().err


# -- nothing is sent without a PIN --------------------------------------------


@pytest.mark.parametrize(("method", "path"), [
    ("POST", "/pin"), ("POST", "/media"), ("PUT", ""), ("DELETE", ""), ("POST", "/link"), ("POST", "/chat")])
def test_a_call_that_forgets_the_pin_does_not_leave(cms, client, method, path):
    client.state()
    cms.calls.clear()
    with pytest.raises(ContractViolation):
        client._call(method, path)
    assert cms.calls == []


# -- only files that were chosen on this stick --------------------------------


def test_a_file_that_was_not_on_the_list_is_not_sent(cms, session, files):
    foreign = replace(files[0], parts=("other.png",))
    for chosen in ([foreign], [files[0], foreign]):
        with pytest.raises(ContractViolation):
            Sending(session, chosen, files).run("replace", 10, None)
    assert not cms.media and cms.programme is None


def test_files_of_two_sticks_are_not_mixed(cms, session, files, tmp_path):
    other = replace(files[1], root=tmp_path / "other")
    with pytest.raises(ContractViolation):
        Sending(session, [files[0], other], [*files, other]).run("replace", 10, None)
    assert not cms.media


# -- the stick is only read ----------------------------------------------------


def test_a_file_that_could_be_written_is_not_used(files, monkeypatch):
    before = {file.name: (file.root / file.name).read_bytes() for file in files}
    monkeypatch.setattr(stick, "_FILE", stick._FILE | os.O_RDWR)
    with pytest.raises(ContractViolation):
        files[0].open()
    assert before == {file.name: (file.root / file.name).read_bytes() for file in files}


# -- what is shown is what the CMS returned -------------------------------------


def test_a_programme_made_here_is_never_shown(cms, session, monkeypatch):
    invented = Programme("replace", None, ())
    monkeypatch.setattr(session.client, "publish", lambda *_a, **_o: invented)
    with pytest.raises(ContractViolation):
        session.publish([(1, 10)], "replace", None)
    assert session.state.programme is None


def test_the_state_cannot_be_changed_from_outside(session):
    with pytest.raises(AttributeError):
        session.state = replace(session.state, programme=Programme("replace", None, ()))


def test_what_the_cms_kept_is_shown_and_not_what_was_asked(cms, session, files, monkeypatch):
    do_put = cms.do_put

    def shortened(headers, body):
        answer = do_put(headers, body)
        cms.programme["items"] = cms.programme["items"][:1]
        return answer[0], cms.view(), {}
    monkeypatch.setattr(cms, "do_put", shortened)
    result = Sending(session, files, files).run("replace", 10, None)
    assert len(result.programme.items) == 1 and session.state.programme is result.programme


# -- closing leaves the player as it was ----------------------------------------


def test_after_closing_nothing_is_changed(cms, session, files):
    Sending(session, files, files).run("replace", 10, None)
    before, count = cms.programme, len(cms.calls)
    session.close()
    for call in (session.remove, session.link, lambda: session.publish([(100, 10)], "replace", None),
                 lambda: session.unlock("2468"), lambda: Sending(session, files, files).run("replace", 10, None)):
        with pytest.raises(ContractViolation):
            call()
    assert cms.programme == before and len(cms.calls) == count and not session.unlocked


def test_closing_while_files_are_sent_changes_nothing(cms, session, files):
    sending = Sending(session, files, files, progress=lambda step: step.number == 2 and session.close())
    with pytest.raises((ContractViolation, CmsError)):
        sending.run("replace", 10, None)
    assert cms.programme is None


@pytest.mark.parametrize("command", [
    ["systemctl", "--user", "stop", "xiboplayer-chromium.service"],
    ["systemctl", "--user", "restart", "xiboplayer-chromium.service"], ["pkill", "chromium"], []])
def test_the_player_is_only_looked_at(command):
    with pytest.raises(ContractViolation):
        checks._run(command)
