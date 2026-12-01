"""The values the chain reads of a site, as plain values without Frappe: the master data of the company, an account of
the chart, the tax templates of the company with the tax case each books, and a document seen before. The adapter of the
site (`chain_site.py`) reads the rows; what a row means is decided here, so that it is tested without a site.

**Tax templates.** A template is never recognised by its name: a company may rename them, and the standard ones are
named for what they are used for, not for what they post. It is recognised by what it posts, which its rows say: the
accounts, whether each adds or deducts, and the rates.

- A template without rows books no tax.
- A template whose rows all add a rate on the net total to input tax accounts (accounts of the root type Asset) is
  domestic input tax.
- A template that adds input tax and deducts tax owed at the same rates is a reverse charge. Which one is told by the
  accounts: the accounts of the intra-community acquisition of goods (`eu_goods`) or those of § 13b UStG (a service of
  the Union or of a third country, which the standard templates post identically). An account is known by its number in
  the standard German charts (SKR03, SKR04 and the chart "Standard with numbers" of ERPNext, `ACCOUNT_ROLES`), and by
  the words 13b and innergem. in its name where it has no known number.
- Anything else, such as the import of goods with its import turnover tax, is not identified.

Templates that post the same are equivalent, so the one the supplier used last is taken where it is among them and the
first by name otherwise. Templates that differ in what they post, or none, identify no template for the case: the
case is then a proposal that names the case, never a wrong template. On the standard German charts the cases domestic,
`eu_goods`, `eu_service_rc` and `third_country_rc` are identified (the last two by the same template); the tax case
without tax needs no template; a company whose accounts have no standard numbers and no telling words in their names
identifies no reverse charge."""

from collections.abc import Collection, Iterable, Mapping, Sequence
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
ASSET = "Asset"
LIABILITY = "Liability"

DOMESTIC_INPUT = "domestic_input"
IG_INPUT, IG_TAX = "ig_input", "ig_tax"
B13_INPUT, B13_TAX = "b13_input", "b13_tax"
ACCOUNT_ROLES: Mapping[str, str] = {
	**dict.fromkeys(("1576", "1571", "1406", "1401", "1520", "1521"), DOMESTIC_INPUT),
	**dict.fromkeys(("1574", "1572", "1404", "1402", "1530", "1531"), IG_INPUT),
	**dict.fromkeys(("1774", "1772", "3804", "3802", "2330", "2331"), IG_TAX),
	**dict.fromkeys(("1540", "1541", "1577", "1407", "1408"), B13_INPUT),
	**dict.fromkeys(("1787", "1785", "3837", "3835", "2340", "2341"), B13_TAX),
}
"""The standard German charts, by account number: the accounts of the tax templates of ERPNext for Germany."""
WORDS = (("13b", "b13"), ("innergem", "ig"))
"""What the name of an account says where its number is no standard one."""

NEEDS_TEMPLATE = (
	fixed_rules.DOMESTIC,
	fixed_rules.EU_GOODS,
	fixed_rules.EU_SERVICE_RC,
	fixed_rules.THIRD_COUNTRY_RC,
)
"""The tax cases that post tax and so need a template; the case without tax needs none."""


@dataclass(frozen=True)
class TaxRow:
	"""A row of a tax template: how the tax is charged, whether it is added or deducted, its rate, and the account it
	posts to with its number, its root type and its name, and the description and cost centre the row carries."""

	charge_type: str
	add_deduct: str
	rate: Decimal
	account: str = ""
	number: str = ""
	root_type: str = ""
	account_name: str = ""
	description: str = ""
	cost_center: str = ""
	account_rate: Decimal = Decimal(0)

	@property
	def effective(self) -> Decimal:
		"""The rate the row posts at: its own, and where that is 0 the rate of its account. ERPNext's German templates
		carry the rate in the account (`Account.tax_rate`) and leave the rate of the row at 0, because the tax is then
		worked out by the item tax templates."""
		return self.rate if self.rate > 0 else self.account_rate

	@property
	def role(self) -> str:
		"""What the account is in the standard charts: by its number, else by the words of its name; empty if unknown."""
		if self.number in ACCOUNT_ROLES:
			return ACCOUNT_ROLES[self.number]
		name = self.account_name.casefold()
		for word, kind in WORDS:
			if word in name:
				return f"{kind}_{'input' if self.root_type == ASSET else 'tax'}"
		return ""


@dataclass(frozen=True)
class TaxTemplate:
	"""A tax template of the company with its rows."""

	name: str
	rows: tuple[TaxRow, ...]


def _rated(rows: Iterable[TaxRow]) -> bool:
	return all(
		row.charge_type == ON_NET_TOTAL and row.add_deduct in (ADD, DEDUCT) and row.effective > 0
		for row in rows
	)


def kind_of(template: TaxTemplate) -> str | None:
	"""What a template posts: `none`, `domestic`, `eu_goods` or `b13`; None where its rows do not say."""
	rows = template.rows
	if not rows:
		return "none"
	if not _rated(rows):
		return None
	adds = [row for row in rows if row.add_deduct == ADD]
	deducts = [row for row in rows if row.add_deduct == DEDUCT]
	if not adds or any(row.root_type != ASSET for row in adds):
		return None
	roles = {row.role for row in rows} - {""}
	if not deducts:
		return "domestic" if roles <= {DOMESTIC_INPUT} else None
	same = {row.effective for row in adds} == {row.effective for row in deducts}
	if not same or any(row.root_type != LIABILITY for row in deducts):
		return None
	if roles and roles <= {IG_INPUT, IG_TAX}:
		return "eu_goods"
	if roles and roles <= {B13_INPUT, B13_TAX}:
		return "b13"
	return None


def signature(template: TaxTemplate) -> frozenset[tuple[str, str, Decimal]]:
	"""What a template posts, whatever it is called."""
	return frozenset((row.account, row.add_deduct, row.effective) for row in template.rows)


CASES_OF = {
	"domestic": (fixed_rules.DOMESTIC,),
	"eu_goods": (fixed_rules.EU_GOODS,),
	"b13": (fixed_rules.EU_SERVICE_RC, fixed_rules.THIRD_COUNTRY_RC),
}


def rate_key(rate: Decimal) -> str:
	"""A rate as the text that names it: 19, 7, 5.5, whatever zeros it was written with."""
	return format(rate.normalize(), "f")


@dataclass(frozen=True)
class ItemTaxTemplate:
	"""An item tax template of the company: for each tax account the rate it gives an item, in percent."""

	name: str
	rates: Mapping[str, Decimal]


def rates_in_accounts(template: TaxTemplate) -> bool:
	"""Whether a company carries its rates the way ERPNext's German localisation does: the rows of the template name
	the tax accounts but no rate (the rate of every row is 0), and the item tax template of each item row gives the
	rate. Otherwise the rows carry the rates."""
	return bool(template.rows) and all(row.rate == 0 and row.effective > 0 for row in template.rows)


def item_templates(template: TaxTemplate, candidates: Iterable[ItemTaxTemplate]) -> dict[Decimal, str]:
	"""The item tax template that gives each rate of a document template, by what it maps: it fits a rate where it gives
	every account of the template the rate of its row where that row is at the rate and 0 elsewhere. Templates that fit
	map alike, so the first by name stands. A rate where no template fits has none."""
	found: dict[Decimal, list[ItemTaxTemplate]] = {}
	for rate in sorted({row.effective for row in template.rows}):
		for candidate in candidates:
			if all(
				candidate.rates.get(row.account, Decimal(0))
				== (row.effective if row.effective == rate else Decimal(0))
				for row in template.rows
			):
				found.setdefault(rate, []).append(candidate)
	return {rate: min(fit.name for fit in fits) for rate, fits in found.items()}


@dataclass(frozen=True)
class Identified:
	"""The template to book each tax case with, and the cases no template was identified for."""

	templates: Mapping[str, TaxTemplate]
	missing: tuple[str, ...]

	@property
	def names(self) -> dict[str, str]:
		"""The name of the template of each case; the case without tax is compared as a history line without a
		template (`history.NO_TAX`)."""
		return {fixed_rules.NO_TAX: NO_TAX} | {case: found.name for case, found in self.templates.items()}


def identify(templates: Iterable[TaxTemplate], preferred: Collection[str] = ()) -> Identified:
	"""The template of each tax case that needs one, by what it posts (see the module). Templates that post the same
	are one choice, the one in `preferred` (the template the supplier used last) or else the first by name; templates
	that post differently for one case, or none, leave the case without a template."""
	candidates: dict[str, list[TaxTemplate]] = {}
	for template in sorted(templates, key=lambda item: item.name):
		kind = kind_of(template)
		for case in CASES_OF.get(kind or "", ()):
			candidates.setdefault(case, []).append(template)
	chosen: dict[str, TaxTemplate] = {}
	for case in NEEDS_TEMPLATE:
		found = candidates.get(case, [])
		if found and len({signature(item) for item in found}) == 1:
			chosen[case] = next((item for item in found if item.name in preferred), found[0])
	return Identified(chosen, tuple(case for case in NEEDS_TEMPLATE if case not in chosen))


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
