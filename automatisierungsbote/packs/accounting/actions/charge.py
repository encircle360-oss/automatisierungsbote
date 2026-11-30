"""What the actions `bank.fee` and `bank.interest` share: the parameters of a charge, the preview of a charge from
them, and the starter rule of a charge."""

from collections.abc import Mapping
from decimal import Decimal

from automatisierungsbote.core.registry import Parameter, ParameterType
from automatisierungsbote.packs.accounting.actions.parts import (
	EQUALS,
	PATTERN,
	Built,
	StarterCondition,
	StarterContent,
)
from automatisierungsbote.packs.accounting.charges import ChargeKind, ChargeSettings, classify_charge
from automatisierungsbote.packs.accounting.normalise import normalise_amount
from automatisierungsbote.packs.accounting.plans import REMARK, Context, build_preview, journal_voucher
from automatisierungsbote.packs.accounting.settings import BankPostingSettings

CHARGE_PARAMETERS = (
	Parameter(
		"codes",
		ParameterType.LINES,
		"Bank Transaction Codes",
		"The bank transaction codes that mark a row of this kind, one per line.",
	),
	Parameter(
		"phrases",
		ParameterType.LINES,
		"Phrases of the Text",
		"The words that mark a row of this kind in its text, one per line; each matches as whole words, "
		"whatever the case.",
	),
	Parameter(
		"other_phrases",
		ParameterType.LINES,
		"Phrases of the Other Kind",
		"The words that mark a row of the other kind in its text, interest for a fee and a fee for interest, one per "
		"line; a row that names both kinds is left to a person.",
	),
	Parameter(
		"max_amount",
		ParameterType.NUMBER,
		"Largest Amount",
		"The most a row of this kind may be, in the currency of the row; without it no row is certain.",
	),
	Parameter(
		"accept_unknown_counterparty",
		ParameterType.CHECK,
		"Accept a Row Without a Counterparty",
		"A row that names no counterparty is taken as a row of the account's own bank.",
	),
	REMARK,
)


def build_charge(action: str, kind: ChargeKind, context: Context, parameters: Mapping[str, object]):
	"""The preview of a fee or of interest; interest is only ever proposed."""

	def decide():
		row = context.row
		own_bank = context.settings.own_bank(row.account)
		bound = normalise_amount(parameters.get("max_amount"))
		codes, phrases = _strings(parameters.get("codes")), _strings(parameters.get("phrases"))
		other = _strings(parameters.get("other_phrases"))
		fee = kind is ChargeKind.FEE
		settings = ChargeSettings(
			account=row.account,
			max_fee=bound if fee else Decimal(0),
			max_interest=Decimal(0) if fee else bound,
			fee_codes=codes if fee else (),
			fee_phrases=phrases if fee else other,
			interest_codes=() if fee else codes,
			interest_phrases=other if fee else phrases,
			bank_names=own_bank.names,
			bank_ibans=own_bank.ibans,
			accept_unknown_counterparty=parameters.get("accept_unknown_counterparty") is True,
		)
		result = classify_charge(row, settings)
		if not result.certain:
			return result, None
		return result, journal_voucher(context, parameters, result.value.posting)

	preview = build_preview(action, context, parameters, decide)
	preview["proposal_only"] = kind is ChargeKind.INTEREST
	return preview


def _strings(value: object) -> tuple[str, ...]:
	return tuple(item for item in value if isinstance(item, str)) if isinstance(value, list | tuple) else ()


def charge_starter(
	action: str,
	field: str,
	direction: str,
	pattern: str,
	phrases: tuple[str, ...],
	bound: int,
	other: tuple[str, ...] = (),
	more: tuple[StarterCondition, ...] = (),
):
	"""How the settings build the starter rule of a charge: it needs the account of the charge in `field`; `more` are
	the conditions it adds to the direction and the text."""

	def build(settings: BankPostingSettings) -> Built:
		if not getattr(settings, field):
			return (field,)
		parameters: dict[str, object] = {
			"phrases": list(phrases),
			"max_amount": bound,
			"accept_unknown_counterparty": True,
		}
		if other:
			parameters["other_phrases"] = list(other)
		return StarterContent(
			action,
			(
				StarterCondition("direction", EQUALS, direction),
				StarterCondition("description", PATTERN, pattern),
				*more,
			),
			parameters,
		)

	return build
