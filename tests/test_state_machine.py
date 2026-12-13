import unittest

from desk.domain.models import TERMINAL, TRANSITIONS, Actor, Forbidden, State, can_transition


class StateMachineTests(unittest.TestCase):
    def test_every_state_has_rules(self):
        self.assertEqual(set(TRANSITIONS), set(State))

    def test_allowed_and_forbidden(self):
        self.assertTrue(can_transition("clarifying", "ready"))
        self.assertTrue(can_transition("awaiting_approval", "escalated"))
        self.assertTrue(can_transition("clarifying", "closed"))  # duplicate merge only
        self.assertTrue(can_transition("ready", "closed"))
        self.assertFalse(can_transition("discovery", "closed"))
        self.assertFalse(can_transition("ready", "pending_validation"))
        self.assertFalse(can_transition("escalated", "closed"))

    def test_terminal_states(self):
        self.assertEqual(TERMINAL, {State.CLOSED, State.RESOLVED_NO_CHANGE})

    def test_actor_parsing(self):
        self.assertEqual(Actor.parse("sam:engineer"), Actor("sam", "engineer"))
        for bad in ("", "sam", "sam:admin", ":engineer"):
            with self.assertRaises(Forbidden):
                Actor.parse(bad)
