"""The intake of the documents pack on an ERPNext site: the folders of the file manager, the trigger on a File that is
inserted into them, the files of a bundle and what a file that cannot be placed becomes. Frappe is imported inside the
functions only.

A File has no company and no date of its own. The company is computed (`company_of`), the day is the day the file
arrived (`date_of`), and the sweep asks `missed` for the files of a company that have no decision."""

from datetime import date, datetime
from typing import Any

from automatisierungsbote.packs.documents import intake, pages

FILE = "File"
COMPANY = "Company"
SETTINGS = "Automation Company Settings"
COMMENT_BY_ENGINE = "Comment"


def _companies() -> tuple[str, ...]:
	import frappe

	return tuple(frappe.get_all(COMPANY, pluck="name", order_by="name"))


def _model_companies(companies: tuple[str, ...]) -> tuple[str, ...]:
	"""The companies that allow model steps, which are the ones that evaluate documents."""
	import frappe

	allowed = set(frappe.get_all(SETTINGS, filters={"model_steps_allowed": 1}, pluck="company"))
	return tuple(company for company in companies if company in allowed)


def ensure_folder(path: str) -> None:
	"""The private folder of the file manager at `path`, made when it is missing, with the folders above it."""
	import frappe

	if frappe.db.exists(FILE, path):
		return
	if intake.parent_of(path) != intake.HOME:
		ensure_folder(intake.parent_of(path))
	frappe.get_doc(
		{
			"doctype": FILE,
			"file_name": intake.name_of(path),
			"is_folder": 1,
			"is_private": 1,
			"folder": intake.parent_of(path),
		}
	).insert(ignore_permissions=True)


def ensure_folders() -> None:
	"""The folders of the intake. Both are one folder of the file manager each; their German titles come from the
	translation of their names, there is no second folder for them."""
	import frappe

	if not frappe.db.exists(FILE, intake.HOME):
		frappe.get_doc(
			{"doctype": FILE, "file_name": intake.HOME, "is_folder": 1, "is_home_folder": 1, "folder": ""}
		).insert(ignore_permissions=True)
	for path in intake.FOLDERS:
		ensure_folder(path)


def remove_folders() -> None:
	"""Takes the folders of the intake away when nothing lies in them; the documents of a person stay."""
	import frappe

	for path in reversed(intake.FOLDERS):
		if frappe.db.exists(FILE, path) and not frappe.db.exists(FILE, {"folder": path}):
			frappe.delete_doc(FILE, path, ignore_permissions=True, force=True)


def _unattached(table: Any) -> Any:
	return table.attached_to_doctype.isnull() | (table.attached_to_doctype == "")


def _first_of(folder: str) -> str | None:
	"""The name of the first file of a bundle folder, by the time it was made and then its name."""
	import frappe

	table = frappe.qb.DocType(FILE)
	found = (
		frappe.qb.from_(table)
		.select(table.name)
		.where(table.folder == folder)
		.where(table.is_folder == 0)
		.where(_unattached(table))
		.orderby(table.creation)
		.orderby(table.name)
		.limit(1)
		.run(pluck=True)
	)
	return found[0] if found else None


def _latest_of(folder: str) -> Any:
	"""When the newest file of a bundle folder was made."""
	import frappe
	from frappe.query_builder.functions import Max

	table = frappe.qb.DocType(FILE)
	found = (
		frappe.qb.from_(table)
		.select(Max(table.creation))
		.where(table.folder == folder)
		.where(table.is_folder == 0)
		.where(_unattached(table))
		.run()
	)
	return found[0][0] if found else None


def applies(document: Any) -> bool:
	"""Whether a File is a case: a file in the intake that is not attached to a record, and, in a bundle folder, the
	lead of its bundle, once a bundle a person made has settled. Only a file in a bundle folder asks the database."""
	if not intake.is_candidate(document):
		return False
	place = intake.placement(document.folder, _companies())
	if place is None or place.bundle_folder is None:
		return True
	from frappe.utils import get_datetime, now_datetime

	if not intake.is_lead(document.name, _first_of(place.bundle_folder)):
		return False
	if not intake.needs_settling(place):
		return True
	latest = _latest_of(place.bundle_folder)
	return intake.settled(get_datetime(latest) if latest else None, now_datetime())


def company_of(document: Any) -> str | None:
	"""The company of a file in the intake, or None when it is not known (`intake.choose_company`)."""
	companies = _companies()
	place = intake.placement(document.folder, companies)
	if place is None or place.clarify:
		return None
	return intake.choose_company(place, _model_companies(companies)).company


def date_of(document: Any) -> date | datetime | None:
	"""The day the file arrived."""
	return document.creation


def _like(text: str) -> str:
	return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def missed(company: str, start: Any) -> Any:
	"""The query of the files that arrived from `start` in the intake of a company: those in the folder of the company
	and, where it is the one company that allows model steps, those in no folder of a company. The engine adds the
	exclusion of the files that have a decision and asks the filter and the scope again for each."""
	import frappe

	table = frappe.qb.DocType(FILE)
	companies = _companies()
	own = f"{intake.INTAKE}/{company}"
	scope = (table.folder == own) | table.folder.like(f"{_like(own)}/%")
	if (
		intake.choose_company(intake.Placement(None, None, False), _model_companies(companies)).company
		== company
	):
		loose = (table.folder == intake.INTAKE) | (
			table.folder.like(f"{_like(intake.INTAKE)}/%")
			& (table.folder != intake.CLARIFY)
			& table.folder.not_like(f"{_like(intake.CLARIFY)}/%")
		)
		for other in companies:
			if other != company:
				folder = f"{intake.INTAKE}/{other}"
				loose = loose & (table.folder != folder) & table.folder.not_like(f"{_like(folder)}/%")
		scope = scope | loose
	return (
		frappe.qb.from_(table)
		.where(table.is_folder == 0)
		.where(_unattached(table))
		.where(table.creation >= start)
		.where(scope)
	)


def on_file_inserted(document: Any, method: str | None = None) -> None:
	"""The hook of the File's insert: a file in the intake whose company is not known moves to To Clarify, with a
	comment that says why. Never raises into the request that inserted the file, except a deadlock."""
	import frappe

	try:
		if not intake.is_candidate(document):
			return
		companies = _companies()
		place = intake.placement(document.folder, companies)
		choice = intake.choose_company(place, _model_companies(companies))
		if choice.company:
			return
		document.db_set("folder", intake.CLARIFY, update_modified=False)
		document.add_comment(COMMENT_BY_ENGINE, frappe._(intake.REASONS[choice.reason]))
	except frappe.QueryDeadlockError:
		raise
	except Exception as error:
		frappe.logger("automatisierungsbote").info(
			f"automatisierungsbote event=intake_failed subject={FILE}:{document.name} error={type(error).__name__}"
		)


def _content(name: str, size: object) -> bytes | None:
	"""The bytes of a file, or None for a file that is too large or cannot be read."""
	import frappe

	if isinstance(size, int) and size > pages.MAX_BYTES:
		return None
	try:
		content = frappe.get_doc(FILE, name).get_content()
	except Exception:
		return None
	return content.encode() if isinstance(content, str) else content


def bundle_of(document: Any) -> intake.Bundle:
	"""The bundle a file is the lead of: the files of its folder when it lies in a bundle folder, each read once, at most
	`intake.MAX_FILES` of them, with the role of each."""
	import frappe

	place = intake.placement(document.folder, _companies())
	if place is None or place.bundle_folder is None:
		rows = [(document.name, document.file_name, document.file_size)]
	else:
		table = frappe.qb.DocType(FILE)
		rows = (
			frappe.qb.from_(table)
			.select(table.name, table.file_name, table.file_size)
			.where(table.folder == place.bundle_folder)
			.where(table.is_folder == 0)
			.where(_unattached(table))
			.orderby(table.creation)
			.orderby(table.name)
			.limit(intake.MAX_FILES + 1)
			.run()
		)
	entries = [
		intake.Entry(name, file_name, _content(name, size))
		for name, file_name, size in rows[: intake.MAX_FILES]
	]
	return intake.read_bundle(entries, len(rows))


def provide(document: Any) -> dict[str, object]:
	"""The facts of a file and its bundle (`intake.FACTS`)."""
	return intake.facts(document.file_name, bundle_of(document))
