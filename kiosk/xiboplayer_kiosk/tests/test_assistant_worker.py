"""The thread that works for the window."""

import queue
import threading

import pytest

from xiboplayer_kiosk.assistant.cms_client import CmsError
from xiboplayer_kiosk.assistant.worker import Worker


class Window:
    """Stands for the main loop: calls what it was given when asked."""

    def __init__(self):
        self.calls = queue.SimpleQueue()
        self.said = []

    def later(self, function, *arguments):
        self.calls.put((function, arguments))

    def turn(self):
        function, arguments = self.calls.get(timeout=5)
        assert not function(*arguments)


@pytest.fixture
def window():
    return Window()


def test_answers_come_in_order_in_the_thread_of_the_window(window):
    worker, threads = Worker(window.later), []
    for number in range(3):
        worker.do(lambda number=number: threads.append(threading.current_thread()) or number,
                  lambda answer: window.said.append((answer, threading.current_thread())))
    for _ in range(3):
        window.turn()
    here = threading.current_thread()
    assert window.said == [(0, here), (1, here), (2, here)]
    assert len(set(threads)) == 1 and threads[0] is not here


def test_errors(window, capsys):
    worker = Worker(window.later)

    def fail(error):
        raise error
    worker.do(lambda: fail(CmsError("offline")), failed=lambda error: window.said.append(error.code))
    worker.do(lambda: fail(ZeroDivisionError("odd")), failed=lambda error: window.said.append(type(error)))
    window.turn()
    window.turn()
    assert window.said == ["offline", ZeroDivisionError]
    printed = capsys.readouterr().err
    assert "ZeroDivisionError" in printed and "offline" not in printed


def test_after_stop_nothing_arrives_but_the_last_work_is_done(window):
    worker, started, go_on, last = Worker(window.later), threading.Event(), threading.Event(), threading.Event()

    def slow():
        started.set()
        go_on.wait(5)
        worker.tell(window.said.append, "progress")
    worker.do(slow, window.said.append)
    worker.do(lambda: window.said.append("never"))
    assert started.wait(5)
    worker.stop(last.set)
    go_on.set()
    assert last.wait(5)
    while not window.calls.empty():
        window.turn()
    assert window.said == []
