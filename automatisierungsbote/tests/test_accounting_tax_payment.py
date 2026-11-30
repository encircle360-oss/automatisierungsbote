"""The action `bank.tax_payment`: one Bank Entry that splits a debit of the tax office or the municipality, or a refund
from it, over the accounts the rule names for its taxes; what it may post to accounts of type Tax; how a person sees
the split; how a shadow decision is compared; and which voucher a person posted suggests it."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.canonical import canonical_json
from automatisierungsbote.core.display import Formatter, Term, number_text, render, text
from automatisierungsbote.core.registry import RULE_COMPANY, ParameterType
from automatisierungsbote.core.results import Agreement
from automatisierungsbote.packs.accounting import views
from automatisierungsbote.packs.accounting.actions import ACTIONS
from automatisierungsbote.packs.accounting.actions.account_posting import ACCOUNT_POSTING
from automatisierungsbote.packs.accounting.actions.liability_payment import LIABILITY_PAYMENT
from automatisierungsbote.packs.accounting.actions.tax_payment import (
	ACTION,
	PARAMETERS,
	TAX_PAYMENT,
	account_fits,
	accounts_of,
	build_tax_payment,
)
from automatisierungsbote.packs.accounting.checks import CHECKS, no_tax_line, tax_line_allowed
from automatisierungsbote.packs.accounting.comparison import (
	Settlement,
	Voucher,
	VoucherLine,
	compare_settlement,
)
from automatisierungsbote.packs.accounting.records import OpenLiability
from automatisierungsbote.packs.accounting.settings import AccountInfo
from automatisierungsbote.packs.accounting.suggestions import suggested_action
from automatisierungsbote.packs.accounting.taxes import TaxAccountRole
from automatisierungsbote.tests.accounting_data import COMPANY, TAX_OFFICE_IBAN, row
from automatisierungsbote.tests.test_accounting_plans import RULE, SETTINGS, SITE, context

DAY = date(2026, 11, 10)
START = date(2026, 1, 1)
ACCOUNTS = {
	"wage_tax_account": "1741 Wage tax",
	"vat_prepayment_account": "1780 VAT prepayment",
	"vat_earlier_years_account": "1791 VAT earlier years",
	"trade_tax_account": "4320 Trade tax",
}
PARAMETERS_OF_RULE = {"rule": RULE, **ACCOUNTS}
DEBIT = row(
	amount=Decimal("-1602.50"),
	booking_date=DAY,
	counterparty_iban=TAX_OFFICE_IBAN,
	text="StNr 000/000/00000 Lohnsteuer Okt.26 412,50 Umsatzsteuer Sep.26 1.190,00 EREF: 0000",
)
TYPES = {"Giro account": "Bank", "1780 VAT prepayment": "Tax", "1791 VAT earlier years": "Tax"}
ROOTS = {
	"1741 Wage tax": "Liability",
	"1780 VAT prepayment": "Liability",
	"1791 VAT earlier years": "Liability",
	"4320 Trade tax": "Expense",
}


TAX_LIABILITY = AccountInfo(COMPANY, "Liability", "Tax", False, False)
EXPENSE = AccountInfo(COMPANY, "Expense", "", False, False)


def tax_context(bank_row=DEBIT, **changes):
	values = {
		"site": replace(SITE, unallocated=abs(bank_row.amount)),
		"account_types": TYPES,
		"root_types": ROOTS,
		"settings": replace(SETTINGS, liability_accounts=(), start_date=START),
		**changes,
	}
	return context(bank_row, **values)


def lines(preview) -> list[tuple]:
	return [(line["account"], line["debit"], line["credit"]) for line in preview["voucher"]["lines"]]


class BuildTaxPaymentTest(TestCase):
	def test_splits_the_debit_over_the_accounts_of_the_rule(self):
		preview = build_tax_payment(tax_context(), PARAMETERS_OF_RULE)
		self.assertEqual(preview["status"], "certain")
		self.assertEqual(
			lines(preview),
			[
				("1741 Wage tax", Decimal("412.50"), Decimal(0)),
				("1780 VAT prepayment", Decimal("1190.00"), Decimal(0)),
				("Giro account", Decimal(0), Decimal("1602.50")),
			],
		)
		self.assertEqual(
			preview["voucher"]["user_remark"],
			"Automatisierungsbote bank.transfers v2, Bank Transaction row-1: Wage tax 2026-10 412.50, "
			"VAT 2026-09 1190.00",
		)
		self.assertEqual(
			preview["tax_accounts"], ["1741 Wage tax", "1780 VAT prepayment", "1791 VAT earlier years"]
		)
		self.assertEqual([item["code"] for item in preview["reasons"]], ["tax_part", "tax_part"])
		canonical_json(preview)

	def test_a_voucher_on_tax_accounts_of_the_rule_passes_every_check(self):
		preview = build_tax_payment(tax_context(), PARAMETERS_OF_RULE)
		results = {check.name: check.evaluate({}, preview) for check in CHECKS}
		self.assertEqual([name for name, result in results.items() if not result.passed], [])
		self.assertEqual(results["bank.no_tax_line"].reason.code, "tax_accounts_of_rule")
		self.assertEqual(results["bank.no_tax_line"].reason.detail, "accounts=1780 VAT prepayment")

	def test_a_tax_account_of_another_root_type_is_refused(self):
		roots = {**ROOTS, "1780 VAT prepayment": "Asset"}
		preview = build_tax_payment(tax_context(root_types=roots), PARAMETERS_OF_RULE)
		self.assertEqual(preview["status"], "certain")
		self.assertEqual(no_tax_line({}, preview).reason.code, "tax_line")

	def test_a_refund_credits_the_account_of_its_tax(self):
		refund = replace(DEBIT, amount=Decimal("75.00"), text="Erstattung Umsatzsteuer 25 75,00")
		preview = build_tax_payment(tax_context(refund), PARAMETERS_OF_RULE)
		self.assertEqual(
			lines(preview),
			[
				("1791 VAT earlier years", Decimal(0), Decimal("75.00")),
				("Giro account", Decimal("75.00"), Decimal(0)),
			],
		)
		self.assertEqual(no_tax_line({}, preview).reason.code, "tax_accounts_of_rule")
		self.assertTrue(preview["voucher"]["user_remark"].endswith(": VAT 2025 75.00"))

	def test_the_periods_of_a_special_prepayment_and_a_due_date_in_the_remark(self):
		cases = (
			(
				"Umsatzsteuer SVZ 26 300,00",
				{"vat_special_prepayment_account": "1781"},
				"VAT special prepayment 2026 300.00",
			),
			("Gewerbesteuer faellig 15.08.2026", {}, "Trade tax due 2026-08-15 300.00"),
			("Gewerbesteuer", {}, "Trade tax 300.00"),
		)
		for text_of_row, accounts, ending in cases:
			with self.subTest(text=text_of_row):
				paid = replace(
					DEBIT, amount=Decimal("-300.00"), text=text_of_row, booking_date=date(2026, 8, 14)
				)
				preview = build_tax_payment(tax_context(paid), PARAMETERS_OF_RULE | accounts)
				self.assertTrue(preview["voucher"]["user_remark"].endswith(f": {ending}"), preview)

	def test_a_text_not_understood_or_an_account_not_named_posts_nothing(self):
		for paid, parameters in (
			(replace(DEBIT, text="Lohnsteuer Okt.26 412,50 Zinsen 1.190,00"), PARAMETERS_OF_RULE),
			(DEBIT, {"rule": RULE, "wage_tax_account": "1741 Wage tax", "vat_prepayment_account": " "}),
			(replace(DEBIT, amount=Decimal("-1602.00")), PARAMETERS_OF_RULE),
		):
			with self.subTest(paid=paid, parameters=parameters):
				preview = build_tax_payment(tax_context(paid), parameters)
				self.assertEqual((preview["status"], preview["voucher"]), ("not certain", None))

	def test_a_remark_that_is_not_valid_posts_nothing(self):
		preview = build_tax_payment(tax_context(), PARAMETERS_OF_RULE | {"remark": "{unknown}"})
		self.assertEqual(preview["voucher"], None)
		self.assertEqual(preview["reasons"][-1], {"code": "setting_invalid", "params": {"setting": "remark"}})

	def test_clears_the_posted_wage_tax_with_its_party(self):
		settings = replace(SETTINGS, start_date=START)
		liabilities = (OpenLiability("wage_tax", COMPANY, Decimal("412.50"), "2026-10", "Tax Office"),)
		parameters = PARAMETERS_OF_RULE | {"wage_tax_account": "Wage tax"}
		preview = build_tax_payment(
			tax_context(
				settings=settings,
				liabilities=liabilities,
				party_types={("wage_tax", "Tax Office"): "Supplier"},
			),
			parameters,
		)
		self.assertEqual(preview["status"], "certain")
		line = preview["voucher"]["lines"][1]
		self.assertEqual(
			(line["account"], line["debit"], line["party_type"], line["party"]),
			("Wage tax", Decimal("412.50"), "Supplier", "Tax Office"),
		)
		self.assertEqual(preview["reasons"][-1]["code"], "tax_liability_cleared")
		without_type = build_tax_payment(tax_context(settings=settings, liabilities=liabilities), parameters)
		self.assertEqual(without_type["reasons"][-1]["params"], {"setting": "party_type"})
		not_posted = build_tax_payment(tax_context(settings=settings), parameters)
		self.assertEqual(not_posted["reasons"][-1]["code"], "tax_liability_not_open")


class ParametersTest(TestCase):
	def test_each_tax_account_is_a_link_to_an_account_of_the_company(self):
		self.assertEqual(
			[parameter.key for parameter in PARAMETERS],
			[*(role.value for role in TaxAccountRole), "remark"],
		)
		roots = {}
		for parameter in PARAMETERS[:-1]:
			with self.subTest(parameter=parameter.key):
				self.assertEqual((parameter.type, parameter.document_type), (ParameterType.LINK, "Account"))
				fields = {item.field: item for item in parameter.filters}
				self.assertIs(fields["company"].value, RULE_COMPANY)
				self.assertEqual(fields["is_group"].value, 0)
				self.assertEqual(
					(fields["account_type"].operator, fields["account_type"].value),
					("not in", ("Bank", "Cash")),
				)
				roots[parameter.key] = fields["root_type"].value
		self.assertEqual(roots["wage_tax_account"], "Liability")
		self.assertEqual(roots["vat_prepayment_account"], "Liability")
		self.assertEqual(roots["trade_tax_account"], ("Liability", "Expense"))
		self.assertEqual(roots["late_payment_charge_account"], "Expense")

	def test_the_accounts_of_the_rule(self):
		self.assertEqual(
			accounts_of({"wage_tax_account": "1741", "trade_tax_account": "", "remark": "x", "rule": {}}),
			{"wage_tax_account": "1741"},
		)
		self.assertIn(TAX_PAYMENT, ACTIONS)


class TaxLineTest(TestCase):
	"""A payment to the tax office or a refund from it may post to the tax accounts its rule names with root type
	Liability, on either side; nothing else of it may post to an account of type Tax."""

	def tax_line(self, debit="10", credit="0", account="1780 VAT prepayment") -> dict:
		return {"account": account, "debit": Decimal(debit), "credit": Decimal(credit), "account_type": "Tax"}

	def test_the_rule_for_one_line(self):
		named = frozenset({"1780 VAT prepayment"})
		self.assertTrue(tax_line_allowed(TAX_PAYMENT, self.tax_line(), named))
		self.assertTrue(tax_line_allowed(TAX_PAYMENT, self.tax_line("0", "10"), named))
		self.assertFalse(tax_line_allowed(TAX_PAYMENT, self.tax_line("10", "10"), named))
		self.assertFalse(tax_line_allowed(TAX_PAYMENT, self.tax_line("0", "0"), named))
		self.assertFalse(tax_line_allowed(TAX_PAYMENT, self.tax_line("-10"), named))
		self.assertFalse(tax_line_allowed(TAX_PAYMENT, self.tax_line(account="1576 Input tax"), named))
		self.assertFalse(tax_line_allowed(LIABILITY_PAYMENT, self.tax_line("0", "10"), named))

	def test_the_accounts_come_from_the_preview_of_the_tax_payment_only(self):
		voucher = {"doctype": "Journal Entry", "lines": [self.tax_line()]}
		preview = {"action": TAX_PAYMENT, "voucher": voucher, "tax_accounts": ["1780 VAT prepayment"]}
		self.assertTrue(no_tax_line({}, preview).passed)
		for changed in (
			{"tax_accounts": "1780 VAT prepayment"},
			{"tax_accounts": [], "liability_accounts": ["1780 VAT prepayment"]},
			{"action": LIABILITY_PAYMENT, "liability_accounts": [], "tax_accounts": ["1780 VAT prepayment"]},
		):
			with self.subTest(changed=changed):
				self.assertFalse(no_tax_line({}, preview | changed).passed)


FORMATTER = Formatter(number=lambda value: number_text(value))


class ViewsTest(TestCase):
	def said(self, code: str, **params) -> str:
		return text(views.sentence(code, params), FORMATTER)

	def test_each_part_is_shown_with_its_tax_and_period(self):
		part = {"tax": "wage_tax", "amount": "412.5", "account": "1741 Wage tax"}
		self.assertEqual(
			self.said("tax_part", period="2026-10", period_kind="month", **part),
			"Wage tax for 2026-10: 412.50 to 1741 Wage tax.",
		)
		self.assertEqual(
			self.said("tax_part", period="2026", period_kind="special_prepayment", **part | {"tax": "vat"}),
			"VAT, special prepayment for 2026: 412.50 to 1741 Wage tax.",
		)
		self.assertEqual(
			self.said("tax_part", period="2026-08-15", period_kind="due_date", **part | {"tax": "trade_tax"}),
			"Trade tax due on 2026-08-15: 412.50 to 1741 Wage tax.",
		)
		self.assertEqual(
			self.said("tax_part", period="", period_kind="", **part | {"tax": "trade_tax"}),
			"Trade tax: 412.50 to 1741 Wage tax.",
		)
		self.assertEqual(views.sentence("tax_part", {"tax": "odd"}).values["tax"], "odd")

	def test_why_a_text_is_not_understood(self):
		self.assertEqual(
			self.said("tax_text_not_understood", tax="vat"),
			"The text names the tax VAT, but not with a period and an amount in a form the rule reads.",
		)
		self.assertEqual(
			self.said("tax_parts_do_not_add_up", amount="1602", total="1602.5"),
			"The taxes the text names add up to 1,602.50, not to the amount 1,602.00.",
		)
		self.assertEqual(
			self.said("setting_invalid", setting="vat_prepayment_account"),
			"A setting is missing or not valid: VAT Prepayment Account.",
		)

	def test_the_proposal_names_the_voucher_and_every_part(self):
		proposal = views.describe_proposal(build_tax_payment(tax_context(), PARAMETERS_OF_RULE))
		self.assertEqual(
			render(proposal.headline, FORMATTER),
			"Proposed: taxes, 1741 Wage tax, 1780 VAT prepayment against Giro account",
		)
		self.assertEqual(
			[render(item, FORMATTER) for item in proposal.why],
			[
				"Wage tax for 2026-10: 412.50 to 1741 Wage tax.",
				"VAT for 2026-09: 1,190.00 to 1780 VAT prepayment.",
			],
		)

	def test_the_names_of_the_taxes_are_translated(self):
		self.assertIsInstance(views.sentence("tax_part", {"tax": "vat"}).values["tax"], Term)
		self.assertLessEqual(set(views.TAX_NAMES.values()), set(views.TEXTS))


def journal_entry(*lines: tuple[str, str, str]) -> Voucher:
	return Voucher(
		"Journal Entry",
		"ACC-JV-2026-00001",
		DAY,
		lines=tuple(
			VoucherLine(account, Decimal(debit), Decimal(credit)) for account, debit, credit in lines
		),
	)


class ComparisonTest(TestCase):
	def compare(self, voucher: Voucher, action=TAX_PAYMENT):
		preview = build_tax_payment(tax_context(), PARAMETERS_OF_RULE) | {"action": action}
		return compare_settlement(preview, Settlement("row-1", False, Decimal(0), (voucher,)))

	def test_the_same_split_agrees(self):
		posted = journal_entry(
			("1741 Wage tax", "412.50", "0"),
			("1780 VAT prepayment", "1190.00", "0"),
			("Giro account", "0", "1602.50"),
		)
		self.assertEqual(self.compare(posted).agreement, Agreement.AGREED)

	def test_the_parts_of_one_account_count_by_their_sum(self):
		preview = build_tax_payment(
			tax_context(
				replace(
					DEBIT,
					amount=Decimal("-1190.00"),
					text="Umsatzsteuer Sep.26 1.000,00 Umsatzsteuer Aug.26 190,00",
				)
			),
			PARAMETERS_OF_RULE,
		)
		merged = journal_entry(("1780 VAT prepayment", "1190.00", "0"), ("Giro account", "0", "1190.00"))
		split = journal_entry(
			("1780 VAT prepayment", "1000.00", "0"),
			("1780 VAT prepayment", "190.00", "0"),
			("Giro account", "0", "1190.00"),
		)
		other = journal_entry(("1780 VAT prepayment", "1189.00", "0"), ("Giro account", "0", "1189.00"))
		for voucher, agreement in (
			(merged, Agreement.AGREED),
			(split, Agreement.AGREED),
			(other, Agreement.DISAGREED),
		):
			with self.subTest(voucher=voucher):
				found = compare_settlement(preview, Settlement("row-1", False, Decimal(0), (voucher,)))
				self.assertEqual(found.agreement, agreement)

	def test_another_split_disagrees(self):
		posted = journal_entry(
			("1741 Wage tax", "1190.00", "0"),
			("1780 VAT prepayment", "412.50", "0"),
			("Giro account", "0", "1602.50"),
		)
		self.assertEqual(self.compare(posted).reason.code, "other_amounts")

	def test_other_actions_still_count_each_line(self):
		merged = journal_entry(("1741 Wage tax", "412.50", "0"), ("1741 Wage tax", "0", "0"))
		self.assertEqual(self.compare(merged, "bank.fee").reason.code, "other_accounts")


class SuggestionTest(TestCase):
	def journal(self, *lines, party=None):
		return {
			"doctype": "Journal Entry",
			"lines": [
				{"account": account, "debit": Decimal(debit), "credit": Decimal(credit), "party": party}
				for account, debit, credit in lines
			],
		}

	def test_a_split_between_the_bank_and_several_accounts_suggests_the_tax_payment(self):
		voucher = self.journal(
			("1741 Wage tax", 4, 0), ("1780 VAT prepayment", 6, 0), ("Giro account", 0, 10)
		) | {"account_infos": {"1741 Wage tax": TAX_LIABILITY, "1780 VAT prepayment": TAX_LIABILITY}}
		self.assertEqual(suggested_action(voucher, SETTINGS, "Giro account"), TAX_PAYMENT)

	def test_the_split_suggests_the_tax_payment_only_when_each_account_fits_one_of_its_parameters(self):
		fitting = {"1741 Wage tax": TAX_LIABILITY, "4320 Trade tax": EXPENSE}
		voucher = self.journal(("1741 Wage tax", 4, 0), ("4320 Trade tax", 6, 0), ("Giro account", 0, 10))
		self.assertEqual(
			suggested_action(voucher | {"account_infos": fitting}, SETTINGS, "Giro account"), TAX_PAYMENT
		)
		for name, info in (
			("an asset", replace(EXPENSE, root_type="Asset")),
			("an income", replace(EXPENSE, root_type="Income")),
			("a group", replace(EXPENSE, is_group=True)),
			("a disabled account", replace(EXPENSE, disabled=True)),
			("another company", replace(EXPENSE, company="Another Company Ltd")),
			("a cash account", replace(TAX_LIABILITY, account_type="Cash")),
			("an unknown account", None),
		):
			infos = {"1741 Wage tax": TAX_LIABILITY} | ({"4320 Trade tax": info} if info else {})
			with self.subTest(other=name):
				self.assertIsNone(
					suggested_action(voucher | {"account_infos": infos}, SETTINGS, "Giro account")
				)
		self.assertIsNone(suggested_action(voucher, SETTINGS, "Giro account"))

	def test_an_account_fits_when_it_meets_the_filters_of_one_account_parameter(self):
		self.assertTrue(account_fits(TAX_LIABILITY, COMPANY))
		self.assertTrue(account_fits(EXPENSE, COMPANY))
		self.assertFalse(account_fits(replace(EXPENSE, root_type="Asset"), COMPANY))
		self.assertFalse(account_fits(TAX_LIABILITY, "Another Company Ltd"))
		self.assertFalse(account_fits(None, COMPANY))

	def test_one_account_or_a_party_suggests_nothing_of_it(self):
		one = self.journal(("4320 Trade tax", 10, 0), ("Giro account", 0, 10))
		with_party = self.journal(
			("Rent", 4, 0), ("Deposit", 6, 0), ("Giro account", 0, 10), party="Landlord"
		)
		self.assertEqual(suggested_action(one, SETTINGS, "Giro account"), ACCOUNT_POSTING)
		for voucher in (with_party, {"doctype": "Journal Entry", "lines": "x"}):
			with self.subTest(voucher=voucher):
				self.assertIsNone(suggested_action(voucher, SETTINGS, "Giro account"))

	def test_the_declaration_of_the_action(self):
		self.assertEqual(ACTION.name, TAX_PAYMENT)
		self.assertEqual([entry.case for entry in ACTION.starter], ["tax_office"])
		self.assertEqual(ACTION.starter[0].replaces, ("wage_tax",))
