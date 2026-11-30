"""Reading what ERPNext stores into the records of the accounting pack: a Bank Transaction into a `BankRow` and its
facts, a Bank Account into an `OwnAccount`, an invoice into an `OpenInvoice` and the general ledger of a liability
account into its open liabilities. Values come as Frappe returns them: amounts as floats, dates as dates or ISO
strings, missing fields left out."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.registry import FactType
from automatisierungsbote.packs.accounting import reading
from automatisierungsbote.packs.accounting.reading import (
	FACTS,
	STRUCTURED_FIELDS,
	bank_reference_in_description,
	bank_row,
	facts,
	ledger_until,
	open_invoice,
	open_liabilities,
	own_account,
	site_amount,
	site_date,
	structured_fields,
)
from automatisierungsbote.packs.accounting.liabilities import LiabilityPayee, match_liability_payment
from automatisierungsbote.packs.accounting.records import InvoiceKind, OpenLiability
from automatisierungsbote.packs.accounting.settings import LiabilityAccount
from automatisierungsbote.packs.accounting.taxes import match_tax_payment
from automatisierungsbote.tests.accounting_data import (
	COMPANY,
	CUSTOMER_IBAN,
	GIRO_IBAN,
	SAVINGS_IBAN,
	SERVICE_IBAN,
	TAX_OFFICE_IBAN,
	row,
)


def transaction(**fields: object) -> dict:
	"""A submitted withdrawal of 119.00 EUR from the giro account, as the database returns it."""
	values = {
		"name": "ACC-BTN-2027-00001",
		"docstatus": 1,
		"date": date(2027, 1, 11),
		"bank_account": "Giro - Example Bank",
		"company": COMPANY,
		"currency": "EUR",
		"deposit": 0.0,
		"withdrawal": 119.0,
		"description": "Invoice RE-2027-0001",
		"reference_number": "REF-1",
		"transaction_type": None,
		"bank_party_name": "Example Supplies Ltd",
		"bank_party_iban": "de06 1234 5678 0000 0000 05",
		"bank_party_account_number": None,
	}
	values.update(fields)
	return values


class StructuredFieldsTest(TestCase):
	def test_the_mapping_names_the_fields_of_the_transport(self):
		self.assertEqual(
			dict(STRUCTURED_FIELDS),
			{
				"end_to_end_reference": "bankbote_end_to_end_id",
				"mandate_reference": "bankbote_mandate_reference",
				"creditor_id": "bankbote_creditor_id",
				"bank_transaction_code": "bankbote_transaction_code",
				"bank_transaction_code_addition": "bankbote_transaction_code_addition",
				"purpose_code": "bankbote_purpose_code",
				"source_bank_reference": "bankbote_paypal_bank_reference_id",
				"related_source_record_id": "bankbote_paypal_reference_id",
			},
		)

	def test_only_the_fields_the_site_has_are_read(self):
		self.assertEqual(
			structured_fields({"bankbote_creditor_id", "description"}),
			{"creditor_id": "bankbote_creditor_id"},
		)
		self.assertEqual(structured_fields(set()), {})


class SiteValueTest(TestCase):
	def test_amounts_are_exact(self):
		self.assertEqual(site_amount(119.0), Decimal("119.0"))
		self.assertEqual(site_amount(1166.2), Decimal("1166.2"))
		self.assertEqual(str(site_amount(0.1)), "0.1")
		self.assertEqual(site_amount(7), Decimal(7))
		self.assertEqual(site_amount(Decimal("2.50")), Decimal("2.50"))
		self.assertEqual(site_amount("12.30"), Decimal("12.30"))
		for value in (None, "", True, float("nan"), float("inf"), "1,5", object(), Decimal("NaN")):
			with self.subTest(value=value):
				self.assertIsNone(site_amount(value))

	def test_dates(self):
		self.assertEqual(site_date(date(2027, 1, 11)), date(2027, 1, 11))
		self.assertEqual(site_date("2027-01-11"), date(2027, 1, 11))
		for value in (None, "", "11.01.2027", 20270111):
			with self.subTest(value=value):
				self.assertIsNone(site_date(value))


class BankReferenceTest(TestCase):
	def test_the_label_at_the_start_of_a_line(self):
		self.assertEqual(bank_reference_in_description("Withdrawal\nBank reference: 7XK2 9QF"), "7XK2 9QF")
		self.assertEqual(bank_reference_in_description("Bank reference: ABC123"), "ABC123")
		self.assertEqual(bank_reference_in_description("Bank reference: ABC\r\nBank reference: ABC"), "ABC")

	def test_nothing_else_counts(self):
		for text in (
			None,
			"",
			"Text Bank reference: ABC",
			" Bank reference: ABC",
			"bank reference: ABC",
			"Bank reference:ABC",
			"Bank reference: ",
			"Bank reference: A\nBank reference: B",
			42,
		):
			with self.subTest(text=text):
				self.assertIsNone(bank_reference_in_description(text))


class BankRowTest(TestCase):
	def test_stock_fields(self):
		row = bank_row(transaction(), service_account=None)
		self.assertEqual(row.key, "ACC-BTN-2027-00001")
		self.assertEqual((row.account, row.company), ("Giro - Example Bank", COMPANY))
		self.assertEqual((row.booking_date, row.value_date), (date(2027, 1, 11), None))
		self.assertEqual((row.deposit, row.withdrawal, row.amount), (Decimal("0.0"), Decimal("119.0"), None))
		self.assertEqual(row.currency, "EUR")
		self.assertEqual(row.counterparty_name, "Example Supplies Ltd")
		self.assertEqual(row.counterparty_iban, "de06 1234 5678 0000 0000 05")
		self.assertEqual((row.text, row.reference), ("Invoice RE-2027-0001", "REF-1"))
		self.assertIsNone(row.end_to_end_reference)
		self.assertIsNone(row.source_event_code)

	def test_the_reference_number_is_never_an_end_to_end_reference(self):
		row = bank_row(transaction(reference_number="E2E-1"), service_account=None)
		self.assertIsNone(row.end_to_end_reference)

	def test_structured_fields_when_present(self):
		row = bank_row(
			transaction(
				bankbote_end_to_end_id="E2E-1",
				bankbote_mandate_reference="M-1",
				bankbote_creditor_id="DE98ZZZ09999999999",
				bankbote_transaction_code="105",
				bankbote_paypal_bank_reference_id=" ",
			),
			service_account=None,
		)
		self.assertEqual(
			(row.end_to_end_reference, row.mandate_reference, row.creditor_id, row.bank_transaction_code),
			("E2E-1", "M-1", "DE98ZZZ09999999999", "105"),
		)
		self.assertIsNone(row.source_bank_reference)

	def test_a_bank_row_ignores_the_service_fields_of_the_text(self):
		row = bank_row(
			transaction(transaction_type="T0400", description="Bank reference: ABC"),
			service_account="Service",
		)
		self.assertIsNone(row.source_event_code)
		self.assertIsNone(row.source_bank_reference)

	def test_a_service_row_reads_its_event_code_and_bank_reference(self):
		values = transaction(
			bank_account="Service", transaction_type="T0400", description="Bank reference: ABC"
		)
		row = bank_row(values, service_account="Service")
		self.assertEqual((row.source_event_code, row.source_bank_reference), ("T0400", "ABC"))
		row = bank_row(
			values | {"bankbote_paypal_bank_reference_id": "XYZ", "bankbote_paypal_reference_id": "9AB"},
			service_account="Service",
		)
		self.assertEqual((row.source_bank_reference, row.related_source_record_id), ("XYZ", "9AB"))

	def test_unknown_values_stay_unknown(self):
		row = bank_row(
			{"name": "BT-1", "bank_account": "Giro", "company": COMPANY, "deposit": "x", "date": "soon"},
			service_account=None,
		)
		self.assertIsNone(row.deposit)
		self.assertIsNone(row.booking_date)
		self.assertIsNone(row.text)
		self.assertEqual(row.key, "BT-1")


class FactsTest(TestCase):
	def test_declared_facts(self):
		keys = [fact.key for fact in FACTS]
		self.assertEqual(len(keys), len(set(keys)))
		types = {fact.key: fact.type for fact in FACTS}
		self.assertEqual(types["amount"], FactType.NUMBER)
		self.assertEqual(types["booking_date"], FactType.DATE)
		self.assertEqual(types["counterparty_iban"], FactType.CODE)
		self.assertEqual(types["counterparty_is_own_account"], FactType.BOOLEAN)
		self.assertTrue(all(fact.label for fact in FACTS))

	def test_a_withdrawal(self):
		found = facts(transaction(), service_account=None, own_ibans={GIRO_IBAN}, stopped_ibans=set())
		self.assertEqual(found["bank_transaction"], "ACC-BTN-2027-00001")
		self.assertEqual(found["direction"], "withdrawal")
		self.assertEqual(found["amount"], Decimal("119.0"))
		self.assertEqual(found["booking_date"], date(2027, 1, 11))
		self.assertEqual(found["counterparty_iban"], "DE06123456780000000005")
		self.assertIs(found["counterparty_is_own_account"], False)
		self.assertIs(found["counterparty_stopped"], False)
		self.assertNotIn("counterparty_account_number", found)
		self.assertNotIn("end_to_end_reference", found)
		self.assertNotIn("service_event_code", found)
		self.assertTrue(set(found) <= {fact.key for fact in FACTS})

	def test_a_deposit_from_an_own_account_on_the_stop_list(self):
		found = facts(
			transaction(deposit=50.0, withdrawal=0.0, bank_party_iban=SAVINGS_IBAN),
			service_account=None,
			own_ibans={SAVINGS_IBAN},
			stopped_ibans={SAVINGS_IBAN},
		)
		self.assertEqual((found["direction"], found["amount"]), ("deposit", Decimal("50.0")))
		self.assertIs(found["counterparty_is_own_account"], True)
		self.assertIs(found["counterparty_stopped"], True)

	def test_what_cannot_be_read_is_left_out(self):
		found = facts(
			transaction(deposit=0.0, withdrawal=0.0, bank_party_iban="DE00 broken", currency=None, date=None),
			service_account=None,
			own_ibans=set(),
			stopped_ibans=set(),
		)
		for key in ("amount", "direction", "counterparty_iban", "counterparty_is_own_account", "currency"):
			with self.subTest(key=key):
				self.assertNotIn(key, found)
		self.assertNotIn("booking_date", found)
		found = facts(
			transaction(bank_party_iban=None), service_account=None, own_ibans=set(), stopped_ibans=set()
		)
		self.assertNotIn("counterparty_stopped", found)

	def test_without_settings_the_stop_list_is_unknown(self):
		found = facts(transaction(), service_account=None, own_ibans=set(), stopped_ibans=None)
		self.assertNotIn("counterparty_stopped", found)
		self.assertIs(found["counterparty_is_own_account"], False)

	def test_the_structured_and_service_facts(self):
		found = facts(
			transaction(
				bank_account="Service",
				transaction_type="T0400-fee",
				bankbote_transaction_code="105",
				bankbote_transaction_code_addition="997",
				bankbote_purpose_code="SALA",
				bankbote_paypal_bank_reference_id="XYZ",
				bankbote_paypal_reference_id="9AB",
				bank_party_account_number="0000000001",
			),
			service_account="Service",
			own_ibans=set(),
			stopped_ibans=set(),
		)
		self.assertEqual(found["transaction_type"], "T0400-fee")
		self.assertEqual(found["service_event_code"], "T0400-fee")
		self.assertIs(found["service_fee_row"], True)
		self.assertEqual(found["bank_transaction_code"], "105")
		self.assertEqual(found["bank_transaction_code_addition"], "997")
		self.assertEqual(found["purpose_code"], "SALA")
		self.assertEqual(found["service_bank_reference"], "XYZ")
		self.assertEqual(found["service_related_record"], "9AB")
		self.assertEqual(found["counterparty_account_number"], "0000000001")
		found = facts(
			transaction(bank_account="Service", transaction_type="T0400"),
			service_account="Service",
			own_ibans=set(),
			stopped_ibans=set(),
		)
		self.assertIs(found["service_fee_row"], False)


class KnownEmptyTest(TestCase):
	"""A fact is passed as empty only where the pack knows that the value does not exist; everywhere else an empty
	field stays unknown, because the transport may not have filled it."""

	SERVICE_FACTS = (
		"service_event_code",
		"service_fee_row",
		"service_bank_reference",
		"service_related_record",
	)

	def found(self, values, service_account):
		return facts(values, service_account=service_account, own_ibans=set(), stopped_ibans=set())

	def test_a_row_on_another_bank_account_than_the_service_has_no_service_facts(self):
		found = self.found(
			transaction(transaction_type="Lastschrift", description="Bank reference: BR-1")
			| {STRUCTURED_FIELDS["related_source_record_id"]: "9AB"},
			"Service",
		)
		for key in self.SERVICE_FACTS:
			with self.subTest(key=key):
				self.assertIn(key, found)
				self.assertIsNone(found[key])

	def test_without_a_service_account_in_the_settings_the_service_facts_stay_unknown(self):
		found = self.found(transaction(), None)
		self.assertEqual(set(self.SERVICE_FACTS) & set(found), set())

	def test_a_row_whose_bank_account_is_not_known_has_unknown_service_facts(self):
		found = self.found(transaction(bank_account=None), "Service")
		self.assertEqual(set(self.SERVICE_FACTS) & set(found), set())

	def test_an_empty_field_of_a_service_row_stays_unknown(self):
		found = self.found(
			transaction(bank_account="Service", transaction_type=None, description=None), "Service"
		)
		self.assertEqual(set(self.SERVICE_FACTS) & set(found), set())

	def test_no_other_fact_is_passed_as_empty(self):
		empty = {key: None for key in reading.STOCK_FIELDS if key not in ("name", "bank_account", "company")}
		found = self.found(transaction(**empty) | dict.fromkeys(STRUCTURED_FIELDS.values(), ""), "Service")
		self.assertEqual({key for key, value in found.items() if value is None}, set(self.SERVICE_FACTS))


class KnownAsTest(TestCase):
	"""What the company knows the counterparty as, live from its own Bank Accounts and its settings, so that the
	general rules of the parties leave its rows to the rules of their own: an own Bank Account, the payment service,
	or a payee of liabilities by IBAN or creditor id; another counterparty where the row names its counterparty's
	account and it is none of them; unknown for a row that names neither, and for a company without settings."""

	NAMED = reading.NamedCounterparties(
		service_ibans=(SERVICE_IBAN,),
		payee_ibans=("de76 1234 5678 0000 0000 06",),
		payee_creditor_ids=("de98 zzz09999999999",),
	)

	def known_as(self, named=NAMED, **fields):
		found = facts(
			transaction(**fields),
			service_account=None,
			own_ibans={SAVINGS_IBAN},
			stopped_ibans=set(),
			named=named,
		)
		return found.get("counterparty_known_as", "unknown")

	def test_declared_with_its_choices(self):
		(fact,) = (fact for fact in FACTS if fact.key == "counterparty_known_as")
		self.assertEqual(fact.type, FactType.CODE)
		self.assertEqual(
			[value for value, _label in fact.choices],
			["own_account", "payment_service", "liability_payee", "other"],
		)

	def test_each_kind_of_counterparty(self):
		self.assertEqual(self.known_as(bank_party_iban=SAVINGS_IBAN), "own_account")
		self.assertEqual(self.known_as(bank_party_iban=SERVICE_IBAN.lower()), "payment_service")
		self.assertEqual(self.known_as(bank_party_iban=TAX_OFFICE_IBAN), "liability_payee")
		self.assertEqual(
			self.known_as(bank_party_iban=CUSTOMER_IBAN, bankbote_creditor_id="DE98ZZZ09999999999"),
			"liability_payee",
		)
		self.assertEqual(
			self.known_as(bank_party_iban=CUSTOMER_IBAN, description="SEPA CRED+DE98ZZZ09999999999"),
			"liability_payee",
		)

	def test_an_own_account_comes_first(self):
		named = reading.NamedCounterparties((SAVINGS_IBAN,), (SAVINGS_IBAN,), ())
		self.assertEqual(self.known_as(named, bank_party_iban=SAVINGS_IBAN), "own_account")
		named = reading.NamedCounterparties((SERVICE_IBAN,), (SERVICE_IBAN,), ())
		self.assertEqual(self.known_as(named, bank_party_iban=SERVICE_IBAN), "payment_service")

	def test_another_counterparty_where_the_row_names_its_counterpartys_account(self):
		self.assertEqual(self.known_as(bank_party_iban=CUSTOMER_IBAN), "other")
		self.assertEqual(
			self.known_as(bank_party_iban=None, bank_party_account_number="merchant-0001@example.com"),
			"other",
		)

	def test_unknown_without_an_account_or_without_settings(self):
		self.assertEqual(self.known_as(bank_party_iban=None), "unknown")
		self.assertEqual(self.known_as(bank_party_iban="DE00 broken"), "unknown")
		self.assertEqual(self.known_as(None, bank_party_iban=TAX_OFFICE_IBAN), "unknown")
		self.assertEqual(
			self.known_as(bank_party_iban=None, bankbote_creditor_id="DE98ZZZ09999999999"), "liability_payee"
		)


class OwnAccountTest(TestCase):
	def test_a_bank_account(self):
		account = own_account(
			{
				"name": "Giro - Example Bank",
				"company": COMPANY,
				"account": "1200 - Bank - EXT",
				"account_currency": "EUR",
				"iban": "de17 1234 5678 0000 0000 01",
				"bank_account_no": None,
			}
		)
		self.assertEqual(
			(account.key, account.company, account.currency, account.iban, account.ledger_account),
			("Giro - Example Bank", COMPANY, "EUR", GIRO_IBAN, "1200 - Bank - EXT"),
		)
		self.assertIsNone(account.account_number)

	def test_a_payment_service_account_has_an_account_number(self):
		account = own_account(
			{
				"name": "Service",
				"company": COMPANY,
				"account": "1201",
				"account_currency": "EUR",
				"bank_account_no": "S-1",
			}
		)
		self.assertEqual((account.iban, account.account_number), (None, "S-1"))

	def test_an_invalid_iban_is_unknown(self):
		self.assertIsNone(own_account({"name": "X", "company": COMPANY, "iban": "DE00"}).iban)


class OpenInvoiceTest(TestCase):
	def test_a_sales_invoice_is_quoted_by_its_name(self):
		invoice = open_invoice(
			{
				"name": "RE-2027-0001",
				"company": COMPANY,
				"customer": "Example Customer",
				"outstanding_amount": 1190.0,
				"currency": "EUR",
				"posting_date": date(2027, 1, 4),
				"due_date": "2027-01-18",
			},
			InvoiceKind.SALES,
			(CUSTOMER_IBAN,),
		)
		self.assertEqual(
			(invoice.number, invoice.kind, invoice.party, invoice.outstanding, invoice.party_ibans),
			("RE-2027-0001", InvoiceKind.SALES, "Example Customer", Decimal("1190.0"), (CUSTOMER_IBAN,)),
		)
		self.assertEqual((invoice.posting_date, invoice.due_date), (date(2027, 1, 4), date(2027, 1, 18)))

	def test_a_purchase_invoice_is_quoted_by_the_suppliers_number(self):
		invoice = open_invoice(
			{
				"name": "PI-1",
				"bill_no": "INV-77",
				"supplier": "Example Supplies Ltd",
				"outstanding_amount": 119.0,
			},
			InvoiceKind.PURCHASE,
			(),
		)
		self.assertEqual((invoice.number, invoice.party), ("INV-77", "Example Supplies Ltd"))
		self.assertEqual(open_invoice({"name": "PI-2"}, InvoiceKind.PURCHASE, ()).number, "")


class OpenLiabilitiesTest(TestCase):
	def entry(self, day, credit=0.0, debit=0.0, party=None):
		return {"posting_date": day, "credit": credit, "debit": debit, "party": party}

	def test_credits_by_month_paid_oldest_first(self):
		entries = [
			self.entry(date(2026, 11, 30), credit=500.0),
			self.entry(date(2026, 12, 31), credit=300.0),
			self.entry(date(2026, 12, 10), credit=200.0),
			self.entry(date(2027, 1, 10), debit=600.0),
		]
		found = open_liabilities(entries, "wage_tax", COMPANY, "month")
		self.assertEqual(found, (OpenLiability("wage_tax", COMPANY, Decimal("400.0"), "2026-12"),))

	def test_by_party_and_quarter(self):
		entries = [
			self.entry("2026-11-30", credit=10.0, party="A"),
			self.entry(date(2026, 8, 31), credit=20.0, party="B"),
			self.entry(date(2026, 9, 30), credit=5.0, party="B"),
			self.entry(date(2026, 12, 31), credit=1.0, party="B"),
		]
		found = open_liabilities(entries, "net_wages", COMPANY, "quarter")
		self.assertEqual(
			found,
			(
				OpenLiability("net_wages", COMPANY, Decimal("10.0"), "2026-Q4", "A"),
				OpenLiability("net_wages", COMPANY, Decimal("25.0"), "2026-Q3", "B"),
				OpenLiability("net_wages", COMPANY, Decimal("1.0"), "2026-Q4", "B"),
			),
		)

	def test_overpaid_and_unreadable_entries(self):
		self.assertEqual(
			open_liabilities(
				[self.entry(date(2026, 12, 1), credit=10.0), self.entry(date(2026, 12, 2), debit=20.0)],
				"wage_tax",
				COMPANY,
				"month",
			),
			(),
		)
		self.assertIsNone(
			open_liabilities([self.entry(None, credit=1.0)], "wage_tax", COMPANY, "month"),
		)
		self.assertIsNone(
			open_liabilities([self.entry(date(2026, 12, 1), credit="x")], "wage_tax", COMPANY, "month"),
		)
		self.assertIsNone(open_liabilities([], "wage_tax", COMPANY, "week"))

	def test_the_module_imports_no_frappe(self):
		self.assertFalse(hasattr(reading, "frappe"))


class LedgerUntilTest(TestCase):
	"""The entries of a liability account up to a row's date, with a cancelled voucher and its reversal netted out,
	as ERPNext leaves them with the immutable ledger: the original lines stay on their date and the reversal is posted
	on the day of the cancellation."""

	def entry(self, day, voucher, credit=0.0, debit=0.0, party=None, party_type=None):
		return {
			"posting_date": day,
			"voucher_type": "Journal Entry",
			"voucher_no": voucher,
			"credit": credit,
			"debit": debit,
			"party": party,
			"party_type": party_type,
		}

	def test_an_undone_payment_and_its_reversal_count_for_nothing(self):
		entries = [
			self.entry(date(2026, 12, 31), "PAYROLL-1", credit=500.0),
			self.entry(date(2027, 1, 10), "PAYMENT-1", debit=500.0),
			self.entry(date(2027, 3, 3), "PAYMENT-1", credit=500.0),
		]
		for until in (date(2027, 1, 10), date(2027, 3, 31)):
			found = ledger_until(entries, until)
			self.assertEqual(
				found,
				[
					{
						"posting_date": date(2026, 12, 31),
						"credit": Decimal("500.0"),
						"debit": Decimal(0),
						"party": None,
						"party_type": None,
					}
				],
			)
			self.assertEqual(
				open_liabilities(found, "wage_tax", COMPANY, "month"),
				(OpenLiability("wage_tax", COMPANY, Decimal("500.0"), "2026-12"),),
			)

	def test_a_cancelled_liability_is_no_liability_and_its_reversal_no_credit_of_a_later_period(self):
		entries = [
			self.entry(date(2026, 12, 31), "PAYROLL-1", credit=500.0),
			self.entry(date(2027, 2, 1), "PAYROLL-1", debit=500.0),
			self.entry(date(2027, 2, 28), "PAYROLL-2", credit=300.0),
		]
		self.assertEqual(ledger_until(entries, date(2027, 1, 15)), [])
		self.assertEqual(
			open_liabilities(ledger_until(entries, date(2027, 3, 10)), "wage_tax", COMPANY, "month"),
			(OpenLiability("wage_tax", COMPANY, Decimal("300.0"), "2027-02"),),
		)

	def test_a_voucher_on_one_day_stays_as_it_is_and_later_ones_are_left_out(self):
		entries = [
			self.entry("2026-12-31", "PAYROLL-1", credit=500.0, party="EMP-1", party_type="Employee"),
			self.entry("2026-12-31", "PAYROLL-1", debit=100.0, party="EMP-1", party_type="Employee"),
			self.entry(date(2027, 1, 20), "PAYMENT-1", debit=400.0, party="EMP-1", party_type="Employee"),
		]
		self.assertEqual(
			ledger_until(entries, date(2027, 1, 10)),
			[
				{
					"posting_date": date(2026, 12, 31),
					"credit": Decimal("500.0"),
					"debit": Decimal(0),
					"party": "EMP-1",
					"party_type": "Employee",
				},
				{
					"posting_date": date(2026, 12, 31),
					"credit": Decimal(0),
					"debit": Decimal("100.0"),
					"party": "EMP-1",
					"party_type": "Employee",
				},
			],
		)

	def test_a_part_taken_back_later_is_netted_on_the_first_day_by_party(self):
		entries = [
			self.entry(date(2026, 12, 31), "PAYROLL-1", credit=100.0, party="EMP-1", party_type="Employee"),
			self.entry(date(2026, 12, 31), "PAYROLL-1", credit=70.0, party="EMP-2", party_type="Employee"),
			self.entry(date(2027, 1, 5), "PAYROLL-1", debit=40.0, party="EMP-1", party_type="Employee"),
			self.entry(date(2027, 1, 5), "PAYROLL-1", debit=90.0, party="EMP-2", party_type="Employee"),
		]
		self.assertEqual(
			ledger_until(entries, date(2027, 1, 10)),
			[
				{
					"posting_date": date(2026, 12, 31),
					"credit": Decimal("60.0"),
					"debit": Decimal(0),
					"party": "EMP-1",
					"party_type": "Employee",
				},
				{
					"posting_date": date(2026, 12, 31),
					"credit": Decimal(0),
					"debit": Decimal("20.0"),
					"party": "EMP-2",
					"party_type": "Employee",
				},
			],
		)

	def test_an_entry_without_a_voucher_stands_alone(self):
		entries = [
			{"posting_date": date(2026, 12, 31), "credit": 10.0, "debit": 0.0},
			{"posting_date": date(2027, 1, 2), "credit": 0.0, "debit": 10.0},
		]
		self.assertEqual(len(ledger_until(entries, date(2027, 1, 10))), 2)

	def test_an_entry_that_cannot_be_read(self):
		self.assertIsNone(ledger_until([self.entry(None, "PAYROLL-1", credit=1.0)], date(2027, 1, 1)))
		self.assertIsNone(
			ledger_until([self.entry(date(2027, 1, 1), "PAYROLL-1", credit="x")], date(2027, 1, 1))
		)
		self.assertIsNone(
			ledger_until([self.entry(date(2027, 1, 1), "PAYROLL-1", debit=float("nan"))], date(2027, 1, 1))
		)


class OpeningEntriesTest(TestCase):
	"""A liability carried into the books by an opening entry on the first day of the books belongs to the period
	before that day, so that the payment of the last month before the cut-over finds it open and the months after it
	are not held up by it."""

	CUT_OVER = date(2027, 1, 1)

	def entry(self, day, voucher, credit=0.0, debit=0.0, opening=False, party=None):
		return {
			"posting_date": day,
			"voucher_type": "Journal Entry",
			"voucher_no": voucher,
			"credit": credit,
			"debit": debit,
			"party": party,
			"party_type": "Employee" if party else None,
			"is_opening": "Yes" if opening else "No",
		}

	def opening_and_january(self, credit_opening, credit_january, party=None):
		return [
			self.entry(self.CUT_OVER, "OPENING-1", credit=credit_opening, opening=True, party=party),
			self.entry(date(2027, 1, 31), "PAYROLL-1", credit=credit_january, party=party),
		]

	def test_an_opening_entry_counts_for_the_month_and_the_quarter_before_the_cut_over(self):
		netted = ledger_until(self.opening_and_january(412.5, 430.0), date(2027, 2, 10))
		self.assertEqual(
			open_liabilities(netted, "wage_tax", COMPANY, "month"),
			(
				OpenLiability("wage_tax", COMPANY, Decimal("412.5"), "2026-12"),
				OpenLiability("wage_tax", COMPANY, Decimal("430.0"), "2027-01"),
			),
		)
		self.assertEqual(
			[item.period for item in open_liabilities(netted, "vat_prepayment", COMPANY, "quarter")],
			["2026-Q4", "2027-Q1"],
		)

	def test_an_opening_entry_dated_on_the_last_day_before_the_cut_over_keeps_its_month(self):
		entries = [self.entry(date(2026, 12, 31), "OPENING-1", credit=10.0, opening=True)]
		self.assertEqual(
			open_liabilities(ledger_until(entries, date(2027, 1, 10)), "wage_tax", COMPANY, "month"),
			(OpenLiability("wage_tax", COMPANY, Decimal("10.0"), "2026-12"),),
		)

	def test_only_an_opening_entry_moves_and_the_flag_travels_through_the_netting(self):
		netted = ledger_until(
			[self.entry(self.CUT_OVER, "PAYROLL-0", credit=5.0, opening=False)], date(2027, 1, 10)
		)
		self.assertEqual(netted[0].get("opening"), None)
		self.assertEqual(open_liabilities(netted, "wage_tax", COMPANY, "month")[0].period, "2027-01")
		moved = ledger_until(
			[
				self.entry(self.CUT_OVER, "OPENING-1", credit=5.0, opening=True),
				self.entry(date(2027, 3, 1), "OPENING-1", debit=2.0, opening=True),
			],
			date(2027, 3, 10),
		)
		self.assertEqual(moved[0]["opening"], True)
		self.assertEqual(open_liabilities(moved, "wage_tax", COMPANY, "month")[0].period, "2026-12")

	def test_the_wage_tax_of_december_paid_in_january_and_the_months_after_it(self):
		account = LiabilityAccount("wage_tax", "1741 Wage tax", "month")
		accounts = {"wage_tax_account": "1741 Wage tax"}
		entries = self.opening_and_january(412.5, 430.0)
		december = row(
			amount=Decimal("-412.50"),
			counterparty_iban=TAX_OFFICE_IBAN,
			booking_date=date(2027, 1, 10),
			text="StNr 000/000/00000 Lohnsteuer Dez. 26 412,50",
		)
		open_then = open_liabilities(
			ledger_until(entries, december.booking_date), "wage_tax", COMPANY, "month"
		)
		self.assertTrue(match_tax_payment(december, accounts, (account,), open_then).certain)
		entries.append(self.entry(date(2027, 1, 10), "PAYMENT-1", debit=412.5))
		january = replace(
			december,
			amount=Decimal("-430.00"),
			booking_date=date(2027, 2, 10),
			text="StNr 000/000/00000 Lohnsteuer Jan. 27 430,00",
		)
		open_later = open_liabilities(
			ledger_until(entries, january.booking_date), "wage_tax", COMPANY, "month"
		)
		result = match_tax_payment(january, accounts, (account,), open_later)
		self.assertTrue(result.certain, result.reasons)

	def test_the_vat_of_december_paid_in_january(self):
		account = LiabilityAccount("vat_prepayment", "1780 VAT prepayment", "month")
		entries = self.opening_and_january(1190.0, 950.0)
		paid = row(
			amount=Decimal("-1190.00"),
			counterparty_iban=TAX_OFFICE_IBAN,
			booking_date=date(2027, 1, 11),
			text="StNr 000/000/00000 Umsatzsteuer Dez. 26 1.190,00",
		)
		found = open_liabilities(ledger_until(entries, paid.booking_date), "vat_prepayment", COMPANY, "month")
		result = match_tax_payment(paid, {"vat_prior_year_account": "1780 VAT prepayment"}, (account,), found)
		self.assertTrue(result.certain, result.reasons)

	def test_social_security_of_december_paid_in_january(self):
		entries = self.opening_and_january(980.4, 1001.2)
		paid = row(
			amount=Decimal("-980.40"),
			counterparty_iban=None,
			creditor_id="DE98ZZZ09999999999",
			booking_date=date(2027, 1, 12),
			text="EUR 980,40. BEITRAG 1226 - 1226",
		)
		found = open_liabilities(
			ledger_until(entries, paid.booking_date), "social_security", COMPANY, "month"
		)
		payee = LiabilityPayee(("social_security",), creditor_ids=("DE98ZZZ09999999999",))
		result = match_liability_payment(paid, found, (payee,))
		self.assertTrue(result.certain, result.reasons)
		self.assertEqual(result.value.liabilities[0].period, "2026-12")


class DirectDebitReturnFactTest(TestCase):
	def found(self, **fields):
		return facts(transaction(**fields), service_account=None, own_ibans=set(), stopped_ibans=set())

	def test_a_row_reads_as_a_return_by_its_transaction_type_or_its_description(self):
		self.assertIs(
			self.found(transaction_type="Retoure", description="Muster")["direct_debit_return"], True
		)
		self.assertIs(
			self.found(transaction_type=None, description="RUECKLASTSCHRIFT MREF+M-1")["direct_debit_return"],
			True,
		)
		self.assertIs(
			self.found(transaction_type="Lastschrift", description="Kontofuehrung")["direct_debit_return"],
			False,
		)
		self.assertNotIn("direct_debit_return", self.found(transaction_type=None, description=None))
