"""The service of the player in the session of the kiosk user."""

from __future__ import annotations

import subprocess


def _ask(*words: str) -> bool:
    try:
        answer = subprocess.run(["systemctl", "--user", *words], check=False, capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return answer.returncode == 0


def restart(service: str) -> bool:
    """Start the player again, so that it reads its settings. Whether systemd took the order."""
    _ask("reset-failed", service)  # a player that failed too often would stay down
    return _ask("restart", "--no-block", service)


def start(service: str) -> bool:
    """Start the player, unless it is running."""
    _ask("reset-failed", service)
    return _ask("start", "--no-block", service)
