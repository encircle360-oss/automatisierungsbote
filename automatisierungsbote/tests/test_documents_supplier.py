"""Which supplier a reading of a document belongs to: by the VAT ID, by the account number, by the name; the reason
for the match; no supplier where the evidence is ambiguous or contradicts itself. Every name is invented."""

from unittest import TestCase

from automatisierungsbote.packs.documents.supplier import (
	MatchReason,
	SupplierReading,
	SupplierRecord,
	match_supplier,
	normalise_account_number,
	normalise_name,
	normalise_vat_id,
)

SUPPLIES = SupplierRecord(
	"SUP-0001", "Example Supplies GmbH", "DE123456789", ("DE17123456780000000001", "ACCT-77")
)
PAPER = SupplierRecord("SUP-0002", "Beispiel Büro Bedarf AG", "DE987654321", ("DE87123456780000000002",))
ANNEX = SupplierRecord("SUP-0003", "Example Supplies Annex GmbH", "DE123456789", ())
NO_DATA = SupplierRecord("SUP-0004", "Sample Services Ltd", None, ())
RETIRED = SupplierRecord("SUP-0005", "Old Example Ltd", "DE555555555", ("DE41123456780000000009",), True)
ALL = (SUPPLIES, PAPER, ANNEX, NO_DATA, RETIRED)


class NormaliseTest(TestCase):
	def test_a_vat_id_loses_blanks_and_punctuation_and_is_upper_case(self):
		self.assertEqual(normalise_vat_id(" de 123.456-789 "), "DE123456789")

	def test_what_is_no_vat_id_is_none(self):
		for value in (None, 12, "", "  ", "12345678", "D", "DE1", "DE" + "1" * 20, "DE12 !4"):
			with self.subTest(value=value):
				self.assertIsNone(normalise_vat_id(value))

	def test_an_account_number_loses_blanks_and_is_upper_case(self):
		self.assertEqual(normalise_account_number("de17 1234 5678 0000 0000 01"), "DE17123456780000000001")
		self.assertEqual(normalise_account_number(" acct-77 "), "ACCT-77")

	def test_what_is_no_account_number_is_none(self):
		for value in (None, 4711, "", "   "):
			with self.subTest(value=value):
				self.assertIsNone(normalise_account_number(value))

	def test_a_name_loses_case_punctuation_legal_forms_and_umlauts(self):
		self.assertEqual(normalise_name("Beispiel Büro-Bedarf AG"), ("beispiel", "buero", "bedarf"))
		self.assertEqual(
			normalise_name("BEISPIEL BUERO BEDARF Aktiengesellschaft"), ("beispiel", "buero", "bedarf")
		)
		self.assertEqual(normalise_name("Example Supplies GmbH & Co. KG"), ("example", "supplies"))
		self.assertEqual(normalise_name("Café Straße"), ("cafe", "strasse"))

	def test_a_name_of_a_legal_form_only_has_no_words(self):
		for value in (None, 3, "", "GmbH", "& Co."):
			with self.subTest(value=value):
				self.assertEqual(normalise_name(value), ())


class IdentifierTest(TestCase):
	def test_the_vat_id_finds_the_supplier(self):
		found = match_supplier(SupplierReading(vat_ids=("DE 987 654 321",)), ALL)
		self.assertEqual((found.supplier, found.reason), ("SUP-0002", MatchReason.VAT_ID))
		self.assertEqual((found.candidates, found.evidence), (("SUP-0002",), (MatchReason.VAT_ID,)))

	def test_the_account_number_finds_the_supplier(self):
		found = match_supplier(SupplierReading(account_numbers=("DE87 1234 5678 0000 0000 02",)), ALL)
		self.assertEqual((found.supplier, found.reason), ("SUP-0002", MatchReason.ACCOUNT_NUMBER))

	def test_a_number_that_is_no_iban_finds_the_supplier_too(self):
		found = match_supplier(SupplierReading(account_numbers=("acct-77",)), ALL)
		self.assertEqual(found.supplier, "SUP-0001")

	def test_the_name_finds_the_supplier(self):
		found = match_supplier(SupplierReading(name="BEISPIEL Büro Bedarf"), ALL)
		self.assertEqual((found.supplier, found.reason), ("SUP-0002", MatchReason.NAME))

	def test_the_docname_of_the_supplier_is_a_name_too(self):
		supplier = SupplierRecord("Example Docname Ltd", "Another Title Ltd", None, ())
		found = match_supplier(SupplierReading(name="example docname"), (supplier,))
		self.assertEqual(found.supplier, "Example Docname Ltd")

	def test_the_reason_is_the_strongest_evidence_and_all_agreeing_evidence_is_listed(self):
		reading = SupplierReading(
			name="Beispiel Büro Bedarf AG",
			vat_ids=("DE987654321",),
			account_numbers=("DE87123456780000000002",),
		)
		found = match_supplier(reading, ALL)
		self.assertEqual((found.supplier, found.reason), ("SUP-0002", MatchReason.VAT_ID))
		self.assertEqual(found.evidence, (MatchReason.VAT_ID, MatchReason.ACCOUNT_NUMBER, MatchReason.NAME))

	def test_a_name_that_does_not_match_does_not_stop_a_clear_identifier(self):
		found = match_supplier(SupplierReading(name="Not Printed Here", vat_ids=("DE987654321",)), ALL)
		self.assertEqual((found.supplier, found.evidence), ("SUP-0002", (MatchReason.VAT_ID,)))
		self.assertIsNone(match_supplier(SupplierReading(name="Not Printed Here"), ALL).supplier)

	def test_the_account_confirms_the_vat_id(self):
		reading = SupplierReading(vat_ids=("DE987654321",), account_numbers=("DE87123456780000000002",))
		found = match_supplier(reading, ALL)
		self.assertEqual(found.evidence, (MatchReason.VAT_ID, MatchReason.ACCOUNT_NUMBER))

	def test_several_printed_identifiers_are_looked_up_each(self):
		found = match_supplier(SupplierReading(vat_ids=("FR12345678901", "DE987654321")), ALL)
		self.assertEqual(found.supplier, "SUP-0002")

	def test_a_disabled_supplier_is_never_found(self):
		for reading in (
			SupplierReading(vat_ids=("DE555555555",)),
			SupplierReading(account_numbers=("DE41123456780000000009",)),
			SupplierReading(name="Old Example"),
		):
			with self.subTest(reading=reading):
				found = match_supplier(reading, ALL)
				self.assertEqual(
					(found.supplier, found.reason, found.candidates), (None, MatchReason.NOT_FOUND, ())
				)


class NoSupplierTest(TestCase):
	def test_a_reading_without_evidence_has_no_supplier(self):
		for reading in (
			SupplierReading(),
			SupplierReading(name="Nobody Known Ltd", vat_ids=("DE111111111",)),
		):
			with self.subTest(reading=reading):
				found = match_supplier(reading, ALL)
				self.assertEqual(
					(found.supplier, found.reason, found.candidates, found.evidence),
					(None, MatchReason.NOT_FOUND, (), ()),
				)

	def test_a_vat_id_of_two_suppliers_is_ambiguous_and_names_both(self):
		found = match_supplier(SupplierReading(vat_ids=("DE123456789",)), ALL)
		self.assertEqual((found.supplier, found.reason), (None, MatchReason.AMBIGUOUS))
		self.assertEqual(found.candidates, ("SUP-0001", "SUP-0003"))

	def test_the_name_decides_between_suppliers_of_one_vat_id(self):
		found = match_supplier(SupplierReading(name="Example Supplies Annex", vat_ids=("DE123456789",)), ALL)
		self.assertEqual((found.supplier, found.reason), ("SUP-0003", MatchReason.VAT_ID))
		self.assertEqual(found.evidence, (MatchReason.VAT_ID, MatchReason.NAME))

	def test_a_name_that_names_none_of_them_leaves_the_vat_id_ambiguous(self):
		found = match_supplier(SupplierReading(name="Other Name", vat_ids=("DE123456789",)), ALL)
		self.assertEqual(
			(found.supplier, found.reason, found.candidates),
			(None, MatchReason.AMBIGUOUS, ("SUP-0001", "SUP-0003")),
		)

	def test_a_name_of_a_further_supplier_does_not_decide_between_suppliers_of_one_vat_id(self):
		found = match_supplier(SupplierReading(name="Sample Services", vat_ids=("DE123456789",)), ALL)
		self.assertEqual(
			(found.supplier, found.reason, found.candidates),
			(None, MatchReason.AMBIGUOUS, ("SUP-0001", "SUP-0003")),
		)

	def test_a_name_of_two_suppliers_is_ambiguous(self):
		twins = (SupplierRecord("A", "Twin Ltd", None, ()), SupplierRecord("B", "Twin GmbH", None, ()))
		found = match_supplier(SupplierReading(name="Twin"), twins)
		self.assertEqual(
			(found.supplier, found.reason, found.candidates), (None, MatchReason.AMBIGUOUS, ("A", "B"))
		)

	def test_a_vat_id_and_an_account_of_different_suppliers_contradict(self):
		reading = SupplierReading(vat_ids=("DE987654321",), account_numbers=("DE17123456780000000001",))
		found = match_supplier(reading, ALL)
		self.assertEqual((found.supplier, found.reason), (None, MatchReason.CONFLICT))
		self.assertEqual(found.candidates, ("SUP-0001", "SUP-0002"))

	def test_a_name_of_another_supplier_contradicts_a_clear_identifier(self):
		found = match_supplier(SupplierReading(name="Sample Services", vat_ids=("DE987654321",)), ALL)
		self.assertEqual((found.supplier, found.reason), (None, MatchReason.CONFLICT))
		self.assertEqual(found.candidates, ("SUP-0002", "SUP-0004"))

	def test_the_candidates_are_sorted_and_without_repeats(self):
		reading = SupplierReading(vat_ids=("DE123456789", "DE 123 456 789"), account_numbers=("ACCT-77",))
		found = match_supplier(reading, ALL)
		self.assertEqual(found.supplier, "SUP-0001")
		suppliers = (
			SupplierRecord("B", "Beta", "DE123456789", ("X1",)),
			SupplierRecord("A", "Alpha", "DE123456789", ("X1",)),
		)
		ambiguous = match_supplier(SupplierReading(account_numbers=("X1", "x1")), suppliers)
		self.assertEqual(ambiguous.candidates, ("A", "B"))
