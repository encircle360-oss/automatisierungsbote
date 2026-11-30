"""The states and modes of a rule: the transitions as data, who may make them, the reasons they need, and that a
rule reaches automatic only from shadow after the gate."""

from itertools import product
from unittest import TestCase

from automatisierungsbote.core.lifecycle import (
	ENGINE,
	MANAGER,
	MODE_TRANSITIONS,
	REVIEWER,
	STATE_TRANSITIONS,
	Mode,
	RuleState,
	TransitionRefused,
	may_manage,
	may_review,
	mode_transition,
	state_transition,
)


class RolesTest(TestCase):
	def test_the_reviewer_handles_decisions_and_the_manager_everything(self):
		self.assertEqual(REVIEWER, "Automatisierungsbote Reviewer")
		self.assertTrue(may_review([REVIEWER]))
		self.assertTrue(may_review(["Accounts User", MANAGER]))
		self.assertTrue(may_manage([MANAGER, REVIEWER]))
		self.assertFalse(may_manage([REVIEWER, "Accounts Manager", "System Manager"]))
		for roles in ([], [ENGINE], ["Accounts Manager", "Auditor", "System Manager"]):
			with self.subTest(roles=roles):
				self.assertFalse(may_review(roles))
				self.assertFalse(may_manage(roles))

	def test_the_reviewer_changes_no_state_and_no_mode_of_a_rule(self):
		for transition in (*STATE_TRANSITIONS, *MODE_TRANSITIONS):
			self.assertNotIn(REVIEWER, transition.roles)
		with self.assertRaises(TransitionRefused) as caught:
			state_transition("draft", "released", role=REVIEWER)
		self.assertEqual(caught.exception.code, "role_not_allowed")


class StateTest(TestCase):
	def test_the_table_of_state_transitions(self):
		self.assertEqual(
			[
				(item.name, item.source, item.target, sorted(item.roles), item.needs_reason)
				for item in STATE_TRANSITIONS
			],
			[
				("release", "draft", "released", [MANAGER], False),
				("discard", "draft", "retired", [MANAGER], False),
				("suspend", "released", "suspended", [ENGINE, MANAGER], True),
				("resume", "suspended", "released", [MANAGER], True),
				("retire", "released", "retired", [MANAGER], True),
				("retire", "suspended", "retired", [MANAGER], True),
			],
		)

	def test_an_allowed_transition_is_returned(self):
		self.assertEqual(state_transition("draft", "released", role=MANAGER).name, "release")
		self.assertEqual(
			state_transition(RuleState.RELEASED, "suspended", role=ENGINE, reason="rule wrong").name,
			"suspend",
		)

	def test_a_transition_outside_the_table_is_refused(self):
		allowed = {(item.source, item.target) for item in STATE_TRANSITIONS}
		for source, target in product(RuleState, RuleState):
			if (source, target) in allowed:
				continue
			with self.subTest(source=source, target=target), self.assertRaises(TransitionRefused) as raised:
				state_transition(source, target, role=MANAGER, reason="reason")
			self.assertEqual(raised.exception.code, "state_change_not_allowed")

	def test_a_retired_rule_never_comes_back(self):
		self.assertFalse([item for item in STATE_TRANSITIONS if item.source == RuleState.RETIRED])

	def test_a_role_may_only_make_its_transitions(self):
		for role in (ENGINE, "Accounts User", ""):
			with self.subTest(role=role), self.assertRaises(TransitionRefused) as raised:
				state_transition("draft", "released", role=role)
			self.assertEqual(raised.exception.code, "role_not_allowed")
		with self.assertRaises(TransitionRefused):
			state_transition("suspended", "released", role=ENGINE, reason="fixed")

	def test_a_transition_that_needs_a_reason_is_refused_without_one(self):
		for reason in ("", "   ", None):
			with self.subTest(reason=reason), self.assertRaises(TransitionRefused) as raised:
				state_transition("released", "retired", role=MANAGER, reason=reason)
			self.assertEqual(raised.exception.code, "reason_missing")

	def test_an_unknown_state_is_an_error(self):
		with self.assertRaises(ValueError):
			state_transition("active", "released", role=MANAGER)


class ModeTest(TestCase):
	def test_the_modes_are_ordered(self):
		self.assertEqual(
			[mode.rank for mode in (Mode.OFF, Mode.SHADOW, Mode.PROPOSAL, Mode.AUTOMATIC)], [0, 1, 2, 3]
		)

	def test_the_table_of_mode_transitions(self):
		pairs = {(item.source, item.target) for item in MODE_TRANSITIONS}
		self.assertEqual(len(pairs), 10)
		self.assertEqual({source for source, target in pairs if target == Mode.AUTOMATIC}, {Mode.SHADOW})
		self.assertTrue(all(item.roles == {MANAGER} for item in MODE_TRANSITIONS))
		self.assertEqual(
			{(item.source, item.target) for item in MODE_TRANSITIONS if item.needs_gate},
			{("shadow", "automatic")},
		)

	def test_any_change_but_into_automatic_is_allowed_with_a_reason(self):
		for state in ("draft", "released", "suspended"):
			for source, target in product(Mode, Mode):
				if source == target or target == Mode.AUTOMATIC:
					continue
				with self.subTest(state=state, source=source, target=target):
					change = mode_transition(state, source, target, role=MANAGER, reason="start in shadow")
					self.assertEqual((change.source, change.target), (source, target))

	def test_automatic_only_from_shadow_and_only_after_the_gate(self):
		change = mode_transition(
			"released", "shadow", "automatic", role=MANAGER, reason="gate passed", gate_passed=True
		)
		self.assertTrue(change.needs_gate)
		for gate_passed in (False, None, "yes"):
			with self.subTest(gate_passed=gate_passed), self.assertRaises(TransitionRefused) as raised:
				mode_transition(
					"released", "shadow", "automatic", role=MANAGER, reason="x", gate_passed=gate_passed
				)
			self.assertEqual(raised.exception.code, "gate_not_passed")
		for source in ("off", "proposal"):
			with self.subTest(source=source), self.assertRaises(TransitionRefused) as raised:
				mode_transition("released", source, "automatic", role=MANAGER, reason="x", gate_passed=True)
			self.assertEqual(raised.exception.code, "mode_change_not_allowed")

	def test_a_draft_never_becomes_automatic(self):
		with self.assertRaises(TransitionRefused) as raised:
			mode_transition("draft", "shadow", "automatic", role=MANAGER, reason="x", gate_passed=True)
		self.assertEqual(raised.exception.code, "gate_not_passed")

	def test_the_mode_of_a_retired_rule_cannot_change(self):
		with self.assertRaises(TransitionRefused) as raised:
			mode_transition("retired", "shadow", "off", role=MANAGER, reason="x")
		self.assertEqual(raised.exception.code, "state_not_allowed")

	def test_the_same_mode_is_no_change(self):
		with self.assertRaises(TransitionRefused) as raised:
			mode_transition("released", "shadow", "shadow", role=MANAGER, reason="x")
		self.assertEqual(raised.exception.code, "mode_change_not_allowed")

	def test_only_the_manager_changes_a_mode_and_always_with_a_reason(self):
		with self.assertRaises(TransitionRefused) as raised:
			mode_transition("released", "automatic", "proposal", role=ENGINE, reason="x")
		self.assertEqual(raised.exception.code, "role_not_allowed")
		with self.assertRaises(TransitionRefused) as raised:
			mode_transition("released", "automatic", "proposal", role=MANAGER, reason=" ")
		self.assertEqual(raised.exception.code, "reason_missing")
