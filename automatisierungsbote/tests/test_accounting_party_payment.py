"""The action `bank.party_payment`: the preview of a payment to or from the party of the counterparty's account,
its parameters, the checks it brings and the vouchers that suggest it."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.canonical import canonical_json, freeze
from automatisierungsbote.packs.accounting.actions.party_payment import (
	ACTION,
	build_party_payment,
	invoice_window,
	party_active,
	party_of_master_data,
	payment_window,
	with_counterparty,
)
from automatisierungsbote.packs.accounting.checks import CHECKS, CLASSES, CheckClass
from automatisierungsbote.packs.accounting.parties import PaymentWindow
from automatisierungsbote.packs.accounting.plans import SiteInvoice
from automatisierungsbote.packs.accounting.records import InvoiceKind, KnownParty, OpenInvoice
from automatisierungsbote.packs.accounting.results import Code, reason
from automatisierungsbote.tests.accounting_data import COMPANY, DAY, SUPPLIER_IBAN, row
from automatisierungsbote.tests.test_accounting_plans import PARAMETERS, SETTINGS, context

SUPPLIER = KnownParty("Supplier", "Supplier One")
BILL = OpenInvoice(
	"INV 77/2026",
	InvoiceKind.PURCHASE,
	COMPANY,
	"Supplier One",
	Decimal("59.50"),
	"EUR",
	posting_date=DAY - timedelta(days=5),
)
BILL_2 = replace(BILL, number="INV 78/2026", outstanding=Decimal("40.50"))
INVOICES = (SiteInvoice(BILL, "ACC-PINV-2027-00077"), SiteInvoice(BILL_2, "ACC-PINV-2027-00078"))
PAYMENT = row(amount=Decimal("-100.00"), counterparty_iban=SUPPLIER_IBAN, text="INV 77/2026 INV 78/2026")
FACTS = {"counterparty_party": "Supplier One", "counterparty_party_count": 1}


def build(payment=PAYMENT, parties=(SUPPLIER,), invoices=INVOICES, **parameters):
	return build_party_payment(
		context(
			payment,
			invoices=invoices,
			parties=parties,
			settings=replace(SETTINGS, purchase_invoice_pattern=None),
		),
		PARAMETERS | parameters,
	)


def outcome(result):
	return result.passed, result.reason.code


class PartyPaymentPreviewTest(TestCase):
	def test_a_payment_of_two_named_invoices(self):
		preview = build()
		self.assertEqual((preview["status"], preview["proposal_only"]), ("certain", False))
		voucher = preview["voucher"]
		self.assertEqual(
			{key: voucher[key] for key in ("doctype", "payment_type", "party_type", "party", "posting_date")},
			{
				"doctype": "Payment Entry",
				"payment_type": "Pay",
				"party_type": "Supplier",
				"party": "Supplier One",
				"posting_date": DAY,
			},
		)
		self.assertEqual(
			voucher["references"],
			[
				{
					"invoice_doctype": "Purchase Invoice",
					"invoice": "ACC-PINV-2027-00077",
					"allocated_amount": Decimal("59.50"),
					"outstanding": Decimal("59.50"),
					"posting_date": DAY - timedelta(days=5),
				},
				{
					"invoice_doctype": "Purchase Invoice",
					"invoice": "ACC-PINV-2027-00078",
					"allocated_amount": Decimal("40.50"),
					"outstanding": Decimal("40.50"),
					"posting_date": DAY - timedelta(days=5),
				},
			],
		)
		self.assertEqual(
			(voucher["paid_amount"], voucher["unallocated_amount"], voucher["bank_ledger_account"]),
			(Decimal("100.00"), Decimal(0), "Giro account"),
		)
		self.assertEqual((voucher["reference_no"], voucher["bank_transaction"]), ("row-1", "row-1"))
		self.assertEqual(
			preview["parties"],
			[
				{
					"party_type": "Supplier",
					"party": "Supplier One",
					"disabled": False,
					"frozen": False,
					"payments_on_hold": False,
				}
			],
		)
		self.assertEqual(preview["window"], {"invoice_after_payment": 31, "payment_after_invoice": None})
		frozen = freeze(with_counterparty(preview, FACTS))
		for check in (*CHECKS, *ACTION.checks):
			with self.subTest(check=check.name):
				evaluate = check.evaluate
				self.assertTrue(evaluate(FACTS, frozen).passed, evaluate(FACTS, frozen))
		canonical_json(preview)

	def test_the_remark_names_the_invoices(self):
		preview = build(remark="Paid {invoice}")
		self.assertEqual(preview["voucher"]["remarks"], "Paid ACC-PINV-2027-00077, ACC-PINV-2027-00078")
		on_account = build(replace(PAYMENT, text=None), allow_on_account=True, remark="Paid {invoice}.")
		self.assertEqual(on_account["voucher"]["remarks"], "Paid .")
		self.assertEqual(build(remark="{nothing}")["reasons"][-1]["code"], "setting_invalid")

	def test_a_payment_on_account_waits_unless_the_rule_allows_it(self):
		unnamed = replace(PAYMENT, amount=Decimal("-12.34"), text=None)
		waiting = build(unnamed)
		self.assertEqual((waiting["status"], waiting["voucher"]), ("not certain", None))
		self.assertEqual(waiting["reasons"][-1]["code"], "payment_on_account")
		allowed = build(unnamed, allow_on_account=True)
		self.assertEqual(
			(allowed["status"], allowed["voucher"]["references"], allowed["voucher"]["unallocated_amount"]),
			("certain", [], Decimal("12.34")),
		)
		balances = next(check for check in CHECKS if check.name == "bank.voucher_balances")
		self.assertTrue(invoice_window({}, freeze(allowed)).passed)
		self.assertTrue(balances.evaluate({}, freeze(allowed)).passed)

	def test_a_receipt_from_a_customer(self):
		customer = KnownParty("Customer", "Customer One")
		sale = OpenInvoice(
			"ACC-SINV-2027-00015",
			InvoiceKind.SALES,
			COMPANY,
			"Customer One",
			Decimal("238.00"),
			"EUR",
			posting_date=DAY,
		)
		preview = build(
			row(amount=Decimal("238.00"), text=None),
			parties=(customer,),
			invoices=(SiteInvoice(sale, "ACC-SINV-2027-00015"),),
		)
		self.assertEqual(
			(
				preview["status"],
				preview["voucher"]["payment_type"],
				preview["voucher"]["references"][0]["invoice_doctype"],
			),
			("certain", "Receive", "Sales Invoice"),
		)

	def test_a_payment_to_one_of_several_parties_of_an_account_is_only_proposed(self):
		other = KnownParty("Supplier", "Supplier Two")
		preview = build(replace(PAYMENT, amount=Decimal("-59.50"), text=None), parties=(SUPPLIER, other))
		self.assertEqual((preview["status"], preview["proposal_only"]), ("certain", True))
		self.assertEqual(len(preview["parties"]), 2)

	def test_an_invoice_told_apart_only_by_the_month_of_the_row_is_only_proposed(self):
		december = replace(BILL, number="INV 70/2026", posting_date=date(2026, 12, 11))
		invoices = (SiteInvoice(BILL, "A"), SiteInvoice(december, "B"))
		preview = build(replace(PAYMENT, amount=Decimal("-59.50"), text=None), invoices=invoices)
		self.assertEqual((preview["status"], preview["proposal_only"]), ("certain", True))
		named = build(replace(PAYMENT, amount=Decimal("-59.50"), text="12/2026"), invoices=invoices)
		self.assertEqual((named["voucher"]["references"][0]["invoice"], named["proposal_only"]), ("B", False))
		phrases = build(
			replace(PAYMENT, amount=Decimal("-59.50"), text="Abo Monat"),
			invoices=invoices,
			period_phrases=["Abo Monat"],
		)
		self.assertEqual(phrases["proposal_only"], False)
		last = build(
			replace(PAYMENT, amount=Decimal("-59.50"), text="Abo Vormonat"),
			invoices=invoices,
			last_month_phrases=["Abo Vormonat"],
		)
		self.assertEqual((last["voucher"]["references"][0]["invoice"], last["proposal_only"]), ("B", False))

	def test_parameters_that_are_not_valid_decide_nothing(self):
		for parameters in (
			{"max_days_invoice_after_payment": Decimal("1.5")},
			{"max_days_invoice_after_payment": -1},
			{"max_days_invoice_after_payment": True},
			{"max_days_invoice_after_payment": 4000},
			{"max_days_payment_after_invoice": "ten"},
		):
			with self.subTest(parameters=parameters):
				preview = build(**parameters)
				self.assertEqual((preview["status"], preview["window"]), ("not certain", None))
				self.assertEqual(preview["reasons"][-1]["code"], "setting_invalid")
		self.assertEqual(
			payment_window(
				{"max_days_invoice_after_payment": Decimal(5), "max_days_payment_after_invoice": 10}
			),
			PaymentWindow(5, 10),
		)
		self.assertEqual(payment_window({"max_days_payment_after_invoice": 0}), PaymentWindow(31, 0))

	def test_without_the_ledger_account_of_the_bank_nothing_is_posted(self):
		preview = build_party_payment(
			context(PAYMENT, invoices=INVOICES, parties=(SUPPLIER,), own_accounts=()), PARAMETERS
		)
		self.assertEqual(
			(preview["status"], preview["reasons"][-1]["code"]), ("not certain", "setting_invalid")
		)

	def test_a_row_without_parties_is_no_case(self):
		preview = build(parties=())
		self.assertEqual((preview["status"], preview["parties"]), ("not applicable", []))


class PartyChecksTest(TestCase):
	def setUp(self):
		self.preview = build()

	def with_party(self, **status):
		return self.preview | {"parties": [self.preview["parties"][0] | status]}

	def test_the_party_paid_is_enabled_and_not_on_hold(self):
		self.assertEqual(outcome(party_active({}, self.preview)), (True, "party_active"))
		for key, code in (
			("disabled", "party_disabled"),
			("frozen", "party_frozen"),
			("payments_on_hold", "party_on_hold"),
		):
			with self.subTest(key=key):
				self.assertEqual(outcome(party_active({}, self.with_party(**{key: True}))), (False, code))
		self.assertEqual(
			outcome(party_active({}, self.preview | {"parties": "x"})), (False, "party_not_of_master_data")
		)
		self.assertEqual(outcome(party_active({}, {})), (False, "field_unknown"))

	def test_the_parties_are_those_of_the_master_data(self):
		"""The check reads the facts the preview was built on from the preview, because `execute` checks a preview
		without facts; it then reads the master data once more on the site."""
		self.assertEqual(
			outcome(party_of_master_data({}, with_counterparty(self.preview, FACTS))),
			(True, "party_of_master_data"),
		)
		cases = {
			"another party": {"counterparty_party": "Supplier Two", "counterparty_party_count": 1},
			"more parties": {"counterparty_party": None, "counterparty_party_count": Decimal(2)},
			"none": {"counterparty_party": None, "counterparty_party_count": 0},
		}
		for name, facts in cases.items():
			with self.subTest(name):
				preview = with_counterparty(self.preview, facts)
				self.assertEqual(
					outcome(party_of_master_data({}, preview)), (False, "party_not_of_master_data")
				)
		for count in (None, True, "1", Decimal("1.5")):
			with self.subTest(count=count):
				preview = with_counterparty(self.preview, {"counterparty_party_count": count})
				self.assertEqual(outcome(party_of_master_data({}, preview)), (False, "field_unknown"))
		self.assertEqual(outcome(party_of_master_data(FACTS, self.preview)), (False, "field_unknown"))
		self.assertEqual(
			with_counterparty(self.preview, {"counterparty_party_count": Decimal(2)})["counterparty"],
			{"party": None, "count": 2},
		)

	def test_the_invoices_lie_within_the_window(self):
		self.assertEqual(outcome(invoice_window({}, self.preview)), (True, "invoices_within_window"))
		voucher = self.preview["voucher"]
		late = [voucher["references"][0] | {"posting_date": DAY + timedelta(days=32)}]
		early = [voucher["references"][0] | {"posting_date": DAY - timedelta(days=11)}]
		narrow = {"invoice_after_payment": 31, "payment_after_invoice": 10}
		cases = {
			"after the window": (late, self.preview["window"]),
			"before the window": (early, narrow),
			"without a date": ([{"invoice": "A"}], self.preview["window"]),
			"not a reference": (["A"], self.preview["window"]),
			"a window that cannot be read": (voucher["references"], {"invoice_after_payment": "31"}),
		}
		for name, (references, window) in cases.items():
			with self.subTest(name):
				preview = self.preview | {"voucher": voucher | {"references": references}, "window": window}
				self.assertEqual(outcome(invoice_window({}, preview)), (False, "invoice_outside_window"))
		self.assertEqual(
			invoice_window({}, self.preview | {"window": narrow}).reason.code, "invoices_within_window"
		)
		self.assertEqual(
			outcome(invoice_window({}, self.preview | {"window": None})), (False, "field_unknown")
		)
		for broken in ({"posting_date": None}, {"references": None}):
			with self.subTest(broken=broken):
				preview = self.preview | {"voucher": voucher | broken}
				self.assertEqual(outcome(invoice_window({}, preview)), (False, "field_unknown"))

	def test_the_checks_are_declared_with_the_action(self):
		self.assertEqual(
			[(check.name, CLASSES[check.name]) for check in ACTION.checks],
			[
				("bank.party_active", CheckClass.BOOKS),
				("bank.party_of_master_data", CheckClass.BOOKS),
				("bank.invoice_window", CheckClass.BOOKS),
			],
		)


class SuggestionTest(TestCase):
	def test_a_payment_entry_of_the_party_of_the_counterparty_suggests_the_action(self):
		voucher = {"doctype": "Payment Entry", "party_type": "Supplier", "party": "Supplier One"}
		self.assertTrue(ACTION.suggests(voucher | {"counterparty_party": "Supplier One"}, SETTINGS, None))
		for other in (
			{"counterparty_party": "Supplier Two"},
			{"counterparty_party": None},
			{"party_type": "Employee", "counterparty_party": "Supplier One"},
			{"doctype": "Journal Entry", "counterparty_party": "Supplier One"},
		):
			with self.subTest(other=other):
				self.assertFalse(ACTION.suggests(voucher | other, SETTINGS, None))


class ReasonsTest(TestCase):
	def test_the_reason_of_a_parameter_names_it(self):
		self.assertEqual(
			payment_window({"max_days_payment_after_invoice": -2}),
			reason(Code.SETTING_INVALID, setting="max_days_payment_after_invoice"),
		)
