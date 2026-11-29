"""The registry of the site: what the packs of the app register, built once per process.

The desk and the decision log look up triggers, facts, actions and checks here. A test replaces the registry for
the length of a block with one of its own (`using`), so that a pack made for the test can be released and executed
on a real site without being part of the app."""

from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache

from automatisierungsbote.core.registry import Registry, build
from automatisierungsbote.packs import PACKS

_replacements: list[Registry] = []


@cache
def _built() -> Registry:
	return build(PACKS)


def registry() -> Registry:
	return _replacements[-1] if _replacements else _built()


@contextmanager
def using(replacement: Registry) -> Iterator[Registry]:
	_replacements.append(replacement)
	try:
		yield replacement
	finally:
		_replacements.remove(replacement)
