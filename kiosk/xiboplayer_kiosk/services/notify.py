"""Desktop notifications — thin wrapper around notify-send."""

import subprocess


_SHOWN_FOR = 5000  # ms; it has to end by itself, because it has the keyboard while it is there


def send(msg: str, urgency: str = "normal", replace_id: int = 1) -> None:
    try:
        subprocess.run(
            ["notify-send", "-r", str(replace_id), "-u", urgency, "-t", str(_SHOWN_FOR), "Xibo", msg],
            check=False, capture_output=True, timeout=5,
        )
    except Exception:  # noqa: BLE001
        pass
