"""Suggestions for the accounts of the rule of the tax office: for each account parameter, the accounts of the company
that earlier bookings of the tax office's rows used, the wage tax account of the settings, and the accounts the German
charts number or name for that tax. History outranks the chart, and every suggestion says why it is made; the manager
confirms each before the rule is released."""

from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.registry import ParameterSuggestion
from automatisierungsbote.packs.accounting import tax_accounts
from automatisierungsbote.packs.accounting.actions.tax_payment import PARAMETERS
from automatisierungsbote.packs.accounting.settings import AccountInfo
from automatisierungsbote.packs.accounting.tax_accounts import (
	CHART_NUMBERS,
	MAX_SUGGESTIONS,
	WHY,
	ChartAccount,
	TaxBooking,
	booked_accounts,
	condition_ibans,
	suggest_tax_accounts,
)
from automatisierungsbote.packs.accounting.taxes import TaxAccountRole
from automatisierungsbote.tests.accounting_data import (
	BROKEN_IBAN,
	COMPANY,
	OTHER_COMPANY,
	SUPPLIER_IBAN,
	TAX_OFFICE_IBAN,
)

MUNICIPALITY_IBAN = "DE32123456780000000022"
BANK = "1200 - Bank - EXT"
PAID = date(2026, 10, 12)


def chart_account(
	name: str, number: str | None, root_type: str = "Liability", **fields: object
) -> ChartAccount:
	info = {
		"company": COMPANY,
		"root_type": root_type,
		"account_type": "",
		"is_group": False,
		"disabled": False,
	}
	full = f"{number} - {name} - EXT" if number else f"{name} - EXT"
	return ChartAccount(full, name, number, AccountInfo(**(info | fields)))


SKR03 = (
	chart_account("Verbindlichkeiten aus Lohn- und Kirchensteuer", "1741"),
	chart_account("Umsatzsteuer-Vorauszahlung", "1780", account_type="Tax"),
	chart_account("Umsatzsteuer-Vorauszahlung 1/11", "1781"),
	chart_account("Umsatzsteuerverbindlichkeiten Vorjahr", "1790"),
	chart_account("Umsatzsteuerverbindlichkeiten frühere Jahre", "1791"),
	chart_account("Körperschaftsteuer", "2200", "Expense"),
	chart_account("Körperschaftsteuer für Vorjahre", "2203", "Expense"),
	chart_account("Solidaritätszuschlag", "2208", "Expense"),
	chart_account("Solidaritätszuschlag für Vorjahre", "2209", "Expense"),
	chart_account("Steuerlich abzugsfähige andere Nebenleistungen zu Steuern", "2103", "Expense"),
	chart_account("Gewerbesteuer", "4320", "Expense"),
	chart_account("Umsatzsteuer 19 %", "1776", account_type="Tax"),
	chart_account("Bank", "1200", "Asset", account_type="Bank"),
)


def keys(found: dict, role: TaxAccountRole) -> list[str]:
	return [item.value for item in found.get(role.value, ())]


def booking(text: str, *lines: tuple[str, str], day: date = PAID, **fields: object) -> TaxBooking:
	"""An earlier row of the tax office paid on `day`, with the Journal Entry a person posted for it: each line an
	account and its debit, a negative amount for a credit, and the bank's line for the whole."""
	total = sum((Decimal(amount) for _account, amount in lines), Decimal(0))
	voucher = {
		"doctype": "Journal Entry",
		"lines": [
			*(
				{
					"account": account,
					"debit": max(Decimal(amount), Decimal(0)),
					"credit": max(-Decimal(amount), Decimal(0)),
				}
				for account, amount in lines
			),
			{"account": BANK, "debit": max(-total, Decimal(0)), "credit": max(total, Decimal(0))},
		],
	}
	return TaxBooking(day, text, voucher | fields.pop("voucher", {}), fields.pop("bank_ledger", BANK))


class ChartTest(TestCase):
	def test_each_parameter_is_offered_the_account_the_german_charts_number_for_it(self):
		found = suggest_tax_accounts(SKR03, COMPANY, ())
		self.assertEqual(
			{role: keys(found, role)[:1] for role in TaxAccountRole},
			{
				TaxAccountRole.WAGE_TAX: ["1741 - Verbindlichkeiten aus Lohn- und Kirchensteuer - EXT"],
				TaxAccountRole.VAT_PREPAYMENT: ["1780 - Umsatzsteuer-Vorauszahlung - EXT"],
				TaxAccountRole.VAT_SPECIAL_PREPAYMENT: ["1781 - Umsatzsteuer-Vorauszahlung 1/11 - EXT"],
				TaxAccountRole.VAT_PRIOR_YEAR: ["1790 - Umsatzsteuerverbindlichkeiten Vorjahr - EXT"],
				TaxAccountRole.VAT_EARLIER_YEARS: [
					"1791 - Umsatzsteuerverbindlichkeiten frühere Jahre - EXT"
				],
				TaxAccountRole.CORPORATE_TAX: ["2200 - Körperschaftsteuer - EXT"],
				TaxAccountRole.SOLIDARITY_SURCHARGE: ["2208 - Solidaritätszuschlag - EXT"],
				TaxAccountRole.INCOME_TAX_EARLIER_YEARS: ["2203 - Körperschaftsteuer für Vorjahre - EXT"],
				TaxAccountRole.TRADE_TAX: ["4320 - Gewerbesteuer - EXT"],
				TaxAccountRole.LATE_PAYMENT_CHARGE: [
					"2103 - Steuerlich abzugsfähige andere Nebenleistungen zu Steuern - EXT"
				],
			},
		)
		self.assertEqual(
			found[TaxAccountRole.VAT_PREPAYMENT.value][0],
			ParameterSuggestion("1780 - Umsatzsteuer-Vorauszahlung - EXT", WHY["number"], ("1780", "SKR03")),
		)
		self.assertEqual(
			keys(found, TaxAccountRole.INCOME_TAX_EARLIER_YEARS),
			[
				"2203 - Körperschaftsteuer für Vorjahre - EXT",
				"2209 - Solidaritätszuschlag für Vorjahre - EXT",
			],
		)

	def test_every_role_has_numbers_of_both_charts(self):
		self.assertEqual(set(CHART_NUMBERS), set(TaxAccountRole))
		for role, numbers in CHART_NUMBERS.items():
			with self.subTest(role=role):
				self.assertEqual({chart for chart, _number in numbers}, {"SKR03", "SKR04"})

	def test_the_number_of_another_chart_does_not_count_where_the_root_type_does_not_fit(self):
		chart = (
			chart_account("Wareneingang", "3730", "Expense"),
			chart_account("Verb. aus Lohn- und Kirchensteuer", "3730"),
			chart_account("Erlöse EU", "4320", "Income"),
		)
		found = suggest_tax_accounts(chart, COMPANY, ())
		self.assertEqual(
			keys(found, TaxAccountRole.WAGE_TAX), ["3730 - Verb. aus Lohn- und Kirchensteuer - EXT"]
		)
		self.assertEqual(keys(found, TaxAccountRole.TRADE_TAX), [])

	def test_an_account_the_rule_could_not_name_or_its_check_would_refuse_is_not_suggested(self):
		chart = (
			chart_account("Körperschaftsteuer", "7600", "Expense", account_type="Tax"),
			chart_account("Gewerbesteuer", "7610", "Expense", account_type="Tax"),
			chart_account("Umsatzsteuer-Vorauszahlungen", "3820", account_type="Tax"),
			chart_account("Umsatzsteuer Vorjahr", "1790", is_group=True),
			chart_account("Umsatzsteuer frühere Jahre", "1791", disabled=True),
			chart_account("Umsatzsteuer-Vorauszahlung 1/11", "1781", company=OTHER_COMPANY),
			chart_account("Lohnsteuer", "1741", account_type="Bank"),
		)
		found = suggest_tax_accounts(chart, COMPANY, ())
		self.assertEqual(
			found, {TaxAccountRole.VAT_PREPAYMENT.value: found[TaxAccountRole.VAT_PREPAYMENT.value]}
		)
		self.assertEqual(
			keys(found, TaxAccountRole.VAT_PREPAYMENT), ["3820 - Umsatzsteuer-Vorauszahlungen - EXT"]
		)

	def test_an_account_without_a_known_number_is_suggested_by_its_name(self):
		chart = (
			chart_account("Lohnsteuer und Kirchensteuer", None),
			chart_account("Saeumniszuschlaege", "6999", "Expense"),
			chart_account("Gewerbesteuer", "4321", "Expense"),
			chart_account("Gewerbesteuerrückstellung", "0956"),
			chart_account("Umsatzsteuer 19 %", "1776"),
		)
		found = suggest_tax_accounts(chart, COMPANY, ())
		self.assertEqual(
			found[TaxAccountRole.WAGE_TAX.value],
			(ParameterSuggestion("Lohnsteuer und Kirchensteuer - EXT", WHY["name"]),),
		)
		self.assertEqual(keys(found, TaxAccountRole.LATE_PAYMENT_CHARGE), ["6999 - Saeumniszuschlaege - EXT"])
		self.assertEqual(keys(found, TaxAccountRole.TRADE_TAX), ["4321 - Gewerbesteuer - EXT"])
		self.assertNotIn(TaxAccountRole.VAT_PREPAYMENT.value, found)

	def test_the_wage_tax_account_of_the_settings_comes_before_the_chart(self):
		chart = (*SKR03, chart_account("Wage and church tax payable", None))
		found = suggest_tax_accounts(chart, COMPANY, (), "Wage and church tax payable - EXT")
		self.assertEqual(
			found[TaxAccountRole.WAGE_TAX.value][:2],
			(
				ParameterSuggestion("Wage and church tax payable - EXT", WHY["settings"]),
				ParameterSuggestion(
					"1741 - Verbindlichkeiten aus Lohn- und Kirchensteuer - EXT",
					WHY["number"],
					("1741", "SKR03"),
				),
			),
		)
		self.assertEqual(
			keys(suggest_tax_accounts(SKR03, COMPANY, (), "No such account - EXT"), TaxAccountRole.WAGE_TAX),
			["1741 - Verbindlichkeiten aus Lohn- und Kirchensteuer - EXT"],
		)

	def test_at_most_a_few_suggestions_per_parameter(self):
		chart = tuple(
			chart_account(f"Gewerbesteuer {index}", f"43{index:02d}", "Expense") for index in range(9)
		)
		chart = (*chart, *(chart_account("Gewerbesteuer", f"49{index:02d}", "Expense") for index in range(9)))
		self.assertEqual(
			len(suggest_tax_accounts(chart, COMPANY, ())[TaxAccountRole.TRADE_TAX.value]), MAX_SUGGESTIONS
		)

	def test_the_module_names_no_frappe(self):
		self.assertNotIn("frappe", tax_accounts.__dict__)


VAT = "1785 - USt-Vorauszahlung eigen - EXT"
WAGE = "1741 - Verbindlichkeiten aus Lohn- und Kirchensteuer - EXT"


class HistoryTest(TestCase):
	"""The accounts a person posted earlier rows of the tax office to: each part of a text the rule reads is matched
	to the one account of the voucher with its amount, by the role the rule would give that part on the row's date."""

	def test_each_part_is_matched_to_the_account_that_carries_its_amount(self):
		bookings = (
			booking(
				"Lohnsteuer Sep.26 412,50 Umsatzsteuer Aug.26 1.190,00", (WAGE, "412.50"), (VAT, "1190.00")
			),
			booking(
				"Umsatzsteuer Jul.26 990,00",
				(VAT, "990.00"),
				day=date(2026, 8, 10),
			),
		)
		self.assertEqual(
			booked_accounts(bookings),
			{
				TaxAccountRole.WAGE_TAX: [(WAGE, 1, PAID)],
				TaxAccountRole.VAT_PREPAYMENT: [(VAT, 2, PAID)],
			},
		)

	def test_a_refund_counts_like_a_payment_and_the_lines_of_one_account_are_added(self):
		refund = booking("Umsatzsteuer Aug.26 120,00", (VAT, "-100.00"), (VAT, "-20.00"))
		self.assertEqual(booked_accounts([refund]), {TaxAccountRole.VAT_PREPAYMENT: [(VAT, 1, PAID)]})

	def test_the_whole_row_of_a_trade_tax_demand_goes_to_its_one_account(self):
		trade = booking("Gewerbesteuer 15.08.2026", ("4320 - Gewerbesteuer - EXT", "800.00"))
		self.assertEqual(
			booked_accounts([trade]), {TaxAccountRole.TRADE_TAX: [("4320 - Gewerbesteuer - EXT", 1, PAID)]}
		)

	def test_nothing_is_learned_from_what_cannot_be_told_apart(self):
		bookings = (
			booking("Lohnsteuer Sep.26 100,00 Umsatzsteuer Aug.26 100,00", (WAGE, "100.00"), (VAT, "100.00")),
			booking("Umsatzsteuer Aug.26 100,00", (VAT, "60.00"), ("1790 - Vorjahr - EXT", "40.00")),
			booking("Umsatzsteuer Aug.26 100,00", (VAT, "90.00"), ("1790 - Vorjahr - EXT", "10.00")),
			booking("Rechnung 4711 Umsatzsteuer 19,00", (VAT, "19.00")),
			booking("Umsatzsteuer Dez.26 100,00", (VAT, "100.00")),
			booking("Umsatzsteuer Aug.26 100,00", (VAT, "100.00"), day=None),
			booking("Umsatzsteuer Aug.26 100,00", (VAT, "100.00"), voucher={"doctype": "Payment Entry"}),
			booking("Umsatzsteuer Aug.26 100,00", (VAT, "100.00"), voucher={"lines": "none"}),
			booking("Umsatzsteuer Aug.26 100,00", (VAT, "100.00"), bank_ledger=None),
			booking("Umsatzsteuer Aug.26 100,00", (VAT, "100.00"), voucher={"lines": [{"account": 5}, None]}),
			TaxBooking(PAID, "Umsatzsteuer Aug.26 100,00", None, BANK),
		)
		self.assertEqual(booked_accounts(bookings), {})

	def test_the_most_bookings_first_then_the_latest(self):
		other = "1786 - USt-Vorauszahlung alt - EXT"
		bookings = (
			booking("Umsatzsteuer Aug.26 10,00", (other, "10.00"), day=date(2026, 9, 10)),
			booking("Umsatzsteuer Jul.26 10,00", (VAT, "10.00"), day=date(2026, 8, 10)),
			booking("Umsatzsteuer Jun.26 10,00", (VAT, "10.00"), day=date(2026, 7, 10)),
			booking("Umsatzsteuer Mai 26 10,00", ("1787 - Dritte - EXT", "10.00"), day=date(2026, 6, 10)),
		)
		self.assertEqual(
			booked_accounts(bookings)[TaxAccountRole.VAT_PREPAYMENT],
			[
				(VAT, 2, date(2026, 8, 10)),
				(other, 1, date(2026, 9, 10)),
				("1787 - Dritte - EXT", 1, date(2026, 6, 10)),
			],
		)

	def test_history_outranks_the_chart_and_says_how_often_and_when(self):
		chart = (*SKR03, chart_account("USt-Vorauszahlung eigen", "1785", account_type="Tax"))
		bookings = (
			booking("Umsatzsteuer Aug.26 1.190,00", (VAT, "1190.00")),
			booking(
				"Umsatzsteuer Jul.26 990,00",
				("1780 - Umsatzsteuer-Vorauszahlung - EXT", "990.00"),
				day=date(2026, 8, 10),
			),
			booking(
				"Umsatzsteuer Jul.26 50,00", ("9999 - Not in the chart - EXT", "50.00"), day=date(2026, 8, 11)
			),
		)
		found = suggest_tax_accounts(chart, COMPANY, bookings)
		self.assertEqual(
			found[TaxAccountRole.VAT_PREPAYMENT.value],
			(
				ParameterSuggestion(VAT, WHY["history"], (1, PAID)),
				ParameterSuggestion(
					"1780 - Umsatzsteuer-Vorauszahlung - EXT", WHY["history"], (1, date(2026, 8, 10))
				),
			),
		)

	def test_the_texts_say_why(self):
		self.assertEqual(set(WHY), {"history", "settings", "number", "name"})
		for text in WHY.values():
			with self.subTest(text=text):
				self.assertTrue(text.endswith("."))

	def test_every_account_parameter_of_the_rule_has_its_role(self):
		self.assertEqual(
			{item.key for item in PARAMETERS if item.document_type == "Account"},
			{role.value for role in TaxAccountRole},
		)


class ConditionIbansTest(TestCase):
	"""The IBANs the condition of the rule names, from which the earlier rows of the tax office and the municipality
	are read."""

	def test_the_ibans_of_equals_and_is_one_of_on_the_counterparty_s_iban(self):
		conditions = [
			{
				"fact": "counterparty_iban",
				"operator": "is one of",
				"value": f"{TAX_OFFICE_IBAN}\n{MUNICIPALITY_IBAN.lower()}",
			},
			{
				"fact": "counterparty_iban",
				"operator": "equals",
				"value": f"{SUPPLIER_IBAN[:4]} {SUPPLIER_IBAN[4:]}",
			},
			{"fact": "counterparty_iban", "operator": "is not one of", "value": BROKEN_IBAN},
			{
				"fact": "counterparty_iban",
				"operator": "is one of",
				"value": f"{BROKEN_IBAN}\n{TAX_OFFICE_IBAN}",
			},
			{"fact": "direction", "operator": "equals", "value": "withdrawal"},
			{"fact": "counterparty_iban", "operator": "is one of", "value": None},
			"counterparty_iban",
		]
		self.assertEqual(condition_ibans(conditions), (TAX_OFFICE_IBAN, MUNICIPALITY_IBAN, SUPPLIER_IBAN))
		self.assertEqual(condition_ibans(None), ())
