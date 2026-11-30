"""The canonical form of the values the core stores and hashes.

A value is canonical JSON when it is built from None, booleans, integers, strings, `Decimal`, dates, timezone-aware
datetimes, lists or tuples, and mappings with string keys. Mappings are written with sorted keys and without any
whitespace, so the same content gives the same text and the same SHA-256 whatever the order of the keys. A
`Decimal` is written as its exact value without trailing zeros (`1.50` and `1.5` are the same amount); a date, a
datetime and a `Decimal` are tagged so that they never collide with a string. A float is refused: money is exact."""

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, date, datetime
from decimal import Decimal
from types import MappingProxyType

# Tagged values are mappings with one of these keys; a mapping of the caller may therefore not use a key that
# starts with "$".
DECIMAL_TAG = "$decimal"
DATE_TAG = "$date"
DATETIME_TAG = "$datetime"
# Bounds that keep the text of a Decimal short; no amount, rate or count comes near them.
DECIMAL_EXPONENT_LIMIT = 64


class CanonicalError(ValueError):
	"""A value that has no canonical form."""


type Plain = bool | int | str | list[Plain] | dict[str, Plain] | None


def decimal_text(value: Decimal) -> str:
	"""The exact value of a finite Decimal in fixed notation without trailing zeros, such as `1.5` or `-200`."""
	if not value.is_finite():
		raise CanonicalError(f"the decimal {value} is not a finite number")
	if value.is_zero():
		return "0"
	exponent = int(value.as_tuple().exponent)
	if exponent < -DECIMAL_EXPONENT_LIMIT or value.adjusted() > DECIMAL_EXPONENT_LIMIT:
		raise CanonicalError("the decimal is outside the range the core stores")
	text = format(value, "f")
	if "." in text:
		text = text.rstrip("0").rstrip(".")
	return text


def plain(value: object) -> Plain:
	"""The value as plain JSON data with tags for Decimal, date and datetime; anything else is refused."""
	if value is None or isinstance(value, bool):
		return value
	if isinstance(value, str):
		try:
			value.encode("utf-8")
		except UnicodeEncodeError:
			raise CanonicalError("a string is not valid Unicode") from None
		return str(value)
	if isinstance(value, int):
		return int(value)
	if isinstance(value, float):
		raise CanonicalError("a float is not exact; use Decimal")
	if isinstance(value, Decimal):
		return {DECIMAL_TAG: decimal_text(value)}
	if isinstance(value, datetime):
		if value.utcoffset() is None:
			raise CanonicalError("a datetime without a timezone is ambiguous")
		return {DATETIME_TAG: value.astimezone(UTC).isoformat()}
	if isinstance(value, date):
		return {DATE_TAG: value.isoformat()}
	if isinstance(value, Mapping):
		result = {}
		for key, item in value.items():
			if not isinstance(key, str) or key.startswith("$"):
				raise CanonicalError(f"the key {key!r} is not a string or starts with '$'")
			result[str(key)] = plain(item)
		return result
	if isinstance(value, list | tuple):
		return [plain(item) for item in value]
	raise CanonicalError(f"a value of the type {type(value).__name__} has no canonical form")


def canonical_json(value: object) -> str:
	"""The canonical JSON text of a value: sorted keys, no whitespace, UTF-8 characters as they are."""
	return json.dumps(
		plain(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
	)


INDENT = "  "


def written_json(value: object) -> str:
	"""The JSON text a person would write for a value without dates: keys sorted, two spaces of indentation, one item
	per line, characters as they are, and a `Decimal` as a number with its exact value, a whole one with `.0`, so that
	it reads back as a `Decimal` (`records.values.parse_object`). Anything without a canonical form is refused."""
	plain(value)
	return _written(value, "")


def _written(value: object, indent: str) -> str:
	inner = indent + INDENT
	if isinstance(value, Decimal):
		text = decimal_text(value)
		return text if "." in text else f"{text}.0"
	if isinstance(value, Mapping):
		if not value:
			return "{}"
		items = (
			f"{inner}{json.dumps(key, ensure_ascii=False)}: {_written(value[key], inner)}"
			for key in sorted(value)
		)
		return "{\n" + ",\n".join(items) + f"\n{indent}}}"
	if isinstance(value, list | tuple):
		if not value:
			return "[]"
		return "[\n" + ",\n".join(f"{inner}{_written(item, inner)}" for item in value) + f"\n{indent}]"
	if isinstance(value, date):
		raise CanonicalError("a date has no form a person writes as JSON")
	return json.dumps(value, ensure_ascii=False)


def digest(value: object) -> str:
	"""The SHA-256 of the canonical JSON of a value, as 64 lower case hexadecimal digits."""
	return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def freeze(value: object) -> object:
	"""A read-only copy of a canonical value: mappings become read-only mappings, lists become tuples.

	The value is checked first, so a frozen value always has a canonical form."""
	plain(value)
	return _freeze(value)


def _freeze(value: object) -> object:
	if isinstance(value, Mapping):
		return MappingProxyType({key: _freeze(item) for key, item in value.items()})
	if isinstance(value, list | tuple):
		return tuple(_freeze(item) for item in value)
	return value
