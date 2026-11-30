"""Who the counterparty of a bank row is by ERPNext's master data, and the SEPA identifiers of a row read from its
description where the transport has not filled their fields.

The party of a row is the one Customer, Supplier or Employee whose own Bank Account carries exactly the row's IBAN,
or, for a row without an IBAN, exactly its account number. Unknown without an identifier, empty when no party or
several carry it, and never found by name. The SEPA identifiers come from the standard tags as whole tokens; a tag
that is malformed or names two values gives nothing."""

from datetime import date
from unittest import TestCase

from automatisierungsbote.core.registry import FactType
from automatisierungsbote.packs.accounting import reading
from automatisierungsbote.packs.accounting.reading import (
	FACTS,
	counterparty_identifier,
	creditor_id_is_valid,
	facts,
	iban_forms,
	lookup_values,
	party_facts,
	sepa_identifier,
)
from automatisierungsbote.tests.accounting_data import (
	COMPANY,
	CUSTOMER_IBAN,
	EMPLOYEE_IBAN,
	OTHER_COMPANY,
	SUPPLIER_IBAN,
)

PARTY_FACTS = ("counterparty_party", "counterparty_party_type", "counterparty_party_count")
CREDITOR_ID = "DE13ZZZ00000012345"
OTHER_CREDITOR_ID = "DE15ZZZ00000067890"


def transaction(**fields: object) -> dict:
	"""A submitted withdrawal from the giro account to the supplier's IBAN, as the database returns it."""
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
		"bank_party_name": "Example Supplies Ltd",
		"bank_party_iban": "de06 1234 5678 0000 0000 05",
		"bank_party_account_number": None,
	}
	values.update(fields)
	return values


def account(party: str = "Example Supplies Ltd", party_type: str = "Supplier", **fields: object) -> dict:
	"""A Bank Account of a party with the record of its party, as the site reads them."""
	values = {
		"name": f"{party} - Example Bank",
		"party_type": party_type,
		"party": party,
		"iban": SUPPLIER_IBAN,
		"bank_account_no": None,
		"is_company_account": 0,
		"disabled": 0,
		"company": None,
		"party_found": True,
		"party_disabled": 0,
		"party_status": None,
		"party_company": None,
		"party_internal": 0,
		"party_companies": (),
	}
	values.update(fields)
	return values


def employee(**fields: object) -> dict:
	return account(
		"HR-EMP-00001",
		"Employee",
		**{"iban": EMPLOYEE_IBAN, "party_status": "Active", "party_company": COMPANY, **fields},
	)


def found(identifier, *accounts, company: str = COMPANY) -> dict:
	return party_facts(identifier, accounts, company)


SUPPLIER = ("iban", SUPPLIER_IBAN)


class DeclarationTest(TestCase):
	def test_the_new_facts(self):
		declared = {fact.key: fact for fact in FACTS}
		self.assertEqual(declared["counterparty_party"].type, FactType.CODE)
		self.assertEqual(declared["counterparty_party_count"].type, FactType.NUMBER)
		self.assertEqual(
			declared["counterparty_party_type"].choices,
			(("Customer", "Customer"), ("Supplier", "Supplier"), ("Employee", "Employee")),
		)
		for key in ("end_to_end_reference", "mandate_reference", "creditor_id"):
			with self.subTest(key=key):
				source = declared[f"{key}_source"]
				self.assertEqual(source.type, FactType.CODE)
				self.assertEqual(
					source.choices, (("field", "Structured field"), ("description", "Description"))
				)


class IdentifierTest(TestCase):
	def test_the_iban_comes_first_and_is_normalised(self):
		self.assertEqual(
			counterparty_identifier(transaction(bank_party_account_number="0000000005")), SUPPLIER
		)

	def test_without_an_iban_the_account_number(self):
		self.assertEqual(
			counterparty_identifier(transaction(bank_party_iban=" ", bank_party_account_number=" ab 12-c ")),
			("account_number", "AB12-C"),
		)
		self.assertEqual(
			counterparty_identifier(transaction(bank_party_iban=None, bank_party_account_number="X1")),
			("account_number", "X1"),
		)

	def test_an_iban_that_cannot_be_read_is_no_identifier(self):
		"""The row names an account that cannot be read, so its account number does not stand in for it."""
		self.assertIsNone(
			counterparty_identifier(
				transaction(bank_party_iban="DE00 broken", bank_party_account_number="X1")
			)
		)

	def test_a_row_without_either_has_none(self):
		for number in (None, "", "  ", 42):
			with self.subTest(number=number):
				self.assertIsNone(
					counterparty_identifier(
						transaction(bank_party_iban=None, bank_party_account_number=number)
					)
				)


class LookupTest(TestCase):
	"""The site looks a party's Bank Account up by the values of the indexed field that ERPNext's forms store: an
	IBAN as one word or in groups of four, in upper or lower case."""

	def test_the_forms_of_an_iban(self):
		self.assertEqual(
			iban_forms(SUPPLIER_IBAN),
			(
				"DE06123456780000000005",
				"DE06 1234 5678 0000 0000 05",
				"de06123456780000000005",
				"de06 1234 5678 0000 0000 05",
			),
		)
		self.assertEqual(
			iban_forms("DE0612345678"), ("DE0612345678", "DE06 1234 5678", "de0612345678", "de06 1234 5678")
		)

	def test_the_field_and_values_of_an_identifier(self):
		self.assertEqual(lookup_values(SUPPLIER), ("iban", iban_forms(SUPPLIER_IBAN)))
		self.assertEqual(
			lookup_values(("account_number", "AB12-C")), ("bank_account_no", ("AB12-C", "ab12-c"))
		)
		self.assertEqual(lookup_values(("account_number", "12")), ("bank_account_no", ("12",)))


class PartyFactsTest(TestCase):
	def test_without_an_identifier_the_party_is_unknown(self):
		self.assertEqual(found(None, account()), {})

	def test_an_identifier_no_party_carries_is_known_and_empty(self):
		self.assertEqual(
			found(SUPPLIER, account(iban=CUSTOMER_IBAN)),
			{"counterparty_party": None, "counterparty_party_type": None, "counterparty_party_count": 0},
		)
		self.assertEqual(found(SUPPLIER)["counterparty_party_count"], 0)

	def test_exactly_one_party(self):
		self.assertEqual(
			found(
				SUPPLIER,
				account(),
				account(party="Example Customer", party_type="Customer", iban=CUSTOMER_IBAN),
			),
			{
				"counterparty_party": "Example Supplies Ltd",
				"counterparty_party_type": "Supplier",
				"counterparty_party_count": 1,
			},
		)

	def test_one_party_with_the_iban_on_two_of_its_bank_accounts_is_one_party(self):
		facts_found = found(SUPPLIER, account(), account(name="Second", iban="DE06 1234 5678 0000 0000 05"))
		self.assertEqual(facts_found["counterparty_party"], "Example Supplies Ltd")
		self.assertEqual(facts_found["counterparty_party_count"], 1)

	def test_the_same_party_name_of_two_party_types_is_two_parties(self):
		facts_found = found(SUPPLIER, account(), account(party_type="Customer"))
		self.assertEqual(
			facts_found,
			{"counterparty_party": None, "counterparty_party_type": None, "counterparty_party_count": 2},
		)

	def test_a_shared_iban_names_no_party(self):
		facts_found = found(SUPPLIER, account(), account(party="Example Marketplace Seller"))
		self.assertEqual(
			facts_found,
			{
				"counterparty_party": None,
				"counterparty_party_type": "Supplier",
				"counterparty_party_count": 2,
			},
		)

	def test_stored_ibans_are_compared_normalised(self):
		for stored in (
			"de06 1234 5678 0000 0000 05",
			" DE06123456780000000005 ",
			"DE06\t1234567800000000 05",
		):
			with self.subTest(stored=stored):
				self.assertEqual(found(SUPPLIER, account(iban=stored))["counterparty_party_count"], 1)

	def test_an_iban_that_differs_or_cannot_be_read_does_not_match(self):
		for stored in (CUSTOMER_IBAN, "DE07123456780000000005", "", None, 5, "DE06123456780000000005X"):
			with self.subTest(stored=stored):
				self.assertEqual(found(SUPPLIER, account(iban=stored))["counterparty_party_count"], 0)

	def test_never_by_name_or_account_number_for_an_iban(self):
		facts_found = found(SUPPLIER, account(iban=None, bank_account_no=SUPPLIER_IBAN))
		self.assertEqual(facts_found["counterparty_party_count"], 0)

	def test_an_account_number_matches_a_bank_account_without_an_iban(self):
		identifier = ("account_number", "MERCHANT-7")
		facts_found = found(identifier, account(iban=None, bank_account_no=" merchant-7 "))
		self.assertEqual(facts_found["counterparty_party"], "Example Supplies Ltd")
		for fields in (
			{"iban": SUPPLIER_IBAN, "bank_account_no": "MERCHANT-7"},
			{"iban": None, "bank_account_no": "MERCHANT-8"},
			{"iban": None, "bank_account_no": None},
			{"iban": "", "bank_account_no": ""},
		):
			with self.subTest(fields=fields):
				self.assertEqual(found(identifier, account(**fields))["counterparty_party_count"], 0)

	def test_bank_accounts_and_parties_that_do_not_count(self):
		cases = {
			"company account": account(is_company_account=1),
			"disabled bank account": account(disabled=1),
			"bank account of another company": account(company=OTHER_COMPANY),
			"other party type": account(party_type="Shareholder"),
			"no party type": account(party_type=None),
			"no party": account(party=" "),
			"party missing": account(party_found=False),
			"disabled supplier": account(party_disabled=1),
			"disabled customer": account(party_type="Customer", party_disabled=1),
			"internal supplier of another company": account(
				party_internal=1, party_companies=(OTHER_COMPANY,)
			),
			"internal supplier without companies": account(party_internal=1, party_companies=()),
			"employee who has left": employee(iban=SUPPLIER_IBAN, party_status="Left"),
			"inactive employee": employee(iban=SUPPLIER_IBAN, party_status="Inactive"),
			"employee of another company": employee(iban=SUPPLIER_IBAN, party_company=OTHER_COMPANY),
			"employee without company": employee(iban=SUPPLIER_IBAN, party_company=None),
		}
		for case, item in cases.items():
			with self.subTest(case=case):
				self.assertEqual(
					found(SUPPLIER, item),
					{
						"counterparty_party": None,
						"counterparty_party_type": None,
						"counterparty_party_count": 0,
					},
				)

	def test_a_party_that_does_not_count_does_not_make_a_shared_iban_shared(self):
		facts_found = found(SUPPLIER, account(), account(party="Example Old Supplier", party_disabled=1))
		self.assertEqual(facts_found["counterparty_party"], "Example Supplies Ltd")

	def test_parties_of_the_company(self):
		cases = {
			"bank account of the company": account(company=COMPANY),
			"internal supplier of the company": account(
				party_internal=1, party_companies=(OTHER_COMPANY, COMPANY)
			),
			"internal customer of the company": account(
				party_type="Customer", party_internal=1, party_companies=[COMPANY]
			),
		}
		for case, item in cases.items():
			with self.subTest(case=case):
				self.assertEqual(found(SUPPLIER, item)["counterparty_party_count"], 1)
		self.assertEqual(
			found(("iban", EMPLOYEE_IBAN), employee()),
			{
				"counterparty_party": "HR-EMP-00001",
				"counterparty_party_type": "Employee",
				"counterparty_party_count": 1,
			},
		)

	def test_the_company_of_the_row_decides(self):
		self.assertEqual(
			found(("iban", EMPLOYEE_IBAN), employee(), company=OTHER_COMPANY)["counterparty_party_count"], 0
		)
		self.assertEqual(
			found(("iban", EMPLOYEE_IBAN), employee(), company="")["counterparty_party_count"], 0
		)


class PartyInTheFactsTest(TestCase):
	def facts(self, values: dict, party_accounts) -> dict:
		return facts(
			values, service_account=None, own_ibans=set(), stopped_ibans=set(), party_accounts=party_accounts
		)

	def test_the_party_facts_of_a_row(self):
		found_facts = self.facts(transaction(), [account()])
		self.assertEqual(
			{key: found_facts[key] for key in PARTY_FACTS},
			{
				"counterparty_party": "Example Supplies Ltd",
				"counterparty_party_type": "Supplier",
				"counterparty_party_count": 1,
			},
		)

	def test_known_and_empty_when_no_party_carries_the_iban(self):
		found_facts = self.facts(transaction(), [])
		self.assertEqual(
			{key: found_facts[key] for key in PARTY_FACTS},
			{"counterparty_party": None, "counterparty_party_type": None, "counterparty_party_count": 0},
		)

	def test_unknown_without_an_identifier_or_without_the_bank_accounts(self):
		for values, party_accounts in (
			(transaction(bank_party_iban=None), [account()]),
			(transaction(bank_party_iban="DE00 broken"), [account()]),
			(transaction(), None),
		):
			with self.subTest(values=values["bank_party_iban"], accounts=party_accounts):
				self.assertEqual(set(PARTY_FACTS) & set(self.facts(values, party_accounts)), set())

	def test_without_the_keyword_the_party_is_unknown(self):
		found_facts = facts(transaction(), service_account=None, own_ibans=set(), stopped_ibans=set())
		self.assertEqual(set(PARTY_FACTS) & set(found_facts), set())

	def test_the_company_of_the_row_scopes_the_party(self):
		found_facts = self.facts(transaction(company=OTHER_COMPANY), [account(company=COMPANY)])
		self.assertEqual(found_facts["counterparty_party_count"], 0)


class CreditorIdTest(TestCase):
	def test_valid_creditor_ids(self):
		for value in (CREDITOR_ID, OTHER_CREDITOR_ID, "de13zzz00000012345"):
			with self.subTest(value=value):
				self.assertTrue(creditor_id_is_valid(value))

	def test_invalid_creditor_ids(self):
		for value in ("DE14ZZZ00000012345", "DE13ZZZ0000001234", "DE13ZZZ", "D13ZZZ00000012345", "", None, 5):
			with self.subTest(value=value):
				self.assertFalse(creditor_id_is_valid(value))


class SepaIdentifierTest(TestCase):
	def test_the_tags_with_a_plus(self):
		text = f"EREF+E2E-2027-1 MREF+M-0815 CRED+{CREDITOR_ID} SVWZ+Invoice RE-2027-0001"
		self.assertEqual(sepa_identifier("EREF", text), "E2E-2027-1")
		self.assertEqual(sepa_identifier("MREF", text), "M-0815")
		self.assertEqual(sepa_identifier("CRED", text), CREDITOR_ID)

	def test_the_tags_with_a_colon(self):
		text = f"Invoice RE-2027-0001 EREF: E2E-2027-1 MREF: M-0815 CRED: {CREDITOR_ID} IBAN: {SUPPLIER_IBAN}"
		self.assertEqual(sepa_identifier("EREF", text), "E2E-2027-1")
		self.assertEqual(sepa_identifier("MREF", text), "M-0815")
		self.assertEqual(sepa_identifier("CRED", text), CREDITOR_ID)
		self.assertEqual(sepa_identifier("MREF", "MREF:M-0815"), "M-0815")

	def test_at_the_end_of_the_text_and_before_a_tag_on_the_next_line(self):
		self.assertEqual(sepa_identifier("MREF", "SVWZ+Rent\nMREF+M-1"), "M-1")
		self.assertEqual(sepa_identifier("MREF", "MREF+M-1 \n"), "M-1")
		self.assertEqual(sepa_identifier("EREF", "EREF+E-1\nSVWZ+Rent"), "E-1")
		self.assertEqual(sepa_identifier("EREF", "EREF+E-1\r\nKREF+K-1"), "E-1")

	def test_the_same_value_twice(self):
		self.assertEqual(sepa_identifier("MREF", "MREF+M-1 SVWZ+x MREF+M-1"), "M-1")

	def test_malformed_occurrences_give_nothing(self):
		cases = {
			"wrapped onto the next line": "EREF+E2E-2027-0000000\n0001 SVWZ+Rent",
			"free text after the value": "EREF: E2E-1 Rent January",
			"glued to the next tag": "EREF+E-1MREF+M-1",
			"empty value": "EREF+ SVWZ+Rent",
			"empty value at the end": "EREF+",
			"a line break after the colon": "EREF:\nE-1",
			"longer than 35 characters": "EREF+" + "E" * 36,
			"a character SEPA does not allow": "EREF+E_1",
		}
		for case, text in cases.items():
			with self.subTest(case=case):
				self.assertIsNone(sepa_identifier("EREF", text))

	def test_a_creditor_id_with_wrong_check_digits_gives_nothing(self):
		self.assertIsNone(sepa_identifier("CRED", "CRED+DE14ZZZ00000012345"))
		self.assertIsNone(sepa_identifier("CRED", "CRED+DE13ZZZ0000001234\n5 SVWZ+x"))

	def test_a_malformed_occurrence_beside_a_good_one_gives_nothing(self):
		self.assertIsNone(sepa_identifier("MREF", "MREF+M-1 SVWZ+x MREF+M-2 x"))

	def test_two_values_give_nothing(self):
		self.assertIsNone(sepa_identifier("MREF", "MREF+M-1 SVWZ+x MREF+M-2"))
		self.assertIsNone(sepa_identifier("CRED", f"CRED+{CREDITOR_ID} CRED: {OTHER_CREDITOR_ID}"))

	def test_not_provided_is_no_value(self):
		self.assertIsNone(sepa_identifier("EREF", "EREF+NOTPROVIDED SVWZ+Rent"))
		self.assertIsNone(sepa_identifier("EREF", "EREF+notprovided"))
		self.assertIsNone(sepa_identifier("EREF", "EREF+NOTPROVIDED EREF+E-1"))

	def test_what_is_no_tag(self):
		for text in ("XEREF+E-1", "eref+E-1", "Text EREF E-1", "EREF-E-1", "", None, 42):
			with self.subTest(text=text):
				self.assertIsNone(sepa_identifier("EREF", text))


class SepaFactsTest(TestCase):
	def facts(self, **fields: object) -> dict:
		return facts(transaction(**fields), service_account=None, own_ibans=set(), stopped_ibans=set())

	def test_a_filled_field_wins_and_the_text_is_not_read(self):
		found_facts = self.facts(
			bankbote_end_to_end_id="E2E-FIELD",
			bankbote_mandate_reference="M-FIELD",
			bankbote_creditor_id="NOTPROVIDED",
			description=f"EREF+E2E-TEXT MREF+M-TEXT CRED+{CREDITOR_ID}",
		)
		self.assertEqual(
			(
				found_facts["end_to_end_reference"],
				found_facts["mandate_reference"],
				found_facts["creditor_id"],
			),
			("E2E-FIELD", "M-FIELD", "NOTPROVIDED"),
		)
		for key in ("end_to_end_reference", "mandate_reference", "creditor_id"):
			with self.subTest(key=key):
				self.assertEqual(found_facts[f"{key}_source"], "field")

	def test_an_empty_or_missing_field_is_read_from_the_description(self):
		found_facts = self.facts(
			bankbote_end_to_end_id=" ",
			description=f"Rent EREF: E2E-1 MREF: M-1 CRED: {CREDITOR_ID}",
		)
		self.assertEqual(
			(
				found_facts["end_to_end_reference"],
				found_facts["mandate_reference"],
				found_facts["creditor_id"],
			),
			("E2E-1", "M-1", CREDITOR_ID),
		)
		for key in ("end_to_end_reference", "mandate_reference", "creditor_id"):
			with self.subTest(key=key):
				self.assertEqual(found_facts[f"{key}_source"], "description")

	def test_nothing_in_either_stays_unknown(self):
		found_facts = self.facts(description="EREF+E-1 x MREF+M-1 MREF+M-2")
		for key in ("end_to_end_reference", "mandate_reference", "creditor_id"):
			with self.subTest(key=key):
				self.assertNotIn(key, found_facts)
				self.assertNotIn(f"{key}_source", found_facts)

	def test_the_bank_row_keeps_the_fields_only(self):
		row = reading.bank_row(transaction(description="MREF+M-1"), service_account=None)
		self.assertIsNone(row.mandate_reference)
