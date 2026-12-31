from xiboplayer_kiosk.services import notify


def test_a_message_goes_away_by_itself(monkeypatch):
    """While it is there it has the keyboard, and nobody can go on without a mouse."""
    calls = []
    monkeypatch.setattr(notify.subprocess, "run", lambda command, **_options: calls.append(command))
    notify.send("CMS configured: https://cms.example.com")
    (command,) = calls
    assert 0 < int(command[command.index("-t") + 1]) <= 10_000
    assert command[-1] == "CMS configured: https://cms.example.com"
