"""Plain names: lower case words joined by "_", in groups joined by ".", such as `bank.fees`.

Names end up in logs, settings and stored decisions, so they stay plain and carry nothing personal."""

import re
import unicodedata

NAME = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*(?:\.[a-z][a-z0-9]*(?:_[a-z0-9]+)*)*")
_NOT_PLAIN = re.compile(r"[^a-z0-9]+")
_SPELLED = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
SLUG_LENGTH = 40
"""The most characters of a readable part of a key."""


def is_name(value: object) -> bool:
	"""Whether a value is a plain name; anything that is not a string is not."""
	return isinstance(value, str) and NAME.fullmatch(value) is not None


def key_suffix(abbreviation: object) -> str | None:
	"""The abbreviation of a company as the last part of a plain rule key, or None when nothing of it is left."""
	if not isinstance(abbreviation, str):
		return None
	text = _NOT_PLAIN.sub("_", abbreviation.lower()).strip("_")
	if not text:
		return None
	text = text if text[0].isalpha() else f"c{text}"
	return text if is_name(text) else None


def slug(value: object) -> str | None:
	"""A text as a readable part of a plain key, such as `mueller_soehne` for "Müller & Söhne": umlauts spelled out,
	other marks dropped, at most `SLUG_LENGTH` characters cut at a word; None when nothing of it is left."""
	if not isinstance(value, str):
		return None
	spelled = unicodedata.normalize("NFKD", value.lower().translate(_SPELLED))
	ascii_text = spelled.encode("ascii", "ignore").decode("ascii")
	text = _NOT_PLAIN.sub("_", ascii_text).strip("_")
	if not text:
		return None
	text = text if text[0].isalpha() else f"n{text}"
	if len(text) > SLUG_LENGTH:
		cut = text[:SLUG_LENGTH]
		text = cut.rsplit("_", 1)[0] if "_" in cut else cut
	return text
