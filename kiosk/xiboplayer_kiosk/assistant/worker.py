"""Work that takes time, away from the window.

Each worker is one thread that does one thing after another, so what it uses
does not have to be shared. The answers come back in the thread of the window.
"""

from __future__ import annotations

import queue
import sys
import threading
import traceback
from collections.abc import Callable

from .cms_client import CmsError
from .contract import ContractViolation
from .player_config import PlayerConfigError
from .udisks import StickError

EXPECTED = (CmsError, ContractViolation, PlayerConfigError, StickError, OSError)  # the others are traced


class Worker:
    def __init__(self, later: Callable[..., object]):
        """``later(function, *arguments)`` calls the function in the thread of the window."""
        self._later = later
        self._queue: queue.SimpleQueue = queue.SimpleQueue()
        self._stopped = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def do(self, work: Callable[[], object], done: Callable[[object], None] = lambda _: None,
           failed: Callable[[Exception], None] = lambda _: None) -> None:
        self._queue.put((work, done, failed))

    def tell(self, function: Callable, *arguments) -> None:
        """For the work itself: say something to the window before it ends."""
        self._later(self._deliver, function, *arguments)

    def stop(self, last: Callable[[], None] = lambda: None) -> None:
        """Forget what waits and the answers; ``last`` is still done, and then the thread ends."""
        self._stopped.set()
        self._queue.put((last, None, None))

    def _deliver(self, function: Callable, *arguments) -> bool:
        if not self._stopped.is_set():
            function(*arguments)
        return False  # GLib calls it only once

    def _run(self) -> None:
        while True:
            work, done, failed = self._queue.get()
            if done is None:
                work()
                return
            if self._stopped.is_set():
                continue
            try:
                answer = work()
            except Exception as error:  # noqa: BLE001 - the window has to say something in any case
                if not isinstance(error, EXPECTED):
                    traceback.print_exc(file=sys.stderr)
                self.tell(failed, error)
            else:
                self.tell(done, answer)
