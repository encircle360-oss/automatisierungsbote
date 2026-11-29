"""The model adapter: the one module that touches Frappe's Flow module and the library Frappe calls models with.

- `available()` says whether the site has the Flow module and that library;
- `identity(name)` is how a call of a Flow Model is recorded: its title and the model id it calls;
- `ask(model, user, question)` resolves the Flow Model of the company, asks it the question once and returns the raw
  answer. It never raises: every failure is a raw answer without text and with a reason code.

The model is called in-process, as Frappe's own test of a Flow Model's connection does, so it needs neither Flow's
daemon nor a web worker: it runs inside the background job of the engine. The request takes the messages of the
question, at most `MAX_TOKENS` tokens, a timeout of `TIMEOUT_SECONDS` and no retry, the temperature 0 where the model
takes a temperature and the operator set none in the model's extra params, and a structured output where the model
takes one (a JSON schema where it takes a schema, otherwise a JSON object); the answer is read strictly by the core
either way.

What this module relies on of Frappe, which `tests/test_flow_adapter.py` checks against the Frappe the CI installs:
the DocType Flow Model with its fields title, enabled, embedding, model_id and roles; `model_config(model,
check_permission=...)` and `litellm_route(model_id, api_base)` of `frappe.flow.lib.model`; and of the library
`completion`, `Timeout`, `get_supported_openai_params` and `supports_response_schema`.

The log gets one line per call with the template and its version, the model, the duration and the class of a
failure; never the prompt, the facts or the answer, which the decision holds."""

import importlib.util
import time
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass

import frappe

from automatisierungsbote.core.evaluation import log_line
from automatisierungsbote.core.questions import Question, RawAnswer
from automatisierungsbote.records.settings import model_identity, model_open_to

FLOW_MODEL = "Flow Model"
FLOW_LIBRARY = "frappe.flow.lib.model"
MODEL_LIBRARY = "litellm"
TIMEOUT_SECONDS = 30
MAX_TOKENS = 512
FIXED = frozenset(
	{
		"model",
		"messages",
		"max_tokens",
		"max_completion_tokens",
		"timeout",
		"num_retries",
		"max_retries",
		"api_key",
		"api_base",
		"base_url",
		"response_format",
		"drop_params",
		"stream",
		"n",
		"tools",
		"tool_choice",
		"functions",
		"mock_response",
	}
)
"""The keys of a request that the extra params of a Flow Model cannot set: they bound the call or decide what it
answers."""


class _Unavailable(Exception):
	"""The model cannot be asked: the reason code and the identity of the model as far as it is known."""

	def __init__(self, code: str, identity: str = "") -> None:
		super().__init__(code)
		self.code = code
		self.identity = identity


class ModelTimeout(Exception):
	"""The model did not answer within the timeout."""


@dataclass(frozen=True)
class _Resolved:
	identity: str
	route: str
	api_key: str | None
	api_base: str | None
	params: Mapping[str, object]


def _logger():
	return frappe.logger("automatisierungsbote")


def _log(event: str, **fields: object) -> None:
	with suppress(Exception):
		_logger().info(log_line(event, **fields))


def available() -> bool:
	"""Whether the site has Flow's DocType Flow Model, its module of model credentials and the library it calls models
	with; nothing is imported to tell."""
	try:
		found = all(importlib.util.find_spec(name) is not None for name in (FLOW_LIBRARY, MODEL_LIBRARY))
	except ImportError, ValueError:
		return False
	return found and bool(frappe.db.exists("DocType", FLOW_MODEL))


def identity(name: str | None) -> str:
	"""How a call of a Flow Model is recorded: `<title> (<model id>)`, the title alone when the site has no such
	model, and empty without a name."""
	if not name:
		return ""
	model_id = frappe.db.get_value(FLOW_MODEL, name, "model_id") if available() else None
	return model_identity(name, model_id)


def _resolve(name: str | None, user: str) -> _Resolved:
	if not available():
		raise _Unavailable("flow_missing")
	if not name:
		raise _Unavailable("model_not_configured")
	row = frappe.db.get_value(FLOW_MODEL, name, ["name", "enabled", "embedding", "model_id"], as_dict=True)
	if not row:
		raise _Unavailable("model_not_configured")
	known = model_identity(row.name, row.model_id)
	if not row.enabled:
		raise _Unavailable("model_disabled", known)
	if row.embedding or not row.model_id:
		raise _Unavailable("model_not_configured", known)
	roles = frappe.get_all("Has Role", filters={"parenttype": FLOW_MODEL, "parent": row.name}, pluck="role")
	if not model_open_to(roles, frappe.get_roles(user)):
		raise _Unavailable("model_not_permitted", known)
	from frappe.flow.lib.model import litellm_route, model_config

	try:
		config = model_config(row.name, check_permission=False)
		route, api_base = litellm_route(config["model"], config.get("api_base"))
	except Exception:
		raise _Unavailable("model_not_configured", known) from None
	return _Resolved(known, route, config.get("api_key"), api_base, dict(config.get("model_params") or {}))


def _supported(route: str) -> list[str]:
	"""The parameters the library says the model takes; none when it cannot tell."""
	import litellm

	try:
		return list(litellm.get_supported_openai_params(model=route) or [])
	except Exception:
		return []


def _schema_supported(route: str) -> bool:
	import litellm

	try:
		return bool(litellm.supports_response_schema(model=route))
	except Exception:
		return False


def request(resolved: _Resolved, question: Question) -> dict[str, object]:
	"""The keyword arguments of the call: the extra params of the Flow Model, then what bounds the call."""
	kwargs: dict[str, object] = {key: value for key, value in resolved.params.items() if key not in FIXED}
	kwargs |= {
		"model": resolved.route,
		"messages": question.messages(),
		"max_tokens": MAX_TOKENS,
		"timeout": TIMEOUT_SECONDS,
		"num_retries": 0,
		"drop_params": True,
	}
	if resolved.api_key:
		kwargs["api_key"] = resolved.api_key
	if resolved.api_base:
		kwargs["api_base"] = resolved.api_base
	supported = _supported(resolved.route)
	if "temperature" in supported and "temperature" not in resolved.params:
		kwargs["temperature"] = 0
	if "response_format" in supported:
		kwargs["response_format"] = (
			{
				"type": "json_schema",
				"json_schema": {"name": "answer", "schema": question.json_schema(), "strict": True},
			}
			if _schema_supported(resolved.route)
			else {"type": "json_object"}
		)
	return kwargs


def completion(kwargs: Mapping[str, object]) -> str:
	"""The text the model answers: the one place that calls the library. Tests put a stub transport in its place."""
	import litellm

	try:
		response = litellm.completion(**kwargs)
	except litellm.Timeout:
		raise ModelTimeout from None
	text = response.choices[0].message.content
	if not isinstance(text, str):
		raise TypeError("the model answered without text")
	return text


def _message_count() -> int:
	return len(getattr(frappe.local, "message_log", None) or [])


def ask(model: str | None, user: str, question: Question) -> RawAnswer:
	"""Asks the Flow Model `model` the question once, as `user` may; never raises."""
	started = time.monotonic()
	known = model or "none"
	failure, text, error = "", "", None
	count = _message_count()
	try:
		resolved = _resolve(model, user)
		known = resolved.identity
		text = completion(request(resolved, question))
	except _Unavailable as refused:
		failure, known = refused.code, refused.identity or known
	except ModelTimeout:
		failure = "model_timeout"
	except Exception as raised:
		failure, error = "model_provider_error", type(raised).__name__
	finally:
		log = getattr(frappe.local, "message_log", None)
		if log is not None:
			del log[count:]
	duration = int((time.monotonic() - started) * 1000)
	_log(
		"model_asked",
		model_step=f"{question.template}@{question.template_version}",
		model=known,
		duration_ms=duration,
		reason=failure or None,
		error=error,
	)
	return RawAnswer("" if failure else text, known, duration, failure)
