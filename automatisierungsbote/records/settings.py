"""Who may be the acting user of a company in Automation Company Settings: the user under whose name the app creates
documents. It is an enabled system user with the role of the engine, and never the Administrator or the Guest, so
that everything the app does is visibly done by a user of its own. And whether a document is evaluated at all under
the settings of its company."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime

from automatisierungsbote.core.lifecycle import ENGINE

NOT_ALLOWED = frozenset({"Administrator", "Guest"})
SYSTEM_USER = "System User"


@dataclass(frozen=True)
class AccountOfUser:
	name: str
	enabled: bool
	user_type: str
	roles: Iterable[str]


def acting_user_problem(account: AccountOfUser | None) -> str | None:
	"""Why a user may not act for the app, as a code the desk translates, or None when it may."""
	if account is None:
		return "user_missing"
	if account.name in NOT_ALLOWED:
		return "administrator_not_allowed"
	if not account.enabled:
		return "user_disabled"
	if account.user_type != SYSTEM_USER:
		return "not_a_system_user"
	if ENGINE not in set(account.roles):
		return "engine_role_missing"
	return None


def scope_problem(settings: Mapping[str, object] | None, day: object) -> str | None:
	"""Why a document of a company is not evaluated, as a code for the log, or None when it is: the company has
	settings that evaluate documents from a day, and the document is dated on or after that day."""
	if settings is None:
		return "no_settings"
	if not settings.get("evaluation_enabled"):
		return "evaluation_disabled"
	start = settings.get("evaluate_from")
	if not isinstance(start, date) or isinstance(start, datetime):
		return "no_start"
	if not isinstance(day, date):
		return "no_date"
	if (day.date() if isinstance(day, datetime) else day) < start:
		return "before_start"
	return None
