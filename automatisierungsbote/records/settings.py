"""Who may be the acting user of a company in Automation Company Settings: the user under whose name the app creates
documents. It is an enabled system user with the role of the engine, and never the Administrator or the Guest, so
that everything the app does is visibly done by a user of its own."""

from collections.abc import Iterable
from dataclasses import dataclass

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
