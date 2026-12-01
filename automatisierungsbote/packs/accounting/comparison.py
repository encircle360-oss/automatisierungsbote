"""The shadow comparison of the accounting pack: what a person did with a row, against the preview of a shadow
decision about it.

The site reads what became of the row into a `Settlement`: whether the row is cancelled, its unallocated amount, and
the submitted vouchers reconciled with it, each as a plain `Voucher`. `compare_settlement` reads nothing else:

- **pending** while no voucher is reconciled with the row (`row_not_reconciled`), also once the voucher it had is
  cancelled, because ERPNext takes a cancelled voucher off the row, or while part of the row is still unallocated
  (`row_partly_reconciled`);
- **agreed** (`voucher_agrees`) when the row is fully reconciled by exactly one voucher that is the voucher of the
  preview in substance;
- **disagreed** otherwise, with the first difference found and the voucher compared with: a cancelled row
  (`row_cancelled`, compared with the row), several vouchers (`several_vouchers`, with the first by name), a
  preview that proposed no voucher (`no_voucher_proposed`), another kind of voucher (`other_voucher_kind`), other
  accounts, amounts, parties or cost centers, another invoice or allocation, another posting date, or a preview whose
  voucher cannot be read (`field_invalid`).

In substance means what reaches the general ledger and the open items. For a Journal Entry: its lines by account,
side and amount, each line on its own, with lines of zero left out (for a payment to the tax office, the sum of each
account and side); the party of a line where the preview names one;
the cost center of a line where the preview names one; and the posting date. For a Payment Entry: its payment type,
the bank's ledger account and no deduction, the paid amount, the party, the invoices with an allocation, the same as
the preview's, or none for a payment on account, each allocation, and the posting date. Texts do not count: the remark, the reference and its date, and the voucher type
of a Journal Entry.

`same_booking` applies the same measure to two previews instead of a preview and a voucher a person posted: whether
the preview of a cross-check books what the preview of the rules books. A payment of an invoice and a payment to its
party that allocates exactly to that invoice are the same booking, as they are for a person's voucher; a preview that
names the proposal of the rules as its candidate stands for it."""

from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from automatisierungsbote.core.results import Agreement, Comparison, Reason
from automatisierungsbote.packs.accounting.candidates import PROPOSAL
from automatisierungsbote.packs.accounting.plans import JOURNAL_ENTRY, PAYMENT_ENTRY
from automatisierungsbote.packs.accounting.results import Code

BANK_TRANSACTION = "Bank Transaction"
BY_ACCOUNT = frozenset({"bank.tax_payment"})
"""The actions whose Journal Entry counts by the sum of each account and side: the parts of one tax on one account,
such as two months of value added tax, may be posted as one line or as several."""


@dataclass(frozen=True)
class VoucherLine:
	"""A line of a Journal Entry, or a deduction of a Payment Entry, in the account's currency."""

	account: str
	debit: Decimal
	credit: Decimal
	party_type: str | None = None
	party: str | None = None
	cost_center: str | None = None


@dataclass(frozen=True)
class InvoiceReference:
	"""What a Payment Entry allocates to one invoice."""

	doctype: str
	name: str
	allocated: Decimal


@dataclass(frozen=True)
class Voucher:
	"""A submitted voucher reconciled with a row: a Journal Entry with its lines, a Payment Entry with its party,
	amount, bank account, invoices and deductions, or another document with its type and name only."""

	doctype: str
	name: str
	posting_date: date | None
	lines: tuple[VoucherLine, ...] = ()
	payment_type: str | None = None
	party_type: str | None = None
	party: str | None = None
	paid_amount: Decimal | None = None
	bank_ledger_account: str | None = None
	references: tuple[InvoiceReference, ...] = ()
	deductions: tuple[VoucherLine, ...] = ()


@dataclass(frozen=True)
class Settlement:
	"""What became of a row: its name, whether it is cancelled, its unallocated amount (None where it cannot be read)
	and the submitted vouchers reconciled with it."""

	row: str
	cancelled: bool
	unallocated: Decimal | None
	vouchers: tuple[Voucher, ...]


type Difference = tuple[Code, str] | None


def _pending(code: Code) -> Comparison:
	return Comparison(Agreement.PENDING, Reason(code.value))


def _decided(agreement: Agreement, code: Code, compared: tuple[str, str], detail: str = "") -> Comparison:
	return Comparison(agreement, Reason(code.value, detail), compared)


def compare_settlement(preview: object, settlement: Settlement) -> Comparison:
	"""Whether what a person did with a row agrees with the voucher of the preview, or cannot be told yet."""
	if settlement.cancelled:
		return _decided(Agreement.DISAGREED, Code.ROW_CANCELLED, (BANK_TRANSACTION, settlement.row))
	if not settlement.vouchers:
		return _pending(Code.ROW_NOT_RECONCILED)
	if settlement.unallocated is None or settlement.unallocated != 0:
		return _pending(Code.ROW_PARTLY_RECONCILED)
	vouchers = sorted(settlement.vouchers, key=lambda item: (item.doctype, item.name))
	first = vouchers[0]
	compared = (first.doctype, first.name)
	if len(vouchers) > 1:
		return _decided(Agreement.DISAGREED, Code.SEVERAL_VOUCHERS, compared, str(len(vouchers)))
	proposed = preview.get("voucher") if isinstance(preview, Mapping) else None
	if not isinstance(proposed, Mapping):
		return _decided(Agreement.DISAGREED, Code.NO_VOUCHER_PROPOSED, compared)
	difference = _difference(proposed, first, preview.get("action"))
	if difference is None:
		return _decided(Agreement.AGREED, Code.VOUCHER_AGREES, compared)
	return _decided(Agreement.DISAGREED, difference[0], compared, difference[1])


def _difference(proposed: Mapping[str, object], voucher: Voucher, action: object = None) -> Difference:
	kind = proposed.get("doctype")
	if kind == JOURNAL_ENTRY:
		return _journal_difference(proposed, voucher, action in BY_ACCOUNT)
	if kind == PAYMENT_ENTRY:
		return _payment_difference(proposed, voucher)
	return Code.FIELD_INVALID, "doctype"


def _date_difference(proposed: Mapping[str, object], voucher: Voucher) -> Difference:
	if voucher.posting_date != proposed.get("posting_date"):
		return Code.OTHER_DATE, str(voucher.posting_date)
	return None


def _optional_text(value: object) -> str | None:
	if value is None or value == "":
		return None
	if not isinstance(value, str):
		raise ValueError(value)
	return value


def _exact(value: object) -> Decimal:
	if not isinstance(value, Decimal) or not value.is_finite() or value < 0:
		raise ValueError(value)
	return value


def _proposed_lines(lines: object) -> tuple[VoucherLine, ...] | None:
	"""The lines of the preview's Journal Entry, or None when one cannot be read."""
	if not isinstance(lines, list | tuple):
		return None
	found = []
	for line in lines:
		if not isinstance(line, Mapping) or not isinstance(line.get("account"), str):
			return None
		try:
			found.append(
				VoucherLine(
					line["account"],
					_exact(line.get("debit")),
					_exact(line.get("credit")),
					_optional_text(line.get("party_type")),
					_optional_text(line.get("party")),
					_optional_text(line.get("cost_center")),
				)
			)
		except ValueError:
			return None
	return tuple(found)


def _posted(lines: tuple[VoucherLine, ...]) -> tuple[VoucherLine, ...]:
	return tuple(line for line in lines if line.debit or line.credit)


def _amounts(line: VoucherLine) -> tuple[str, Decimal, Decimal]:
	return line.account, line.debit, line.credit


def _named_within(
	proposed: tuple[VoucherLine, ...],
	posted: tuple[VoucherLine, ...],
	named: Callable[[VoucherLine], object],
) -> bool:
	"""Whether every line of the preview that names something (its party, its cost center) has a posted line of the
	same account and amounts that names the same."""
	wanted = Counter((_amounts(line), named(line)) for line in proposed if named(line) is not None)
	found = Counter((_amounts(line), named(line)) for line in posted)
	return all(found[key] >= count for key, count in wanted.items())


def _party(line: VoucherLine) -> tuple[str, str] | None:
	return (line.party_type or "", line.party) if line.party else None


def _cost_center(line: VoucherLine) -> str | None:
	return line.cost_center


def _sums(lines: tuple[VoucherLine, ...]) -> Counter:
	"""The debits and the credits of the lines, added up by account."""
	found: Counter = Counter()
	for line in lines:
		found[(line.account, "debit")] += line.debit
		found[(line.account, "credit")] += line.credit
	return +found


def _journal_difference(
	proposed: Mapping[str, object], voucher: Voucher, by_account: bool = False
) -> Difference:
	if voucher.doctype != JOURNAL_ENTRY:
		return Code.OTHER_VOUCHER_KIND, voucher.doctype
	lines = _proposed_lines(proposed.get("lines"))
	if lines is None:
		return Code.FIELD_INVALID, "lines"
	wanted, posted = _posted(lines), _posted(voucher.lines)
	if {line.account for line in wanted} != {line.account for line in posted}:
		return Code.OTHER_ACCOUNTS, ", ".join(sorted({line.account for line in posted}))
	if by_account:
		if _sums(wanted) != _sums(posted):
			return Code.OTHER_AMOUNTS, ""
	elif Counter(_amounts(line) for line in wanted) != Counter(_amounts(line) for line in posted):
		return Code.OTHER_AMOUNTS, ""
	if not _named_within(wanted, posted, _party):
		return Code.OTHER_PARTY, ""
	if not _named_within(wanted, posted, _cost_center):
		return Code.OTHER_COST_CENTER, ""
	return _date_difference(proposed, voucher)


def _payment_difference(proposed: Mapping[str, object], voucher: Voucher) -> Difference:
	if voucher.doctype != PAYMENT_ENTRY or voucher.payment_type != proposed.get("payment_type"):
		return Code.OTHER_VOUCHER_KIND, f"{voucher.doctype} {voucher.payment_type or ''}".strip()
	if voucher.bank_ledger_account != proposed.get("bank_ledger_account") or _posted(voucher.deductions):
		return Code.OTHER_ACCOUNTS, voucher.bank_ledger_account or ""
	if voucher.paid_amount != proposed.get("paid_amount"):
		return Code.OTHER_AMOUNTS, str(voucher.paid_amount)
	if (voucher.party_type, voucher.party) != (proposed.get("party_type"), proposed.get("party")):
		return Code.OTHER_PARTY, voucher.party or ""
	wanted = _proposed_references(proposed)
	if wanted is None:
		return Code.FIELD_INVALID, "references"
	allocated = sorted(
		(item for item in voucher.references if item.allocated), key=lambda item: (item.doctype, item.name)
	)
	if [(item.doctype, item.name) for item in allocated] != [(item.doctype, item.name) for item in wanted]:
		return Code.OTHER_INVOICE, ", ".join(item.name for item in allocated)
	for posted, item in zip(allocated, wanted, strict=True):
		if posted.allocated != item.allocated:
			return Code.OTHER_ALLOCATION, str(posted.allocated)
	return _date_difference(proposed, voucher)


def _proposed_references(proposed: Mapping[str, object]) -> list[InvoiceReference] | None:
	"""The invoices the preview's Payment Entry allocates to, sorted: its list of references, none for a payment on
	account, or the one invoice of the payment of an invoice; None when one cannot be read."""
	references = proposed.get("references")
	if references is None:
		items: object = [
			{
				"invoice_doctype": proposed.get("invoice_doctype"),
				"invoice": proposed.get("invoice"),
				"allocated_amount": proposed.get("allocated_amount"),
			}
		]
	else:
		items = references
	if not isinstance(items, list | tuple):
		return None
	found = []
	for item in items:
		if (
			not isinstance(item, Mapping)
			or not isinstance(item.get("invoice_doctype"), str)
			or not isinstance(item.get("invoice"), str)
		):
			return None
		try:
			found.append(
				InvoiceReference(
					item["invoice_doctype"], item["invoice"], _exact(item.get("allocated_amount"))
				)
			)
		except ValueError:
			return None
	return sorted(found, key=lambda item: (item.doctype, item.name))


def _voucher_of(preview: Mapping[str, object]) -> Voucher | None:
	"""The voucher of a preview read as a voucher that was posted, or None when it cannot be read."""
	kind, posting = preview.get("doctype"), preview.get("posting_date")
	if kind == JOURNAL_ENTRY:
		lines = _proposed_lines(preview.get("lines"))
		return None if lines is None else Voucher(kind, "", posting, lines=lines)  # type: ignore[arg-type]
	if kind == PAYMENT_ENTRY:
		references, paid = _proposed_references(preview), preview.get("paid_amount")
		if references is None or not isinstance(paid, Decimal):
			return None
		return Voucher(
			kind,  # type: ignore[arg-type]
			"",
			posting,  # type: ignore[arg-type]
			payment_type=preview.get("payment_type"),  # type: ignore[arg-type]
			party_type=preview.get("party_type"),  # type: ignore[arg-type]
			party=preview.get("party"),  # type: ignore[arg-type]
			paid_amount=paid,
			bank_ledger_account=preview.get("bank_ledger_account"),  # type: ignore[arg-type]
			references=tuple(references),
		)
	return None


def same_booking(proposed: object, other: object) -> bool:
	"""Whether the preview `other` books what the preview `proposed` books, in substance as `compare_settlement`
	reads it, or names the proposal as its candidate. A preview without a voucher, or whose voucher cannot be read,
	books nothing the same."""
	if not isinstance(proposed, Mapping) or not isinstance(other, Mapping):
		return False
	wanted, made = proposed.get("voucher"), other.get("voucher")
	if not isinstance(wanted, Mapping):
		return False
	candidate = other.get("candidate")
	if isinstance(candidate, Mapping) and candidate.get("type") == PROPOSAL:
		return True
	if not isinstance(made, Mapping):
		return False
	voucher = _voucher_of(made)
	return voucher is not None and _difference(wanted, voucher, proposed.get("action")) is None
