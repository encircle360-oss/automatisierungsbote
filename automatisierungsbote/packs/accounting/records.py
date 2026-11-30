"""The plain records the accounting pack decides on. They hold what a site knows, as it knows it: an empty field
(`None` or a blank string) means the value is not known, never that the bank sent none."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum


@dataclass(frozen=True)
class BankRow:
	"""A row of a bank statement or of a payment service. The amount is either `amount`, signed (a deposit is
	positive), or `deposit` and `withdrawal`, both unsigned; when both forms are given they must agree."""

	key: str
	account: str
	company: str
	booking_date: date | None = None
	value_date: date | None = None
	amount: Decimal | None = None
	deposit: Decimal | None = None
	withdrawal: Decimal | None = None
	currency: str | None = None
	counterparty_name: str | None = None
	counterparty_iban: str | None = None
	text: str | None = None
	reference: str | None = None
	end_to_end_reference: str | None = None
	mandate_reference: str | None = None
	creditor_id: str | None = None
	bank_transaction_code: str | None = None
	source_event_code: str | None = None
	source_bank_reference: str | None = None
	related_source_record_id: str | None = None


class InvoiceKind(StrEnum):
	SALES = "sales"
	PURCHASE = "purchase"


@dataclass(frozen=True)
class OpenInvoice:
	"""An invoice with an outstanding amount. `number` is the number the counterparty quotes: the invoice name for a
	sales invoice, the supplier's number for a purchase invoice. `on_hold` says that a purchase invoice is held from
	payment; `discount_until` is the last day a cash discount of its payment terms applies, None without one."""

	number: str
	kind: InvoiceKind
	company: str
	party: str
	outstanding: Decimal
	currency: str
	party_ibans: tuple[str, ...] = ()
	posting_date: date | None = None
	due_date: date | None = None
	on_hold: bool = False
	discount_until: date | None = None


@dataclass(frozen=True)
class KnownParty:
	"""A Customer or Supplier whose Bank Account carries the counterparty's account: whether it is disabled or frozen,
	and for a supplier whether its payments are on hold today."""

	party_type: str
	name: str
	disabled: bool = False
	frozen: bool = False
	payments_on_hold: bool = False


@dataclass(frozen=True)
class OpenLiability:
	"""A posted liability that is not paid yet, such as the wage tax of a month. `account_role` names the liability
	account by its role; `period` is a month as `YYYY-MM` or a quarter as `YYYY-Qn`."""

	account_role: str
	company: str
	amount: Decimal
	period: str
	party: str | None = None


@dataclass(frozen=True)
class OwnAccount:
	"""A bank account or a payment service account of a company, with the ledger account it posts to."""

	key: str
	company: str
	currency: str
	iban: str | None = None
	account_number: str | None = None
	ledger_account: str | None = None
