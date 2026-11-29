"""The registry the packs register into: named fact providers, actions and checks.

A pack is a module with a function `register(registry)`. The core knows no pack and no domain; it only holds
what the packs register, under a name that is unique within its kind, and lists it in a fixed order, so that two
sites with the same packs see the same entries in the same order."""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum
from types import ModuleType
from typing import Any

# Lower case words joined by "_", in groups joined by ".": names end up in logs and settings, so they stay plain.
NAME = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*(?:\.[a-z][a-z0-9]*(?:_[a-z0-9]+)*)*")


class Kind(StrEnum):
	FACT_PROVIDER = "fact provider"
	ACTION = "action"
	CHECK = "check"


class RegistryError(Exception):
	pass


class DuplicateName(RegistryError):
	pass


class UnknownName(RegistryError, LookupError):
	pass


class InvalidEntry(RegistryError, ValueError):
	pass


@dataclass(frozen=True)
class Entry:
	kind: Kind
	name: str
	pack: str
	target: Callable[..., Any]


class Registry:
	def __init__(self) -> None:
		self._entries: dict[tuple[Kind, str], Entry] = {}

	def register(self, kind: Kind, name: str, target: Callable[..., Any], *, pack: str) -> Entry:
		"""Adds an entry; a name that its kind already holds is refused, whichever pack registered it."""
		kind = Kind(kind)
		for label, value in (("name", name), ("pack", pack)):
			if not isinstance(value, str) or not NAME.fullmatch(value):
				raise InvalidEntry(f"the {label} {value!r} of a {kind} is not a valid name")
		if not callable(target):
			raise InvalidEntry(f"the {kind} {name!r} of the pack {pack!r} is not callable")
		existing = self._entries.get((kind, name))
		if existing is not None:
			raise DuplicateName(
				f"the {kind} {name!r} of the pack {pack!r} is already registered by the pack {existing.pack!r}"
			)
		entry = Entry(kind=kind, name=name, pack=pack, target=target)
		self._entries[(kind, name)] = entry
		return entry

	def get(self, kind: Kind, name: str) -> Entry:
		try:
			return self._entries[(Kind(kind), name)]
		except KeyError:
			raise UnknownName(f"no {Kind(kind)} is registered as {name!r}") from None

	def entries(self, kind: Kind | None = None) -> tuple[Entry, ...]:
		"""The entries by kind, in the order of Kind, and by name within a kind; never in registration order."""
		order = {member: index for index, member in enumerate(Kind)}
		selected = (entry for entry in self._entries.values() if kind is None or entry.kind == Kind(kind))
		return tuple(sorted(selected, key=lambda entry: (order[entry.kind], entry.name)))

	def names(self, kind: Kind) -> tuple[str, ...]:
		return tuple(entry.name for entry in self.entries(kind))


def build(packs: Iterable[ModuleType]) -> Registry:
	"""A registry with what each pack registers; a pack without a register function is refused."""
	registry = Registry()
	for pack in packs:
		register = getattr(pack, "register", None)
		if not callable(register):
			raise InvalidEntry(f"the pack {pack.__name__} has no register function")
		register(registry)
	return registry
