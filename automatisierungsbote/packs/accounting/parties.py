"""The payment to the party of the counterparty: which open invoices of the party a row pays, decided in stages.

The parties are those whose Bank Accounts carry the row's IBAN or account number in ERPNext's master data: one party,
or several that share the account, such as the sellers behind one marketplace. Suppliers are paid against purchase
invoices, customers against sales invoices; an Employee, or parties of different types, are no case of the payment.

The candidates are the open invoices of the parties in the row's currency, dated within the window of the payment:
not later than `invoice_after_payment` days after it and, when the rule sets it, not earlier than
`payment_after_invoice` days before it. The first stage that applies decides:

1. **Named:** the row names invoices of the parties by their whole number (the document name of a sales invoice, the
   supplier's number of a purchase invoice, or the pattern of the settings where one is set). Certain when the
   amount equals the sum of their outstanding amounts, one allocation each; one named invoice paid in part is
   certain only when its payment terms offer no cash discount on the date of the row. More than outstanding, several
   invoices paid in part, an invoice of another party, a number of no open invoice, an invoice held from payment or
   outside the window are not certain.
2. **Amount:** no number named, and exactly one candidate has the amount outstanding: certain. Several such
   candidates, as for a customer billed the same amount every month, are decided by the period only:
   - the text names one month, by its number and year (`01/2027`, `2027-01`), by its name and year (`Januar 2027`,
     `January 2027`) or by a phrase of the current month the rule lists (`period_phrases`), which stands for the
     month of the row's date, and exactly one of them is dated in that month: certain;
   - the text names no month, and exactly one of them is dated in the month of the row's date: proposed only,
     because a date alone is weaker evidence than words the payer chose;
   - otherwise none of them is taken.
3. **Cash discount:** a candidate whose terms still offer a discount and whose outstanding amount is above the
   amount could be paid with the discount, which a later stage of the app computes: not certain.
4. **No invoice:** a payment of one party is a payment on account, certain only when the rule allows it; otherwise
   it waits for its invoice, and the sweep looks at the row again. Parties that share the account are never paid on
   account, because only an invoice tells which of them is paid.

The party of a shared account comes from its invoice, so such a payment is only ever proposed."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from automatisierungsbote.packs.accounting.invoices import TEXT_FIELDS, InvoiceSettings, named_invoices
from automatisierungsbote.packs.accounting.normalise import (
	months_by_name,
	normalise_amount,
	normalise_currency,
	normalise_date,
	normalise_text,
	periods,
	reference_appears,
	same,
)
from automatisierungsbote.packs.accounting.records import BankRow, InvoiceKind, KnownParty, OpenInvoice
from automatisierungsbote.packs.accounting.results import (
	Code,
	Reason,
	Result,
	certain,
	not_applicable,
	not_certain,
	reason,
)
from automatisierungsbote.packs.accounting.shared import amount_of, booking_date_of, currency_of

INVOICE_KINDS = {"Supplier": InvoiceKind.PURCHASE, "Customer": InvoiceKind.SALES}
"""The kind of the invoices each party type is paid against."""
DEFAULT_INVOICE_AFTER_PAYMENT = 31
DEFAULT_PERIOD_PHRASES = ("current month", "this month", "laufender Monat", "lfd. Monat", "aktueller Monat")
"""The phrases that name the month of the row's date, where the rule lists none."""
CUSTOMER_PERIOD_PHRASES = (
	*DEFAULT_PERIOD_PHRASES,
	"aktuellen Monat",
	"aktueller Kalendermonat",
	"aktuellen Kalendermonat",
	"laufenden Monat",
	"laufender Kalendermonat",
	"laufenden Kalendermonat",
)
"""The phrases of the starter rule of customer payments: those of the defaults and the forms of the current calendar
month that the texts of collections and standing orders write."""
CUSTOMER_LAST_MONTH_PHRASES = (
	"letzten Monat",
	"letzten Kalendermonat",
	"letzter Monat",
	"letzter Kalendermonat",
	"vergangenen Monat",
	"vergangenen Kalendermonat",
	"vergangener Monat",
	"vergangener Kalendermonat",
	"Vormonat",
	"last month",
	"previous month",
)
"""The phrases of the month before the payment in the starter rule of customer payments; a rule without the parameter
lists none."""


@dataclass(frozen=True)
class PaymentWindow:
	"""How far an invoice's date may lie from the date of its payment: at most `invoice_after_payment` days after it,
	and, when set, at most `payment_after_invoice` days before it."""

	invoice_after_payment: int = DEFAULT_INVOICE_AFTER_PAYMENT
	payment_after_invoice: int | None = None

	def contains(self, invoice_date: object, payment_date: date) -> bool:
		"""Whether an invoice of that date lies within the window of a payment of that date; an invoice without a
		date never does."""
		day = normalise_date(invoice_date)
		if day is None or day > payment_date + timedelta(days=self.invoice_after_payment):
			return False
		return self.payment_after_invoice is None or day >= payment_date - timedelta(
			days=self.payment_after_invoice
		)


@dataclass(frozen=True)
class Allocation:
	"""What a payment to a party is: the party, the invoices with the amount allocated to each (none for a payment on
	account), and whether the party came out of several that share the counterparty's account."""

	party_type: str
	party: str
	invoices: tuple[tuple[OpenInvoice, Decimal], ...] = ()
	shared: bool = False
	by_date: bool = False

	@property
	def proposal_only(self) -> bool:
		"""Whether the payment may only be proposed: its party came out of a shared account, or its invoice only
		from the month of the row's date."""
		return self.shared or self.by_date


def _outstanding(invoice: OpenInvoice) -> Decimal:
	return normalise_amount(invoice.outstanding) or Decimal(0)


def _numbers(invoices: Iterable[OpenInvoice]) -> tuple[str, ...]:
	return tuple(sorted(invoice.number for invoice in invoices))


def _number(invoice: OpenInvoice) -> str:
	return (normalise_text(invoice.number) or "").casefold()


def _month(day: date) -> str:
	return f"{day.year}-{day.month:02d}"


def _month_before(day: date) -> str:
	return _month(day.replace(day=1) - timedelta(days=1))


def _says(texts: Iterable[object], phrases: Iterable[str]) -> bool:
	return any(
		reference_appears(phrase, normalise_text(value) or "") for phrase in phrases for value in texts
	)


def named_months(
	row: BankRow, day: date, phrases: Iterable[str], last_month_phrases: Iterable[str] = ()
) -> frozenset[str]:
	"""The periods that the row's texts name: months as `YYYY-MM`, by number and year, by name and year, or by one
	of the phrases of the current month, which stands for the month of the row's date; and quarters as `YYYY-Qn`,
	which name no month, so that a text naming one decides no invoice by its month. A phrase of the last month
	stands for the month before the row's date, only where the texts name no period by number or name, which wins
	over it."""
	texts = [getattr(row, name) for name in TEXT_FIELDS]
	written = set(periods(*texts)) | months_by_name(*texts)
	found = set(written)
	if _says(texts, phrases):
		found.add(_month(day))
	if not written and _says(texts, last_month_phrases):
		found.add(_month_before(day))
	return frozenset(found)


def _discount_possible(invoice: OpenInvoice, day: date) -> bool:
	until = normalise_date(invoice.discount_until)
	return until is not None and until >= day


def allocate_party_payment(
	row: BankRow,
	parties: Iterable[KnownParty],
	invoices: Iterable[OpenInvoice],
	settings: InvoiceSettings,
	window: PaymentWindow,
	*,
	on_account: bool,
	period_phrases: Iterable[str] = DEFAULT_PERIOD_PHRASES,
	last_month_phrases: Iterable[str] = (),
) -> Result[Allocation]:
	"""Which open invoices of the parties the row pays, by the stages of the module; `on_account` says whether the
	rule allows a payment of one party without an invoice to be certain, `period_phrases` which phrases name the
	month of the row's date."""
	found = list(parties)
	if not found:
		return not_applicable(reason(Code.NO_PARTY_OF_COUNTERPARTY))
	types = {party.party_type for party in found}
	if len(types) != 1 or next(iter(types)) not in INVOICE_KINDS:
		return not_applicable(reason(Code.PARTY_TYPE_NOT_PAID, party_type=tuple(sorted(types))))
	party_type = next(iter(types))
	names = {party.name for party in found}
	if len(names) == 1:
		evidence = (reason(Code.PARTY_FROM_MASTER_DATA, party=found[0].name, party_type=party_type),)
	else:
		evidence = (reason(Code.SHARED_IDENTIFIER, count=len(names), party_type=party_type),)
	amount, currency, day = amount_of(row), currency_of(row), booking_date_of(row)
	if isinstance(amount, Reason):
		return not_certain(*evidence, amount)
	if isinstance(currency, Reason):
		return not_certain(*evidence, currency)
	if isinstance(day, Reason):
		return not_certain(*evidence, day)
	kind = INVOICE_KINDS[party_type]
	pays_invoices = (amount < 0) == (kind is InvoiceKind.PURCHASE)
	company = [invoice for invoice in invoices if same(invoice.company, row.company)]
	pattern = settings.sales_pattern if kind is InvoiceKind.SALES else settings.purchase_pattern
	named = named_invoices(row, company, kind, pattern)
	if isinstance(named, Reason):
		return not_certain(*evidence, named)
	months = named_months(row, day, period_phrases, last_month_phrases)
	stage = _Stage(party_type, frozenset(names), kind, amount, currency, day, window, evidence, months)
	invoices_named, numbers = named
	if invoices_named or numbers:
		return stage.named(invoices_named, numbers, pays_invoices)
	own = [invoice for invoice in company if same(invoice.kind, kind) and invoice.party in names]
	fitting = [
		invoice
		for invoice in own
		if pays_invoices
		and window.contains(invoice.posting_date, day)
		and normalise_currency(invoice.currency) == currency
		and not invoice.on_hold
	]
	return stage.unnamed(fitting, on_account=on_account)


@dataclass(frozen=True)
class _Stage:
	party_type: str
	names: frozenset[str]
	kind: InvoiceKind
	amount: Decimal
	currency: str
	day: date
	window: PaymentWindow
	evidence: tuple[Reason, ...]
	months: frozenset[str] = frozenset()

	@property
	def shared(self) -> bool:
		return len(self.names) > 1

	def _failed(self, *reasons: Reason, candidates: tuple[OpenInvoice, ...] = ()) -> Result[Allocation]:
		return not_certain(*self.evidence, *reasons, candidates=candidates)

	def _paid(
		self, invoices: tuple[tuple[OpenInvoice, Decimal], ...], *reasons: Reason, by_date: bool = False
	) -> Result[Allocation]:
		party = invoices[0][0].party if invoices else next(iter(self.names))
		allocation = Allocation(self.party_type, party, invoices, self.shared, by_date)
		return certain(allocation, *self.evidence, *reasons)

	def named(
		self, invoices: tuple[OpenInvoice, ...], numbers: tuple[str, ...], pays_invoices: bool
	) -> Result[Allocation]:
		"""Stage 1: the invoices the row names, or why they cannot be paid."""
		others = [invoice for invoice in invoices if invoice.party not in self.names]
		if others:
			first = min(others, key=lambda item: item.number)
			return self._failed(reason(Code.INVOICE_OF_OTHER_PARTY, number=first.number, party=first.party))
		known = {_number(invoice) for invoice in invoices}
		missing = sorted(number for number in numbers if number not in known)
		if missing:
			return self._failed(reason(Code.NAMED_INVOICE_NOT_OPEN, number=missing[0]), candidates=invoices)
		if len({invoice.party for invoice in invoices}) > 1:
			return self._failed(
				reason(Code.SEVERAL_INVOICES_NAMED, numbers=_numbers(invoices)), candidates=invoices
			)
		problem = self._problem(invoices, pays_invoices)
		if problem is not None:
			return self._failed(problem, candidates=invoices)
		total = sum((_outstanding(invoice) for invoice in invoices), Decimal(0))
		paid = abs(self.amount)
		named = reason(Code.INVOICES_NAMED, numbers=_numbers(invoices), amount=total)
		if paid == total:
			return self._paid(tuple((invoice, _outstanding(invoice)) for invoice in invoices), named)
		if paid > total:
			overpaid = reason(Code.OVERPAYMENT, amount=paid, outstanding=total)
			return self._failed(named, overpaid, candidates=invoices)
		if len(invoices) > 1:
			return self._failed(
				named, reason(Code.PARTIAL_PAYMENT, amount=paid, outstanding=total), candidates=invoices
			)
		invoice = invoices[0]
		if _discount_possible(invoice, self.day):
			return self._failed(
				named,
				reason(Code.CASH_DISCOUNT_POSSIBLE, number=invoice.number, date=invoice.discount_until),
				candidates=invoices,
			)
		return self._paid(
			((invoice, paid),), named, reason(Code.PARTIAL_PAYMENT_NAMED, amount=paid, outstanding=total)
		)

	def _problem(self, invoices: tuple[OpenInvoice, ...], pays_invoices: bool) -> Reason | None:
		if not pays_invoices:
			return reason(Code.DIRECTION_DOES_NOT_FIT, kind=self.kind, amount=self.amount)
		for invoice in sorted(invoices, key=lambda item: item.number):
			invoice_currency = normalise_currency(invoice.currency)
			if invoice_currency != self.currency:
				return reason(Code.CURRENCY_MISMATCH, row=self.currency, invoice=invoice_currency)
			if invoice.on_hold:
				return reason(Code.INVOICE_ON_HOLD, number=invoice.number)
			if not self.window.contains(invoice.posting_date, self.day):
				return reason(Code.INVOICE_OUTSIDE_WINDOW, number=invoice.number, date=invoice.posting_date)
			if _outstanding(invoice) <= 0:
				return reason(Code.FIELD_INVALID, field="outstanding")
		return None

	def _by_period(self, exact: tuple[OpenInvoice, ...], paid: Decimal) -> Result[Allocation]:
		"""Several open invoices of the amount: the one of the month the text names, or, proposed only, the one of
		the month of the row's date; otherwise none."""
		several = reason(
			Code.SEVERAL_INVOICES_FIT,
			count=len(exact),
			amount=paid,
			numbers=tuple(item.number for item in exact),
		)
		named = bool(self.months)
		month = (next(iter(self.months)) if len(self.months) == 1 else None) if named else _month(self.day)
		dated = [
			item
			for item in exact
			if (day := normalise_date(item.posting_date)) is not None and _month(day) == month
		]
		if len(dated) != 1:
			if named and month is not None and not dated:
				return self._failed(
					reason(Code.NAMED_PERIOD_WITHOUT_INVOICE, period=month), several, candidates=exact
				)
			return self._failed(several, candidates=exact)
		code = Code.INVOICE_OF_NAMED_PERIOD if named else Code.INVOICE_OF_BOOKING_MONTH
		return self._paid(
			((dated[0], paid),),
			several,
			reason(code, number=dated[0].number, period=month),
			by_date=not named,
		)

	def unnamed(self, fitting: list[OpenInvoice], *, on_account: bool) -> Result[Allocation]:
		"""Stages 2 to 4: the one invoice of the amount, a possible cash discount, or a payment on account."""
		paid = abs(self.amount)
		exact = tuple(
			sorted((item for item in fitting if _outstanding(item) == paid), key=lambda item: item.number)
		)
		if len(exact) == 1:
			return self._paid(
				((exact[0], paid),), reason(Code.INVOICE_AMOUNT_UNIQUE, number=exact[0].number, amount=paid)
			)
		if exact:
			return self._by_period(exact, paid)
		discounted = sorted(
			(item for item in fitting if _discount_possible(item, self.day) and _outstanding(item) > paid),
			key=lambda item: item.number,
		)
		if discounted:
			first = discounted[0]
			return self._failed(
				reason(Code.CASH_DISCOUNT_POSSIBLE, number=first.number, date=first.discount_until),
				candidates=tuple(discounted),
			)
		none = reason(Code.NO_OPEN_INVOICE, count=len(self.names))
		if self.shared:
			return self._failed(none)
		waiting = reason(Code.PAYMENT_ON_ACCOUNT, party=next(iter(self.names)), amount=paid)
		if on_account:
			return self._paid((), none, waiting)
		return self._failed(none, waiting)
