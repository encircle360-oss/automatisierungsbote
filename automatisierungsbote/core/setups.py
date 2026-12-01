"""The setup of the questions of a company as the settings store it, without Frappe.

`context.py` knows what one setup is: a mode, a text and the blocks that are sent. This module knows what is stored
of it and how it is read back. Per question (a prompt template) the settings keep the operator's text and its mode,
the version of the setup, and only the **deviations** from the defaults of the blocks: a block the operator switched
on that is off by default, or off that is on by default. A block that a pack adds later therefore follows its default
for every operator who never ticked it, and a block that no longer exists is ignored and reported, never an error.

The stored value is one JSON object, `{"format": 1, "questions": {<template>: {...}}}`. An entry holds `text`, `mode`,
`blocks` (name to on or off), `version` and `changed_at`; any other key a later package adds, such as the options for
looking things up, is kept as it is. The version counts up each time what is asked changes (`bump`); what a client
says of it is never taken, so that the counter and the date of the change are the server's.

`guidance_slot` makes the text a template puts where its guidance stands, and `Request` is what a template composes
its request from."""

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from automatisierungsbote.core import canonical
from automatisierungsbote.core.context import MAX_TEXT, Mode, Offered, Setup, normalised, select
from automatisierungsbote.core.names import is_name

FORMAT = 1
"""The version of the stored form of the setups."""
OPERATOR_HEAD = "Additional guidance of the operator:"
REPLACED_HEAD = "Guidance of the operator:"
KNOWN = frozenset({"text", "mode", "blocks", "version", "changed_at", "tried"})
"""The keys of an entry that this module reads itself; any other key is kept."""


class SetupError(ValueError):
	"""A setup that cannot stand."""


def guidance_slot(shipped: str, setup: Setup) -> str:
	"""The text that stands where the guidance of a template stands: the shipped guidance as it is, followed by the
	text of the operator when it extends it, or the text of the operator alone when it replaces it."""
	if setup.mode == Mode.REPLACE:
		return f"{REPLACED_HEAD}\n{setup.text}"
	if not setup.text:
		return shipped
	return f"{shipped}\n{OPERATOR_HEAD}\n{setup.text}"


@dataclass(frozen=True)
class Request:
	"""What a template composes its request from: the text of its guidance slot, the names of the blocks that are
	sent in order, and for each of them the content it has to show, None where it has none."""

	guidance: str
	blocks: tuple[str, ...]
	content: Mapping[str, object] = field(repr=False)

	def __post_init__(self) -> None:
		if set(self.content) != set(self.blocks):
			raise SetupError("the content of a request is exactly that of its blocks")


def _plain_names(value: object, what: str) -> None:
	if not is_name(value):
		raise SetupError(f"the {what} is a plain name, not {value!r}")


@dataclass(frozen=True)
class Entry:
	"""The stored setup of one question: the text and its mode, the deviations from the defaults of the blocks (name
	to on or off), the version and the time of the last change as the server wrote them, and what later packages
	store beside."""

	text: str = ""
	mode: Mode = Mode.EXTEND
	blocks: Mapping[str, bool] = field(default_factory=dict)
	version: int = 0
	changed_at: str = ""
	extra: Mapping[str, object] = field(default_factory=dict)
	tried: int = 0

	def __post_init__(self) -> None:
		if not isinstance(self.text, str):
			raise SetupError("the text of a setup is a text")
		try:
			mode = Mode(self.mode)
		except ValueError:
			raise SetupError(f"the mode is extend or replace, not {self.mode!r}") from None
		text = normalised(self.text)
		if len(text) > MAX_TEXT:
			raise SetupError(f"the text has more than {MAX_TEXT} characters")
		if mode == Mode.REPLACE and not text:
			raise SetupError("replacing the guidance needs a text")
		if isinstance(self.version, bool) or not isinstance(self.version, int) or self.version < 0:
			raise SetupError("the version of a setup is a whole number from 0")
		if isinstance(self.tried, bool) or not isinstance(self.tried, int) or self.tried < 0:
			raise SetupError("the version a trial ran for is a whole number from 0")
		if not isinstance(self.changed_at, str):
			raise SetupError("the time of a change is a text")
		if not isinstance(self.blocks, Mapping) or not isinstance(self.extra, Mapping):
			raise SetupError("the deviations and the other options of a setup are mappings")
		for name, on in self.blocks.items():
			_plain_names(name, "name of a block")
			if not isinstance(on, bool):
				raise SetupError(f"the block {name} is on or off")
		for name in self.extra:
			_plain_names(name, "name of an option")
			if name in KNOWN:
				raise SetupError(f"the option {name} is a field of the setup")
		object.__setattr__(self, "mode", mode)
		object.__setattr__(self, "text", text)
		object.__setattr__(self, "blocks", dict(sorted(self.blocks.items())))
		object.__setattr__(self, "extra", dict(sorted(self.extra.items())))

	def resolve(self, declared: Iterable[Offered]) -> Resolved:
		"""The setup that is asked with, for the blocks a template takes: each block follows its default unless this
		entry deviates, a required block is on, and a deviation for a block that is not declared is ignored and named."""
		offered = list(declared)
		known = {block.name for block in offered}
		ignored = tuple(name for name in self.blocks if name not in known)
		on = [
			block.name
			for block in offered
			if not block.required and self.blocks.get(block.name, block.default)
		]
		return Resolved(Setup(self.mode, self.text, self.version, select(offered, on)), ignored)

	def form(self) -> dict[str, object]:
		"""The entry as it is stored."""
		return {
			**self.extra,
			"text": self.text,
			"mode": str(self.mode),
			"blocks": dict(self.blocks),
			"version": self.version,
			"changed_at": self.changed_at,
			"tried": self.tried,
		}

	def same_content(self, other: Entry) -> bool:
		"""Whether the other entry asks the same question: the same text, mode, deviations and options; the version
		and the date of the change do not count."""
		return (self.text, self.mode, self.blocks, self.extra) == (
			other.text,
			other.mode,
			other.blocks,
			other.extra,
		)

	@property
	def is_default(self) -> bool:
		"""Whether the entry changes nothing and has never counted: it need not be stored."""
		return self.version == 0 and self.same_content(Entry())


@dataclass(frozen=True)
class Resolved:
	"""The setup a question is asked with, and the names of the stored deviations that name no block of it."""

	setup: Setup
	ignored: tuple[str, ...] = ()


def ticks(declared: Iterable[Offered], on: Iterable[str]) -> dict[str, bool]:
	"""The deviations from the defaults that the ticked blocks make: a block that is ticked and off by default, or
	not ticked and on by default. A required block never deviates, and a tick of a block that is not declared is
	refused."""
	offered = list(declared)
	wanted = set(on)
	unknown = sorted(wanted - {block.name for block in offered})
	if unknown:
		raise SetupError(f"no such block: {', '.join(unknown)}")
	return {
		block.name: block.name in wanted
		for block in offered
		if not block.required and (block.name in wanted) != block.default
	}


@dataclass(frozen=True)
class Problem:
	"""Why a stored setup cannot be read: `unreadable` for the whole value, `invalid` for the entry of one question."""

	code: str
	template: str


@dataclass(frozen=True)
class Parsed:
	"""The stored setups of a company as they read: the entry of each question that has one, the names of the
	questions whose entry cannot be read, and whether the whole value cannot."""

	entries: Mapping[str, Entry] = field(default_factory=dict)
	broken: frozenset[str] = frozenset()
	whole: bool = False

	def entry(self, template: str) -> Entry:
		"""The entry of a question: the default one when it has none; a setup that cannot be read is refused."""
		if self.whole or template in self.broken:
			raise SetupError(f"the setup of {template} cannot be read")
		return self.entries.get(template, Entry())

	@property
	def problems(self) -> tuple[Problem, ...]:
		if self.whole:
			return (Problem("unreadable", ""),)
		return tuple(Problem("invalid", name) for name in sorted(self.broken))


EMPTY = Parsed()


def _entry(value: object) -> Entry:
	if not isinstance(value, Mapping):
		raise SetupError("the setup of a question is an object")
	return Entry(
		text=value.get("text", ""),  # type: ignore[arg-type]
		mode=value.get("mode", Mode.EXTEND),  # type: ignore[arg-type]
		blocks=value.get("blocks", {}),  # type: ignore[arg-type]
		version=value.get("version", 0),  # type: ignore[arg-type]
		changed_at=value.get("changed_at", ""),  # type: ignore[arg-type]
		tried=value.get("tried", 0),  # type: ignore[arg-type]
		extra={key: item for key, item in value.items() if key not in KNOWN},
	)


def parse(text: object) -> Parsed:
	"""The setups from the stored value. Nothing stored is no setup; a value that is no setup of this format is
	unreadable as a whole, and an entry that is not valid breaks its question only."""
	if text is None or (isinstance(text, str) and not text.strip()):
		return EMPTY
	try:
		found = json.loads(text)  # type: ignore[arg-type]
	except ValueError, TypeError:
		return Parsed(whole=True)
	if found == {}:
		return EMPTY
	if (
		not isinstance(found, dict)
		or found.get("format") != FORMAT
		or not isinstance(found.get("questions"), dict)
	):
		return Parsed(whole=True)
	entries: dict[str, Entry] = {}
	broken: set[str] = set()
	for name, value in found["questions"].items():
		try:
			_plain_names(name, "name of a question")
			entries[name] = _entry(value)
		except SetupError:
			broken.add(name)
	return Parsed(entries, frozenset(broken))


def dump(entries: Mapping[str, Entry]) -> str:
	"""The stored value of the entries in canonical form; an entry that changes nothing and has never counted is left
	out, and nothing to store is an empty text."""
	kept = {name: entry.form() for name, entry in entries.items() if not entry.is_default}
	if not kept:
		return ""
	return canonical.canonical_json({"format": FORMAT, "questions": kept})


def bump(before: Mapping[str, Entry], after: Mapping[str, Entry], stamp: str) -> dict[str, Entry]:
	"""The entries to store when `after` replaces `before`: a question whose text, mode, deviations or options
	changed is one version further and dated `stamp`; one that did not keeps its version and date. What `after` says of
	the version and the date is not taken. A question that had a version and is left out or goes back to the defaults
	stays, with the defaults, so that the counter never goes back."""
	made: dict[str, Entry] = {}
	for name in sorted(set(before) | set(after)):
		old = before.get(name)
		new = after.get(name, Entry())
		if old is None:
			if new.same_content(Entry()):
				continue
			made[name] = _counted(new, 1, stamp, 0)
		elif old.same_content(new):
			made[name] = old
		else:
			made[name] = _counted(new, old.version + 1, stamp, old.tried)
	return made


def _counted(entry: Entry, version: int, stamp: str, tried: int) -> Entry:
	return Entry(entry.text, entry.mode, entry.blocks, version, stamp, entry.extra, tried)


class Notice(StrEnum):
	"""What the dialog says of a question to the operator: nothing, that automatic rules ask it and the current
	version was not tried on the latest cases, or that it was."""

	NONE = "none"
	UNTRIED = "untried"
	TRIED = "tried"


def notice(automatic_rules: int, entry: Entry) -> Notice:
	"""The note for a question that `automatic_rules` released rules in the mode Automatic ask: a change applies to
	their next cases at once, so the note stays until a trial has run for the current version. Informational only."""
	if automatic_rules < 1:
		return Notice.NONE
	return Notice.TRIED if entry.version > 0 and entry.tried == entry.version else Notice.UNTRIED


def unknown(entries: Mapping[str, Entry], known: Mapping[str, Sequence[Offered]]) -> tuple[str, ...]:
	"""What the entries name that does not exist: a question as its name, a block as `<question>/<block>`."""
	found = []
	for name, entry in sorted(entries.items()):
		if name not in known:
			found.append(name)
			continue
		declared = {block.name for block in known[name]}
		found += [f"{name}/{block}" for block in entry.blocks if block not in declared]
	return tuple(found)
