"""The parts an action of the accounting pack declares itself with: its declaration (`PackAction`), the checks it
brings (`ActionCheck`), its starter rules (`StarterEntry`) and what they are made of, and the result of a check.

Pure and below every shared module of the pack: an action module imports this module, `plans` and the modules of the
decisions, never `checks`, `views`, `starter` or `suggestions`, which read the declarations of all actions."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from automatisierungsbote.core.names import is_name
from automatisierungsbote.core.registry import Parameter
from automatisierungsbote.core.results import CheckResult, Reason
from automatisierungsbote.packs.accounting.plans import Context
from automatisierungsbote.packs.accounting.results import Code
from automatisierungsbote.packs.accounting.settings import BankPostingSettings

EQUALS, ONE_OF, PATTERN = "equals", "is one of", "matches pattern"
SOURCE = "Bank Transaction {bank_transaction}, Automatisierungsbote {rule_key} v{rule_version}"
"""The end of the remark of every starter rule: the row and the rule it was posted for."""


@dataclass(frozen=True)
class StarterCondition:
	"""A row of the condition table: the fact, the comparison as the table names it, and the value as text."""

	fact: str
	operator: str
	value: str
	group: int = 1


@dataclass(frozen=True)
class StarterContent:
	"""The content of a starter rule the settings allow: its action, its conditions and its parameters besides the
	remark."""

	action: str
	conditions: tuple[StarterCondition, ...]
	parameters: Mapping[str, object] | None = None


type Built = StarterContent | tuple[str, ...]
"""What the settings allow for a case: the content of its rule, or the fields of the settings it lacks."""


@dataclass(frozen=True)
class StarterEntry:
	"""One starter rule of an action: its case, its title and the template of its remark as English source texts, how
	the settings of a company build it, for a liability the role of the account it pays, and the cases whose rows it
	takes over, which are not loaded where it is."""

	case: str
	title: str
	remark: str
	build: Callable[[BankPostingSettings], Built]
	role: str | None = None
	replaces: tuple[str, ...] = ()


@dataclass(frozen=True)
class ActionCheck:
	"""A check that applies to one action only, declared with the action: its name, how it reads the preview, its
	plain title, and whether it only decides whether a person must confirm the preview."""

	name: str
	evaluate: Callable[[Mapping[str, object], Mapping[str, object]], CheckResult]
	title: str
	confirmation_only: bool = False


type Suggests = Callable[[Mapping[str, object], BankPostingSettings, frozenset[str] | None], bool]
"""Whether a voucher a person posted has the form of the action's voucher, from the voucher, the settings of its
company and, for a Journal Entry between the ledger account of the row's bank and other accounts, those other
accounts (None for any other voucher)."""


@dataclass(frozen=True)
class PackAction:
	"""Everything an action of the pack brings, as its module declares it: its name, its pure build, the parameters it
	reads from its rule, its title and summary, what its Journal Entry is as a bookkeeper writes it (`what`, with the
	accounts as `{debit}` and `{credit}`), the checks it brings besides those of every action, its starter rules, and
	whether a voucher a person posted suggests it for a rule made from that decision."""

	name: str
	build: Callable[[Context, Mapping[str, object]], dict[str, object]]
	parameters: tuple[Parameter, ...]
	title: str
	summary: str
	what: str | None = None
	checks: tuple[ActionCheck, ...] = ()
	starter: tuple[StarterEntry, ...] = ()
	suggests: Suggests | None = None


def unique_lines(values: tuple[str, ...]) -> str:
	"""The values as lines of a condition, each once, in their order."""
	return "\n".join(dict.fromkeys(values))


def _detail(params: object) -> str:
	if not isinstance(params, Mapping):
		return ""
	return "; ".join(f"{key}={value}" for key, value in sorted(params.items()))


def check_result(name: str, passed: bool, code: object, params: object = None) -> CheckResult:
	"""The result of a check with a reason code of the pack and its parameters as the detail."""
	if not is_name(code):
		return CheckResult(name, False, Reason(Code.FIELD_INVALID.value, _detail({"field": "code"})))
	return CheckResult(name, passed, Reason(code, _detail(params)))


def check_unknown(name: str, field: str) -> CheckResult:
	"""The failed result of a check whose input is missing from the preview."""
	return check_result(name, False, Code.FIELD_UNKNOWN.value, {"field": field})
