"""The action `bank.history_proposal`: for a row no other rule takes, the booking the earlier rows of the same
counterparty received (`history`), only ever proposed. It is a fallback: a rule with it yields to every other rule
that matches or could match the row, and its best outcome is a proposal in every mode.

It proposes a payment to the party of the history through the allocation of the payment to the party of an IBAN,
allocated to the open invoices it finds or on account, or a posting to the account of the history within what a
posting to a fixed account may post to. It proposes nothing for a counterparty that a rule of its own takes, one on
the stop list, an account that several parties share, or one the master data give another party than its history."""

from collections.abc import Mapping

from automatisierungsbote.core.registry import Parameter, ParameterType
from automatisierungsbote.core.results import CheckResult
from automatisierungsbote.core.results import Reason as CoreReason
from automatisierungsbote.packs.accounting.actions.parts import (
	IS_SET,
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
from automatisierungsbote.packs.accounting.actions.party_payment import payment_entry
from automatisierungsbote.packs.accounting.fixed import (
	DEPOSIT,
	WITHDRAWAL,
	account_allowed,
	classify_fixed_posting,
)
from automatisierungsbote.packs.accounting.history import (
	ACCOUNT,
	MAX_AGE_DAYS,
	MIN_HISTORY,
	WINDOW,
	Proposal,
	Thresholds,
	propose,
	thresholds,
)
from automatisierungsbote.packs.accounting.invoices import InvoiceSettings
from automatisierungsbote.packs.accounting.parties import (
	DEFAULT_INVOICE_AFTER_PAYMENT,
	PaymentWindow,
	allocate_party_payment,
)
from automatisierungsbote.packs.accounting.plans import (
	PAYMENT_ENTRY,
	REMARK,
	Context,
	Unresolved,
	build_preview,
	guard_entry,
	journal_voucher,
	ledger,
)
from automatisierungsbote.packs.accounting.reading import LIABILITY_PAYEE, OWN_ACCOUNT, PAYMENT_SERVICE
from automatisierungsbote.packs.accounting.records import KnownParty
from automatisierungsbote.packs.accounting.results import (
	Code,
	Result,
	Role,
	certain,
	not_certain,
	reason,
)
from automatisierungsbote.packs.accounting.settings import BankPostingSettings

HISTORY_PROPOSAL = "bank.history_proposal"
TARGET_ALLOWED = "bank.history_target_allowed"
IBAN_KNOWN = "bank.history_iban_known"
COUNTERPARTY_FACTS = ("counterparty_iban", "counterparty_account_number", "counterparty_name")
"""The facts of a row that name the counterparty its history is looked up by; the starter rule takes a row that has
one of them."""
OWN_RULES = frozenset({OWN_ACCOUNT, PAYMENT_SERVICE, LIABILITY_PAYEE})
"""What the company knows the counterparties as whose rows rules of their own take."""

PARAMETERS = (
	Parameter(
		"min_history",
		ParameterType.NUMBER,
		"Least Earlier Bookings",
		f"How many earlier rows of the counterparty must have been booked for a proposal; empty, {MIN_HISTORY}.",
	),
	Parameter(
		"window",
		ParameterType.NUMBER,
		"Latest Bookings That Must Agree",
		f"How many of the latest earlier bookings of the counterparty must all have been booked the same way; empty, "
		f"{WINDOW}.",
	),
	Parameter(
		"max_age_days",
		ParameterType.NUMBER,
		"Oldest Booking in Days",
		f"How many days before the row an earlier booking may lie to count; empty, {MAX_AGE_DAYS}.",
	),
	REMARK,
)


def party_target(party: KnownParty) -> Result:
	"""Whether a party may be paid: certain unless the site has it disabled, frozen or, for a supplier, on hold."""
	for flag, code in (
		(party.disabled, Code.PARTY_DISABLED),
		(party.frozen, Code.PARTY_FROZEN),
		(party.payments_on_hold, Code.PARTY_ON_HOLD),
	):
		if flag:
			return not_certain(reason(code, party=party.name))
	return certain(True, reason(Code.PARTY_ACTIVE, party=party.name))


def decide_party(context: Context, parameters: Mapping[str, object], proposal: Proposal, evidence):
	"""The payment to the party of a proposal, allocated as the payment to the party of an IBAN allocates it or on
	account: the decision, how to make its voucher for a rule, and whether the party may be paid."""
	shape = proposal.shape
	parties = tuple(
		party
		for party in context.parties
		if (party.party_type, party.name) == (shape.party_type, shape.party)
	)
	if not parties:
		missing = not_certain(reason(Code.PARTY_NOT_OF_MASTER_DATA, party=shape.party))
		return not_certain(*evidence, *missing.reasons), None, missing
	settings = context.settings
	allocation = allocate_party_payment(
		context.row,
		parties,
		tuple(item.record for item in context.invoices),
		InvoiceSettings(settings.sales_invoice_pattern, settings.purchase_invoice_pattern),
		PaymentWindow(DEFAULT_INVOICE_AFTER_PAYMENT, None),
		on_account=True,
	)
	reasons = (
		*evidence,
		*(item for item in allocation.reasons if item.code is not Code.PARTY_FROM_MASTER_DATA),
	)
	target = party_target(parties[0])
	if not allocation.certain:
		return not_certain(*reasons), None, target
	value = allocation.value
	return (
		certain(value, *reasons),
		lambda rule: payment_entry(context, parameters, rule, value),
		target,
	)


def decide_account(context: Context, parameters: Mapping[str, object], proposal: Proposal, evidence):
	"""The posting to the account of a proposal as a Bank Entry: the decision, how to make its voucher for a rule,
	and whether the account may be posted to."""
	row, company, account = context.row, context.settings.company, proposal.shape.account
	try:
		bank_ledger = ledger(context, Role.BANK, row.account)
	except Unresolved:
		bank_ledger = None
	info = context.linked_accounts.get(account or "")
	target = account_allowed(account, info, company, bank_ledger)
	posting = classify_fixed_posting(
		row, account, context.linked_accounts, company, frozenset({DEPOSIT, WITHDRAWAL}), bank_ledger
	)
	if not posting.certain:
		return not_certain(*evidence, *posting.reasons), None, target
	return (
		certain(posting.value, *evidence, *posting.reasons),
		journal_voucher(context, parameters, posting.value),
		target,
	)


def _excluded(context: Context):
	found = context.history
	if found is None or found.key is None:
		return reason(Code.HISTORY_NO_COUNTERPARTY)
	if found.known_as in OWN_RULES:
		return reason(Code.HISTORY_COUNTERPARTY_OF_OWN_RULE, kind=found.known_as)
	if found.stopped:
		return reason(Code.COUNTERPARTY_STOPPED)
	if len(found.master_parties) > 1:
		return reason(Code.HISTORY_SHARED_IDENTIFIER, count=len(found.master_parties))
	return None


def _shown(proposal: Proposal | None) -> dict[str, object] | None:
	if proposal is None:
		return None
	shape = proposal.shape
	return {
		"shape": {
			"kind": shape.kind,
			"party_type": shape.party_type,
			"party": shape.party,
			"account": shape.account,
		},
		"bookings": [
			{
				"bank_transaction": item.bank_transaction,
				"booking_date": item.booking_date,
				"vouchers": [list(voucher) for voucher in item.vouchers],
			}
			for item in proposal.bookings
		],
	}


def build_history_proposal(context: Context, parameters: Mapping[str, object]) -> dict[str, object]:
	"""The booking the latest earlier rows of the counterparty agree on, with the amount and date of this row: a
	Payment Entry to or from their party, allocated as the payment to the party of an IBAN allocates it, or a Bank
	Entry between the bank and their account. Always only proposed; the preview names the earlier bookings it rests
	on, and whether the party or the account may be booked (`bank.history_target_allowed`)."""
	limits = thresholds(parameters)
	proposed: list[Proposal] = []
	targets: list[Result] = []

	def decide():
		if not isinstance(limits, Thresholds):
			return not_certain(limits), None
		excluded = _excluded(context)
		if excluded is not None:
			return not_certain(excluded), None
		found = context.history
		result = propose(context.row.booking_date, found.bookings, limits)  # type: ignore[union-attr]
		if not result.certain:
			return result, None
		proposal = result.value
		proposed.append(proposal)
		shape = proposal.shape
		if shape.kind == ACCOUNT:
			decided, voucher_of, target = decide_account(context, parameters, proposal, result.reasons)
		else:
			master = found.master_parties  # type: ignore[union-attr]
			if master and master != ((shape.party_type, shape.party),):
				party_type, party = master[0]
				return not_certain(reason(Code.HISTORY_OTHER_PARTY, party=party, party_type=party_type)), None
			decided, voucher_of, target = decide_party(context, parameters, proposal, result.reasons)
		targets.append(target)
		return decided, voucher_of

	preview = build_preview(HISTORY_PROPOSAL, context, parameters, decide)
	preview["proposal_only"] = True
	preview["history"] = _shown(proposed[0] if proposed else None)
	preview["parties"] = [
		{
			"party_type": party.party_type,
			"party": party.name,
			"disabled": party.disabled,
			"frozen": party.frozen,
			"payments_on_hold": party.payments_on_hold,
		}
		for party in context.parties
	]
	if targets:
		preview["checks"] |= {TARGET_ALLOWED: guard_entry(targets[0])}
	return preview


DECLINED = frozenset(
	{
		Code.HISTORY_NO_COUNTERPARTY,
		Code.HISTORY_TOO_SHORT,
		Code.HISTORY_NOT_UNANIMOUS,
		Code.HISTORY_COUNTERPARTY_OF_OWN_RULE,
		Code.HISTORY_SHARED_IDENTIFIER,
		Code.HISTORY_OTHER_PARTY,
		Code.COUNTERPARTY_STOPPED,
	}
)
"""The first reasons of a preview whose history gives nothing to propose; a preview whose history agrees but makes
no voucher, or whose parameters are not valid, is proposed, so that a person sees why."""


def declines(preview: Mapping[str, object]) -> CoreReason | None:
	"""The reason the history gives nothing to propose, as the core takes it (`Action.declines`): the first reason of a
	preview without a voucher when it is one of `DECLINED`, with its parameters as the detail of a check result."""
	reasons = preview.get("reasons")
	if preview.get("voucher") is not None or not isinstance(reasons, list | tuple) or not reasons:
		return None
	first = reasons[0]
	if not isinstance(first, Mapping) or first.get("code") not in DECLINED:
		return None
	params = first.get("params")
	detail = "; ".join(f"{key}={value}" for key, value in sorted((params or {}).items()))
	return CoreReason(str(first["code"]), detail)


def iban_known(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when the voucher pays no party, or when the master data carry the row's IBAN or account number for the
	party it pays; fails otherwise, which bars only automation and lets a person who confirms remember the IBAN for
	the party."""
	voucher = preview.get("voucher")
	if not isinstance(voucher, Mapping):
		return check_unknown(IBAN_KNOWN, "voucher")
	if voucher.get("doctype") != PAYMENT_ENTRY:
		return check_result(IBAN_KNOWN, True, Code.NO_PARTY_PAID.value)
	party = voucher.get("party")
	known = facts.get("counterparty_party")
	if isinstance(party, str) and party and known == party:
		return check_result(IBAN_KNOWN, True, Code.COUNTERPARTY_IBAN_OF_PARTY.value, {"party": party})
	return check_result(IBAN_KNOWN, False, Code.COUNTERPARTY_IBAN_NOT_OF_PARTY.value, {"party": party})


def _starter(settings: BankPostingSettings) -> StarterContent:
	return StarterContent(
		HISTORY_PROPOSAL,
		tuple(
			condition
			for group, fact in enumerate(COUNTERPARTY_FACTS, start=1)
			for condition in (
				StarterCondition("direction", IS_SET, "", group),
				StarterCondition(fact, IS_SET, "", group),
			)
		),
		{"min_history": MIN_HISTORY, "window": WINDOW, "max_age_days": MAX_AGE_DAYS},
	)


ACTION = PackAction(
	HISTORY_PROPOSAL,
	build_history_proposal,
	PARAMETERS,
	title="Proposal from earlier bookings of the counterparty",
	summary="For a row no other rule takes, the booking the latest earlier rows of the same counterparty all received, "
	"with the amount and date of this row: a payment to or from their customer or supplier, allocated to the open "
	"invoices it finds or on account, or a Bank Entry to their account. Only ever proposed.",
	what="booking as before, {debit} against {credit}",
	checks=(
		ActionCheck(
			TARGET_ALLOWED, guard(TARGET_ALLOWED), "Party or account of the earlier bookings may be booked"
		),
		ActionCheck(IBAN_KNOWN, iban_known, "IBAN of the party in the master data"),
	),
	starter=(
		StarterEntry(
			"history",
			"Proposal from earlier bookings of the counterparty",
			f"As booked before, {SOURCE}",
			_starter,
		),
	),
	fallback=True,
	declines=declines,
)
