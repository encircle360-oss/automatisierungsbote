"""The facts of a consensus for conditions, without Frappe: whether the reading is settled and its lines too, the
state and the reason, and the values a rule tests on a settled document.

`FACTS` declares them with their types and `facts` gives their values for a consensus; a value the document does not
give is None, and so is every value of a document that is not settled. The pack registers no provider for them: the
consensus is made from the readings a decision has recorded, which no provider sees before the evaluation, so an
action that settles the readings (`consensus.settle_document`) and writes the record (`record.write`) calls `facts`
and adds the result to the facts of the case."""

from collections.abc import Mapping
from datetime import date
from decimal import Decimal

from automatisierungsbote.core.fact_types import FactType
from automatisierungsbote.core.registry import Fact
from automatisierungsbote.packs.documents import consensus, reading_checks, schema
from automatisierungsbote.packs.documents.consensus import Consensus, State

_STATES = (
	(State.SETTLED.value, "Settled with its lines"),
	(State.WITHOUT_LINES.value, "Settled without its lines"),
	(State.HELD.value, "Held"),
	(State.NOT_SETTLED.value, "Not settled"),
)
_REASONS = (
	(consensus.XML_UNREADABLE, "An XML file of the bundle cannot be read or fails its checks"),
	(consensus.BUNDLE_TOO_LARGE, "The bundle has more files than are read"),
	(consensus.SEVERAL_DOCUMENTS, "The file holds several documents"),
	(consensus.XML_DIFFERS, "The page contradicts the e-invoice in the number, the date or the totals"),
	(
		consensus.XML_DIFFERS_FROM_TEXT,
		"The text of the PDF does not print the number or the total of the e-invoice it carries",
	),
	(consensus.NO_READING, "There is no reading"),
	(consensus.READINGS_UNUSABLE, "No reading passes its checks"),
	(
		consensus.READING_KIND_MISSING,
		"There is no usable text reading or no usable reading of the page images",
	),
	(consensus.READINGS_DISAGREE, "The readings contradict each other in a core field"),
	(consensus.CORE_FIELD_WEAK, "A core value is given by too few readings"),
	(consensus.CORE_FIELD_MISSING, "A core value no reading gives is missing"),
	(consensus.SETTLED_CHECKS_FAILED, "The settled document fails its checks"),
	(consensus.LINES_MISSING, "No reading has lines"),
	(consensus.LINES_NOT_CONFIRMED, "Only one kind of reading has lines"),
	(consensus.LINES_DISAGREE, "The readings contradict each other in the lines"),
	(consensus.LINES_CHECKS_FAILED, "The lines do not add up to the totals"),
	(consensus.NO_RATE_LINES, "Without lines the VAT breakdown gives no line per tax rate"),
)
REASON_TITLES = dict(_REASONS)
"""The words of each reason of the consensus."""
_TYPES = tuple((word, word.replace("_", " ").capitalize()) for word in schema.TYPES)
_ADDRESSEES = tuple((word, word.replace("_", " ").capitalize()) for word in schema.ADDRESSEE_KINDS)
_MEANS = tuple((word, word.replace("_", " ").capitalize()) for word in schema.MEANS)

FACTS = (
	Fact("reading_settled", FactType.BOOLEAN, "The readings of the document are settled"),
	Fact("lines_settled", FactType.BOOLEAN, "The lines of the document are settled"),
	Fact("reading_state", FactType.CODE, "State of the readings", choices=_STATES),
	Fact(
		"reading_reason", FactType.CODE, "Why the document is not settled or has no lines", choices=_REASONS
	),
	Fact("document_type", FactType.CODE, "Type of the document", choices=_TYPES),
	Fact("document_number", FactType.TEXT, "Document number"),
	Fact("document_date", FactType.DATE, "Document date"),
	Fact("document_currency", FactType.CODE, "Currency of the document"),
	Fact("total_net", FactType.NUMBER, "Total without VAT"),
	Fact("total_vat", FactType.NUMBER, "Total VAT"),
	Fact("total_gross", FactType.NUMBER, "Total with VAT"),
	Fact("seller_name", FactType.TEXT, "Name of the seller"),
	Fact("seller_vat_id", FactType.CODE, "VAT ID of the seller"),
	Fact("seller_tax_number", FactType.CODE, "Tax number of the seller"),
	Fact("addressee_kind", FactType.CODE, "Who the document is addressed to", choices=_ADDRESSEES),
	Fact("payment_means", FactType.CODE, "How the document is paid", choices=_MEANS),
	Fact("further_documents", FactType.NUMBER, "Further documents in the file"),
	Fact("einvoice_present", FactType.BOOLEAN, "The data of the document are an e-invoice"),
	Fact("observation_count", FactType.NUMBER, "Observations of the consensus"),
)
"""What a rule may test of a consensus."""


def _text(structure: Mapping[str, object], section: str, name: str) -> str | None:
	value = structure[section][name]  # type: ignore[index]
	return value.strip() or None  # type: ignore[attr-defined]


def _number(structure: Mapping[str, object], name: str) -> Decimal | None:
	text = _text(structure, "totals", name)
	return reading_checks.amount(text) if text else None


def _day(structure: Mapping[str, object]) -> date | None:
	text = _text(structure, "document", "issue_date")
	try:
		return date.fromisoformat(text) if text else None
	except ValueError:
		return None


def facts(result: Consensus) -> dict[str, object]:
	"""The values of `FACTS` for a consensus."""
	found: dict[str, object] = {
		"reading_settled": result.settled,
		"lines_settled": result.lines_settled,
		"reading_state": result.state.value,
		"reading_reason": result.reason.code if result.reason else None,
		"further_documents": Decimal(result.further_documents),
		"einvoice_present": result.einvoice,
		"observation_count": Decimal(len(result.observations)),
	}
	structure = result.structure
	if structure is None:
		return found
	found |= {
		"document_type": _text(structure, "document", "type"),
		"document_number": _text(structure, "document", "number"),
		"document_date": _day(structure),
		"document_currency": _text(structure, "document", "currency"),
		"total_net": _number(structure, "total_net"),
		"total_vat": _number(structure, "total_vat"),
		"total_gross": _number(structure, "total_gross"),
		"seller_name": _text(structure, "seller", "name"),
		"seller_vat_id": _text(structure, "seller", "vat_id"),
		"seller_tax_number": _text(structure, "seller", "tax_number"),
		"addressee_kind": _text(structure, "addressee", "kind"),
		"payment_means": _text(structure, "payment", "means"),
	}
	return found
