"""Proposals from history: for a row no other rule takes, the booking the earlier rows of the same counterparty
received, proposed only, when at least two of them were booked, the last five of them unanimously, none older than
400 days. The same counterparty is the same direction and the first known of its IBAN, its account number and its
name. A row whose counterparty a rule of its own takes, on the stop list, or of an account several parties share,
gets no proposal."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.accounting import history
from automatisierungsbote.packs.accounting.actions.history_proposal import (
	HISTORY_PROPOSAL,
	IBAN_KNOWN,
	TARGET_ALLOWED,
	build_history_proposal,
	iban_known,
)
from automatisierungsbote.packs.accounting.history import (
	ACCOUNT,
	PARTY,
	EarlierBooking,
	HistoryContext,
	Shape,
	Thresholds,
	history_key,
	propose,
	shape_of,
	thresholds,
)
from automatisierungsbote.packs.accounting.plans import Context, SiteInvoice
from automatisierungsbote.packs.accounting.records import InvoiceKind, KnownParty, OpenInvoice
from automatisierungsbote.packs.accounting.results import Code, Status
from automatisierungsbote.packs.accounting.settings import AccountInfo
from automatisierungsbote.tests.accounting_data import ACCOUNTS, COMPANY, DAY, SUPPLIER_IBAN, row
from automatisierungsbote.tests.test_accounting_plans import SETTINGS, SITE

RULE = {"key": "bank.history.ext", "version": 1, "company": COMPANY}
PARAMETERS = {"rule": RULE, "min_history": 2, "window": 5, "max_age_days": 400}
SUPPLIER = Shape(PARTY, "Supplier", "Example Supplies")
OFFICE = Shape(ACCOUNT, account="Office supplies")
OFFICE_INFO = AccountInfo(COMPANY, "Expense", "", False, False)


def booking(days_before: int, shape: Shape | None = SUPPLIER, name: str | None = None) -> EarlierBooking:
	"""An earlier row of the counterparty, booked `days_before` the day of the row."""
	key = name or f"row-{days_before}"
	return EarlierBooking(key, DAY - timedelta(days=days_before), (("Payment Entry", f"PE-{key}"),), shape)


def codes(result) -> list[str]:
	return [item.code.value for item in result.reasons]


class KeyTest(TestCase):
	"""The same counterparty: the IBAN, else the account number, else the name, never a mix."""

	def test_the_first_known_identifier(self):
		self.assertEqual(
			history_key({"bank_party_iban": "de06 1234 5678 0000 0000 05", "bank_party_name": "X"}),
			("iban", SUPPLIER_IBAN),
		)
		self.assertEqual(
			history_key({"bank_party_account_number": " merchant@example.com ", "bank_party_name": "X"}),
			("account_number", "MERCHANT@EXAMPLE.COM"),
		)
		self.assertEqual(
			history_key({"bank_party_name": "  Example   Supplies  LTD "}), ("name", "example supplies ltd")
		)

	def test_no_key(self):
		self.assertIsNone(history_key({}))
		self.assertIsNone(history_key({"bank_party_name": "  "}))
		self.assertIsNone(history_key({"bank_party_iban": "DE00 broken", "bank_party_name": "Example"}))


class ShapeTest(TestCase):
	"""What an earlier booking was: a payment to or from one customer or supplier, or a Bank Entry between the bank and
	one other account; a split, several vouchers or anything else is no shape, so it is never unanimous."""

	def payment(self, **changes) -> dict:
		return {"doctype": "Payment Entry", "party_type": "Supplier", "party": "Example Supplies"} | changes

	def journal(self, *others: dict) -> dict:
		return {"doctype": "Journal Entry", "lines": [{"account": "Giro account", "credit": 1}, *others]}

	def test_a_payment_to_a_party(self):
		self.assertEqual(shape_of([self.payment()], "Giro account"), SUPPLIER)
		self.assertEqual(
			shape_of([self.payment(party_type="Customer", party="C-1")], "Giro account"),
			Shape(PARTY, "Customer", "C-1"),
		)

	def test_a_bank_entry_to_one_account_or_to_a_party(self):
		self.assertEqual(
			shape_of([self.journal({"account": "Office supplies", "debit": 1})], "Giro account"), OFFICE
		)
		self.assertEqual(
			shape_of(
				[
					self.journal(
						{
							"account": "Creditors",
							"debit": 1,
							"party_type": "Supplier",
							"party": "Example Supplies",
						}
					)
				],
				"Giro account",
			),
			SUPPLIER,
		)

	def test_no_shape(self):
		for vouchers in (
			[],
			[self.payment(), self.payment()],
			[self.payment(party_type="Employee")],
			[self.payment(party=None)],
			[self.journal({"account": "A", "debit": 1}, {"account": "B", "debit": 1})],
			[self.journal({"account": "Creditors", "debit": 1, "party_type": "Employee", "party": "E-1"})],
			[
				{
					"doctype": "Journal Entry",
					"lines": [{"account": "A", "debit": 1}, {"account": "B", "credit": 1}],
				}
			],
			[self.journal()],
			[{"doctype": "Sales Invoice"}],
			[None],
		):
			with self.subTest(vouchers=vouchers):
				self.assertIsNone(shape_of(vouchers, "Giro account"))
		self.assertIsNone(shape_of([self.journal({"account": "Office supplies", "debit": 1})], None))


class ThresholdsTest(TestCase):
	def test_the_owners_thresholds_by_default(self):
		self.assertEqual(thresholds({}), Thresholds(2, 5, 400))
		self.assertEqual(
			thresholds({"min_history": 3, "window": "4", "max_age_days": Decimal(30)}), Thresholds(3, 4, 30)
		)

	def test_what_is_refused(self):
		for parameters, setting in (
			({"min_history": 0}, "min_history"),
			({"min_history": 6}, "min_history"),
			({"window": 21}, "window"),
			({"window": 1.5}, "window"),
			({"max_age_days": 0}, "max_age_days"),
			({"max_age_days": 3661}, "max_age_days"),
			({"max_age_days": True}, "max_age_days"),
		):
			with self.subTest(parameters=parameters):
				found = thresholds(parameters)
				self.assertEqual(
					(found.code, dict(found.params)), (Code.SETTING_INVALID, {"setting": setting})
				)


class ProposeTest(TestCase):
	def test_unanimous_over_the_last_five(self):
		earlier = (
			booking(3),
			booking(40),
			booking(70, name="r70"),
			booking(100),
			booking(130),
			booking(160, OFFICE),
		)
		result = propose(DAY, earlier, Thresholds())
		self.assertEqual(result.status, Status.CERTAIN)
		self.assertEqual(result.value.shape, SUPPLIER)
		self.assertEqual(
			[item.bank_transaction for item in result.value.bookings],
			["row-3", "row-40", "r70", "row-100", "row-130"],
		)
		self.assertEqual(codes(result)[0], "history_unanimous")
		self.assertEqual(dict(result.reasons[0].params), {"count": "5", "date": str(DAY - timedelta(days=3))})
		self.assertEqual(codes(result)[1:], ["history_booking"] * 5)
		self.assertEqual(
			dict(result.reasons[1].params),
			{
				"date": str(DAY - timedelta(days=3)),
				"voucher": "PE-row-3",
				"voucher_type": "Payment Entry",
				"row": "row-3",
			},
		)

	def test_two_are_enough_and_one_is_not(self):
		self.assertEqual(propose(DAY, (booking(10), booking(20)), Thresholds()).status, Status.CERTAIN)
		result = propose(DAY, (booking(10),), Thresholds())
		self.assertEqual((result.status, codes(result)), (Status.NOT_CERTAIN, ["history_too_short"]))
		self.assertEqual(dict(result.reasons[0].params), {"count": "1", "needed": "2"})

	def test_one_other_shape_among_the_last_five_is_not_unanimous(self):
		for odd in (OFFICE, None, Shape(PARTY, "Supplier", "Other Supplies")):
			with self.subTest(odd=odd):
				earlier = (booking(3), booking(10, odd), booking(20))
				result = propose(DAY, earlier, Thresholds())
				self.assertEqual(
					(result.status, codes(result)), (Status.NOT_CERTAIN, ["history_not_unanimous"])
				)
				self.assertEqual(dict(result.reasons[0].params), {"count": "3"})

	def test_none_older_than_the_limit_and_none_on_or_after_the_day_of_the_row(self):
		earlier = (booking(10), booking(401), booking(0), booking(-5, OFFICE))
		result = propose(DAY, earlier, Thresholds())
		self.assertEqual(
			(result.status, dict(result.reasons[0].params)),
			(Status.NOT_CERTAIN, {"count": "1", "needed": "2"}),
		)
		self.assertEqual(propose(DAY, (booking(10), booking(400)), Thresholds()).status, Status.CERTAIN)
		self.assertEqual(
			propose(DAY, (booking(10), booking(30)), Thresholds(max_age_days=20)).status, Status.NOT_CERTAIN
		)

	def test_the_window_and_the_minimum_are_the_rules(self):
		earlier = (booking(3), booking(10), booking(20, OFFICE))
		self.assertEqual(propose(DAY, earlier, Thresholds(window=2)).status, Status.CERTAIN)
		self.assertEqual(propose(DAY, earlier[:2], Thresholds(min_history=3)).status, Status.NOT_CERTAIN)

	def test_without_a_date_of_the_row(self):
		result = propose(None, (booking(3), booking(4)), Thresholds())
		self.assertEqual((result.status, codes(result)), (Status.NOT_CERTAIN, ["field_unknown"]))


def history_context(*bookings, **changes) -> HistoryContext:
	base = HistoryContext(("iban", SUPPLIER_IBAN), tuple(bookings), "other", False, ())
	return replace(base, **changes)


def context(found: HistoryContext | None, bank_row=None, **changes) -> Context:
	base = Context(
		bank_row or row(counterparty_iban=SUPPLIER_IBAN, amount=Decimal("-119.00")),
		SITE,
		SETTINGS,
		ACCOUNTS,
		account_types={"Giro account": "Bank"},
		history=found,
	)
	return replace(base, **changes)


def invoice(number: str, amount: str, party: str = "Example Supplies") -> SiteInvoice:
	return SiteInvoice(
		OpenInvoice(
			number, InvoiceKind.PURCHASE, COMPANY, party, Decimal(amount), "EUR", (), DAY - timedelta(days=5)
		),
		f"ACC-PINV-{number}",
	)


class BuildTest(TestCase):
	"""The action: what it proposes, always only proposed, and the rows it leaves alone."""

	def setUp(self):
		self.party = KnownParty("Supplier", "Example Supplies")

	def test_a_payment_to_the_party_of_the_history_allocated_to_its_invoice(self):
		found = history_context(booking(30), booking(60))
		preview = build_history_proposal(
			context(found, parties=(self.party,), invoices=(invoice("INV-1", "119.00"),)), PARAMETERS
		)
		self.assertEqual(
			(preview["action"], preview["status"], preview["proposal_only"]),
			(HISTORY_PROPOSAL, "certain", True),
		)
		voucher = preview["voucher"]
		self.assertEqual(
			(voucher["doctype"], voucher["party_type"], voucher["party"], voucher["payment_type"]),
			("Payment Entry", "Supplier", "Example Supplies", "Pay"),
		)
		self.assertEqual([item["invoice"] for item in voucher["references"]], ["ACC-PINV-INV-1"])
		codes_found = [item["code"] for item in preview["reasons"]]
		self.assertEqual(codes_found[:3], ["history_unanimous", "history_booking", "history_booking"])
		self.assertNotIn("party_from_master_data", codes_found)
		self.assertTrue(preview["checks"][TARGET_ALLOWED]["passed"])
		self.assertEqual(
			preview["history"]["shape"],
			{"kind": "party", "party_type": "Supplier", "party": "Example Supplies", "account": None},
		)
		self.assertEqual(
			[item["bank_transaction"] for item in preview["history"]["bookings"]], ["row-30", "row-60"]
		)

	def test_a_payment_on_account_when_no_invoice_fits(self):
		preview = build_history_proposal(
			context(history_context(booking(30), booking(60)), parties=(self.party,)), PARAMETERS
		)
		self.assertEqual(preview["voucher"]["references"], [])
		self.assertEqual(preview["voucher"]["unallocated_amount"], Decimal("119.00"))

	def test_a_party_that_is_disabled_or_on_hold_is_not_allowed(self):
		for party in (replace(self.party, disabled=True), replace(self.party, payments_on_hold=True)):
			with self.subTest(party=party):
				preview = build_history_proposal(
					context(history_context(booking(30), booking(60)), parties=(party,)), PARAMETERS
				)
				self.assertFalse(preview["checks"][TARGET_ALLOWED]["passed"])
		preview = build_history_proposal(context(history_context(booking(30), booking(60))), PARAMETERS)
		self.assertFalse(preview["checks"][TARGET_ALLOWED]["passed"])

	def test_a_posting_to_the_account_of_the_history(self):
		found = history_context(booking(30, OFFICE), booking(60, OFFICE))
		preview = build_history_proposal(
			context(found, linked_accounts={"Office supplies": OFFICE_INFO}), PARAMETERS
		)
		self.assertEqual((preview["status"], preview["proposal_only"]), ("certain", True))
		lines = [(line["account"], line["debit"], line["credit"]) for line in preview["voucher"]["lines"]]
		self.assertEqual(
			lines,
			[
				("Office supplies", Decimal("119.00"), Decimal(0)),
				("Giro account", Decimal(0), Decimal("119.00")),
			],
		)
		self.assertTrue(preview["checks"][TARGET_ALLOWED]["passed"])

	def test_an_account_the_posting_to_a_fixed_account_may_not_post_to(self):
		found = history_context(booking(30, OFFICE), booking(60, OFFICE))
		for info in (
			AccountInfo(COMPANY, "Liability", "Tax", False, False),
			AccountInfo(COMPANY, "Expense", "", True, False),
			AccountInfo("Other GmbH", "Expense", "", False, False),
			None,
		):
			with self.subTest(info=info):
				linked = {"Office supplies": info} if info else {}
				preview = build_history_proposal(context(found, linked_accounts=linked), PARAMETERS)
				self.assertIsNone(preview["voucher"])
				self.assertFalse(preview["checks"][TARGET_ALLOWED]["passed"])

	def test_rows_it_leaves_alone(self):
		unanimous = (booking(30), booking(60))
		for found, code in (
			(None, "history_no_counterparty"),
			(history_context(*unanimous, key=None), "history_no_counterparty"),
			(history_context(*unanimous, known_as="liability_payee"), "history_counterparty_of_own_rule"),
			(history_context(*unanimous, known_as="own_account"), "history_counterparty_of_own_rule"),
			(history_context(*unanimous, known_as="payment_service"), "history_counterparty_of_own_rule"),
			(history_context(*unanimous, stopped=True), "counterparty_stopped"),
			(
				history_context(*unanimous, master_parties=(("Supplier", "A"), ("Supplier", "B"))),
				"history_shared_identifier",
			),
			(
				history_context(*unanimous, master_parties=(("Supplier", "Other Supplies"),)),
				"history_other_party",
			),
			(history_context(booking(30)), "history_too_short"),
		):
			with self.subTest(code=code):
				preview = build_history_proposal(context(found, parties=(self.party,)), PARAMETERS)
				self.assertEqual((preview["voucher"], preview["proposal_only"]), (None, True))
				self.assertEqual(preview["reasons"][0]["code"], code)

	def test_the_party_the_master_data_name_is_the_party_of_the_history(self):
		found = history_context(booking(30), booking(60), master_parties=(("Supplier", "Example Supplies"),))
		preview = build_history_proposal(context(found, parties=(self.party,)), PARAMETERS)
		self.assertEqual(preview["status"], "certain")

	def test_thresholds_that_are_not_valid(self):
		preview = build_history_proposal(
			context(history_context(booking(30), booking(60))), PARAMETERS | {"window": 0}
		)
		self.assertEqual(
			[(item["code"], item["params"]) for item in preview["reasons"]],
			[("setting_invalid", {"setting": "window"})],
		)


class IbanKnownTest(TestCase):
	"""Bars only automation, which the action never has anyway: it fails when the master data do not carry the row's
	IBAN for the party paid, so that confirming offers to remember it."""

	def test_the_party_paid_and_the_party_of_the_iban(self):
		voucher = {"doctype": "Payment Entry", "party": "Example Supplies"}
		self.assertTrue(iban_known({"counterparty_party": "Example Supplies"}, {"voucher": voucher}).passed)
		failed = iban_known({"counterparty_party": None}, {"voucher": voucher})
		self.assertEqual(
			(failed.passed, failed.reason.code, failed.check),
			(False, "counterparty_iban_not_of_party", IBAN_KNOWN),
		)
		self.assertFalse(iban_known({}, {"voucher": voucher}).passed)

	def test_nothing_to_remember_for_a_posting_to_an_account_or_without_a_voucher(self):
		self.assertTrue(iban_known({}, {"voucher": {"doctype": "Journal Entry"}}).passed)
		self.assertFalse(iban_known({}, {"voucher": None}).passed)


class ModuleTest(TestCase):
	def test_the_module_imports_no_frappe(self):
		self.assertNotIn("frappe", history.__dict__)


class MoreBuildTest(TestCase):
	def test_several_invoices_of_the_amount_leave_the_payment_to_a_person(self):
		found = history_context(booking(30), booking(60))
		preview = build_history_proposal(
			context(
				found,
				parties=(KnownParty("Supplier", "Example Supplies"),),
				invoices=(invoice("INV-1", "119.00"), invoice("INV-2", "119.00")),
			),
			PARAMETERS,
		)
		self.assertEqual((preview["status"], preview["voucher"]), ("not certain", None))
		self.assertIn("several_invoices_fit", [item["code"] for item in preview["reasons"]])
		self.assertTrue(preview["checks"][TARGET_ALLOWED]["passed"])

	def test_a_row_of_a_bank_account_that_is_no_own_account(self):
		found = history_context(booking(30, OFFICE), booking(60, OFFICE))
		preview = build_history_proposal(
			context(
				found, bank_row=row(account="elsewhere"), linked_accounts={"Office supplies": OFFICE_INFO}
			),
			PARAMETERS,
		)
		self.assertIsNone(preview["voucher"])


class SentenceTest(TestCase):
	"""What a person reads: each earlier booking with its voucher and its row linked, and what the company knows a
	counterparty as by its name."""

	def test_an_earlier_booking_links_its_voucher_and_its_row(self):
		from automatisierungsbote.core.display import Reference
		from automatisierungsbote.packs.accounting.views import sentence

		found = sentence(
			"history_booking",
			{
				"date": "2027-01-01",
				"voucher": "ACC-PAY-1",
				"voucher_type": "Payment Entry",
				"row": "ACC-BTN-1",
			},
		)
		self.assertEqual(found.values["voucher"], Reference("ACC-PAY-1", (("Payment Entry", "name"),)))
		self.assertEqual(found.values["row"], Reference("ACC-BTN-1", (("Bank Transaction", "name"),)))
		self.assertEqual(found.values["date"], date(2027, 1, 1))
		bare = sentence("history_booking", {"date": "2027-01-01"})
		self.assertNotIn("voucher", bare.values)

	def test_what_the_company_knows_the_counterparty_as(self):
		from automatisierungsbote.core.display import Term
		from automatisierungsbote.packs.accounting.views import sentence

		found = sentence("history_counterparty_of_own_rule", {"kind": "liability_payee"})
		self.assertEqual(found.values["kind"], Term("Payee of liabilities"))
		self.assertEqual(sentence("history_counterparty_of_own_rule", {"kind": "x"}).values["kind"], "x")


class DeclineTest(TestCase):
	"""Where the history gives nothing to propose, the action declines, so that the row is decided as if its rule had
	not matched and waits for nobody; where the history agrees but no voucher can be made, or a parameter is not
	valid, it does not decline, and a person reads the proposal and why."""

	def test_it_declines_where_the_history_gives_nothing(self):
		from automatisierungsbote.core.results import Reason as CoreReason
		from automatisierungsbote.packs.accounting.actions.history_proposal import declines

		party = (KnownParty("Supplier", "Example Supplies"),)
		for found, code, detail in (
			(None, "history_no_counterparty", ""),
			(history_context(booking(30)), "history_too_short", "count=1; needed=2"),
			(history_context(booking(30), booking(40, OFFICE)), "history_not_unanimous", "count=2"),
			(
				history_context(booking(30), booking(60), known_as="liability_payee"),
				"history_counterparty_of_own_rule",
				"kind=liability_payee",
			),
			(history_context(booking(30), booking(60), stopped=True), "counterparty_stopped", ""),
			(
				history_context(
					booking(30), booking(60), master_parties=(("Supplier", "A"), ("Supplier", "B"))
				),
				"history_shared_identifier",
				"count=2",
			),
			(
				history_context(booking(30), booking(60), master_parties=(("Supplier", "Other"),)),
				"history_other_party",
				"party=Other; party_type=Supplier",
			),
		):
			with self.subTest(code=code):
				preview = build_history_proposal(context(found, parties=party), PARAMETERS)
				self.assertEqual(declines(preview), CoreReason(code, detail))

	def test_it_does_not_decline_a_proposal_or_what_a_person_must_see(self):
		from automatisierungsbote.packs.accounting.actions.history_proposal import declines

		party = (KnownParty("Supplier", "Example Supplies"),)
		unanimous = history_context(booking(30), booking(60))
		for preview in (
			build_history_proposal(context(unanimous, parties=party), PARAMETERS),
			build_history_proposal(
				context(
					unanimous,
					parties=party,
					invoices=(invoice("INV-1", "119.00"), invoice("INV-2", "119.00")),
				),
				PARAMETERS,
			),
			build_history_proposal(context(unanimous, parties=party), PARAMETERS | {"window": 0}),
			{"status": "not certain", "voucher": None, "reasons": []},
			{"status": "not certain", "voucher": None, "reasons": "x"},
		):
			with self.subTest(preview=preview.get("reasons")):
				self.assertIsNone(declines(preview))

	def test_the_action_declares_it_with_the_sentences_of_its_reasons(self):
		from automatisierungsbote.core.registry import build
		from automatisierungsbote.packs import PACKS

		action = build(PACKS).action(HISTORY_PROPOSAL)
		self.assertTrue(action.fallback)
		self.assertIsNotNone(action.declines)
		sentence = action.explain_decline("history_too_short", "count=1; needed=2")
		self.assertEqual(sentence.values["count"], "1")
