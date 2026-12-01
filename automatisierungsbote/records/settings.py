"""Who may be the acting user of a company in Automation Company Settings: the user under whose name the app creates
documents. It is an enabled system user with the role of the engine, and never the Administrator or the Guest, so
that everything the app does is visibly done by a user of its own. Whether a document is evaluated at all under
the settings of its company. And which Flow Model a model step may use, and under which identity a call of it is
recorded."""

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


def model_identity(title: str, model_id: str | None) -> str:
	"""The identity of a Flow Model as decisions and the hit-rate gate record it: its title and the model id it
	calls, so that another model behind the same title is another subject of the gate."""
	model_id = (model_id or "").strip()
	return f"{title} ({model_id})" if model_id else title


def model_set_identity(identities: Iterable[str]) -> str:
	"""The identity of the models of a company as decisions and the hit-rate gate record it: the identities of its
	models (`model_identity`), each once, in alphabetical order and joined by " + ", so that the same models in
	another order are the same set, a second model is another set, and one model is recorded exactly as it always
	was."""
	return " + ".join(sorted({item for item in identities if item}))


def model_open_to(model_roles: Iterable[str], user_roles: Iterable[str]) -> bool:
	"""Whether a user may use a Flow Model: a model without roles is open to every user, one with roles to a user
	holding one of them. Unlike in Flow itself, the role System Manager opens no model, because the acting user never
	needs it."""
	required = set(model_roles)
	return not required or bool(required & set(user_roles))
