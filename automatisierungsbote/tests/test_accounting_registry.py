"""What the accounting pack puts into the registry, pinned: every trigger, fact, action with its parameters, title and
summary, check with the actions it applies to, comparer and prompt template, with the name of each callable, and
beside it the texts of the views, whose order does not matter, and the table of the starter rules with the warnings of
the optional ones. The pinned form lives in
`accounting_registry.json`; a change to the pack that changes any of it changes that file in the same pull request,
so that a change of the pack's public contents is always visible as such."""

import dataclasses
import json
from collections.abc import Mapping
from enum import Enum
from pathlib import Path
from unittest import TestCase

from automatisierungsbote.core.registry import build
from automatisierungsbote.packs import accounting
from automatisierungsbote.packs.accounting import starter, views

PINNED = Path(__file__).with_name("accounting_registry.json")


def plain(value: object) -> object:
	"""A value as JSON: a declaration by its fields, a callable by its qualified name without its module, so that
	moving a function to another module of the pack does not count as a change, and a build of the site by the action
	it builds."""
	if value is None or isinstance(value, bool | int | str):
		return value
	if isinstance(value, Enum):
		return value.value
	if dataclasses.is_dataclass(value) and not isinstance(value, type):
		fields = {field.name: plain(getattr(value, field.name)) for field in dataclasses.fields(value)}
		return {"type": type(value).__name__, **fields}
	if isinstance(value, Mapping):
		return {str(key): plain(item) for key, item in value.items()}
	if isinstance(value, list | tuple | frozenset | set):
		items = [plain(item) for item in value]
		return items if isinstance(value, list | tuple) else sorted(items, key=json.dumps)
	if hasattr(value, "action") and callable(value):
		return f"{type(value).__qualname__}({value.action})"
	if callable(value):
		return getattr(value, "__qualname__", type(value).__qualname__)
	return repr(value)


def snapshot() -> dict[str, object]:
	registry = build([accounting])
	return {
		"entries": [
			{
				"kind": entry.kind.value,
				"name": entry.name,
				"pack": entry.pack,
				"declaration": plain(entry.declaration),
			}
			for entry in registry.entries()
		],
		"views_texts": sorted(views.TEXTS),
		"starter": {
			"cases": list(starter.CASES),
			"titles": plain(starter.TITLES),
			"remarks": plain(starter.REMARKS),
			"liability_roles": plain(starter.LIABILITY_ROLES),
			"optional": plain(starter.WARNINGS),
		},
	}


class PinnedRegistryTest(TestCase):
	def test_the_registry_of_the_pack_is_the_pinned_one(self):
		pinned = json.loads(PINNED.read_text(encoding="utf-8"))
		current = json.loads(json.dumps(snapshot()))
		self.assertEqual(current["starter"], pinned["starter"])
		self.assertEqual(current["views_texts"], pinned["views_texts"])
		self.assertEqual(
			[(entry["kind"], entry["name"]) for entry in current["entries"]],
			[(entry["kind"], entry["name"]) for entry in pinned["entries"]],
		)
		for found, expected in zip(current["entries"], pinned["entries"], strict=True):
			with self.subTest(kind=found["kind"], name=found["name"]):
				self.assertEqual(found, expected)

	def test_names_the_callables_without_their_module(self):
		self.assertEqual(plain(views.describe_row), "describe_row")
		self.assertEqual(plain(accounting.site.Builder("bank.fee")), "Builder(bank.fee)")
		self.assertEqual(plain(frozenset({"b", "a"})), ["a", "b"])
		self.assertEqual(plain(Unknown()), "unknown")


class Unknown:
	def __repr__(self) -> str:
		return "unknown"
