"""The closed set of types a fact can have, apart from the registry, so that the questions of a model step can type
the fields of an answer with them."""

from enum import StrEnum


class FactType(StrEnum):
	"""The closed set of types a fact can have; the type decides which operators a condition may use on it.

	- text: a string, compared without regard to case, with runs of whitespace taken as one space;
	- code: a string such as an IBAN, a reference or a code of the bank, compared without regard to case and
	  without any whitespace;
	- number: a `Decimal` (an `int` is taken as a Decimal; a float never);
	- date: a `datetime.date` that is not a datetime;
	- boolean: `True` or `False`."""

	TEXT = "text"
	CODE = "code"
	NUMBER = "number"
	DATE = "date"
	BOOLEAN = "boolean"
