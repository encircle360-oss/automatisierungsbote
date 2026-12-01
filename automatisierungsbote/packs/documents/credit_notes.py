"""A credit note: its sign comes from the type of the document, never from the sign that is printed (a credit note may
print its amounts positive and the receipt of its refund negative), and a credit note over a net amount of 0 that
refunds only the VAT and names the invoice before it proposes a change to that invoice: its tax case is reverse charge
by the seat of the issuer, not domestic VAT."""

from collections.abc import Mapping
from decimal import Decimal

from automatisierungsbote.packs.documents.fixed_rules import (
	DEFAULTS,
	Code,
	Decision,
	Effect,
	Parameters,
	Region,
	Unreadable,
	decimal,
	hold,
	region_of,
	reverse_charge_cases,
	seat_of,
	section,
	text,
)

DOCUMENT_SIGNS = {"invoice": 1, "receipt": 1, "credit_note": -1}
"""The sign of an amount by the type of the document that prints it."""
TOTALS = ("total_net", "total_vat", "total_gross")


def document_sign(document_type: str) -> int | None:
	"""The sign of the amounts of a document by its type; none for a type that books nothing or whose sign the type
	does not tell (a correction)."""
	return DOCUMENT_SIGNS.get(document_type.strip().lower())


def signed_amount(document_type: str, printed: object) -> Decimal | None:
	"""An amount with the sign of the type of the document: negative for a credit note, positive for an invoice or a
	receipt, whatever sign is printed. None if the type tells no sign or the amount is not read."""
	sign = document_sign(document_type)
	try:
		amount = decimal(printed)
	except Unreadable:
		return None
	return None if sign is None or amount is None else sign * abs(amount)


def sign_decision(reading: Mapping[str, object]) -> Decision:
	"""The sign of the document as a decision: fixed by the type, or held where the type tells none."""
	document_type = text(section(reading, "document"), "type")
	sign = document_sign(document_type)
	if sign is None:
		return hold(Code.DOCUMENT_TYPE_HAS_NO_SIGN, type=document_type or "none")
	return Decision(
		Code.CREDIT_NOTE_SIGN_FROM_TYPE, Effect.FIXED, detail={"type": document_type, "sign": str(sign)}
	)


def signed_totals(reading: Mapping[str, object]) -> dict[str, Decimal] | None:
	"""The totals of the document (net, VAT, gross) with the sign of its type; None if the type tells no sign or a
	total is not read."""
	document_type = text(section(reading, "document"), "type")
	found = {key: signed_amount(document_type, section(reading, "totals").get(key)) for key in TOTALS}
	signed = {key: value for key, value in found.items() if value is not None}
	return signed if len(signed) == len(TOTALS) else None


def vat_only_credit_note(reading: Mapping[str, object], params: Parameters = DEFAULTS) -> Decision | None:
	"""Whether the document is a credit note over a net amount of 0 that refunds only VAT: None if it is not. Then a
	proposal to change the tax case of the invoice it names to reverse charge by the seat of the issuer, or a hold
	where the invoice is not named, the amounts do not agree or the seat is not a foreign one."""
	document = section(reading, "document")
	if text(document, "type").lower() != "credit_note":
		return None
	totals = section(reading, "totals")
	try:
		net, vat, gross = (decimal(totals.get(key)) for key in TOTALS)
	except Unreadable:
		return hold(Code.AMOUNT_INCONSISTENT)
	if net != 0 or not vat:
		return None
	if gross is not None and abs(gross) != abs(vat):
		return hold(Code.AMOUNT_INCONSISTENT, total_vat=vat, total_gross=gross)
	invoice = text(document, "preceding_invoice_number")
	if not invoice:
		return hold(Code.VAT_REFUND_WITHOUT_REFERENCE)
	seat = seat_of(reading, params)
	if seat.conflict:
		return hold(Code.SEAT_UNCLEAR, vat_id=seat.vat_id, printed=seat.printed)
	region = region_of(seat.country, params)
	if not seat.country or region is Region.HOME:
		return hold(Code.VAT_REFUND_SEAT_NOT_FOREIGN, seat=seat.country or "none")
	choices = reverse_charge_cases(region)
	return Decision(
		Code.VAT_REFUND_CREDIT_NOTE,
		Effect.PROPOSE,
		choices[0] if len(choices) == 1 else None,
		choices,
		{"invoice": invoice, "vat": str(abs(vat)), "seat": seat.country},
	)
