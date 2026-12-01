"""The starter rules of the documents pack, as data that a manager loads into a company as drafts in the mode Shadow
(`documents_rules.load_starter_rules`). Each asks the structure of the document as its model step (the answer is named
`reading`) and tests the facts of the chain (`chain.py`): the route of the document and, for the invoice, the gate the
measurement of the production chain supports.

- **Purchase invoice from a document** books a document only where every part of the gate holds: the reading is settled
  with its lines, the supplier is known with earlier lines, every chosen account is the supplier's majority account,
  the tax case is the one of the supplier's latest earlier lines, the fixed rules are respected and no line is held.
- **Purchase invoice proposed from a document** takes everything else that is booked: a new supplier, an account that
  is not the majority, a tax case that differs, lines that are not settled (a document settled without lines), a fixed
  rule that holds it, a line without an account. It only proposes: the action's parameter `proposal_only` makes the check
  `documents.automatic_allowed` fail, so that a person always confirms what it makes. A supplier the master data do not
  know is among them, and is a hold: no draft is made, and the proposal names the supplier to make.
- The other three take what is attached to an invoice that exists, a credit note of the tax alone, and what is no invoice.

The two invoice rules exclude each other on every document: the first needs every part of the gate, the second needs
one part of it to fail. A rule that tests a fact that is unknown is at most a proposal, which `documents.structure`
makes sure of by giving every fact the rules test.

A rule that has a version of its key on the site, in any state, is left as it is."""

from collections.abc import Mapping
from dataclasses import dataclass

from automatisierungsbote.core.names import key_suffix as key_suffix
from automatisierungsbote.packs.documents import intake, plans, structure_templates

EQUALS, IS_SET, IS_NOT_SET, GREATER_THAN = "equals", "is set", "is not set", "greater than"
TEMPLATE = structure_templates.STRUCTURE_TEMPLATE
TEMPLATE_VERSION = structure_templates.STRUCTURE_VERSION
ANSWER_AS = "reading"
INVOICE, PROPOSED, ATTACH, TAX_CHANGE, FILE_AWAY = (
	"invoice",
	"invoice_proposed",
	"attach",
	"tax_change",
	"file_away",
)


@dataclass(frozen=True)
class Condition:
	"""A row of the condition table: the fact, the comparison as the table names it, the value as text, and the group
	(the rows of a group hold together, the groups are alternatives)."""

	fact: str
	operator: str
	value: str
	group: int = 1


@dataclass(frozen=True)
class StarterRule:
	case: str
	title: str
	action: str
	parameters: Mapping[str, object]
	conditions: tuple[Condition, ...]

	def key(self, suffix: str) -> str:
		return f"documents.{self.case}.{suffix}"

	trigger: str = intake.TRIGGER
	template: str = TEMPLATE
	template_version: int = TEMPLATE_VERSION
	answer_as: str = ANSWER_AS


BOOK = Condition("document_route", EQUALS, "book")
GATE = (
	BOOK,
	Condition("reading_settled", EQUALS, "yes"),
	Condition("lines_settled", EQUALS, "yes"),
	Condition("supplier", IS_SET, ""),
	Condition("supplier_new", EQUALS, "no"),
	Condition("account_is_majority", EQUALS, "yes"),
	Condition("tax_case_is_latest", EQUALS, "yes"),
	Condition("fixed_rules_respected", EQUALS, "yes"),
	Condition("lines_held", EQUALS, "0"),
)
"""Every part of the gate: all of them hold for the rule that may book."""
FAILING = (
	Condition("supplier_new", EQUALS, "yes"),
	Condition("account_is_majority", EQUALS, "no"),
	Condition("tax_case_is_latest", EQUALS, "no"),
	Condition("lines_settled", EQUALS, "no"),
	Condition("fixed_rules_respected", EQUALS, "no"),
	Condition("lines_held", GREATER_THAN, "0"),
)
"""One part of the gate each: the rule that only proposes takes a document where any of them holds."""

TITLES = {
	INVOICE: "Documents: purchase invoice from a document",
	PROPOSED: "Documents: purchase invoice proposed from a document",
	ATTACH: "Documents: attach a document seen before",
	TAX_CHANGE: "Documents: credit note of the tax alone",
	FILE_AWAY: "Documents: file away what is no invoice",
}
"""The English titles of the starter rules, which the desk translates when it loads them."""


def _invoice_rows() -> tuple[Condition, ...]:
	return GATE


def _proposed_rows() -> tuple[Condition, ...]:
	common = (BOOK, Condition("reading_settled", EQUALS, "yes"))
	return tuple(
		Condition(row.fact, row.operator, row.value, number)
		for number, failing in enumerate(FAILING, 1)
		for row in (*common, failing)
	)


def starter_rules() -> tuple[StarterRule, ...]:
	"""The starter rules, in the order they are loaded."""
	own = {"post_on_receipt": False}
	return (
		StarterRule(
			INVOICE, TITLES[INVOICE], plans.DRAFT_INVOICE, {**own, "proposal_only": False}, _invoice_rows()
		),
		StarterRule(
			PROPOSED, TITLES[PROPOSED], plans.DRAFT_INVOICE, {**own, "proposal_only": True}, _proposed_rows()
		),
		StarterRule(
			ATTACH,
			TITLES[ATTACH],
			plans.ATTACH_TO_INVOICE,
			{},
			(Condition("document_route", EQUALS, "attach"),),
		),
		StarterRule(
			TAX_CHANGE,
			TITLES[TAX_CHANGE],
			plans.ATTACH_TO_INVOICE,
			{},
			(Condition("document_route", EQUALS, "propose_tax_change"),),
		),
		StarterRule(
			FILE_AWAY,
			TITLES[FILE_AWAY],
			plans.FILE_AWAY,
			{},
			(Condition("document_route", EQUALS, "file_away"),),
		),
	)


TEXTS = tuple(TITLES.values())
"""The English texts of the starter rules, which the desk translates as it loads them."""
