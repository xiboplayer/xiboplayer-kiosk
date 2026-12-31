"""Tests for the steps of the assistant, against a small fake CMS."""

import shutil
from datetime import datetime, timedelta

import pytest

from xiboplayer_kiosk.assistant.cms_client import Cancel, CmsClient, CmsError
from xiboplayer_kiosk.assistant.flow import Result, Sending, Session, last_days
from xiboplayer_kiosk.assistant.player_config import PlayerConfig
from xiboplayer_kiosk.assistant.stick import scan
from xiboplayer_kiosk.tests import media_samples as samples
from xiboplayer_kiosk.tests.fake_cms import FakeCms

PIN = "2468"


@pytest.fixture
def cms():
    with FakeCms() as server:
        yield server


@pytest.fixture
def session(cms):
    config = PlayerConfig("Chromium", "xiboplayer-chromium.service", cms.url, "server-key", "pwa-1")
    return Session(CmsClient(config, retry_delays=(0, 0)))


@pytest.fixture
def stick(tmp_path):
    root = tmp_path / "STICK"
    root.mkdir()
    for number in range(1, 4):
        (root / f"{number}.png").write_bytes(samples.png(100 + number, 50))
    (root / "film.mp4").write_bytes(samples.mp4(1920, 1080))
    return root


def files_of(root):
    return scan(root, ("jpg", "png", "mp4"), 5_000_000, (1920, 1080)).files


def failure(call, *args, **kwargs):
    with pytest.raises(CmsError) as error:
        call(*args, **kwargs)
    return error.value


def names(cms):
    return [cms.media[item["mediaId"]]["name"] for item in (cms.programme or {"items": []})["items"]]


def send(session, root, mode="replace", seconds=10, until=None, **options):
    return Sending(session, files_of(root), files_of(root), settle=0, **options).run(mode, seconds, until)


# -- PIN and lock -------------------------------------------------------------


def test_nothing_is_sent_before_the_pin(cms, session, stick):
    session.open()
    assert failure(send, session, stick).code == "wrong_pin"
    assert failure(session.remove).code == "wrong_pin"
    assert not cms.media and cms.pins == []


def test_the_right_pin_tells_what_the_screen_can_show(cms, session):
    assert session.open().extensions == ()
    session.unlock(PIN)
    assert "png" in session.state.extensions and session.state.max_bytes == 5_000_000
    assert session.open() == session.state, "looking again tells no less"


def test_the_pin_is_not_kept_when_the_state_stays_away(cms, session):
    session.open()
    cms.limits = {}
    assert failure(session.unlock, PIN).code == "bad_answer"
    assert not session.unlocked


def test_undo_without_the_pin_says_so(cms, ready, stick):
    result = send(ready, stick)
    ready.lock()
    assert failure(ready.undo, result).code == "wrong_pin"
    assert cms.programme


def test_a_wrong_pin_is_not_remembered(cms, session):
    session.open()
    assert failure(session.unlock, "1111").code == "wrong_pin"
    assert not session.unlocked
    session.unlock(PIN)
    assert session.unlocked and PIN not in repr(session) and PIN not in str(vars(session).get("state"))
    session.lock()
    assert not session.unlocked


def test_the_sixth_try_is_refused_even_with_the_right_pin(cms, session):
    session.open()
    for _ in range(5):
        assert failure(session.unlock, "1111").code == "wrong_pin"
    locked = failure(session.unlock, PIN)
    assert locked.code == "locked" and 0 < locked.retry_after <= 601
    assert not session.unlocked


def test_a_pin_changed_in_the_cms_meanwhile_closes_the_session(cms, session, stick):
    session.open()
    session.unlock(PIN)
    cms.pin = "9999"
    sending = Sending(session, files_of(stick), files_of(stick), settle=0)
    assert failure(sending.run, "replace", 10, None).code == "wrong_pin"
    assert not session.unlocked
    session.unlock("9999")
    sending.run("replace", 10, None)
    assert names(cms) == ["1.png", "2.png", "3.png", "film.mp4"]


# -- replace, add, until ------------------------------------------------------


@pytest.fixture
def ready(session):
    session.open()
    session.unlock(PIN)
    return session


def test_replace(cms, ready, stick):
    result = send(ready, stick, seconds=15)
    assert cms.programme["mode"] == "replace" and cms.programme["until"] is None
    # A picture stays as long as chosen, a video as long as it lasts.
    assert [i["duration"] for i in cms.programme["items"]] == [15, 15, 15, 21]
    assert result.refused == () and len(result.programme.items) == 4
    assert ready.state.programme == result.programme


def test_replace_leaves_nothing_of_what_was_added_before(cms, ready, stick, tmp_path):
    send(ready, stick)
    other = tmp_path / "OTHER"
    other.mkdir()
    (other / "new.png").write_bytes(samples.png(300, 300))
    send(ready, other)
    assert names(cms) == ["new.png"]


@pytest.mark.parametrize("before, after", [(None, "add"), ("add", "add"), ("replace", "replace")])
def test_add_goes_after_what_was_added_before(cms, ready, stick, tmp_path, before, after):
    other = tmp_path / "OTHER"
    other.mkdir()
    (other / "new.png").write_bytes(samples.png(300, 300))
    if before:
        send(ready, stick, before, seconds=7)
    send(ready, other, "add", seconds=20)
    assert names(cms) == (["1.png", "2.png", "3.png", "film.mp4"] if before else []) + ["new.png"]
    assert cms.programme["mode"] == after
    assert cms.programme["items"][-1]["duration"] == 20
    if before:
        assert cms.programme["items"][0]["duration"] == 7


def test_add_sees_what_someone_else_added_meanwhile(cms, ready, stick):
    ready.open()
    cms.media[50] = {"mediaId": 50, "name": "phone.png", "type": "image", "duration": 10, "size": 1, "md5": "x"}
    cms.programme = {"mode": "add", "until": None, "updatedAt": "", "items": [{"mediaId": 50, "duration": 10}]}
    send(ready, stick, "add")
    assert names(cms)[0] == "phone.png" and len(names(cms)) == 5


def test_the_same_picture_twice_is_shown_once(cms, ready, stick):
    shutil.copy(stick / "1.png", stick / "copy.png")
    send(ready, stick)
    assert len(names(cms)) == 4
    send(ready, stick, "add", seconds=30)
    assert len(names(cms)) == 4 and cms.programme["items"][0]["duration"] == 30


def many(folder, count):
    folder.mkdir()
    for number in range(count):
        (folder / f"{number:02}.png").write_bytes(samples.png(10 + number, 10))
    return folder


def test_more_files_than_a_programme_can_have_are_not_sent(cms, ready, tmp_path):
    assert failure(send, ready, many(tmp_path / "MANY", 51)).code == "too_many"
    assert not cms.media and cms.programme is None
    send(ready, many(tmp_path / "FULL", 50))
    assert len(names(cms)) == 50


def test_what_is_added_has_to_fit(cms, ready, stick, tmp_path):
    send(ready, many(tmp_path / "MANY", 47))
    assert failure(send, ready, stick, "add").code == "too_many"
    assert len(names(cms)) == 47
    (stick / "film.mp4").unlink()
    send(ready, stick, "add")
    assert len(names(cms)) == 50


def test_until(cms, ready, stick):
    until = datetime(2099, 1, 2, 23, 59, 59).astimezone()
    result = send(ready, stick, until=until)
    assert result.programme.until == until and datetime.fromisoformat(cms.programme["until"]) == until


def test_the_days_offered():
    now = datetime(2026, 12, 30, 18, 0).astimezone()
    days = last_days(now)
    assert days[0] is None
    assert [d.replace(tzinfo=None) for d in days[1:3]] == [
        datetime(2026, 12, 30, 23, 59, 59), datetime(2026, 12, 31, 23, 59, 59)]
    assert len(days) == 15
    later = datetime(2027, 3, 1, 12, 0).astimezone()
    assert last_days(now, later)[-1] == later
    assert last_days(now, days[2]) == days
    assert last_days(now, now - timedelta(days=1)) == days


# -- undo and remove ----------------------------------------------------------


def test_undo_takes_away_what_was_added(cms, ready, stick):
    result = send(ready, stick)
    ready.undo(result)
    assert cms.programme is None and ready.state.programme is None
    assert cms.media, "the files stay in the CMS"


def test_undo_brings_back_what_was_added_before(cms, ready, stick, tmp_path):
    until = datetime(2099, 1, 2, 23, 59, 59).astimezone()
    send(ready, stick, "add", seconds=7, until=until)
    before = dict(cms.programme)
    other = tmp_path / "OTHER"
    other.mkdir()
    (other / "new.png").write_bytes(samples.png(300, 300))
    result = send(ready, other, "replace")
    assert names(cms) == ["new.png"]
    ready.undo(result)
    assert {k: cms.programme[k] for k in ("mode", "items")} == {k: before[k] for k in ("mode", "items")}
    assert datetime.fromisoformat(cms.programme["until"]) == until


def test_undo_does_not_bring_back_what_had_ended(cms, ready, stick):
    send(ready, stick, until=datetime(2020, 1, 1).astimezone())
    result = send(ready, stick)
    ready.undo(result)
    assert cms.programme is None


def test_undo_does_not_touch_what_somebody_else_changed(cms, ready, stick):
    result = send(ready, stick)
    cms.change({**cms.programme, "mode": "add"})
    assert failure(ready.undo, result).code == "cannot_undo"
    assert cms.programme["mode"] == "add" and ready.state.programme.mode == "add"
    assert not [path for path in cms.paths("POST") if path.endswith("/undo")]


def test_undo_again_after_it_was_done(cms, ready, stick):
    result = send(ready, stick)
    cms.failures["undo"] = ["drop_after", "drop", "drop"]
    assert failure(ready.undo, result).code == "offline"
    ready.undo(result)
    assert cms.programme is None and ready.state.programme is None


def test_undo_when_a_file_is_gone(cms, ready, stick):
    send(ready, stick)
    before = ready.state.programme
    ready.remove()
    cms.media.clear()
    assert failure(ready.undo, Result(None, before, ())).code == "cannot_undo"


def test_undo_of_a_removal(cms, ready, stick):
    send(ready, stick)
    before = ready.state.programme
    ready.remove()
    ready.undo(Result(None, before, ()))
    assert ready.state.programme == before


def test_a_full_library_stops_everything(cms, ready, stick):
    cms.failures["media"] = [None, (413, "library_full")]
    assert failure(send, ready, stick).code == "library_full"
    assert cms.programme is None and len(cms.media) == 1


def test_remove(cms, ready, stick):
    send(ready, stick)
    ready.remove()
    assert cms.programme is None and ready.state.programme is None


# -- files the CMS refuses, lost connections, cancel --------------------------


def test_the_files_that_the_cms_refuses_are_left_out(cms, ready, stick):
    cms.limits["extensions"] = ["png"]
    result = send(ready, stick)
    assert names(cms) == ["1.png", "2.png", "3.png"]
    assert [(file.name, code) for file, code in result.refused] == [("film.mp4", "bad_type")]


def test_nothing_changes_when_every_file_is_refused(cms, ready, stick):
    send(ready, stick)
    before = cms.programme
    cms.limits["maxBytes"] = 10
    cms.media.clear()
    sending = Sending(ready, files_of(stick), files_of(stick), settle=0)
    assert failure(sending.run, "replace", 10, None).code == "nothing_left"
    assert len(sending.refused) == 4 and cms.programme == before


def test_a_short_loss_of_the_connection_is_not_noticed(cms, ready, stick):
    cms.failures["media"] = [None, "drop", None, "drop_after"]
    cms.failures["onsite"] = [None, "drop"]
    seen = []
    send(ready, stick, progress=lambda p: seen.append(p.waiting))
    assert names(cms) == ["1.png", "2.png", "3.png", "film.mp4"]
    assert True in seen and False in seen[seen.index(True):]


def test_after_a_long_loss_try_again_sends_only_what_is_missing(cms, ready, stick):
    cms.failures["media"] = [None, None, "drop", "drop", "drop"]
    sending = Sending(ready, files_of(stick), files_of(stick), settle=0)
    assert failure(sending.run, "replace", 10, None).code == "offline"
    assert cms.programme is None and ready.unlocked
    cms.calls.clear()
    sending.run("replace", 10, None)
    assert cms.paths("POST").count("/displays/7/onsite/media") == 2
    assert names(cms) == ["1.png", "2.png", "3.png", "film.mp4"]


def test_a_stick_pulled_out_changes_nothing(cms, ready, stick):
    files = files_of(stick)
    shutil.rmtree(stick)
    sending = Sending(ready, files, files, settle=0)
    assert failure(sending.run, "replace", 10, None).code == "stick_gone"
    assert cms.programme is None


def test_after_the_files_are_sent_the_stick_is_not_needed_to_try_again(cms, ready, stick):
    cms.limits["extensions"] = ["png"]
    cms.failures["onsite"] = [None, "drop", "drop", "drop"]
    sending = Sending(ready, files_of(stick), files_of(stick), settle=0)
    assert failure(sending.run, "replace", 10, None).code == "offline"
    shutil.rmtree(stick)
    result = sending.run("replace", 10, None)
    assert names(cms) == ["1.png", "2.png", "3.png"]
    assert [(file.name, code) for file, code in result.refused] == [("film.mp4", "bad_type")]


def test_choosing_other_files_does_not_send_the_same_ones_again(cms, ready, stick):
    files, sent = files_of(stick), {}
    Sending(ready, files[:2], files, sent=sent, settle=0).run("replace", 10, None)
    Sending(ready, files[1:3], files, sent=sent, settle=0).run("replace", 10, None)
    assert cms.paths("POST").count("/displays/7/onsite/media") == 3
    assert names(cms) == ["2.png", "3.png"]


def test_one_file_that_cannot_be_read_is_left_out(cms, ready, stick):
    files = files_of(stick)
    (stick / "2.png").unlink()
    result = Sending(ready, files, files, settle=0).run("replace", 10, None)
    assert [(file.name, code) for file, code in result.refused] == [("2.png", "unreadable")]
    assert names(cms) == ["1.png", "3.png", "film.mp4"]


def test_cancel_leaves_the_screen_as_it_was(cms, ready, stick):
    cancel = Cancel()

    def progress(step):
        if step.number == 3:
            cancel.set()

    sending = Sending(ready, files_of(stick), files_of(stick), settle=0, progress=progress, cancel=cancel)
    assert failure(sending.run, "replace", 10, None).code == "cancelled"
    assert cms.programme is None and len(cms.media) <= 3


def test_each_attempt_tells_its_own_page(cms, ready, stick):
    # The window shows a new page when it tries again, with the same files.
    first, second = [], []
    sending = Sending(ready, files_of(stick), files_of(stick), settle=0)
    sending.progress = first.append
    sending.send_files()
    sending.progress = second.append
    sending.run("replace", 10, None)
    assert first[-1].files_sent and second[-1].files_sent


def test_progress(ready, stick):
    steps = []
    send(ready, stick, progress=steps.append)
    assert [s.fraction for s in steps] == sorted(s.fraction for s in steps)
    assert steps[-1].fraction == 1 and steps[-1].files_sent
    assert {s.number for s in steps} == {1, 2, 3, 4} and all(s.count == 4 for s in steps)
