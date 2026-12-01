"""The context of a model step as an operator sets it, without Frappe.

A question holds three parts. The **task** is fixed by the template and never replaced: the closed answer, the
passage the answer rests on, and that the content of third parties is no instruction. The **guidance** is the
template's professional rules; the operator's text either extends it or replaces it (`Mode`). The **data** are
blocks, each a named piece of what the question is asked about, which the operator ticks on or off; a required block
cannot be switched off, for without it there is no valid answer.

`select` turns the blocks a template can take and the operator's ticks into the blocks that are sent, `instruction`
makes the task and the guidance of the question, and `data` the blocks. A `Setup` holds what the operator chose and
gives the canonical form and the SHA-256 that a decision records, so that it shows which text and which blocks the
question was asked with; the text itself stays in the settings and is not copied into the decision."""

import hashlib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from automatisierungsbote.core import canonical
from automatisierungsbote.core.names import is_name

MAX_TEXT = 20000
"""The most characters of the text of an operator."""
NOTHING = "(nothing to show)"


class ContextError(ValueError):
	"""A setup or a block that cannot stand."""


class Mode(StrEnum):
	"""What the text of an operator does to the guidance of a template."""

	EXTEND = "extend"
	REPLACE = "replace"


class Offered(Protocol):
	"""What the selection reads of a declared block; `Block` and the declaration of the registry bring it."""

	@property
	def name(self) -> str: ...

	@property
	def default(self) -> bool: ...

	@property
	def required(self) -> bool: ...


@dataclass(frozen=True)
class Block:
	"""A block of data a question may hold: its plain name, the title a person reads, whether it is on until the
	operator says otherwise, and whether it cannot be switched off. A required block is on by default."""

	name: str
	title: str
	default: bool = True
	required: bool = False

	def __post_init__(self) -> None:
		if not is_name(self.name):
			raise ContextError(f"the name of a block is a plain name, not {self.name!r}")
		if not self.title.strip():
			raise ContextError(f"the block {self.name} has no title")
		if self.required and not self.default:
			raise ContextError(f"the block {self.name} is required, so it cannot be off by default")


def _declared(blocks: Iterable[Offered]) -> list[Offered]:
	declared = list(blocks)
	names = [block.name for block in declared]
	for name in dict.fromkeys(names):
		if names.count(name) > 1:
			raise ContextError(f"the block {name} is declared twice")
	return declared


def defaults(blocks: Iterable[Offered]) -> tuple[str, ...]:
	"""The names of the blocks that are on until the operator ticks otherwise, in the order declared."""
	return tuple(block.name for block in _declared(blocks) if block.default or block.required)


def select(blocks: Iterable[Offered], ticked: Iterable[str] | None = None) -> tuple[str, ...]:
	"""The names of the blocks that are sent, in the order declared. Without ticks (`None`) the defaults stand; with
	ticks a block is on when it is ticked or required, and a tick of a block that is not declared is refused."""
	declared = _declared(blocks)
	if ticked is None:
		return defaults(declared)
	wanted = set(ticked)
	unknown = sorted(wanted - {block.name for block in declared})
	if unknown:
		raise ContextError(f"no such block: {', '.join(unknown)}")
	return tuple(block.name for block in declared if block.required or block.name in wanted)


def normalised(text: str) -> str:
	"""A text with `\\n` line endings and without the blanks around it, as it is used and hashed."""
	return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def text_hash(text: str) -> str:
	"""The SHA-256 of a text as `normalised`, as 64 lower case hexadecimal digits."""
	return hashlib.sha256(normalised(text).encode("utf-8")).hexdigest()


def _plain_name(value: object, what: str) -> None:
	if not is_name(value):
		raise ContextError(f"the {what} is a plain name, not {value!r}")


@dataclass(frozen=True)
class Setup:
	"""What an operator chose for one question: the mode and the text, the version of that text in the settings
	(0 while there is none), and the names of the blocks that are sent, in order. The text is kept normalised."""

	mode: Mode = Mode.EXTEND
	text: str = ""
	version: int = 0
	blocks: tuple[str, ...] = ()

	def __post_init__(self) -> None:
		try:
			mode = Mode(self.mode)
		except ValueError:
			raise ContextError(f"the mode is extend or replace, not {self.mode!r}") from None
		text = normalised(self.text)
		if len(text) > MAX_TEXT:
			raise ContextError(f"the text has more than {MAX_TEXT} characters")
		if mode == Mode.REPLACE and not text:
			raise ContextError("replacing the guidance needs a text")
		if isinstance(self.version, bool) or not isinstance(self.version, int) or self.version < 0:
			raise ContextError("the version of the text is a whole number from 0")
		if isinstance(self.blocks, str):
			raise ContextError("the blocks are a list of names")
		blocks = tuple(self.blocks)
		for name in blocks:
			_plain_name(name, "name of a block")
		if len(set(blocks)) != len(blocks):
			raise ContextError("a block is sent once")
		object.__setattr__(self, "mode", mode)
		object.__setattr__(self, "text", text)
		object.__setattr__(self, "blocks", blocks)

	def form(self, template: str, template_version: int) -> dict[str, object]:
		"""What a decision records of the setup beside the template: the template and its version, the mode, the
		version and the SHA-256 of the text, and the blocks sent. The text itself is not in it."""
		_plain_name(template, "name of a template")
		if (
			isinstance(template_version, bool)
			or not isinstance(template_version, int)
			or template_version < 1
		):
			raise ContextError("the version of a template is a whole number from 1")
		return {
			"template": template,
			"template_version": template_version,
			"mode": str(self.mode),
			"text_version": self.version,
			"text_sha256": text_hash(self.text),
			"blocks": list(self.blocks),
		}

	def digest(self, template: str, template_version: int) -> str:
		"""The SHA-256 of the canonical form of the setup, which names the version of the setup as a whole."""
		return canonical.digest(self.form(template, template_version))


@dataclass(frozen=True)
class Section:
	"""The text of one block as the question holds it, under the title a person reads."""

	name: str
	title: str
	text: str

	def __post_init__(self) -> None:
		_plain_name(self.name, "name of a block")
		if not self.title.strip():
			raise ContextError(f"the block {self.name} has no title")


def instruction(task: str, guidance: str, setup: Setup) -> str:
	"""The task and the guidance of a question. The task always comes first and is never replaced. The guidance is
	that of the template, extended by the text of the operator or, in the mode replace, replaced by it."""
	task = normalised(task)
	if not task:
		raise ContextError("a question has a task")
	own = setup.text
	shipped = "" if setup.mode == Mode.REPLACE else normalised(guidance)
	parts = [task]
	if setup.mode == Mode.REPLACE:
		parts.append(f"Guidance:\n{own}")
	else:
		if shipped:
			parts.append(f"Guidance:\n{shipped}")
		if own:
			parts.append(f"Additional guidance of the operator:\n{own}")
	return "\n\n".join(parts)


def data(setup: Setup, sections: Sequence[Section]) -> str:
	"""The data of a question: each block under its title, in the order of the setup. The sections are exactly the
	blocks of the setup, so that what is sent is what the decision records; a block with nothing to show says so."""
	names = [section.name for section in sections]
	if names != list(setup.blocks):
		raise ContextError(f"the sections {names} are not the blocks of the setup {list(setup.blocks)}")
	if not sections:
		return ""
	body = (f"## {section.title.strip()}\n{normalised(section.text) or NOTHING}" for section in sections)
	return "Data:\n\n" + "\n\n".join(body)
