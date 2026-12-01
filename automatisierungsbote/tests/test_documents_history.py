"""The history of a supplier per line, strictly before a date: the majority account with its two thresholds, the
latest earlier tax case, whether the supplier's documents are split over several accounts, and the proposals for the
master data a document prints and the supplier lacks. Every name is invented."""

from datetime import date
from decimal import Decimal
from fractions import Fraction
from unittest import TestCase

from automatisierungsbote.packs.documents.history import (
	ACCOUNT_NUMBER_FIELD,
	IBAN_FIELD,
	MAJORITY_SHARE,
	MIN_EARLIER_LINES,
	NO_TAX,
	VAT_ID_FIELD,
	HistoryLine,
	Majority,
	MasterDataProposal,
	earlier_lines,
	latest_tax_case,
	majority_account,
	master_data_proposals,
	split_over_accounts,
	summarise,
)
from automatisierungsbote.packs.documents.supplier import SupplierReading, SupplierRecord

OFFICE, POST, TRAVEL = "6815 - Office supplies - EXT", "6800 - Postage - EXT", "6670 - Travel - EXT"
INLAND, EU = "Example Input Tax 19 - EXT", "Example Input Tax EU - EXT"
BEFORE = date(2027, 3, 1)


def line(day: int, account: str = OFFICE, tax_case: str = INLAND, document: str | None = None, **fields):
	return HistoryLine(
		document or f"PINV-{day:02d}",
		date(2027, 2, day),
		account,
		tax_case,
		fields.pop("text", "Paper"),
		**fields,
	)


class EarlierLinesTest(TestCase):
	def test_only_lines_strictly_before_the_date_are_earlier(self):
		lines = [
			line(27),
			HistoryLine("PINV-ON", BEFORE, OFFICE, INLAND),
			HistoryLine("PINV-AFTER", date(2027, 3, 2), OFFICE, INLAND),
		]
		self.assertEqual([found.document for found in earlier_lines(lines, BEFORE)], ["PINV-27"])

	def test_the_lines_are_in_order_of_date_then_document_and_keep_their_order_in_a_document(self):
		lines = [
			line(10, document="B", text="second b"),
			line(9, document="Z"),
			line(10, document="A", text="first a"),
			line(10, document="B", text="third b"),
		]
		found = earlier_lines(lines, BEFORE)
		self.assertEqual([item.document for item in found], ["Z", "A", "B", "B"])
		self.assertEqual([item.text for item in found][2:], ["second b", "third b"])

	def test_a_line_may_carry_a_net_amount(self):
		self.assertEqual(line(1, net=Decimal("12.30")).net, Decimal("12.30"))
		self.assertIsNone(line(1).net)


class MajorityTest(TestCase):
	def test_the_defaults_are_two_thirds_and_two_lines(self):
		self.assertEqual((MAJORITY_SHARE, MIN_EARLIER_LINES), (Fraction(2, 3), 2))

	def test_an_account_of_two_thirds_of_the_earlier_lines_is_the_majority(self):
		lines = [line(1), line(2), line(3, POST)]
		self.assertEqual(majority_account(lines, BEFORE), Majority(OFFICE, 2, 3))

	def test_less_than_two_thirds_is_no_majority(self):
		lines = [line(1), line(2, POST), line(3, TRAVEL)]
		self.assertIsNone(majority_account(lines, BEFORE))
		self.assertIsNone(majority_account([line(1), line(2), line(3, POST), line(4, POST)], BEFORE))

	def test_fewer_lines_than_the_minimum_are_no_history(self):
		self.assertIsNone(majority_account([line(1)], BEFORE))
		self.assertIsNone(majority_account([], BEFORE))
		self.assertEqual(majority_account([line(1)], BEFORE, min_lines=1), Majority(OFFICE, 1, 1))

	def test_the_thresholds_are_parameters(self):
		lines = [line(1), line(2, POST)]
		self.assertIsNone(majority_account(lines, BEFORE))
		self.assertEqual(majority_account(lines, BEFORE, share=Fraction(1, 2) + Fraction(1, 100)), None)
		lines = [line(1), line(2), line(3, POST)]
		self.assertIsNone(majority_account(lines, BEFORE, share=Fraction(3, 4)))
		self.assertIsNone(majority_account(lines, BEFORE, min_lines=4))
		self.assertEqual(
			majority_account(lines, BEFORE, share=Fraction(3, 5), min_lines=3), Majority(OFFICE, 2, 3)
		)

	def test_only_earlier_lines_count(self):
		lines = [line(1), line(2), HistoryLine("PINV-LATER", date(2027, 3, 5), POST, INLAND)] * 3
		self.assertEqual(majority_account(lines, BEFORE), Majority(OFFICE, 6, 6))

	def test_a_share_of_one_half_or_less_or_above_one_is_refused(self):
		for share in (Fraction(1, 2), Fraction(0), Fraction(-1), Fraction(11, 10)):
			with self.subTest(share=share), self.assertRaises(ValueError):
				majority_account([line(1), line(2)], BEFORE, share=share)

	def test_a_minimum_below_one_is_refused(self):
		with self.assertRaises(ValueError):
			majority_account([line(1)], BEFORE, min_lines=0)


class TaxCaseTest(TestCase):
	def test_the_latest_earlier_line_decides(self):
		lines = [line(1, tax_case=EU), line(5, tax_case=INLAND), line(3, tax_case=EU)]
		self.assertEqual(latest_tax_case(lines, BEFORE), INLAND)

	def test_without_a_tax_template_the_case_is_no_tax(self):
		self.assertEqual(
			latest_tax_case([line(1, tax_case=INLAND), line(2, tax_case=NO_TAX)], BEFORE), NO_TAX
		)

	def test_no_earlier_line_has_no_tax_case(self):
		self.assertIsNone(latest_tax_case([], BEFORE))
		self.assertIsNone(
			latest_tax_case([HistoryLine("PINV-LATER", date(2027, 3, 5), OFFICE, INLAND)], BEFORE)
		)

	def test_documents_of_the_latest_day_that_differ_have_no_tax_case(self):
		lines = [
			line(1, tax_case=EU),
			line(5, tax_case=INLAND, document="A"),
			line(5, tax_case=EU, document="B"),
		]
		self.assertIsNone(latest_tax_case(lines, BEFORE))

	def test_documents_of_the_latest_day_that_agree_have_that_case(self):
		lines = [line(1, tax_case=EU), line(5, document="A"), line(5, document="B")]
		self.assertEqual(latest_tax_case(lines, BEFORE), INLAND)


class SplitTest(TestCase):
	def test_a_document_with_lines_on_several_accounts_makes_the_supplier_split(self):
		lines = [line(1), line(2, document="P2"), line(2, POST, document="P2")]
		self.assertTrue(split_over_accounts(lines, BEFORE))

	def test_one_account_per_document_is_not_split_even_if_the_documents_differ(self):
		self.assertFalse(split_over_accounts([line(1), line(2, POST), line(3, document="P1")], BEFORE))
		self.assertFalse(split_over_accounts([], BEFORE))

	def test_a_split_document_that_is_not_earlier_does_not_count(self):
		lines = [
			line(1),
			HistoryLine("L", date(2027, 3, 5), OFFICE, INLAND),
			HistoryLine("L", date(2027, 3, 5), POST, INLAND),
		]
		self.assertFalse(split_over_accounts(lines, BEFORE))


class SummaryTest(TestCase):
	def test_the_summary_holds_the_facts_of_the_history(self):
		lines = [line(1), line(2), line(3, POST, EU), line(9, document="P9"), line(9, POST, EU, "P9")]
		found = summarise(lines, BEFORE)
		self.assertEqual(found.earlier_lines, 5)
		self.assertEqual(found.accounts, ((OFFICE, 3), (POST, 2)))
		self.assertIsNone(found.majority)
		self.assertTrue(found.split_over_accounts)
		self.assertIsNone(found.latest_tax_case)

	def test_the_summary_of_a_clear_history(self):
		found = summarise([line(1), line(2), line(3)], BEFORE)
		self.assertEqual(found.majority, Majority(OFFICE, 3, 3))
		self.assertEqual((found.latest_tax_case, found.split_over_accounts), (INLAND, False))
		self.assertTrue(found.is_majority(OFFICE))
		self.assertFalse(found.is_majority(POST))

	def test_the_summary_without_history_is_empty(self):
		found = summarise([], BEFORE)
		self.assertEqual(
			(found.earlier_lines, found.accounts, found.majority, found.latest_tax_case), (0, (), None, None)
		)
		self.assertFalse(found.is_majority(OFFICE))

	def test_accounts_with_the_same_count_are_sorted_by_name(self):
		found = summarise([line(1, TRAVEL), line(2, POST)], BEFORE)
		self.assertEqual(found.accounts, ((POST, 1), (TRAVEL, 1)))

	def test_the_summary_takes_the_thresholds(self):
		lines = [line(1), line(2), line(3, POST)]
		self.assertIsNotNone(summarise(lines, BEFORE).majority)
		self.assertIsNone(summarise(lines, BEFORE, share=Fraction(4, 5)).majority)
		self.assertIsNone(summarise(lines, BEFORE, min_lines=5).majority)


SUPPLIER = SupplierRecord("SUP-1", "Example Supplies GmbH", None, ("DE17123456780000000001",))
OTHER = SupplierRecord("SUP-2", "Beispiel AG", "DE987654321", ("DE87123456780000000002", "ACCT-5"))


class ProposalTest(TestCase):
	def test_a_vat_id_printed_and_missing_is_proposed(self):
		found = master_data_proposals(SUPPLIER, SupplierReading(vat_ids=("de 123 456 789",)))
		self.assertEqual(found, (MasterDataProposal("SUP-1", VAT_ID_FIELD, "DE123456789"),))

	def test_a_vat_id_the_supplier_has_is_not_proposed_again_and_a_different_one_is_not_replaced(self):
		with_id = SupplierRecord("SUP-3", "Third Ltd", "DE111111111", ())
		self.assertEqual(master_data_proposals(with_id, SupplierReading(vat_ids=("DE111111111",))), ())
		self.assertEqual(master_data_proposals(with_id, SupplierReading(vat_ids=("DE222222222",))), ())

	def test_two_different_printed_vat_ids_are_no_proposal(self):
		self.assertEqual(
			master_data_proposals(SUPPLIER, SupplierReading(vat_ids=("DE123456789", "DE222222222"))), ()
		)

	def test_the_same_vat_id_printed_twice_is_one_proposal(self):
		found = master_data_proposals(SUPPLIER, SupplierReading(vat_ids=("DE123456789", "DE 123 456 789")))
		self.assertEqual(len(found), 1)

	def test_a_vat_id_of_another_supplier_is_no_proposal(self):
		self.assertEqual(
			master_data_proposals(SUPPLIER, SupplierReading(vat_ids=("DE987654321",)), (SUPPLIER, OTHER)), ()
		)

	def test_something_that_is_no_vat_id_is_no_proposal(self):
		self.assertEqual(master_data_proposals(SUPPLIER, SupplierReading(vat_ids=("12345",))), ())

	def test_an_iban_printed_and_missing_is_proposed_as_an_iban(self):
		found = master_data_proposals(
			SUPPLIER, SupplierReading(account_numbers=("DE41 1234 5678 0000 0000 09",))
		)
		self.assertEqual(found, (MasterDataProposal("SUP-1", IBAN_FIELD, "DE41123456780000000009"),))

	def test_a_number_that_is_no_iban_is_proposed_as_an_account_number(self):
		found = master_data_proposals(SUPPLIER, SupplierReading(account_numbers=("acct 9",)))
		self.assertEqual(found, (MasterDataProposal("SUP-1", ACCOUNT_NUMBER_FIELD, "ACCT9"),))

	def test_an_iban_with_wrong_check_digits_is_proposed_as_a_plain_number_never_as_an_iban(self):
		found = master_data_proposals(SUPPLIER, SupplierReading(account_numbers=("DE00123456780000000001",)))
		self.assertEqual(found[0].field, ACCOUNT_NUMBER_FIELD)

	def test_an_account_the_supplier_has_or_another_supplier_has_is_not_proposed(self):
		reading = SupplierReading(account_numbers=("DE17123456780000000001", "acct-5"))
		self.assertEqual(master_data_proposals(SUPPLIER, reading, (SUPPLIER, OTHER)), ())

	def test_several_accounts_are_proposed_each_once_in_order_of_printing(self):
		reading = SupplierReading(
			account_numbers=("DE41123456780000000009", "ACCT9", "de41123456780000000009")
		)
		found = master_data_proposals(SUPPLIER, reading)
		self.assertEqual([item.value for item in found], ["DE41123456780000000009", "ACCT9"])

	def test_a_reading_with_nothing_printed_proposes_nothing(self):
		self.assertEqual(master_data_proposals(SUPPLIER, SupplierReading(name="Example Supplies")), ())
