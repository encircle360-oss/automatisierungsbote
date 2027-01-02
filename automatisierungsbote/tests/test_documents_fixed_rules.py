"""The fixed rules of the documents pack on invented readings: who the addressee is, the seat of the issuer and what
follows from it for reverse charge, domestic VAT that a foreign issuer prints, insurance tax, the devices of the
ministry list and the asset limit, before the model is asked and after it has answered."""

from dataclasses import replace
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.documents import fixed_rules as rules
from automatisierungsbote.packs.documents.fixed_rules import (
	DEFAULTS,
	Code,
	Decision,
	Effect,
	Region,
	Treatment,
	Unreadable,
	asset_treatment,
	check_answer,
	fixed_rules,
	is_hardware,
)
from automatisierungsbote.tests.documents_data import (
	DOMESTIC_TAX_NUMBER,
	DOMESTIC_VAT_ID,
	FRENCH_VAT_ID,
	IRISH_VAT_ID,
	OSS_NUMBER,
	line,
	reading,
	without_vat,
)


def codes(decisions):
	return [decision.code for decision in decisions]


def till_receipt(addressee="not_printed"):
	"""A till receipt of a domestic seller over 23.80 EUR that names no buyer."""
	value = reading(addressee=addressee, net="20.00", tax="3.80")
	value["document"]["type"] = "receipt"
	value["buyer"] = {"name": "", "vat_id": ""}
	value["addressee"] = {"kind": addressee, "name_as_printed": ""}
	value["totals"]["total_gross"] = "23.80"
	return value


class ReadingTest(TestCase):
	def test_a_section_or_a_list_that_is_not_an_object_or_a_list_is_empty(self):
		self.assertEqual(rules.section({"seller": "x"}, "seller"), {})
		self.assertEqual(rules.section({"seller": {"name": "a"}}, "seller"), {"name": "a"})
		self.assertEqual(rules.rows({"lines": "x"}, "lines"), [])
		self.assertEqual(rules.rows({"lines": [1, {"a": 1}]}, "lines"), [{"a": 1}])

	def test_a_text_is_stripped_and_nothing_is_empty(self):
		self.assertEqual(rules.text({"a": "  x "}, "a"), "x")
		self.assertEqual(rules.text({"a": None}, "a"), "")
		self.assertEqual(rules.text({}, "a"), "")
		self.assertEqual(rules.text({"a": 5}, "a"), "5")

	def test_a_decimal_is_read_or_unreadable(self):
		self.assertIsNone(rules.decimal(None))
		self.assertIsNone(rules.decimal("  "))
		self.assertEqual(rules.decimal(" 19.50 "), Decimal("19.50"))
		for bad in ("19,50", "abc", "NaN", "Infinity"):
			with self.subTest(bad=bad), self.assertRaises(Unreadable):
				rules.decimal(bad)


class SeatTest(TestCase):
	def test_the_prefix_of_a_vat_id_names_its_country(self):
		self.assertEqual(rules.vat_id_country("IE 1234567AB"), "IE")
		self.assertEqual(rules.vat_id_country("el123456789"), "GR")
		self.assertEqual(rules.vat_id_country("123456789"), "")
		self.assertEqual(rules.vat_id_country(""), "")

	def test_a_non_union_oss_number_names_no_country(self):
		self.assertEqual(rules.vat_id_country(OSS_NUMBER), "")

	def test_the_printed_country_is_a_code_of_two_letters(self):
		for printed, expected in (("ie", "IE"), ("EL", "GR"), ("Ireland", ""), ("", ""), ("1A", "")):
			with self.subTest(printed=printed):
				self.assertEqual(rules.printed_country({"country": printed}), expected)
		self.assertEqual(rules.printed_country({}), "")

	def test_the_region_is_seen_from_the_country_of_the_company(self):
		self.assertIs(rules.region_of("DE"), Region.HOME)
		self.assertIs(rules.region_of("IE"), Region.EU)
		self.assertIs(rules.region_of("US"), Region.THIRD)
		austrian = replace(DEFAULTS, home_country="AT")
		self.assertIs(rules.region_of("AT", austrian), Region.HOME)
		self.assertIs(rules.region_of("DE", austrian), Region.EU)

	def test_the_printed_address_decides_before_the_vat_id(self):
		seat = rules.seat_of(reading(country="FR", vat_id=IRISH_VAT_ID))
		self.assertEqual((seat.country, seat.printed, seat.vat_id, seat.conflict), ("FR", "FR", "IE", False))

	def test_the_vat_id_decides_where_no_country_is_printed(self):
		seat = rules.seat_of(reading(country="", vat_id=IRISH_VAT_ID))
		self.assertEqual((seat.country, seat.conflict), ("IE", False))
		self.assertEqual(rules.seat_of(reading(country="", vat_id="")).country, "")

	def test_an_address_and_a_vat_id_of_different_regions_are_in_conflict(self):
		for country, vat_id in (("US", IRISH_VAT_ID), ("IE", DOMESTIC_VAT_ID), ("DE", "GB123456789")):
			with self.subTest(country=country, vat_id=vat_id):
				self.assertTrue(rules.seat_of(reading(country=country, vat_id=vat_id)).conflict)

	def test_a_domestic_vat_id_or_tax_number_is_named_on_the_invoice(self):
		self.assertTrue(rules.domestic_tax_id(reading(country="US", vat_id=DOMESTIC_VAT_ID)))
		self.assertTrue(rules.domestic_tax_id(reading(vat_id="", tax_number=DOMESTIC_TAX_NUMBER)))
		self.assertTrue(rules.domestic_tax_id(reading(vat_id="de 123 456 789")))
		self.assertTrue(rules.domestic_tax_id(reading(vat_id="", tax_number="12 / 345 / 67890")))
		self.assertFalse(rules.domestic_tax_id(reading(vat_id=IRISH_VAT_ID, tax_number="1234567T")))
		self.assertFalse(rules.domestic_tax_id(reading(vat_id="", tax_number="")))


class VatTest(TestCase):
	def test_a_row_that_charges_tax_charges_it(self):
		self.assertTrue(rules.vat_charged(reading()))

	def test_a_row_without_a_rate_or_an_amount_charges_none(self):
		self.assertFalse(rules.vat_charged(without_vat(reading())))
		for rate, tax in (("19", "0.00"), ("", "19.00"), ("19", ""), ("0", "19.00")):
			with self.subTest(rate=rate, tax=tax):
				self.assertFalse(rules.vat_charged(reading(rate=rate, tax=tax)))
		self.assertFalse(rules.vat_charged({}))

	def test_a_rate_that_is_no_number_is_unreadable(self):
		with self.assertRaises(Unreadable):
			rules.vat_charged(reading(rate="19 %"))

	def test_insurance_tax_is_named_in_the_notes_the_exemption_or_a_line(self):
		self.assertTrue(
			rules.prints_insurance_tax(reading(notes=["Der Preis beinhaltet 19 % Versicherungssteuer"]))
		)
		self.assertTrue(rules.prints_insurance_tax(reading(exemption="Versicherungsteuer 19 %")))
		self.assertTrue(
			rules.prints_insurance_tax(reading(lines=[line("Policy", description="incl. insurance tax")]))
		)
		self.assertTrue(rules.prints_insurance_tax(reading(lines=[line("Insurance premium tax 19 %")])))
		self.assertFalse(rules.prints_insurance_tax(reading(notes=["Thank you for your order"])))
		self.assertFalse(rules.prints_insurance_tax({}))


class HardwareTest(TestCase):
	def hardware(self, name, description=""):
		return is_hardware(line(name, description=description))

	def test_a_device_of_the_list_is_hardware_by_the_name_of_the_line(self):
		for name in (
			"Notebook 15 Zoll",
			"ThinkPad X1",
			"Desktop PC Tower",
			"Mini-PC",
			'Monitor 27"',
			"Mechanische Tastatur",
			"Laser printer",
			"Docking Station",
			"NAS 4 Bay",
		):
			with self.subTest(name=name):
				self.assertTrue(self.hardware(name))

	def test_a_line_that_names_no_device_is_none(self):
		for name in ("Consulting", "Beratung 3 h", "Monitoring service", "Desktop publishing"):
			with self.subTest(name=name):
				self.assertFalse(self.hardware(name))

	def test_an_accessory_or_a_consumable_is_none(self):
		for name in (
			"USB-Kabel für Notebook",
			"Notebook-Tasche",
			"Laptop sleeve",
			"Monitor-Halter",
			"Netzteil für Laptop",
			"Regalboden Server rack",
			"Toner für Drucker",
			"Filament Printer PLA",
			"Server SSD 1 TB",
			"Software licence for server",
		):
			with self.subTest(name=name):
				self.assertFalse(self.hardware(name))

	def test_a_rented_server_is_none_by_its_name_or_its_description(self):
		self.assertFalse(self.hardware("Dedicated Server"))
		self.assertFalse(self.hardware("Server XL", description="Monatsmiete 12/2026"))
		self.assertFalse(self.hardware("Server XL (12/2026)"))
		self.assertTrue(self.hardware("Server XL", description="Rack 2 HE"))

	def test_only_the_name_counts_as_a_device(self):
		self.assertFalse(is_hardware(line("Consulting", description="on a notebook")))

	def test_the_terms_are_parameters(self):
		custom = replace(DEFAULTS, device_terms=("beamer",))
		self.assertTrue(is_hardware(line("Beamer 4K"), custom))
		self.assertFalse(is_hardware(line("Notebook"), custom))


class AssetTest(TestCase):
	def treatment(self, durable, **values):
		return asset_treatment(line("Chair", **values), durable, False)

	def test_the_price_of_one_piece_is_the_unit_price_or_the_net_divided_by_the_quantity(self):
		self.assertEqual(rules.net_per_piece(line("a", net="300.00", quantity="2", unit_price="100.00")), 100)
		self.assertEqual(rules.net_per_piece(line("a", net="300.00", quantity="2", unit_price="")), 150)
		self.assertEqual(rules.net_per_piece(line("a", net="-90.00", quantity="3", unit_price="")), 30)

	def test_the_price_of_one_piece_is_unknown_where_it_is_not_read(self):
		self.assertIsNone(rules.net_per_piece(line("a", net="", unit_price="")))
		self.assertIsNone(rules.net_per_piece(line("a", net="90.00", quantity="", unit_price="")))
		self.assertIsNone(rules.net_per_piece(line("a", net="90.00", quantity="0", unit_price="")))
		self.assertIsNone(rules.net_per_piece(line("a", net="90.00", unit_price="x")))
		self.assertIsNone(rules.net_per_piece(line("a", net="x", unit_price="")))

	def test_a_device_is_a_fixed_asset_of_one_year_whatever_the_answer_or_the_price(self):
		for durable in ("yes", "no", ""):
			with self.subTest(durable=durable):
				self.assertIs(
					asset_treatment(line("Mouse", net="9.00"), durable, True), Treatment.FIXED_ASSET_1Y
				)

	def test_a_durable_good_is_an_asset_above_800_net_and_an_expense_up_to_it(self):
		self.assertIs(self.treatment("yes", net="800.01"), Treatment.ASSET)
		self.assertIs(self.treatment("yes", net="800.00"), Treatment.EXPENSE)
		self.assertIs(
			self.treatment("yes", net="1200.00", quantity="2", unit_price="600.00"), Treatment.EXPENSE
		)
		self.assertIs(self.treatment("yes", net="2000.00", quantity="2", unit_price=""), Treatment.ASSET)

	def test_the_limit_is_a_parameter(self):
		custom = replace(DEFAULTS, low_value_limit=Decimal("250"))
		self.assertIs(asset_treatment(line("Chair", net="300.00"), "yes", False, custom), Treatment.ASSET)

	def test_a_good_that_is_not_durable_is_an_expense(self):
		self.assertIs(self.treatment("no", net="5000.00"), Treatment.EXPENSE)

	def test_without_an_answer_the_line_is_undecided_and_without_a_price_unknown(self):
		self.assertIs(self.treatment(""), Treatment.UNDECIDED)
		self.assertIs(self.treatment("maybe"), Treatment.UNDECIDED)
		self.assertIs(self.treatment("yes", net="", unit_price=""), Treatment.VALUE_UNKNOWN)


class BeforeTheModelTest(TestCase):
	def test_an_addressee_the_master_data_do_not_know_as_the_company_is_held_for_a_person(self):
		for master in ("person", "other_group_entity", "neither", "not_printed"):
			with self.subTest(master=master):
				result = fixed_rules(reading(), master)
				self.assertTrue(result.held)
				self.assertEqual(result.codes, (Code.ADDRESSEE_NOT_COMPANY,))
				self.assertEqual(result.decisions[0].effect, Effect.HOLD)
				self.assertEqual(result.decisions[0].detail, {"master": master, "reading": "company"})
				self.assertEqual(result.tax_choices, ())

	def test_an_addressee_the_reading_does_not_take_for_the_company_is_held_too(self):
		result = fixed_rules(reading(addressee="person"), "company")
		self.assertEqual(result.codes, (Code.ADDRESSEE_NOT_COMPANY,))
		self.assertEqual(result.decisions[0].detail["reading"], "person")

	def test_an_addressee_the_reading_does_not_name_is_the_master_datas_to_judge(self):
		result = fixed_rules(reading(addressee=""), "company")
		self.assertFalse(result.held)
		self.assertEqual(fixed_rules(reading(addressee=""), "person").decisions[0].detail["reading"], "none")

	def test_a_receipt_of_a_small_amount_that_names_no_recipient_is_not_held_for_the_addressee(self):
		for kind in ("not_printed", ""):
			with self.subTest(kind=kind):
				result = fixed_rules(till_receipt(addressee=kind), "not_printed")
				self.assertFalse(result.held)
				self.assertEqual(result.codes, (Code.DOMESTIC_ISSUER,))
		self.assertTrue(rules.small_amount(till_receipt()))
		self.assertFalse(rules.buyer_printed(till_receipt()))

	def test_anything_else_without_a_recipient_is_held_as_before(self):
		def changed(**values):
			value = till_receipt()
			for path, new in values.items():
				section, name = path.split("__")
				value[section][name] = new
			return value

		cases = {
			"above the limit": changed(totals__total_gross="250.01"),
			"a gross total of 0": changed(totals__total_gross="0.00"),
			"no gross total": changed(totals__total_gross=""),
			"a gross total that is no number": changed(totals__total_gross="x"),
			"a foreign seller": changed(seller__country="AT", seller__vat_id="ATU12345678"),
			"an unclear seat": changed(seller__country="DE", seller__vat_id="ATU12345678"),
			"another currency": changed(document__currency="USD"),
			"a credit note": changed(document__type="credit_note"),
			"a buyer who is someone else": changed(buyer__name="Other Buyer GmbH"),
			"a buyer's VAT ID": changed(buyer__vat_id="DE111111111"),
		}
		for name, value in cases.items():
			with self.subTest(name):
				result = fixed_rules(value, "not_printed")
				self.assertEqual(result.codes, (Code.ADDRESSEE_NOT_COMPANY,))
		self.assertEqual(fixed_rules(till_receipt(), "person").codes, (Code.ADDRESSEE_NOT_COMPANY,))
		self.assertEqual(
			fixed_rules(till_receipt(addressee="person"), "not_printed").codes, (Code.ADDRESSEE_NOT_COMPANY,)
		)
		self.assertEqual(
			rules.small_amount(till_receipt(), replace(DEFAULTS, small_amount_limit=Decimal(10))), False
		)

	def test_a_domestic_issuer_may_choose_domestic_or_no_tax(self):
		result = fixed_rules(reading(), "company")
		self.assertEqual(result.codes, (Code.DOMESTIC_ISSUER,))
		self.assertEqual(result.tax_choices, ("domestic", "no_tax"))
		self.assertIsNone(result.tax_case)
		self.assertEqual(result.input_tax_cases, {"domestic"})
		self.assertFalse(result.foreign_vat)

	def test_an_address_and_a_vat_id_of_different_regions_hold_the_document(self):
		result = fixed_rules(reading(country="US", vat_id=IRISH_VAT_ID), "company")
		self.assertEqual(result.codes, (Code.SEAT_UNCLEAR,))
		self.assertEqual(result.decisions[0].detail, {"vat_id": "IE", "printed": "US"})
		self.assertTrue(result.held)

	def test_the_prefix_of_the_vat_id_does_not_make_the_seat(self):
		result = fixed_rules(without_vat(reading(country="US", vat_id=OSS_NUMBER)), "company")
		self.assertEqual(result.tax_case, "third_country_rc")
		result = fixed_rules(reading(country="DE", vat_id=OSS_NUMBER), "company")
		self.assertEqual(result.codes, (Code.DOMESTIC_ISSUER,))

	def test_an_issuer_without_a_known_seat_may_choose_among_all_tax_cases(self):
		result = fixed_rules(reading(country="", vat_id=""), "company")
		self.assertEqual(result.codes, (Code.SEAT_UNKNOWN,))
		self.assertEqual(result.tax_choices, rules.TAX_CASES)

	def test_a_service_of_an_issuer_in_the_union_is_reverse_charge_by_its_seat(self):
		result = fixed_rules(without_vat(reading(country="IE", vat_id=IRISH_VAT_ID)), "company")
		self.assertEqual(result.codes, (Code.REVERSE_CHARGE_EU,))
		self.assertEqual(result.tax_choices, ("eu_goods", "eu_service_rc"))
		self.assertIsNone(result.tax_case)
		self.assertEqual(result.decisions[0].effect, Effect.ALLOWED)
		self.assertEqual(result.decisions[0].detail, {"seat": "IE", "region": "eu"})
		self.assertEqual(result.input_tax_cases, frozenset())
		self.assertFalse(result.foreign_vat)

	def test_a_service_of_a_third_country_issuer_is_reverse_charge_fixed(self):
		result = fixed_rules(without_vat(reading(country="US", vat_id="")), "company")
		self.assertEqual(result.codes, (Code.REVERSE_CHARGE_THIRD_COUNTRY,))
		self.assertEqual(result.tax_case, "third_country_rc")
		self.assertEqual(result.tax_choices, ("third_country_rc",))
		self.assertEqual(result.decisions[0].effect, Effect.FIXED)

	def test_domestic_vat_of_an_issuer_in_the_union_is_never_input_tax(self):
		result = fixed_rules(reading(country="IE", vat_id=IRISH_VAT_ID), "company")
		self.assertEqual(result.codes, (Code.FOREIGN_ISSUER_DOMESTIC_VAT,))
		self.assertEqual(result.tax_choices, ("domestic", "eu_goods", "eu_service_rc"))
		self.assertEqual(result.input_tax_cases, frozenset())
		self.assertTrue(result.foreign_vat)
		self.assertFalse(result.domestic_tax_id)

	def test_domestic_vat_of_a_third_country_issuer_is_never_input_tax(self):
		result = fixed_rules(reading(country="US", vat_id=""), "company")
		self.assertEqual(result.codes, (Code.FOREIGN_ISSUER_DOMESTIC_VAT,))
		self.assertIsNone(result.tax_case)
		self.assertEqual(result.tax_choices, ("third_country_rc", "third_country_goods"))
		self.assertEqual(result.decisions[0].effect, Effect.ALLOWED)
		self.assertEqual(result.input_tax_cases, frozenset())
		self.assertTrue(result.foreign_vat)
		self.assertEqual(result.seat_region, "third")

	def test_a_domestic_tax_number_on_the_invoice_leaves_the_domestic_case_open(self):
		result = fixed_rules(
			reading(country="IE", vat_id=IRISH_VAT_ID, tax_number=DOMESTIC_TAX_NUMBER), "company"
		)
		self.assertEqual(result.tax_choices, ("domestic", "eu_goods", "eu_service_rc"))
		self.assertEqual(result.input_tax_cases, {"domestic"})
		self.assertTrue(result.domestic_tax_id)
		result = fixed_rules(reading(country="US", vat_id="", tax_number=DOMESTIC_TAX_NUMBER), "company")
		self.assertIsNone(result.tax_case)
		self.assertEqual(result.tax_choices, ("third_country_rc", "third_country_goods", "domestic"))
		self.assertEqual(result.decisions[0].effect, Effect.ALLOWED)
		self.assertEqual(result.input_tax_cases, {"domestic"})

	def test_a_domestic_tax_number_does_not_matter_where_no_tax_is_printed(self):
		result = fixed_rules(
			without_vat(reading(country="US", vat_id="", tax_number=DOMESTIC_TAX_NUMBER)), "company"
		)
		self.assertEqual(result.tax_case, "third_country_rc")
		self.assertEqual(result.input_tax_cases, frozenset())

	def test_a_rate_that_is_no_number_holds_the_document_of_a_foreign_issuer(self):
		result = fixed_rules(reading(country="IE", vat_id=IRISH_VAT_ID, rate="n/a"), "company")
		self.assertEqual(result.codes, (Code.VAT_UNREADABLE,))
		self.assertTrue(result.held)

	def test_insurance_tax_is_no_input_tax_and_no_tax_case_but_no_tax(self):
		for country, vat_id in (("DE", DOMESTIC_VAT_ID), ("IE", IRISH_VAT_ID), ("US", IRISH_VAT_ID)):
			with self.subTest(country=country):
				value = reading(
					country=country, vat_id=vat_id, notes=["Der Preis beinhaltet 19 % Versicherungsteuer"]
				)
				result = fixed_rules(value, "company")
				self.assertEqual(result.codes, (Code.INSURANCE_TAX_NOT_INPUT_TAX,))
				self.assertEqual(result.tax_case, "no_tax")
				self.assertEqual(result.tax_choices, ("no_tax",))
				self.assertEqual(result.input_tax_cases, frozenset())
				self.assertFalse(result.held)

	def test_the_devices_of_the_document_are_fixed_assets_of_one_year(self):
		value = reading(lines=[line("Notebook"), line("Consulting"), line("Monitor"), line("HDMI-Kabel")])
		result = fixed_rules(value, "company")
		self.assertEqual(result.hardware, (1, 3))
		self.assertEqual(result.codes, (Code.HARDWARE_FIXED_ASSET, Code.DOMESTIC_ISSUER))
		self.assertEqual(result.decisions[0].detail, {"lines": "1,3", "useful_life_years": "1"})
		self.assertEqual(result.decisions[0].effect, Effect.FIXED)

	def test_the_devices_of_an_insurance_document_are_found_too(self):
		value = reading(lines=[line("Notebook")], notes=["Versicherungsteuer 19 %"])
		result = fixed_rules(value, "company")
		self.assertEqual(result.codes, (Code.HARDWARE_FIXED_ASSET, Code.INSURANCE_TAX_NOT_INPUT_TAX))
		self.assertEqual(result.hardware, (1,))

	def test_a_document_without_devices_has_no_decision_about_them(self):
		self.assertEqual(fixed_rules(reading(), "company").hardware, ())

	def test_a_decision_holds_its_details_as_strings(self):
		decision = rules.hold(Code.SEAT_UNCLEAR, line=3)
		self.assertEqual(decision, Decision(Code.SEAT_UNCLEAR, Effect.HOLD, detail={"line": "3"}))


def answer(tax_case, **lines):
	return {"tax_case": tax_case, "lines": {int(key[1:]): value for key, value in lines.items()}}


class AfterTheModelTest(TestCase):
	def check(self, value, given, master="company"):
		return check_answer(fixed_rules(value, master), value, given)

	def test_an_answer_within_the_rules_is_respected(self):
		self.assertEqual(self.check(reading(), answer("domestic")), ())

	def test_a_document_held_before_stays_held(self):
		result = self.check(reading(), answer("domestic"), master="person")
		self.assertEqual(codes(result), [Code.ADDRESSEE_NOT_COMPANY])

	def test_an_answer_that_leaves_it_to_a_person_is_held(self):
		for given in ("unknown", "", None):
			with self.subTest(given=given):
				self.assertEqual(codes(self.check(reading(), {"tax_case": given})), [Code.ANSWER_UNKNOWN])
		self.assertEqual(codes(self.check(reading(), {})), [Code.ANSWER_UNKNOWN])

	def test_an_answer_outside_what_the_rules_allow_is_held(self):
		result = self.check(reading(), answer("eu_goods"))
		self.assertEqual(codes(result), [Code.TAX_CASE_CONTRADICTS_RULE])
		self.assertEqual(result[0].detail, {"answered": "eu_goods", "allowed": "domestic,no_tax"})

	def test_an_answer_against_a_fixed_tax_case_is_held(self):
		value = without_vat(reading(country="US", vat_id=""))
		self.assertEqual(self.check(value, answer("third_country_rc")), ())
		self.assertEqual(codes(self.check(value, answer("domestic"))), [Code.TAX_CASE_CONTRADICTS_RULE])
		self.assertEqual(codes(self.check(value, answer("no_tax"))), [Code.TAX_CASE_CONTRADICTS_RULE])

	def test_insurance_tax_is_not_answered_as_anything_but_no_tax(self):
		value = reading(notes=["Versicherungsteuer 19 %"])
		self.assertEqual(self.check(value, answer("no_tax")), ())
		self.assertEqual(codes(self.check(value, answer("domestic"))), [Code.TAX_CASE_CONTRADICTS_RULE])

	def test_goods_from_a_foreign_seller_with_domestic_vat_are_held_whatever_the_answer(self):
		value = reading(country="IE", vat_id=IRISH_VAT_ID)
		for given in ("domestic", "eu_goods"):
			with self.subTest(given=given):
				result = self.check(value, answer(given))
				self.assertEqual(codes(result), [Code.FOREIGN_GOODS_DOMESTIC_VAT])
				self.assertEqual(result[0].detail, {"answered": given, "origin": "eu"})
		self.assertEqual(self.check(value, answer("eu_service_rc")), ())

	def test_the_domestic_case_with_a_domestic_tax_number_is_not_held(self):
		value = reading(country="IE", vat_id=IRISH_VAT_ID, tax_number=DOMESTIC_TAX_NUMBER)
		self.assertEqual(self.check(value, answer("domestic")), ())
		self.assertEqual(codes(self.check(value, answer("eu_goods"))), [Code.FOREIGN_GOODS_DOMESTIC_VAT])
		value = reading(country="US", vat_id="", tax_number=DOMESTIC_TAX_NUMBER)
		self.assertEqual(self.check(value, answer("domestic")), ())
		self.assertEqual(self.check(value, answer("third_country_rc")), ())
		self.assertEqual(
			codes(self.check(value, answer("third_country_goods"))), [Code.FOREIGN_GOODS_DOMESTIC_VAT]
		)

	def test_a_small_consignment_from_a_third_country_with_domestic_vat_is_held_as_goods(self):
		value = reading(country="US", vat_id="", lines=[line("Phone case set", net="40.00")])
		result = self.check(value, answer("third_country_goods"))
		self.assertEqual(codes(result), [Code.FOREIGN_GOODS_DOMESTIC_VAT])
		self.assertEqual(result[0].detail, {"answered": "third_country_goods", "origin": "third"})
		self.assertEqual(codes(self.check(value, answer("domestic"))), [Code.TAX_CASE_CONTRADICTS_RULE])
		self.assertEqual(fixed_rules(value, "company").input_tax_cases, frozenset())

	def test_a_software_subscription_from_a_third_country_with_domestic_vat_is_reverse_charge(self):
		value = reading(
			country="US", vat_id="", lines=[line("Software subscription 12 months", net="100.00")]
		)
		self.assertEqual(self.check(value, answer("third_country_rc")), ())
		self.assertEqual(fixed_rules(value, "company").input_tax_cases, frozenset())

	def test_a_third_country_document_with_domestic_vat_is_held_until_the_model_has_answered(self):
		value = reading(country="US", vat_id="")
		self.assertIsNone(fixed_rules(value, "company").tax_case)
		self.assertEqual(codes(self.check(value, {})), [Code.ANSWER_UNKNOWN])

	def test_a_device_needs_an_asset_account_and_an_expense_none(self):
		value = reading(lines=[line("Notebook", net="999.00"), line("USB-Kabel", net="20.00")])
		ok = answer("domestic", l1={"account": "0420", "asset": "no"}, l2={"account": "4980", "asset": "no"})
		self.assertEqual(self.check(value, ok), ())
		wrong = answer("domestic", l1={"account": "4980"}, l2={"account": "0420", "asset": "yes"})
		result = self.check(value, wrong)
		self.assertEqual(codes(result), [Code.ASSET_RULE_CONTRADICTED, Code.ASSET_RULE_CONTRADICTED])
		self.assertEqual(result[0].detail, {"line": "1", "treatment": "fixed_asset_1y"})
		self.assertEqual(result[1].detail, {"line": "2", "treatment": "expense"})

	def test_the_incidental_costs_and_price_reductions_of_the_one_asset_follow_its_account(self):
		shipping, promotion = line("Versandkosten", net="4.90"), line("Aktionsrabatt", net="-4.90")
		value = reading(lines=[line("Notebook 14 inch", net="1199.00"), shipping, promotion])
		given = answer(
			"domestic",
			l1={"account": "0420", "asset": "no"},
			l2={"account": "0420", "asset": "no"},
			l3={"account": "0420", "asset": "no"},
		)
		self.assertEqual(self.check(value, given), ())
		elsewhere = answer(
			"domestic",
			l1={"account": "0420", "asset": "no"},
			l2={"account": "0400", "asset": "no"},
			l3={"account": "0420", "asset": "no"},
		)
		self.assertEqual(
			[(item.code, item.detail["line"]) for item in self.check(value, elsewhere)],
			[(Code.ASSET_RULE_CONTRADICTED, "2")],
		)

	def test_incidental_costs_shared_by_two_assets_are_held(self):
		value = reading(
			lines=[
				line("Notebook 14 inch", net="1199.00"),
				line("Monitor 27 inch", net="349.00"),
				line("Shipping", net="9.90"),
			]
		)
		given = answer(
			"domestic",
			l1={"account": "0420", "asset": "no"},
			l2={"account": "0420", "asset": "no"},
			l3={"account": "0420", "asset": "no"},
		)
		self.assertEqual(
			[(item.code, item.detail["line"]) for item in self.check(value, given)],
			[(Code.ASSET_RULE_CONTRADICTED, "3")],
		)

	def test_shipping_without_an_asset_is_an_expense_and_a_good_is_no_incidental_cost(self):
		value = reading(lines=[line("Copy paper", net="40.00"), line("Shipping", net="4.90")])
		expense = answer(
			"domestic", l1={"account": "4930", "asset": "no"}, l2={"account": "4930", "asset": "no"}
		)
		self.assertEqual(self.check(value, expense), ())
		asset = answer(
			"domestic", l1={"account": "4930", "asset": "no"}, l2={"account": "0420", "asset": "no"}
		)
		self.assertEqual(codes(self.check(value, asset)), [Code.ASSET_RULE_CONTRADICTED])
		cable = reading(lines=[line("Notebook 14 inch", net="1199.00"), line("USB-Kabel", net="20.00")])
		given = answer(
			"domestic", l1={"account": "0420", "asset": "no"}, l2={"account": "0420", "asset": "no"}
		)
		self.assertEqual(codes(self.check(cable, given)), [Code.ASSET_RULE_CONTRADICTED])

	def test_only_a_named_cost_or_a_named_reduction_follows_the_asset(self):
		device = line("Notebook 14 inch", net="1199.00")
		for name, other, expected in (
			("shipping", line("Shipping", net="4.90"), []),
			("discount", line("Rabatt", net="-20.00"), []),
			("trade-in", line("Trade-in of the old device", net="-150.00"), [Code.ASSET_RULE_CONTRADICTED]),
			("licence", line("Office licence (promotion)", net="99.00"), [Code.ASSET_RULE_CONTRADICTED]),
			("warranty", line("Extended warranty 3 years", net="129.00"), [Code.ASSET_RULE_CONTRADICTED]),
			("voucher", line("Gutschein", net="-10.00"), [Code.ASSET_RULE_CONTRADICTED]),
			("positive discount", line("Rabatt", net="20.00"), [Code.ASSET_RULE_CONTRADICTED]),
			("part of a word", line("Shippingbox organiser", net="19.00"), [Code.ASSET_RULE_CONTRADICTED]),
		):
			with self.subTest(name):
				value = reading(lines=[device, other])
				given = answer(
					"domestic", l1={"account": "0420", "asset": "no"}, l2={"account": "0420", "asset": "no"}
				)
				self.assertEqual(codes(self.check(value, given)), expected)

	def test_the_limit_applies_to_the_price_with_the_incidental_costs_less_the_reductions(self):
		for name, lines, chair in (
			(
				"a reduction brings it below",
				[line("Office chair", net="805.00"), line("Rabatt", net="-10.00")],
				"4855",
			),
			(
				"shipping lifts it above",
				[line("Office chair", net="790.00"), line("Versandkosten", net="15.00")],
				"0400",
			),
			(
				"far from the limit",
				[line("Office chair", net="500.00"), line("Versandkosten", net="15.00")],
				"4855",
			),
		):
			with self.subTest(name):
				value = reading(lines=lines)
				expense = "4855" if chair == "4855" else "0400"
				given = answer(
					"domestic",
					l1={"account": chair, "asset": "yes"},
					l2={"account": expense, "asset": "no"},
				)
				self.assertEqual(self.check(value, given), ())
				wrong = "0400" if chair == "4855" else "4855"
				given["lines"][1]["account"] = wrong
				self.assertEqual(codes(self.check(value, given))[0], Code.ASSET_RULE_CONTRADICTED)

	def test_costs_that_cannot_be_given_to_one_good_hold_it_only_where_they_would_change_its_treatment(self):
		near = reading(
			lines=[
				line("Office chair", net="790.00"),
				line("Desk lamp", net="120.00"),
				line("Shipping", net="15.00"),
			]
		)
		given = answer(
			"domestic",
			l1={"account": "4855", "asset": "yes"},
			l2={"account": "4855", "asset": "yes"},
			l3={"account": "4855", "asset": "no"},
		)
		self.assertEqual(
			[(item.code, item.detail["line"]) for item in self.check(near, given)],
			[(Code.ASSET_VALUE_UNKNOWN, "1")],
		)
		far = reading(
			lines=[
				line("Office chair", net="500.00"),
				line("Desk lamp", net="120.00"),
				line("Shipping", net="15.00"),
			]
		)
		self.assertEqual(self.check(far, given), ())
		unpriced = reading(lines=[line("Office chair", net="", unit_price=""), line("Shipping", net="15.00")])
		pair = answer(
			"domestic", l1={"account": "4855", "asset": "yes"}, l2={"account": "4855", "asset": "no"}
		)
		self.assertEqual(codes(self.check(unpriced, pair)), [Code.ASSET_VALUE_UNKNOWN])
		two = reading(
			lines=[
				line("Office chair", net="790.00", quantity="2", unit_price="395.00"),
				line("Shipping", net="15.00"),
			]
		)
		pair = answer(
			"domestic", l1={"account": "4855", "asset": "yes"}, l2={"account": "4855", "asset": "no"}
		)
		self.assertEqual(self.check(two, pair), ())

	def test_a_durable_good_above_the_limit_needs_an_asset_account(self):
		value = reading(lines=[line("Conference table", net="1500.00"), line("Chair", net="300.00")])
		ok = answer(
			"domestic", l1={"account": "0400", "asset": "yes"}, l2={"account": "4855", "asset": "yes"}
		)
		self.assertEqual(self.check(value, ok), ())
		wrong = answer(
			"domestic", l1={"account": "4855", "asset": "yes"}, l2={"account": "0400", "asset": "yes"}
		)
		self.assertEqual(
			[(item.code, item.detail["line"]) for item in self.check(value, wrong)],
			[(Code.ASSET_RULE_CONTRADICTED, "1"), (Code.ASSET_RULE_CONTRADICTED, "2")],
		)

	def test_an_asset_account_without_an_asset_decision_contradicts_the_rule(self):
		value = reading(lines=[line("Conference table", net="1500.00")])
		result = self.check(value, answer("domestic", l1={"account": "0400", "asset": ""}))
		self.assertEqual(result[0].detail["treatment"], "undecided")

	def test_a_durable_good_without_a_price_is_held(self):
		value = reading(lines=[line("Conference table", net="", unit_price="")])
		result = self.check(value, answer("domestic", l1={"account": "4855", "asset": "yes"}))
		self.assertEqual(codes(result), [Code.ASSET_VALUE_UNKNOWN])

	def test_a_line_without_an_account_or_an_answer_is_not_judged(self):
		value = reading(lines=[line("Notebook"), line("Chair", net="5000.00")])
		self.assertEqual(self.check(value, answer("domestic", l1={"account": ""})), ())
		self.assertEqual(self.check(value, {"tax_case": "domestic", "lines": "x"}), ())
		self.assertEqual(self.check(value, {"tax_case": "domestic", "lines": {1: "x"}}), ())

	def test_the_asset_accounts_are_a_parameter(self):
		value = reading(lines=[line("Notebook")])
		given = answer("domestic", l1={"account": "1500", "asset": "no"})
		custom = replace(DEFAULTS, asset_account=lambda account: account.startswith("15"))
		self.assertEqual(check_answer(fixed_rules(value, "company", custom), value, given, custom), ())
		self.assertEqual(
			codes(check_answer(fixed_rules(value, "company"), value, given)), [Code.ASSET_RULE_CONTRADICTED]
		)

	def test_the_reverse_charge_cases_follow_the_region(self):
		self.assertEqual(rules.reverse_charge_cases(Region.EU), ("eu_goods", "eu_service_rc"))
		self.assertEqual(rules.reverse_charge_cases(Region.THIRD), ("third_country_rc",))

	def test_the_rules_of_a_french_issuer_are_those_of_the_union(self):
		result = fixed_rules(without_vat(reading(country="FR", vat_id=FRENCH_VAT_ID)), "company")
		self.assertEqual(result.tax_choices, ("eu_goods", "eu_service_rc"))


def categorised(value, *categories, exemption=""):
	"""The reading with one row of the VAT breakdown per category and no VAT charged."""
	value["vat_breakdown"] = [
		{
			"category": category,
			"rate": "0",
			"taxable_amount": "100.00",
			"tax_amount": "0.00",
			"exemption_reason": exemption,
		}
		for category in categories
	]
	value["totals"].update(total_vat="0.00", total_gross="100.00")
	return value


class VatCategoryTest(TestCase):
	"""What the VAT category of the breakdown decides, beside the seat of the issuer."""

	def test_reverse_charge_of_a_domestic_issuer_is_the_domestic_reverse_charge_fixed(self):
		result = fixed_rules(categorised(reading(), "reverse_charge"), "company")
		self.assertEqual(result.codes, (Code.REVERSE_CHARGE_DOMESTIC,))
		self.assertEqual((result.tax_case, result.tax_choices), ("domestic_rc", ("domestic_rc",)))
		self.assertEqual(result.decisions[0].effect, Effect.FIXED)
		self.assertEqual(result.input_tax_cases, frozenset())

	def test_the_printed_wording_of_section_13b_makes_the_domestic_reverse_charge_too(self):
		for wording in (
			"Steuerschuldnerschaft des Leistungsempfängers",
			"Reverse charge, § 13b UStG",
			"Umkehr der Steuerschuld",
		):
			with self.subTest(wording=wording):
				value = categorised(reading(), "exempt", exemption=wording)
				self.assertEqual(fixed_rules(value, "company").tax_case, "domestic_rc")
		noted = categorised(reading(notes=("Bauleistung nach § 13b Abs. 2 Nr. 4 UStG",)), "")
		self.assertEqual(fixed_rules(noted, "company").tax_case, "domestic_rc")

	def test_a_domestic_issuer_that_charges_vat_and_names_a_reverse_charge_is_held(self):
		value = reading()
		value["vat_breakdown"].append(
			{"category": "reverse_charge", "rate": "0", "taxable_amount": "50.00", "tax_amount": "0.00"}
		)
		result = fixed_rules(value, "company")
		self.assertEqual(result.codes, (Code.VAT_CATEGORIES_MIXED,))
		self.assertTrue(result.held)

	def test_a_category_that_cannot_come_from_the_seat_holds_the_document(self):
		for country, vat_id, category in (
			("DE", DOMESTIC_VAT_ID, "intra_community"),
			("DE", DOMESTIC_VAT_ID, "export"),
			("IE", IRISH_VAT_ID, "export"),
			("US", "", "intra_community"),
		):
			with self.subTest(country=country, category=category):
				result = fixed_rules(
					categorised(reading(country=country, vat_id=vat_id), category), "company"
				)
				self.assertEqual(result.codes, (Code.VAT_CATEGORY_CONTRADICTS_SEAT,))
				self.assertEqual(result.decisions[0].detail, {"category": category, "seat": country})

	def test_goods_of_a_third_country_issuer_are_held_for_the_import_vat(self):
		result = fixed_rules(categorised(reading(country="CH", vat_id=""), "export"), "company")
		self.assertEqual(result.codes, (Code.THIRD_COUNTRY_GOODS_IMPORT,))
		self.assertTrue(result.held)
		mixed = categorised(reading(country="CH", vat_id=""), "export", "not_subject")
		self.assertEqual(fixed_rules(mixed, "company").codes, (Code.THIRD_COUNTRY_GOODS_IMPORT,))

	def test_a_service_of_a_third_country_issuer_outside_the_scope_is_reverse_charge_fixed(self):
		for category in ("not_subject", "reverse_charge", "exempt", ""):
			with self.subTest(category=category):
				result = fixed_rules(categorised(reading(country="CH", vat_id=""), category), "company")
				self.assertEqual(result.tax_case, "third_country_rc")

	def test_the_category_of_the_lines_counts_where_the_breakdown_names_none(self):
		value = categorised(reading(country="CH", vat_id=""), "")
		value["lines"][0]["vat_category"] = "export"
		self.assertEqual(fixed_rules(value, "company").codes, (Code.THIRD_COUNTRY_GOODS_IMPORT,))
		self.assertEqual(
			rules.vat_categories({"vat_breakdown": "x", "lines": [{"vat_category": ""}]}), frozenset()
		)

	def test_an_unreadable_rate_of_a_domestic_reverse_charge_holds_the_document(self):
		value = categorised(reading(), "reverse_charge")
		value["vat_breakdown"][0]["rate"] = "abc"
		self.assertEqual(fixed_rules(value, "company").codes, (Code.VAT_UNREADABLE,))
