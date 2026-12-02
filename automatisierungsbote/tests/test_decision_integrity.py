"""The integrity of the decision log on a site: each decision stores the canonical JSON and digest of the core, which
a manager can check it against, and keeps every rule a decision on several rules rests on; and the shadow
comparison, which only the app's code records, once, and which the hit-rate gate counts on the stored records."""

import json
from datetime import timedelta

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import now_datetime

from automatisierungsbote import decisions, rules
from automatisierungsbote.core.conditions import Truth
from automatisierungsbote.core.decision import Decision, ModelCall, Subject
from automatisierungsbote.core.lifecycle import Mode, RuleState
from automatisierungsbote.core.outcome import RuleEvaluation, derive_outcome
from automatisierungsbote.core.results import CheckResult, Reason
from automatisierungsbote.core.rules import RuleRef
from automatisierungsbote.guard import writing
from automatisierungsbote.tests import helpers, pack
from automatisierungsbote.tests.helpers import COMPANY, as_user, user
from automatisierungsbote.tests.test_automation_decision import make_note, nothing, proposal, released_rule

setUpModule, tearDownModule = helpers.site_guard()

DECISION = "Automation Decision"
ALIKE = Reason("booked_alike")


def ref(rule) -> RuleRef:
	return RuleRef(rule.rule_key, rule.version, rule.content_hash)


def shadow_rule():
	"""A released rule in shadow with the same content as every other rule of the tests, and so the same hash: the
	gate counts the shadow decisions of each rule by its key as well."""
	return released_rule("Shadow")


def make_todo() -> dict:
	todo = frappe.get_doc({"doctype": "ToDo", "description": "Booked by hand"}).insert(
		ignore_permissions=True
	)
	return {"doctype": "ToDo", "name": todo.name}


class IntegrityTestCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()

	def setUp(self):
		context = helpers.test_pack()
		context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)


class CanonicalFormTest(IntegrityTestCase):
	def test_a_decision_stores_the_canonical_json_and_digest_of_the_core(self):
		made = proposal(make_note(), released_rule())
		stored = frappe.get_doc(DECISION, decisions.record(made, company=COMPANY))
		self.assertEqual((stored.canonical_json, stored.digest), (made.canonical_json(), made.digest()))

	def test_a_decision_on_several_rules_keeps_every_rule_in_its_canonical_form(self):
		first, second = released_rule(), released_rule()
		verdict = derive_outcome(
			[
				RuleEvaluation(ref(rule), RuleState.RELEASED, Mode.PROPOSAL, Truth.TRUE)
				for rule in (first, second)
			],
			automatic_allowed=False,
		)
		made = Decision.from_verdict(Subject("Note", make_note()), 1, verdict, facts={})
		stored = frappe.get_doc(DECISION, decisions.record(made, company=COMPANY))
		self.assertIsNone(stored.rule)
		self.assertEqual(
			sorted((rule["key"], rule["hash"]) for rule in json.loads(stored.canonical_json)["rules"]),
			sorted((rule.rule_key, rule.content_hash) for rule in (first, second)),
		)

	def test_the_manager_verifies_a_decision_and_finds_a_change_made_behind_the_app(self):
		name = decisions.record(proposal(make_note(), released_rule()), company=COMPANY)
		with as_user(user("manager")):
			self.assertEqual(decisions.verify(name), {"valid": True, "problems": []})
			decisions.confirm(name)
			self.assertTrue(decisions.verify(name)["valid"])
		frappe.db.set_value(DECISION, name, "facts", '{"note.title":"Another note"}')
		with as_user(user("auditor")):
			result = decisions.verify(name)
		self.assertFalse(result["valid"])
		self.assertEqual([problem["code"] for problem in result["problems"]], ["field_differs"])
		self.assertTrue(all(problem["text"] for problem in result["problems"]))
		with as_user(user("plain")), self.assertRaises(frappe.PermissionError):
			decisions.verify(name)

	def test_the_canonical_form_is_written_once_even_by_the_app(self):
		name = decisions.record(nothing(make_note()), company=COMPANY)
		stored = frappe.get_doc(DECISION, name)
		for fieldname in ("canonical_json", "digest"):
			with self.subTest(field=fieldname), writing(), self.assertRaises(frappe.ValidationError):
				changed = frappe.get_doc(DECISION, name)
				changed.set(fieldname, "{}")
				changed.save(ignore_permissions=True)
		with as_user("Administrator"), self.assertRaises(frappe.ValidationError):
			frappe.client.set_value(DECISION, name, "digest", "0" * 64)
		self.assertEqual(frappe.db.get_value(DECISION, name, "digest"), stored.digest)


class ShadowComparisonTest(IntegrityTestCase):
	def setUp(self):
		helpers.roll_back_each_test(self)
		super().setUp()
		self.rule = shadow_rule()
		self.note = make_note()
		self.name = decisions.record(proposal(self.note, self.rule), company=COMPANY)

	def stored(self):
		return frappe.get_doc(DECISION, self.name)

	def test_the_engine_records_whether_the_rule_agreed_with_what_was_done(self):
		self.assertEqual(self.stored().shadow_agreement, "Unknown")
		compared = make_todo()
		decisions.record_shadow_comparison(self.name, True, basis=ALIKE, compared_with=compared)
		stored = self.stored()
		self.assertEqual(
			(
				stored.shadow_agreement,
				stored.comparison_basis,
				stored.compared_type,
				stored.compared_document,
			),
			("Agreed", "booked_alike", "ToDo", compared["name"]),
		)
		self.assertIsNotNone(stored.compared_at)
		# Other tests' rules have the same content and so the same hash; each record names the key of its rule.
		(record,) = [
			item
			for item in decisions.shadow_records(self.rule.content_hash)
			if item.subject.rule_key == self.rule.rule_key
		]
		self.assertIs(record.agreed, True)
		self.assertTrue(decisions.verify(self.name)["valid"])

	def test_the_same_comparison_again_changes_nothing_and_another_is_refused(self):
		compared = make_todo()
		decisions.record_shadow_comparison(self.name, True, basis=ALIKE, compared_with=compared)
		at = self.stored().compared_at
		decisions.record_shadow_comparison(self.name, True, basis=ALIKE, compared_with=compared)
		self.assertEqual(self.stored().compared_at, at)
		with self.assertRaises(frappe.ValidationError):
			decisions.record_shadow_comparison(
				self.name, False, basis=Reason("booked_otherwise"), compared_with=compared
			)
		self.assertEqual(self.stored().shadow_agreement, "Agreed")

	def test_a_cancelled_compared_document_lets_the_comparison_be_made_again(self):
		compared = make_todo()
		decisions.record_shadow_comparison(self.name, True, basis=ALIKE, compared_with=compared)
		cancelled = frappe.get_doc("ToDo", compared["name"])
		cancelled.status = "Cancelled"
		cancelled.save(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			decisions.record_shadow_comparison(
				self.name, False, basis=Reason("booked_otherwise"), compared_with=None
			)
		frappe.delete_doc("ToDo", compared["name"], ignore_permissions=True)
		decisions.record_shadow_comparison(
			self.name, False, basis=Reason("booked_otherwise"), compared_with=None
		)
		self.assertEqual(self.stored().shadow_agreement, "Disagreed")

	def test_only_a_shadow_decision_that_was_not_executed(self):
		other = decisions.record(proposal(make_note(), released_rule()), company=COMPANY)
		with self.assertRaises(frappe.ValidationError):
			decisions.record_shadow_comparison(other, True, basis=ALIKE, compared_with=None)

	def test_the_arguments_are_checked(self):
		for arguments in (
			{"agreed": 1, "basis": ALIKE, "compared_with": None},
			{"agreed": True, "basis": "booked_alike", "compared_with": None},
			{"agreed": True, "basis": ALIKE, "compared_with": {"doctype": "ToDo", "name": "no such todo"}},
			{"agreed": True, "basis": ALIKE, "compared_with": "ToDo"},
		):
			with self.subTest(arguments=arguments), self.assertRaises(frappe.ValidationError):
				decisions.record_shadow_comparison(self.name, arguments.pop("agreed"), **arguments)
		self.assertEqual(self.stored().shadow_agreement, "Unknown")

	def test_nobody_records_a_comparison_from_outside(self):
		for doctype, name in (
			("Automation Rule", self.rule.name),
			("Note", self.note),
			(DECISION, self.name),
		):
			helpers.remove_when_done(self, doctype, name)
		self.assertNotIn(decisions.record_shadow_comparison, frappe.whitelisted)
		with as_user("Administrator"), self.assertRaises(frappe.ValidationError):
			frappe.client.set_value(DECISION, self.name, "shadow_agreement", "Agreed")
		token = helpers.api_token(user("manager"))
		path = "/api/method/automatisierungsbote.decisions.record_shadow_comparison"
		response = helpers.request("POST", path, token, json={"decision": self.name, "agreed": True})
		self.assertGreaterEqual(response.status, 400)
		self.assertEqual(self.stored().shadow_agreement, "Unknown")


class GateOnStoredRecordsTest(IntegrityTestCase):
	"""The gate of a deterministic rule needs 15 handled shadow decisions over at least a calendar month, all agreed."""

	def shadow_decisions(self, rule, count: int, *, agreed: bool | None = True) -> list[str]:
		note = make_note()
		start = frappe.db.count(DECISION, {"subject": note}) + 1
		names = []
		for index in range(count):
			name = decisions.record(proposal(note, rule, generation=start + index), company=COMPANY)
			created = now_datetime() - timedelta(days=60 - 3 * index)
			frappe.db.set_value(DECISION, name, "creation", created, update_modified=False)
			if agreed is not None:
				decisions.record_shadow_comparison(
					name, agreed, basis=ALIKE if agreed else Reason("booked_otherwise"), compared_with=None
				)
			names.append(name)
		return names

	def gate(self, rule) -> dict:
		with as_user(user("manager")):
			return rules.gate(rule.name)

	def test_the_gate_passes_on_agreed_records_and_the_rule_may_go_automatic(self):
		rule = shadow_rule()
		self.shadow_decisions(rule, 15)
		self.assertEqual(self.gate(rule)["passed"], True)
		with as_user(user("manager")):
			self.assertEqual(rules.change_mode(rule.name, "Automatic", "The gate passed"), "Automatic")

	def test_one_disagreement_fails_the_gate(self):
		rule = shadow_rule()
		self.shadow_decisions(rule, 15)
		self.shadow_decisions(rule, 1, agreed=False)
		verdict = self.gate(rule)
		self.assertFalse(verdict["passed"])
		self.assertEqual([reason["code"] for reason in verdict["reasons"]], ["agreement_too_low"])
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			rules.change_mode(rule.name, "Automatic", "Not yet")

	def test_two_rules_with_the_same_content_are_counted_separately(self):
		first, second = shadow_rule(), shadow_rule()
		self.assertEqual(first.content_hash, second.content_hash)
		self.shadow_decisions(first, 15)
		self.assertTrue(self.gate(first)["passed"])
		verdict = self.gate(second)
		self.assertFalse(verdict["passed"])
		self.assertEqual(verdict["counted"], 0)
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			rules.change_mode(second.name, "Automatic", "The other rule passed")

	def test_records_without_a_comparison_are_not_counted(self):
		rule = shadow_rule()
		self.shadow_decisions(rule, 14)
		self.shadow_decisions(rule, 5, agreed=None)
		verdict = self.gate(rule)
		self.assertFalse(verdict["passed"])
		self.assertEqual(
			(verdict["counted"], [reason["code"] for reason in verdict["reasons"]]),
			(14, ["too_few_decisions"]),
		)
		self.shadow_decisions(rule, 1)
		self.assertTrue(self.gate(rule)["passed"])

	def test_a_rule_with_a_check_that_failed_in_shadow_counts_only_the_passed_records(self):
		rule = shadow_rule()
		self.shadow_decisions(rule, 15)
		failing = decisions.record(
			proposal(make_note(), rule, facts={pack.TITLE: "", pack.PUBLIC: False}), company=COMPANY
		)
		decisions.record_shadow_comparison(
			failing, False, basis=Reason("booked_otherwise"), compared_with=None
		)
		self.assertTrue(self.gate(rule)["passed"])


class MarkupTest(IntegrityTestCase):
	MARKUP = '<b>Rechnung</b> & <script>alert("x")</script> 5 < 7'

	def test_markup_in_facts_checks_and_the_model_answer_is_stored_unchanged_and_verifies(self):
		rule = released_rule("Shadow")
		check = CheckResult(pack.CHECK, True, Reason("description_given", self.MARKUP))
		call = ModelCall(pack.TEMPLATE, 2, "local-model", {pack.TITLE: self.MARKUP}, self.MARKUP, "valid", 5)
		verdict = derive_outcome(
			[RuleEvaluation(ref(rule), RuleState.RELEASED, Mode.SHADOW, Truth.TRUE, checks=(check,))],
			automatic_allowed=False,
		)
		made = Decision.from_verdict(
			Subject("Note", make_note()),
			1,
			verdict,
			facts={pack.TITLE: self.MARKUP},
			checks=(check,),
			preview={"description": self.MARKUP},
			model_call=call,
		)
		stored = frappe.get_doc(DECISION, decisions.record(made, company=COMPANY))
		self.assertEqual(stored.raw_answer, self.MARKUP)
		self.assertEqual(stored.checks[0].detail, self.MARKUP)
		self.assertEqual(json.loads(stored.facts)[pack.TITLE], self.MARKUP)
		self.assertEqual(json.loads(stored.facts_sent)[pack.TITLE], self.MARKUP)
		self.assertEqual(stored.canonical_json, made.canonical_json())
		self.assertEqual(decisions.verify(stored.name), {"valid": True, "problems": []})
