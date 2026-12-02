"""The German rate of each line of a reverse charge, without Frappe.

A reverse charge (an intra-community acquisition, a service of the Union or of a third country, a domestic reverse
charge of § 13b UStG) prints the rate 0: the seller charges no German tax, and the rate the company owes is German law,
19 % or the reduced 7 %. ERPNext takes that rate from the item tax template of each line. So the rate of a line is
found, in this order:

- `history`: every earlier line of the supplier on the same account under a template of the same tax case gives one
  rate, through the item tax template it was booked with;
- `reading`: the reading gives the line a rate other than 0;
- `none`: neither does, and the action proposes the standard rate, which a person confirms
  (`plans.STANDARD_SOURCE`)."""

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal

from automatisierungsbote.packs.documents.history import HistoryLine
from automatisierungsbote.packs.documents.line_accounts import BookedLine
from automatisierungsbote.packs.documents.site_values import (
	ADD,
	ItemTaxTemplate,
	TaxTemplate,
	rate_key,
)

HISTORY, READING, NONE = "history", "reading", "none"


def item_rate(item: ItemTaxTemplate, template: TaxTemplate) -> Decimal | None:
	"""The rate an item tax template gives the rows of a template that add tax: one rate other than 0, else None."""
	rates = {item.rates.get(row.account, Decimal(0)) for row in template.rows if row.add_deduct == ADD}
	rates.discard(Decimal(0))
	return rates.pop() if len(rates) == 1 else None


def _from_history(
	line: BookedLine,
	history: Sequence[HistoryLine],
	before: date | None,
	templates: Mapping[str, TaxTemplate],
	items: Mapping[str, ItemTaxTemplate],
) -> Decimal | None:
	found = {
		item_rate(items[earlier.item_tax_template], templates[earlier.tax_case])
		if earlier.item_tax_template in items
		else None
		for earlier in history
		if earlier.account == line.account
		and earlier.tax_case in templates
		and earlier.item_tax_template
		and (before is None or earlier.posted < before)
	}
	return found.pop() if len(found) == 1 and None not in found else None


def line_rates(
	lines: Sequence[BookedLine],
	history: Sequence[HistoryLine],
	before: date | None,
	templates: Mapping[str, TaxTemplate],
	items: Sequence[ItemTaxTemplate],
) -> list[dict[str, object]]:
	"""The German rate of each line and where it comes from (see the module): `templates` are the templates of the tax
	case by name, `items` the item tax templates of the company, `before` the day of the document (the history counts
	strictly before it)."""
	by_name = {item.name: item for item in items}
	found: list[dict[str, object]] = []
	for line in lines:
		rate = _from_history(line, history, before, templates, by_name)
		if rate is not None:
			found.append({"line": line.number, "rate": rate_key(rate), "source": HISTORY})
		elif line.vat_rate is not None and line.vat_rate > 0:
			found.append({"line": line.number, "rate": rate_key(line.vat_rate), "source": READING})
		else:
			found.append({"line": line.number, "rate": None, "source": NONE})
	return found
