# Engine

[Deutsch](../de/engine.md)

This page describes the engine: how a submitted document becomes an evaluation, a recorded decision and, where a rule is certain and automatic, an executed action; what a pack declares for it; and what happens when something fails. The engine is `automatisierungsbote/engine.py` on the Frappe side and `automatisierungsbote/core/evaluation.py` in the core.

## How a document is evaluated

### The hook

The app has one wildcard document event, `on_submit` of any document (`hooks.py`). The hook looks up the triggers that packs declare for the document type and that event and asks their filters. When one applies, it reads the company and the date of the document from the fields the trigger names, reads the settings of the company in a savepoint of its own, and, if the company evaluates documents and the document is dated on or after Evaluate From, schedules the evaluation for after the commit. Nothing else happens in the request: the hook writes nothing, changes nothing on the document and runs nothing before the submit.

The hook never raises into the request it runs in. A failing registry, a failing filter of a pack, a failing read of the settings, a company without settings and a queue that cannot be reached all leave the submit successful, also when a transport service inserts and submits a document in one REST request. The enqueue runs after the commit and is itself guarded, because an error there would otherwise reach the request that has already committed. A document type no trigger names costs no query.

### The job

The job `automatisierungsbote.engine.evaluate` runs in the default queue with the job id `automatisierungsbote:evaluate:<document type>:<name>:<generation>`, deduplicated while it waits. It:

1. Locks the row of the document, stops when the document is gone, and stops when a decision of this generation exists.
2. Asks the triggers again whether they apply (a cancelled document no longer does), reads the scope of the company again, and checks the acting user. Without a valid acting user it records nothing and logs one line.
3. Runs as the acting user from here on and restores the user it ran as at the end.
4. Collects the facts from every fact provider of the triggers, each in a savepoint of its own. A provider that raises, or answers with something that is no mapping or has no canonical form, fails as a whole: its facts are unknown, and the decision names it with the reason `fact_provider_failed`.
5. Evaluates every released rule of the company on those triggers that is not off, with its compiled conditions. A rule that no longer reads, compiles or fits the hash it was released with counts as one that could match, and the decision names it with `rule_invalid`; nothing is executed beside it.
6. For a rule with a model step, asks the model its question ([Model steps](model-steps.md#when-the-model-is-asked)). For exactly one matching rule, builds the preview of its action and runs the checks the registry lists for the action and those the rule adds, each in a savepoint of its own. A check that raises or answers with something else than its own result fails (`check_error`); a preview that cannot be built fails the check `engine.preview`.
7. Derives the verdict with the core and records the decision through the decision log.
8. Executes the action when, and only when, the verdict says so.

### Transactions and savepoints

The job is one transaction, committed by Frappe when the job returns. Every call into a pack runs in a savepoint of its own and is rolled back to it when it fails, with the messages it left. The decision and the execution share one savepoint: when the execution fails, the decision and everything the action did are rolled back together, the commit callbacks the action registered are dropped, and the decision is recorded again, the same in every field but that it is a proposal in the mode Proposal, not executed, with the reason `execution_failed` and the error as its detail. So a failed execution leaves a proposal with the error for a person, and nothing half booked. Nothing is tried again.

An error of the engine itself, outside the calls into packs, rolls the job back to its start, records nothing, logs one line and leaves an Error Log entry titled "Automatisierungsbote evaluation" with the ids of the document and the class of the error only. The job never raises, so that no retry of the queue repeats it and no traceback with the values of the case reaches the Error Log.

### Generations

A generation is the count of the evaluations of one document. The hook and the sweep ask for generation 1. A manager who has a document evaluated again asks for the generation after the highest one it has. A job for a generation that has a decision records nothing, so a plain retry or a second worker never records a second decision; the unique index of the decision log holds this even when two workers evaluate at the same moment.

Releasing a new rule version does not evaluate documents again; a person asks for it.

Only the latest generation is handled: a proposal that a later evaluation of its document supersedes is no longer confirmed or changed, and nothing more is executed, by the engine or by a person, while another decision about the document stands executed and not undone.

### Modes

- **Off:** the rule is ignored.
- **Shadow:** the decision is recorded with the class the rule would reach on its own, without the master switch and the checks that only decide whether a person confirms, nothing is executed, and it is not an open proposal.
- **Proposal:** the decision is recorded and waits in the queue of open proposals.
- **Automatic:** the action is executed only when the case is certain and the company's Allow Automatic Execution is on; otherwise the decision is a proposal.

A rule with a model step asks its model one bounded question through the model adapter before its preview is built: once per decision, only when its conditions match and the company allows model steps, and never beside a rule without a model step that matches, to which it yields. A case without a valid answer is at most a proposal. [Model steps](model-steps.md) describes it.

### The sweep

The sweep runs every 15 minutes (`*/15 * * * *` in `hooks.scheduler_events`). For every company that evaluates documents and has a valid acting user, and for every trigger on an event of the engine, it schedules the first evaluation of the documents that have no decision: of the company, dated on or after Evaluate From, submitted where the event is the submit, and without a failed evaluation in the last day, oldest first by their date, at most 100 per company and trigger each time. It reads up to five times as many and skips those the trigger's filter rejects. This catches documents whose hook was missed, documents made before the app was installed, and evaluations that failed outright, which wait a day before they are tried again.

The sweep then asks the comparers about shadow decisions (see below). It suspends no rule: suspending is a person's decision.

## What a pack declares

- **Trigger** `Trigger(name, document_type, event, applies, company_field="company", date_field="posting_date")`: the event is one of the events the engine is hooked to, today `on_submit`. `applies(document)` reads only the document. `company_field` and `date_field` name the fields that hold the company and the date of the document; the sweep queries them.
- **Fact provider** `provide(document)` returns the facts by key; it may read the database. What it does not declare is left out.
- **Action** `build(facts, parameters)` gets the parameters of the rule and, under `rule`, the key, version and company of the rule it runs for; the same holds for the values of a person's change. `execute(preview)` runs as the acting user and returns `{"doctype", "name"}` (more keys are allowed) of what it created. `undo(reference, reason)` takes it back. An action that never does anything, such as one that only shows a label on its proposal, declares `compared=False`: the sweep then never asks a comparer about its shadow decisions, so they never reach the hit-rate gate, which such an action cannot pass and does not need.
- **Check** `evaluate(facts, preview)` returns its own `CheckResult`. Before an automatic execution every check the registry lists for the action and every check the rule adds must pass.
- **Comparer** `Comparer(name, trigger, compare)`: at most one per trigger. `compare(document, preview)` gets the document of a shadow decision and the preview stored with it, only reads, and returns a `Comparison`: agreed or disagreed, each with a reason and the document it compared with as `(document type, name)`, or pending, with a reason and no document, while nothing has been done yet.

### Shadow comparisons

For each shadow decision on one rule with a preview that is not compared yet, oldest first and at most 100 each time, the sweep asks the comparer of the rule's trigger as the acting user. Pending is asked again next time; agreed or disagreed is stored once with the decision, with its reason and the document compared with, for the hit-rate gate. A comparer that fails is logged and asked again next time, as it only reads. The comparison is stored with `decisions.record_shadow_comparison`, which records a decision once. Afterwards the sweep asks again, at most 100 each time and the earliest compared first, about the compared decisions whose compared document has been cancelled or deleted since: an agreed or disagreed answer replaces the old result, and a pending one withdraws it (`decisions.withdraw_shadow_comparison`, logged as `comparison_withdrawn`), so that the gate no longer counts it and the decision is compared again once something has been done. The comparer of the accounting pack is described in [Accounting pack](accounting.md#shadow-comparison).

## Operation

- **Acting user:** an enabled system user with the role Automatisierungsbote and the roles the actions need; the accounting pack needs Accounts User. It is checked again for every job; without a valid one, nothing is recorded for the company, and the sweep skips it.
- **Start:** Evaluate From. Documents dated before it are never evaluated, by the hook or the sweep.
- **Evaluate again:** the button Evaluate Again on a decision, or `automatisierungsbote.engine.reevaluate(subject_type, subject)` (POST, manager only), schedules the next generation. It is refused while an executed decision about the document is not undone, and for a document no trigger applies to.
- **Sweep now:** `automatisierungsbote.engine.run_sweep(company)` (POST, manager only) schedules the missed documents of one company and compares its shadow decisions; it returns the counts.
- **Health:** `automatisierungsbote.engine.health(company=None)` (manager only) returns the documents in scope without a decision (counted before the triggers' own filters, up to 10,000 per company and trigger), the decisions of the last day that name `fact_provider_failed`, `rule_invalid` or `execution_failed`, and the Error Log entries of the engine of the last day.

### What the log contains

The engine logs to the logger `automatisierungsbote` one line per event: `automatisierungsbote event=<event>` followed by fields in a fixed order from a closed set: the subject as `<document type>:<name>`, the generation, the company, the trigger, the step, the name of the decision record, its duplicate key, outcome, mode, whether it is executed, the rules as `key@version`, the checks as `name=passed|failed`, the reason codes, the model step and its answer, the model and the duration of a call, the agreement of a comparison, a reason code, a count, and the class of an error. A field outside that set is refused. The log never holds facts, amounts, names, IBANs, previews, details of reasons or the messages of errors; those are in the decision. The events are `decided`, `decision_exists`, `subject_missing`, `not_a_case`, `out_of_scope`, `acting_user_invalid`, `step_failed`, `execution_failed`, `evaluation_failed`, `hook_failed`, `enqueue_failed`, `swept`, `sweep_failed`, `trigger_fields_missing`, `compared`, `comparison_withdrawn`, `comparison_failed`, `reevaluation_asked`, `generation_invalid` and, from the model adapter, `model_asked`.
