"""Invented data for the tests of the documents pack: the reading of a document as the structured record the pack takes
(a plain dict with the sections `document`, `seller`, `buyer`, `addressee`, `totals`, `vat_breakdown` and `lines`),
and builders that change one thing of it. No name, number or amount in it is real."""

import copy

COMPANY = "Example Trading GmbH"

DOMESTIC_VAT_ID = "DE123456789"
DOMESTIC_TAX_NUMBER = "12/345/67890"
IRISH_VAT_ID = "IE1234567AB"
FRENCH_VAT_ID = "FR12345678901"
OSS_NUMBER = "EU123456789"


def line(name, net="100.00", quantity="1", unit_price=None, description="", rate="19"):
	"""A line of the document; the unit price is the net amount unless it is given."""
	return {
		"position": "1",
		"item_name": name,
		"description": description,
		"quantity": quantity,
		"unit": "C62",
		"unit_net_price": net if unit_price is None else unit_price,
		"line_net_amount": net,
		"vat_rate": rate,
		"vat_category": "standard",
	}


def reading(
	*,
	number="RE-2026-0042",
	kind="invoice",
	country="DE",
	vat_id=DOMESTIC_VAT_ID,
	tax_number="",
	seller="Example Supplier GmbH",
	addressee="company",
	lines=None,
	net="100.00",
	rate="19",
	tax="19.00",
	preceding="",
	notes=(),
	exemption="",
):
	"""The reading of an invoice of a seller in a country, over one line of 100.00 net with 19 % VAT unless changed."""
	value = {
		"document": {
			"number": number,
			"type": kind,
			"issue_date": "2026-03-02",
			"currency": "EUR",
			"preceding_invoice_number": preceding,
			"notes": [{"text": each} for each in notes],
		},
		"seller": {
			"name": seller,
			"street": "Teststrasse 1",
			"postcode": "12345",
			"city": "Teststadt",
			"country": country,
			"vat_id": vat_id,
			"tax_number": tax_number,
		},
		"buyer": {"name": COMPANY, "vat_id": "DE999999999"},
		"addressee": {"kind": addressee, "name_as_printed": COMPANY},
		"totals": {"total_net": net, "total_vat": tax, "total_gross": "119.00"},
		"vat_breakdown": [
			{
				"category": "standard",
				"rate": rate,
				"taxable_amount": net,
				"tax_amount": tax,
				"exemption_reason": exemption,
			}
		],
		"lines": [line("Consulting")] if lines is None else lines,
	}
	return copy.deepcopy(value)


def without_vat(value, exemption=""):
	"""The same reading with no VAT printed."""
	value["vat_breakdown"] = [
		{
			"category": "reverse_charge",
			"rate": "0",
			"taxable_amount": "100.00",
			"tax_amount": "0.00",
			"exemption_reason": exemption,
		}
	]
	value["totals"].update(total_vat="0.00", total_gross="100.00")
	return value
