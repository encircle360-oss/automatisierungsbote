"""Readings of one question, and when they settle an answer.

A question may be asked more than once: in several readings, which are variants of the request (a text reading and a
reading of the page images), and of one model or of two. The readings are independent, so that no answer enters
the request of another. The answer is settled when every reading gave a valid answer and no reading contradicts
another; otherwise the case is at most a proposal, and `Settlement.detail` names which readings differ in which
field.

How two answers are compared, and what the settled answer is made of, is a property of the kind of the answer
(`COMPARISONS`), not of the engine:

- a choice and a classification are whole: two readings agree when they give the same value;
- an extraction and a record are compared by field: a field one reading leaves empty does not contradict a value
  another gives, and two values must be equal. A list is compared entry by entry, in the order given; two lists of
  different lengths contradict each other unless one of them is empty. The settled answer takes, for each field, the
  first value any reading gives.

A template may name the fields that count (`core`), and the fields that do not (`ignored`, where `*` stands for the
index of a list entry, as in `lines.*.reason`), such as an explanation in free words that two models never write the
same; a difference elsewhere does not unsettle the answer, and the settled answer takes the value of the first reading
that gives one, in the order the readings are named.

Pure, without Frappe."""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from automatisierungsbote.core.questions import ANSWER_KEY, REPAIRED_KEY, REPAIRS_KEY, QuestionKind

FIELDS_SHOWN = 5
"""The most fields of one pair of readings the detail of a disagreement names."""
PAIRS_SHOWN = 6
"""The most pairs of readings the detail of a disagreement names."""


@dataclass(frozen=True)
class Given:
	"""What one reading gave: its label, such as `text` or `image#2`, and the facts of its valid answer."""

	label: str
	facts: Mapping[str, object]


@dataclass(frozen=True)
class Disagreement:
	"""Two readings that contradict each other, and the paths of the fields where they do."""

	first: str
	second: str
	fields: tuple[str, ...]


@dataclass(frozen=True)
class Settlement:
	"""The answer the readings settle on, or None with the disagreements that prevent it."""

	facts: Mapping[str, object] | None
	disagreements: tuple[Disagreement, ...]

	@property
	def settled(self) -> bool:
		return self.facts is not None

	def detail(self) -> str:
		"""Which readings differ in which field, for the reason of a case that is not settled; empty when it is."""
		shown = [self._pair(pair) for pair in self.disagreements[:PAIRS_SHOWN]]
		hidden = len(self.disagreements) - PAIRS_SHOWN
		if hidden > 0:
			shown.append(f"and {hidden} more pairs")
		return "; ".join(shown)

	@staticmethod
	def _pair(pair: Disagreement) -> str:
		fields = ", ".join(pair.fields[:FIELDS_SHOWN])
		hidden = len(pair.fields) - FIELDS_SHOWN
		more = f" and {hidden} more" if hidden > 0 else ""
		return f"{pair.first} vs {pair.second}: {fields}{more}"


def model_set_identity(identities: Iterable[str]) -> str:
	"""The identity of the models of a company as decisions and the hit-rate gate record it: the identities of its
	models (`records.settings.model_identity`), each once, in alphabetical order and joined by " + ", so that the same
	models in another order are the same set, a second model is another set, and one model is recorded exactly as it
	always was."""
	return " + ".join(sorted({item for item in identities if item}))


def in_core(path: str, core: tuple[str, ...] | None) -> bool:
	"""Whether a path of a field counts: without a declared core every field does; otherwise the path is one of the
	names or lies below one of them."""
	return core is None or any(path == name or path.startswith(f"{name}.") for name in core)


def ignored_path(path: str, ignored: Iterable[str]) -> bool:
	"""Whether a path lies at or below one of the ignored fields; `*` in a field matches the index of a list entry."""
	parts = path.split(".")
	for pattern in ignored:
		wanted = pattern.split(".")
		if len(wanted) <= len(parts) and all(
			part == want or (want == "*" and part.isdigit())
			for part, want in zip(parts, wanted, strict=False)
		):
			return True
	return False


def counts(path: str, core: tuple[str, ...] | None, ignored: Iterable[str] = ()) -> bool:
	"""Whether a difference at a path counts: it lies in the core (`in_core`) and in no ignored field."""
	return in_core(path, core) and not ignored_path(path, ignored)


def _is_list(value: object) -> bool:
	return isinstance(value, list | tuple)


def _empty(value: object) -> bool:
	return value is None or (_is_list(value) and not value) or (isinstance(value, str) and not value.strip())


def _clash(one: object, other: object, path: str) -> list[str]:
	"""The paths where two values contradict each other; silence, an empty value, contradicts nothing."""
	if _empty(one) or _empty(other):
		return []
	if isinstance(one, Mapping) and isinstance(other, Mapping):
		found: list[str] = []
		for key in dict.fromkeys([*one, *other]):
			found += _clash(one.get(key), other.get(key), f"{path}.{key}" if path else key)
		return found
	if _is_list(one) and _is_list(other):
		if len(one) != len(other):
			return [path]
		found = []
		for index, (left, right) in enumerate(zip(one, other, strict=True)):
			found += _clash(left, right, f"{path}.{index}")
		return found
	return [] if _same(one, other) else [path]


def _same(one: object, other: object) -> bool:
	"""Equal values of the same sort: a boolean is no number, a number no text."""
	if isinstance(one, bool) != isinstance(other, bool):
		return False
	if isinstance(one, Decimal | int) != isinstance(other, Decimal | int):
		return False
	return one == other


def _fill(one: object, other: object) -> object:
	"""The first value that is given, objects and lists filled from both, entry by entry."""
	if _empty(one):
		return other
	if _empty(other):
		return one
	if isinstance(one, Mapping) and isinstance(other, Mapping):
		return {key: _fill(one.get(key), other.get(key)) for key in dict.fromkeys([*one, *other])}
	if _is_list(one) and _is_list(other) and len(one) == len(other):
		return [_fill(left, right) for left, right in zip(one, other, strict=True)]
	return one


def _relative(key: str, answer_as: str) -> str:
	return key[len(answer_as) + 1 :]


def _whole_differences(one: Mapping[str, object], other: Mapping[str, object], answer_as: str) -> list[str]:
	return [] if one.get(answer_as) == other.get(answer_as) else [ANSWER_KEY]


def _whole_merge(given: Sequence[Given], answer_as: str) -> dict[str, object]:
	return dict(given[0].facts)


def _field_differences(one: Mapping[str, object], other: Mapping[str, object], answer_as: str) -> list[str]:
	skipped = {f"{answer_as}.{REPAIRS_KEY}", f"{answer_as}.{REPAIRED_KEY}"}
	found: list[str] = []
	for key in dict.fromkeys([*one, *other]):
		if key not in skipped:
			found += _clash(one.get(key), other.get(key), _relative(key, answer_as))
	return found


def _field_merge(given: Sequence[Given], answer_as: str) -> dict[str, object]:
	repairs, repaired = f"{answer_as}.{REPAIRS_KEY}", f"{answer_as}.{REPAIRED_KEY}"
	merged: dict[str, object] = {}
	for item in given:
		for key, value in item.facts.items():
			if key not in (repairs, repaired):
				merged[key] = _fill(merged.get(key), value)
	if any(repairs in item.facts for item in given):
		merged[repairs] = sum((Decimal(item.facts.get(repairs, 0)) for item in given), Decimal(0))
		merged[repaired] = [f"{item.label}:{path}" for item in given for path in item.facts.get(repaired, [])]
	return merged


@dataclass(frozen=True)
class Comparison:
	"""How the answers of one kind are compared and made into one: `differences(one, other, answer_as)` gives the
	paths where two answers contradict each other, `merge(given, answer_as)` the facts of the settled answer."""

	differences: Callable[[Mapping[str, object], Mapping[str, object], str], list[str]]
	merge: Callable[[Sequence[Given], str], dict[str, object]]


WHOLE = Comparison(_whole_differences, _whole_merge)
BY_FIELD = Comparison(_field_differences, _field_merge)
COMPARISONS: Mapping[QuestionKind, Comparison] = {
	QuestionKind.CHOICE: WHOLE,
	QuestionKind.CLASSIFICATION: WHOLE,
	QuestionKind.EXTRACTION: BY_FIELD,
	QuestionKind.RECORD: BY_FIELD,
}
"""The comparison each kind of answer declares; a kind without one cannot be asked in more than one reading."""


def settle(
	kind: QuestionKind,
	answer_as: str,
	given: Sequence[Given],
	core: tuple[str, ...] | None = None,
	ignored: tuple[str, ...] = (),
) -> Settlement:
	"""Whether the valid answers of the readings settle the answer, and then the answer they settle on. One reading
	settles it as it is. Several settle it when no two of them contradict each other in a field that counts
	(`counts`)."""
	if not given:
		raise ValueError("there is no reading to settle")
	if len(given) == 1:
		return Settlement(given[0].facts, ())
	comparison = COMPARISONS[QuestionKind(kind)]
	disagreements = []
	for index, one in enumerate(given):
		for other in given[index + 1 :]:
			fields = tuple(
				path
				for path in comparison.differences(one.facts, other.facts, answer_as)
				if counts(path, core, ignored)
			)
			if fields:
				disagreements.append(Disagreement(one.label, other.label, fields))
	if disagreements:
		return Settlement(None, tuple(disagreements))
	return Settlement(comparison.merge(given, answer_as), ())
