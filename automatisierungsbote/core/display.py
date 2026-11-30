"""What a decision shows a person: sentences with typed values, and the views a pack gives of its document and of the
proposal of its action.

A pack never formats a value and never translates a text itself. It gives English source texts with named
placeholders (`Sentence`) and typed values: an amount as `Decimal` or `Money`, a date as `date`, a word the user
interface translates as `Term`, a document as `Link`, and a document as a stored value names it as `Reference`.
`render` translates the text and fills it with the values, each formatted by the `Formatter` the site gives, so that
the same view reads in the language and with the number and date formats of the person who reads it; the site also
looks a reference up, so that a party reads with its name and an invoice as ERPNext names it. Nothing here produces
markup: every text is plain and is escaped where it is shown, and `parts` gives a sentence as pieces of text with the
document each links to."""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

ELLIPSIS = "…"


class InvalidView(ValueError):
	"""A sentence or view that is not well formed."""


@dataclass(frozen=True)
class Money:
	"""An amount with its currency, shown as the number followed by the currency code; without one, with the currency
	the formatter gives for the document it is about."""

	amount: Decimal
	currency: str | None = None


@dataclass(frozen=True)
class Term:
	"""An English word or phrase that the user interface translates, such as a label or the name of a kind."""

	text: str


@dataclass(frozen=True)
class Link:
	"""A document, shown by its label or its name and linked to its form."""

	doctype: str
	name: str
	label: str | None = None


@dataclass(frozen=True)
class Reference:
	"""A document as a stored value names it, which the site looks up when it is shown: in each place, a document type
	and the field that holds the value (`name` for the name), in order. It is shown as the site finds it, with the
	title of the document when `titled`, and linked to it; as the stored value when the site finds none or the reader
	may not read it. What the site finds is never stored."""

	value: str
	places: tuple[tuple[str, str], ...]
	titled: bool = False

	def __post_init__(self) -> None:
		if not isinstance(self.value, str) or not self.value.strip():
			raise InvalidView("a reference has a value")
		if (
			not isinstance(self.places, tuple)
			or not self.places
			or not all(
				isinstance(place, tuple)
				and len(place) == 2
				and all(isinstance(part, str) and part.strip() for part in place)
				for place in self.places
			)
		):
			raise InvalidView("the places of a reference are pairs of a document type and a field")


@dataclass(frozen=True)
class Found:
	"""The document the site finds for a reference: its type and name, the value as the document holds it, and its
	title."""

	doctype: str
	name: str
	value: str
	title: str | None = None


@dataclass(frozen=True)
class Sentence:
	"""An English source text with placeholders by name, such as `{amount}`, and the value of each."""

	text: str
	values: Mapping[str, object] = field(default_factory=dict)

	def __post_init__(self) -> None:
		if not isinstance(self.text, str) or not self.text.strip():
			raise InvalidView("a sentence has a text")
		if not isinstance(self.values, Mapping) or not all(isinstance(key, str) for key in self.values):
			raise InvalidView("the values of a sentence are a mapping by name")
		object.__setattr__(self, "values", dict(self.values))


def _identity(value: str) -> str:
	return value


def _nowhere(reference: Reference) -> Found | None:
	return None


def number_text(
	value: Decimal, *, decimal: str = ".", group: str = ",", places: int = 2, indian: bool = False
) -> str:
	"""A decimal exactly, with at least `places` decimal places and its whole part in groups: never rounded, so an
	amount with more places than `places` shows them all."""
	if not value.is_finite():
		return str(value)
	sign = "-" if value < 0 else ""
	whole, _, fraction = format(abs(value), "f").partition(".")
	fraction = fraction.ljust(places, "0")
	groups = []
	if indian and len(whole) > 3:
		groups.append(whole[-3:])
		whole = whole[:-3]
		while whole:
			groups.insert(0, whole[-2:])
			whole = whole[:-2]
	else:
		while whole:
			groups.insert(0, whole[-3:])
			whole = whole[:-3]
	return sign + group.join(groups) + (decimal + fraction if fraction else "")


@dataclass(frozen=True)
class Formatter:
	"""How the site translates a text, formats a date, a point in time and a number, and finds the document of a
	reference for the person reading; and the currency of an amount that comes without one."""

	translate: Callable[[str], str] = _identity
	day: Callable[[date], str] = date.isoformat
	moment: Callable[[datetime], str] = datetime.isoformat
	number: Callable[[Decimal], str] = number_text
	find: Callable[[Reference], Found | None] = _nowhere
	currency: str | None = None


def _found(reference: Reference, formatter: Formatter) -> Found | None:
	"""What the site finds for a reference, or None when it finds nothing, fails or answers with something else."""
	try:
		found = formatter.find(reference)
	except Exception:
		return None
	return found if isinstance(found, Found) else None


def _reference_text(reference: Reference, formatter: Formatter) -> str:
	found = _found(reference, formatter)
	if found is None:
		return reference.value
	title = found.title.strip() if isinstance(found.title, str) else ""
	if reference.titled and title and title != found.value:
		return f"{title} ({found.value})"
	return found.value


def text(value: object, formatter: Formatter) -> str:
	"""A value as the plain text a person reads."""
	if value is None:
		return ""
	if isinstance(value, str):
		return value
	if isinstance(value, bool):
		return formatter.translate("Yes" if value else "No")
	if isinstance(value, int):
		return str(value)
	if isinstance(value, Decimal):
		return formatter.number(value)
	if isinstance(value, datetime):
		return formatter.moment(value)
	if isinstance(value, date):
		return formatter.day(value)
	if isinstance(value, Money):
		return f"{formatter.number(value.amount)} {value.currency or formatter.currency or ''}".strip()
	if isinstance(value, Term):
		return formatter.translate(value.text)
	if isinstance(value, Link):
		return value.label or value.name
	if isinstance(value, Reference):
		return _reference_text(value, formatter)
	if isinstance(value, Sentence):
		return render(value, formatter)
	if isinstance(value, list | tuple):
		return ", ".join(text(item, formatter) for item in value)
	return str(value)


class _Filled(dict):
	def __missing__(self, key: str) -> str:
		return ELLIPSIS


def _fill(sentence: Sentence, formatter: Formatter, values: Mapping[str, str]) -> str:
	filled = _Filled(values)
	for template in (formatter.translate(sentence.text), sentence.text):
		try:
			return template.format_map(filled)
		except ValueError, AttributeError, IndexError, KeyError, TypeError:
			continue
	return sentence.text


def render(sentence: Sentence, formatter: Formatter) -> str:
	"""The sentence translated and filled with its values. A placeholder without a value shows an ellipsis; a
	translation that cannot be filled falls back to the English text, and that to the text as it is."""
	return _fill(sentence, formatter, {key: text(value, formatter) for key, value in sentence.values.items()})


def _link_of(value: object, formatter: Formatter) -> dict[str, str] | None:
	if isinstance(value, Link):
		return {"doctype": value.doctype, "name": value.name}
	if isinstance(value, Reference):
		found = _found(value, formatter)
		return {"doctype": found.doctype, "name": found.name} if found is not None else None
	return None


def cell(value: object, formatter: Formatter) -> dict[str, object]:
	"""A value for a table: its text, the document it links to, and whether it is an amount, which a table aligns
	to the right."""
	amount = isinstance(value, Money | Decimal)
	return {"text": text(value, formatter), "link": _link_of(value, formatter), "amount": amount}


MARKER = re.compile(r"\x00(\d+)\x00")


def _pieces(value: object, formatter: Formatter) -> list[tuple[str, dict[str, str] | None]]:
	if isinstance(value, Sentence):
		pieces = [_pieces(item, formatter) for item in value.values.values()]
		markers = {key: f"\x00{index}\x00" for index, key in enumerate(value.values)}
		found: list[tuple[str, dict[str, str] | None]] = []
		for index, piece in enumerate(MARKER.split(_fill(value, formatter, markers))):
			found += pieces[int(piece)] if index % 2 else [(piece, None)]
		return found
	if isinstance(value, list | tuple):
		joined: list[tuple[str, dict[str, str] | None]] = []
		for index, item in enumerate(value):
			joined += ([(", ", None)] if index else []) + _pieces(item, formatter)
		return joined
	return [(text(value, formatter), _link_of(value, formatter))]


def parts(value: object, formatter: Formatter) -> list[dict[str, object]]:
	"""A value as `text` shows it, in pieces: each piece of text with the document it links to, or None; pieces of
	plain text that follow each other are one, and empty ones are left out."""
	found: list[dict[str, object]] = []
	for piece, link in _pieces(value, formatter):
		if not piece:
			continue
		if link is None and found and found[-1]["link"] is None:
			found[-1]["text"] += piece  # type: ignore[operator]
		else:
			found.append({"text": piece, "link": link})
	return found


def shorten(value: str, limit: int) -> str:
	"""A text with its runs of blanks reduced, cut at a word before `limit` characters with an ellipsis."""
	plain = " ".join(value.split())
	if len(plain) <= limit:
		return plain
	cut = plain[: limit - 1]
	if " " in cut:
		cut = cut.rsplit(" ", 1)[0] + " "
	return cut + ELLIPSIS


@dataclass(frozen=True)
class Row:
	"""One line of a table of label and value; the label is an English text the user interface translates."""

	label: str
	value: object

	def __post_init__(self) -> None:
		if not isinstance(self.label, str) or not self.label.strip():
			raise InvalidView("a row has a label")


def _tuple_of(label: str, items: object, kind: type) -> tuple:
	if not isinstance(items, tuple) or not all(isinstance(item, kind) for item in items):
		raise InvalidView(f"the {label} are a tuple of {kind.__name__}")
	return items


@dataclass(frozen=True)
class Summary:
	"""What a row of the list of decisions shows of the document: its date, its amount, its counterparty and a short
	text. Each is a value, or None when the document has none."""

	day: object = None
	amount: object = None
	party: object = None
	text: object = None


@dataclass(frozen=True)
class DocumentView:
	"""The document a decision is about: a headline, a table of what is known, the labels of what matters and is not
	known, and its summary for the list."""

	headline: Sentence
	rows: tuple[Row, ...] = ()
	unknown: tuple[str, ...] = ()
	summary: Summary = field(default_factory=Summary)

	def __post_init__(self) -> None:
		if not isinstance(self.headline, Sentence):
			raise InvalidView("a document view has a sentence as its headline")
		_tuple_of("rows of a document view", self.rows, Row)
		_tuple_of("unknown labels of a document view", self.unknown, str)
		if not all(label.strip() for label in self.unknown):
			raise InvalidView("an unknown label of a document view is empty")


@dataclass(frozen=True)
class Line:
	"""A line of a voucher as a bookkeeper writes it: the account, debit and credit, and the party."""

	account: object
	debit: object
	credit: object
	party: object = None


@dataclass(frozen=True)
class VoucherView:
	"""The voucher an action would create: its kind, its header as rows, its lines with their totals, its remark."""

	title: object
	rows: tuple[Row, ...] = ()
	lines: tuple[Line, ...] = ()
	totals: tuple[object, object] | None = None
	remark: str | None = None

	def __post_init__(self) -> None:
		_tuple_of("rows of a voucher view", self.rows, Row)
		_tuple_of("lines of a voucher view", self.lines, Line)


REASON_STATES = frozenset({"passed", "failed", "info"})
"""Whether a reason of a proposal speaks for it, against it, or is only a note."""


@dataclass(frozen=True)
class ProposalView:
	"""What the action of a decision proposes: a headline, the voucher or None, the reasons of the pack in
	sentences, and the checks that could judge nothing because nothing was proposed. `what`, when given, says what the
	voucher is without saying whether it is proposed, so that the presentation says whether it was posted, taken back
	or would be posted. `why_states`, when given, says for each reason whether it speaks for the proposal (`passed`),
	against it (`failed`) or is only a note (`info`), so that a reader never sees a reason against it ticked."""

	headline: Sentence
	voucher: VoucherView | None = None
	why: tuple[Sentence, ...] = ()
	not_evaluated: frozenset[str] = frozenset()
	what: Sentence | None = None
	why_states: tuple[str, ...] = ()

	def __post_init__(self) -> None:
		if not isinstance(self.headline, Sentence):
			raise InvalidView("a proposal view has a sentence as its headline")
		if self.what is not None and not isinstance(self.what, Sentence):
			raise InvalidView("what a proposal view's voucher is, is a sentence")
		if self.voucher is not None and not isinstance(self.voucher, VoucherView):
			raise InvalidView("the voucher of a proposal view is a voucher view")
		_tuple_of("reasons of a proposal view", self.why, Sentence)
		object.__setattr__(self, "not_evaluated", frozenset(self.not_evaluated))
		if isinstance(self.why_states, str):
			raise InvalidView("the states of the reasons of a proposal view are a list of states")
		states = tuple(self.why_states)
		if states and (len(states) != len(self.why) or not set(states) <= REASON_STATES):
			raise InvalidView(
				"a proposal view gives one state of passed, failed or info for each of its reasons"
			)
		object.__setattr__(self, "why_states", states)
