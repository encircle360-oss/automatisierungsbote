# Architecture

[Deutsch](../de/architecture.md)

This page describes how the app is divided. It describes the parts that exist; everything else is a direction, not a promise.

## Core and packs

The app has two layers:

- **The core** (`automatisierungsbote/core/`) is free of any domain and imports no Frappe, so its tests run without a bench. It is meant to hold everything that does not depend on what is automated: rules and their conditions, checks, decisions, the review queue, the modes of a rule, undo and the audit trail.
- **The packs** (`automatisierungsbote/packs/`) bring a domain. A pack declares what the core works with: triggers, which say which documents start an evaluation; fact providers, which say what is known about a case; actions, which do something in ERPNext; checks, which must pass before an action may run without a person; and prompt templates for model steps. The first pack is accounting (`automatisierungsbote/packs/accounting/`).

The core knows no pack. A test holds both layers to their imports: the core imports neither Frappe nor a pack, and no pack imports Frappe at its top level.

## The registry

The registry (`automatisierungsbote/core/registry.py`) holds what the packs declare.

- A pack is a module with a function `register(registry)`. `automatisierungsbote/packs/__init__.py` lists the packs of the app, and `registry.build(packs)` lets each of them register.
- A pack declares an entry with `registry.declare(declaration, pack=...)`. There are five declarations:
  - `Trigger(name, document_type, event, applies)`: a document type, such as `Bank Transaction`, an event, such as `on_submit`, and `applies(document)`, a cheap filter that reads only the document.
  - `FactProvider(name, triggers, facts, provide)`: the triggers whose documents it reads, the facts it may return, and `provide(document)`, which returns the facts by key. Each fact is a `Fact(key, type, label)` with a type of the closed set text, code, number, date and boolean, and an English label that the user interface translates. A fact key is unique across all fact providers.
  - `Action(name, build, execute, undo)`: `build(facts, parameters)` returns the preview of what would be done, `execute(preview)` does it and returns a reference to what it created, `undo(reference, reason)` takes it back.
  - `Check(name, evaluate, actions)`: `evaluate(facts, preview)` returns a check result that says passed or failed with a reason; `actions` names the actions it applies to, and an empty list means every action.
  - `PromptTemplate(name, version, facts, render)`: the id and version of a prompt, the facts it may send, and `render(facts)`.
- An entry has a kind (trigger, fact provider, action, check or prompt template), a name, the name of its pack, a callable target and its declaration. `registry.register(kind, name, target, pack=...)` adds an entry without a declaration.
- A name is plain: lower case words joined by `_`, in groups joined by `.`, such as `bank.fees`. Within a kind, a name is unique; registering it a second time is an error, whichever pack tries it.
- The listing is sorted by kind and then by name, so it does not depend on the order in which the packs register.
- The registry finds declarations by name and answers what the engine and the release of a rule need: the triggers of a document type and event, the facts and their types for a trigger, and the checks that apply to an action. `build` refuses declarations that name what no pack declares: an unknown trigger of a fact provider, an unknown action of a check, an unknown fact of a prompt template.

The accounting pack registers a trigger on submitted Bank Transactions, their facts, five actions and their checks. Its decisions on bank data are pure functions over plain records, without Frappe; its adapter to the site (`packs/accounting/site.py`) imports Frappe only inside its functions. Both are described in [Accounting pack](accounting.md).

## Rules, outcomes and decisions

The core describes a rule and its evaluation as values, without storing anything; [Rule model](rules.md) describes them in detail.

- **Conditions** (`core/conditions.py`, `core/pattern.py`): groups of rows, compiled against the fact types of a trigger and evaluated in three values: true, false and unknown.
- **Rule versions** (`core/rules.py`): a rule with a stable key and a version, its canonical content and the SHA-256 of that content, and the check of a rule against the registry before it is released.
- **States and modes** (`core/lifecycle.py`): the states draft, released, suspended and retired, the modes off, shadow, proposal and automatic, and the changes between them with the roles that may make them.
- **Outcome** (`core/outcome.py`): the class of a case (certain, proposal, candidate or none), its effective mode and whether anything is executed.
- **Decision record** (`core/decision.py`): the immutable value of one evaluation, with its canonical form, its duplicate key and the fields that may be logged.
- **Hit-rate gate** (`core/gate.py`): whether a rule may go from shadow to automatic.
- **Canonical form** (`core/canonical.py`): the JSON text and SHA-256 of a value, independent of the order of its keys, with exact decimals.

## Frappe side

The parts that need Frappe are outside the core: `hooks.py`, the module with its workspace and sidebar, the entry on the rail (`dock/`), the block "About Automatisierungsbote" (`about.py` without Frappe, `about_block.py` for the desk, `fixtures/`), the translations (`translations/de.csv`) and the clean-up when the app is removed (`install.py`). The accounting pack brings the DocTypes of its settings per company, Bank Posting Settings, and of their stop list. Nothing on the Frappe side uses the rule model yet: there is no DocType for rules or decisions and no engine that evaluates documents.
