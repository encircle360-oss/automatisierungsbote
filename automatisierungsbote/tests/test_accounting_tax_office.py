"""The payment to and the refund from the tax office on an ERPNext site: one Bank Entry split by the text over the
accounts the rule names, read back, reconciled and undone; a posted wage tax liability cleared exactly; and the rule
on accounts of type Tax applied with what the site holds. The periods in the texts follow the date of the rows, so
that a test run in January reads December as the year before."""

import json
from datetime import timedelta
from decimal import Decimal

import frappe

from automatisierungsbote.packs.accounting import site
from automatisierungsbote.tests.helpers import site_guard
from automatisierungsbote.tests.test_accounting_site import (
	ACTOR,
	COMPANY,
	DAY,
	GIRO,
	TAX_OFFICE_IBAN,
	AccountingSiteTestCase,
	account,
	acting_as,
	balance,
	ledger,
	make_account,
	save_settings,
	transaction,
	transaction_state,
)

setUpModule, tearDownModule = site_guard()

ACTION = "bank.tax_payment"
LAST_MONTH = DAY.replace(day=1) - timedelta(days=1)
PERIOD = f"{LAST_MONTH.month:02d}/{LAST_MONTH.year}"


def payroll_settings() -> str:
	"""Liabilities whose wage tax the payroll journal posts on an account of its own."""
	return json.dumps(
		{
			"accounts": [{"role": "wage_tax", "account": account("Wage tax of the payroll")}],
			"payees": [{"roles": ["wage_tax"], "ibans": [TAX_OFFICE_IBAN]}],
		}
	)


class TaxPaymentTest(AccountingSiteTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_account("Wage tax direct", "Current Liabilities", "Liability")
		make_account("Wage tax of the payroll", "Current Liabilities", "Liability")
		make_account("VAT earlier years", "Duties and Taxes", "Liability")
		if not frappe.db.exists("Fiscal Year", {"year_start_date": f"{LAST_MONTH.year}-01-01"}):
			frappe.get_doc(
				{
					"doctype": "Fiscal Year",
					"year": f"Example {LAST_MONTH.year}",
					"year_start_date": f"{LAST_MONTH.year}-01-01",
					"year_end_date": f"{LAST_MONTH.year}-12-31",
				}
			).insert()

	def accounts(self, **changes) -> dict:
		return {
			"wage_tax_account": account("Wage tax direct"),
			"vat_prepayment_account": account("Value added tax"),
			"vat_prior_year_account": account("Value added tax"),
			"vat_earlier_years_account": account("VAT earlier years"),
			"trade_tax_account": account("Trade tax"),
			**changes,
		}

	def debit(self, amount, text: str) -> str:
		return transaction(GIRO, DAY, withdrawal=amount, bank_party_iban=TAX_OFFICE_IBAN, description=text)

	def test_a_debit_is_split_over_the_accounts_of_its_taxes(self):
		vat, wage_tax = account("Value added tax"), account("Wage tax direct")
		before = balance(vat), balance(wage_tax)
		name = self.debit(1000, f"StNr 000/000/00000 Lohnsteuer {PERIOD} 300,00 Umsatzsteuer {PERIOD} 700,00")
		preview, out = self.run_action(ACTION, name, **self.accounts())
		self.assertEqual(self.checks(ACTION, preview)["bank.no_tax_line"], (True, "tax_accounts_of_rule"))
		self.assertEqual(preview["tax_accounts"], sorted({vat, wage_tax, account("VAT earlier years")}))
		self.assertEqual(
			ledger("Journal Entry", out["name"]),
			[
				(account("Giro"), Decimal(0), Decimal(1000), None, DAY),
				(vat, Decimal(700), Decimal(0), None, DAY),
				(wage_tax, Decimal(300), Decimal(0), None, DAY),
			],
		)
		remark = frappe.db.get_value("Journal Entry", out["name"], "user_remark")
		self.assertTrue(remark.endswith(f"Wage tax {LAST_MONTH:%Y-%m} 300.00, VAT {LAST_MONTH:%Y-%m} 700.00"))
		self.assertEqual((balance(vat), balance(wage_tax)), (before[0] + 700, before[1] + 300))
		self.undo(ACTION, out, Decimal(1000))
		self.assertEqual((balance(vat), balance(wage_tax)), before)

	def test_a_refund_credits_the_account_of_its_tax(self):
		earlier = account("VAT earlier years")
		name = transaction(
			GIRO,
			DAY,
			deposit=75,
			bank_party_iban=TAX_OFFICE_IBAN,
			description=f"Erstattung Umsatzsteuer {DAY.year - 1} 75,00",
		)
		_preview, out = self.run_action(ACTION, name, **self.accounts())
		self.assertEqual(
			ledger("Journal Entry", out["name"]),
			sorted(
				[
					(account("Giro"), Decimal(75), Decimal(0), None, DAY),
					(earlier, Decimal(0), Decimal(75), None, DAY),
				]
			),
		)
		self.undo(ACTION, out, Decimal(75))

	def test_the_posted_wage_tax_is_cleared_exactly(self):
		payroll = account("Wage tax of the payroll")
		save_settings(liabilities=payroll_settings())
		try:
			text = f"Lohnsteuer {PERIOD} 320,00 Umsatzsteuer {PERIOD} 680,00"
			waiting = self.debit(1000, text)
			preview = self.preview(ACTION, waiting, **self.accounts(wage_tax_account=payroll))
			self.assertEqual(preview["status"], "not certain")
			self.assertEqual(preview["reasons"][-1]["code"], "tax_liability_not_open")
			posted = self.post_wage_tax(payroll, 320)
			self.addCleanup(posted.cancel)
			preview, out = self.run_action(ACTION, waiting, **self.accounts(wage_tax_account=payroll))
			self.assertEqual(preview["reasons"][-1]["code"], "tax_liability_cleared")
			self.assertIn(
				(payroll, Decimal(320), Decimal(0), None, DAY), ledger("Journal Entry", out["name"])
			)
			self.assertEqual(balance(payroll), Decimal(0))
			self.undo(ACTION, out, Decimal(1000))
		finally:
			save_settings()

	def post_wage_tax(self, liability: str, amount):
		document = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"company": COMPANY,
				"posting_date": LAST_MONTH,
				"accounts": [
					{
						"account": account("Wages"),
						"debit_in_account_currency": amount,
						"cost_center": frappe.db.get_value("Company", COMPANY, "cost_center"),
					},
					{"account": liability, "credit_in_account_currency": amount},
				],
			}
		).insert()
		document.submit()
		return document

	def test_a_tax_account_of_another_root_type_is_refused(self):
		"""The trade tax expense account of the test company is of type Tax: no voucher of the pack may post to it."""
		self.assertEqual(
			frappe.db.get_value("Account", account("Trade tax"), ["account_type", "root_type"]),
			("Tax", "Expense"),
		)
		name = self.debit(400, "Gewerbesteuer faellig 15.11.2026")
		preview = self.preview(ACTION, name, **self.accounts())
		self.assertEqual(preview["status"], "certain")
		self.assertEqual(self.failed(ACTION, preview), {"bank.no_tax_line": "tax_line"})
		with acting_as(ACTOR), self.assertRaises(site.Refused):
			self.registry.action(ACTION).execute(preview)
		self.assertEqual(transaction_state(name), ("Unreconciled", Decimal(400)))

	def test_a_tax_account_the_preview_names_wrongly_is_refused_at_execution(self):
		name = self.debit(1000, f"Lohnsteuer {PERIOD} 300,00 Umsatzsteuer {PERIOD} 700,00")
		preview = self.preview(ACTION, name, **self.accounts())
		preview["tax_accounts"] = [*preview["tax_accounts"], account("Trade tax")]
		(vat,) = [
			line for line in preview["voucher"]["lines"] if line["account"] == account("Value added tax")
		]
		vat["account"] = account("Trade tax")
		self.assertEqual(self.failed(ACTION, preview), {})
		with acting_as(ACTOR), self.assertRaises(site.Refused):
			self.registry.action(ACTION).execute(preview)
		self.assertEqual(transaction_state(name), ("Unreconciled", Decimal(1000)))

	def test_a_text_not_understood_posts_nothing(self):
		name = self.debit(1000, f"Lohnsteuer {PERIOD} 300,00 Zinsen {PERIOD} 700,00")
		preview = self.preview(ACTION, name, **self.accounts())
		self.assertEqual((preview["status"], preview["voucher"]), ("not certain", None))
		self.assertEqual(preview["reasons"][0]["code"], "tax_type_unknown")
