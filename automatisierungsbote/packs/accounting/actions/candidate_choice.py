"""The action `bank.candidate_choice`: the booking of the candidate a model chose for a bank row.

The model step of the template `bank.candidate_choice` answers with the number of one entry of the list of
`candidates`, or `none`. This action turns that entry into the booking the existing actions would make for it, with the
checks of those bookings:

- an **invoice** is paid by a Payment Entry against exactly that invoice, as `bank.invoice_payment` makes it, when the
  row pays what is outstanding exactly; a partial payment or an overpayment is not certain;
- a **party**, and an earlier booking on a party, is paid by a Payment Entry to or from that party, allocated and on
  account as `bank.history_proposal` makes it;
- an earlier booking on an **account** is a Bank Entry to that account, as `bank.history_proposal` makes it;
- **none**, an answer the list does not have, and the **proposal of the rules**, which books nothing of its own, make
  no voucher: the row stays with a person and the preview says why.

The preview carries the voucher of the booking, so the shadow comparison of the pack, which reads the voucher, calls
a person's booking the same when it books the same accounts, amounts, party and invoices. The party or account the
choice books must be allowed (`bank.candidate_target_allowed`), the payer's IBAN must not belong to another party
(`bank.candidate_not_other_party`, also once more before the voucher is posted), and automatic posting needs the
payer's IBAN to be known for the party (`bank.candidate_iban_known`). Whether a choice is posted without a person is
left to the rule: its conditions on the answer and its mode."""

from collections.abc import Iterable, Mapping
from dataclasses import replace

from automatisierungsbote.core.registry import Parameter, ParameterType
from automatisierungsbote.core.results import CheckResult
from automatisierungsbote.core.rules import ModelStep, confirms_key
from automatisierungsbote.packs.accounting import history
from automatisierungsbote.packs.accounting.actions.history_proposal import (
	decide_account,
	decide_party,
	party_target,
)
from automatisierungsbote.packs.accounting.actions.history_proposal import (
	iban_known as history_iban_known,
)
from automatisierungsbote.packs.accounting.actions.invoice_payment import (
	OTHER_PARTY_FIELD,
	counterparty_not_other_party,
	invoice_payment_entry,
)
from automatisierungsbote.packs.accounting.actions.parts import (
	EQUALS,
	NOT_EQUALS,
	ONE_OF,
	SOURCE,
	ActionCheck,
	PackAction,
	StarterCondition,
	StarterContent,
	StarterEntry,
	check_result,
	check_unknown,
	guard,
)
from automatisierungsbote.packs.accounting.candidates import (
	EARLIER,
	NONE,
	PARTY_TYPES,
	PROPOSAL,
	TYPES,
	candidate_of,
)
from automatisierungsbote.packs.accounting.invoices import check_chosen_invoice
from automatisierungsbote.packs.accounting.plans import (
	PAYMENT_ENTRY,
	REMARK,
	Context,
	build_preview,
	guard_entry,
)
from automatisierungsbote.packs.accounting.records import InvoiceKind
from automatisierungsbote.packs.accounting.results import Code, Result, certain, not_certain, reason

CANDIDATE_CHOICE = "bank.candidate_choice"
CHOICE = "choice"
"""The key of the parameters under which the site hands the build the answer of the model and the entry of the list it
names: `{"answer": <option>|None, "entry": <entry>|None}`."""
TARGET_ALLOWED = "bank.candidate_target_allowed"
IBAN_KNOWN = "bank.candidate_iban_known"
NOT_OTHER_PARTY = "bank.candidate_not_other_party"
PROPOSAL_ONLY = "proposal_only"
NEVER_AUTOMATIC = frozenset({"party", "tax"})
"""The kinds of a choice (`choice_classes.KINDS`) that are never executed without a person: a party on account, which
no invoice of the party bears out, and tax and the other duties."""

INVOICE, PARTY, ACCOUNT, PROPOSAL_KIND = "invoice", "party", "account", "proposal"
"""What an entry books: a payment against its invoice, a payment to or from its party, a posting to its account, or
nothing of its own."""
INVOICE_PARTY_TYPES = {TYPES[InvoiceKind.PURCHASE]: "Supplier", TYPES[InvoiceKind.SALES]: "Customer"}
"""The party type of the party of each type of invoice entry."""
PARTY_ENTRY_TYPES = {name: party_type for party_type, name in PARTY_TYPES.items()}
"""The party type of each type of party entry."""


def _text(value: object) -> bool:
	return isinstance(value, str) and bool(value.strip())


def _shape(entry: Mapping[str, object]) -> Mapping[str, object] | None:
	shape = entry.get("shape")
	return shape if isinstance(shape, Mapping) else None


def kind_of(entry: object) -> str | None:
	"""What an entry of the list books (`INVOICE`, `PARTY`, `ACCOUNT` or `PROPOSAL_KIND`); None for anything that is
	no entry the build can use: no entry, an unknown type, or an entry without what its booking needs."""
	if not isinstance(entry, Mapping):
		return None
	kind = entry.get("type")
	if kind in INVOICE_PARTY_TYPES:
		return INVOICE if _text(entry.get("document")) and _text(entry.get("party")) else None
	if kind in PARTY_ENTRY_TYPES:
		return (
			PARTY
			if entry.get("party_type") == PARTY_ENTRY_TYPES[kind] and _text(entry.get("party"))
			else None
		)
	if kind == PROPOSAL:
		return PROPOSAL_KIND
	shape = _shape(entry) if kind == EARLIER else None
	if shape is None:
		return None
	if shape.get("kind") == history.PARTY:
		ok = shape.get("party_type") in PARTY_ENTRY_TYPES.values() and _text(shape.get("party"))
		return PARTY if ok else None
	if shape.get("kind") == history.ACCOUNT:
		return ACCOUNT if _text(shape.get("account")) else None
	return None


def booked_party(entry: Mapping[str, object]) -> tuple[str, str] | None:
	"""The party type and the party an entry of the kind `INVOICE` or `PARTY` pays; None for any other entry."""
	kind = kind_of(entry)
	if kind == INVOICE:
		return INVOICE_PARTY_TYPES[str(entry["type"])], str(entry["party"])
	if kind == PARTY:
		source = _shape(entry) or entry
		return str(source["party_type"]), str(source["party"])
	return None


def booked_account(entry: Mapping[str, object]) -> str | None:
	"""The account an entry of the kind `ACCOUNT` posts to; None for any other entry."""
	if kind_of(entry) != ACCOUNT:
		return None
	return str((_shape(entry) or {})["account"])


def choice_of(facts: Mapping[str, object], parameters: Mapping[str, object]) -> dict[str, object]:
	"""The answer of the model step, under the name the rule gives it, and the entry of the list it names: the entry
	is None for `none`, for an option the list does not have and for facts without a readable list; the answer is None
	where the facts hold no text under that name."""
	rule = parameters.get("rule")
	name = rule.get("answer_as") if isinstance(rule, Mapping) else None
	answer = facts.get(name) if isinstance(name, str) else None
	if not isinstance(answer, str):
		return {"answer": None, "entry": None}
	entry = None if answer == NONE else candidate_of(facts, answer)
	return {"answer": answer, "entry": dict(entry) if entry is not None else None}


def with_choice(facts: Mapping[str, object], parameters: Mapping[str, object]) -> dict[str, object]:
	"""The parameters of the rule with the choice of its model step under `CHOICE`."""
	return {**parameters, CHOICE: choice_of(facts, parameters)}


def _invoice_party_target(context: Context, entry: Mapping[str, object]) -> Result:
	party_type, name = booked_party(entry)  # type: ignore[misc]
	found = next(
		(item for item in context.parties if (item.party_type, item.name) == (party_type, name)), None
	)
	if found is None:
		return not_certain(reason(Code.PARTY_NOT_OF_MASTER_DATA, party=name))
	return party_target(found)


def _detail(kind: str, entry: Mapping[str, object]) -> dict[str, object]:
	if kind == INVOICE:
		return {"invoice": entry.get("invoice") or entry["document"]}
	if kind == PARTY:
		return {"party": booked_party(entry)[1]}  # type: ignore[index]
	return {"account": booked_account(entry)}


def build_candidate_choice(context: Context, parameters: Mapping[str, object]) -> dict[str, object]:
	"""The booking of the candidate the model chose, or why there is none. Its preview is that of the action the
	candidate stands for, with the action `bank.candidate_choice`, the candidate it was built for under `candidate`,
	and the result of the check on the party or account it books."""
	given = parameters.get(CHOICE)
	given = given if isinstance(given, Mapping) else {}
	answer, entry = given.get("answer"), given.get("entry")
	kind = kind_of(entry)
	found: dict[str, object] = {}

	def decide():
		if answer == NONE:
			return not_certain(reason(Code.CANDIDATE_NONE)), None
		if kind is None:
			return not_certain(reason(Code.CANDIDATE_UNKNOWN)), None
		if kind == PROPOSAL_KIND:
			return not_certain(reason(Code.CANDIDATE_NOT_BOOKABLE, n=entry["n"])), None  # type: ignore[index]
		chosen = reason(Code.CANDIDATE_CHOSEN, n=entry["n"], kind=kind, **_detail(kind, entry))  # type: ignore[index]
		if kind == INVOICE:
			return _decide_invoice(context, parameters, entry, chosen, found)  # type: ignore[arg-type]
		shape = (
			history.Shape(history.PARTY, *booked_party(entry))  # type: ignore[misc]
			if kind == PARTY
			else history.Shape(history.ACCOUNT, account=booked_account(entry))
		)
		decide_shape = decide_party if kind == PARTY else decide_account
		decided, voucher_of, target = decide_shape(
			context, parameters, history.Proposal(shape, ()), (chosen,)
		)
		found["target"] = target
		found["by_date"] = decided.certain and getattr(decided.value, "by_date", False)
		return decided, voucher_of

	preview = build_preview(CANDIDATE_CHOICE, context, parameters, decide)
	if "target" in found:
		preview["checks"] |= {TARGET_ALLOWED: guard_entry(found["target"])}  # type: ignore[arg-type,operator]
	preview["proposal_only"] = (
		bool(found.get("by_date"))
		or given.get("kind") in NEVER_AUTOMATIC
		or parameters.get(PROPOSAL_ONLY) is True
	)
	preview["candidate"] = (
		{"n": str(entry["n"]), "type": str(entry["type"])}  # type: ignore[index]
		if kind is not None and answer != NONE
		else None
	)
	return preview


def _decide_invoice(
	context: Context,
	parameters: Mapping[str, object],
	entry: Mapping[str, object],
	chosen,
	found: dict[str, object],
):
	found["target"] = _invoice_party_target(context, entry)
	invoice = next((item for item in context.invoices if item.name == entry["document"]), None)
	if invoice is None:
		number = entry.get("invoice") or entry["document"]
		return not_certain(chosen, reason(Code.CANDIDATE_INVOICE_NOT_OPEN, number=number)), None
	result = check_chosen_invoice(context.row, invoice.record)
	if not result.certain:
		return not_certain(chosen, *result.reasons), None
	return (
		certain(invoice, chosen, *result.reasons),
		lambda rule: invoice_payment_entry(context, parameters, rule, invoice),
	)


def iban_known(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when the voucher pays no party, or when the master data carry the row's IBAN or account number for the
	party it pays, as for a booking from history; it bars only automation."""
	return replace(history_iban_known(facts, preview), check=IBAN_KNOWN)


def not_other_party(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Fails when the voucher is a payment and the row's IBAN is recorded for another party than the one it pays; a
	posting to an account pays no party."""
	voucher = preview.get("voucher")
	if not isinstance(voucher, Mapping):
		return check_unknown(NOT_OTHER_PARTY, "voucher")
	if voucher.get("doctype") != PAYMENT_ENTRY:
		return check_result(NOT_OTHER_PARTY, True, Code.NO_PARTY_PAID.value)
	return replace(counterparty_not_other_party(facts, preview), check=NOT_OTHER_PARTY)


def with_other_parties(
	preview: Mapping[str, object], parties: Iterable[tuple[str, str]]
) -> dict[str, object]:
	"""The preview of a payment with the parties whose Bank Accounts carry the row's IBAN, each once and in order;
	the preview of anything else as it is."""
	voucher = preview.get("voucher")
	if not isinstance(voucher, Mapping) or voucher.get("doctype") != PAYMENT_ENTRY:
		return dict(preview)
	return {**preview, OTHER_PARTY_FIELD: [list(item) for item in sorted(set(parties))]}


PARAMETERS = (
	Parameter(
		PROPOSAL_ONLY,
		ParameterType.CHECK,
		"Only Propose",
		"The rule never executes a booking without a person, whatever its mode: every choice it takes is a proposal "
		"that a person confirms. A party on account and tax are proposals only for every rule.",
	),
	REMARK,
)

ANSWER = "candidate"
"""The name the starter rules give the answer of the model step."""
KIND, NUMBER_IN_TEXT, NUMBERS_IN_TEXT, EXACT = (
	"choice_kind",
	"invoice_number_in_text",
	"invoice_numbers_in_text",
	"amount_exact",
)
INVOICE_KINDS = ("single_invoice", "several_invoices")
OWN_KINDS = ("account", "transfer", "payroll")
"""The kinds of a choice that the starter rules of the classes treat as an account without a party: the account is
posted to as an earlier booking of the counterparty did, and the company names the transfers between its own accounts
and payroll; a party on account and tax are in no class of automatic booking."""


def _lines(*values: str) -> str:
	return "\n".join(values)


def _class(case: str, conditions: tuple[StarterCondition, ...], *, cross_check=False, parameters=None):
	"""The starter rule of a class of choices: it needs no setting, asks the template `bank.candidate_choice` under
	the name `ANSWER` and tests only facts of the answer."""

	def build(settings) -> StarterContent:
		return StarterContent(
			CANDIDATE_CHOICE,
			conditions,
			dict(parameters) if parameters else None,
			ModelStep(CANDIDATE_CHOICE, 1, ANSWER, cross_check),
		)

	return StarterEntry(
		case,
		CLASS_TITLES[case],
		f"{CLASS_REMARKS[case]}, {SOURCE}",
		build,
	)


CLASS_TITLES = {
	"choice_confirms": "Bank: model confirms the proposal",
	"choice_number": "Bank: invoice number in the text",
	"choice_internal": "Bank: transfer, payroll or account",
	"choice_open": "Bank: choice among candidates",
}
CLASS_REMARKS = {
	"choice_confirms": "Model confirms the proposal",
	"choice_number": "Invoice number in the text",
	"choice_internal": "Transfer, payroll or account",
	"choice_open": "Choice among candidates",
}
STARTER = (
	_class(
		"choice_confirms",
		(
			StarterCondition(confirms_key(ANSWER), EQUALS, "yes"),
			StarterCondition(KIND, ONE_OF, _lines(*INVOICE_KINDS, *OWN_KINDS)),
		),
		cross_check=True,
	),
	_class(
		"choice_number",
		(
			StarterCondition(KIND, EQUALS, "single_invoice"),
			StarterCondition(NUMBER_IN_TEXT, EQUALS, "yes"),
			StarterCondition(EXACT, EQUALS, "yes"),
			StarterCondition(NUMBERS_IN_TEXT, EQUALS, "1"),
		),
	),
	_class("choice_internal", (StarterCondition(KIND, ONE_OF, _lines(*OWN_KINDS)),)),
	_class(
		"choice_open",
		(
			StarterCondition(KIND, ONE_OF, _lines("party", "tax", "several_invoices"), 1),
			StarterCondition(KIND, EQUALS, "single_invoice", 2),
			StarterCondition(NUMBER_IN_TEXT, EQUALS, "no", 2),
			StarterCondition(KIND, EQUALS, "single_invoice", 3),
			StarterCondition(EXACT, EQUALS, "no", 3),
			StarterCondition(KIND, EQUALS, "single_invoice", 4),
			StarterCondition(NUMBERS_IN_TEXT, NOT_EQUALS, "1", 4),
		),
		parameters={PROPOSAL_ONLY: True},
	),
)

ACTION = PackAction(
	CANDIDATE_CHOICE,
	build_candidate_choice,
	PARAMETERS,
	title="Booking of the chosen candidate",
	summary="The booking of the candidate a model chose for the row from the list of open invoices, parties and "
	"earlier bookings: the payment of that invoice, the payment to or from that party, or the posting to that "
	"account, as the actions for them make it. Nothing is booked for none of them.",
	what="chosen booking, {debit} against {credit}",
	checks=(
		ActionCheck(TARGET_ALLOWED, guard(TARGET_ALLOWED), "Chosen party or account may be booked"),
		ActionCheck(IBAN_KNOWN, iban_known, "IBAN of the chosen party in the master data"),
		ActionCheck(NOT_OTHER_PARTY, not_other_party, "Counterparty's IBAN belongs to no other party"),
	),
	starter=STARTER,
)
