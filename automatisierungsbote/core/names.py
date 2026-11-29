"""Plain names: lower case words joined by "_", in groups joined by ".", such as `bank.fees`.

Names end up in logs, settings and stored decisions, so they stay plain and carry nothing personal."""

import re

NAME = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*(?:\.[a-z][a-z0-9]*(?:_[a-z0-9]+)*)*")


def is_name(value: object) -> bool:
	"""Whether a value is a plain name; anything that is not a string is not."""
	return isinstance(value, str) and NAME.fullmatch(value) is not None
