"""The checks of the accounting pack, read from the preview: the guards the build evaluated, the decision, whether
the voucher may be posted automatically, whether it balances, and that it has no tax line. A check whose input is
missing fails."""

from dataclasses import replace
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.registry import Check, Kind, Registry
from automatisierungsbote.packs import accounting
from automatisierungsbote.packs.accounting.actions import ACTIONS
from automatisierungsbote.packs.accounting.actions.fee import build_fee
from automatisierungsbote.packs.accounting.actions.invoice_payment import (
	counterparty_not_other_party,
	counterparty_of_party,
	with_counterparty_parties,
)
from automatisierungsbote.packs.accounting.actions.liability_payment import LIABILITY_PAYMENT
from automatisierungsbote.packs.accounting.checks import (
	ACTION_CHECKS,
	CHECKS,
	CLASSES,
	GUARDS,
	INVOICE_CHECKS,
	REQUIRED_TO_EXECUTE,
	CheckClass,
	automatic_allowed,
	decision_certain,
	declared_check,
	guard,
	no_tax_line,
	tax_line_allowed,
	voucher_balances,
)
from automatisierungsbote.tests.accounting_data import BANK_IBAN, row
from automatisierungsbote.tests.test_accounting_plans import FEE_PARAMETERS, SITE, context


def line(debit="0", credit="0", account_type="", account="Giro account") -> dict:
	return {
		"account": account,
		"debit": Decimal(debit),
		"credit": Decimal(credit),
		"account_type": account_type,
	}


def journal(*lines, amount="10") -> dict:
	return {"voucher": {"doctype": "Journal Entry", "amount": Decimal(amount), "lines": list(lines)}}


def payment(paid="10", allocated="10", outstanding="10", amount="10") -> dict:
	return {
		"voucher": {
			"doctype": "Payment Entry",
			"amount": Decimal(amount),
			"paid_amount": Decimal(paid),
			"allocated_amount": Decimal(allocated),
			"outstanding": Decimal(outstanding),
			"account_type": "Bank",
		}
	}


def outcome(result) -> tuple:
	return (result.passed, result.reason.code)


class CheckListTest(TestCase):
	def test_the_checks_of_the_pack(self):
		self.assertEqual(
			[check.name for check in CHECKS],
			[
				"bank.stop_list",
				"bank.amount_cap",
				"bank.start_date",
				"bank.period_open",
				"bank.not_allocated",
				"bank.account_currency",
				"bank.transaction_submitted",
				"bank.company_of_rule",
				"bank.not_reconciled_elsewhere",
				"bank.decision_certain",
				"bank.automatic_allowed",
				"bank.voucher_balances",
				"bank.no_tax_line",
			],
		)
		for check in CHECKS:
			with self.subTest(check=check.name):
				self.assertIsInstance(check, Check)
				self.assertEqual(check.actions, ACTIONS)

	def test_execute_requires_exactly_the_checks_that_protect_the_books(self):
		self.assertEqual(
			REQUIRED_TO_EXECUTE,
			{name for name, kind in CLASSES.items() if kind is CheckClass.BOOKS},
		)

	def test_a_built_fee_passes_every_check(self):
		fee = row(amount=Decimal("-7.50"), bank_transaction_code="805", counterparty_iban=BANK_IBAN)
		site = replace(SITE, unallocated=Decimal("7.50"))
		preview = build_fee(
			context(fee, site=site, account_types={"Bank charges": "Expense Account"}), FEE_PARAMETERS
		)
		results = [check.evaluate({}, preview) for check in CHECKS]
		self.assertEqual([result.check for result in results if not result.passed], [])
		self.assertEqual(results[-4].reason.code, "bank_fee")
		self.assertEqual(results[0].reason.detail, "iban=known")


AUTOMATION_ONLY = {
	"bank.stop_list",
	"bank.amount_cap",
	"bank.start_date",
	"bank.automatic_allowed",
	"bank.counterparty_of_party",
	"bank.amount_bound",
	"bank.history_iban_known",
	"bank.candidate_iban_known",
}
BOOKS = {
	"bank.period_open",
	"bank.not_allocated",
	"bank.account_currency",
	"bank.transaction_submitted",
	"bank.company_of_rule",
	"bank.not_reconciled_elsewhere",
	"bank.decision_certain",
	"bank.voucher_balances",
	"bank.no_tax_line",
	"bank.counterparty_not_other_party",
	"bank.party_active",
	"bank.party_of_master_data",
	"bank.invoice_window",
	"bank.account_allowed",
	"bank.history_target_allowed",
	"bank.candidate_target_allowed",
	"bank.candidate_not_other_party",
}


class ClassificationTest(TestCase):
	"""Every check of the pack is of one of two classes, named in one place: it bars only automation, so that its
	failure makes a proposal that a person may confirm despite it, or it protects the books, so that its failure
	refuses also a person's confirmation."""

	def test_every_check_the_pack_declares_has_a_class(self):
		registry = Registry()
		accounting.register(registry)
		declared = {entry.name for entry in registry.entries(Kind.CHECK)}
		self.assertEqual(declared, set(CLASSES))
		self.assertEqual({check.name for check in (*CHECKS, *ACTION_CHECKS)}, set(CLASSES))

	def test_the_checks_that_bar_only_automation(self):
		self.assertEqual(
			{name for name, kind in CLASSES.items() if kind is CheckClass.AUTOMATION}, AUTOMATION_ONLY
		)

	def test_the_checks_that_protect_the_books(self):
		self.assertEqual({name for name, kind in CLASSES.items() if kind is CheckClass.BOOKS}, BOOKS)

	def test_a_check_bars_only_automation_exactly_when_its_declaration_says_so(self):
		for check in (*CHECKS, *ACTION_CHECKS):
			with self.subTest(check=check.name):
				self.assertEqual(check.confirmation_only, CLASSES[check.name] is CheckClass.AUTOMATION)

	def test_a_check_without_a_class_is_not_declared(self):
		with self.assertRaisesRegex(ValueError, "bank.new_check"):
			declared_check("bank.new_check", automatic_allowed, ACTIONS)


class GuardCheckTest(TestCase):
	def test_reads_the_guard_of_the_preview(self):
		preview = {
			"checks": {"bank.stop_list": {"passed": False, "code": "counterparty_stopped", "params": {}}}
		}
		self.assertEqual(outcome(guard("bank.stop_list")({}, preview)), (False, "counterparty_stopped"))
		preview = {
			"checks": {
				"bank.amount_cap": {"passed": True, "code": "amount_within_cap", "params": {"cap": "5"}}
			}
		}
		result = guard("bank.amount_cap")({}, preview)
		self.assertEqual((outcome(result), result.reason.detail), ((True, "amount_within_cap"), "cap=5"))

	def test_fails_without_it(self):
		for preview in ({}, {"checks": []}, {"checks": {"bank.stop_list": {"passed": "yes", "code": "x"}}}):
			with self.subTest(preview=preview):
				self.assertEqual(outcome(guard("bank.stop_list")({}, preview)), (False, "field_unknown"))
		preview = {"checks": {"bank.stop_list": {"passed": True, "code": "Not A Code", "params": None}}}
		self.assertEqual(outcome(guard("bank.stop_list")({}, preview)), (False, "field_invalid"))

	def test_every_guard_has_its_check(self):
		self.assertEqual(len(GUARDS), 9)


class DecisionCertainTest(TestCase):
	def test_certain_with_a_voucher(self):
		preview = {
			"status": "certain",
			"voucher": {},
			"reasons": [{"code": "bank_fee", "params": {"by": "code"}}],
		}
		self.assertEqual(outcome(decision_certain({}, preview)), (True, "bank_fee"))

	def test_not_certain_names_the_last_reason(self):
		preview = {
			"status": "not certain",
			"voucher": None,
			"reasons": [{"code": "invoice_number_found"}, {"code": "partial_payment"}],
		}
		self.assertEqual(outcome(decision_certain({}, preview)), (False, "partial_payment"))
		preview = {"status": "certain", "voucher": None, "reasons": [{"code": "bank_fee"}]}
		self.assertEqual(outcome(decision_certain({}, preview)), (False, "bank_fee"))

	def test_without_reasons(self):
		for preview in ({}, {"reasons": []}, {"reasons": ["x"]}):
			with self.subTest(preview=preview):
				self.assertEqual(outcome(decision_certain({}, preview)), (False, "field_unknown"))


class AutomaticAllowedTest(TestCase):
	def test_proposal_only(self):
		self.assertEqual(
			outcome(automatic_allowed({}, {"proposal_only": False})), (True, "automatic_allowed")
		)
		self.assertEqual(outcome(automatic_allowed({}, {"proposal_only": True})), (False, "proposal_only"))
		self.assertEqual(outcome(automatic_allowed({}, {})), (False, "proposal_only"))

	def failed(self, *reasons):
		preview = {
			"proposal_only": True,
			"reasons": [{"code": code, "params": params} for code, params in reasons],
		}
		result = automatic_allowed({}, preview)
		self.assertFalse(result.passed)
		detail = result.reason.detail
		return result.reason.code, dict(item.split("=", 1) for item in detail.split("; ")) if detail else {}

	def test_a_proposal_says_why_it_is_only_proposed(self):
		several = ("several_invoices_fit", {"count": "3", "amount": "49.00", "numbers": "R-1,R-2,R-3"})
		by_month = ("invoice_of_booking_month", {"number": "R-2", "period": "2027-01"})
		self.assertEqual(
			self.failed(("party_from_master_data", {}), several, by_month),
			(
				"proposed_invoice_of_row_month",
				{
					"count": "3",
					"amount": "49.00",
					"numbers": "R-1,R-2,R-3",
					"number": "R-2",
					"period": "2027-01",
				},
			),
		)
		cases = {
			"proposed_shared_account": [("shared_identifier", {"count": "2", "party_type": "Supplier"})],
			"proposed_nearest_liability": [
				("nearest_liability", {"amount": "2480.00", "outstanding": "2500.00", "difference": "20.00"})
			],
			"proposed_return": [("direct_debit_return", {})],
			"proposed_interest": [("interest", {})],
			"proposed_from_history": [("history_unanimous", {"count": "3"})],
			"proposal_only": [("tax_text_read", {})],
		}
		for code, reasons in cases.items():
			with self.subTest(code=code):
				found, detail = self.failed(*reasons)
				self.assertEqual(found, code)
				if code != "proposal_only":
					self.assertEqual(detail, reasons[0][1])
		self.assertEqual(
			self.failed(("invoice_of_booking_month", {"number": "R-2", "period": "2027-01"}))[1]["number"],
			"R-2",
		)


class VoucherBalancesTest(TestCase):
	def test_a_journal_entry(self):
		self.assertEqual(
			outcome(voucher_balances({}, journal(line(debit="10"), line(credit="10")))),
			(True, "voucher_balances"),
		)
		self.assertEqual(
			outcome(voucher_balances({}, journal(line(debit="10"), line(credit="4"), line(credit="6")))),
			(True, "voucher_balances"),
		)

	def test_an_unbalanced_journal_entry(self):
		for preview in (
			journal(line(debit="10"), line(credit="9")),
			journal(line(debit="10", credit="10")),
			journal(line(), line(debit="10"), line(credit="10")),
			journal(line(debit="-10"), line(credit="-10")),
			journal(line(debit="5"), line(credit="5"), amount="10"),
			journal(line(debit="10"), line(credit="10"), amount="-1"),
			journal({"debit": 10.0, "credit": Decimal(0)}, line(credit="10")),
		):
			with self.subTest(preview=preview):
				self.assertEqual(outcome(voucher_balances({}, preview)), (False, "voucher_unbalanced"))

	def test_a_payment_entry(self):
		self.assertEqual(outcome(voucher_balances({}, payment())), (True, "voucher_balances"))
		for preview in (
			payment(allocated="11"),
			payment(allocated="0"),
			payment(outstanding="5"),
			payment(paid="9"),
			payment(amount="-10", paid="-10"),
		):
			with self.subTest(preview=preview):
				self.assertEqual(outcome(voucher_balances({}, preview)), (False, "voucher_unbalanced"))

	def test_a_payment_entry_with_a_list_of_references(self):
		def references(*allocations, paid="100", unallocated="0", amount="100"):
			return {
				"voucher": {
					"doctype": "Payment Entry",
					"amount": Decimal(amount),
					"paid_amount": Decimal(paid),
					"unallocated_amount": Decimal(unallocated),
					"references": [
						{"allocated_amount": Decimal(allocated), "outstanding": Decimal(outstanding)}
						for allocated, outstanding in allocations
					],
				}
			}

		for preview in (
			references(("60", "60"), ("40", "40")),
			references(("20", "60"), unallocated="80"),
			references(unallocated="100"),
		):
			with self.subTest(preview=preview):
				self.assertEqual(outcome(voucher_balances({}, preview)), (True, "voucher_balances"))
		for preview in (
			references(("60", "50"), ("40", "40")),
			references(("0", "60"), unallocated="100"),
			references(("60", "60"), unallocated="30"),
			references(("60", "60"), ("40", "40"), paid="90"),
			references(unallocated="-100", paid="-100", amount="-100"),
		):
			with self.subTest(preview=preview):
				self.assertEqual(outcome(voucher_balances({}, preview)), (False, "voucher_unbalanced"))
		broken = references(("60", "60"))
		for references_value in (None, [1]):
			with self.subTest(references=references_value):
				preview = {"voucher": broken["voucher"] | {"references": references_value}}
				self.assertEqual(outcome(voucher_balances({}, preview)), (False, "field_unknown"))

	def test_without_a_voucher(self):
		for preview in (
			{},
			{"voucher": {"doctype": "Sales Invoice"}},
			journal(),
			{"voucher": {"doctype": "Journal Entry", "lines": [1]}},
		):
			with self.subTest(preview=preview):
				self.assertEqual(outcome(voucher_balances({}, preview)), (False, "field_unknown"))


class NoTaxLineTest(TestCase):
	def test_tax_lines(self):
		self.assertEqual(
			outcome(no_tax_line({}, journal(line(), line(account_type="Bank")))), (True, "no_tax_line")
		)
		self.assertEqual(outcome(no_tax_line({}, payment())), (True, "no_tax_line"))
		self.assertEqual(
			outcome(no_tax_line({}, journal(line(account_type="Tax"), "x"))), (False, "tax_line")
		)
		self.assertEqual(outcome(no_tax_line({}, {})), (False, "field_unknown"))


WAGE_TAX = "Wage and church tax"


def liability_payment(*lines, accounts=(WAGE_TAX,)) -> dict:
	return journal(*lines) | {"action": LIABILITY_PAYMENT, "liability_accounts": list(accounts)}


class TaxLiabilityTest(TestCase):
	"""Paying a posted liability is no posting of value added tax: the debit of a liability payment may be on a tax
	account that the settings name as a liability account. Nothing else of any voucher may be on a tax account."""

	def tax_debit(self, account=WAGE_TAX, amount="10") -> dict:
		return line(debit=amount, account_type="Tax", account=account)

	def test_the_debit_of_a_named_liability_account(self):
		preview = liability_payment(self.tax_debit(), line(credit="10", account_type="Bank"))
		result = no_tax_line({}, preview)
		self.assertEqual(outcome(result), (True, "tax_liability_debited"))
		self.assertEqual(result.reason.detail, f"accounts={WAGE_TAX}")
		preview = liability_payment(
			self.tax_debit(amount="4"), line(debit="6", account="Social security"), line(credit="10")
		)
		self.assertEqual(outcome(no_tax_line({}, preview)), (True, "tax_liability_debited"))

	def test_a_liability_payment_without_a_tax_line(self):
		preview = liability_payment(line(debit="10", account="Social security"), line(credit="10"))
		self.assertEqual(outcome(no_tax_line({}, preview)), (True, "no_tax_line"))

	def test_a_tax_account_the_settings_do_not_name(self):
		for preview in (
			liability_payment(self.tax_debit(account="Value added tax"), line(credit="10")),
			liability_payment(self.tax_debit(), line(credit="10"), accounts=()),
			liability_payment(self.tax_debit(), line(credit="10"), accounts=("Wage tax",)),
			journal(self.tax_debit(), line(credit="10")) | {"action": LIABILITY_PAYMENT},
			liability_payment(self.tax_debit(), line(credit="10")) | {"liability_accounts": WAGE_TAX},
			liability_payment(self.tax_debit(), line(credit="10")) | {"liability_accounts": [[WAGE_TAX]]},
		):
			with self.subTest(preview=preview):
				self.assertEqual(outcome(no_tax_line({}, preview)), (False, "tax_line"))

	def test_a_credit_on_a_named_tax_account(self):
		for preview in (
			liability_payment(line(debit="10"), line(credit="10", account_type="Tax", account=WAGE_TAX)),
			liability_payment(
				line(debit="10", credit="10", account_type="Tax", account=WAGE_TAX), line(credit="10")
			),
			liability_payment(
				line(account_type="Tax", account=WAGE_TAX), line(debit="10"), line(credit="10")
			),
			liability_payment(
				{"account": WAGE_TAX, "debit": 10.0, "credit": Decimal(0), "account_type": "Tax"},
				line(credit="10"),
			),
		):
			with self.subTest(preview=preview):
				self.assertEqual(outcome(no_tax_line({}, preview)), (False, "tax_line"))

	def test_no_other_action_may_post_to_a_tax_account(self):
		for action in sorted(set(ACTIONS) - {LIABILITY_PAYMENT}):
			with self.subTest(action=action):
				preview = liability_payment(self.tax_debit(), line(credit="10")) | {"action": action}
				self.assertEqual(outcome(no_tax_line({}, preview)), (False, "tax_line"))
		preview = liability_payment(line(debit="10"), line(credit="10")) | {"voucher": payment()["voucher"]}
		preview["voucher"]["account_type"] = "Tax"
		self.assertEqual(outcome(no_tax_line({}, preview)), (False, "tax_line"))

	def test_the_rule_for_one_line(self):
		named = frozenset({WAGE_TAX})
		self.assertTrue(tax_line_allowed(LIABILITY_PAYMENT, self.tax_debit(), named))
		self.assertTrue(tax_line_allowed("bank.fee", line(debit="10"), frozenset()))
		self.assertFalse(tax_line_allowed("bank.fee", self.tax_debit(), named))
		self.assertFalse(tax_line_allowed(LIABILITY_PAYMENT, self.tax_debit(), frozenset()))
		self.assertFalse(
			tax_line_allowed(LIABILITY_PAYMENT, self.tax_debit() | {"account": ["Wage tax"]}, named)
		)
		self.assertFalse(tax_line_allowed(LIABILITY_PAYMENT, self.tax_debit(amount="-10"), named))


class CounterpartyOfPartyCheckTest(TestCase):
	"""An invoice payment is posted without a person only when the row's IBAN is an IBAN of the invoice's party."""

	def preview(self, *codes: str) -> dict:
		return {"reasons": [{"code": code, "params": {"party": "Customer One"}} for code in codes]}

	def test_applies_to_the_payment_of_an_invoice_only(self):
		check = INVOICE_CHECKS[0]
		self.assertEqual(
			(check.name, check.actions), ("bank.counterparty_of_party", ("bank.invoice_payment",))
		)
		self.assertNotIn(check.name, REQUIRED_TO_EXECUTE)
		self.assertNotIn(check.name, {item.name for item in CHECKS})

	def test_passes_with_an_iban_of_the_party(self):
		result = counterparty_of_party(
			{},
			self.preview("invoice_number_found", "amount_equals_outstanding", "counterparty_iban_of_party"),
		)
		self.assertEqual(
			(outcome(result), result.reason.detail),
			((True, "counterparty_iban_of_party"), "party=Customer One"),
		)

	def test_fails_when_the_iban_is_not_checked_or_not_the_partys(self):
		for code in ("counterparty_iban_not_checked", "counterparty_iban_not_of_party"):
			with self.subTest(code=code):
				result = counterparty_of_party({}, self.preview("invoice_number_found", code))
				self.assertEqual(outcome(result), (False, code))

	def test_fails_without_a_word_on_the_iban(self):
		for preview in ({}, {"reasons": "none"}, {"reasons": ["a reason"]}, self.preview("partial_payment")):
			with self.subTest(preview=preview):
				result = counterparty_of_party({}, preview)
				self.assertEqual(outcome(result), (False, "field_unknown"))


class CounterpartyNotOtherPartyCheckTest(TestCase):
	"""A payment is never posted for the invoice's party, also not after a person confirmed it, when the row's IBAN is
	recorded for another party."""

	def preview(self, parties, party=("Supplier", "Supplier One")) -> dict:
		voucher = {"doctype": "Payment Entry", "party_type": party[0], "party": party[1]}
		return {"voucher": voucher, "counterparty_parties": parties}

	def test_applies_to_the_payment_of_an_invoice_only_and_protects_the_books(self):
		check = INVOICE_CHECKS[1]
		self.assertEqual(
			(check.name, check.actions), ("bank.counterparty_not_other_party", ("bank.invoice_payment",))
		)
		self.assertIn(check.name, REQUIRED_TO_EXECUTE)
		self.assertFalse(check.confirmation_only)

	def test_passes_when_no_other_party_has_the_iban(self):
		for parties in ([], [["Supplier", "Supplier One"]], (("Supplier", "Supplier One"),)):
			with self.subTest(parties=parties):
				result = counterparty_not_other_party({}, self.preview(parties))
				self.assertEqual(outcome(result), (True, "counterparty_iban_of_no_other_party"))

	def test_fails_when_another_party_has_the_iban(self):
		for parties in (
			[["Supplier", "Supplier Two"]],
			[["Supplier", "Supplier One"], ["Customer", "Supplier One"]],
			[["Supplier", "Supplier One"], ["Employee", "EMP-0001"]],
		):
			with self.subTest(parties=parties):
				result = counterparty_not_other_party({}, self.preview(parties))
				other = next(item for item in parties if list(item) != ["Supplier", "Supplier One"])
				self.assertEqual(
					(outcome(result), result.reason.detail),
					(
						(False, "counterparty_iban_of_other_party"),
						f"party={other[1]}; party_type={other[0]}",
					),
				)

	def test_the_parties_of_the_iban_go_into_the_preview_of_an_invoice_payment_only(self):
		preview = {"action": "bank.invoice_payment", "voucher": None}
		parties = [("Supplier", "Supplier Two"), ("Customer", "Customer One"), ("Supplier", "Supplier Two")]
		self.assertEqual(
			with_counterparty_parties(preview, parties),
			preview | {"counterparty_parties": [["Customer", "Customer One"], ["Supplier", "Supplier Two"]]},
		)
		fee = {"action": "bank.fee", "voucher": None}
		self.assertEqual(with_counterparty_parties(fee, parties), fee)

	def test_fails_without_what_it_reads(self):
		cases = {
			"no voucher": ({"counterparty_parties": []}, "field=voucher"),
			"a voucher without a party": (
				{"voucher": {"doctype": "Payment Entry"}, "counterparty_parties": []},
				"field=voucher",
			),
			"no parties": (self.preview(None), "field=counterparty_parties"),
			"parties of another form": (self.preview("Supplier Two"), "field=counterparty_parties"),
			"a party of another form": (self.preview([["Supplier"]]), "field=counterparty_parties"),
			"a party that is no text": (self.preview([["Supplier", 7]]), "field=counterparty_parties"),
		}
		for name, (preview, detail) in cases.items():
			with self.subTest(name):
				result = counterparty_not_other_party({}, preview)
				self.assertEqual((outcome(result), result.reason.detail), ((False, "field_unknown"), detail))
