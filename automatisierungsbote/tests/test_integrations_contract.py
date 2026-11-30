"""The values of interface 1 to the reconciliation workbench of Bankbote, without a bench: the description of the
provider, a refusal, the names of the rows a call may ask for, what a person may do with a proposal, and a proposal
as the workbench reads it, built from the presentation of the decision."""

import json
from unittest import TestCase

from automatisierungsbote import messages
from automatisierungsbote.integrations import contract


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
