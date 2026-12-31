"""Saying what is wanted instead of choosing it."""

import pytest

from xiboplayer_kiosk.assistant import stick
from xiboplayer_kiosk.assistant.chat import Chat
from xiboplayer_kiosk.assistant.cms_client import Cancel, CmsClient, CmsError
from xiboplayer_kiosk.assistant.contract import ContractViolation
from xiboplayer_kiosk.assistant.flow import Sending, Session
from xiboplayer_kiosk.assistant.player_config import PlayerConfig
from xiboplayer_kiosk.tests import media_samples as samples
from xiboplayer_kiosk.tests.fake_cms import FakeCms


@pytest.fixture
def cms():
    with FakeCms() as server:
        yield server


def client_of(cms, delays=()):
    return CmsClient(PlayerConfig("Chromium", "xiboplayer-chromium.service", cms.url, "server-key", "pwa-1"),
                     retry_delays=delays)


@pytest.fixture
def chat(cms):
    session = Session(client_of(cms))
    session.open()
    session.unlock("2468")
    return Chat(session)


@pytest.fixture
def files(tmp_path):
    for number in range(1, 4):
        (tmp_path / f"{number}.png").write_bytes(samples.png(100 + number, 50))
    return stick.scan(tmp_path, ("png",), 5_000_000, (1920, 1080)).files


def ids(cms):
    return [item["mediaId"] for item in cms.programme["items"]] if cms.programme else None


def test_files_and_words_become_a_programme(cms, chat, files):
    reply = chat.say("Only these, until Sunday", Sending(chat.session, files[:2], files))
    assert cms.talks == [{"conversation": None, "message": "Only these, until Sunday", "files": [100, 101]}]
    assert reply.action == "show" and reply.undo and "2 files" in reply.text
    assert reply.programme.until.year == 2027 and len(reply.programme.items) == 2
    assert chat.session.state.programme is reply.programme


def test_it_answers_in_the_language_of_the_window(cms, chat, monkeypatch):
    chat.say("hello")
    monkeypatch.setattr("xiboplayer_kiosk.i18n.tag", lambda: "ca")
    chat.greet(client_of(cms))
    assert cms.languages == ["en", "ca"]


def test_only_new_files_go_with_the_next_message(cms, chat, files):
    chat.say("only these", Sending(chat.session, files[:2], files))
    chat.say("5 seconds each")
    assert cms.talks[1] == {"conversation": "talk-1", "message": "5 seconds each", "files": []}
    assert [item.duration for item in chat.session.state.programme.items] == [5, 5]


def test_after_an_error_the_files_go_with_the_next_message(cms, chat, files):
    cms.failures["chat"] = [500]
    sending = Sending(chat.session, files[:2], files)
    with pytest.raises(CmsError):
        chat.say("only these", sending)
    assert cms.programme is None
    chat.say("only these")
    assert cms.talks[-1]["files"] == [100, 101] and ids(cms) == [100, 101]
    assert cms.paths("POST").count("/displays/7/onsite/media") == 2  # sent once each


def test_a_message_is_not_repeated_by_itself(cms, files):
    session = Session(client_of(cms, delays=(0, 0)))
    session.open()
    session.unlock("2468")
    cms.failures["chat"] = ["drop_after"]
    with pytest.raises(CmsError) as error:
        Chat(session).say("remove it")
    assert error.value.code == "offline" and len(cms.talks) == 1


def test_a_question_changes_nothing(cms, chat, files):
    chat.say("only these", Sending(chat.session, files, files))
    before = ids(cms)
    reply = chat.say("hmm")
    assert reply.action == "ask" and not reply.undo and ids(cms) == before
    assert [s.label for s in reply.suggestions] == ["Remove it", "5 seconds each"]
    chat.say(reply.suggestions[0].message)
    assert cms.programme is None and chat.session.state.programme is None


def test_the_last_change_can_be_undone_without_the_chat(cms, chat, files):
    chat.say("only these", Sending(chat.session, files[:1], files))
    chat.say("these", Sending(chat.session, files[1:], files))
    chat.say("hmm")
    cms.chat_works = False
    chat.undo()
    assert ids(cms) == [100] and chat.change is None


def test_undo_after_another_change_asks_the_cms(cms, chat, files):
    chat.say("only these", Sending(chat.session, files[:1], files))
    Sending(chat.session, files[1:], files).run("replace", 10, None)
    chat.undo("Undo")
    assert cms.talks[-1]["message"] == "Undo"


def test_undo_when_nothing_was_changed_here_asks_the_cms(cms, chat, files):
    reply = chat.undo("Undo")
    assert cms.talks[-1]["message"] == "Undo" and reply.action == "undo"


@pytest.mark.parametrize("switch", ["has_chat", "chat_works"])
def test_a_cms_without_the_chat(cms, chat, files, switch):
    setattr(cms, switch, False)
    sending = Sending(chat.session, files, files)
    with pytest.raises(CmsError) as error:
        chat.say("only these", sending)
    assert error.value.code in ("unsupported", "assistant_unavailable") and not chat.available
    # The buttons go on, and nothing is sent twice.
    sending.run("replace", 10, None)
    assert ids(cms) == [100, 101, 102] and cms.paths("POST").count("/displays/7/onsite/media") == 3


@pytest.mark.parametrize(("switch", "there"), [("has_chat", False), ("chat_works", False), ("has_api", True)])
def test_the_greeting_tells_whether_it_is_there(cms, chat, switch, there):
    setattr(cms, switch, there)
    chat.greet(client_of(cms))
    assert chat.available is there
    assert cms.talks == [{"conversation": None, "message": "", "files": []}]


def test_a_greeting_that_fails_says_nothing_about_the_chat(cms, chat):
    cms.failures["chat"] = [500, "drop"]
    for _ in range(2):
        chat.greet(client_of(cms))
        assert chat.available


def test_the_pin_has_changed(cms, chat, files):
    cms.pin = "1357"
    with pytest.raises(CmsError) as error:
        chat.say("remove it")
    assert error.value.code == "wrong_pin" and not chat.session.unlocked and not cms.talks


def test_a_long_message_and_a_wrong_answer(cms, chat, monkeypatch):
    chat.say("a" * 3000)
    assert len(cms.talks[-1]["message"]) == 1000
    good = {"conversation": "c", "reply": "Yes", "action": "status", "programme": None, "undo": False,
            "suggestions": [{"label": str(n), "message": "x"} for n in range(50)]}
    monkeypatch.setattr(cms, "do_chat", lambda *_: (200, good, {}))
    assert len(chat.say("a").suggestions) == 6
    for wrong in ({"programme": 3}, {"suggestions": [1]}, {"reply": None}):
        monkeypatch.setattr(cms, "do_chat", lambda *_, wrong=wrong: (200, {**good, **wrong}, {}))
        with pytest.raises(CmsError) as error:
            chat.say("a")
        assert error.value.code == "bad_answer"
    without = {key: value for key, value in good.items() if key != "programme"}
    monkeypatch.setattr(cms, "do_chat", lambda *_: (200, without, {}))
    with pytest.raises(CmsError):
        chat.say("a")


def test_an_empty_message_is_not_sent(cms, chat):
    with pytest.raises(ContractViolation):
        chat.say("  ")
    assert not cms.talks


def test_stopping_and_closing(cms, chat, files):
    cancel = Cancel()
    cancel.set()
    with pytest.raises(CmsError) as error:
        chat.say("remove it", cancel=cancel)
    assert error.value.code == "cancelled"
    chat.session.close()
    with pytest.raises(ContractViolation):
        chat.say("remove it")
    assert not cms.talks
