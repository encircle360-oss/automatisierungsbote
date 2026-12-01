"""What bounds the evaluation job, without Frappe: the queue and the timeout it is enqueued with, and how often a
job that never came back is tried again.

A queue stops a job after its timeout, also in the middle of the call of a model step. The timeout therefore follows
the model calls of an evaluation, which follow one another: the longest call a template declares, once for each of its
readings and each of the models a company may name, plus a margin for the rest of the evaluation. A job with long calls
goes to the long queue so that it does not hold up the short ones."""

SHORT_QUEUE = "default"
LONG_QUEUE = "long"
SHORT_TIMEOUT = 300
"""The seconds of the short queue; an evaluation that fits stays on it."""
MODELS = 2
"""The most models one evaluation asks: the model of the company and its second model."""
MARGIN = 120
"""The seconds beyond the longest call that the rest of one evaluation may take."""
ATTEMPT_LIMIT = 3
"""How often the sweep takes up a document whose job started and never ended, before it leaves it for a day."""


def model_seconds(call_seconds: int, readings: int, models: int = MODELS) -> int:
	"""The seconds the model calls of one evaluation may take in all: a call of `call_seconds` for each reading and
	each model, one after the other."""
	return call_seconds * readings * models


def question_seconds(
	call_seconds: int, readings: int, follow: tuple[int, int] | None = None, models: int = MODELS
) -> int:
	"""The seconds the model calls of one question may take: a call of `call_seconds` for each of its `readings` and each
	model, and, for a question that is followed by another, `follow` as (call seconds, readings) of that one."""
	own = model_seconds(call_seconds, readings, models)
	return own if follow is None else own + model_seconds(*follow, models)


def job_limits(model_seconds: int) -> tuple[str, int]:
	"""The queue and the timeout in seconds of an evaluation job whose model calls may take `model_seconds` in all."""
	timeout = max(SHORT_TIMEOUT, model_seconds + MARGIN)
	return (SHORT_QUEUE if timeout == SHORT_TIMEOUT else LONG_QUEUE), timeout


def exhausted(attempts: int) -> bool:
	"""Whether a document's job has started and not ended `ATTEMPT_LIMIT` times, so that it is not scheduled again."""
	return attempts >= ATTEMPT_LIMIT
