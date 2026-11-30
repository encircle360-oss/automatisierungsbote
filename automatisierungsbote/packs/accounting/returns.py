"""Returned direct debits: a collection of the company that the customer's bank sent back, which the company's bank
debits again, often together with its return fee in one row.

Whether the customer's invoice is open again cannot be read from the row: the receipt of the collection may have been
posted against the invoice, or onto a clearing account, or not at all yet, and nothing on the row names that voucher
for certain. So a return is only ever proposed. The text of a return names the amount of the collection as the
original amount (`OAMT`, or `ORG.BETR.` in German statements) and the fee as the compensation amount (`COAM`, or
`ENTG`); only when both add up to the row's amount
exactly is the split known, and the proposal posts the collection to the clearing account the rule names and the fee
to the fee expense account. Otherwise the row is recognised as a return and left to a person."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from automatisierungsbote.packs.accounting.fixed import account_allowed, basics
from automatisierungsbote.packs.accounting.records import BankRow
from automatisierungsbote.packs.accounting.results import (
	Code,
	Posting,
	PostingLine,
	Reason,
	Result,
	Role,
	Side,
	certain,
	not_certain,
	reason,
)
from automatisierungsbote.packs.accounting.settings import AccountInfo

ORIGINAL, COMPENSATION = ("OAMT", "ORG.BETR."), ("COAM", "ENTG")
"""The tags of the original amount and of the fee, as SEPA writes them and as German statements write them."""
# An amount as the tags write it, with a decimal comma or point and no separator of thousands, which would be ambiguous.
AMOUNT = r"(\d{1,12}(?:[.,]\d{1,2})?)"


@dataclass(frozen=True)
class ReturnAmounts:
	original: Decimal
	fee: Decimal


def tagged_amount(tag: str, text: object) -> Decimal | None:
	"""The amount after a tag of the text, such as `OAMT+12,50`; None when the tag is missing, written twice with
	different amounts, or followed by something that is no plain amount."""
	if not isinstance(text, str):
		return None
	pattern = re.compile(rf"(?:^|\s){re.escape(tag)}[+:]\s?(\S*)")
	values = set()
	for match in pattern.finditer(text):
		found = re.fullmatch(AMOUNT, match[1])
		if found is None:
			return None
		values.add(Decimal(found[1].replace(",", ".")))
	return values.pop() if len(values) == 1 else None


def _amount_of(tags: tuple[str, ...], text: str) -> Decimal | None:
	"""The one amount the tags present in the text name; None when none is present, one cannot be read or two name
	different amounts."""
	present = [tag for tag in tags if re.search(rf"(?:^|\s){re.escape(tag)}[+:]", text)]
	values = {tagged_amount(tag, text) for tag in present}
	return values.pop() if len(values) == 1 else None


def return_amounts(text: object) -> ReturnAmounts | None:
	"""The amount of the collection and the fee as the text names them; a text without a compensation amount has no
	fee. None without an original amount."""
	if not isinstance(text, str):
		return None
	original = _amount_of(ORIGINAL, text)
	if original is None:
		return None
	has_fee = any(re.search(rf"(?:^|\s){re.escape(tag)}[+:]", text) for tag in COMPENSATION)
	fee = _amount_of(COMPENSATION, text) if has_fee else Decimal(0)
	return None if fee is None else ReturnAmounts(original, fee)


def classify_return(
	row: BankRow,
	account: object,
	accounts: Mapping[str, AccountInfo],
	company: object,
	bank_ledger: object = None,
) -> Result[Posting]:
	"""The proposal for a returned direct debit: the collection debited to the clearing account, the fee to the fee
	expense account and the row's amount credited to the bank. Never more than a proposal; not certain while the
	split is not known, no clearing account is chosen or it is one the rule may not post to."""
	found = basics(row)
	if isinstance(found, Reason):
		return not_certain(reason(Code.DIRECT_DEBIT_RETURN), found)
	amount, currency, posting_date = found
	if amount > 0:
		return not_certain(
			reason(Code.DIRECT_DEBIT_RETURN), reason(Code.DIRECTION_DOES_NOT_FIT, kind="return")
		)
	value = abs(amount)
	split = return_amounts(row.text)
	if split is None:
		return not_certain(reason(Code.DIRECT_DEBIT_RETURN), reason(Code.RETURN_AMOUNTS_UNKNOWN))
	evidence = reason(Code.DIRECT_DEBIT_RETURN, original=split.original, fee=split.fee)
	if split.original + split.fee != value or split.original <= 0:
		return not_certain(
			evidence,
			reason(Code.RETURN_AMOUNTS_DIFFER, original=split.original, fee=split.fee, amount=value),
		)
	name = account if isinstance(account, str) and account.strip() else None
	if name is None:
		return not_certain(evidence, reason(Code.RETURN_ACCOUNT_NOT_SET))
	permitted = account_allowed(name, accounts.get(name), company, bank_ledger)
	if not permitted.certain:
		return not_certain(evidence, *permitted.reasons)
	lines = [PostingLine(Role.ACCOUNT, Side.DEBIT, split.original, qualifier=name)]
	if split.fee:
		lines.append(PostingLine(Role.FEE_EXPENSE, Side.DEBIT, split.fee))
	lines.append(PostingLine(Role.BANK, Side.CREDIT, value, qualifier=row.account))
	posting = Posting(posting_date, currency, tuple(lines), proposal_only=True)  # type: ignore[arg-type]
	return certain(posting, evidence, *permitted.reasons, reason(Code.PROPOSAL_ONLY))
