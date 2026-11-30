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
- A pack declares an entry with `registry.declare(declaration, pack=...)`. There are six declarations:
  - `Trigger(name, document_type, event, applies, company_field, date_field, pending, pending_fields)`: a document type, such as `Bank Transaction`, an event, such as `on_submit`, `applies(document)`, a cheap filter that reads only the document, and the fields of the company and the date of the document, by default `company` and `posting_date`. `describe(facts)`, when given, returns how a person reads a document of the trigger from the facts its decision stored (see below). `identity`, when given, is an `Identity` that names the facts that identify a case, for a rule made from a decision ([Rule model](rules.md#a-rule-from-a-decision)). `pending(values)`, when given with the fields it reads (`pending_fields`), says whether a document still waits for a person; a proposal about a document that no longer waits is not open ([Operation](operation.md#decisions)).
  - `FactProvider(name, triggers, facts, provide)`: the triggers whose documents it reads, the facts it may return, and `provide(document)`, which returns the facts by key. Each fact is a `Fact(key, type, label, choices, document_type)` with a type of the closed set text, code, number, date and boolean, and an English label that the user interface translates. A text or code fact may list its values with an English label each (`choices`), such as the direction `deposit` or `withdrawal`, or name the document type whose names its values are (`document_type`), such as `Bank Account`; the form of a rule then offers the values as a choice or a link ([Data model](data-model.md#conditions)). A fact key is unique across all fact providers.
  - `Action(name, build, execute, undo, compared, parameters, describe, summary, title, fallback)`: `build(facts, parameters)` returns the preview of what would be done, `execute(preview)` does it and returns a reference to what it created, `undo(reference, reason)` takes it back; `compared=False` keeps the shadow decisions of an action that never does anything from being compared ([Engine](engine.md#shadow-comparisons)). `parameters` declares the parameters the action takes, each a `Parameter(key, type, label, help, placeholders, document_type, filters, placeholder_help)` with the type `check`, `number`, `lines`, `text`, `link` or `links`, an English label and help text that the user interface translates, for a text its placeholders with an English sentence of what each stands for, and for a link or links the document type and the filters (`LinkFilter(field, operator, value, requirement)`) of the documents it names; the form of a rule edits them ([Rule model](rules.md#parameters)). The key `rule` is the engine's and is never declared. An action without declared parameters still takes any; the form then shows them as JSON. `describe(preview)`, when given, returns how a person reads the preview, and `summary`, when given, is an English sentence of what the action produces in general terms, which the rule sheet and the field Action of a rule show. `title`, when given, is the English name a person picks the action by. `fallback=True` makes it a fallback, whose rules yield to every other rule and are at best proposals ([Rule model](rules.md#outcomes)).
  - `Check(name, evaluate, actions, title, explain)`: `evaluate(facts, preview)` returns a check result that says passed or failed with a reason; `actions` names the actions it applies to, and an empty list means every action. `title` is its plain English title, and `explain(code, detail)`, when given, returns the sentence of the reason of a result. `confirmation_only` marks a check that bars only automation, which never refuses a person, and `remedy`, only on such a check, what a person may do with the confirmation (`Remedy(offer, apply)`).
  - `PromptTemplate(name, version, facts, render, answer, required, redact, title, max_tokens, timeout_seconds)`: the id and version of a prompt, the facts it may send, `render(facts)`, the only answers it accepts (a choice, a classification or an extraction), the facts without which it is not asked, a redaction of what it sends, the English name a person picks it by, and the limits of its call: the output tokens (512 unless declared, at most 32768) and the seconds (30 unless declared, at most 120) ([Model steps](model-steps.md#limits-of-a-call)).
  - `Comparer(name, trigger, compare, explain)`: for the shadow decisions of a trigger, `compare(document, preview)` says whether what was done since agrees with the preview; at most one per trigger ([Engine](engine.md#what-a-pack-declares)). `explain(code)`, when given, returns the sentence of the reason of a comparison; `describe(doctype, name)` the `VoucherView` of the voucher a person posted, which the form shows next to the proposal; and `suggest(document)` the action whose form that voucher has.
- An entry has a kind (trigger, fact provider, action, check, prompt template or comparer), a name, the name of its pack, a callable target and its declaration. `registry.register(kind, name, target, pack=...)` adds an entry without a declaration.
- A name is plain: lower case words joined by `_`, in groups joined by `.`, such as `bank.fees`. Within a kind, a name is unique; registering it a second time is an error, whichever pack tries it.
- The listing is sorted by kind and then by name, so it does not depend on the order in which the packs register.
- How a decision reads is built from values of `automatisierungsbote/core/display.py`: a `Sentence` is an English source text with placeholders by name and typed values (an amount as `Decimal` or `Money`, a date, a word to translate as `Term`, a document as `Link`, and a document as a stored value names it as `Reference`, which the site looks up as the decision is shown, such as a party by its number with its name), and a pack describes its document as a `DocumentView` (headline, table, what is not known, the summary for the list) and its proposal as a `ProposalView` (headline, the voucher as a `VoucherView` with its lines in debit and credit, the reasons in sentences, the checks that could judge nothing because nothing was proposed). A pack never formats or translates; `automatisierungsbote/records/presentation.py` renders the views with the formats of the site and gives every reason code of the core a sentence. Every description is optional: without it, or when it fails, a decision is shown from the declared facts and the preview, and a reason by its code.
- The registry finds declarations by name and answers what the engine and the release of a rule need: the triggers of a document type and event, the facts and their types for a trigger, and the checks that apply to an action. `build` refuses declarations that name what no pack declares: an unknown trigger of a fact provider, an unknown action of a check, an unknown fact of a prompt template, an unknown trigger of a comparer, and a second comparer of a trigger.

The accounting pack registers a trigger on submitted Bank Transactions, their facts, six actions and their checks. Its decisions on bank data are pure functions over plain records, without Frappe; its adapter to the site (`packs/accounting/site.py`) imports Frappe only inside its functions. Both are described in [Accounting pack](accounting.md).

### The actions of the accounting pack

Each action of the accounting pack lives in a module of its own below `packs/accounting/actions/` (`transfer_leg.py`, `party_payment.py`, `invoice_payment.py`, `fee.py`, `interest.py`, `liability_payment.py`) and declares everything that belongs to it as one `PackAction` (`actions/parts.py`): its name, its pure build, the parameters it reads from its rule, its title and summary, what its Journal Entry is as a bookkeeper writes it, the checks it brings besides those of every action (`ActionCheck`, such as `bank.counterparty_of_party` and `bank.counterparty_not_other_party` of the payment of an invoice or `bank.party_active` of the payment to the party, whose class is named with every other check in `checks.CLASSES`), its starter rules (`StarterEntry`) and whether a voucher a person posted suggests it for a rule made from that decision. `actions/__init__.py` lists the modules; their order is the order of the starter rules and of the suggestions.

The shared modules hold only what is shared and read the declarations from that list: `plans.py` the context of a row, the guards and the parts every preview is built from; `checks.py` the checks of every action; `views.py` the reasons, the row and the vouchers as a person reads them; `starter.py` the loading of the starter rules; `suggestions.py` the identity of a row and the choice of the suggested action; and `register` in `packs/accounting/__init__.py` the registration loop. An action module imports `actions/parts.py`, `plans.py` and the pure modules of the decisions, never a shared module that reads the list. The adapter to the site (`site.py`) gathers the context of a row for each action and stays where it is.

To add an action:

1. Write its pure decision and its tests, as for every entry of a pack.
2. Add its module below `packs/accounting/actions/` with its name, its build on `plans.build_preview`, and its `ACTION = PackAction(...)` with what it brings.
3. List the module in `MODULES` of `actions/__init__.py` (and import it there).
4. Give its new texts their German rows in `translations/de.csv`, and gather what the site needs for its context in `site.load_context`.

The test `test_accounting_registry.py` pins what the pack puts into the registry; a new action changes its file `accounting_registry.json` in the same pull request.

## Rules, outcomes and decisions

The core describes a rule and its evaluation as values, without storing anything; [Rule model](rules.md) describes them in detail.

- **Conditions** (`core/conditions.py`, `core/pattern.py`): groups of rows, compiled against the fact types of a trigger and evaluated in three values: true, false and unknown.
- **Rule versions** (`core/rules.py`): a rule with a stable key and a version, its canonical content and the SHA-256 of that content, and the check of a rule against the registry before it is released.
- **States and modes** (`core/lifecycle.py`): the states draft, released, suspended and retired, the modes off, shadow, proposal and automatic, and the changes between them with the roles that may make them.
- **Outcome** (`core/outcome.py`): the class of a case (certain, proposal, candidate or none), its effective mode and whether anything is executed.
- **Decision record** (`core/decision.py`): the immutable value of one evaluation, with its canonical form, its duplicate key and the fields that may be logged.
- **Hit-rate gate** (`core/gate.py`): whether a rule may go from shadow to automatic.
- **Canonical form** (`core/canonical.py`): the JSON text and SHA-256 of a value, independent of the order of its keys, with exact decimals, and the JSON a person would write for a value, as the editors of the desk store it.
- **Questions** (`core/questions.py`): the bounded question of a model step, its canonical form and the strict reading of its answer ([Model steps](model-steps.md)).
- **Evaluation** (`core/evaluation.py`): the evaluation of one case from the facts of its providers to the decision, the decision withheld from execution, the comparison of a shadow decision, and the line of the engine's log ([Engine](engine.md)).

## Frappe side

The parts that need Frappe are outside the core: `hooks.py`, the module with its workspace and sidebar, the entry on the rail (`dock/`), the block "About Automatisierungsbote" (`about.py` without Frappe, `about_block.py` for the desk, `fixtures/`), the translations (`translations/de.csv`), and the roles and the clean-up when the app is removed (`install.py`).

The DocTypes of the core are in `automatisierungsbote/automatisierungsbote/doctype/`; [Data model](data-model.md) describes them. Their controllers leave every rule of behaviour to the core:

- **`records/`** holds, without Frappe, how the DocTypes store the values of the core and read them back: the condition table as conditions, the fields of a rule document as a rule version, the parameters of a rule as the controls of its form, a decision as the fields of the decision log, the acting user of a company; and the figures of the reports and the content of the rule sheet ([Reports](reports.md)). Its tests run without a bench and cover it completely.
- **`rules.py`** checks a rule when it is saved and when it is released, and holds the actions of a rule: the changes of state and mode through the transition tables of the core, the new version of a key, and the hit-rate gate.
- **`decisions.py`** is the one place that writes the decision log, with its queries for the review queue and the gate, the check of a decision against its canonical form, the shadow comparison for the engine and the packs, and the actions of a person on a decision: confirm, change, reject and undo, which call the action a pack registered; and the decision a person took by hand, which records a voucher posted outside the rules ([Data model](data-model.md#decisions-by-hand)).
- **`engine.py`** is the engine: the wildcard hook on the submit, the evaluation job, the sweep with the shadow comparisons, and the methods to evaluate a document again (reviewer and manager), to sweep a company now and to read the health (manager) ([Engine](engine.md)).
- **`flow_adapter.py`** is the one module that touches Frappe's Flow module and the library Frappe calls models with: it resolves the Flow Model of a company and asks it the question of a model step ([Model steps](model-steps.md#configuration)).
- **`reports.py`** reads the site for the reports and the rule sheet and returns what `records/` computes from it; it writes nothing.
- **`guard.py`** is the guard of what only the app writes: decisions, and the state and mode of a rule.
- **`transactions.py`** rolls back to a savepoint of the app also when the database has already ended the transaction, as on a deadlock ([Engine](engine.md#transactions-and-savepoints)).
- **`access.py`** is the one place that checks who may handle decisions (the reviewer and the manager) and who may manage rules and settings (the manager), with the roles named in `core/lifecycle.py`; a refusal names the role needed.
- **`site_registry.py`** builds the registry of the site from the packs once; the tests replace it with a pack of their own.
- **`messages.py`** holds the messages of the server as English source texts.
- **`integrations/`** holds what the app provides to other apps through a hook that names it, and nothing else of the app imports it, which a test holds: `integrations/bankbote.py` is the provider of interface 1 for the reconciliation workbench of Bankbote, and `integrations/contract.py`, without Frappe, its values ([Interface for the Bankbote reconciliation workbench](bankbote-interface.md)). An integration imports nothing of the other app.

The accounting pack brings the DocTypes of its settings per company, Bank Posting Settings, and of their stop list, and the field `automation_decision` on Journal Entry and Payment Entry, which `install.py` makes and removes, as it makes and removes the indexes on the IBAN and the account number of Bank Account that the party of a counterparty is looked up by; a hook on the decision log links a voucher to the decision it was posted for.

The engine reacts to the submit of any document through one wildcard hook, evaluates in a background job and sweeps every 15 minutes; [Engine](engine.md) describes it.
