"""The values the chain reads of a site, as plain values without Frappe: the master data of the company, an account of
the chart, a tax template with the case it books, and a document seen before. The adapter of the site
(`chain_site.py`) reads the rows; what a row means is decided here, so that it is tested without a site.

A tax template is classified by its rows, never by its name. A template without rows books no tax. A template with
one row that adds a rate on the net total is domestic input tax at that rate. A template that adds and deducts the
same rate on the net total is a reverse charge, but which one (a service of the Union, of a third country, goods of
the Union) its rows do not say, so it stays unclassified and a person picks it. The template a document is booked with
is the one of the case whose rate is the rate the document prints; where two templates fit, none is chosen."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from automatisierungsbote.packs.documents import duplicates, fixed_rules, supplier
from automatisierungsbote.packs.documents.history import NO_TAX
from automatisierungsbote.packs.documents.line_accounts import ChartAccount
from automatisierungsbote.packs.documents.structure_templates import (
	BankAccount,
	CompanyMasterData,
	Entity,
)

ON_NET_TOTAL = "On Net Total"
ADD = "Add"
DEDUCT = "Deduct"


@dataclass(frozen=True)
class TaxRow:
	"""A row of a tax template: how the tax is charged, whether it is added or deducted, and its rate."""

	charge_type: str
	add_deduct: str
	rate: Decimal


@dataclass(frozen=True)
class TaxTemplate:
	"""A tax template of the company with its rows."""

	name: str
	rows: tuple[TaxRow, ...]


def classify(template: TaxTemplate) -> tuple[str, Decimal] | None:
	"""The tax case a template books and its rate, or None where its rows do not say."""
	rows = template.rows
	if not rows:
		return fixed_rules.NO_TAX, Decimal(0)
	if (
		len(rows) == 1
		and rows[0].charge_type == ON_NET_TOTAL
		and rows[0].add_deduct == ADD
		and rows[0].rate > 0
	):
		return fixed_rules.DOMESTIC, rows[0].rate
	return None


def net_rate(template: TaxTemplate) -> Decimal | None:
	"""What a template adds to the net total, in percent: the rates of its rows on the net total, added less deducted;
	None where a row charges otherwise, so that the tax of a document cannot be worked out from the net total alone."""
	rate = Decimal(0)
	for row in template.rows:
		if row.charge_type != ON_NET_TOTAL or row.add_deduct not in (ADD, DEDUCT):
			return None
		rate += row.rate if row.add_deduct == ADD else -row.rate
	return rate


def tax_template_map(templates: Iterable[TaxTemplate], rates: Iterable[Decimal]) -> dict[str, str]:
	"""The template to book each tax case with, for a document that prints the VAT `rates`: the template of no tax,
	and the domestic template of the one non-zero rate the document prints, each only where exactly one template
	fits. The case of no tax is otherwise compared as a history line without a template (`history.NO_TAX`)."""
	wanted = {rate for rate in rates if rate > 0}
	found: dict[str, list[str]] = {}
	for template in templates:
		classified = classify(template)
		if classified is None:
			continue
		case, rate = classified
		if case == fixed_rules.NO_TAX or (case == fixed_rules.DOMESTIC and wanted == {rate}):
			found.setdefault(case, []).append(template.name)
	return {fixed_rules.NO_TAX: NO_TAX} | {case: names[0] for case, names in found.items() if len(names) == 1}


def chart_account(row: Mapping[str, object]) -> ChartAccount:
	"""An account of the chart from the fields of its row: `name`, `account_number`, `account_name`, `root_type`,
	`is_group` and `disabled`."""
	return ChartAccount(
		str(row["name"]),
		str(row.get("account_number") or ""),
		str(row.get("account_name") or row["name"]),
		str(row.get("root_type") or ""),
		bool(row.get("is_group")),
		bool(row.get("disabled")),
	)


def entity(
	row: Mapping[str, object], addresses: Sequence[str] = (), accounts: Sequence[BankAccount] = ()
) -> Entity:
	"""A company as the master data hold it, from the fields `company_name`, `tax_id`, `email`, `phone_no` and
	`website`."""
	return Entity(
		str(row.get("company_name") or row.get("name") or ""),
		vat_id=str(row.get("tax_id") or ""),
		email=str(row.get("email") or ""),
		phone=str(row.get("phone_no") or ""),
		website=str(row.get("website") or ""),
		addresses=tuple(addresses),
		bank_accounts=tuple(accounts),
	)


def master_data(company: Entity, group: Iterable[Entity] = ()) -> CompanyMasterData:
	"""The master data the model is told of: the company and the other entities of the group."""
	return CompanyMasterData(company, tuple(group))


def seen_document(
	row: Mapping[str, object], supplier_record: supplier.SupplierRecord | None
) -> duplicates.SeenDocument:
	"""A purchase invoice that exists, as a document seen: its name, the keys of its seller (the supplier, its VAT ID
	and its name), its number as the supplier printed it and whether it is a return."""
	named = {
		"seller": {
			"vat_id": supplier_record.vat_id if supplier_record else "",
			"name": supplier_record.supplier_name if supplier_record else "",
		}
	}
	return duplicates.SeenDocument(
		str(row["name"]),
		duplicates.seller_keys(named, str(row["supplier"])),
		str(row.get("bill_no") or ""),
		"credit_note" if row.get("is_return") else "invoice",
	)
