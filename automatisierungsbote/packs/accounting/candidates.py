"""The numbered candidates for a bank row that no rule settles: the open invoices it may pay, the parties it may be
paid to, the earlier bookings of its counterparty and the proposal of the rules, computed from what the site read
and ordered by strength, so that a model step can choose one of them by its number.

The list has four kinds of entry, in this order:

1. **Invoices** (`purchase_invoice`, `sales_invoice`): the open invoices of the row's company in its currency whose
   direction fits the row (a withdrawal pays a purchase invoice, a deposit a sales invoice), dated on or before the
   row, that are not paid already (`paid`: the keys of the invoices the books know as settled; an opening invoice
   carries the number of the original in its text, which is one of its keys). An invoice is listed for a reason:
   its number is in the row's text, its amount equals the row's, the rules named it, its party was paid from this
   counterparty before or owns the counterparty's account, or the name of its party is in the row; one that is
   listed by the party only and is old is left out. The strongest come first, at most `MAX_INVOICES`.
2. **Parties** (`supplier_party`, `customer_party`): the parties of the earlier bookings, of the counterparty's
   Bank Account, whose name is in the row, who own an invoice named in the row, or whom the rules listed.
3. **Earlier bookings** (`earlier_booking`): what the counterparty's earlier rows were booked to, most often first,
   each with the dates, amounts and invoices of its latest payments.
4. **The proposal of the rules** (`rule_engine_proposal`), without the counts the rules computed from another state
   of the site.

An entry is a plain mapping whose `n` is its number; `n` is what a model chooses and `candidate_of` gives back the
entry. The entries are the pieces named in `BLOCKS`; a piece is what a template takes into its question. The facts
`candidate_options`, `candidate_context` and `candidate_count` are the list as a model step reads it. Nothing here
reads a site: `candidates_site` gathers the records."""

import json
import re
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from automatisierungsbote.core.registry import Fact, FactType
from automatisierungsbote.packs.accounting.history import ACCOUNT, PARTY, Shape
from automatisierungsbote.packs.accounting.normalise import normalise_currency, signed_amount
from automatisierungsbote.packs.accounting.records import BankRow, InvoiceKind
from automatisierungsbote.packs.accounting.shared import currency_of

NONE = "none"
"""The option that chooses no candidate."""
BLOCKS = ("candidates", "earlier_bookings", "rule_proposal")
"""The pieces of the context, by name: the invoices and parties, the earlier bookings of the counterparty and the
proposal of the rules. The numbers run through all of them."""
MAX_INVOICES, MAX_PARTIES, MAX_HISTORY, MAX_PAYMENTS = 12, 6, 4, 4
MIN_NUMBER_LENGTH = 6
"""The fewest characters a number has to have to count as named by the row's text."""
MAX_AGE_AMOUNT, MAX_AGE_PARTY_ONLY = 400, 200
"""The days an invoice may be older than the row to count for its amount, and to be listed for its party alone."""
MAX_TEXT = 80
COUNT_PARAMETERS = frozenset({"numbers", "number", "count"})
"""The parameters of the reasons of the rules that are left out: they count what the rules saw in another state of
the site and would contradict the list."""
LEGAL = frozenset(
	{
		"gmbh",
		"ag",
		"ltd",
		"limited",
		"inc",
		"llc",
		"ug",
		"kg",
		"co",
		"ohg",
		"se",
		"sa",
		"bv",
		"sarl",
		"mbh",
		"gbr",
		"ev",
		"the",
		"und",
		"and",
		"div",
		"europe",
		"germany",
		"deutschland",
		"payments",
		"service",
		"services",
		"group",
	}
)
"""The words of a party's name that say nothing about which party it is."""
TYPES = {
	InvoiceKind.PURCHASE: "purchase_invoice",
	InvoiceKind.SALES: "sales_invoice",
}
PARTY_TYPES = {"Supplier": "supplier_party", "Customer": "customer_party"}
EARLIER, PROPOSAL = "earlier_booking", "rule_engine_proposal"
BLOCK_OF = {
	**dict.fromkeys(TYPES.values(), "candidates"),
	**dict.fromkeys(PARTY_TYPES.values(), "candidates"),
	EARLIER: "earlier_bookings",
	PROPOSAL: "rule_proposal",
}
ORDER = {
	**dict.fromkeys(TYPES.values(), 0),
	**dict.fromkeys(PARTY_TYPES.values(), 1),
	EARLIER: 2,
	PROPOSAL: 3,
}
"""The order of the kinds in the list."""

NUMBER_IN_TEXT = "number_in_row_text"
AMOUNT_EQUALS = "amount_equals_row"
NAMED_BY_RULES = "named_by_rule_engine"
PARTY_PAID_BEFORE = "party_has_earlier_bookings_with_this_counterparty"
PARTY_OWNS_ACCOUNT = "party_owns_counterparty_account"
PARTY_NAME_IN_ROW = "party_name_in_row"
EARLIER_BOOKINGS = "earlier_bookings_with_this_counterparty"
NAME_IN_ROW = "name_in_row"
OWNER_OF_NAMED_INVOICE = "owner_of_invoice_named_in_row"
LISTED_BY_RULES = "listed_by_rule_engine"
SAME_COUNTERPARTY = "same_counterparty_key"
"""The reasons an entry gives for being in the list; the party reasons that start with `party_` say how the party
of an invoice is connected to the row."""


@dataclass(frozen=True)
class InvoiceRecord:
	"""An open invoice as the list needs it: the name of its document, the number its party quotes (the invoice name
	for a sales invoice, the supplier's number for a purchase invoice), its party, its date and due date, its gross
	amount and what is outstanding, and, for an opening invoice only, the text that carries the number of the
	original invoice."""

	document: str
	kind: InvoiceKind
	number: str
	party: str
	party_name: str
	invoice_date: date | None
	due_date: date | None
	gross: Decimal
	outstanding: Decimal
	currency: str
	text: str = ""

	@property
	def original_number(self) -> str:
		"""The number the text of an opening invoice starts with, as written, where it is long enough to be one
		and has a digit; else empty."""
		first = self.text.split(" ")[0]
		return first if re.search(r"\d", first) and len(key(first)) >= MIN_NUMBER_LENGTH else ""

	@property
	def keys(self) -> frozenset[str]:
		"""The forms of the invoice that count as its number: its quoted number, the name of its document and the
		original number of its text."""
		found = {key(self.number), key(self.document), key(self.original_number)}
		return frozenset(item for item in found if item)


@dataclass(frozen=True)
class PartyRecord:
	"""A Customer or Supplier by its type, its name (the key of its document) and the title it is called by."""

	party_type: str
	name: str
	title: str


@dataclass(frozen=True)
class EarlierRow:
	"""An earlier row of the counterparty, reconciled: its date, its amount without sign, what it was booked to
	(None where the booking is no single payment or posting) and the numbers of the invoices it settled."""

	bank_transaction: str
	booking_date: date
	amount: Decimal
	shape: Shape | None
	settled: tuple[str, ...] = ()


@dataclass(frozen=True)
class Proposal:
	"""What the rules proposed for the row: the rule and the outcome, a readable line of the booking, the reasons
	with their parameters, the numbers of the invoices and the parties they named, in the keys of `InvoiceRecord`
	and the names of the parties."""

	rule: str | None
	outcome: str | None
	booking: str
	reasons: tuple[tuple[str, Mapping[str, object]], ...] = ()
	numbers: tuple[str, ...] = ()
	parties: tuple[str, ...] = ()


def _voucher_booking(voucher: Mapping[str, object]) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
	"""The readable line of a voucher of a preview, the documents of the invoices it allocates to and the parties it
	books."""
	if voucher.get("doctype") == "Payment Entry":
		references = voucher.get("references")
		if isinstance(references, list | tuple):
			invoices = [item.get("invoice") for item in references if isinstance(item, Mapping)]
		else:
			invoices = [voucher.get("invoice")]
		named = tuple(str(item) for item in invoices if item)
		kind = "receipt from" if voucher.get("payment_type") == "Receive" else "payment to"
		party = str(voucher.get("party") or "")
		line = f"{kind} {voucher.get('party_type') or ''} {party}".replace("  ", " ").strip()
		paid = voucher.get("paid_amount")
		if isinstance(paid, Decimal):
			line += f", {_money(paid)}"
		if named:
			line += f", against {', '.join(named)}"
		return line, named, (party,) if party else ()
	lines = voucher.get("lines")
	rows = [line for line in lines if isinstance(line, Mapping)] if isinstance(lines, list | tuple) else []
	debit = ", ".join(str(line["account"]) for line in rows if line.get("debit") and line.get("account"))
	credit = ", ".join(str(line["account"]) for line in rows if line.get("credit") and line.get("account"))
	parties = tuple(dict.fromkeys(str(line["party"]) for line in rows if line.get("party")))
	return f"posting {debit} against {credit}" if debit and credit else "", (), parties


def proposal_of(rule: str, preview: Mapping[str, object]) -> Proposal:
	"""The proposal of the rules as the list of candidates takes it, from the key of the rule and the preview its
	action built: a readable line of the voucher, the reasons of the preview with their parameters, the documents of
	the invoices the voucher allocates to and its parties."""
	voucher = preview.get("voucher")
	booking, numbers, parties = _voucher_booking(voucher) if isinstance(voucher, Mapping) else ("", (), ())
	listed = preview.get("reasons")
	reasons = tuple(
		(str(item["code"]), item["params"] if isinstance(item.get("params"), Mapping) else {})
		for item in (listed if isinstance(listed, list | tuple) else ())
		if isinstance(item, Mapping) and item.get("code")
	)
	return Proposal(rule, "proposal", booking, reasons, numbers, parties)


def _fold(text: str) -> str:
	return text.casefold().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")


def key(text: str) -> str:
	"""A number or a text as a key: lower case, umlauts as two letters, only letters and digits."""
	return re.sub(r"[^a-z0-9]+", "", _fold(text))


def _words(text: str) -> list[str]:
	return re.findall(r"[a-z0-9]+", _fold(text))


def _money(amount: Decimal) -> str:
	"""An amount as exact text, with two decimal places where that loses nothing."""
	cents = amount.quantize(Decimal("0.01"))
	return format(cents if cents == amount else amount, "f")


def _plain(value: object) -> object:
	"""A parameter of a reason as JSON: amounts and dates as text, what is no plain value as its text."""
	if isinstance(value, Decimal):
		return _money(value)
	if isinstance(value, date):
		return value.isoformat()
	if value is None or isinstance(value, bool | int | str):
		return value
	return str(value)


def _row_text(row: BankRow) -> str:
	return " ".join(part for part in (row.text, row.reference, row.counterparty_name) if part)


def _invoice_entries(
	invoices: Iterable[InvoiceRecord],
	*,
	day: date,
	deposit: bool,
	amount: Decimal,
	currency: str,
	blob: str,
	text_words: set[str],
	paid: Collection[str],
	paid_before: Mapping[str, int],
	account_parties: Collection[str],
	proposal: Proposal | None,
) -> list[dict[str, object]]:
	named_by_rules = {key(number) for number in proposal.numbers} if proposal else set()
	settled = set(paid)
	listed = []
	for invoice in invoices:
		pays_out = invoice.kind is InvoiceKind.PURCHASE
		keys = invoice.keys
		if (
			invoice.invoice_date is None
			or invoice.invoice_date > day
			or pays_out == deposit
			or keys & settled
			or not invoice.outstanding > 0
			or normalise_currency(invoice.currency) != currency
		):
			continue
		age = (day - invoice.invoice_date).days
		reasons, score = [], 0
		if any(len(item) >= MIN_NUMBER_LENGTH and item in blob for item in keys):
			reasons.append(NUMBER_IN_TEXT)
			score += 10
		if amount in (abs(invoice.gross), invoice.outstanding) and age <= MAX_AGE_AMOUNT:
			reasons.append(AMOUNT_EQUALS)
			score += 5
		if keys & named_by_rules:
			reasons.append(NAMED_BY_RULES)
			score += 6
		if invoice.party in paid_before:
			reasons.append(f"{PARTY_PAID_BEFORE}:{paid_before[invoice.party]}")
			score += 3
		if invoice.party in account_parties:
			reasons.append(PARTY_OWNS_ACCOUNT)
			score += 3
		if invoice.party in _name_parties_of(text_words, {invoice.party: invoice.party_name}):
			reasons.append(PARTY_NAME_IN_ROW)
			score += 2
		if not reasons or (all(item.startswith("party_") for item in reasons) and age > MAX_AGE_PARTY_ONLY):
			continue
		listed.append((score - age / 1000, invoice, reasons, age))
	listed.sort(key=lambda item: (-item[0], item[1].number, item[1].document))
	return [_invoice_entry(invoice, reasons, age) for _score, invoice, reasons, age in listed[:MAX_INVOICES]]


def _invoice_entry(invoice: InvoiceRecord, reasons: list[str], age: int) -> dict[str, object]:
	return {
		"type": TYPES[invoice.kind],
		"invoice": invoice.number,
		"document": invoice.document,
		"party": invoice.party,
		"party_name": invoice.party_name if invoice.party_name != invoice.party else None,
		"invoice_date": invoice.invoice_date.isoformat() if invoice.invoice_date else None,
		"due": invoice.due_date.isoformat() if invoice.due_date else None,
		"gross": _money(abs(invoice.gross)),
		"outstanding": _money(invoice.outstanding) if invoice.outstanding != abs(invoice.gross) else None,
		"currency": invoice.currency,
		"days_before_payment": age,
		"text": invoice.text[:MAX_TEXT] or None,
		"reasons": reasons,
	}


def _name_parties_of(text_words: set[str], titles: Mapping[str, str]) -> set[str]:
	"""The parties whose title has at least half of its significant words (four letters or more, no legal form)
	in the row's words."""
	found = set()
	for name, title in titles.items():
		title_words = _words(title)
		significant = [word for word in title_words if len(word) >= 4 and word not in LEGAL]
		hits = sum(1 for word in significant if word in text_words)
		if hits and hits * 2 >= len(significant):
			found.add(name)
	return found


def _party_entries(
	parties: Mapping[str, PartyRecord],
	*,
	deposit: bool,
	text_words: set[str],
	paid_before: Counter[str],
	account_parties: Collection[str],
	invoice_entries: Sequence[Mapping[str, object]],
	proposal: Proposal | None,
) -> list[dict[str, object]]:
	named = _name_parties_of(text_words, {name: party.title for name, party in parties.items()})
	rules = set(proposal.parties) if proposal else set()
	owners = {
		str(entry["party"])
		for entry in invoice_entries
		if {NUMBER_IN_TEXT, NAMED_BY_RULES} & set(entry["reasons"])  # type: ignore[call-overload]
	}
	listed = []
	for name in set(paid_before) | named | rules | owners | set(account_parties):
		party = parties.get(name)
		if party is None:
			continue
		connected = name in paid_before or name in rules or name in owners or name in account_parties
		if not connected and (party.party_type == "Supplier") == deposit:
			continue
		reasons, score = [], 0.0
		if name in paid_before:
			reasons.append(f"{EARLIER_BOOKINGS}:{paid_before[name]}")
			score += 4 + paid_before[name] / 100
		if name in account_parties:
			reasons.append(PARTY_OWNS_ACCOUNT)
			score += 4
		if name in named:
			reasons.append(NAME_IN_ROW)
			score += 3
		if name in owners:
			reasons.append(OWNER_OF_NAMED_INVOICE)
			score += 5
		if name in rules:
			reasons.append(LISTED_BY_RULES)
			score += 2
		listed.append((score, party, reasons))
	listed.sort(key=lambda item: (-item[0], item[1].name))
	return [
		{
			"type": PARTY_TYPES[party.party_type],
			"party_type": party.party_type,
			"party": party.name,
			"party_name": party.title if party.title != party.name else None,
			"reasons": reasons,
		}
		for _score, party, reasons in listed[:MAX_PARTIES]
	]


def _shape_text(shape: Shape) -> str:
	if shape.kind == PARTY:
		return f"payment {shape.party_type} {shape.party}"
	return f"posting to account {shape.account}"


def _shape_entry(shape: Shape) -> dict[str, object]:
	if shape.kind == PARTY:
		return {"kind": PARTY, "party_type": shape.party_type, "party": shape.party}
	return {"kind": ACCOUNT, "account": shape.account}


@dataclass
class _Group:
	times: int
	last_date: date
	last_amount: Decimal
	recent: list[dict[str, object]]


def _earlier_entries(past: Sequence[EarlierRow]) -> list[dict[str, object]]:
	"""The earlier rows grouped by what they were booked to, the group of most rows first and, among equals, the one
	with the latest row; each with its latest payments. A row without a shape is no group."""
	groups: dict[Shape, _Group] = {}
	for earlier in sorted(past, key=lambda item: (item.booking_date, item.bank_transaction), reverse=True):
		group = groups.setdefault(
			earlier.shape,  # type: ignore[arg-type]
			_Group(0, earlier.booking_date, earlier.amount, []),
		)
		group.times += 1
		if len(group.recent) < MAX_PAYMENTS:
			group.recent.append(
				_public(
					{
						"date": earlier.booking_date.isoformat(),
						"amount": _money(earlier.amount),
						"settled": list(earlier.settled),
					}
				)
			)
	ranked = sorted(groups.items(), key=lambda item: (item[1].times, item[1].last_date), reverse=True)
	return [
		{
			"type": EARLIER,
			"booking": _shape_text(shape),
			"shape": _shape_entry(shape),
			"times": group.times,
			"last_date": group.last_date.isoformat(),
			"last_amount": _money(group.last_amount),
			"recent_payments": group.recent,
			"reasons": [SAME_COUNTERPARTY],
		}
		for shape, group in ranked[:MAX_HISTORY]
	]


def _reason(code: str, params: Mapping[str, object]) -> dict[str, object]:
	shown = {key: _plain(value) for key, value in params.items() if key not in COUNT_PARAMETERS}
	return _public({"code": code, "params": shown})


def _proposal_entry(proposal: Proposal) -> dict[str, object]:
	return {
		"type": PROPOSAL,
		"rule": proposal.rule,
		"outcome": proposal.outcome,
		"booking": proposal.booking,
		"reasons": [_reason(code, params) for code, params in proposal.reasons],
	}


def _public(entry: Mapping[str, object]) -> dict[str, object]:
	return {key: value for key, value in entry.items() if value not in (None, [], {}, "")}


def build(
	row: BankRow,
	*,
	invoices: Iterable[InvoiceRecord] = (),
	parties: Iterable[PartyRecord] = (),
	earlier: Iterable[EarlierRow] = (),
	account_parties: Iterable[tuple[str, str]] = (),
	paid: Collection[str] = (),
	proposal: Proposal | None = None,
) -> list[dict[str, object]]:
	"""The numbered list of candidates for a row, in the order of `ORDER`; empty for a row whose date, amount,
	direction or currency is not known.

	`earlier` are the earlier rows of the row's counterparty on the same side; those dated on or after the row are
	not used. `account_parties` are the parties, as type and name, whose Bank Account carries the counterparty's
	IBAN or account number. `paid` are the keys (`InvoiceRecord.keys`) of the invoices already settled."""
	amount = signed_amount(row).value
	currency = currency_of(row)
	if row.booking_date is None or not amount or not isinstance(currency, str):
		return []
	deposit = amount > 0
	text = _row_text(row)
	past = [item for item in earlier if item.booking_date < row.booking_date]
	paid_before = Counter(
		item.shape.party
		for item in past
		if item.shape is not None and item.shape.kind == PARTY and item.shape.party
	)
	by_name = {party.name: party for party in parties}
	owning = {name for _party_type, name in account_parties}
	entries = _invoice_entries(
		invoices,
		day=row.booking_date,
		deposit=deposit,
		amount=abs(amount),
		currency=currency,
		blob=key(text),
		text_words=set(_words(text)),
		paid=paid,
		paid_before=paid_before,
		account_parties=owning,
		proposal=proposal,
	)
	entries += _party_entries(
		by_name,
		deposit=deposit,
		text_words=set(_words(text)),
		paid_before=paid_before,
		account_parties=owning,
		invoice_entries=entries,
		proposal=proposal,
	)
	entries += _earlier_entries([item for item in past if item.shape is not None])
	if proposal is not None:
		entries.append(_proposal_entry(proposal))
	entries.sort(key=lambda entry: ORDER[str(entry["type"])])
	return [_public({"n": number, **entry}) for number, entry in enumerate(entries, 1)]


def block(name: str, candidates: Iterable[Mapping[str, object]]) -> list[Mapping[str, object]]:
	"""The entries of one piece of the context, by the name in `BLOCKS`; numbers as in the whole list."""
	return [entry for entry in candidates if BLOCK_OF[str(entry["type"])] == name]


def context(candidates: Sequence[Mapping[str, object]]) -> str:
	"""The list as the JSON text a question sends: the pieces of `BLOCKS` by name, each only when it has entries."""
	found = {name: block(name, candidates) for name in BLOCKS}
	return json.dumps(
		{name: entries for name, entries in found.items() if entries},
		ensure_ascii=False,
		separators=(",", ":"),
	)


def facts(candidates: Sequence[Mapping[str, object]]) -> dict[str, object]:
	"""The facts of a list: `candidate_options`, the numbers as text and `none`, which is what a choice may answer;
	`candidate_context`, the JSON text of the pieces; and `candidate_count`, the number of entries."""
	return {
		"candidate_options": (*(str(entry["n"]) for entry in candidates), NONE),
		"candidate_context": context(candidates),
		"candidate_count": len(candidates),
	}


def entries_of(provided: Mapping[str, object]) -> list[Mapping[str, object]]:
	"""All entries of the context of a case's facts, in the order of their numbers; none for facts without a
	readable context."""
	text = provided.get("candidate_context")
	if not isinstance(text, str):
		return []
	try:
		pieces = json.loads(text)
	except ValueError:
		return []
	if not isinstance(pieces, dict):
		return []
	return [
		entry
		for entries in pieces.values()
		for entry in (entries if isinstance(entries, list) else ())
		if isinstance(entry, dict)
	]


def candidate_of(provided: Mapping[str, object], option: object) -> Mapping[str, object] | None:
	"""The entry behind an option of a case, from its facts: None for `none`, for an option the list does not have
	and for facts without a readable context. The entry holds what an action needs to book it: for an invoice its
	`document` and `party`, for a party its `party_type` and `party`, for an earlier booking its `shape`."""
	return next((entry for entry in entries_of(provided) if str(entry.get("n")) == option), None)


CANDIDATE_FACTS = (
	Fact("candidate_options", FactType.TEXT, "Candidate options"),
	Fact("candidate_context", FactType.TEXT, "Candidate context"),
	Fact("candidate_count", FactType.NUMBER, "Number of candidates"),
	Fact("document_readings", FactType.TEXT, "Readings of matching documents"),
)
"""The facts of the list. A model step reads them; no condition of a rule tests the first two, which are no text
a condition can compare. `document_readings` is the JSON list of the readings of the documents that match the row,
which a provider of documents adds; the question sends it where it is known."""
