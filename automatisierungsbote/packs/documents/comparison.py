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


def invoice_differences(
	preview: Mapping[str, object], values: Mapping[str, object]
) -> tuple[FieldDifference, ...]:
	"""The fields in which the submitted invoice, as `values` (the fields of the invoice and its `items`), differs from
	the proposed one, in the order a person reads them."""
	found = [_difference(label, preview.get(key), values.get(key)) for key, label in FIELDS]
	totals = preview.get("expected") if isinstance(preview.get("expected"), Mapping) else {}
	found += [_difference(label, totals.get(key), values.get(key)) for key, label in TOTALS]  # type: ignore[union-attr]
	proposed = [item for item in preview.get("items") or () if isinstance(item, Mapping)]  # type: ignore[union-attr]
	submitted = [item for item in values.get("items") or () if isinstance(item, Mapping)]  # type: ignore[union-attr]
	found.append(_difference(ITEM_COUNT, len(proposed), len(submitted)))
	for number, (want, have) in enumerate(zip(proposed, submitted, strict=False), 1):
		found.append(
			_difference(f"Item {number}: account", want.get("expense_account"), have.get("expense_account"))
		)
		found.append(_difference(f"Item {number}: amount", want.get("amount"), have.get("amount")))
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


def values_of(invoice: Mapping[str, object], items: Sequence[Mapping[str, object]]) -> dict[str, object]:
	"""The fields of a purchase invoice as the comparison reads them: from `supplier`, `bill_no`, `bill_date`,
	`posting_date`, `due_date`, `currency`, `taxes_and_charges`, `net_total`, `total_taxes_and_charges` and
	`grand_total`, and its items with `expense_account` and `amount`."""
	return {
		"supplier": invoice.get("supplier"),
		"bill_no": invoice.get("bill_no"),
		"bill_date": invoice.get("bill_date"),
		"posting_date": invoice.get("posting_date"),
		"due_date": invoice.get("due_date"),
		"currency": invoice.get("currency"),
		"tax_template": invoice.get("taxes_and_charges") or None,
		"net": invoice.get("net_total"),
		"vat": invoice.get("total_taxes_and_charges"),
		"gross": invoice.get("grand_total"),
		"items": [
			{"expense_account": item.get("expense_account"), "amount": item.get("amount")} for item in items
		],
	}


TEXTS = (*SENTENCES.values(), *(label for _key, label in (*FIELDS, *TOTALS)), ITEM_COUNT)
"""The English texts of the comparison, which the user interface translates."""
