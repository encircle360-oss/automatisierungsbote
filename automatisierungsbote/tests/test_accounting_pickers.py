"""The pickers of the payment service's fields of the Bank Posting Settings: the event codes the rows of the
service's Bank Account carry, with what the data shows of each, and the IBANs that rows of the company's other Bank
Accounts show when they carry the bank reference of a row of the service. Both fields keep their format, one entry
per line; what the person did not choose is not written, and what the field holds stays listed."""

from datetime import date, timedelta
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.observed import Seen, value_key
from automatisierungsbote.packs.accounting import pickers
from automatisierungsbote.packs.accounting.pickers import (
	EVENT_CODE_MEANINGS,
	SeenCode,
	SeenIban,
	chosen_ibans,
	event_code_choices,
	event_codes_summary,
	event_codes_value,
	iban_choices,
	iban_key,
	ibans_summary,
	ibans_value,
	observed_values,
	paired_ibans,
	reads_as_tax_office,
	tax_office_iban_choices,
	tax_office_ibans,
)
from automatisierungsbote.packs.accounting.reading import FACTS
from automatisierungsbote.tests.accounting_data import (
	BROKEN_IBAN,
	CUSTOMER_IBAN,
	DAY,
	OTHER_COMPANY,
	SERVICE_IBAN,
	STRANGER_IBAN,
	SUPPLIER_IBAN,
	TAX_OFFICE_IBAN,
	row,
)


class EventCodeTest(TestCase):
	def test_each_code_the_data_shows_with_its_rows_directions_and_latest_date(self):
		seen = [
			SeenCode("T0400", 3, withdrawals=3, latest=date(2027, 1, 9)),
			SeenCode("T0006", 40, deposits=38, withdrawals=2, latest=date(2027, 1, 10)),
		]
		self.assertEqual(
			event_code_choices(seen, None),
			[
				{
					"code": "T0006",
					"meaning": "",
					"rows": 40,
					"directions": ["deposit", "withdrawal"],
					"latest": "2027-01-10",
					"seen": True,
					"chosen": False,
				},
				{
					"code": "T0400",
					"meaning": "Withdrawal to the bank",
					"rows": 3,
					"directions": ["withdrawal"],
					"latest": "2027-01-09",
					"seen": True,
					"chosen": False,
				},
			],
		)

	def test_the_codes_of_the_field_are_chosen_and_one_the_data_lacks_stays_listed(self):
		seen = [SeenCode("t0300 ", 2, deposits=2, latest=date(2027, 1, 2))]
		choices = event_code_choices(seen, "T0300\nT0403, X-1")
		self.assertEqual(
			[(item["code"], item["seen"], item["chosen"], item["rows"]) for item in choices],
			[("T0300", True, True, 2), ("T0403", False, True, 0), ("X-1", False, True, 0)],
		)
		self.assertEqual(choices[1]["directions"], [])
		self.assertEqual(choices[1]["latest"], "")
		self.assertEqual(choices[1]["meaning"], "Withdrawal to the bank")

	def test_spellings_of_one_code_are_counted_together(self):
		seen = [
			SeenCode("T0400", 2, withdrawals=2, latest=date(2027, 1, 3)),
			SeenCode("t0400", 1, deposits=1, latest=date(2027, 1, 5)),
			SeenCode("T0400", 1, withdrawals=1),
		]
		(choice,) = event_code_choices(seen, None)
		self.assertEqual(
			(choice["code"], choice["rows"], choice["directions"], choice["latest"]),
			("T0400", 4, ["deposit", "withdrawal"], "2027-01-05"),
		)

	def test_a_row_without_a_code_is_left_out(self):
		self.assertEqual(event_code_choices([SeenCode(" ", 5), SeenCode(None, 2)], None), [])

	def test_only_the_codes_the_documentation_names_have_a_meaning(self):
		self.assertEqual(
			dict(EVENT_CODE_MEANINGS),
			{
				"T0300": "Deposit from the bank",
				"T0400": "Withdrawal to the bank",
				"T0403": "Withdrawal to the bank",
			},
		)

	def test_the_chosen_codes_are_written_one_per_line_keeping_those_of_the_field_first(self):
		self.assertEqual(
			event_codes_value("T0403, T0300\nX-1", ["T0300", "T0400", "t0403", " ", 7]),
			"T0403\nT0300\nT0400",
		)
		self.assertIsNone(event_codes_value("T0300", []))
		self.assertEqual(event_codes_value(None, ["T0400", "T0400"]), "T0400")

	def test_a_chosen_entry_with_a_separator_is_written_as_its_lines(self):
		self.assertEqual(event_codes_value(None, ["T0300\nT0400"]), "T0300\nT0400")

	def test_the_summary_names_each_code_once_with_its_meaning(self):
		self.assertEqual(
			event_codes_summary("T0300\nt0300\nX-1"),
			[{"code": "T0300", "meaning": "Deposit from the bank"}, {"code": "X-1", "meaning": ""}],
		)
		self.assertEqual(event_codes_summary(None), [])


SERVICE_ACCOUNT = "service"


def service_row(key: str, reference: str | None, day: date = DAY, **fields) -> object:
	return row(
		key,
		account=SERVICE_ACCOUNT,
		booking_date=day,
		source_event_code="T0400",
		source_bank_reference=reference,
		**fields,
	)


def bank_row(
	key: str, text: str | None, iban: str | None = SERVICE_IBAN, day: date = DAY, **fields
) -> object:
	return row(key, booking_date=day, counterparty_iban=iban, text=text, **fields)


class PairedIbanTest(TestCase):
	def test_the_iban_of_each_bank_row_that_carries_a_bank_reference_with_the_number_of_rows(self):
		services = [service_row("s1", "7XK29QF"), service_row("s2", "9PL11AB"), service_row("s3", None)]
		banks = [
			bank_row("b1", "Transfer 7XK29QF"),
			bank_row("b2", "Payout", reference="9pl11ab"),
			bank_row("b3", "Transfer 7XK29QF and 9PL11AB", iban=CUSTOMER_IBAN.lower()),
			bank_row("b4", "Transfer 7XK29QFX"),
			bank_row("b5", "Transfer 7XK29QF", iban=None),
			bank_row("b6", "Transfer 7XK29QF", iban=BROKEN_IBAN),
		]
		self.assertEqual(paired_ibans(services, banks, 5), [(SERVICE_IBAN, 2), (CUSTOMER_IBAN, 1)])

	def test_only_rows_of_the_same_company_on_another_account_within_the_window(self):
		services = [service_row("s1", "7XK29QF")]
		banks = [
			bank_row("b1", "7XK29QF", day=DAY + timedelta(days=5)),
			bank_row("b2", "7XK29QF", iban=CUSTOMER_IBAN, day=DAY + timedelta(days=6)),
			bank_row("b3", "7XK29QF", iban=STRANGER_IBAN, company=OTHER_COMPANY),
			bank_row("b4", "7XK29QF", iban=CUSTOMER_IBAN, account=SERVICE_ACCOUNT),
			bank_row("b5", "7XK29QF", iban=CUSTOMER_IBAN, day=None),
			bank_row("b6", "7XK29QF", iban=CUSTOMER_IBAN, day=DAY - timedelta(days=6)),
		]
		self.assertEqual(paired_ibans(services, banks, 5), [(SERVICE_IBAN, 1)])
		self.assertEqual(paired_ibans([service_row("s2", "7XK29QF", day=None)], banks, 5), [])

	def test_the_same_number_of_rows_is_ordered_by_iban(self):
		services = [service_row("s1", "7XK29QF")]
		banks = [bank_row("b1", "7XK29QF", iban=SERVICE_IBAN), bank_row("b2", "7XK29QF", iban=CUSTOMER_IBAN)]
		self.assertEqual(paired_ibans(services, banks, 0), [(CUSTOMER_IBAN, 1), (SERVICE_IBAN, 1)])


def key(iban: str) -> str:
	return f"k-{iban[-2:]}"


class IbanChoiceTest(TestCase):
	def test_a_proposal_is_masked_with_an_opaque_key_and_the_field_s_ibans_are_chosen(self):
		stored = f"{SERVICE_IBAN[:4]} {SERVICE_IBAN[4:]}\n{STRANGER_IBAN}\nnot an iban"
		choices = iban_choices([(SERVICE_IBAN, 2), (CUSTOMER_IBAN, 1)], stored, key)
		self.assertEqual(
			choices,
			[
				{"key": "k-03", "masked": "DE60…0003", "rows": 2, "seen": True, "chosen": True},
				{"key": "k-04", "masked": "DE33…0004", "rows": 1, "seen": True, "chosen": False},
				{"key": "k-10", "masked": "DE65…0010", "rows": 0, "seen": False, "chosen": True},
			],
		)
		self.assertNotIn(SERVICE_IBAN, repr(choices))

	def test_the_keys_name_only_ibans_that_were_offered(self):
		offered = [SERVICE_IBAN, CUSTOMER_IBAN]
		self.assertEqual(chosen_ibans(["k-04", "k-99", 5, None], offered, key), [CUSTOMER_IBAN])
		self.assertEqual(chosen_ibans("k-04", offered, key), [])

	def test_the_key_depends_on_the_secret_and_the_scope_and_hides_the_iban(self):
		one = iban_key("secret", "user\ncompany", SERVICE_IBAN)
		self.assertEqual(one, iban_key("secret", "user\ncompany", SERVICE_IBAN))
		self.assertNotEqual(one, iban_key("other", "user\ncompany", SERVICE_IBAN))
		self.assertNotEqual(one, iban_key("secret", "user\nother", SERVICE_IBAN))
		self.assertNotEqual(one, iban_key(b"secret", "user\ncompany", CUSTOMER_IBAN))
		self.assertNotIn(SERVICE_IBAN[-6:], one)
		self.assertRegex(one, r"^[0-9a-f]{32}$")

	def test_the_chosen_ibans_are_written_keeping_the_field_s_lines_as_typed(self):
		stored = f"{SERVICE_IBAN[:4]} {SERVICE_IBAN[4:]}\n{STRANGER_IBAN}, not an iban"
		self.assertEqual(
			ibans_value(stored, [SERVICE_IBAN, CUSTOMER_IBAN]),
			f"{SERVICE_IBAN[:4]} {SERVICE_IBAN[4:]}\nnot an iban\n{CUSTOMER_IBAN}",
		)
		self.assertIsNone(ibans_value(STRANGER_IBAN, []))
		self.assertEqual(ibans_value(None, [CUSTOMER_IBAN, CUSTOMER_IBAN]), CUSTOMER_IBAN)

	def test_the_summary_masks_each_iban_and_is_none_for_an_entry_that_is_no_iban(self):
		self.assertEqual(ibans_summary(f"{SERVICE_IBAN}\n{SERVICE_IBAN.lower()}"), ["DE60…0003"])
		self.assertEqual(ibans_summary(""), [])
		self.assertIsNone(ibans_summary(f"{SERVICE_IBAN}\n{BROKEN_IBAN}"))

	def test_the_module_names_no_frappe(self):
		self.assertNotIn("frappe", pickers.__dict__)


class ObservedTest(TestCase):
	"""What "Choose from the rows" offers for a fact of a Bank Transaction: each value the latest rows show, with the
	number of its rows, the directions seen, the date of its latest row and the counterparty's name as the rows spell
	it most often."""

	def test_the_observed_facts_and_how_their_values_are_shown(self):
		"""An account identifier is masked; a creditor id, a mandate reference and the codes of the bank and of the
		payment service are shown in full, because a person recognises them only in full and none of them opens an
		account. A reference that changes from row to row is not offered."""
		observed = {fact.key: fact.plain for fact in FACTS if fact.observed}
		self.assertEqual(
			observed,
			{
				"counterparty_iban": False,
				"counterparty_account_number": False,
				"creditor_id": True,
				"mandate_reference": True,
				"transaction_type": True,
				"bank_transaction_code": True,
				"bank_transaction_code_addition": True,
				"purpose_code": True,
				"service_event_code": True,
			},
		)

	def test_each_value_with_its_rows_directions_latest_date_and_most_frequent_name(self):
		rows = [
			(
				{"bank_party_name": " Example Supplies Ltd "},
				{"counterparty_iban": SUPPLIER_IBAN, "direction": "withdrawal", "booking_date": DAY},
			),
			(
				{"bank_party_name": "EXAMPLE SUPPLIES"},
				{
					"counterparty_iban": SUPPLIER_IBAN,
					"direction": "deposit",
					"booking_date": DAY - timedelta(days=3),
				},
			),
			(
				{"bank_party_name": "Example Supplies Ltd"},
				{"counterparty_iban": SUPPLIER_IBAN, "direction": "withdrawal", "booking_date": None},
			),
			({"bank_party_name": None}, {"counterparty_iban": CUSTOMER_IBAN}),
			({"bank_party_name": "Nobody"}, {"counterparty_iban": None}),
			({}, {"creditor_id": "DE98ZZZ09999999999"}),
		]
		self.assertEqual(
			observed_values(rows, "counterparty_iban"),
			[
				Seen(SUPPLIER_IBAN, 3, DAY, "Example Supplies Ltd", ("Deposit", "Withdrawal")),
				Seen(CUSTOMER_IBAN, 1, None, None, ()),
			],
		)
		self.assertEqual(observed_values(rows, "mandate_reference"), [])

	def test_the_settings_picker_keys_an_iban_as_every_observed_value_is_keyed(self):
		self.assertEqual(
			iban_key("secret", "scope", SERVICE_IBAN), value_key("secret", "scope", SERVICE_IBAN)
		)


REFUND_IBAN = "DE86123456780000000020"
OTHER_OFFICE_IBAN = "DE59123456780000000021"
MUNICIPALITY_IBAN = "DE32123456780000000022"
PAYMENT_TEXT = "Lohnsteuer Okt.26 412,50 Umsatzsteuer Sep.26 1.190,00"
REFUND_TEXT = "Umsatzsteuer Sep.26 120,00 EREF+0000001"


class TaxOfficeIbanTest(TestCase):
	"""The other IBANs of the tax office: the counterparties of the company's rows whose text reads completely as a
	text of the tax office, as the rule of the tax office reads it, and that are not yet an IBAN of the payee of the
	wage tax. A text with a tax word that the reader does not read completely, such as an invoice that names the value
	added tax, is no evidence; a text of trade tax alone is the municipality's."""

	def test_a_text_reads_as_the_tax_office_s_only_when_it_is_read_completely_and_names_no_trade_tax_alone(
		self,
	):
		for text in (PAYMENT_TEXT, REFUND_TEXT, "SVWZ+Koerperschaftst. IV.Vj.26 300,00"):
			with self.subTest(text=text):
				self.assertTrue(reads_as_tax_office(text))
		for text in (
			"Gewerbesteuer 15.08.2026",
			"Rechnung 4711 Umsatzsteuer 19,00",
			"Umsatzsteuer und Lohnsteuer",
			"Miete Oktober 2026",
			None,
		):
			with self.subTest(text=text):
				self.assertFalse(reads_as_tax_office(text))

	def test_each_new_iban_with_its_rows_directions_and_latest_date(self):
		rows = [
			row("a", counterparty_iban=REFUND_IBAN, amount=Decimal("120.00"), text=REFUND_TEXT),
			row(
				"b",
				counterparty_iban=f"{REFUND_IBAN[:4]} {REFUND_IBAN[4:].lower()}",
				text=PAYMENT_TEXT,
				booking_date=DAY - timedelta(days=40),
			),
			row("c", counterparty_iban=REFUND_IBAN, deposit=Decimal("5.00"), amount=None, text=REFUND_TEXT),
			row("d", counterparty_iban=TAX_OFFICE_IBAN, text=PAYMENT_TEXT),
			row("e", counterparty_iban=MUNICIPALITY_IBAN, text="Gewerbesteuer 15.08.2026"),
			row("f", counterparty_iban=SUPPLIER_IBAN, text="Rechnung 4711 Umsatzsteuer 19,00"),
			row("g", counterparty_iban=None, text=PAYMENT_TEXT),
			row("h", counterparty_iban=BROKEN_IBAN, text=PAYMENT_TEXT),
			row("i", counterparty_iban=OTHER_OFFICE_IBAN, text=PAYMENT_TEXT, booking_date=None),
			row("j", counterparty_iban=OTHER_OFFICE_IBAN, amount=None, text=PAYMENT_TEXT),
		]
		self.assertEqual(
			tax_office_ibans(rows, [TAX_OFFICE_IBAN.lower()]),
			[SeenIban(REFUND_IBAN, 3, 2, 1, DAY), SeenIban(OTHER_OFFICE_IBAN, 2, 0, 1, DAY)],
		)

	def test_the_same_number_of_rows_is_ordered_by_the_latest_then_by_iban(self):
		rows = [
			row("a", counterparty_iban=OTHER_OFFICE_IBAN, text=PAYMENT_TEXT),
			row("b", counterparty_iban=REFUND_IBAN, text=PAYMENT_TEXT),
			row(
				"c",
				counterparty_iban=MUNICIPALITY_IBAN,
				text=PAYMENT_TEXT,
				booking_date=DAY + timedelta(days=1),
			),
		]
		self.assertEqual(
			[item.iban for item in tax_office_ibans(rows, [])],
			[MUNICIPALITY_IBAN, OTHER_OFFICE_IBAN, REFUND_IBAN],
		)

	def test_a_suggestion_is_masked_under_its_key_with_what_the_rows_show(self):
		found = [SeenIban(REFUND_IBAN, 3, 2, 1, DAY), SeenIban(OTHER_OFFICE_IBAN, 1, 0, 1, None)]
		choices = tax_office_iban_choices(found, key)
		self.assertEqual(
			choices,
			[
				{
					"key": "k-20",
					"masked": "DE86…0020",
					"rows": 3,
					"deposits": 2,
					"withdrawals": 1,
					"latest": DAY.isoformat(),
				},
				{
					"key": "k-21",
					"masked": "DE59…0021",
					"rows": 1,
					"deposits": 0,
					"withdrawals": 1,
					"latest": "",
				},
			],
		)
		self.assertNotIn(REFUND_IBAN, repr(choices))
