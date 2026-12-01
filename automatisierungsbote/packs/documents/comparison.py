"""What a person did with a document, compared with what a rule proposed, without Frappe: the field-level differences
of a purchase invoice that a person corrected and submitted, and whether a document was attached or filed away as the
rule would have.

A draft that a person submitted unchanged agrees with its proposal; one that was corrected disagrees and names every
field that differs, each with both values: the supplier, the number and the dates of the document, the currency, the tax
template, the totals, and for each item its account and its amount. So the decision records exactly what the person
changed, which is what the gate counts and what a rule is improved from."""

from collections.abc import Mapping, Sequence
from decimal import Decimal

from automatisierungsbote.core.display import Sentence
from automatisierungsbote.core.results import Agreement, Comparison, FieldDifference, Reason
from automatisierungsbote.packs.documents import intake, plans

INVOICE = "Purchase Invoice"
FILE = "File"

FIELDS = (
	("supplier", "Supplier"),
	("bill_no", "Supplier invoice number"),
	("bill_date", "Supplier invoice date"),
	("posting_date", "Posting date"),
	("due_date", "Due date"),
	("currency", "Currency"),
	("tax_template", "Tax template"),
)
TOTALS = (("net", "Net total"), ("vat", "Total tax"), ("gross", "Grand total"))
ITEM_COUNT = "Items"
TAX_ROW_COUNT = "Tax rows"
LABELS_EXTRA = {"is_return": "Return", "discount": "Discount of the document", "remarks": "Remarks"}

SENTENCES = {
	"same_invoice": "The invoice a person submitted is the proposal.",
	"invoice_differs": "The invoice a person submitted differs from the proposal.",
	"no_invoice_yet": "No invoice has been made for the document yet.",
	"attached_as_proposed": "A person attached the document to the invoice that was proposed.",
	"attached_elsewhere": "A person attached the document to another invoice than the proposed one.",
	"filed_away": "A person moved the document out of the intake and booked nothing.",
	"booked_instead": "A person booked the document although the rule proposed to file it away.",
	"still_in_intake": "The document is still in the intake.",
}


def explain(code: str) -> Sentence | None:
	text = SENTENCES.get(code)
	return Sentence(text) if text else None


def as_text(value: object) -> str:
	return "" if value is None else str(value)


def same(proposed: object, submitted: object) -> bool:
	"""Whether two values are the same: amounts as numbers, anything else as text."""
	one, other = as_text(proposed), as_text(submitted)
	try:
		return Decimal(one) == Decimal(other)
	except ArithmeticError:
		return one == other


def _difference(label: str, proposed: object, submitted: object) -> FieldDifference | None:
	return (
		None if same(proposed, submitted) else FieldDifference(label, as_text(proposed), as_text(submitted))
	)


def _amount_difference(label: str, proposed: object, submitted: object) -> FieldDifference | None:
	"""A difference of two amounts where none is zero: a discount that is not given is the discount 0."""
	zero = Decimal(0)

	def number(value: object) -> Decimal | None:
		try:
			return zero if value in (None, "") else Decimal(as_text(value))
		except ArithmeticError:
			return None

	one, other = number(proposed), number(submitted)
	if one is not None and one == other:
		return None
	return FieldDifference(label, as_text(proposed), as_text(submitted))


def _remarks_difference(proposed: object, submitted: object) -> FieldDifference | None:
	"""A difference of the remarks where what was proposed (the payment terms) is no longer in them; the note that
	the lines were not taken over is the site's, in the language of the user, and is not compared."""
	wanted = as_text(proposed)
	if not wanted or wanted in as_text(submitted):
		return None
	return FieldDifference(LABELS_EXTRA["remarks"], wanted, as_text(submitted))


def _item_differences(
	number: int, want: Mapping[str, object], have: Mapping[str, object]
) -> list[FieldDifference | None]:
	prefix = f"Item {number}"
	return [
		_difference(f"{prefix}: name", want.get("item_name"), have.get("item_name")),
		_difference(f"{prefix}: quantity", want.get("qty"), have.get("qty")),
		_difference(f"{prefix}: unit", want.get("uom"), have.get("uom")),
		_amount_difference(f"{prefix}: list price", want.get("price_list_rate"), have.get("price_list_rate")),
		_amount_difference(f"{prefix}: discount", want.get("discount_amount"), have.get("discount_amount")),
		_difference(f"{prefix}: price", want.get("rate"), have.get("rate")),
		_difference(f"{prefix}: account", want.get("expense_account"), have.get("expense_account")),
		_difference(f"{prefix}: tax template", want.get("item_tax_template"), have.get("item_tax_template")),
		_difference(f"{prefix}: amount", want.get("amount"), have.get("amount")),
	]


def _tax_differences(
	number: int, want: Mapping[str, object], have: Mapping[str, object]
) -> list[FieldDifference | None]:
	prefix = f"Tax row {number}"
	amount = "tax_amount" if want.get("tax_amount") is not None else "rate"
	return [
		_difference(f"{prefix}: account", want.get("account_head"), have.get("account_head")),
		_difference(f"{prefix}: effect", want.get("add_deduct_tax"), have.get("add_deduct_tax")),
		_difference(
			f"{prefix}: {'amount' if amount == 'tax_amount' else 'rate'}", want.get(amount), have.get(amount)
		),
	]


def _mappings(value: object) -> list[Mapping[str, object]]:
	return [item for item in value or () if isinstance(item, Mapping)]  # type: ignore[union-attr]


def invoice_differences(
	preview: Mapping[str, object], values: Mapping[str, object]
) -> tuple[FieldDifference, ...]:
	"""The fields in which the submitted invoice, as `values` (the fields of the invoice, its `items` and its
	`tax_rows`), differs from the proposed one, in the order a person reads them. Every field the draft was made with is
	compared: the header, the discount of the document, the totals, each item (name, quantity, unit, list price,
	discount, price, account, amount) and each tax row (account, effect, amount or rate)."""
	found = [_difference(label, preview.get(key), values.get(key)) for key, label in FIELDS]
	found.append(_difference(LABELS_EXTRA["is_return"], preview.get("is_return"), values.get("is_return")))
	found.append(
		_amount_difference(LABELS_EXTRA["discount"], preview.get("discount_amount"), values.get("discount"))
	)
	found.append(_remarks_difference(preview.get("remarks"), values.get("remarks")))
	totals = preview.get("expected") if isinstance(preview.get("expected"), Mapping) else {}
	found += [_difference(label, totals.get(key), values.get(key)) for key, label in TOTALS]  # type: ignore[union-attr]
	proposed, submitted = _mappings(preview.get("items")), _mappings(values.get("items"))
	found.append(_difference(ITEM_COUNT, len(proposed), len(submitted)))
	for number, (want, have) in enumerate(zip(proposed, submitted, strict=False), 1):
		found += _item_differences(number, want, have)
	rows, taken = _mappings(preview.get("tax_rows")), _mappings(values.get("tax_rows"))
	found.append(_difference(TAX_ROW_COUNT, len(rows), len(taken)))
	for number, (want, have) in enumerate(zip(rows, taken, strict=False), 1):
		found += _tax_differences(number, want, have)
	return tuple(item for item in found if item is not None)


def compare_invoice(preview: Mapping[str, object], name: str, values: Mapping[str, object]) -> Comparison:
	"""The comparison of a submitted purchase invoice with the proposal of the draft action."""
	differences = invoice_differences(preview, values)
	if not differences:
		return Comparison(Agreement.AGREED, Reason("same_invoice"), (INVOICE, name))
	return Comparison(Agreement.DISAGREED, Reason("invoice_differs"), (INVOICE, name), differences)


def _under_intake(folder: object) -> bool:
	return isinstance(folder, str) and (folder == intake.INTAKE or folder.startswith(f"{intake.INTAKE}/"))


def compare_file(
	preview: Mapping[str, object],
	file: str,
	attached: tuple[str, str] | None,
	folder: str | None,
	invoice_values: Mapping[str, object] | None,
) -> Comparison:
	"""What a person did with the file of a document, compared with the proposal of any of the three actions:
	`attached` is the document the file is attached to, `folder` its folder, and `invoice_values` the fields of that
	document where it is a purchase invoice."""
	action = preview.get("action")
	if action == plans.DRAFT_INVOICE:
		if attached is None or attached[0] != INVOICE or invoice_values is None:
			return Comparison(Agreement.PENDING, Reason("no_invoice_yet"))
		return compare_invoice(preview, attached[1], invoice_values)
	if action == plans.ATTACH_TO_INVOICE:
		if attached is None or attached[0] != INVOICE:
			return Comparison(Agreement.PENDING, Reason("still_in_intake"))
		target = preview.get("target")
		agrees = target == attached[1] if target else preview.get("kind") == plans.TAX_CHANGE
		return Comparison(
			Agreement.AGREED if agrees else Agreement.DISAGREED,
			Reason("attached_as_proposed" if agrees else "attached_elsewhere"),
			attached,
		)
	if attached is not None and attached[0] == INVOICE:
		return Comparison(Agreement.DISAGREED, Reason("booked_instead"), attached)
	if _under_intake(folder):
		return Comparison(Agreement.PENDING, Reason("still_in_intake"))
	return Comparison(Agreement.AGREED, Reason("filed_away"), (FILE, file))


def values_of(
	invoice: Mapping[str, object],
	items: Sequence[Mapping[str, object]],
	tax_rows: Sequence[Mapping[str, object]] = (),
) -> dict[str, object]:
	"""The fields of a purchase invoice as the comparison reads them: from `supplier`, `bill_no`, `bill_date`,
	`posting_date`, `due_date`, `currency`, `is_return`, `discount_amount`, `remarks`, `taxes_and_charges`, `net_total`,
	`total_taxes_and_charges` and `grand_total`, its items and its tax rows as the invoice holds them."""
	return {
		"supplier": invoice.get("supplier"),
		"bill_no": invoice.get("bill_no"),
		"bill_date": invoice.get("bill_date"),
		"posting_date": invoice.get("posting_date"),
		"due_date": invoice.get("due_date"),
		"currency": invoice.get("currency"),
		"is_return": invoice.get("is_return") or 0,
		"discount": invoice.get("discount_amount"),
		"remarks": invoice.get("remarks"),
		"tax_template": invoice.get("taxes_and_charges") or None,
		"net": invoice.get("net_total"),
		"vat": invoice.get("total_taxes_and_charges"),
		"gross": invoice.get("grand_total"),
		"items": [dict(item) for item in items],
		"tax_rows": [dict(row) for row in tax_rows],
	}


TEXTS = (
	*SENTENCES.values(),
	*(label for _key, label in (*FIELDS, *TOTALS)),
	ITEM_COUNT,
	TAX_ROW_COUNT,
	*LABELS_EXTRA.values(),
)
"""The English texts of the comparison, which the user interface translates; the label of a field of an item or a tax
row names the number of the row and is shown as it is."""
