"""The action `bank.transfer_leg`: one leg of a transfer between own accounts, bank to bank or a payment service to a
bank, as a Bank Entry through the transit account."""

from collections.abc import Callable, Mapping

from automatisierungsbote.packs.accounting.actions.parts import (
	EQUALS,
	ONE_OF,
	SOURCE,
	Built,
	PackAction,
	StarterCondition,
	StarterContent,
	StarterEntry,
	unique_lines,
)
from automatisierungsbote.packs.accounting.normalise import same
from automatisierungsbote.packs.accounting.plans import REMARK, Context, build_preview, journal_voucher
from automatisierungsbote.packs.accounting.records import BankRow, OwnAccount
from automatisierungsbote.packs.accounting.results import Result, Status, certain
from automatisierungsbote.packs.accounting.settings import BankPostingSettings
from automatisierungsbote.packs.accounting.transfers import (
	ServiceTransferSettings,
	TransferPairing,
	pair_own_transfer,
	pair_service_transfer,
	transfer_leg_posting,
)

TRANSFER_LEG = "bank.transfer_leg"


def pair_leg(
	row: BankRow,
	own_accounts: tuple[OwnAccount, ...],
	candidates: tuple[BankRow, ...],
	settings: BankPostingSettings,
) -> Result[TransferPairing]:
	"""Whether a row is a leg of a transfer between own accounts, and which candidate is its other leg: a row of the
	payment service as a transfer of the service, any other row as a transfer between two bank accounts and, where
	that does not apply, as the bank side of a transfer of the service."""
	service = ServiceTransferSettings(
		settings.service_bank_account or "",
		settings.service_event_codes,
		settings.service_counterparty_ibans,
		settings.window_days,
	)
	if settings.service_bank_account and same(row.account, settings.service_bank_account):
		return pair_service_transfer(row, own_accounts, candidates, service)
	result = pair_own_transfer(row, own_accounts, candidates, settings.window_days)
	if result.status is Status.NOT_APPLICABLE and settings.service_bank_account:
		return pair_service_transfer(row, own_accounts, candidates, service)
	return result


def build_transfer_leg(context: Context, parameters: Mapping[str, object]) -> dict[str, object]:
	"""One leg of a transfer between own accounts, bank to bank or a payment service to a bank: a Bank Entry on the
	leg's own date between the bank's ledger account and the transit account."""

	def decide():
		result = pair_leg(context.row, context.own_accounts, context.candidates, context.settings)
		if not result.certain:
			return result, None
		posting = transfer_leg_posting(result.value)
		if not posting.certain:
			return posting, None
		mirror = result.value.mirror
		combined = certain(posting.value, *result.reasons, *posting.reasons)
		voucher_of = journal_voucher(context, parameters, posting.value)

		def with_mirror(rule):
			voucher = voucher_of(rule)
			if voucher is not None:
				voucher["mirror"] = mirror.key if mirror else None
			return voucher

		return combined, with_mirror

	return build_preview(TRANSFER_LEG, context, parameters, decide)


def _transfer(settings: BankPostingSettings) -> Built:
	if not settings.transit_account:
		return ("transit_account",)
	return StarterContent(TRANSFER_LEG, (StarterCondition("counterparty_is_own_account", EQUALS, "yes"),))


def _service(fact: str, field: str, values: Callable[[BankPostingSettings], tuple[str, ...]]):
	def build(settings: BankPostingSettings) -> Built:
		needed = {
			"transit_account": settings.transit_account,
			"service_bank_account": settings.service_bank_account,
			field: values(settings),
		}
		missing = tuple(name for name, value in needed.items() if not value)
		if missing:
			return missing
		return StarterContent(TRANSFER_LEG, (StarterCondition(fact, ONE_OF, unique_lines(values(settings))),))

	return build


def _suggests(
	voucher: Mapping[str, object], settings: BankPostingSettings, others: frozenset[str] | None
) -> bool:
	return bool(settings.transit_account) and others == {settings.transit_account}


ACTION = PackAction(
	TRANSFER_LEG,
	build_transfer_leg,
	(REMARK,),
	title="Transfer between own accounts",
	summary="One leg of a transfer between own accounts: a Bank Entry on the date of the row, reconciled with it; a "
	"withdrawal debits the transit account and credits the bank account, a deposit debits the bank account and "
	"credits the transit account.",
	what="transfer between own accounts, {debit} against {credit}",
	starter=(
		StarterEntry(
			"transfer",
			"Transfer between own bank accounts",
			f"Transfer between own accounts, {SOURCE}",
			_transfer,
		),
		StarterEntry(
			"service_transfer",
			"Payment service transfer: the record of the service",
			f"Payment service transfer, {SOURCE}",
			_service(
				"service_event_code", "service_event_codes", lambda settings: settings.service_event_codes
			),
		),
		StarterEntry(
			"service_transfer_bank",
			"Payment service transfer: the row of the bank",
			f"Payment service transfer, {SOURCE}",
			_service(
				"counterparty_iban",
				"service_counterparty_ibans",
				lambda settings: settings.service_counterparty_ibans,
			),
		),
	),
	suggests=_suggests,
)
