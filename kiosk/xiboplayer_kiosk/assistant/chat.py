"""Saying what is wanted: the words go to the CMS, which acts and answers.

Nothing is understood here. The files go first, like with the buttons, and
their numbers go with the next message. When the CMS has no chat, or it does
not answer, ``available`` becomes false and the buttons do the same work.
"""

from __future__ import annotations

from .cms_client import Cancel, CmsClient, CmsError, Reply
from .contract import requires
from .flow import Result, Sending, Session

_NOT_THERE = {"unsupported", "assistant_unavailable"}


class Chat:
    def __init__(self, session: Session):
        self.session = session
        self.available = True
        self.change: Result | None = None  # the last one that was made by talking
        self._conversation: str | None = None
        self._new: list[int] = []  # sent, and not yet part of the conversation

    def greet(self, client: CmsClient, cancel: Cancel | None = None) -> None:
        """Wake it up, because its first answer can take a minute.

        For a thread and a client of its own: nobody waits for this.
        """
        try:
            self.session.with_pin(client.chat, None, "", (), cancel=cancel)
        except CmsError as error:
            self._look_at(error)

    def say(self, message: str, sending: Sending | None = None, cancel: Cancel | None = None) -> Reply:
        """Send the files, if any, and then the message."""
        requires(message.strip(), "a message says something")
        if sending:
            self._new = [media.media_id for media in sending.send_files()]
        before = self.session.open().programme  # the phone may have changed it meanwhile
        try:
            reply = self.session.say(self._conversation, message.strip(), self._new, cancel)
        except CmsError as error:
            self._look_at(error)
            raise
        self._conversation, self._new = reply.conversation, []
        if reply.programme != before:
            self.change = Result(reply.programme, before, ())
        return reply

    def undo(self, words: str = "") -> Reply | None:
        """Put back what was there before the last change, or ask the CMS to do it."""
        change, self.change = self.change, None
        if change:
            try:
                self.session.undo(change)
                return None
            except CmsError as error:
                if error.code != "cannot_undo":
                    self.change = change  # for the next try
                    raise
        return self.say(words)

    def _look_at(self, error: CmsError) -> None:
        if error.code in _NOT_THERE:
            self.available = False
