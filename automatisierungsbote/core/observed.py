"""The values of an observed fact as the documents of a company show them, for the form of a condition that offers
them ("Choose from the rows"), without Frappe.

A fact provider that observes (`registry.FactProvider.observe`) says what the latest documents of a company show of
one of its observed facts, as `Seen` values. `choices` turns them into what the browser receives: each value under a
key that only the holder of the server's secret can compute (`value_key`), shown in full only for a fact declared
plain and masked otherwise (`masked`), so that the browser receives an account identifier in full only once a person
has chosen it; `chosen` reads the keys back into the values offered."""

import hashlib
import hmac
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date

MAX_CHOICES = 500
"""The most values a form is offered at once, the most frequent first; what the condition holds is offered besides."""

_WHITESPACE = re.compile(r"\s+")


@dataclass(frozen=True)
class Seen:
	"""One value of a fact on the documents of a company: on how many, the date of the latest, the name a person
	recognises it by where the documents have one, and the English labels of the kinds of document it was seen on,
	such as the directions of a payment, which the user interface translates."""

	value: str
	rows: int
	latest: date | None = None
	name: str | None = None
	kinds: tuple[str, ...] = ()


def masked(value: str) -> str:
	"""A value as a picker shows an account identifier: its first and last four characters, without blanks and in
	upper case; a value of eight characters or fewer has nothing to hide behind them and is shown whole."""
	compact = _WHITESPACE.sub("", value).upper()
	return compact if len(compact) <= 8 else f"{compact[:4]}…{compact[-4:]}"


def value_key(secret: str | bytes, scope: str, value: str) -> str:
	"""The key under which a value travels to the browser: a keyed hash of the value within its scope, such as the
	user and the company, that only the holder of the secret can compute."""
	key = secret.encode() if isinstance(secret, str) else secret
	return hmac.new(key, f"{scope}\n{value}".encode(), hashlib.sha256).hexdigest()[:32]


def _same(value: str) -> str:
	"""A value as a condition compares it: without the blanks around it and without regard to case."""
	return value.strip().casefold()


def ordered(seen: Iterable[Seen]) -> list[Seen]:
	"""The most rows first, then the latest first, a value without a date last, then by value."""
	return sorted(seen, key=lambda item: (-item.rows, -(item.latest or date.min).toordinal(), item.value))


def choices(
	seen: Iterable[Seen],
	current: Sequence[str],
	key: Callable[[str], str],
	*,
	plain: bool,
	limit: int = MAX_CHOICES,
) -> tuple[list[dict[str, object]], bool]:
	"""What the browser is offered: at most `limit` values seen, in their order (`ordered`), then each value of the
	condition that they lack, with what the documents show of it if anything, which is chosen as every value of the
	condition is; and whether values were left out.
	Each value is shown in full only when its fact is plain."""
	every = ordered(seen)
	listed = every[:limit]
	wanted = {_same(value) for value in current}
	offered = {_same(item.value) for item in listed}
	beyond = {_same(item.value): item for item in every[limit:]}
	missing = [
		beyond.get(_same(value)) or Seen(value.strip(), 0) for value in current if _same(value) not in offered
	]
	found = []
	for item in [*listed, *missing]:
		found.append(
			{
				"key": key(item.value),
				"shown": item.value if plain else masked(item.value),
				"rows": item.rows,
				"latest": item.latest.isoformat() if item.latest is not None else "",
				"name": item.name or "",
				"kinds": list(item.kinds),
				"seen": item.rows > 0,
				"chosen": _same(item.value) in wanted,
			}
		)
	return found, len(every) > limit


def chosen(keys: object, offered: Iterable[str], key: Callable[[str], str]) -> list[str]:
	"""The values offered whose key is among the keys, each once and in the order offered; a key of nothing offered
	names nothing."""
	wanted = {item for item in keys if isinstance(item, str)} if isinstance(keys, list | tuple) else set()
	return [value for value in dict.fromkeys(offered) if key(value) in wanted]
