"""What the earlier bookings of a supplier say about a new document, pure: the lines booked strictly before a date,
the account most of them went to, the tax case of the latest, whether the supplier's documents are split over
several accounts, and the master data a document prints that the supplier lacks.

A line is the unit, not a document: a document of three lines is three lines of history. The majority account is
the account of at least `share` of the earlier lines, with at least `min_lines` earlier lines (two thirds and two by
default, both named parameters; a share of one half or less could name two accounts and is refused). The latest tax
case is that of the latest earlier day; documents of that day with different cases leave it open (None) instead of
choosing one. A supplier is split over accounts when any earlier document has lines on more than one account.

The master data proposals are values only: the pack never creates or changes a Supplier or a Bank Account, because
that can start a confirmation of the VAT ID outside the site. A person decides whether a proposal is entered."""

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from fractions import Fraction

from automatisierungsbote.packs.accounting.normalise import normalise_iban
from automatisierungsbote.packs.documents.supplier import (
	SupplierReading,
	SupplierRecord,
	normalise_account_number,
	normalise_vat_id,
)

NO_TAX = "none"
"""The tax case of a document without a tax template, as opposed to None, which is not determined."""
MAJORITY_SHARE = Fraction(2, 3)
MIN_EARLIER_LINES = 2
VAT_ID_FIELD, IBAN_FIELD, ACCOUNT_NUMBER_FIELD = "tax_id", "iban", "bank_account_no"
"""The fields a proposal is for: the VAT ID of the Supplier, the IBAN and the account number of a Bank Account."""


@dataclass(frozen=True)
class HistoryLine:
	"""A line of an earlier document of the supplier: its document, the date it counts from, the account it was
	booked to, the tax case of its document (the name of its tax template), its text, its net amount and the item tax
	template it was booked with."""

	document: str
	posted: date
	account: str
	tax_case: str
	text: str = ""
	net: Decimal | None = None
	item_tax_template: str = ""


@dataclass(frozen=True)
class Majority:
	"""The majority account, with the lines on it and all earlier lines."""

	account: str
	lines: int
	total: int


@dataclass(frozen=True)
class HistorySummary:
	"""What the earlier lines say: how many there are, their lines per account (most first, then by name), the
	majority account if there is one, the latest tax case if it is clear, and whether the supplier is split."""

	earlier_lines: int
	accounts: tuple[tuple[str, int], ...]
	majority: Majority | None
	latest_tax_case: str | None
	split_over_accounts: bool

	def is_majority(self, account: str) -> bool:
		"""Whether the account is the majority account."""
		return self.majority is not None and self.majority.account == account


@dataclass(frozen=True)
class MasterDataProposal:
	"""A value the document prints and the master data of the supplier lack, as a proposal for `field`."""

	supplier: str
	field: str
	value: str


def earlier_lines(lines: Iterable[HistoryLine], before: date) -> tuple[HistoryLine, ...]:
	"""The lines dated strictly before the date, in order of date and document; the lines of one document keep
	their order."""
	return tuple(
		sorted(
			(line for line in lines if line.posted < before), key=lambda line: (line.posted, line.document)
		)
	)


def _check(share: Fraction, min_lines: int) -> None:
	if not Fraction(1, 2) < share <= 1:
		raise ValueError("the share of the majority must be above one half and at most one")
	if min_lines < 1:
		raise ValueError("the least number of earlier lines must be at least one")


def _majority(counts: Counter, total: int, share: Fraction, min_lines: int) -> Majority | None:
	if total < min_lines:
		return None
	account, count = max(counts.items(), key=lambda item: (item[1], item[0]))
	return Majority(account, count, total) if Fraction(count, total) >= share else None


def majority_account(
	lines: Iterable[HistoryLine],
	before: date,
	*,
	share: Fraction = MAJORITY_SHARE,
	min_lines: int = MIN_EARLIER_LINES,
) -> Majority | None:
	"""The account of at least `share` of the lines before the date, given at least `min_lines` such lines."""
	_check(share, min_lines)
	earlier = earlier_lines(lines, before)
	return _majority(Counter(line.account for line in earlier), len(earlier), share, min_lines)


def _latest_tax_case(earlier: Sequence[HistoryLine]) -> str | None:
	if not earlier:
		return None
	cases = {line.tax_case for line in earlier if line.posted == earlier[-1].posted}
	return cases.pop() if len(cases) == 1 else None


def latest_tax_case(lines: Iterable[HistoryLine], before: date) -> str | None:
	"""The tax case of the latest earlier day; None without an earlier line and where that day's documents differ."""
	return _latest_tax_case(earlier_lines(lines, before))


def _split(earlier: Iterable[HistoryLine]) -> bool:
	accounts: dict[str, set[str]] = defaultdict(set)
	for line in earlier:
		accounts[line.document].add(line.account)
	return any(len(found) > 1 for found in accounts.values())


def split_over_accounts(lines: Iterable[HistoryLine], before: date) -> bool:
	"""Whether an earlier document of the supplier has lines on more than one account."""
	return _split(earlier_lines(lines, before))


def summarise(
	lines: Iterable[HistoryLine],
	before: date,
	*,
	share: Fraction = MAJORITY_SHARE,
	min_lines: int = MIN_EARLIER_LINES,
) -> HistorySummary:
	"""Everything the earlier lines say, read once."""
	_check(share, min_lines)
	earlier = earlier_lines(lines, before)
	counts = Counter(line.account for line in earlier)
	return HistorySummary(
		len(earlier),
		tuple(sorted(counts.items(), key=lambda item: (-item[1], item[0]))),
		_majority(counts, len(earlier), share, min_lines),
		_latest_tax_case(earlier),
		_split(earlier),
	)


def master_data_proposals(
	supplier: SupplierRecord, reading: SupplierReading, suppliers: Sequence[SupplierRecord] = ()
) -> tuple[MasterDataProposal, ...]:
	"""What the reading prints and the supplier lacks: its VAT ID, where the supplier has none and the reading prints
	exactly one that no other supplier carries; and each printed account number the supplier does not have and no
	other supplier carries, as an IBAN where its check digits are right and as an account number otherwise."""
	others = [other for other in suppliers if other.name != supplier.name]
	proposals = []
	printed = dict.fromkeys(found for value in reading.vat_ids if (found := normalise_vat_id(value)))
	taken = {normalise_vat_id(other.vat_id) for other in others}
	if not supplier.vat_id and len(printed) == 1 and not printed.keys() & taken:
		proposals.append(MasterDataProposal(supplier.name, VAT_ID_FIELD, next(iter(printed))))
	known = {normalise_account_number(number) for number in supplier.account_numbers}
	known |= {normalise_account_number(number) for other in others for number in other.account_numbers}
	for value in dict.fromkeys(normalise_account_number(value) for value in reading.account_numbers):
		if value is not None and value not in known:
			field = IBAN_FIELD if normalise_iban(value) else ACCOUNT_NUMBER_FIELD
			proposals.append(MasterDataProposal(supplier.name, field, value))
	return tuple(proposals)
