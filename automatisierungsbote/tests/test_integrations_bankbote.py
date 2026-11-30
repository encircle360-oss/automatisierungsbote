"""The provider of interface 1 for the reconciliation workbench of Bankbote on an ERPNext site, called directly as the
workbench calls it: without Bankbote installed, as the person logged in, in the caller's transaction. The proposals of
bank rows, confirming exactly what was shown, rejecting, recording a voucher a person posted by hand, which closes the
open proposal of the row, recording that such a voucher was undone, which returns the row to the engine, and a draft of
a rule made from such a decision; with every refusal and its code.

It uses the invented company, accounts and acting user of the accounting pack's own site tests."""

import json
import sys
from unittest import mock

import frappe
from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
	create_journal_entry_bts,
)
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days

from automatisierungsbote import __version__, decisions, engine, reports, rules, site_registry
from automatisierungsbote.core.canonical import freeze
from automatisierungsbote.core.conditions import Truth
from automatisierungsbote.core.decision import Decision, Subject
from automatisierungsbote.core.evaluation import with_rule
from automatisierungsbote.core.lifecycle import MANAGER, REVIEWER, Mode, RuleState
from automatisierungsbote.core.outcome import RuleEvaluation, derive_outcome
from automatisierungsbote.core.rules import RuleRef
from automatisierungsbote.integrations import bankbote
from automatisierungsbote.integrations.bankbote import PROVIDER
from automatisierungsbote.records.decisions import next_generation
from automatisierungsbote.records.values import parse_object
from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.helpers import as_user, user
from automatisierungsbote.tests.test_accounting_site import (
	ACTOR,
	BANK_IBAN,
	CLERK,
	COMPANY,
	DAY,
	GIRO,
	OUTSIDER,
	account,
	make_user,
	save_settings,
	set_up_the_company,
	transaction,
	transaction_state,
)
from automatisierungsbote.tests.test_engine_accounting import fee_rule

BANK_TRANSACTION = "Bank Transaction"
DECISION = "Automation Decision"
SETTINGS = "Automation Company Settings"
PATH = "automatisierungsbote.integrations.bankbote.PROVIDER"
RECONCILER = "automatisierungsbote-reconciler@example.com"
"""A bookkeeper who also handles the proposals of the app."""
REVIEWING_CLERK = "automatisierungsbote-reviewing-clerk@example.com"
"""A bookkeeper who works through the proposals of the app with the role Automatisierungsbote Reviewer only."""
SHOWN = {
	"candidates": [
		{
			"rank": 1,
			"kind": "bank.fee",
			"reference": None,
			"reasons": ["The text names an account fee", "The counterparty is the own bank"],
		}
	],
	"chosen": 0,
	"preview_digest": "f" * 64,
}


def fee_row(text: str = "Account fee 11/2026") -> str:
	return transaction(GIRO, DAY, withdrawal=7.5, bank_party_iban=BANK_IBAN, description=text)


def proposal(row: str, rule) -> str:
	"""The proposal of the fee rule for the row, recorded as the engine records it in the mode Proposal."""
	registry = site_registry.registry()
	facts = registry.fact_provider("bank.transaction").provide(frappe.get_doc(BANK_TRANSACTION, row))
	ref = RuleRef(rule.rule_key, rule.version, rule.content_hash)
	preview = registry.action("bank.fee").build(
		freeze(facts), with_rule(parse_object(rule.parameters), ref, COMPANY)
	)
	checks = tuple(check.evaluate(facts, preview) for check in registry.checks_for("bank.fee"))
	verdict = derive_outcome(
		[RuleEvaluation(ref, RuleState.RELEASED, Mode.PROPOSAL, Truth.TRUE, checks=checks)],
		automatic_allowed=False,
	)
	generation = next_generation(decisions.decisions_of(BANK_TRANSACTION, row))
	made = Decision.from_verdict(
		Subject(BANK_TRANSACTION, row), generation, verdict, facts=facts, checks=checks, preview=preview
	)
	return decisions.record(made, company=COMPANY)


def by_hand(row: str) -> str:
	"""A Bank Entry a person posts to the fee account and reconciles with the row, as the workbench does."""
	create_journal_entry_bts(
		row,
		reference_number="by hand",
		reference_date=DAY,
		posting_date=DAY,
		entry_type="Bank Entry",
		second_account=account("Bank fees"),
	)
	return frappe.get_all(
		"Bank Transaction Payments", filters={"parent": row}, pluck="payment_entry", order_by="idx"
	)[-1]


def journal(name: str) -> dict:
	return {"doctype": "Journal Entry", "name": name}


def serialisable(value: dict) -> dict:
	return json.loads(json.dumps(value))


class ProviderTestCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()
		set_up_the_company()
		save_settings()
		make_user(RECONCILER, ["Accounts User", MANAGER])
		make_user(REVIEWING_CLERK, ["Accounts User", REVIEWER])
		if not frappe.db.exists(SETTINGS, COMPANY):
			frappe.get_doc(
				{
					"doctype": SETTINGS,
					"company": COMPANY,
					"evaluation_enabled": 1,
					"evaluate_from": add_days(DAY, -30),
					"automatic_allowed": 0,
					"acting_user": ACTOR,
				}
			).insert(ignore_permissions=True)
		cls.rule = frappe.get_doc("Automation Rule", fee_rule().name)

	def setUp(self):
		patcher = mock.patch("frappe.enqueue")
		patcher.start()
		self.addCleanup(patcher.stop)

	def refused(self, call, reason: str) -> None:
		"""A refusal raised as record_manual raises it: a ValidationError with the code and a sentence."""
		with self.assertRaises(frappe.ValidationError) as caught:
			call()
		self.assertEqual(caught.exception.reason, reason)
		self.assertTrue(str(caught.exception))


class DescribeTest(ProviderTestCase):
	def test_the_hook_names_the_provider_and_bankbote_is_not_installed(self):
		self.assertNotIn("bankbote", frappe.get_installed_apps())
		self.assertIn(PATH, frappe.get_hooks("bankbote_reconciliation_providers"))
		self.assertIs(frappe.get_attr(PATH), PROVIDER)
		self.assertNotIn("bankbote", sys.modules)

	def test_the_provider_describes_itself(self):
		described = PROVIDER.describe()
		self.assertEqual(
			{key: described[key] for key in ("app", "version", "interface")},
			{"app": "automatisierungsbote", "version": __version__, "interface": 1},
		)
		self.assertEqual(serialisable(described), described)
		for function in described["functions"]:
			self.assertTrue(callable(getattr(PROVIDER, function)), function)
		self.assertIn("record_undo", described["functions"])


class ProposalsTest(ProviderTestCase):
	def test_the_open_proposal_of_each_row_the_person_may_read(self):
		row, plain = fee_row(), fee_row()
		decision = proposal(row, self.rule)
		with as_user(RECONCILER):
			found = PROVIDER.proposals([row, plain, "ACC-BTN-0000-NONE"])
		self.assertEqual(serialisable(found), found)
		self.assertEqual((found["ok"], sorted(found["rows"])), (True, sorted([row, plain])))
		self.assertIsNone(found["rows"][plain])
		shown = found["rows"][row]
		self.assertEqual(
			sorted(shown),
			sorted(
				[
					"decision",
					"bank_transaction",
					"generation",
					"rule",
					"preview_digest",
					"headline",
					"voucher",
					"no_voucher",
					"reasons",
					"reason_items",
					"notes",
					"checks",
					"actions",
				]
			),
		)
		self.assertEqual(
			(shown["decision"], shown["bank_transaction"], shown["generation"]), (decision, row, 1)
		)
		self.assertEqual(
			shown["rule"],
			{
				"name": self.rule.name,
				"key": self.rule.rule_key,
				"version": 1,
				"title": "Account fees of the bank",
			},
		)
		self.assertEqual(len(shown["preview_digest"]), 64)
		self.assertEqual(len(shown["headline"]), 2)
		self.assertEqual(len(shown["voucher"]["lines"]), 2)
		self.assertEqual(shown["checks"]["failed"], [])
		self.assertEqual(
			shown["actions"],
			{
				"confirm": {"allowed": True, "reason": None, "message": None},
				"reject": {"allowed": True, "reason": None, "message": None},
			},
		)

	def test_without_the_role_the_actions_are_closed_and_say_why(self):
		row = fee_row()
		proposal(row, self.rule)
		with as_user(CLERK):
			actions = PROVIDER.proposals([row])["rows"][row]["actions"]
		for action in ("confirm", "reject"):
			self.assertEqual(
				(actions[action]["allowed"], actions[action]["reason"]), (False, "role_missing"), action
			)
			self.assertIn("Automatisierungsbote Reviewer", actions[action]["message"])

	def test_a_reviewer_confirms_rejects_and_drafts_a_rule(self):
		row, other, by_hand_row = fee_row(), fee_row(), fee_row()
		decision, rejected = proposal(row, self.rule), proposal(other, self.rule)
		with as_user(REVIEWING_CLERK):
			shown = PROVIDER.proposals([row])["rows"][row]
			self.assertEqual(
				{action: shown["actions"][action]["allowed"] for action in ("confirm", "reject")},
				{"confirm": True, "reject": True},
			)
			self.assertTrue(PROVIDER.confirm(decision, shown["preview_digest"])["ok"])
			self.assertTrue(PROVIDER.reject(rejected, "Not a fee")["ok"])
			done = PROVIDER.record_manual(by_hand_row, journal(by_hand(by_hand_row)), SHOWN)
			drafted = PROVIDER.rule_draft(done["decision"])
		self.assertTrue(drafted["ok"], drafted)
		self.assertEqual(
			frappe.db.get_value("Automation Rule", drafted["rule"], ["state", "owner"]),
			("Draft", REVIEWING_CLERK),
		)
		self.assertEqual(frappe.db.get_value(DECISION, decision, "reviewed_by"), REVIEWING_CLERK)

	def test_a_row_the_person_may_not_read_is_left_out(self):
		row = fee_row()
		proposal(row, self.rule)
		with as_user(OUTSIDER):
			self.assertEqual(PROVIDER.proposals([row]), {"ok": True, "rows": {}})

	def test_at_most_two_hundred_names_and_only_names(self):
		with as_user(RECONCILER):
			too_many = PROVIDER.proposals([f"ACC-BTN-{number}" for number in range(201)])
			self.assertEqual((too_many["ok"], too_many["reason"]), (False, "too_many_rows"))
			self.assertIn("200", too_many["message"])
			self.assertEqual(PROVIDER.proposals("ACC-BTN-1")["reason"], "invalid_input")
			self.assertEqual(PROVIDER.proposals([])["rows"], {})


class ConfirmTest(ProviderTestCase):
	def shown(self, row: str) -> dict:
		with as_user(RECONCILER):
			return PROVIDER.proposals([row])["rows"][row]

	def test_confirm_posts_exactly_what_was_shown(self):
		row = fee_row()
		decision = proposal(row, self.rule)
		digest = self.shown(row)["preview_digest"]
		with as_user(RECONCILER):
			done = PROVIDER.confirm(decision, digest)
		self.assertEqual(serialisable(done), done)
		stored = frappe.get_doc(DECISION, decision)
		self.assertEqual(done, {"ok": True, "decision": decision, "voucher": journal(stored.result_document)})
		self.assertEqual((stored.executed, stored.review, stored.reviewed_by), (1, "Confirmed", RECONCILER))
		self.assertEqual(transaction_state(row)[0], "Reconciled")
		with as_user(RECONCILER):
			again = PROVIDER.confirm(decision, digest)
		self.assertEqual((again["ok"], again["reason"]), (False, "already_reviewed"))

	def test_another_digest_posts_nothing(self):
		row = fee_row()
		decision = proposal(row, self.rule)
		with as_user(RECONCILER):
			refused = PROVIDER.confirm(decision, "0" * 64)
		self.assertEqual((refused["ok"], refused["reason"]), (False, "preview_changed"))
		self.assertTrue(refused["message"])
		self.assertEqual(frappe.db.get_value(DECISION, decision, "executed"), 0)
		self.assertEqual(transaction_state(row)[0], "Unreconciled")

	def test_without_the_role_nothing_is_confirmed(self):
		row = fee_row()
		decision = proposal(row, self.rule)
		digest = self.shown(row)["preview_digest"]
		with as_user(CLERK):
			self.assertEqual(PROVIDER.confirm(decision, digest)["reason"], "role_missing")
		self.assertEqual(frappe.db.get_value(DECISION, decision, "executed"), 0)

	def test_what_cannot_be_confirmed(self):
		row = fee_row()
		decision = proposal(row, self.rule)
		digest = self.shown(row)["preview_digest"]
		later = proposal(row, self.rule)
		with as_user(RECONCILER):
			self.assertEqual(PROVIDER.confirm(decision, digest)["reason"], "superseded")
			self.assertEqual(PROVIDER.confirm("not-a-decision", digest)["reason"], "decision_not_found")
			self.assertEqual(PROVIDER.confirm(later, None)["reason"], "invalid_input")
		digest = self.shown(row)["preview_digest"]
		with as_user(user("manager")):
			rules.change_state(self.rule.name, "suspend", "For the test")
		try:
			with as_user(RECONCILER):
				self.assertEqual(PROVIDER.confirm(later, digest)["reason"], "rule_not_released")
				actions = PROVIDER.proposals([row])["rows"][row]["actions"]
			self.assertEqual(actions["confirm"]["reason"], "rule_not_released")
			self.assertTrue(actions["reject"]["allowed"])
		finally:
			with as_user(user("manager")):
				rules.change_state(self.rule.name, "resume", "For the test")


class RejectTest(ProviderTestCase):
	def test_reject_with_a_reason(self):
		row = fee_row()
		decision = proposal(row, self.rule)
		with as_user(CLERK):
			self.assertEqual(PROVIDER.reject(decision, "Not a fee")["reason"], "role_missing")
		with as_user(RECONCILER):
			self.assertEqual(PROVIDER.reject(decision, " ")["reason"], "reason_missing")
			self.assertEqual(PROVIDER.reject(decision, "Not a fee"), {"ok": True, "decision": decision})
			self.assertEqual(PROVIDER.reject(decision, "Again")["reason"], "already_reviewed")
			self.assertEqual(PROVIDER.reject(None, "Again")["reason"], "invalid_input")
		stored = frappe.get_doc(DECISION, decision)
		self.assertEqual((stored.review, stored.review_reason, stored.executed), ("Rejected", "Not a fee", 0))


class RecordManualTest(ProviderTestCase):
	def test_a_voucher_posted_by_hand_is_recorded_and_closes_the_open_proposal(self):
		row = fee_row()
		open_proposal = proposal(row, self.rule)
		voucher = by_hand(row)
		with as_user(CLERK):
			done = PROVIDER.record_manual(row, journal(voucher), SHOWN)
		self.assertEqual(serialisable(done), done)
		self.assertEqual((done["ok"], done["created"]), (True, True))
		stored = frappe.get_doc(DECISION, done["decision"])
		self.assertEqual(
			(stored.origin, stored.outcome, stored.mode, stored.generation, stored.executed),
			("Person", "None", "Off", 2, 1),
		)
		self.assertEqual(
			(stored.result_type, stored.result_document, stored.reviewed_by, stored.owner, stored.company),
			("Journal Entry", voucher, CLERK, CLERK, COMPANY),
		)
		preview = json.loads(stored.preview)
		self.assertEqual(preview["result"], journal(voucher))
		self.assertEqual(preview["shown"]["preview_digest"], "f" * 64)
		self.assertEqual(json.loads(stored.facts)["counterparty_iban"], BANK_IBAN)
		self.assertEqual(json.loads(stored.canonical_json)["origin"], "person")
		self.assertTrue(decisions.verify(done["decision"])["valid"])
		self.assertEqual(
			frappe.db.get_value("Journal Entry", voucher, "automation_decision"), done["decision"]
		)

		with as_user(RECONCILER):
			self.assertIsNone(PROVIDER.proposals([row])["rows"][row])
			self.assertEqual(PROVIDER.confirm(open_proposal, "0" * 64)["reason"], "superseded")
			closed = decisions.presentation(open_proposal)
		self.assertEqual(closed["status"]["label"], "Done by Hand")
		self.assertIn(done["decision"], [(item["link"] or {}).get("name") for item in closed["happened"]])
		self.assertNotIn(open_proposal, [row.name for row in decisions.open_proposals(COMPANY, limit=1000)])
		self.assertIs(closed["waiting"], False)
		with as_user(RECONCILER):
			(summary,) = decisions.summaries(json.dumps([open_proposal]))
			counted = decisions.open_proposal_count()["route_options"]["name"][1]
		self.assertEqual(summary["status"]["label"], "Done by Hand")
		self.assertNotIn(open_proposal, counted)

	def test_a_proposal_whose_row_was_reconciled_by_other_means_is_no_longer_open(self):
		"""What the queue, the number card, the workbench and the form count as open agree: a proposal of a row a
		person reconciled without the workbench recording it waits for nobody."""
		row = fee_row()
		waiting = proposal(row, self.rule)
		with as_user(RECONCILER):
			self.assertIs(decisions.presentation(waiting)["waiting"], True)
			self.assertIn(waiting, decisions.open_proposal_count()["route_options"]["name"][1])
		by_hand(row)
		with as_user(RECONCILER):
			view = decisions.presentation(waiting)
			(summary,) = decisions.summaries(json.dumps([waiting]))
			self.assertIsNone(PROVIDER.proposals([row])["rows"][row])
			self.assertNotIn(waiting, decisions.open_proposal_count()["route_options"]["name"][1])
		self.assertIs(view["waiting"], False)
		self.assertEqual(view["status"], {"label": "No longer open", "color": "gray"})
		self.assertEqual(summary["status"]["label"], "No longer open")
		self.assertNotIn(waiting, [item.name for item in decisions.open_proposals(COMPANY, limit=1000)])

	def test_a_payment_of_several_invoices_records_every_chosen_candidate(self):
		row = fee_row()
		shown = SHOWN | {"candidates": SHOWN["candidates"] * 3, "chosen": [2, 0]}
		with as_user(CLERK):
			done = PROVIDER.record_manual(row, journal(by_hand(row)), shown)
		self.assertEqual(
			json.loads(frappe.db.get_value(DECISION, done["decision"], "preview"))["shown"]["chosen"], [2, 0]
		)
		self.assertTrue(decisions.verify(done["decision"])["valid"])

	def test_two_calls_for_the_same_voucher_record_it_once(self):
		row = fee_row()
		voucher = by_hand(row)
		with as_user(CLERK):
			first = PROVIDER.record_manual(row, journal(voucher), SHOWN)
			second = PROVIDER.record_manual(row, journal(voucher), SHOWN | {"chosen": None})
		self.assertEqual(
			(second["decision"], second["created"], first["created"]), (first["decision"], False, True)
		)
		self.assertEqual(frappe.db.count(DECISION, {"subject": row}), 1)

	def test_a_decision_by_hand_is_no_automatic_posting_and_is_undone_where_it_was_posted(self):
		row = fee_row()
		with as_user(CLERK):
			done = PROVIDER.record_manual(row, journal(by_hand(row)), SHOWN)
		listed = reports.automatic_postings(
			{"company": COMPANY, "from_date": add_days(DAY, -1), "to_date": DAY, "postings": 1}
		)[1]
		self.assertNotIn(done["decision"], [line.get("decision") for line in listed])
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			decisions.undo(done["decision"], "Wrong voucher")

	def test_what_cannot_be_recorded_raises_and_records_nothing(self):
		row, other = fee_row(), fee_row()
		voucher, foreign = by_hand(row), by_hand(other)
		before = frappe.db.count(DECISION)
		with as_user(OUTSIDER):
			self.refused(lambda: PROVIDER.record_manual(row, journal(voucher), SHOWN), "row_not_found")
		with as_user(CLERK):
			self.refused(lambda: PROVIDER.record_manual(None, journal(voucher), SHOWN), "invalid_input")
			self.refused(
				lambda: PROVIDER.record_manual("ACC-BTN-NONE", journal(voucher), SHOWN), "row_not_found"
			)
			self.refused(
				lambda: PROVIDER.record_manual(row, {"doctype": "Journal Entry"}, SHOWN), "result_invalid"
			)
			self.refused(
				lambda: PROVIDER.record_manual(row, journal("ACC-JV-NONE"), SHOWN), "voucher_not_found"
			)
			self.refused(lambda: PROVIDER.record_manual(row, journal(foreign), SHOWN), "voucher_not_on_row")
			self.refused(
				lambda: PROVIDER.record_manual(row, journal(voucher), SHOWN | {"chosen": 3}), "shown_invalid"
			)
			with mock.patch.object(
				bankbote, "_may", side_effect=lambda ptype, doctype, name: ptype != "write"
			):
				self.refused(lambda: PROVIDER.record_manual(row, journal(voucher), SHOWN), "row_not_writable")
			with mock.patch.object(decisions, "record", side_effect=decisions.DecisionExists("taken")):
				self.refused(
					lambda: PROVIDER.record_manual(row, journal(voucher), SHOWN), "recorded_meanwhile"
				)
		self.assertEqual(frappe.db.count(DECISION), before)

	def test_a_failure_lets_the_caller_roll_back_its_own_booking(self):
		row = fee_row()
		frappe.db.savepoint("workbench")
		voucher = by_hand(row)
		with as_user(CLERK):
			self.refused(
				lambda: PROVIDER.record_manual(row, journal(voucher), SHOWN | {"preview_digest": ""}),
				"shown_invalid",
			)
		frappe.db.rollback(save_point="workbench")
		self.assertFalse(frappe.db.exists("Journal Entry", voucher))
		self.assertEqual(transaction_state(row)[0], "Unreconciled")


def unlink(row: str, voucher: str) -> None:
	"""Takes the voucher off the row without cancelling it, as ERPNext's own unreconciling of one entry does."""
	transaction_doc = frappe.get_doc(BANK_TRANSACTION, row)
	for entry in list(transaction_doc.payment_entries):
		if entry.payment_entry == voucher:
			transaction_doc.remove_payment_entry(entry)
	transaction_doc.save()


class RecordUndoTest(ProviderTestCase):
	def recorded(self, row: str) -> tuple[str, str]:
		voucher = by_hand(row)
		with as_user(CLERK):
			done = PROVIDER.record_manual(row, journal(voucher), SHOWN)
		return done["decision"], voucher

	def swept(self, row: str) -> list[int]:
		"""The generations of the row the sweep of the company schedules."""
		scheduled = []
		with mock.patch.object(
			engine, "_enqueue_after_commit", side_effect=lambda *args: scheduled.append(args)
		):
			engine._sweep_company(site_registry.registry(), COMPANY, 100000)
		return [generation for _type, name, generation in scheduled if name == row]

	def test_a_cancelled_voucher_is_recorded_as_undone_and_the_row_returns_to_the_engine(self):
		row = fee_row()
		open_proposal = proposal(row, self.rule)
		decision, voucher = self.recorded(row)
		made = frappe.db.get_value(DECISION, decision, ["canonical_json", "digest"])
		self.assertEqual(self.swept(row), [])
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			engine.reevaluate(BANK_TRANSACTION, row)
		frappe.get_doc("Journal Entry", voucher).cancel()

		with as_user(CLERK):
			done = PROVIDER.record_undo(row, journal(voucher), "  Posted to the wrong account ")
		self.assertEqual(serialisable(done), done)
		self.assertEqual(done, {"ok": True, "decision": decision, "recorded": True})
		stored = frappe.get_doc(DECISION, decision)
		self.assertEqual(
			(stored.undone_by, stored.undo_reason, stored.executed, stored.origin),
			(CLERK, "Posted to the wrong account", 1, "Person"),
		)
		self.assertIsNotNone(stored.undone_at)
		self.assertEqual((stored.canonical_json, stored.digest), made)
		self.assertTrue(decisions.verify(decision)["valid"])
		self.assertEqual(
			decisions.presentation(decision)["status"], {"label": "Done by Hand, Undone", "color": "gray"}
		)

		with as_user(RECONCILER):
			self.assertIsNone(PROVIDER.proposals([row])["rows"][row])
			self.assertEqual(PROVIDER.confirm(open_proposal, "0" * 64)["reason"], "superseded")
		self.assertNotIn(open_proposal, [item.name for item in decisions.open_proposals(COMPANY, limit=1000)])
		listed = reports.automatic_postings(
			{"company": COMPANY, "from_date": add_days(DAY, -1), "to_date": DAY, "postings": 1}
		)[1]
		self.assertNotIn(decision, [line.get("decision") for line in listed])

		self.assertEqual(self.swept(row), [3])
		with as_user(user("manager")), mock.patch.object(engine, "_enqueue_after_commit") as scheduled:
			self.assertEqual(engine.reevaluate(BANK_TRANSACTION, row), {"generation": 3})
		scheduled.assert_called_once_with(BANK_TRANSACTION, row, 3)
		again = engine.evaluate(BANK_TRANSACTION, row, 3)
		self.assertEqual(frappe.db.get_value(DECISION, again, ["generation", "origin"]), (3, "Rule"))
		self.assertIsNone(engine.evaluate(BANK_TRANSACTION, row, 3))
		self.assertEqual(self.swept(row), [])

	def test_a_proposal_after_the_undo_is_open_looked_at_again_and_executed_once(self):
		row = fee_row()
		decision, voucher = self.recorded(row)
		unlink(row, voucher)
		with as_user(CLERK):
			self.assertTrue(PROVIDER.record_undo(row, journal(voucher), "Wrong row")["recorded"])
		later = proposal(row, self.rule)
		self.assertEqual(frappe.db.get_value(DECISION, later, "generation"), 2)
		table = frappe.qb.DocType(DECISION)
		looked_at = engine._open_query(COMPANY, recent=True).select(table.name).run(pluck=True)
		self.assertIn(later, looked_at)
		with as_user(RECONCILER):
			self.assertEqual(PROVIDER.proposals([row])["rows"][row]["decision"], later)
			digest = PROVIDER.proposals([row])["rows"][row]["preview_digest"]
			confirmed = PROVIDER.confirm(later, digest)
		self.assertTrue(confirmed["ok"], confirmed)
		self.assertEqual(self.swept(row), [])
		looked_at = engine._open_query(COMPANY, recent=True).select(table.name).run(pluck=True)
		self.assertNotIn(later, looked_at)
		with as_user(CLERK):
			self.assertEqual(
				PROVIDER.record_undo(row, journal(voucher), "Wrong row"),
				{"ok": True, "decision": decision, "recorded": False},
			)

	def test_a_second_call_records_nothing(self):
		row = fee_row()
		decision, voucher = self.recorded(row)
		unlink(row, voucher)
		with as_user(CLERK):
			first = PROVIDER.record_undo(row, journal(voucher), "Wrong row")
			moment = frappe.db.get_value(DECISION, decision, "undone_at")
			second = PROVIDER.record_undo(row, (journal(voucher)["doctype"], voucher), "Other reason")
		self.assertEqual(
			(first["recorded"], second), (True, {"ok": True, "decision": decision, "recorded": False})
		)
		self.assertEqual(
			frappe.db.get_value(DECISION, decision, ["undone_at", "undo_reason"]), (moment, "Wrong row")
		)

	def test_what_cannot_be_recorded_raises_and_changes_nothing(self):
		row, other = fee_row(), fee_row()
		decision, voucher = self.recorded(row)
		foreign = by_hand(other)
		frappe.get_doc("Journal Entry", foreign).cancel()
		undo = PROVIDER.record_undo
		with as_user(OUTSIDER):
			self.refused(lambda: undo(row, journal(voucher), "Wrong row"), "row_not_found")
		with as_user(CLERK):
			self.refused(lambda: undo(None, journal(voucher), "Wrong row"), "invalid_input")
			self.refused(lambda: undo("ACC-BTN-NONE", journal(voucher), "Wrong row"), "row_not_found")
			self.refused(lambda: undo(row, {"doctype": "Journal Entry"}, "Wrong row"), "result_invalid")
			for reason in (None, "", "   ", 5):
				with self.subTest(reason=reason):
					self.refused(lambda reason=reason: undo(row, journal(voucher), reason), "reason_missing")
			self.refused(
				lambda: undo(row, {"doctype": "No Such Type", "name": voucher}, "Wrong row"),
				"voucher_not_found",
			)
			self.refused(lambda: undo(row, journal(voucher), "Wrong row"), "voucher_still_on_row")
			self.refused(lambda: undo(row, journal(foreign), "Wrong row"), "not_recorded_by_hand")
			self.refused(lambda: undo(row, journal("ACC-JV-NONE"), "Wrong row"), "not_recorded_by_hand")
			with mock.patch.object(
				bankbote, "_may", side_effect=lambda ptype, doctype, name: ptype != "write"
			):
				self.refused(lambda: undo(row, journal(voucher), "Wrong row"), "row_not_writable")
			with mock.patch.object(
				bankbote, "_may", side_effect=lambda ptype, doctype, name: doctype != "Journal Entry"
			):
				self.refused(lambda: undo(row, journal(voucher), "Wrong row"), "voucher_not_found")
		self.assertIsNone(frappe.db.get_value(DECISION, decision, "undone_at"))

	def test_a_failure_lets_the_caller_roll_back_its_own_undo(self):
		row = fee_row()
		decision, voucher = self.recorded(row)
		frappe.db.savepoint("workbench")
		frappe.get_doc("Journal Entry", voucher).cancel()
		with as_user(CLERK):
			self.refused(lambda: PROVIDER.record_undo(row, journal(voucher), ""), "reason_missing")
		frappe.db.rollback(save_point="workbench")
		self.assertEqual(frappe.db.get_value("Journal Entry", voucher, "docstatus"), 1)
		self.assertEqual(transaction_state(row)[0], "Reconciled")
		self.assertIsNone(frappe.db.get_value(DECISION, decision, "undone_at"))


class RuleDraftTest(ProviderTestCase):
	def test_a_draft_from_a_decision_by_hand_tests_what_identifies_the_row(self):
		row = fee_row()
		with as_user(CLERK):
			done = PROVIDER.record_manual(row, journal(by_hand(row)), SHOWN)
			self.assertEqual(PROVIDER.rule_draft(done["decision"])["reason"], "role_missing")
		with as_user(RECONCILER):
			made = PROVIDER.rule_draft(done["decision"])
		self.assertEqual(serialisable(made), made)
		self.assertEqual(sorted(made), ["notes", "ok", "rule"])
		draft = frappe.get_doc("Automation Rule", made["rule"])
		self.assertEqual(
			(draft.docstatus, draft.state, draft.mode, draft.company, draft.action, draft.owner),
			(0, "Draft", "Shadow", COMPANY, "bank.fee", RECONCILER),
		)
		self.assertIn(
			("counterparty_iban", "equals", BANK_IBAN),
			[(condition.fact, condition.operator, condition.value) for condition in draft.conditions],
		)
		self.assertIn(done["decision"], draft.title)

	def test_what_no_draft_is_made_from(self):
		row = fee_row()
		decision = proposal(row, self.rule)
		with as_user(RECONCILER):
			self.assertEqual(PROVIDER.rule_draft(decision)["reason"], "rule_draft_refused")
			self.assertEqual(PROVIDER.rule_draft("not-a-decision")["reason"], "decision_not_found")
			self.assertEqual(PROVIDER.rule_draft(5)["reason"], "invalid_input")
		bare = fee_row("Account fee without a voucher")
		with as_user(CLERK):
			done = PROVIDER.record_manual(bare, journal(by_hand(bare)), SHOWN)
		with (
			as_user(RECONCILER),
			mock.patch.object(decisions, "_suggested_action", return_value=None),
		):
			self.assertEqual(PROVIDER.rule_draft(done["decision"])["reason"], "no_action")


class ChangePreviewTest(ProviderTestCase):
	"""Change shows the text the voucher would get with the values a person typed, before anything is posted."""

	def test_the_remark_with_the_values_a_person_typed(self):
		row = fee_row()
		waiting = proposal(row, self.rule)
		with as_user(RECONCILER):
			typed = decisions.change_preview(waiting, json.dumps({"remark": "Fee {bank_transaction}"}))
			broken = decisions.change_preview(waiting, json.dumps({"remark": "Fee {nothing}"}))
			kept = decisions.change_preview(waiting, "{}")
		self.assertEqual(typed, {"remark": f"Fee {row}", "problem": None})
		self.assertIsNone(broken["remark"])
		self.assertTrue(broken["problem"])
		self.assertTrue(kept["remark"])
		with as_user(user("plain")), self.assertRaises(frappe.PermissionError):
			decisions.change_preview(waiting, "{}")
