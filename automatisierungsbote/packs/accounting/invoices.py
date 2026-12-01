"""The payment of exactly one open invoice: the row names the invoice and pays exactly what is outstanding."""

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from automatisierungsbote.packs.accounting.normalise import (
	invoice_numbers,
	is_unknown,
	normalise_amount,
	normalise_currency,
	normalise_iban,
	normalise_text,
	number_appears,
	same,
)
from automatisierungsbote.packs.accounting.records import BankRow, InvoiceKind, OpenInvoice
from automatisierungsbote.packs.accounting.results import (
	Code,
	Reason,
	Result,
	certain,
	not_applicable,
	not_certain,
	reason,
)
from automatisierungsbote.packs.accounting.shared import amount_of, currency_of, iban_of

TEXT_FIELDS = ("text", "reference", "end_to_end_reference")


@dataclass(frozen=True)
class InvoiceSettings:
	"""The patterns of the invoice numbers a row may name, per kind of invoice, as regular expressions. Without a
	pattern, an invoice of that kind is named when its number appears in the row as whole tokens."""

	sales_pattern: str | None = None
	purchase_pattern: str | None = None


def _number(invoice: OpenInvoice) -> str | None:
	number = normalise_text(invoice.number)
	return number.casefold() if number else None


def _fits_direction(invoice: OpenInvoice, amount: Decimal) -> bool:
	return (same(invoice.kind, InvoiceKind.SALES) and amount > 0) or (
		same(invoice.kind, InvoiceKind.PURCHASE) and amount < 0
	)


def _party_ibans(invoice: OpenInvoice) -> set[str]:
	ibans = invoice.party_ibans if isinstance(invoice.party_ibans, tuple | list) else ()
	return {iban for iban in (normalise_iban(item) for item in ibans) if iban is not None}


def _candidate(invoice: OpenInvoice, amount: Decimal, currency: str, iban: str | Reason) -> bool:
	"""Amount, currency, direction and party fit, without the number: a candidate, never certain."""
	return (
		normalise_amount(invoice.outstanding) == abs(amount)
		and normalise_currency(invoice.currency) == currency
		and _fits_direction(invoice, amount)
		and isinstance(iban, str)
		and iban in _party_ibans(invoice)
	)


def match_invoice_payment(
	row: BankRow, invoices: Iterable[OpenInvoice], settings: InvoiceSettings
) -> Result[OpenInvoice]:
	"""Whether a row pays exactly one open invoice of its company.

	Certain when exactly one invoice is named in the text or a reference (by the pattern of its kind, as whole
	tokens), its outstanding amount equals the amount exactly, the currency is the same, the direction fits the kind
	(a deposit pays a sales invoice, a withdrawal a purchase invoice). Whether the row's IBAN is one of the party's is
	named (`counterparty_iban_of_party`, `counterparty_iban_not_of_party`, or `counterparty_iban_not_checked` when it
	or the party's IBANs are unknown) but does not decide which invoice is paid: whether a payer the books do not know
	may be taken for the party is the part of the checks. Several numbers named, a partial payment or an overpayment
	are not certain. Amount and party without the number make a candidate only."""
	amount = amount_of(row)
	if isinstance(amount, Reason):
		return not_certain(amount)
	currency = currency_of(row)
	if isinstance(currency, Reason):
		return not_certain(currency)
	texts = tuple(getattr(row, name) for name in TEXT_FIELDS)
	if all(is_unknown(value) for value in texts):
		return not_certain(reason(Code.FIELD_UNKNOWN, field=",".join(TEXT_FIELDS)))
	patterns = {InvoiceKind.SALES: settings.sales_pattern, InvoiceKind.PURCHASE: settings.purchase_pattern}
	found: dict[InvoiceKind, tuple[str, ...]] = {}
	for kind, pattern in patterns.items():
		if pattern is None:
			continue
		numbers = invoice_numbers(pattern, *texts)
		if numbers.value is None:
			return not_certain(reason(Code.SETTING_INVALID, setting=f"{kind}_pattern"))
		found[kind] = numbers.value
	company_invoices = [invoice for invoice in invoices if same(invoice.company, row.company)]
	named = [invoice for invoice in company_invoices if _named(invoice, texts, patterns, found)]
	numbers_named = {number for numbers in found.values() for number in numbers}
	numbers_named |= {_number(invoice) for invoice in named}
	if len(numbers_named) > 1 or len(named) > 1:
		return not_certain(
			reason(Code.SEVERAL_INVOICES_NAMED, numbers=tuple(sorted(numbers_named))), candidates=tuple(named)
		)
	iban = iban_of(row)
	if not named:
		candidates = tuple(
			invoice for invoice in company_invoices if _candidate(invoice, amount, currency, iban)
		)
		if numbers_named:
			return not_certain(
				reason(Code.NAMED_INVOICE_NOT_OPEN, number=numbers_named.pop()), candidates=candidates
			)
		if candidates:
			return not_certain(reason(Code.INVOICE_NUMBER_NOT_FOUND), candidates=candidates)
		return not_applicable(reason(Code.NO_INVOICE_NAMED))
	return _check(named[0], row, amount, currency, iban)


def named_invoices(
	row: BankRow, invoices: Iterable[OpenInvoice], kind: InvoiceKind, pattern: str | None
) -> tuple[tuple[OpenInvoice, ...], tuple[str, ...]] | Reason:
	"""The open invoices of a kind that the row's texts name, by the pattern of the kind or, without one, by their
	whole number, and the numbers the pattern finds in the texts; a reason for a pattern that is not valid."""
	texts = tuple(getattr(row, name) for name in TEXT_FIELDS)
	found: tuple[str, ...] = ()
	if pattern is not None:
		numbers = invoice_numbers(pattern, *texts)
		if numbers.value is None:
			return reason(Code.SETTING_INVALID, setting=f"{kind}_pattern")
		found = numbers.value
	patterns = {item: (pattern if item is kind else None) for item in InvoiceKind}
	named = tuple(
		invoice
		for invoice in invoices
		if same(invoice.kind, kind) and _named(invoice, texts, patterns, {kind: found})
	)
	return named, found


def _named(
	invoice: OpenInvoice,
	texts: tuple[object, ...],
	patterns: dict[InvoiceKind, str | None],
	found: dict[InvoiceKind, tuple[str, ...]],
) -> bool:
	number = _number(invoice)
	kind = next((item for item in InvoiceKind if same(invoice.kind, item)), None)
	if number is None or kind is None:
		return False
	if patterns[kind] is not None:
		return number in found[kind]
	return any(number_appears(number, value) for value in texts)


def _check(
	invoice: OpenInvoice, row: BankRow, amount: Decimal, currency: str, iban: str | Reason
) -> Result[OpenInvoice]:
	failed: list[Reason] = []
	evidence = [reason(Code.INVOICE_NUMBER_FOUND, numbers=_number(invoice), kind=invoice.kind)]
	if not _fits_direction(invoice, amount):
		failed.append(reason(Code.DIRECTION_DOES_NOT_FIT, kind=invoice.kind, amount=amount))
	invoice_currency = normalise_currency(invoice.currency)
	if invoice_currency != currency:
		failed.append(reason(Code.CURRENCY_MISMATCH, row=currency, invoice=invoice_currency))
	outstanding = normalise_amount(invoice.outstanding)
	if outstanding is None or outstanding <= 0:
		failed.append(reason(Code.FIELD_INVALID, field="outstanding"))
	elif abs(amount) < outstanding:
		failed.append(reason(Code.PARTIAL_PAYMENT, amount=abs(amount), outstanding=outstanding))
	elif abs(amount) > outstanding:
		failed.append(reason(Code.OVERPAYMENT, amount=abs(amount), outstanding=outstanding))
	else:
		evidence.append(reason(Code.AMOUNT_EQUALS_OUTSTANDING, amount=outstanding))
	party_ibans = _party_ibans(invoice)
	if isinstance(iban, str) and party_ibans:
		known = iban in party_ibans
		code = Code.COUNTERPARTY_IBAN_OF_PARTY if known else Code.COUNTERPARTY_IBAN_NOT_OF_PARTY
		evidence.append(reason(code, party=invoice.party))
	elif isinstance(iban, Reason) and iban.code == Code.FIELD_INVALID:
		failed.append(iban)
	else:
		evidence.append(
			reason(
				Code.COUNTERPARTY_IBAN_NOT_CHECKED,
				field="party_ibans" if isinstance(iban, str) else "counterparty_iban",
			)
		)
	if failed:
		return not_certain(*evidence, *failed, candidates=(invoice,))
	return certain(invoice, *evidence)


def check_chosen_invoice(row: BankRow, invoice: OpenInvoice) -> Result[OpenInvoice]:
	"""Whether the row pays exactly this open invoice, which was chosen and not named by the row: the same checks of
	direction, currency, amount and payer as for a named invoice, without the evidence that the text names it."""
	amount, currency = amount_of(row), currency_of(row)
	if isinstance(amount, Reason):
		return not_certain(amount)
	if isinstance(currency, Reason):
		return not_certain(currency)
	result = _check(invoice, row, amount, currency, iban_of(row))
	reasons = tuple(item for item in result.reasons if item.code is not Code.INVOICE_NUMBER_FOUND)
	if result.certain:
		return certain(invoice, *reasons)
	return not_certain(*reasons, candidates=(invoice,))
