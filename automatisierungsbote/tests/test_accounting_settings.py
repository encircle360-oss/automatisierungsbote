"""The settings of the accounting pack per company, read from the values of the document and checked before they
are saved: patterns of the safe subset, valid IBANs, the documented form of the JSON fields, and accounts of the
company of the right kind."""

import json
from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.accounting.liabilities import LiabilityPayee
from automatisierungsbote.packs.accounting.reading import NamedCounterparties
from automatisierungsbote.packs.accounting.settings import (
	ACCOUNT_FIELDS,
	TEXTS,
	AccountInfo,
	BankPostingSettings,
	LiabilityAccount,
	OwnBank,
	Problem,
	account_problems,
	bank_account_problems,
	lines,
	named_counterparties,
	problems,
	read_settings,
)
from automatisierungsbote.tests.accounting_data import (
	BANK_IBAN,
	BROKEN_IBAN,
	COMPANY,
	EMPLOYEE_IBAN,
	HOLDING_IBAN,
	SERVICE_IBAN,
	TAX_OFFICE_IBAN,
)

LIABILITIES = {
	"accounts": [
		{"role": "wage_tax", "account": "1741 - Wage tax - EXT", "period": "month"},
		{"role": "vat_prepayment", "account": "1780 - VAT prepayment - EXT", "period": "quarter"},
		{"role": "net_wages", "account": "1740 - Net wages - EXT"},
	],
	"payees": [
		{"roles": ["wage_tax", "vat_prepayment"], "ibans": [TAX_OFFICE_IBAN]},
		{"roles": ["net_wages"], "ibans": [EMPLOYEE_IBAN], "creditor_ids": [], "party": "EMP-0001"},
	],
}
OWN_BANKS = {"Giro - Example Bank": {"names": ["Example Bank"], "ibans": [BANK_IBAN]}}


def values(**fields: object) -> dict:
	base = {
		"company": COMPANY,
		"start_date": date(2027, 1, 1),
		"transit_account": "1360 - Transit - EXT",
		"transfer_window_days": 5,
		"max_automatic_amount": 5000.0,
		"sales_invoice_pattern": r"RE-\d{4}-\d{4}",
		"purchase_invoice_pattern": None,
		"fee_expense_account": "4970 - Bank charges - EXT",
		"interest_income_account": "2650 - Interest - EXT",
		"own_banks": json.dumps(OWN_BANKS),
		"service_bank_account": "Service - Example Pay",
		"service_event_codes": "T0300\nT0400, T0403",
		"service_counterparty_ibans": SERVICE_IBAN,
		"liabilities": json.dumps(LIABILITIES),
	}
	base.update(fields)
	return base


STOP = ({"iban": "de92 1234 5678 0000 0000 09", "reason": "Intercompany", "note": None},)


class ReadSettingsTest(TestCase):
	def test_reads_every_field(self):
		settings = read_settings(values(), STOP)
		self.assertEqual(settings.company, COMPANY)
		self.assertEqual(settings.start_date, date(2027, 1, 1))
		self.assertEqual(settings.transit_account, "1360 - Transit - EXT")
		self.assertEqual(settings.window_days, 5)
		self.assertEqual(settings.max_automatic_amount, Decimal("5000.0"))
		self.assertEqual(settings.sales_invoice_pattern, r"RE-\d{4}-\d{4}")
		self.assertIsNone(settings.purchase_invoice_pattern)
		self.assertEqual(settings.fee_expense_account, "4970 - Bank charges - EXT")
		self.assertEqual(settings.interest_income_account, "2650 - Interest - EXT")
		self.assertEqual(settings.own_bank("Giro - Example Bank"), OwnBank(("Example Bank",), (BANK_IBAN,)))
		self.assertEqual(settings.own_bank("Savings"), OwnBank())
		self.assertEqual(settings.service_bank_account, "Service - Example Pay")
		self.assertEqual(settings.service_event_codes, ("T0300", "T0400", "T0403"))
		self.assertEqual(settings.service_counterparty_ibans, (SERVICE_IBAN,))
		self.assertEqual(
			settings.liability_accounts,
			(
				LiabilityAccount("wage_tax", "1741 - Wage tax - EXT", "month"),
				LiabilityAccount("vat_prepayment", "1780 - VAT prepayment - EXT", "quarter"),
				LiabilityAccount("net_wages", "1740 - Net wages - EXT", "month"),
			),
		)
		self.assertEqual(
			settings.payees,
			(
				LiabilityPayee(("wage_tax", "vat_prepayment"), (TAX_OFFICE_IBAN,), ()),
				LiabilityPayee(("net_wages",), (EMPLOYEE_IBAN,), (), "EMP-0001"),
			),
		)
		self.assertEqual(settings.stopped_ibans, (HOLDING_IBAN,))
		self.assertEqual(settings.liability_account("net_wages").account, "1740 - Net wages - EXT")
		self.assertIsNone(settings.liability_account("social_security"))

	def test_json_given_as_mappings_and_empty_fields(self):
		settings = read_settings(
			values(
				own_banks=OWN_BANKS,
				liabilities=None,
				transfer_window_days=None,
				max_automatic_amount=0.0,
				start_date=None,
				service_event_codes=None,
				sales_invoice_pattern=" ",
			),
			(),
		)
		self.assertEqual(settings.own_bank("Giro - Example Bank").names, ("Example Bank",))
		self.assertEqual((settings.liability_accounts, settings.payees), ((), ()))
		self.assertEqual(settings.window_days, 5)
		self.assertIsNone(settings.max_automatic_amount)
		self.assertIsNone(settings.start_date)
		self.assertEqual(settings.service_event_codes, ())
		self.assertIsNone(settings.sales_invoice_pattern)
		self.assertEqual(settings.stopped_ibans, ())

	def test_what_cannot_be_read_is_left_empty(self):
		settings = read_settings(
			values(own_banks="{broken", liabilities="[1]", transfer_window_days=-1),
			({"iban": BROKEN_IBAN},),
		)
		self.assertEqual(settings.own_bank("Giro - Example Bank"), OwnBank())
		self.assertEqual((settings.liability_accounts, settings.payees), ((), ()))
		self.assertIsNone(settings.window_days)
		self.assertEqual(settings.stopped_ibans, ())

	def test_lines(self):
		self.assertEqual(lines("a\n b ,c;;\n"), ("a", "b", "c"))
		self.assertEqual(lines(None), ())
		self.assertEqual(lines(["x", " ", 3]), ("x",))


class NamedCounterpartiesTest(TestCase):
	def test_the_counterparties_the_settings_name_for_rules_of_their_own(self):
		settings = BankPostingSettings(
			company=COMPANY,
			service_counterparty_ibans=(SERVICE_IBAN,),
			payees=(
				LiabilityPayee(("wage_tax",), (TAX_OFFICE_IBAN,)),
				LiabilityPayee(("social_security",), (), ("DE98ZZZ09999999999",)),
				LiabilityPayee(("net_wages",), (EMPLOYEE_IBAN, TAX_OFFICE_IBAN), party="EMP-0001"),
			),
		)
		self.assertEqual(
			named_counterparties(settings),
			NamedCounterparties((SERVICE_IBAN,), (TAX_OFFICE_IBAN, EMPLOYEE_IBAN), ("DE98ZZZ09999999999",)),
		)
		self.assertEqual(named_counterparties(BankPostingSettings(company=COMPANY)), NamedCounterparties())


class ProblemsTest(TestCase):
	def test_valid_settings_have_none(self):
		self.assertEqual(problems(values(), STOP), ())
		self.assertEqual(problems(values(own_banks=None, liabilities=" ", max_automatic_amount=None), ()), ())

	def test_patterns_outside_the_safe_subset(self):
		found = problems(values(sales_invoice_pattern="(RE)-\\d+", purchase_invoice_pattern="[a-"), ())
		self.assertEqual(
			found,
			(
				Problem("sales_invoice_pattern", TEXTS.PATTERN),
				Problem("purchase_invoice_pattern", TEXTS.PATTERN),
			),
		)

	def test_ibans(self):
		found = problems(
			values(
				service_counterparty_ibans=BROKEN_IBAN,
				own_banks=json.dumps({"Giro": {"ibans": [BROKEN_IBAN]}}),
			),
			({"iban": BROKEN_IBAN}, {"iban": None}),
		)
		self.assertEqual(
			found,
			(
				Problem("service_counterparty_ibans", TEXTS.IBAN, BROKEN_IBAN),
				Problem("own_banks", TEXTS.IBAN, BROKEN_IBAN),
				Problem("stopped_counterparties", TEXTS.IBAN, BROKEN_IBAN),
				Problem("stopped_counterparties", TEXTS.IBAN, ""),
			),
		)

	def test_numbers(self):
		self.assertEqual(
			problems(values(transfer_window_days=-1, max_automatic_amount=-1.0), ()),
			(Problem("transfer_window_days", TEXTS.WINDOW), Problem("max_automatic_amount", TEXTS.AMOUNT)),
		)

	def test_the_form_of_the_json_fields(self):
		broken = (
			"{",
			"[]",
			json.dumps({"Giro": []}),
			json.dumps({"Giro": {"names": "Example Bank"}}),
			json.dumps({"Giro": {"names": [1]}}),
			json.dumps({"Giro": {"colour": ["red"]}}),
		)
		for value in broken:
			with self.subTest(own_banks=value):
				self.assertEqual(problems(values(own_banks=value), ()), (Problem("own_banks", TEXTS.FORM),))
		broken = (
			json.dumps({"accounts": [{"role": "wage_tax"}]}),
			json.dumps({"accounts": [{"role": "Wage Tax", "account": "A"}]}),
			json.dumps({"accounts": [{"role": "wage_tax", "account": "A", "period": "week"}]}),
			json.dumps(
				{"accounts": [{"role": "wage_tax", "account": "A"}, {"role": "wage_tax", "account": "B"}]}
			),
			json.dumps({"accounts": {}}),
			json.dumps({"payees": [{"roles": [], "ibans": [TAX_OFFICE_IBAN]}]}),
			json.dumps({"payees": [{"roles": ["wage_tax"]}]}),
			json.dumps({"accounts": [], "payees": [{"roles": ["wage_tax"], "ibans": [TAX_OFFICE_IBAN]}]}),
			json.dumps({"payees": [{"roles": ["wage_tax"], "ibans": [TAX_OFFICE_IBAN], "party": 1}]}),
			json.dumps({"payees": [1]}),
			json.dumps({"other": []}),
		)
		for value in broken:
			with self.subTest(liabilities=value):
				self.assertEqual(
					problems(values(liabilities=value), ()), (Problem("liabilities", TEXTS.FORM),)
				)
		self.assertEqual(
			problems(
				values(liabilities=json.dumps({"payees": [{"roles": ["wage_tax"], "ibans": [BROKEN_IBAN]}]})),
				(),
			),
			(Problem("liabilities", TEXTS.FORM), Problem("liabilities", TEXTS.IBAN, BROKEN_IBAN)),
		)

	def test_creditor_ids_alone_find_a_payee(self):
		liabilities = {
			"accounts": [{"role": "social_security", "account": "1742"}],
			"payees": [{"roles": ["social_security"], "creditor_ids": ["DE98ZZZ09999999999"]}],
		}
		self.assertEqual(problems(values(liabilities=json.dumps(liabilities)), ()), ())


def info(**fields: object) -> AccountInfo:
	base = {
		"company": COMPANY,
		"root_type": "Asset",
		"account_type": "",
		"is_group": False,
		"disabled": False,
	}
	base.update(fields)
	return AccountInfo(**base)


class AccountProblemsTest(TestCase):
	def accounts(self, **changes: AccountInfo | None) -> dict:
		accounts = {
			"transit_account": info(),
			"fee_expense_account": info(root_type="Expense"),
			"interest_income_account": info(root_type="Income"),
			"liabilities": info(root_type="Liability", account_type="Payable"),
		}
		accounts.update(changes)
		return {key: value for key, value in accounts.items() if value is not None}

	def test_the_fields_of_accounts(self):
		self.assertEqual(
			ACCOUNT_FIELDS,
			{
				"transit_account": ("Asset", "Liability"),
				"fee_expense_account": ("Expense",),
				"interest_income_account": ("Income",),
				"liabilities": ("Liability",),
			},
		)

	def test_accounts_of_the_right_kind_have_none(self):
		self.assertEqual(account_problems(COMPANY, self.accounts()), ())
		self.assertEqual(account_problems(COMPANY, self.accounts(fee_expense_account=None)), ())

	def test_the_transit_account_is_no_bank_or_cash_account(self):
		for kind in ("Bank", "Cash"):
			with self.subTest(kind=kind):
				self.assertEqual(
					account_problems(COMPANY, self.accounts(transit_account=info(account_type=kind))),
					(Problem("transit_account", TEXTS.TRANSIT_TYPE),),
				)

	def test_company_group_disabled_and_kind(self):
		self.assertEqual(
			account_problems(
				COMPANY,
				self.accounts(
					transit_account=info(company="Example Holding GmbH"),
					fee_expense_account=info(root_type="Expense", is_group=True),
					interest_income_account=info(root_type="Expense", disabled=True),
					liabilities=info(root_type="Liability", account_type="Tax"),
				),
			),
			(
				Problem("transit_account", TEXTS.COMPANY),
				Problem("fee_expense_account", TEXTS.GROUP),
				Problem("interest_income_account", TEXTS.DISABLED),
				Problem("interest_income_account", TEXTS.KIND),
			),
		)

	def test_a_tax_account_only_as_a_liability_account(self):
		tax = {"account_type": "Tax"}
		self.assertEqual(
			account_problems(COMPANY, self.accounts(liabilities=info(root_type="Liability", **tax))), ()
		)
		self.assertEqual(
			account_problems(
				COMPANY,
				self.accounts(
					transit_account=info(root_type="Liability", **tax),
					fee_expense_account=info(root_type="Expense", **tax),
					interest_income_account=info(root_type="Income", **tax),
				),
			),
			(
				Problem("transit_account", TEXTS.TAX),
				Problem("fee_expense_account", TEXTS.TAX),
				Problem("interest_income_account", TEXTS.TAX),
			),
		)
		self.assertEqual(
			account_problems(COMPANY, self.accounts(liabilities=info(root_type="Asset", **tax))),
			(Problem("liabilities", TEXTS.KIND), Problem("liabilities", TEXTS.TAX)),
		)

	def test_an_account_that_does_not_exist(self):
		self.assertEqual(
			account_problems(COMPANY, {"transit_account": None}), (Problem("transit_account", TEXTS.MISSING),)
		)

	def test_several_accounts_of_one_field(self):
		self.assertEqual(
			account_problems(
				COMPANY,
				[("liabilities", info(root_type="Liability")), ("liabilities", info(root_type="Asset"))],
			),
			(Problem("liabilities", TEXTS.KIND),),
		)

	def test_bank_accounts_of_the_company(self):
		self.assertEqual(
			bank_account_problems(
				COMPANY,
				[
					("service_bank_account", COMPANY),
					("own_banks", "Example Holding GmbH"),
					("own_banks", None),
				],
			),
			(Problem("own_banks", TEXTS.BANK_ACCOUNT), Problem("own_banks", TEXTS.BANK_ACCOUNT)),
		)

	def test_every_text_is_a_template_with_its_placeholders(self):
		for text in TEXTS:
			with self.subTest(text=text):
				self.assertTrue(text.endswith("."))
				self.assertIn("{0}", text)
