"""What bounds the evaluation job, without Frappe: the queue and the timeout it is enqueued with, and how often a
job that never came back is tried again.

A queue stops a job after its timeout, also in the middle of the call of a model step. The timeout therefore follows
the longest call a template declares, plus a margin for the rest of the evaluation, and a job with a long call goes to
the long queue so that it does not hold up the short ones."""

SHORT_QUEUE = "default"
LONG_QUEUE = "long"
SHORT_TIMEOUT = 300
"""The seconds of the short queue; an evaluation that fits stays on it."""
MARGIN = 120
"""The seconds beyond the longest call that the rest of one evaluation may take."""
ATTEMPT_LIMIT = 3
"""How often the sweep takes up a document whose job started and never ended, before it leaves it for a day."""


def job_limits(longest_call: int) -> tuple[str, int]:
	"""The queue and the timeout in seconds of an evaluation job whose longest model call takes `longest_call`
	seconds."""
	timeout = max(SHORT_TIMEOUT, longest_call + MARGIN)
	return (SHORT_QUEUE if timeout == SHORT_TIMEOUT else LONG_QUEUE), timeout


def exhausted(attempts: int) -> bool:
	"""Whether a document's job has started and not ended `ATTEMPT_LIMIT` times, so that it is not scheduled again."""
	return attempts >= ATTEMPT_LIMIT
