"""Unit tier: the second Yes, with no database and no model."""

from django.test import SimpleTestCase

from services.voice.gate import NOT_HEARD, NOTHING_WAITING, OTHER_ITEM, SAME_TURN, Gate


class GateTests(SimpleTestCase):
    def asked(self):
        gate = Gate()
        gate.hear("yes, send it")
        gate.ask("bundle:7", step=31)
        return gate

    def test_nothing_waiting_is_never_confirmed(self):
        self.assertEqual(Gate().allows("bundle:7"), (False, NOTHING_WAITING))

    def test_the_yes_that_asked_cannot_also_confirm(self):
        gate = self.asked()
        self.assertEqual(gate.allows("bundle:7"), (False, SAME_TURN))

    def test_saying_confirm_in_the_same_breath_is_not_a_second_yes(self):
        gate = Gate()
        gate.hear("yes send it, confirm")
        gate.ask("bundle:7", step=31)
        self.assertEqual(gate.allows("bundle:7"), (False, SAME_TURN))

    def test_confirm_in_a_later_turn_is_allowed(self):
        gate = self.asked()
        gate.answered()
        gate.hear("Con")
        gate.hear("firm.")
        self.assertTrue(gate.said_confirm())
        self.assertEqual(gate.allows("bundle:7"), (True, ""))

    def test_a_later_turn_that_does_not_say_confirm_is_refused(self):
        gate = self.asked()
        gate.answered()
        for said in ("yes", "ok go on", "uh", "confirmation of what?"):
            gate.hear(said)
            self.assertEqual(gate.allows("bundle:7"), (False, NOT_HEARD), said)
            gate.answered()

    def test_once_alfred_has_answered_the_old_confirm_is_spent(self):
        gate = self.asked()
        gate.answered()
        gate.hear("confirm")
        gate.answered()
        self.assertFalse(gate.said_confirm())
        self.assertEqual(gate.allows("bundle:7"), (False, SAME_TURN))

    def test_confirm_is_for_the_item_that_asked(self):
        gate = self.asked()
        gate.answered()
        gate.hear("confirm")
        self.assertEqual(gate.allows("bundle:8"), (False, OTHER_ITEM))

    def test_the_button_needs_no_words_but_still_needs_something_waiting(self):
        gate = self.asked()
        self.assertEqual(gate.allows("bundle:7", pressed=True), (True, ""))
        self.assertEqual(Gate().allows("bundle:7", pressed=True), (False, NOTHING_WAITING))

    def test_clearing_another_item_keeps_what_is_waiting(self):
        gate = self.asked()
        gate.clear("bundle:8")
        self.assertIsNotNone(gate.pending)
        gate.clear("bundle:7")
        self.assertIsNone(gate.pending)

    def test_silence_opens_no_turn(self):
        gate = self.asked()
        gate.answered()
        gate.hear("")
        self.assertEqual(gate.allows("bundle:7"), (False, SAME_TURN))
