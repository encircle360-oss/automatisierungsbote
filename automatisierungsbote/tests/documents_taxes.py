"""Invented tax templates for the tests of the documents pack, posting as the standard German templates of ERPNext do:
the accounts and rates of SKR03, of SKR04 and of the chart "Standard with numbers", and a company that renamed its
templates and numbered its accounts as it liked. Only the shape of what they post is the standard one."""

from dataclasses import replace
from decimal import Decimal

from automatisierungsbote.packs.documents.site_values import ItemTaxTemplate, TaxRow, TaxTemplate

SUFFIX = "EXT"


def row(
	add_deduct: str, rate: int, number: str, root: str, name: str, charge: str = "On Net Total"
) -> TaxRow:
	account = f"{number} - {name} - {SUFFIX}" if number else f"{name} - {SUFFIX}"
	return TaxRow(
		charge,
		add_deduct,
		Decimal(rate),
		account,
		number,
		root,
		name,
		name,
		f"Main - {SUFFIX}",
		Decimal(rate),
	)


def standard(
	numbers: dict[str, str],
	domestic="Domestic Input Tax",
	eu="Intra-community Acquisition",
	b13="Reverse Charge 13b",
):
	"""The templates of a chart: `numbers` has the accounts by role."""
	return (
		TaxTemplate(
			domestic,
			(
				row("Add", 19, numbers["d19"], "Asset", "Abziehbare Vorsteuer 19 %"),
				row("Add", 7, numbers["d7"], "Asset", "Abziehbare Vorsteuer 7 %"),
			),
		),
		TaxTemplate(
			eu,
			(
				row(
					"Add",
					19,
					numbers["ig_in19"],
					"Asset",
					"Abziehbare Vorsteuer aus innergemeinschaftlichem Erwerb 19 %",
				),
				row(
					"Add",
					7,
					numbers["ig_in7"],
					"Asset",
					"Abziehbare Vorsteuer aus innergemeinschaftlichem Erwerb",
				),
				row(
					"Deduct",
					19,
					numbers["ig_tax19"],
					"Liability",
					"Umsatzsteuer aus innergemeinschaftlichem Erwerb 19 %",
				),
				row(
					"Deduct",
					7,
					numbers["ig_tax7"],
					"Liability",
					"Umsatzsteuer aus innergemeinschaftlichem Erwerb",
				),
			),
		),
		TaxTemplate(
			b13,
			(
				row("Add", 19, numbers["b_in19"], "Asset", "Abziehbare Vorsteuer nach § 13b UStG 19 %"),
				row("Add", 7, numbers["b_in7"], "Asset", "Abziehbare Vorsteuer nach § 13b UStG"),
				row("Deduct", 19, numbers["b_tax19"], "Liability", "Umsatzsteuer nach § 13b UStG 19 %"),
				row("Deduct", 7, numbers["b_tax7"], "Liability", "Umsatzsteuer nach § 13b UStG"),
			),
		),
	)


SKR03 = {
	"d19": "1576",
	"d7": "1571",
	"ig_in19": "1574",
	"ig_in7": "1572",
	"ig_tax19": "1774",
	"ig_tax7": "1772",
	"b_in19": "1540",
	"b_in7": "1541",
	"b_tax19": "1787",
	"b_tax7": "1785",
}
SKR04 = SKR03 | {
	"d19": "1406",
	"d7": "1401",
	"ig_in19": "1404",
	"ig_in7": "1402",
	"ig_tax19": "3804",
	"ig_tax7": "3802",
	"b_tax19": "3837",
	"b_tax7": "3835",
}
STANDARD = {
	"d19": "1520",
	"d7": "1521",
	"ig_in19": "1530",
	"ig_in7": "1531",
	"ig_tax19": "2330",
	"ig_tax7": "2331",
	"b_in19": "1540",
	"b_in7": "1541",
	"b_tax19": "2340",
	"b_tax7": "2341",
}
UNNUMBERED = dict.fromkeys(SKR03, "")

DOMESTIC, EU_GOODS, REVERSE = standard(SKR03)
TEMPLATES = (DOMESTIC, EU_GOODS, REVERSE)


def item_templates(templates: tuple[TaxTemplate, ...] | None = None) -> tuple[ItemTaxTemplate, ...]:
	"""The item tax templates of the localisation for a set of templates: one for 19 %, one for 7 % and one for 0 %, each
	giving every account of the templates its rate where it is the rate of the template, and 0 elsewhere."""
	rows = [row for template in (templates or TEMPLATES) for row in template.rows]
	return tuple(
		ItemTaxTemplate(
			name,
			{row.account: (row.account_rate if row.account_rate == rate else Decimal(0)) for row in rows},
		)
		for name, rate in (("19 %", Decimal(19)), ("7 %", Decimal(7)), ("0 %", Decimal(0)))
	)


def localised(templates: tuple[TaxTemplate, ...]) -> tuple[TaxTemplate, ...]:
	"""The templates as ERPNext's German localisation makes them: the rows name the tax accounts and carry no rate; the
	rate lies in the account and in the item tax template of each item row."""
	return tuple(
		TaxTemplate(template.name, tuple(replace(row, rate=Decimal(0)) for row in template.rows))
		for template in templates
	)


LOCALISED = localised(standard(SKR03))
LOCALISED_DOMESTIC, LOCALISED_EU_GOODS, LOCALISED_REVERSE = LOCALISED
