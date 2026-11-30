"""The purpose of a debit or a credit of the tax office or the municipality: each tax with its period and amount, the
account each part goes to by the date of the row, and the split posting. Every text is invented in the shapes tax
offices and municipalities write; no number in it is a real tax number, reference or amount."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.accounting.records import OpenLiability
from automatisierungsbote.packs.accounting.results import (
	Code,
	PostingLine,
	Role,
	Side,
	Status,
	reason,
)
from automatisierungsbote.packs.accounting.settings import LiabilityAccount
from automatisierungsbote.packs.accounting.taxes import (
	PeriodKind,
	TaxAccountRole,
	TaxKind,
	TaxPart,
	TaxPeriod,
	match_tax_payment,
	purpose_of,
	read_tax_text,
	tax_account_role,
)
from automatisierungsbote.tests.accounting_data import COMPANY, TAX_OFFICE_IBAN, row

TAX_NUMBER = "StNr 000/000/00000"
REFERENCE = "EREF: 0000000000000000 MREF: AB0000000000 CRED: DE00ZZZ00000000000"


def month(year: int, number: int) -> TaxPeriod:
	return TaxPeriod(PeriodKind.MONTH, year, number)


def quarter(year: int, number: int) -> TaxPeriod:
	return TaxPeriod(PeriodKind.QUARTER, year, number)


def year(value: int) -> TaxPeriod:
	return TaxPeriod(PeriodKind.YEAR, value)


def parts_of(text: str) -> tuple[TaxPart, ...]:
	result = read_tax_text(text)
	assert result.certain, result.reasons
	return result.value  # type: ignore[return-value]


class ReadTaxTextTest(TestCase):
	def test_reads_wage_tax_and_vat_in_one_debit(self):
		text = f"{TAX_NUMBER} Lohnsteuer Okt.26 412,50 Umsatzsteuer Sep.26 1.190,00 {REFERENCE}"
		result = read_tax_text(text)
		self.assertEqual(result.status, Status.CERTAIN)
		self.assertEqual(
			result.value,
			(
				TaxPart(TaxKind.WAGE_TAX, month(2026, 10), Decimal("412.50")),
				TaxPart(TaxKind.VAT, month(2026, 9), Decimal("1190.00")),
			),
		)
		self.assertEqual(result.reasons, (reason(Code.TAX_TEXT_READ, parts=2),))

	def test_reads_each_tax(self):
		cases = {
			"Lohnsteuer Nov.26 100,00": TaxKind.WAGE_TAX,
			"Kirchensteuer Nov.26 100,00": TaxKind.CHURCH_TAX,
			"Solid.Zuschl.LSt Nov.26 100,00": TaxKind.WAGE_SOLIDARITY_SURCHARGE,
			"Umsatzsteuer Nov.26 100,00": TaxKind.VAT,
			"Koerperschaftst. IV.Vj.26 100,00": TaxKind.CORPORATE_TAX,
			"Körperschaftsteuer IV.Vj.26 100,00": TaxKind.CORPORATE_TAX,
			"Solid.Zuschl.KSt IV.Vj.26 100,00": TaxKind.CORPORATE_SOLIDARITY_SURCHARGE,
			"Saeumniszuschl. Nov.26 100,00": TaxKind.LATE_PAYMENT_CHARGE,
			"Säumniszuschläge Nov.26 100,00": TaxKind.LATE_PAYMENT_CHARGE,
			"Gewerbesteuer III.Vj.26 100,00": TaxKind.TRADE_TAX,
		}
		for text, kind in cases.items():
			with self.subTest(text=text):
				self.assertEqual(parts_of(text)[0].kind, kind)

	def test_reads_each_shape_of_a_period(self):
		cases = {
			"Okt.26": month(2026, 10),
			"OKT. 2026": month(2026, 10),
			"Mai 26": month(2026, 5),
			"Mär.27": month(2027, 3),
			"Maer.27": month(2027, 3),
			"Mrz.27": month(2027, 3),
			"Sept.26": month(2026, 9),
			"10/26": month(2026, 10),
			"1/2027": month(2027, 1),
			"10.2026": month(2026, 10),
			"IV.Vj.26": quarter(2026, 4),
			"4.Vj.26": quarter(2026, 4),
			"II. Vj. 2026": quarter(2026, 2),
			"i.vj.27": quarter(2027, 1),
			"III.Vj26": quarter(2026, 3),
			"26": year(2026),
			"2025": year(2025),
			"SVZ 27": TaxPeriod(PeriodKind.SPECIAL_PREPAYMENT, 2027),
			"SVZ2027": TaxPeriod(PeriodKind.SPECIAL_PREPAYMENT, 2027),
		}
		for written, period in cases.items():
			with self.subTest(period=written):
				self.assertEqual(parts_of(f"Umsatzsteuer {written} 50,00")[0].period, period)

	def test_reads_a_month_written_out_as_tax_offices_do(self):
		cases = {
			"Januar 27": month(2027, 1),
			"Februar 27": month(2027, 2),
			"März 27": month(2027, 3),
			"Maerz 27": month(2027, 3),
			"April 26": month(2026, 4),
			"Juni 26": month(2026, 6),
			"Juli 2026": month(2026, 7),
			"August 26": month(2026, 8),
			"September 26": month(2026, 9),
			"Oktober 26": month(2026, 10),
			"November 26": month(2026, 11),
			"Dezember 26": month(2026, 12),
			"Sept.26": month(2026, 9),
			"Dez. 26": month(2026, 12),
			"Jun 26": month(2026, 6),
		}
		for written, period in cases.items():
			with self.subTest(period=written):
				self.assertEqual(parts_of(f"Lohnsteuer {written} 50,00")[0].period, period)

	def test_reads_several_taxes_of_several_periods_after_the_tax_number(self):
		text = (
			f"{TAX_NUMBER} Umsatzsteuer Dez. 26 310,00 Umsatzsteuer SVZ 27 85,00 Koerperschaftst. 1.Vj.27 "
			f"2.000,00 Solid.Zuschl.KSt 1.Vj.27 110,00 {REFERENCE}"
		)
		self.assertEqual(
			parts_of(text),
			(
				TaxPart(TaxKind.VAT, month(2026, 12), Decimal("310.00")),
				TaxPart(TaxKind.VAT, TaxPeriod(PeriodKind.SPECIAL_PREPAYMENT, 2027), Decimal("85.00")),
				TaxPart(TaxKind.CORPORATE_TAX, quarter(2027, 1), Decimal("2000.00")),
				TaxPart(TaxKind.CORPORATE_SOLIDARITY_SURCHARGE, quarter(2027, 1), Decimal("110.00")),
			),
		)

	def test_reads_amounts_with_and_without_thousands(self):
		self.assertEqual(
			[part.amount for part in parts_of("Umsatzsteuer Okt.26 12.345,67 Lohnsteuer Okt.26 2345,67")],
			[Decimal("12345.67"), Decimal("2345.67")],
		)

	def test_ignores_case_the_purpose_tag_and_what_follows_the_first_sepa_tag(self):
		text = "SVWZ+UMSATZSTEUER OKT.26 1.190,00 EREF+Umsatzsteuer Okt.26 9,99 Gewerbesteuer"
		self.assertEqual(parts_of(text), (TaxPart(TaxKind.VAT, month(2026, 10), Decimal("1190.00")),))

	def test_names_of_the_payer_and_the_tax_office_are_no_taxes(self):
		text = (
			"Steuernummer 000/000/00000 Steuerverwaltung Steuerkasse Steuer-Nr. 0 Umsatzsteuer Okt.26 10,00"
		)
		self.assertEqual(len(parts_of(text)), 1)

	def test_a_refund_reads_like_a_payment(self):
		self.assertEqual(
			parts_of("Erstattung Umsatzsteuer 25 75,00"),
			(TaxPart(TaxKind.VAT, year(2025), Decimal("75.00")),),
		)

	def test_a_tax_without_period_or_amount_is_not_understood(self):
		for text in (
			"Umsatzsteuer 1.190,00",
			"Lohnsteuer Okt.26",
			"Umsatzsteuer Okt.26 1.190,00 Lohnsteuer",
			"Lohnsteuer Okt.26 12,5",
			"Umsatzsteuervoranmeldung Okt.26 10,00",
		):
			with self.subTest(text=text):
				result = read_tax_text(text)
				self.assertEqual(result.status, Status.NOT_CERTAIN)
				self.assertEqual(result.reasons[0].code, Code.TAX_TEXT_NOT_UNDERSTOOD)

	def test_names_the_tax_it_did_not_understand(self):
		self.assertEqual(
			read_tax_text("Umsatzsteuer Okt.26 10,00 Lohnsteuer Okt.26").reasons,
			(reason(Code.TAX_TEXT_NOT_UNDERSTOOD, tax="wage_tax"),),
		)

	def test_an_unknown_tax_or_charge_is_not_understood(self):
		for text, word in (
			("Umsatzsteuer Okt.26 10,00 Zinsen zur Umsatzsteuer", "Zinsen"),
			("Umsatzsteuer Okt.26 10,00 Verspätungszuschlag", "Verspätungszuschlag"),
			("Kraftfahrzeugsteuer 26 120,00", "Kraftfahrzeugsteuer"),
			("Mahngebuehr Umsatzsteuer Okt.26 10,00", "Mahngebuehr"),
		):
			with self.subTest(text=text):
				result = read_tax_text(text)
				self.assertEqual(result.status, Status.NOT_CERTAIN)
				self.assertIn(
					result.reasons[0],
					(
						reason(Code.TAX_TYPE_UNKNOWN, word=word),
						reason(Code.TAX_TEXT_NOT_UNDERSTOOD, tax="vat"),
					),
				)

	def test_an_amount_of_no_part_is_not_understood(self):
		self.assertEqual(
			read_tax_text("Umsatzsteuer Okt.26 10,00 Rest 5,00").reasons,
			(reason(Code.TAX_AMOUNT_NOT_ASSIGNED, amount="5,00"),),
		)

	def test_a_signed_amount_is_not_understood(self):
		for text in ("Umsatzsteuer Okt.26 -10,00", "Umsatzsteuer Okt.26 10,00-"):
			with self.subTest(text=text):
				self.assertEqual(
					read_tax_text(text).reasons, (reason(Code.TAX_AMOUNT_NOT_ASSIGNED, amount="10,00"),)
				)

	def test_a_text_without_a_tax_is_not_understood(self):
		self.assertEqual(read_tax_text("Rechnung 4711").reasons, (reason(Code.TAX_TEXT_NOT_UNDERSTOOD),))

	def test_an_unknown_text_is_unknown(self):
		for text in (None, 12, "", " ", f"{REFERENCE}"):
			with self.subTest(text=text):
				self.assertEqual(read_tax_text(text).reasons, (reason(Code.FIELD_UNKNOWN, field="text"),))

	def test_the_purpose_ends_at_the_first_sepa_tag(self):
		self.assertEqual(purpose_of("SVWZ+A  b KREF+c"), "A b")
		self.assertIsNone(purpose_of(None))


class TradeTaxTest(TestCase):
	def test_a_demand_of_trade_tax_without_amount_is_the_whole_row(self):
		self.assertEqual(
			parts_of("Gewerbesteuer Kassenzeichen 0000.0000.0000 faellig 15.08.2026"),
			(
				TaxPart(
					TaxKind.TRADE_TAX,
					TaxPeriod(PeriodKind.DUE_DATE, 2026, due=date(2026, 8, 15)),
					None,
				),
			),
		)

	def test_reads_trade_tax_glued_to_the_number_of_the_demand_before_it(self):
		self.assertEqual(
			parts_of("KAZ: 000000000Gewerbesteuer VZ 2026 EREF: 0000"),
			(TaxPart(TaxKind.TRADE_TAX, None, None),),
		)
		self.assertEqual(
			read_tax_text("KAZ 000000000Gewerbesteuer- mehrere Faelligkeiten - EREF: 0000").reasons,
			(reason(Code.TRADE_TAX_SEVERAL_DUE_DATES),),
		)
		self.assertEqual(
			parts_of(f"{TAX_NUMBER} 0Umsatzsteuer Okt.26 10,00"),
			(TaxPart(TaxKind.VAT, month(2026, 10), Decimal("10.00")),),
		)

	def test_a_tax_glued_to_a_word_is_still_no_tax(self):
		for text in ("XGewerbesteuer 15.08.2026", "Gesamtumsatzsteuer Okt.26 10,00"):
			with self.subTest(text=text):
				self.assertEqual(read_tax_text(text).reasons[0].code, Code.TAX_TYPE_UNKNOWN)

	def test_reads_a_short_year_of_the_due_date_and_no_date_at_all(self):
		self.assertEqual(parts_of("GEWERBESTEUER 15.11.26")[0].period.due, date(2026, 11, 15))
		self.assertEqual(parts_of("Gewerbesteuer-Vorauszahlung")[0].period, None)

	def test_several_due_dates_are_left_to_a_person(self):
		for text in (
			"Gewerbesteuer mehrere Faelligkeiten",
			"Gewerbesteuer 15.05.2026 15.08.2026",
		):
			with self.subTest(text=text):
				self.assertEqual(read_tax_text(text).reasons, (reason(Code.TRADE_TAX_SEVERAL_DUE_DATES),))

	def test_the_same_due_date_twice_is_one(self):
		self.assertEqual(parts_of("Gewerbesteuer 15.08.2026 zum 15.08.26")[0].period.due, date(2026, 8, 15))

	def test_a_date_that_does_not_exist_is_not_understood(self):
		self.assertEqual(
			read_tax_text("Gewerbesteuer 31.02.2026").reasons, (reason(Code.TAX_TEXT_NOT_UNDERSTOOD),)
		)

	def test_trade_tax_with_another_tax_or_charge_is_not_understood(self):
		self.assertEqual(
			read_tax_text("Gewerbesteuer 15.08.2026 Nachzahlungszinsen").reasons,
			(reason(Code.TAX_TYPE_UNKNOWN, word="Nachzahlungszinsen"),),
		)
		self.assertEqual(read_tax_text("Gewerbesteuer Umsatzsteuer").status, Status.NOT_CERTAIN)
		self.assertEqual(read_tax_text("Gewerbesteuer 26 Gewerbesteuer").status, Status.NOT_CERTAIN)
		self.assertEqual(
			read_tax_text("Gewerbesteuer 100,00").reasons,
			(reason(Code.TAX_TEXT_NOT_UNDERSTOOD, tax="trade_tax"),),
		)


ROW_DAY = date(2026, 11, 10)


def part(kind: TaxKind, period: TaxPeriod | None) -> TaxPart:
	return TaxPart(kind, period, Decimal("1.00"))


class TaxAccountRoleTest(TestCase):
	def role(self, kind: TaxKind, period: TaxPeriod | None, on: date = ROW_DAY):
		return tax_account_role(part(kind, period), on)

	def test_wage_taxes_go_to_the_wage_tax_account_in_every_period(self):
		for kind in (TaxKind.WAGE_TAX, TaxKind.CHURCH_TAX, TaxKind.WAGE_SOLIDARITY_SURCHARGE):
			for period in (month(2026, 10), quarter(2026, 3), year(2025), month(2025, 12)):
				with self.subTest(kind=kind, period=period):
					self.assertEqual(self.role(kind, period), TaxAccountRole.WAGE_TAX)

	def test_vat_goes_by_the_year_of_its_period(self):
		cases = (
			(month(2026, 10), TaxAccountRole.VAT_PREPAYMENT),
			(quarter(2026, 3), TaxAccountRole.VAT_PREPAYMENT),
			(month(2025, 12), TaxAccountRole.VAT_PRIOR_YEAR),
			(quarter(2025, 4), TaxAccountRole.VAT_PRIOR_YEAR),
			(month(2024, 6), TaxAccountRole.VAT_EARLIER_YEARS),
			(year(2025), TaxAccountRole.VAT_EARLIER_YEARS),
			(year(2023), TaxAccountRole.VAT_EARLIER_YEARS),
			(TaxPeriod(PeriodKind.SPECIAL_PREPAYMENT, 2026), TaxAccountRole.VAT_SPECIAL_PREPAYMENT),
		)
		for period, role in cases:
			with self.subTest(period=period):
				self.assertEqual(self.role(TaxKind.VAT, period), role)

	def test_the_year_change_moves_the_vat_of_december_to_the_prior_year(self):
		january = date(2027, 1, 11)
		self.assertEqual(self.role(TaxKind.VAT, month(2026, 12), january), TaxAccountRole.VAT_PRIOR_YEAR)
		self.assertEqual(self.role(TaxKind.WAGE_TAX, month(2026, 12), january), TaxAccountRole.WAGE_TAX)
		self.assertEqual(
			self.role(TaxKind.CORPORATE_TAX, quarter(2026, 4), january),
			TaxAccountRole.INCOME_TAX_EARLIER_YEARS,
		)
		self.assertEqual(self.role(TaxKind.VAT, year(2026), january), TaxAccountRole.VAT_EARLIER_YEARS)

	def test_corporate_tax_and_its_surcharge(self):
		cases = (
			(TaxKind.CORPORATE_TAX, quarter(2026, 4), TaxAccountRole.CORPORATE_TAX),
			(TaxKind.CORPORATE_SOLIDARITY_SURCHARGE, quarter(2026, 4), TaxAccountRole.SOLIDARITY_SURCHARGE),
			(TaxKind.CORPORATE_TAX, year(2024), TaxAccountRole.INCOME_TAX_EARLIER_YEARS),
			(
				TaxKind.CORPORATE_SOLIDARITY_SURCHARGE,
				quarter(2025, 2),
				TaxAccountRole.INCOME_TAX_EARLIER_YEARS,
			),
		)
		for kind, period, role in cases:
			with self.subTest(kind=kind, period=period):
				self.assertEqual(self.role(kind, period), role)

	def test_the_taxes_of_february_after_the_year_change(self):
		february = date(2027, 2, 10)
		cases = (
			(TaxKind.VAT, month(2026, 12), TaxAccountRole.VAT_PRIOR_YEAR),
			(
				TaxKind.VAT,
				TaxPeriod(PeriodKind.SPECIAL_PREPAYMENT, 2027),
				TaxAccountRole.VAT_SPECIAL_PREPAYMENT,
			),
			(TaxKind.CORPORATE_TAX, quarter(2027, 1), TaxAccountRole.CORPORATE_TAX),
			(TaxKind.CORPORATE_SOLIDARITY_SURCHARGE, quarter(2027, 1), TaxAccountRole.SOLIDARITY_SURCHARGE),
			(TaxKind.WAGE_TAX, month(2027, 1), TaxAccountRole.WAGE_TAX),
		)
		for kind, period, role in cases:
			with self.subTest(kind=kind, period=period):
				self.assertEqual(self.role(kind, period, february), role)

	def test_late_payment_charges_and_trade_tax(self):
		self.assertEqual(
			self.role(TaxKind.LATE_PAYMENT_CHARGE, month(2026, 8)), TaxAccountRole.LATE_PAYMENT_CHARGE
		)
		self.assertEqual(self.role(TaxKind.TRADE_TAX, None), TaxAccountRole.TRADE_TAX)
		self.assertEqual(self.role(TaxKind.TRADE_TAX, year(2030)), TaxAccountRole.TRADE_TAX)

	def test_a_period_a_tax_cannot_have_is_refused(self):
		cases = (
			(TaxKind.VAT, month(2026, 12)),
			(TaxKind.VAT, quarter(2027, 1)),
			(TaxKind.VAT, year(2026)),
			(TaxKind.VAT, TaxPeriod(PeriodKind.SPECIAL_PREPAYMENT, 2025)),
			(TaxKind.WAGE_TAX, TaxPeriod(PeriodKind.SPECIAL_PREPAYMENT, 2026)),
			(TaxKind.WAGE_TAX, None),
			(TaxKind.CORPORATE_TAX, month(2026, 3)),
			(TaxKind.CORPORATE_TAX, year(2026)),
			(TaxKind.CORPORATE_TAX, TaxPeriod(PeriodKind.SPECIAL_PREPAYMENT, 2025)),
			(TaxKind.VAT, year(2015)),
		)
		for kind, period in cases:
			with self.subTest(kind=kind, period=period):
				self.assertEqual(
					self.role(kind, period),
					reason(
						Code.TAX_PERIOD_NOT_ALLOWED, tax=kind.value, period=period.label if period else ""
					),
				)

	def test_the_labels_of_the_periods(self):
		self.assertEqual(
			[
				month(2026, 3).label,
				quarter(2026, 4).label,
				year(2026).label,
				TaxPeriod(PeriodKind.SPECIAL_PREPAYMENT, 2026).label,
				TaxPeriod(PeriodKind.DUE_DATE, 2026, due=date(2026, 8, 15)).label,
			],
			["2026-03", "2026-Q4", "2026", "2026", "2026-08-15"],
		)


ACCOUNTS = {
	"wage_tax_account": "1741 Wage tax",
	"vat_prepayment_account": "1780 VAT prepayment",
	"vat_special_prepayment_account": "1781 VAT special prepayment",
	"vat_prior_year_account": "1790 VAT prior year",
	"vat_earlier_years_account": "1791 VAT earlier years",
	"corporate_tax_account": "2200 Corporate tax",
	"solidarity_surcharge_account": "2208 Solidarity surcharge",
	"income_tax_earlier_years_account": "0963 Tax provisions",
	"trade_tax_account": "4320 Trade tax",
	"late_payment_charge_account": "2107 Late payment charges",
}
DEBIT = row(
	amount=Decimal("-1602.50"),
	booking_date=ROW_DAY,
	counterparty_iban=TAX_OFFICE_IBAN,
	text=f"{TAX_NUMBER} Lohnsteuer Okt.26 412,50 Umsatzsteuer Sep.26 1.190,00 {REFERENCE}",
)
WAGE_TAX_ACCOUNT = LiabilityAccount("wage_tax", "1741 Wage tax")


def line(role: Role, side: Side, amount: str, qualifier: str, party: str | None = None) -> PostingLine:
	return PostingLine(role, side, Decimal(amount), qualifier, party)


class MatchTaxPaymentTest(TestCase):
	def test_splits_a_debit_over_the_accounts_of_its_taxes(self):
		result = match_tax_payment(DEBIT, ACCOUNTS)
		self.assertEqual(result.status, Status.CERTAIN)
		self.assertEqual(
			result.value.posting.lines,
			(
				line(Role.ACCOUNT, Side.DEBIT, "412.50", "1741 Wage tax"),
				line(Role.ACCOUNT, Side.DEBIT, "1190.00", "1780 VAT prepayment"),
				line(Role.BANK, Side.CREDIT, "1602.50", "giro"),
			),
		)
		self.assertEqual(result.value.posting.posting_date, ROW_DAY)
		self.assertEqual(
			result.reasons,
			(
				reason(
					Code.TAX_PART,
					tax="wage_tax",
					period="2026-10",
					period_kind="month",
					amount=Decimal("412.50"),
					account="1741 Wage tax",
				),
				reason(
					Code.TAX_PART,
					tax="vat",
					period="2026-09",
					period_kind="month",
					amount=Decimal("1190.00"),
					account="1780 VAT prepayment",
				),
			),
		)
		self.assertEqual(
			[(item[1], item[2]) for item in result.value.parts],
			[
				(TaxAccountRole.WAGE_TAX, Decimal("412.50")),
				(TaxAccountRole.VAT_PREPAYMENT, Decimal("1190.00")),
			],
		)

	def test_a_refund_credits_the_accounts(self):
		refund = replace(DEBIT, amount=Decimal("75.00"), text="Erstattung Umsatzsteuer 25 75,00")
		result = match_tax_payment(refund, ACCOUNTS)
		self.assertEqual(
			result.value.posting.lines,
			(
				line(Role.ACCOUNT, Side.CREDIT, "75.00", "1791 VAT earlier years"),
				line(Role.BANK, Side.DEBIT, "75.00", "giro"),
			),
		)

	def test_corporate_tax_and_surcharge_of_a_quarter(self):
		paid = replace(
			DEBIT,
			amount=Decimal("-1055.00"),
			text="Koerperschaftst. IV.Vj.26 1.000,00 Solid.Zuschl.KSt IV.Vj.26 55,00",
			booking_date=date(2026, 12, 10),
		)
		lines = match_tax_payment(paid, ACCOUNTS).value.posting.lines
		self.assertEqual(
			[(item.qualifier, item.amount) for item in lines],
			[
				("2200 Corporate tax", Decimal("1000.00")),
				("2208 Solidarity surcharge", Decimal("55.00")),
				("giro", Decimal("1055.00")),
			],
		)

	def test_the_whole_trade_tax_of_a_municipality(self):
		paid = replace(DEBIT, amount=Decimal("-300.00"), text="Gewerbesteuer faellig 15.11.2026")
		result = match_tax_payment(paid, ACCOUNTS)
		self.assertEqual(
			result.value.posting.lines,
			(
				line(Role.ACCOUNT, Side.DEBIT, "300.00", "4320 Trade tax"),
				line(Role.BANK, Side.CREDIT, "300.00", "giro"),
			),
		)
		self.assertEqual(result.reasons[0].param("period_kind"), "due_date")

	def test_trade_tax_without_a_due_date_has_no_period(self):
		paid = replace(DEBIT, amount=Decimal("-300.00"), text="Gewerbesteuer")
		self.assertEqual(match_tax_payment(paid, ACCOUNTS).reasons[0].param("period"), "")

	def test_parts_that_do_not_add_up_are_not_certain(self):
		for amount in ("-1602.49", "-1602.51"):
			with self.subTest(amount=amount):
				result = match_tax_payment(replace(DEBIT, amount=Decimal(amount)), ACCOUNTS)
				self.assertEqual(result.status, Status.NOT_CERTAIN)
				self.assertEqual(
					result.reasons,
					(
						reason(
							Code.TAX_PARTS_DO_NOT_ADD_UP,
							amount=abs(Decimal(amount)),
							total=Decimal("1602.50"),
						),
					),
				)

	def test_a_text_not_understood_is_not_certain(self):
		result = match_tax_payment(replace(DEBIT, text="Umsatzsteuer"), ACCOUNTS)
		self.assertEqual(result.status, Status.NOT_CERTAIN)
		self.assertEqual(result.reasons, (reason(Code.TAX_TEXT_NOT_UNDERSTOOD, tax="vat"),))

	def test_a_period_not_allowed_is_not_certain(self):
		result = match_tax_payment(
			replace(DEBIT, amount=Decimal("-10.00"), text="Umsatzsteuer Dez.26 10,00"), ACCOUNTS
		)
		self.assertEqual(result.reasons, (reason(Code.TAX_PERIOD_NOT_ALLOWED, tax="vat", period="2026-12"),))

	def test_an_account_the_rule_does_not_name_is_not_certain(self):
		accounts = {**ACCOUNTS, "vat_prepayment_account": ""}
		self.assertEqual(
			match_tax_payment(DEBIT, accounts).reasons,
			(reason(Code.SETTING_INVALID, setting="vat_prepayment_account"),),
		)

	def test_an_unreadable_row_is_not_certain(self):
		cases = (
			(replace(DEBIT, amount=None), Code.FIELD_UNKNOWN),
			(replace(DEBIT, currency=None), Code.FIELD_UNKNOWN),
			(replace(DEBIT, booking_date=None), Code.FIELD_UNKNOWN),
		)
		for paid, code in cases:
			with self.subTest(paid=paid):
				self.assertEqual(match_tax_payment(paid, ACCOUNTS).reasons[0].code, code)


WAGE_TAX = OpenLiability("wage_tax", COMPANY, Decimal("412.50"), "2026-10")


class PostedLiabilityTest(TestCase):
	def match(self, liabilities, paid=DEBIT, kept=(WAGE_TAX_ACCOUNT,)):
		return match_tax_payment(paid, ACCOUNTS, kept, liabilities)

	def test_clears_the_posted_wage_tax_of_its_period(self):
		result = self.match((WAGE_TAX,))
		self.assertEqual(result.status, Status.CERTAIN)
		self.assertEqual(
			result.value.posting.lines,
			(
				line(Role.ACCOUNT, Side.DEBIT, "1190.00", "1780 VAT prepayment"),
				line(Role.LIABILITY, Side.DEBIT, "412.50", "wage_tax"),
				line(Role.BANK, Side.CREDIT, "1602.50", "giro"),
			),
		)
		self.assertEqual(
			result.reasons[-1],
			reason(Code.TAX_LIABILITY_CLEARED, role="wage_tax", period="2026-10", amount=Decimal("412.50")),
		)

	def test_clears_each_liability_of_the_period_with_its_party(self):
		liabilities = (
			replace(WAGE_TAX, amount=Decimal("400.00"), party="Tax Office"),
			replace(WAGE_TAX, amount=Decimal("12.50")),
			replace(WAGE_TAX, company="Another Company"),
			replace(WAGE_TAX, account_role="social_security"),
			replace(WAGE_TAX, amount=Decimal("0")),
			replace(WAGE_TAX, period="October"),
		)
		lines = self.match(liabilities).value.posting.lines
		self.assertEqual(
			lines[1:3],
			(
				line(Role.LIABILITY, Side.DEBIT, "400.00", "wage_tax", "Tax Office"),
				line(Role.LIABILITY, Side.DEBIT, "12.50", "wage_tax"),
			),
		)

	def test_parts_of_one_period_on_one_account_clear_it_together(self):
		paid = replace(
			DEBIT,
			amount=Decimal("-445.50"),
			text="Lohnsteuer Okt.26 412,50 Kirchensteuer Okt.26 33,00",
		)
		result = self.match((replace(WAGE_TAX, amount=Decimal("445.50")),), paid)
		self.assertEqual(result.status, Status.CERTAIN)
		self.assertEqual(
			result.value.posting.lines[0], line(Role.LIABILITY, Side.DEBIT, "445.50", "wage_tax")
		)

	def test_without_the_posted_liability_nothing_is_certain(self):
		for liabilities in (
			(),
			(replace(WAGE_TAX, amount=Decimal("400.00")),),
			(replace(WAGE_TAX, period="2026-09"),),
		):
			with self.subTest(liabilities=liabilities):
				result = self.match(liabilities)
				self.assertEqual(result.status, Status.NOT_CERTAIN)
				self.assertIn(
					result.reasons[-1].code, (Code.TAX_LIABILITY_NOT_OPEN, Code.OLDER_TAX_LIABILITY_OPEN)
				)

	def test_an_older_open_period_is_left_to_a_person(self):
		result = self.match((WAGE_TAX, replace(WAGE_TAX, period="2026-09")))
		self.assertEqual(
			result.reasons[-1], reason(Code.OLDER_TAX_LIABILITY_OPEN, role="wage_tax", period="2026-09")
		)

	def test_a_period_the_ledger_does_not_count_in_is_not_certain(self):
		quarterly = replace(DEBIT, amount=Decimal("-412.50"), text="Lohnsteuer III.Vj.26 412,50")
		result = self.match((WAGE_TAX,), quarterly)
		self.assertEqual(
			result.reasons[-1],
			reason(Code.TAX_LIABILITY_NOT_OPEN, role="wage_tax", period="", amount=Decimal("412.50")),
		)
		by_quarter = (LiabilityAccount("wage_tax", "1741 Wage tax", "quarter"),)
		found = self.match((replace(WAGE_TAX, period="2026-Q3"),), quarterly, by_quarter)
		self.assertEqual(found.status, Status.CERTAIN)

	def test_a_refund_of_a_posted_liability_is_left_to_a_person(self):
		refund = replace(DEBIT, amount=Decimal("412.50"), text="Lohnsteuer Okt.26 412,50")
		self.assertEqual(
			self.match((WAGE_TAX,), refund).reasons[-1],
			reason(Code.TAX_REFUND_OF_POSTED_LIABILITY, role="wage_tax"),
		)

	def test_a_whole_row_on_an_account_of_posted_liabilities_is_not_certain(self):
		paid = replace(DEBIT, amount=Decimal("-300.00"), text="Gewerbesteuer")
		kept = (LiabilityAccount("trade_tax", "4320 Trade tax"),)
		self.assertEqual(
			self.match((), paid, kept).reasons[-1],
			reason(Code.TAX_LIABILITY_NOT_OPEN, role="trade_tax", period="", amount=Decimal("300.00")),
		)
