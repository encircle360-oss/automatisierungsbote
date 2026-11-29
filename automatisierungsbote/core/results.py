"""Reasons and check results: the small values in which the core explains what it decided.

A reason has a code and a detail. The code is a plain name and may be logged; the detail is text for the person who
reviews a case, may name what the case is about, and is stored with the decision but never logged."""

from dataclasses import dataclass, field

from automatisierungsbote.core.names import is_name


class InvalidResult(ValueError):
	"""A reason or check result that is not well formed."""


@dataclass(frozen=True)
class Reason:
	"""Why something was decided: a plain code for logs and statistics, and a detail for the reviewer."""

	code: str
	detail: str = field(default="", repr=False)

	def __post_init__(self) -> None:
		if not is_name(self.code):
			raise InvalidResult(f"the reason code {self.code!r} is not a valid name")
		if not isinstance(self.detail, str):
			raise InvalidResult(f"the detail of the reason {self.code!r} is not a string")


@dataclass(frozen=True)
class CheckResult:
	"""The result of one check: its name, whether it passed, and the reason it gives either way."""

	check: str
	passed: bool
	reason: Reason

	def __post_init__(self) -> None:
		if not is_name(self.check):
			raise InvalidResult(f"the check name {self.check!r} is not a valid name")
		if not isinstance(self.passed, bool):
			raise InvalidResult(f"the check {self.check!r} did not say passed or failed")
		if not isinstance(self.reason, Reason):
			raise InvalidResult(f"the check {self.check!r} gave no reason")
