"""The values of interface 1 to the reconciliation workbench of Bankbote, without a bench: the description of the
provider, a refusal, the names of the rows a call may ask for, what a person may do with a proposal, and a proposal
as the workbench reads it, built from the presentation of the decision."""

import json
from unittest import TestCase

from automatisierungsbote import messages
from automatisierungsbote.core.results import Reason
from automatisierungsbote.core.rules import RuleRef
from automatisierungsbote.integrations import contract
from automatisierungsbote.tests.test_presentation import (
	FACTS,
	MODE_PROPOSAL,
	REGISTRY,
	RULE,
	fee_checks,
	fee_preview,
	shown,
	stored,
)


def cell(text: str) -> dict:
	return {"text": text, "link": None, "amount": False}


PRESENTED = {
	"status": {"label": "Open Proposal", "color": "orange"},
	"headline": ["Withdrawal of 7.50 EUR on 2027-01-11", "Proposed: bank fee"],
	"document": {"link": {"doctype": "Bank Transaction", "name": "row-1"}, "rows": [], "unknown": ""},
	"proposal": {
		"title": "Proposed voucher",
		"voucher": {
			"title": "Bank Entry",
			"link": None,
			"rows": [{"label": "Posting Date", "value": cell("2027-01-11")}],
			"lines": [
				{
					"account": cell("Bank fees"),
					"debit": cell("7.50"),
					"credit": cell(""),
					"party": cell(""),
				},
				{"account": cell("Giro"), "debit": cell(""), "credit": cell("7.50"), "party": cell("")},
			],
			"totals": {"debit": cell("7.50"), "credit": cell("7.50")},
			"remark": "Bank fee",
		},
		"no_voucher": "",
		"why": ["The text names a fee."],
		"why_parts": [[{"text": "The text names a fee.", "link": None}]],
		"why_states": ["passed"],
	},
	"checks": {
		"failed": [{"name": "bank.cap", "title": "Cap", "text": "Above the cap.", "parts": []}],
		"not_evaluated": [],
		"passed": [{"name": "bank.open", "title": "Open period", "text": "The period is open.", "parts": []}],
		"passed_summary": "1 check passed",
	},
	"happened": [
		{"text": "The rule runs in the mode Proposal, so a person confirms.", "link": None},
		{"text": "Rule:", "link": {"doctype": "Automation Rule", "name": "bank.fee-1", "label": "Fees"}},
	],
	"comparison": None,
	"parameters": [],
}


class DescriptionTest(TestCase):
	def test_the_provider_names_the_app_its_version_and_the_interface(self):
		self.assertEqual(
			contract.description("0.3.1"),
			{
				"app": "automatisierungsbote",
				"version": "0.3.1",
				"interface": 1,
				"functions": [
					"confirm",
					"describe",
					"proposals",
					"record_manual",
					"record_undo",
					"reject",
					"rule_draft",
				],
			},
		)
		self.assertEqual((contract.INTERFACE, contract.ROW_LIMIT), (1, 200))


class RefusalTest(TestCase):
	def test_a_refusal_has_its_code_and_sentence(self):
		self.assertEqual(
			contract.refusal("role_missing", "Ask for the role."),
			{"ok": False, "reason": "role_missing", "message": "Ask for the role."},
		)

	def test_every_code_has_a_sentence_and_every_sentence_says_what_to_do(self):
		self.assertEqual(sorted(messages.PROVIDER_REFUSALS), sorted(contract.REASONS))
		for code, text in messages.PROVIDER_REFUSALS.items():
			with self.subTest(code=code):
				self.assertRegex(code, r"^[a-z]+(_[a-z]+)*$")
				self.assertIn(":", text, "what is wrong, then what to do")

	def test_the_refusal_without_a_role_names_the_roles_that_handle_proposals(self):
		text = messages.PROVIDER_REFUSALS["role_missing"]
		self.assertIn("Automatisierungsbote Reviewer", text)
		self.assertIn("Automatisierungsbote Manager", text)

	def test_undoing_a_booking_by_hand_has_its_own_codes(self):
		self.assertLessEqual({"voucher_still_on_row", "not_recorded_by_hand"}, contract.REASONS)
		self.assertIn("undo", messages.PROVIDER_REFUSALS["reason_missing"])


class RowsTest(TestCase):
	def test_the_names_of_the_rows_once_each_in_their_order(self):
		self.assertEqual(contract.row_names(["b", "a", "b"]), (["b", "a"], None))
		self.assertEqual(contract.row_names(("a",)), (["a"], None))
		self.assertEqual(contract.row_names([]), ([], None))
		self.assertEqual(contract.row_names(["r"] * contract.ROW_LIMIT)[1], None)

	def test_more_than_the_limit_or_anything_but_names_is_refused(self):
		self.assertEqual(contract.row_names(["r"] * (contract.ROW_LIMIT + 1)), ([], "too_many_rows"))
		for value in (None, "row-1", ["row-1", 2], [" "], {"row-1": 1}):
			with self.subTest(value=value):
				self.assertEqual(contract.row_names(value), ([], "invalid_input"))


class PermissionTest(TestCase):
	def test_what_a_person_may_do_and_why_not(self):
		self.assertEqual(contract.permission(None, None), {"allowed": True, "reason": None, "message": None})
		self.assertEqual(
			contract.permission("role_missing", "Ask for the role."),
			{"allowed": False, "reason": "role_missing", "message": "Ask for the role."},
		)


class ProposalViewTest(TestCase):
	def test_a_proposal_as_the_workbench_reads_it(self):
		view = contract.proposal_view(PRESENTED)
		self.assertEqual(
			view,
			{
				"headline": ["Withdrawal of 7.50 EUR on 2027-01-11", "Proposed: bank fee"],
				"voucher": {
					"title": "Bank Entry",
					"rows": [{"label": "Posting Date", "value": "2027-01-11"}],
					"lines": [
						{"account": "Bank fees", "debit": "7.50", "credit": "", "party": ""},
						{"account": "Giro", "debit": "", "credit": "7.50", "party": ""},
					],
					"totals": {"debit": "7.50", "credit": "7.50"},
					"remark": "Bank fee",
				},
				"no_voucher": "",
				"reasons": ["The text names a fee."],
				"reason_items": [{"text": "The text names a fee.", "state": "passed"}],
				"notes": ["The rule runs in the mode Proposal, so a person confirms."],
				"checks": {
					"failed": [{"name": "bank.cap", "title": "Cap", "text": "Above the cap."}],
					"not_evaluated": [],
					"passed": [{"name": "bank.open", "title": "Open period", "text": "The period is open."}],
				},
			},
		)
		self.assertEqual(json.loads(json.dumps(view)), view)

	def test_a_proposal_without_a_voucher_or_totals(self):
		presented = PRESENTED | {
			"proposal": PRESENTED["proposal"] | {"voucher": None, "no_voucher": "The row is reconciled."}
		}
		view = contract.proposal_view(presented)
		self.assertEqual((view["voucher"], view["no_voucher"]), (None, "The row is reconciled."))
		line = {"account": cell("Giro"), "debit": None, "credit": cell("7.50"), "party": {"text": None}}
		voucher = PRESENTED["proposal"]["voucher"] | {"totals": None, "remark": None, "lines": [line]}
		view = contract.proposal_view(PRESENTED | {"proposal": PRESENTED["proposal"] | {"voucher": voucher}})
		self.assertEqual((view["voucher"]["totals"], view["voucher"]["remark"]), (None, ""))
		self.assertEqual(
			view["voucher"]["lines"], [{"account": "Giro", "debit": "", "credit": "7.50", "party": ""}]
		)


class RuleViewTest(TestCase):
	def test_the_rule_version_a_proposal_rests_on(self):
		self.assertEqual(
			contract.rule_view({"name": "bank.fee-v2", "key": "bank.fee", "version": 2, "title": "Fees"}),
			{"name": "bank.fee-v2", "key": "bank.fee", "version": 2, "title": "Fees"},
		)

	def test_a_proposal_on_several_rules_names_none(self):
		self.assertEqual(contract.rule_view(None), {"name": "", "key": "", "version": 0, "title": ""})
		self.assertEqual(
			contract.rule_view({"name": None, "key": None, "version": None, "title": None}),
			{"name": "", "key": "", "version": 0, "title": ""},
		)

	def test_a_rule_whose_document_is_gone_keeps_what_the_decision_stored(self):
		self.assertEqual(
			contract.rule_view({"name": "bank.gone-v3", "key": "bank.gone", "version": 3}),
			{"name": "bank.gone-v3", "key": "bank.gone", "version": 3, "title": ""},
		)
		self.assertEqual(contract.rule_view({"version": True})["version"], 0)


class ConfirmReasonTest(TestCase):
	def test_why_a_person_may_not_confirm_a_proposal(self):
		self.assertEqual(
			contract.confirm_reason(reviewing=False, problem=None, released=True), "role_missing"
		)
		self.assertEqual(
			contract.confirm_reason(reviewing=True, problem="no_single_rule", released=False),
			"no_single_rule",
		)
		self.assertEqual(
			contract.confirm_reason(reviewing=True, problem=None, released=False), "rule_not_released"
		)
		self.assertIsNone(contract.confirm_reason(reviewing=True, problem=None, released=True))


class NotShownTest(TestCase):
	def test_a_proposal_that_cannot_be_shown_keeps_the_shape_of_a_proposal(self):
		item = contract.not_shown("AD-1", "row-1", "The proposal of decision AD-1 cannot be shown: open it.")
		self.assertEqual(sorted(item), sorted(contract.PROPOSAL_KEYS))
		self.assertEqual(json.loads(json.dumps(item)), item)
		self.assertEqual(
			{key: item[key] for key in ("decision", "bank_transaction", "generation", "shown")},
			{"decision": "AD-1", "bank_transaction": "row-1", "generation": 0, "shown": False},
		)
		self.assertEqual(item["rule"], contract.rule_view(None))
		self.assertIsNone(item["preview_digest"])
		self.assertEqual(item["headline"], ["The proposal of decision AD-1 cannot be shown: open it.", ""])
		self.assertEqual((item["voucher"], item["no_voucher"]), (None, item["headline"][0]))
		self.assertEqual((item["reasons"], item["reason_items"], item["notes"]), ([], [], []))
		self.assertEqual(item["checks"], {"failed": [], "not_evaluated": [], "passed": []})
		closed = {
			"allowed": False,
			"reason": "proposal_not_shown",
			"message": "The proposal of decision AD-1 cannot be shown: open it.",
		}
		self.assertEqual(item["actions"], {"confirm": closed, "reject": closed})
		self.assertIn("proposal_not_shown", contract.REASONS)
		self.assertIn("{0}", messages.PROVIDER_REFUSALS["proposal_not_shown"])


class ProposalOfEveryDecisionTest(TestCase):
	"""The readable form of each kind of open proposal, as the workbench reads it: a proposal on several rules, of a
	fallback that yielded, with a failed check that offers a remedy, of an action no longer registered, and of stored
	values that do not read."""

	def view(self, fields_and_checks, **circumstances) -> dict:
		view = contract.proposal_view(shown(fields_and_checks, **circumstances))
		self.assertEqual(json.loads(json.dumps(view)), view)
		self.assertEqual(len(view["headline"]), 2)
		return view

	def test_each_kind_of_proposal_reads(self):
		preview = fee_preview()
		several = self.view(
			stored(
				None,
				rules=(RULE, RuleRef("bank.other", 1, "b" * 64)),
				reasons=(Reason("several_rules_match", "bank.fees v2, bank.other v1"),),
			)
		)
		self.assertEqual(several["voucher"], None)
		self.assertIn("Several rules match", several["headline"][1])
		yielded = self.view(
			stored(
				preview,
				checks=fee_checks(preview),
				reasons=(Reason("fallback_yields", "bank.history.ext v1"), *MODE_PROPOSAL),
			),
			action="bank.fee",
		)
		self.assertTrue(any("yields" in note for note in yielded["notes"]))
		failed = REGISTRY.check("bank.counterparty_of_party").evaluate(FACTS, preview)
		remedied = self.view(stored(preview, checks=(*fee_checks(preview), failed)), action="bank.fee")
		self.assertEqual(
			[item["name"] for item in remedied["checks"]["failed"]], ["bank.counterparty_of_party"]
		)
		self.assertEqual(self.view(stored(preview), action="bank.gone")["headline"][1], "Proposed: bank.gone")
		fields, checks = stored(preview)
		self.assertIsNone(self.view((fields | {"preview": "{no json"}, checks), action="bank.fee")["voucher"])
