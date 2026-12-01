"""The actions of the accounting pack, one module each, in the order the pack lists them.

Each module declares its action as `ACTION` (`parts.PackAction`): its build, parameters, title, summary, the form of
its Journal Entry, the checks it brings, its starter rules and the vouchers that suggest it. The shared modules of the
pack read the declarations from here: the registration in `accounting.register`, the checks, the views, the starter
rules and the suggestions. Adding an action is adding its module and listing it in `MODULES`."""

from collections.abc import Callable, Mapping

from automatisierungsbote.core.registry import Parameter
from automatisierungsbote.packs.accounting.actions import (
	account_posting,
	candidate_choice,
	direct_debit_return,
	fee,
	history_proposal,
	interest,
	invoice_payment,
	liability_payment,
	party_payment,
	tax_payment,
	transfer_leg,
)
from automatisierungsbote.packs.accounting.actions.parts import PackAction
from automatisierungsbote.packs.accounting.plans import Context

MODULES = (
	transfer_leg,
	party_payment,
	invoice_payment,
	fee,
	interest,
	liability_payment,
	account_posting,
	direct_debit_return,
	tax_payment,
	history_proposal,
	candidate_choice,
)
"""The modules of the actions; their order is the order of the starter rules and of the suggestions."""

DECLARED: tuple[PackAction, ...] = tuple(module.ACTION for module in MODULES)
ACTIONS = tuple(action.name for action in DECLARED)
PARAMETERS: Mapping[str, tuple[Parameter, ...]] = {action.name: action.parameters for action in DECLARED}
"""The parameters each action reads from its rule, as the form of a rule edits them."""
BUILDERS: Mapping[str, Callable[[Context, Mapping[str, object]], dict[str, object]]] = {
	action.name: action.build for action in DECLARED
}
