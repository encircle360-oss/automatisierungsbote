"""The facts of a settled choice among candidates, without Frappe: what the model's answer books, and whether the
text and the amount of the row bear it out. The conditions of the starter rules for the classes of a choice test them
(`starter` of the action `bank.candidate_choice`); the template `bank.candidate_choice` declares them, and the engine
derives them once the answer is settled (`PromptTemplate.derive`).

- `choice_kind`: what the chosen candidate books, one of `KINDS`. An invoice is one invoice; the proposal of the rules
  is read by what it books. A party, however it was listed, is a party on account. An account is an account without
  a party, unless the company names it a transfer between own accounts, payroll or tax (`account_kinds`), or the row
  comes from an own account, which makes a posting a transfer. `none` is the answer none, an option the list does not
  have and an entry the build cannot use.
- `choice_matches_proposal`: the chosen candidate is what the rules proposed, read from the readable line of the
  proposal in the list.
- `invoice_number_in_text`: a number of the chosen invoice (its number, the name of its document, the number of the
  original of an opening invoice), written as the list writes numbers (`candidates.key`, at least
  `MIN_NUMBER_LENGTH` characters), occurs in the description or in the reference of the row; each field on its own,
  so that no number is made up of the end of one and the start of the other. `invoice_numbers_in_text` counts the
  invoices of the list whose number does.
- `amount_exact`: the amount of the row, without its sign, is the open amount of the chosen invoice to the cent.
- `first_candidate`: the chosen candidate is candidate 1.

Nothing here reads what the text asks for: every fact is computed from the candidates the code listed and the fields of
the row, so an instruction in the text of a row changes none of them."""

import json
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation

from automatisierungsbote.core.registry import Fact, FactType
from automatisierungsbote.packs.accounting.actions.candidate_choice import (
	ACCOUNT,
	CHOICE,
	INVOICE,
	PARTY,
	PROPOSAL_KIND,
	booked_account,
	booked_party,
	kind_of,
)
from automatisierungsbote.packs.accounting.candidates import (
	MIN_NUMBER_LENGTH,
	NONE,
	candidate_of,
	entries_of,
	key,
)
from automatisierungsbote.packs.accounting.settings import (
	CASH_TYPES,
	TAX_TYPE,
	AccountInfo,
	BankPostingSettings,
)

SINGLE_INVOICE, SEVERAL_INVOICES = "single_invoice", "several_invoices"
PARTY_ON_ACCOUNT, ACCOUNT_WITHOUT_PARTY = "party", "account"
TRANSFER, PAYROLL, TAX = "transfer", "payroll", "tax"
KINDS = (
	SINGLE_INVOICE,
	SEVERAL_INVOICES,
	PARTY_ON_ACCOUNT,
	ACCOUNT_WITHOUT_PARTY,
	TRANSFER,
	PAYROLL,
	TAX,
	NONE,
)
"""What a choice books, as the fact `choice_kind` names it."""
ACCOUNT_KINDS = (TRANSFER, PAYROLL, TAX)
"""The kinds the company can give an account (`account_kinds`), the weakest first."""
NET_WAGES = "net_wages"
"""The role of the liability account of net wages in the settings; every other liability is taxes and duties, such as
wage tax and social security."""
ACCOUNT_KINDS_FACT = "candidate_account_kinds"

KIND_LABELS = (
	(SINGLE_INVOICE, "One invoice"),
	(SEVERAL_INVOICES, "Several invoices"),
	(PARTY_ON_ACCOUNT, "A party on account"),
	(ACCOUNT_WITHOUT_PARTY, "An account without a party"),
	(TRANSFER, "A transfer between own accounts"),
	(PAYROLL, "Payroll"),
	(TAX, "Tax or other duties"),
	(NONE, "No booking"),
)
FACTS = (
	Fact("choice_kind", FactType.CODE, "Kind of the chosen candidate", choices=KIND_LABELS),
	Fact("choice_matches_proposal", FactType.BOOLEAN, "Chosen candidate books what the rules proposed"),
	Fact("invoice_number_in_text", FactType.BOOLEAN, "Number of the chosen invoice is in the text"),
	Fact("invoice_numbers_in_text", FactType.NUMBER, "Invoices of the list whose number is in the text"),
	Fact("amount_exact", FactType.BOOLEAN, "Amount of the row is the open amount of the chosen invoice"),
	Fact("first_candidate", FactType.BOOLEAN, "Chosen candidate is candidate 1"),
)
"""The facts derived from a settled choice, with their English labels."""
ACCOUNT_KINDS_PROVIDED = Fact(
	ACCOUNT_KINDS_FACT, FactType.TEXT, "Kinds of the accounts the candidates post to"
)
"""The fact of the candidate provider that says what the company calls each account of its candidates: the JSON text
of an object by account name, with one of `ACCOUNT_KINDS`."""

TEXT_FIELDS = ("description", "reference")
"""The fields of the row whose text may carry the number of an invoice."""
AGAINST = " against "
PAYMENT_PREFIXES = ("payment to ", "receipt from ")
POSTING_PREFIX = "posting "
RANK = {kind: rank for rank, kind in enumerate(ACCOUNT_KINDS)}


def kinds_text(kinds: Mapping[str, str]) -> str:
	"""The kinds of accounts as the JSON text of the fact."""
	return json.dumps(dict(sorted(kinds.items())), ensure_ascii=False, separators=(",", ":"))


def account_kinds(settings: BankPostingSettings | None, infos: Mapping[str, AccountInfo]) -> dict[str, str]:
	"""What the company calls each account, by name: the transit account and the Bank and Cash accounts a transfer
	between own accounts; the liability account of net wages payroll; every other liability account of the settings
	and every account of type Tax tax. An account that is more than one is the strongest, tax before payroll before
	transfer; accounts that are none are left out and are accounts without a party."""
	found: dict[str, str] = {}

	def name(account: str, kind: str) -> None:
		if account not in found or RANK[kind] > RANK[found[account]]:
			found[account] = kind

	if settings is not None:
		if settings.transit_account:
			name(settings.transit_account, TRANSFER)
		for item in settings.liability_accounts:
			name(item.account, PAYROLL if item.role == NET_WAGES else TAX)
	for account, info in infos.items():
		if info.account_type in CASH_TYPES:
			name(account, TRANSFER)
		elif info.account_type == TAX_TYPE:
			name(account, TAX)
	return found


def _named_kinds(facts: Mapping[str, object]) -> Mapping[str, str]:
	text = facts.get(ACCOUNT_KINDS_FACT)
	try:
		found = json.loads(text) if isinstance(text, str) else None
	except ValueError:
		return {}
	if not isinstance(found, dict):
		return {}
	return {
		str(account): kind
		for account, kind in found.items()
		if isinstance(kind, str) and kind in ACCOUNT_KINDS
	}


def _documents(booking: str) -> list[str]:
	"""The documents of the invoices a payment of the readable line of a proposal is against."""
	head, found, tail = booking.partition(f",{AGAINST}")
	if not found or not head.startswith(PAYMENT_PREFIXES):
		return []
	return [item.strip() for item in tail.split(", ") if item.strip()]


def _posted(booking: str) -> list[str]:
	"""The accounts a posting of the readable line of a proposal debits and credits."""
	if not booking.startswith(POSTING_PREFIX):
		return []
	debit, _against, credit = booking.removeprefix(POSTING_PREFIX).partition(AGAINST)
	return [item.strip() for item in f"{debit}, {credit}".split(", ") if item.strip()]


def _pays_party(booking: str, party_type: str, party: str) -> bool:
	"""Whether the line is a payment to or from that party that names no invoice."""
	head, against, _documents_named = booking.partition(f",{AGAINST}")
	starts = (f"{prefix}{party_type} {party}" for prefix in PAYMENT_PREFIXES)
	return not against and any(head == start or head.startswith(f"{start},") for start in starts)


def _proposal_kind(entry: Mapping[str, object]) -> str:
	booking = str(entry.get("booking") or "")
	documents = _documents(booking)
	if documents:
		return SEVERAL_INVOICES if len(documents) > 1 else SINGLE_INVOICE
	if booking.startswith(PAYMENT_PREFIXES):
		return PARTY_ON_ACCOUNT
	return ACCOUNT_WITHOUT_PARTY if _posted(booking) else NONE


def choice_kind(facts: Mapping[str, object], entry: object) -> str:
	"""What an entry of the list books, as the fact `choice_kind` names it; `none` for no entry and for an entry the
	build cannot use."""
	kind = kind_of(entry)
	if kind == INVOICE:
		return SINGLE_INVOICE
	if kind == PARTY:
		return PARTY_ON_ACCOUNT
	if kind == ACCOUNT:
		named = _named_kinds(facts).get(str(booked_account(entry)))  # type: ignore[arg-type]
		if named is not None:
			return named
		return TRANSFER if facts.get("counterparty_is_own_account") is True else ACCOUNT_WITHOUT_PARTY
	if kind == PROPOSAL_KIND:
		return _proposal_kind(entry)  # type: ignore[arg-type]
	return NONE


def _proposal(facts: Mapping[str, object]) -> Mapping[str, object] | None:
	return next((item for item in entries_of(facts) if item.get("type") == "rule_engine_proposal"), None)


def _matches(facts: Mapping[str, object], entry: Mapping[str, object] | None) -> bool:
	"""Whether the chosen entry books what the proposal of the rules in the list books."""
	proposal = _proposal(facts)
	kind = kind_of(entry)
	if proposal is None or entry is None or kind is None:
		return False
	if kind == PROPOSAL_KIND:
		return True
	booking = str(proposal.get("booking") or "")
	if kind == INVOICE:
		return str(entry["document"]) in _documents(booking)
	if kind == PARTY:
		party_type, party = booked_party(entry)  # type: ignore[misc]
		return _pays_party(booking, party_type, party)
	return str(booked_account(entry)) in _posted(booking)


def _original(text: object) -> str:
	"""The number an opening invoice's text starts with, as `candidates.InvoiceRecord.original_number` reads it."""
	first = str(text or "").split(" ")[0]
	return first if any(character.isdigit() for character in first) else ""


def _numbers(entry: Mapping[str, object]) -> set[str]:
	found = {
		key(str(entry.get("invoice") or "")),
		key(str(entry.get("document") or "")),
		key(_original(entry.get("text"))),
	}
	return {item for item in found if len(item) >= MIN_NUMBER_LENGTH}


def _fields(facts: Mapping[str, object]) -> list[str]:
	return [key(value) for name in TEXT_FIELDS if isinstance(value := facts.get(name), str)]


def _in_text(entry: Mapping[str, object], fields: list[str]) -> bool:
	return any(number in field for number in _numbers(entry) for field in fields)


def _exact(facts: Mapping[str, object], entry: Mapping[str, object]) -> bool:
	amount = facts.get("amount")
	if not isinstance(amount, Decimal) or not amount.is_finite():
		return False
	try:
		open_amount = Decimal(str(entry.get("outstanding") or entry.get("gross")))
	except InvalidOperation:
		return False
	return open_amount.is_finite() and abs(amount) == open_amount


def derive(facts: Mapping[str, object], answer_as: str) -> dict[str, object]:
	"""The facts of `FACTS` from the facts of the case with the settled answer under `answer_as`; none for facts
	without a text under that name."""
	answer = facts.get(answer_as)
	if not isinstance(answer, str):
		return {}
	entry = None if answer == NONE else candidate_of(facts, answer)
	invoice = kind_of(entry) == INVOICE
	fields = _fields(facts)
	named = sum(1 for item in entries_of(facts) if kind_of(item) == INVOICE and _in_text(item, fields))
	return {
		"choice_kind": choice_kind(facts, entry),
		"choice_matches_proposal": _matches(facts, entry),
		"invoice_number_in_text": invoice and _in_text(entry, fields),  # type: ignore[arg-type]
		"invoice_numbers_in_text": Decimal(named),
		"amount_exact": invoice and _exact(facts, entry),  # type: ignore[arg-type]
		"first_candidate": entry is not None and str(entry.get("n")) == "1",
	}


def with_kind(parameters: Mapping[str, object], facts: Mapping[str, object]) -> dict[str, object]:
	"""The parameters of the rule with the kind of the chosen candidate in its choice, which the build reads to keep a
	party on account and tax from being executed; the parameters as they are where they hold no choice."""
	given = parameters.get(CHOICE)
	if not isinstance(given, Mapping):
		return dict(parameters)
	return {**parameters, CHOICE: {**given, "kind": choice_kind(facts, given.get("entry"))}}
