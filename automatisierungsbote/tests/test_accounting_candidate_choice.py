"""The action `bank.candidate_choice`: the booking of the candidate a model chose, built by the existing actions, with
their checks; none, an answer the list does not have and the proposal of the rules book nothing."""

import json
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.results import Agreement
from automatisierungsbote.packs import accounting
from automatisierungsbote.packs.accounting import candidates
from automatisierungsbote.packs.accounting.actions import ACTIONS, PARAMETERS
from automatisierungsbote.packs.accounting.actions.candidate_choice import (
	ACTION,
	CANDIDATE_CHOICE,
	CHOICE,
	IBAN_KNOWN,
	NOT_OTHER_PARTY,
	TARGET_ALLOWED,
	booked_account,
	booked_party,
	build_candidate_choice,
	choice_of,
	iban_known,
	kind_of,
	not_other_party,
	with_choice,
	with_other_parties,
)
from automatisierungsbote.packs.accounting.actions.invoice_payment import build_invoice_payment
from automatisierungsbote.packs.accounting.actions.party_payment import build_party_payment
from automatisierungsbote.packs.accounting.checks import CLASSES, CheckClass
from automatisierungsbote.packs.accounting.comparison import (
	InvoiceReference,
	Settlement,
	Voucher,
	compare_settlement,
)
from automatisierungsbote.packs.accounting.plans import SiteInvoice
from automatisierungsbote.packs.accounting.records import BankRow, InvoiceKind, KnownParty, OpenInvoice
from automatisierungsbote.packs.accounting.settings import AccountInfo
from automatisierungsbote.tests.accounting_data import COMPANY, DAY, SUPPLIER_IBAN, row
from automatisierungsbote.tests.test_accounting_plans import RULE, SETTINGS, context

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
SALE = OpenInvoice(
	"ACC-SINV-2027-00001",
	InvoiceKind.SALES,
	COMPANY,
	"Customer One",
	Decimal("59.50"),
	"EUR",
	posting_date=DAY - timedelta(days=5),
)
INVOICES = (
	SiteInvoice(BILL, "ACC-PINV-2027-00077"),
	SiteInvoice(BILL_2, "ACC-PINV-2027-00078"),
	SiteInvoice(SALE, "ACC-SINV-2027-00001"),
)
PAYMENT = row(amount=Decimal("-59.50"), counterparty_iban=SUPPLIER_IBAN, text="No number in this text")
NAMED = replace(PAYMENT, text="INV 77/2026")
PARAMETERS_OF_RULE = {"rule": RULE | {"answer_as": "choice"}}
OFFICE = AccountInfo(COMPANY, "Expense", "", False, False)


def invoice_entry(number: int = 1, document="ACC-PINV-2027-00077", party="Supplier One") -> dict:
	return {
		"n": number,
		"type": "purchase_invoice",
		"invoice": "INV 77/2026",
		"document": document,
		"party": party,
		"reasons": ["amount_equals_row"],
	}


def party_entry(number: int = 2, party_type="Supplier", party="Supplier One") -> dict:
	return {
		"n": number,
		"type": "supplier_party" if party_type == "Supplier" else "customer_party",
		"party_type": party_type,
		"party": party,
		"reasons": ["party_owns_counterparty_account"],
	}


def earlier_entry(number: int = 3, **shape) -> dict:
	return {
		"n": number,
		"type": "earlier_booking",
		"booking": "x",
		"shape": shape or {"kind": "party", "party_type": "Supplier", "party": "Supplier One"},
		"times": 3,
		"reasons": ["same_counterparty_key"],
	}


PROPOSAL = {"n": 4, "type": "rule_engine_proposal", "rule": "bank.history.ext", "booking": "x"}


def chosen(entry, answer=None) -> dict:
	return {CHOICE: {"answer": answer or str(entry["n"]), "entry": entry}}


def build(entry, bank_row=PAYMENT, invoices=INVOICES, parties=(SUPPLIER,), parameters=None, **changes):
	return build_candidate_choice(
		context(bank_row, invoices=invoices, parties=parties, **changes),
		(parameters or PARAMETERS_OF_RULE) | chosen(entry),
	)


def codes(preview) -> list[str]:
	return [item["code"] for item in preview["reasons"]]


class ChoiceOfTest(TestCase):
	"""What the site hands the build: the answer of the model and the entry of the list it names."""

	def facts(self, answer):
		found = candidates.build(
			payment_row(),
			invoices=[
				candidates.InvoiceRecord(
					"ACC-PINV-2027-00077",
					InvoiceKind.PURCHASE,
					"INV 77/2026",
					"Supplier One",
					"Supplier One",
					DAY - timedelta(days=5),
					None,
					Decimal("59.50"),
					Decimal("59.50"),
					"EUR",
				)
			],
		)
		return candidates.facts(found) | {"choice": answer}

	def test_an_option_of_the_list_is_given_with_its_entry(self):
		found = choice_of(self.facts("1"), PARAMETERS_OF_RULE)
		self.assertEqual(found["answer"], "1")
		self.assertEqual(found["entry"]["document"], "ACC-PINV-2027-00077")

	def test_none_has_no_entry(self):
		self.assertEqual(choice_of(self.facts("none"), PARAMETERS_OF_RULE), {"answer": "none", "entry": None})

	def test_an_option_the_list_does_not_have_has_no_entry(self):
		self.assertEqual(choice_of(self.facts("9"), PARAMETERS_OF_RULE), {"answer": "9", "entry": None})

	def test_without_an_answer_or_a_name_for_it(self):
		facts = self.facts("1")
		del facts["choice"]
		self.assertEqual(choice_of(facts, PARAMETERS_OF_RULE), {"answer": None, "entry": None})
		for parameters in ({}, {"rule": {}}, {"rule": {"answer_as": 3}}, {"rule": "x"}):
			with self.subTest(parameters=parameters):
				self.assertEqual(choice_of(self.facts("1"), parameters), {"answer": None, "entry": None})
		self.assertEqual(choice_of(self.facts(3), PARAMETERS_OF_RULE), {"answer": None, "entry": None})

	def test_the_parameters_carry_the_choice_under_its_key(self):
		found = with_choice(self.facts("1"), PARAMETERS_OF_RULE)
		self.assertEqual(found[CHOICE]["answer"], "1")
		self.assertEqual(found["rule"], PARAMETERS_OF_RULE["rule"])


def payment_row():
	return BankRow(
		key="BT-1",
		account="Giro",
		company=COMPANY,
		booking_date=DAY,
		withdrawal=Decimal("59.50"),
		deposit=Decimal(0),
		currency="EUR",
		text="x",
	)


class KindTest(TestCase):
	def test_what_an_entry_books(self):
		self.assertEqual(kind_of(invoice_entry()), "invoice")
		self.assertEqual(kind_of(party_entry()), "party")
		self.assertEqual(kind_of(party_entry(party_type="Customer")), "party")
		self.assertEqual(kind_of(earlier_entry()), "party")
		self.assertEqual(kind_of(earlier_entry(kind="account", account="Office supplies")), "account")
		self.assertEqual(kind_of(PROPOSAL), "proposal")

	def test_what_is_no_entry_of_a_list(self):
		for entry in (
			None,
			{},
			{"type": "other"},
			{"type": "earlier_booking"},
			{"type": "earlier_booking", "shape": 3},
			{"type": "earlier_booking", "shape": {"kind": "other"}},
			{"type": "earlier_booking", "shape": {"kind": "party", "party_type": "Employee", "party": "E"}},
			{"type": "earlier_booking", "shape": {"kind": "party", "party_type": "Supplier"}},
			{"type": "earlier_booking", "shape": {"kind": "account", "account": " "}},
			{"type": "purchase_invoice", "party": "Supplier One"},
			{"type": "supplier_party", "party_type": "Customer", "party": "Supplier One"},
			{"type": "customer_party", "party_type": "Customer"},
		):
			with self.subTest(entry=entry):
				self.assertIsNone(kind_of(entry))


class BookedTest(TestCase):
	def test_the_party_an_entry_pays(self):
		self.assertEqual(booked_party(invoice_entry()), ("Supplier", "Supplier One"))
		self.assertEqual(
			booked_party(invoice_entry() | {"type": "sales_invoice"}), ("Customer", "Supplier One")
		)
		self.assertEqual(booked_party(party_entry(party_type="Customer")), ("Customer", "Supplier One"))
		self.assertEqual(booked_party(earlier_entry()), ("Supplier", "Supplier One"))
		self.assertIsNone(booked_party(PROPOSAL))
		self.assertIsNone(booked_party(earlier_entry(kind="account", account="Office supplies")))

	def test_the_account_an_entry_posts_to(self):
		self.assertEqual(
			booked_account(earlier_entry(kind="account", account="Office supplies")), "Office supplies"
		)
		self.assertIsNone(booked_account(earlier_entry()))
		self.assertIsNone(booked_account(None))


class InvoiceCandidateTest(TestCase):
	def test_the_payment_against_the_chosen_invoice_is_the_payment_of_that_invoice(self):
		preview = build(invoice_entry())
		self.assertEqual(
			(preview["action"], preview["status"], preview["proposal_only"]),
			(CANDIDATE_CHOICE, "certain", False),
		)
		self.assertEqual(codes(preview)[0], "candidate_chosen")
		delegate = build_invoice_payment(
			context(NAMED, invoices=INVOICES, settings=replace(SETTINGS, purchase_invoice_pattern=None)),
			PARAMETERS_OF_RULE,
		)
		self.assertEqual(preview["voucher"], delegate["voucher"])
		self.assertEqual(preview["voucher"]["invoice"], "ACC-PINV-2027-00077")

	def test_the_text_of_the_row_does_not_have_to_name_the_invoice(self):
		self.assertEqual(build(invoice_entry(), replace(PAYMENT, text="Something else"))["status"], "certain")

	def test_the_invoice_is_not_said_to_be_named_by_the_text(self):
		self.assertNotIn("invoice_number_found", codes(build(invoice_entry())))

	def test_the_chosen_invoice_may_be_the_second_of_two_and_the_amount_decides_nothing_else(self):
		preview = build(invoice_entry(2, "ACC-PINV-2027-00078"), replace(PAYMENT, amount=Decimal("-40.50")))
		self.assertEqual(preview["voucher"]["invoice"], "ACC-PINV-2027-00078")

	def test_a_partial_payment_or_an_overpayment_is_not_certain(self):
		for amount, code in ((Decimal("-30.00"), "partial_payment"), (Decimal("-80.00"), "overpayment")):
			with self.subTest(code=code):
				preview = build(invoice_entry(), replace(PAYMENT, amount=amount))
				self.assertEqual((preview["status"], preview["voucher"]), ("not certain", None))
				self.assertIn(code, codes(preview))

	def test_an_invoice_the_site_does_not_list_as_open_is_not_certain(self):
		preview = build(invoice_entry(1, "ACC-PINV-2027-09999"))
		self.assertEqual((preview["status"], preview["voucher"]), ("not certain", None))
		self.assertEqual(codes(preview), ["candidate_chosen", "candidate_invoice_not_open"])

	def test_an_invoice_of_the_other_direction_is_not_certain(self):
		entry = invoice_entry(1, "ACC-SINV-2027-00001", "Customer One") | {"type": "sales_invoice"}
		preview = build(entry)
		self.assertIsNone(preview["voucher"])
		self.assertIn("direction_does_not_fit", codes(preview))

	def test_the_party_of_the_invoice_must_be_a_party_that_may_be_paid(self):
		preview = build(invoice_entry(), parties=(replace(SUPPLIER, disabled=True),))
		self.assertFalse(preview["checks"][TARGET_ALLOWED]["passed"])
		self.assertEqual(preview["checks"][TARGET_ALLOWED]["code"], "party_disabled")
		self.assertTrue(build(invoice_entry())["checks"][TARGET_ALLOWED]["passed"])

	def test_a_party_the_site_does_not_know_is_not_allowed(self):
		preview = build(invoice_entry(), parties=())
		self.assertEqual(preview["checks"][TARGET_ALLOWED]["code"], "party_not_of_master_data")

	def test_the_remark_of_the_rule_is_used(self):
		preview = build(invoice_entry(), parameters=PARAMETERS_OF_RULE | {"remark": "Chosen {invoice}"})
		self.assertEqual(preview["voucher"]["remarks"], "Chosen ACC-PINV-2027-00077")


class PartyCandidateTest(TestCase):
	def test_the_payment_to_the_chosen_party_is_the_payment_to_that_party(self):
		preview = build(party_entry(), invoices=INVOICES[:1])
		self.assertEqual((preview["status"], preview["proposal_only"]), ("certain", False))
		delegate = build_party_payment(
			context(
				PAYMENT,
				invoices=INVOICES[:1],
				parties=(SUPPLIER,),
				settings=replace(SETTINGS, purchase_invoice_pattern=None),
			),
			PARAMETERS_OF_RULE | {"allow_on_account": True},
		)
		self.assertEqual(preview["voucher"], delegate["voucher"])
		self.assertTrue(preview["checks"][TARGET_ALLOWED]["passed"])

	def test_a_party_without_an_invoice_that_fits_is_booked_on_account(self):
		preview = build(party_entry(), invoices=())
		self.assertEqual(preview["voucher"]["references"], [])
		self.assertEqual(preview["voucher"]["unallocated_amount"], Decimal("59.50"))
		self.assertEqual(preview["voucher"]["party"], "Supplier One")

	def test_the_chosen_party_is_paid_though_the_counterparty_account_names_no_party(self):
		preview = build(party_entry(party="Supplier Two"), parties=(KnownParty("Supplier", "Supplier Two"),))
		self.assertEqual(preview["voucher"]["party"], "Supplier Two")

	def test_a_party_the_site_does_not_have_is_not_certain(self):
		preview = build(party_entry(), parties=())
		self.assertEqual((preview["status"], preview["voucher"]), ("not certain", None))
		self.assertIn("party_not_of_master_data", codes(preview))
		self.assertFalse(preview["checks"][TARGET_ALLOWED]["passed"])

	def test_a_party_that_is_frozen_or_on_hold_is_not_allowed(self):
		for party in (replace(SUPPLIER, frozen=True), replace(SUPPLIER, payments_on_hold=True)):
			with self.subTest(party=party):
				preview = build(party_entry(), parties=(party,))
				self.assertFalse(preview["checks"][TARGET_ALLOWED]["passed"])

	def test_an_invoice_taken_by_the_month_of_the_row_is_only_proposed(self):
		twin = SiteInvoice(
			replace(BILL, number="INV 79/2026", posting_date=DAY - timedelta(days=40)), "ACC-PINV-2027-00079"
		)
		preview = build(party_entry(), invoices=(INVOICES[0], twin))
		self.assertEqual(preview["status"], "certain")
		self.assertTrue(preview["proposal_only"])

	def test_an_earlier_booking_on_a_party_books_that_party(self):
		preview = build(earlier_entry(), invoices=())
		self.assertEqual(preview["voucher"]["party"], "Supplier One")
		self.assertEqual(preview["voucher"]["references"], [])
		self.assertEqual(preview["candidate"], {"n": "3", "type": "earlier_booking"})


class AccountCandidateTest(TestCase):
	def entry(self):
		return earlier_entry(kind="account", account="Office supplies")

	def test_an_earlier_booking_on_an_account_is_a_posting_to_that_account(self):
		preview = build(self.entry(), linked_accounts={"Office supplies": OFFICE})
		self.assertEqual((preview["status"], preview["proposal_only"]), ("certain", False))
		lines = [(line["account"], line["debit"], line["credit"]) for line in preview["voucher"]["lines"]]
		self.assertEqual(
			lines,
			[
				("Office supplies", Decimal("59.50"), Decimal(0)),
				("Giro account", Decimal(0), Decimal("59.50")),
			],
		)
		self.assertTrue(preview["checks"][TARGET_ALLOWED]["passed"])

	def test_an_account_the_site_does_not_allow_is_not_booked(self):
		for info in (
			None,
			AccountInfo(COMPANY, "Liability", "Tax", False, False),
			replace(OFFICE, disabled=True),
		):
			with self.subTest(info=info):
				preview = build(self.entry(), linked_accounts={"Office supplies": info} if info else {})
				self.assertIsNone(preview["voucher"])
				self.assertFalse(preview["checks"][TARGET_ALLOWED]["passed"])


class NoBookingTest(TestCase):
	def test_none_books_nothing_and_says_why(self):
		preview = build_candidate_choice(
			context(PAYMENT), PARAMETERS_OF_RULE | {CHOICE: {"answer": "none", "entry": None}}
		)
		self.assertEqual(
			(preview["status"], preview["voucher"], preview["candidate"]), ("not certain", None, None)
		)
		self.assertEqual(codes(preview), ["candidate_none"])

	def test_an_answer_the_list_does_not_have_books_nothing(self):
		for given in ({"answer": "9", "entry": None}, {"answer": None, "entry": None}, None):
			with self.subTest(given=given):
				parameters = PARAMETERS_OF_RULE | ({} if given is None else {CHOICE: given})
				preview = build_candidate_choice(context(PAYMENT), parameters)
				self.assertEqual((preview["status"], preview["voucher"]), ("not certain", None))
				self.assertEqual(codes(preview), ["candidate_unknown"])

	def test_an_entry_that_is_no_candidate_of_the_list_books_nothing(self):
		preview = build({"n": 5, "type": "other"})
		self.assertEqual(codes(preview), ["candidate_unknown"])

	def test_the_proposal_of_the_rules_books_nothing_of_its_own(self):
		preview = build(PROPOSAL)
		self.assertEqual((preview["status"], preview["voucher"]), ("not certain", None))
		self.assertEqual(codes(preview), ["candidate_not_bookable"])
		self.assertEqual(preview["candidate"], {"n": "4", "type": "rule_engine_proposal"})

	def test_without_a_valid_rule_nothing_is_built(self):
		preview = build_candidate_choice(context(PAYMENT), chosen(invoice_entry()))
		self.assertIsNone(preview["voucher"])
		self.assertEqual(codes(preview), ["setting_invalid"])


class ChecksTest(TestCase):
	def test_the_classes_of_the_checks_the_action_brings(self):
		self.assertEqual(CLASSES[TARGET_ALLOWED], CheckClass.BOOKS)
		self.assertEqual(CLASSES[NOT_OTHER_PARTY], CheckClass.BOOKS)
		self.assertEqual(CLASSES[IBAN_KNOWN], CheckClass.AUTOMATION)
		self.assertEqual(
			[check.name for check in ACTION.checks], [TARGET_ALLOWED, IBAN_KNOWN, NOT_OTHER_PARTY]
		)

	def test_the_iban_of_the_payer_is_known_for_the_party_paid(self):
		voucher = {"doctype": "Payment Entry", "party": "Supplier One"}
		self.assertTrue(iban_known({"counterparty_party": "Supplier One"}, {"voucher": voucher}).passed)
		failed = iban_known({"counterparty_party": None}, {"voucher": voucher})
		self.assertEqual(
			(failed.passed, failed.check, failed.reason.code),
			(False, IBAN_KNOWN, "counterparty_iban_not_of_party"),
		)
		self.assertTrue(iban_known({}, {"voucher": {"doctype": "Journal Entry"}}).passed)
		self.assertFalse(iban_known({}, {"voucher": None}).passed)

	def test_no_other_party_owns_the_iban_of_the_payer(self):
		voucher = {"doctype": "Payment Entry", "party_type": "Supplier", "party": "Supplier One"}
		preview = {"voucher": voucher, "counterparty_parties": [["Supplier", "Supplier One"]]}
		self.assertTrue(not_other_party({}, preview).passed)
		self.assertTrue(not_other_party({}, {"voucher": voucher, "counterparty_parties": []}).passed)
		failed = not_other_party(
			{}, {"voucher": voucher, "counterparty_parties": [["Supplier", "Supplier Two"]]}
		)
		self.assertEqual((failed.passed, failed.check), (False, NOT_OTHER_PARTY))
		self.assertFalse(not_other_party({}, {"voucher": voucher}).passed)
		self.assertTrue(not_other_party({}, {"voucher": {"doctype": "Journal Entry"}}).passed)
		self.assertFalse(not_other_party({}, {"voucher": None}).passed)

	def test_the_parties_of_the_iban_are_added_to_the_preview_of_a_payment_only(self):
		payment_preview = build(invoice_entry())
		found = with_other_parties(
			payment_preview, [("Supplier", "Supplier Two"), ("Supplier", "Supplier One")]
		)
		self.assertEqual(
			found["counterparty_parties"], [["Supplier", "Supplier One"], ["Supplier", "Supplier Two"]]
		)
		self.assertFalse(not_other_party({}, found).passed)
		journal = build(
			earlier_entry(kind="account", account="Office supplies"),
			linked_accounts={"Office supplies": OFFICE},
		)
		self.assertNotIn("counterparty_parties", with_other_parties(journal, [("Supplier", "Supplier Two")]))
		none = build(PROPOSAL)
		self.assertNotIn("counterparty_parties", with_other_parties(none, [("Supplier", "Supplier Two")]))


class ComparisonTest(TestCase):
	"""The shadow comparison reads the voucher, so the choice of a candidate books the same as the action that
	would have posted it."""

	def settlement(self, *references, party="Supplier One", amount=Decimal("59.50")):
		voucher = Voucher(
			"Payment Entry",
			"ACC-PE-2027-00001",
			DAY,
			payment_type="Pay",
			party_type="Supplier",
			party=party,
			paid_amount=amount,
			bank_ledger_account="Giro account",
			references=tuple(references),
		)
		return Settlement("ACC-BTN-2027-00001", False, Decimal(0), (voucher,))

	def test_a_person_who_posts_the_payment_of_the_chosen_invoice_agrees(self):
		preview = build(invoice_entry())
		paid = InvoiceReference("Purchase Invoice", "ACC-PINV-2027-00077", Decimal("59.50"))
		self.assertEqual(compare_settlement(preview, self.settlement(paid)).agreement, Agreement.AGREED)

	def test_the_payment_to_the_party_allocated_to_the_same_invoice_is_the_same_booking(self):
		preview = build(party_entry(), invoices=INVOICES[:1])
		paid = InvoiceReference("Purchase Invoice", "ACC-PINV-2027-00077", Decimal("59.50"))
		self.assertEqual(compare_settlement(preview, self.settlement(paid)).agreement, Agreement.AGREED)

	def test_another_invoice_or_another_party_disagrees(self):
		preview = build(invoice_entry())
		other = InvoiceReference("Purchase Invoice", "ACC-PINV-2027-00078", Decimal("59.50"))
		self.assertEqual(compare_settlement(preview, self.settlement(other)).agreement, Agreement.DISAGREED)
		paid = InvoiceReference("Purchase Invoice", "ACC-PINV-2027-00077", Decimal("59.50"))
		found = compare_settlement(preview, self.settlement(paid, party="Supplier Two"))
		self.assertEqual((found.agreement, found.reason.code), (Agreement.DISAGREED, "other_party"))

	def test_a_row_the_model_left_open_has_no_voucher_to_agree_with(self):
		preview = build_candidate_choice(
			context(PAYMENT), PARAMETERS_OF_RULE | {CHOICE: {"answer": "none", "entry": None}}
		)
		paid = InvoiceReference("Purchase Invoice", "ACC-PINV-2027-00077", Decimal("59.50"))
		found = compare_settlement(preview, self.settlement(paid))
		self.assertEqual((found.agreement, found.reason.code), (Agreement.DISAGREED, "no_voucher_proposed"))


class DeclarationTest(TestCase):
	def test_the_action_is_declared_with_the_others(self):
		self.assertIn(CANDIDATE_CHOICE, ACTIONS)
		self.assertEqual(ACTION.name, "bank.candidate_choice")
		self.assertEqual(
			[parameter.key for parameter in PARAMETERS[CANDIDATE_CHOICE]], ["proposal_only", "remark"]
		)
		self.assertFalse(ACTION.fallback)
		self.assertEqual(
			[entry.case for entry in ACTION.starter],
			["choice_confirms", "choice_number", "choice_internal", "choice_open"],
		)
		self.assertIsNotNone(ACTION.what)

	def test_the_registry_has_the_action_and_its_checks(self):
		from automatisierungsbote.core.registry import build as build_registry

		registry = build_registry([accounting])
		self.assertEqual(registry.action(CANDIDATE_CHOICE).title, ACTION.title)
		names = {check.name for check in registry.checks_for(CANDIDATE_CHOICE)}
		self.assertTrue({TARGET_ALLOWED, IBAN_KNOWN, NOT_OTHER_PARTY, "bank.decision_certain"} <= names)

	def test_the_choice_is_plain_data_the_decision_can_record(self):
		json.dumps(chosen(invoice_entry()))


class NeverAutomaticTest(TestCase):
	"""A party on account and a tax account are never executed without a person, and a rule can declare that it
	only proposes: the preview is a proposal only, so that `bank.automatic_allowed` refuses automatic execution."""

	def kinded(self, entry, kind, **parameters):
		return (
			PARAMETERS_OF_RULE
			| parameters
			| {CHOICE: {"answer": str(entry["n"]), "entry": entry, "kind": kind}}
		)

	def test_a_party_on_account_is_a_proposal_only(self):
		preview = build_candidate_choice(
			context(PAYMENT, invoices=INVOICES[:1], parties=(SUPPLIER,)), self.kinded(party_entry(), "party")
		)
		self.assertEqual(preview["status"], "certain")
		self.assertTrue(preview["proposal_only"])

	def test_a_tax_account_is_a_proposal_only(self):
		entry = earlier_entry(kind="account", account="Office supplies")
		preview = build_candidate_choice(
			context(PAYMENT, linked_accounts={"Office supplies": OFFICE}), self.kinded(entry, "tax")
		)
		self.assertEqual(preview["status"], "certain")
		self.assertTrue(preview["proposal_only"])

	def test_the_kinds_the_classes_trust_are_no_proposal_only(self):
		entry = earlier_entry(kind="account", account="Office supplies")
		for kind in ("account", "transfer", "payroll"):
			with self.subTest(kind=kind):
				preview = build_candidate_choice(
					context(PAYMENT, linked_accounts={"Office supplies": OFFICE}), self.kinded(entry, kind)
				)
				self.assertFalse(preview["proposal_only"])
		preview = build_candidate_choice(
			context(PAYMENT, invoices=INVOICES, parties=(SUPPLIER,)),
			self.kinded(invoice_entry(), "single_invoice"),
		)
		self.assertFalse(preview["proposal_only"])

	def test_a_rule_that_only_proposes_makes_every_choice_a_proposal_only(self):
		preview = build_candidate_choice(
			context(PAYMENT, invoices=INVOICES, parties=(SUPPLIER,)),
			self.kinded(invoice_entry(), "single_invoice", proposal_only=True),
		)
		self.assertEqual(preview["status"], "certain")
		self.assertTrue(preview["proposal_only"])

	def test_a_parameter_that_is_not_true_does_not_make_it_so(self):
		for value in (False, "yes", 1, None):
			with self.subTest(value=value):
				preview = build_candidate_choice(
					context(PAYMENT, invoices=INVOICES, parties=(SUPPLIER,)),
					self.kinded(invoice_entry(), "single_invoice", proposal_only=value),
				)
				self.assertFalse(preview["proposal_only"])

	def test_the_check_of_automatic_execution_refuses_such_a_preview(self):
		from automatisierungsbote.packs.accounting.checks import automatic_allowed

		preview = build_candidate_choice(
			context(PAYMENT, invoices=INVOICES[:1], parties=(SUPPLIER,)), self.kinded(party_entry(), "party")
		)
		self.assertFalse(automatic_allowed({}, preview).passed)

	def test_a_choice_without_a_kind_keeps_the_proposal_only_of_the_booking(self):
		self.assertFalse(build(invoice_entry())["proposal_only"])
		self.assertEqual(candidate_choice_never(), frozenset({"party", "tax"}))


def candidate_choice_never():
	from automatisierungsbote.packs.accounting.actions.candidate_choice import NEVER_AUTOMATIC

	return NEVER_AUTOMATIC
