"""A pattern of invoice numbers derived from the numbers a company already has, so that a bookkeeper does not have to
write a regular expression.

Each number is read as its shape: a run of letters is kept as it is, a run of digits becomes a run of digits, and
any other character is kept, escaped where the safe subset of patterns needs it (`core.pattern`). Numbers of the same
shape differ only in their digits; their runs of digits take the lengths seen, such as `\\d{4}` or `\\d{2,4}`. The most
common shapes are joined with `|` until `COVERAGE` of the numbers match or the pattern would grow beyond the bounds
of the safe subset; the result says how many of the numbers it matches, so that a person can judge it before taking
it. Letters are compared without regard to case, as the pack finds invoice numbers."""

import re
from collections.abc import Iterable
from dataclasses import dataclass

from automatisierungsbote.core.pattern import ESCAPABLE, MAX_PATTERN_LENGTH

SPECIAL = ESCAPABLE - {"-", "/"}
"""The characters a pattern escapes to read them literally; a hyphen and a slash read literally as they are."""
COVERAGE = 0.95
"""The share of the numbers the derived pattern should match before it stops adding shapes."""
RUNS = re.compile(r"[^\W\d_]+|\d+|.", re.DOTALL)


@dataclass(frozen=True)
class Derived:
	"""A derived pattern, or None without numbers; how many of the distinct numbers it matches, of how many, and the
	share in whole percent, rounded down; and one number of each shape it takes, as an example."""

	pattern: str | None
	matched: int
	total: int
	examples: tuple[str, ...] = ()

	@property
	def share(self) -> int:
		return self.matched * 100 // self.total if self.total else 0


def _skeleton(number: str) -> tuple[tuple[str, str], ...]:
	"""The shape of a number without the lengths of its digit runs: letters in lower case, digits as one run."""
	parts = []
	for run in RUNS.findall(number):
		if run.isdigit():
			parts.append(("digits", ""))
		elif run.isalpha():
			parts.append(("letters", run.casefold()))
		else:
			parts.append(("other", run))
	return tuple(parts)


def _render(numbers: list[str]) -> str:
	"""The pattern of numbers of one shape, with the letters of the first and the lengths of all their digit runs."""
	runs = [RUNS.findall(number) for number in numbers]
	pieces = []
	for index, run in enumerate(runs[0]):
		if run.isdigit():
			lengths = [len(item[index]) for item in runs]
			low, high = min(lengths), max(lengths)
			pieces.append(f"\\d{{{low}}}" if low == high else f"\\d{{{low},{high}}}")
		elif run in SPECIAL:
			pieces.append(f"\\{run}")
		else:
			pieces.append(run)
	return "".join(pieces)


def derive_pattern(numbers: Iterable[object]) -> Derived:
	"""The pattern of the most common shapes of the numbers, how many of the distinct numbers it matches, and an
	example of each shape it takes."""
	distinct = list(
		dict.fromkeys(number.strip() for number in numbers if isinstance(number, str) and number.strip())
	)
	if not distinct:
		return Derived(None, 0, 0)
	shapes: dict[tuple, list[str]] = {}
	for number in distinct:
		shapes.setdefault(_skeleton(number), []).append(number)
	ordered = sorted(shapes.values(), key=len, reverse=True)
	chosen: list[list[str]] = []
	rendered: list[str] = []
	for group in ordered:
		if sum(len(item) for item in chosen) >= COVERAGE * len(distinct):
			break
		piece = _render(group)
		if len("|".join([*rendered, piece])) > MAX_PATTERN_LENGTH:
			break
		chosen.append(group)
		rendered.append(piece)
	if not chosen:
		return Derived(None, 0, len(distinct))
	pattern = "|".join(rendered)
	compiled = re.compile(f"(?:{pattern})", re.IGNORECASE)
	matched = sum(1 for number in distinct if compiled.fullmatch(number))
	return Derived(pattern, matched, len(distinct), tuple(group[0] for group in chosen))
