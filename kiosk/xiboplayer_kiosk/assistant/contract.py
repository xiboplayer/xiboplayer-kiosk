"""Conditions that hold whatever happens.

When one does not, the step ends there and the window says that it stopped.
They are not ``assert`` lines, because Python can be told to skip those.
"""

from __future__ import annotations

import sys


class ContractViolation(Exception):
    """The program was about to do something that it must never do."""


def requires(holds: object, what: str) -> None:
    """Before a step: without this it is not done."""
    _check(holds, "before", what)


def ensures(holds: object, what: str) -> None:
    """After a step: without this its result is not used."""
    _check(holds, "after", what)


def _check(holds: object, when: str, what: str) -> None:
    if not holds:
        print(f"xibo-assistant: stopped, {when} the step this did not hold: {what}", file=sys.stderr, flush=True)
        raise ContractViolation(what)
