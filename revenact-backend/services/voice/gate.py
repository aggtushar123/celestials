"""The second Yes (voice spec V-3): nothing leaves Alfred on one utterance.

A step that reaches outside Alfred (an email to a customer, a Slack reply,
a Jira issue) is never run by the Yes that asked for it. That Yes only
records what is waiting (`ask`). It runs when the person says "confirm" in
a *later* turn of their own, or presses Confirm.

The model does not decide any of this. It may call the confirm tool
whenever it likes; `allows` answers from what the person was heard to say,
as the speech service transcribed it, and from turn order kept here. A
model that was talked into sending, by a customer's email it read aloud or
by anything else, still cannot send.

Turns: a person's turn is open while they speak. It closes when Alfred has
answered (`answered`), and the next thing heard opens a new one.
"""

import re
from dataclasses import dataclass

CONFIRM = re.compile(r"\bconfirm(ed)?\b", re.IGNORECASE)

NOTHING_WAITING = "Nothing is waiting to be confirmed."
OTHER_ITEM = "That is not the item waiting to be confirmed."
SAME_TURN = 'Not confirmed. Ask them to say "confirm" to send it.'
NOT_HEARD = 'I did not hear "confirm". Ask them to say "confirm" to send it.'


@dataclass
class Pending:
    ref: str
    #: The guided step to run, or None for a whole bundle.
    step: int | None
    turn: int


class Gate:
    def __init__(self):
        self.turn = 0
        self.heard = ""
        self.closed = True
        self.pending = None

    def hear(self, text):
        """Something the person said, as transcribed (or typed)."""
        if not text:
            return
        if self.closed:
            self.turn += 1
            self.heard = ""
            self.closed = False
        self.heard += text

    def answered(self):
        """Alfred finished (or was interrupted): the person's turn is over."""
        self.closed = True

    def ask(self, ref, step=None):
        """A Yes asked for something that leaves Alfred: hold it."""
        self.pending = Pending(ref=ref, step=step, turn=self.turn)

    def clear(self, ref=None):
        if ref is None or (self.pending is not None and self.pending.ref == ref):
            self.pending = None

    def said_confirm(self):
        """The person's current turn came after the ask and says "confirm"."""
        return (
            self.pending is not None
            and not self.closed
            and self.turn > self.pending.turn
            and bool(CONFIRM.search(self.heard))
        )

    def allows(self, ref, *, pressed=False):
        """`(True, "")` when `ref` may be sent now, else `(False, why)`.
        `pressed`: the person pressed Confirm on the screen, which is a
        separate act of theirs and needs no words."""
        if self.pending is None:
            return False, NOTHING_WAITING
        if self.pending.ref != ref:
            return False, OTHER_ITEM
        if pressed:
            return True, ""
        if self.closed or self.turn <= self.pending.turn:
            return False, SAME_TURN
        if not CONFIRM.search(self.heard):
            return False, NOT_HEARD
        return True, ""
