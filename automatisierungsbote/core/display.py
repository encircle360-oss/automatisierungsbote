"""What a decision shows a person: sentences with typed values, and the views a pack gives of its document and of the
proposal of its action.

A pack never formats a value and never translates a text itself. It gives English source texts with named
placeholders (`Sentence`) and typed values: an amount as `Decimal` or `Money`, a date as `date`, a word the user
interface translates as `Term`, a document as `Link`. `render` translates the text and fills it with the values,
each formatted by the `Formatter` the site gives, so that the same view reads in the language and with the number
and date formats of the person who reads it. Nothing here produces markup: every text is plain and is escaped where
it is shown."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

ELLIPSIS = "…"


class InvalidView(ValueError):
	"""A sentence or view that is not well formed."""


@dataclass(frozen=True)
class Money:
	"""An amount with its currency, shown as the number followed by the currency code."""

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
	"""How the site translates a text and formats a date, a point in time and a number for the person reading."""

	translate: Callable[[str], str] = _identity
	day: Callable[[date], str] = date.isoformat
	moment: Callable[[datetime], str] = datetime.isoformat
	number: Callable[[Decimal], str] = number_text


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
		return f"{formatter.number(value.amount)} {value.currency or ''}".strip()
	if isinstance(value, Term):
		return formatter.translate(value.text)
	if isinstance(value, Link):
		return value.label or value.name
	if isinstance(value, Sentence):
		return render(value, formatter)
	if isinstance(value, list | tuple):
		return ", ".join(text(item, formatter) for item in value)
	return str(value)


class _Filled(dict):
	def __missing__(self, key: str) -> str:
		return ELLIPSIS


def render(sentence: Sentence, formatter: Formatter) -> str:
	"""The sentence translated and filled with its values. A placeholder without a value shows an ellipsis; a
	translation that cannot be filled falls back to the English text, and that to the text as it is."""
	values = _Filled({key: text(value, formatter) for key, value in sentence.values.items()})
	for template in (formatter.translate(sentence.text), sentence.text):
		try:
			return template.format_map(values)
		except ValueError, AttributeError, IndexError, KeyError, TypeError:
			continue
	return sentence.text


def cell(value: object, formatter: Formatter) -> dict[str, object]:
	"""A value for a table: its text, the document it links to, and whether it is an amount, which a table aligns
	to the right."""
	link = {"doctype": value.doctype, "name": value.name} if isinstance(value, Link) else None
	amount = isinstance(value, Money | Decimal)
	return {"text": text(value, formatter), "link": link, "amount": amount}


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

	date: object = None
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


@dataclass(frozen=True)
class ProposalView:
	"""What the action of a decision proposes: a headline, the voucher or None, the reasons of the pack in
	sentences, and the checks that could judge nothing because nothing was proposed."""

	headline: Sentence
	voucher: VoucherView | None = None
	why: tuple[Sentence, ...] = ()
	not_evaluated: frozenset[str] = frozenset()

	def __post_init__(self) -> None:
		if not isinstance(self.headline, Sentence):
			raise InvalidView("a proposal view has a sentence as its headline")
		if self.voucher is not None and not isinstance(self.voucher, VoucherView):
			raise InvalidView("the voucher of a proposal view is a voucher view")
		_tuple_of("reasons of a proposal view", self.why, Sentence)
		object.__setattr__(self, "not_evaluated", frozenset(self.not_evaluated))
