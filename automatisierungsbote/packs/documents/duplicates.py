"""A document that has been seen: the same seller and the same document number again, such as the copy of an invoice or
a refund receipt that prints the number of its credit note, is attached to the document that exists and is never booked
again. The seller is known by every key the reading gives (the supplier the master data name, the VAT ID, the tax number
and the name), so that a document that names the seller differently from the first one is still found; the number is
compared without case, blanks and punctuation. An invoice of a small amount that prints no number (`fixed_rules.small_amount`)
is known by its seller, its date and its gross total instead."""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from automatisierungsbote.packs.documents.fixed_rules import (
	Code,
	Decision,
	Effect,
	decimal_or_none,
	hold,
	section,
	small_amount,
	text,
)

INVOICE, CREDIT_NOTE = "invoice", "credit_note"
OPPOSED_TYPES = frozenset({INVOICE, CREDIT_NOTE})
"""The two types of document that both book something: one of them seen again under the number of the other is not
a copy and is held."""


@dataclass(frozen=True)
class SeenDocument:
	"""A document that has been seen before: the reference of the document it was attached to or booked as, the keys
	of its seller (`seller_keys`), its number as printed, its type, and its date and gross total where they are known."""

	ref: str
	sellers: frozenset[str]
	number: str
	document_type: str = ""
	day: date | None = None
	gross: Decimal | None = None


def _alphanumeric(value: str) -> str:
	return re.sub(r"[^0-9a-z]", "", value.casefold())


def number_key(number: str) -> str:
	"""A document number as it is compared: lower case, without blanks and punctuation."""
	return _alphanumeric(number)


def seller_keys(reading: Mapping[str, object], supplier: str = "") -> frozenset[str]:
	"""The keys by which a seller is known: the supplier of the master data, the VAT ID, the tax number and the name,
	each of those the reading gives."""
	seller = section(reading, "seller")
	keys = {
		"supplier": supplier.strip(),
		"vat_id": _alphanumeric(text(seller, "vat_id")),
		"tax_number": _alphanumeric(text(seller, "tax_number")),
		"name": _alphanumeric(text(seller, "name")),
	}
	return frozenset(f"{kind}:{key}" for kind, key in keys.items() if key)


def _day(value: str) -> date | None:
	try:
		return date.fromisoformat(value)
	except ValueError:
		return None


def find_duplicate(
	reading: Mapping[str, object],
	seen: Iterable[SeenDocument],
	supplier: str = "",
	own_ref: str = "",
) -> Decision:
	"""Whether the document has been seen: a document of one of the seller's keys with the same number, other than the
	document itself (`own_ref`). The first of them in the order given, which should be the oldest, is the one the
	document is attached to. An invoice seen again as a credit note, or the other way round, is held."""
	document = section(reading, "document")
	number = number_key(text(document, "number"))
	keys = seller_keys(reading, supplier)
	if number:
		matches = [
			each
			for each in seen
			if each.ref != own_ref and number_key(each.number) == number and keys & each.sellers
		]
	else:
		day, gross = (
			_day(text(document, "issue_date")),
			decimal_or_none(section(reading, "totals").get("total_gross")),
		)
		if not small_amount(reading) or day is None or gross is None:
			return Decision(Code.DUPLICATE_NOT_CHECKABLE, Effect.NONE)
		matches = [
			each
			for each in seen
			if each.ref != own_ref
			and keys & each.sellers
			and each.day == day
			and each.gross is not None
			and abs(each.gross) == abs(gross)
		]
	if not matches:
		return Decision(Code.NOT_A_DUPLICATE, Effect.NONE)
	first, kind = matches[0], text(document, "type")
	if {first.document_type, kind} == OPPOSED_TYPES:
		return hold(
			Code.DUPLICATE_TYPE_CONFLICT, existing=first.ref, existing_type=first.document_type, type=kind
		)
	return Decision(
		Code.DUPLICATE_DOCUMENT,
		Effect.ATTACH,
		detail={"attach_to": first.ref, "matches": str(len(matches))},
	)
