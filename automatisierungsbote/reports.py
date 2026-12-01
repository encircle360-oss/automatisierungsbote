"""The reports of the app and the rule sheet on a site: each reads the site into the plain records that
`records.reports`, `records.sheet` and the accounting pack's `transit` compute from, and returns columns and rows.

- Every report asks for a company. It reads it only when the user may read the decisions or rules of that company,
  with the User Permissions on Company applied as Frappe applies them to a document of that company; otherwise it
  shows nothing and says nothing. Open Money in Transit also needs the right to read the general ledger of the
  company. Who may open a report at all is set by its roles and by the right to report on its DocType.
- A report reads at most `LIMIT` decisions, rules or transfer legs. Beyond that it shows the first ones in its own
  order, says in its message and in a first row that it is cut, and never adds up what it did not read.
- A range of dates is widened to whole months and is, without filters, the previous and the current month. A
  decision belongs to the day of the document it is about, by the date field its trigger names; a decision about a
  document type without such a field belongs to the day it was made.
- Nothing here writes anything."""

from datetime import date, datetime, time, timedelta

import frappe
from frappe import _
from frappe.query_builder.functions import Count, Max, Min
from frappe.utils import cint, get_datetime, get_fullname, getdate, now_datetime, today

from automatisierungsbote import messages, rules, site_registry
from automatisierungsbote.core.gate import GateInputError
from automatisierungsbote.core.registry import Kind
from automatisierungsbote.decisions import _formatter
from automatisierungsbote.packs.accounting import site as accounting_site
from automatisierungsbote.packs.accounting.transit import transit_rows
from automatisierungsbote.records import reports
from automatisierungsbote.records import sheet as sheets
from automatisierungsbote.records.decisions import PERSON
from automatisierungsbote.records.values import MODES, STATES

DECISION = "Automation Decision"
RULE = "Automation Rule"
GL_ENTRY = "GL Entry"
LIMIT = 10000
HELD = "gate_not_met_for_models"
"""The most decisions, rules or transfer legs one run of a report reads."""
FIELDS = (
	"name",
	"subject_type",
	"subject",
	"company",
	"creation",
	"rule",
	"rule_key",
	"rule_version",
	"rule_hash",
	"mode",
	"outcome",
	"executed",
	"review",
	"reviewed_by",
	"reviewed_at",
	"undone_by",
	"undone_at",
	"undo_reason",
	"result_type",
	"result_document",
	"model_answer",
	"prompt_template",
	"template_version",
	"shadow_agreement",
	"comparison_basis",
	"compared_type",
	"compared_document",
	"compared_at",
	"facts",
	"preview",
)
RULE_FIELDS = (
	"name",
	"rule_key",
	"version",
	"title",
	"state",
	"mode",
	"rule_trigger",
	"action",
	"content_hash",
	"owner",
	"creation",
)
NOTICE = "rule_key"


def readable(doctype: str, company: object) -> bool:
	"""Whether the user may read a document of the DocType that belongs to the company: the role's right to read and
	the User Permissions on Company, as Frappe checks them for such a document."""
	if not isinstance(company, str) or not company or not frappe.db.exists("Company", company):
		return False
	probe = frappe.new_doc(doctype)
	probe.company = company
	return bool(frappe.has_permission(doctype, "read", doc=probe))


def _filters(filters: object) -> frappe._dict:
	if isinstance(filters, str):
		filters = frappe.parse_json(filters)
	return frappe._dict(filters if isinstance(filters, dict) else {})


def _range(filters: frappe._dict) -> tuple[date, date]:
	start = getdate(filters.from_date) if filters.get("from_date") else None
	end = getdate(filters.to_date) if filters.get("to_date") else None
	return reports.month_range(start, end, getdate(today()))


def _result(columns: list, rows: list, cut: bool, notice: str = NOTICE):
	"""Columns and rows, with a message and a first row that say so when the report is cut."""
	if not cut:
		return columns, rows
	text = _(messages.REPORT_CUT).format(LIMIT)
	return columns, [{notice: text}, *rows], text


def _dated_types() -> dict[str, str]:
	"""The document types that triggers of the packs react to, with the date field each trigger names, where the
	document type has that field and the trigger reads the date from it. A trigger that computes the date of its
	document (`date_of`) has no field a query can read, so the decisions about its documents are dated by the day they
	were made, as those of a document type without a date field are."""
	found: dict[str, str] = {}
	registry = site_registry.registry()
	for name in registry.names(Kind.TRIGGER):
		trigger = registry.trigger(name)
		if trigger.document_type in found or not frappe.db.exists("DocType", trigger.document_type):
			continue
		if trigger.date_of is None and frappe.get_meta(trigger.document_type).has_field(trigger.date_field):
			found[trigger.document_type] = trigger.date_field
	return found


def _decisions(company: str, first: date, last: date, *, mode: str | None = None) -> tuple[list[dict], bool]:
	"""The decisions of a company whose document lies in the range, by the day of the document, the time of the
	decision and its name, at most LIMIT of them, and whether there were more; without the decisions a person took
	by hand, which the app did not execute."""
	decision = frappe.qb.DocType(DECISION)
	dated = _dated_types()
	rows: list[dict] = []

	def restricted(query):
		query = query.where(decision.company == company)
		query = query.where(decision.origin.isnull() | (decision.origin != PERSON))
		return query.where(decision.mode == mode) if mode else query

	for doctype, field in sorted(dated.items()):
		subject = frappe.qb.DocType(doctype)
		day = subject[field]
		query = (
			frappe.qb.from_(decision)
			.join(subject)
			.on(subject.name == decision.subject)
			.select(*(decision[name] for name in FIELDS), day.as_("document_date"))
			.where(decision.subject_type == doctype)
			.where(day >= first)
			.where(day <= last)
			.orderby(day)
			.orderby(decision.creation)
			.orderby(decision.name)
			.limit(LIMIT + 1)
		)
		rows += restricted(query).run(as_dict=True)
	query = (
		frappe.qb.from_(decision)
		.select(*(decision[name] for name in FIELDS))
		.where(decision.creation >= datetime.combine(first, time.min))
		.where(decision.creation < datetime.combine(last + timedelta(days=1), time.min))
		.orderby(decision.creation)
		.orderby(decision.name)
		.limit(LIMIT + 1)
	)
	if dated:
		query = query.where(decision.subject_type.notin(sorted(dated)))
	for row in restricted(query).run(as_dict=True):
		row["document_date"] = getdate(row.creation)
		rows.append(row)
	_documents_of_results(rows)
	for row in rows:
		row["document_date"] = getdate(row["document_date"]) if row.get("document_date") else None
	rows.sort(key=lambda row: (row["document_date"] or date.min, row["creation"], row["name"]))
	return rows[:LIMIT], len(rows) > LIMIT


def _documents_of_results(rows: list[dict]) -> None:
	"""Puts the document a result of a rule in the mode Shadow is about in place of the decision it is recorded beside,
	so that the reports name the document, and dates it by that document where the type is dated."""
	beside = [row for row in rows if row.get("subject_type") == DECISION]
	if not beside:
		return
	found = {
		item.name: item
		for item in frappe.get_all(
			DECISION,
			filters={"name": ["in", sorted({row["subject"] for row in beside})]},
			fields=["name", "subject_type", "subject"],
			limit=0,
		)
	}
	dated = _dated_types()
	for row in beside:
		original = found.get(row["subject"])
		if original is None:
			continue
		row["subject_type"], row["subject"] = original.subject_type, original.subject
		field = dated.get(original.subject_type)
		if field:
			row["document_date"] = frappe.db.get_value(original.subject_type, original.subject, field)


def _vouchers(decisions: list[dict]) -> dict[tuple[str, str], dict]:
	"""The posting date, the user who made it and when, of each document an executed decision created."""
	by_type: dict[str, list[str]] = {}
	for row in decisions:
		if row.get("executed") and row.get("result_type") and row.get("result_document"):
			by_type.setdefault(row["result_type"], []).append(row["result_document"])
	found = {}
	for doctype, names in by_type.items():
		if not frappe.db.exists("DocType", doctype):
			continue
		fields = ["name", "owner", "creation"]
		if frappe.get_meta(doctype).has_field("posting_date"):
			fields.append("posting_date")
		for row in frappe.get_all(doctype, filters={"name": ["in", names]}, fields=fields, limit=0):
			found[(doctype, row.name)] = {
				"owner": row.owner,
				"creation": row.creation,
				"posting_date": getdate(row.posting_date) if row.get("posting_date") else None,
			}
	return found


def automatic_postings(filters: object = None):
	"""Automatic Postings by Month: the counts per month, rule version and currency, or with List the Postings every
	executed decision of the range."""
	filters = _filters(filters)
	listing = bool(cint(filters.get("postings")))
	columns = reports.columns(reports.POSTING_COLUMNS if listing else reports.MONTHLY_COLUMNS, _)
	if not readable(DECISION, filters.get("company")):
		return columns, []
	first, last = _range(filters)
	decisions, cut = _decisions(filters.company, first, last)
	registry = site_registry.registry()
	if listing:
		rows = reports.postings(decisions, _vouchers(decisions), registry, _)
	else:
		rows = reports.monthly(decisions, registry, _)
	return _result(columns, rows, cut)


def _actions(names: set[str]) -> dict[str, str]:
	"""The action of each rule version, by its name."""
	if not names:
		return {}
	return dict(
		frappe.get_all(RULE, filters={"name": ["in", sorted(names)]}, fields=["name", "action"], as_list=True)
	)


def _verdicts(names: set[str]) -> dict:
	found = {}
	for name in sorted(names):
		try:
			found[name] = rules.gate_verdict(frappe.get_doc(RULE, name))
		except GateInputError, frappe.DoesNotExistError:
			found[name] = None
	return found


def shadow_comparison(filters: object = None):
	"""Shadow Comparison: per rule version the shadow decisions of the range with the verdict of the gate, or with List
	the Disagreements every shadow decision of the range that disagreed."""
	filters = _filters(filters)
	listing = bool(cint(filters.get("disagreements")))
	columns = reports.columns(reports.DISAGREEMENT_COLUMNS if listing else reports.SHADOW_COLUMNS, _)
	if not readable(DECISION, filters.get("company")):
		return columns, []
	first, last = _range(filters)
	decisions, cut = _decisions(filters.company, first, last, mode="Shadow")
	registry, formatter = site_registry.registry(), _formatter()
	if listing:
		actions = _actions({row.rule for row in decisions if row.get("rule")})
		for row in decisions:
			row["action"] = actions.get(row.get("rule"))
		rows = reports.disagreements(decisions, registry, formatter)
	else:
		verdicts = _verdicts({row.rule for row in decisions if row.get("rule")})
		rows = reports.shadow(decisions, verdicts, registry, formatter)
	return _result(columns, rows, cut)


def _readings(users: set[str]) -> dict[str, str]:
	"""Each word the Version log may hold for a state or a mode, in the languages of the people who changed rules,
	of the site and English, mapped to the stored option."""
	options = (*STATES.values(), *MODES.values())
	languages = {"en", frappe.local.lang or "en", frappe.db.get_default("lang") or "en"}
	if users:
		languages |= set(
			frappe.get_all("User", filters={"name": ["in", sorted(users)]}, pluck="language", limit=0)
		) - {None, ""}
	readings = {option: option for option in options}
	for language in sorted(languages):
		for option in options:
			readings.setdefault(_(option, lang=language, context=RULE), option)
			readings.setdefault(_(option, lang=language), option)
	return readings


def histories(names: list[str]) -> dict[str, tuple[reports.Event, ...]]:
	"""The history of each rule version from its Version log, oldest first."""
	if not names:
		return {}
	versions = frappe.get_all(
		"Version",
		filters={"ref_doctype": RULE, "docname": ["in", names]},
		fields=["docname", "owner", "creation", "data"],
		order_by="creation asc, name asc",
		limit=0,
	)
	readings = _readings({version.owner for version in versions})
	by_rule: dict[str, list] = {}
	for version in versions:
		by_rule.setdefault(version.docname, []).append(version)
	return {name: reports.history(by_rule.get(name, []), readings) for name in names}


def _statistics(company: str, names: list[str]) -> dict[str, dict]:
	if not names:
		return {}
	decision = frappe.qb.DocType(DECISION)
	rows = (
		frappe.qb.from_(decision)
		.select(
			decision.rule,
			Count(decision.name).as_("count"),
			Min(decision.creation).as_("first"),
			Max(decision.creation).as_("last"),
		)
		.where(decision.company == company)
		.where(decision.rule.isin(names))
		.groupby(decision.rule)
		.run(as_dict=True)
	)
	held = (
		frappe.qb.from_(decision)
		.select(decision.rule, Count(decision.name).as_("count"))
		.where(decision.company == company)
		.where(decision.rule.isin(names))
		.where(decision.reasons.like(f'%"code":"{HELD}"%'))
		.groupby(decision.rule)
		.run(as_dict=True)
	)
	counts = {row.rule: row.count for row in held}
	return {row.rule: row | {"held": counts.get(row.rule, 0)} for row in rows}


def rule_register(filters: object = None):
	"""Rule Register: every rule version of the company with its history and the decisions that rest on it."""
	filters = _filters(filters)
	columns = reports.columns(reports.REGISTER_COLUMNS, _)
	if not readable(RULE, filters.get("company")):
		return columns, []
	found = frappe.get_all(
		RULE,
		filters={"company": filters.company},
		fields=list(RULE_FIELDS),
		order_by="rule_key asc, version asc",
		limit=LIMIT + 1,
	)
	cut = len(found) > LIMIT
	found = found[:LIMIT]
	names = [row.name for row in found]
	labels = sheets.entry_labels(site_registry.registry(), _formatter())
	rows = reports.register(found, histories(names), _statistics(filters.company, names), _, labels=labels)
	return _result(columns, rows, cut)


def open_money_in_transit(filters: object = None):
	"""Open Money in Transit: the legs of transfers posted through the transit account and still open on the key
	date, and per day the open legs, what was posted by hand or otherwise, the balance and the difference."""
	filters = _filters(filters)
	columns = reports.columns(reports.TRANSIT_COLUMNS, _)
	company = filters.get("company")
	if not (readable(DECISION, company) and readable(GL_ENTRY, company)):
		return columns, []
	settings = accounting_site.load_settings(company)
	if settings is None or not settings.transit_account:
		return columns, [], _(messages.NO_TRANSIT_ACCOUNT).format(company)
	key_date = getdate(filters.key_date) if filters.get("key_date") else getdate(today())
	first, last = _range(filters)
	month_ends = reports.month_ends(first, last)
	days = sorted({key_date, *month_ends})
	legs, cut = accounting_site.transit_legs(company, settings, max(days), LIMIT)
	balances = accounting_site.transit_balances(company, settings.transit_account, days)
	rows = transit_rows(
		key_date, month_ends, legs, balances, accounting_site.own_accounts(company), settings, _
	)
	return _result(columns, rows, cut, "line")


def sheet_of(doc) -> dict:
	"""The content of the rule sheet of a rule document, for the person reading it."""
	versions = frappe.get_list(
		RULE,
		filters={"rule_key": doc.rule_key},
		fields=["name", "version", "state", "mode", "content_hash"],
		order_by="version asc",
		limit=0,
	)
	events = histories([doc.name]).get(doc.name, ())
	users = {doc.owner, frappe.session.user, *(event.by for event in events if event.by)}
	fields = doc.as_dict()
	fields["creation"] = get_datetime(fields.get("creation")) if fields.get("creation") else None
	return sheets.rule_sheet(
		fields,
		[row.as_dict() for row in doc.conditions],
		site_registry.registry(),
		_formatter(),
		events=events,
		versions=versions,
		people={user: get_fullname(user) for user in users if user},
		printed=(now_datetime(), frappe.session.user),
	)


@frappe.whitelist()
def rule_sheet(rule: str) -> dict:
	"""The content of the rule sheet of a rule version, for whoever may read the rule; it only reads."""
	doc = frappe.get_doc(RULE, rule)
	doc.check_permission("read")
	return sheet_of(doc)


@frappe.whitelist()
def model_use(company: str, from_date: str | None = None, to_date: str | None = None) -> dict:
	"""The use of the models by the decisions of a company made in a range of days (the previous and the current month
	by default), per day, rule version and model: decisions, requests, requests without tokens, the tokens the
	providers reported and the seconds (`records.reports.model_use`). For whoever may read the company's decisions;
	at most LIMIT decisions, and `cut` says when there were more."""
	if not readable(DECISION, company):
		return {"rows": [], "cut": False}
	first, last = reports.month_range(
		getdate(from_date) if from_date else None, getdate(to_date) if to_date else None, getdate(today())
	)
	rows = frappe.get_all(
		DECISION,
		filters={
			"company": company,
			"prompt_template": ["is", "set"],
			"creation": [
				"between",
				[datetime.combine(first, time.min), datetime.combine(last, time.max)],
			],
		},
		fields=["creation", "rule_key", "rule_version", "canonical_json"],
		order_by="creation asc, name asc",
		limit=LIMIT + 1,
	)
	return {"rows": reports.model_use(rows[:LIMIT]), "cut": len(rows) > LIMIT}
