# Data model

[Deutsch](../de/data-model.md)

This page describes the DocTypes of the core: what each is for, who may do what with it, how a rule version is released and amended, and what the decision log records. The rule model behind them is described in [Rule model](rules.md).

## The DocTypes

| DocType | German | Kind | What it is for |
|---|---|---|---|
| Automation Rule | Regel | submittable, changes tracked | One version of one rule. |
| Automation Rule Condition | Bedingung | child table of Automation Rule | One row of the conditions of a rule. |
| Automation Decision | Entscheidung | written only by the app, changes tracked | The log of one evaluation of one document. |
| Automation Decision Check | Prüfung | child table of Automation Decision | The result of one check of a decision. |
| Automation Company Settings | Automatisierungs-Einstellungen | one per company, changes tracked | Whether and how the documents of a company are evaluated, and under whose name the app acts. |

The DocTypes belong to the module Automatisierungsbote and are linked in its sidebar and workspace. The app adds no field to a DocType of Frappe or ERPNext.

## Automation Rule

A rule document is one version of one rule, named by its key and version, such as `bank.fees-v2`.

| Field | Meaning |
|---|---|
| Rule Key | the stable key, a plain name such as `bank.fees`; set once and kept by every version |
| Version | the version, from 1 up; set by the app |
| Title, Company | what the rule is called and the company it belongs to; the company is set once |
| Rule State | Draft, Released, Suspended or Retired; changed only by the actions of the rule |
| Rule Mode | Off, Shadow, Proposal or Automatic; chosen when the rule is made, then changed only by the action Change Mode |
| Content Hash | the SHA-256 of the canonical content |
| Trigger | the trigger a pack declares |
| Conditions | the rows of Automation Rule Condition |
| Action, Parameters | the action a pack declares and its parameters as a JSON object; numbers are read exactly |
| Additional Checks | checks, one per line, that must pass in addition to those that apply to the action |
| Prompt Template, Template Version, Answer As | the model step, if the rule has one: the template, its version and the name its answer takes |

The content of a rule is its trigger, its conditions, its action with its parameters, its additional checks and its model step. The hash covers exactly the content; the title, the state and the mode are not part of it.

### Conditions

A row of the conditions has a group number, a fact of the trigger, a comparison, a value and a second value. The rows of a group must all hold; one of the groups must hold. The form offers the facts the trigger declares and shows each with its label.

| Comparison | Value | Second value |
|---|---|---|
| equals, starts with, ends with, contains, greater than, less than | one value | none |
| is one of | one value per line | none |
| matches pattern | a pattern of the safe subset ([Rule model](rules.md#patterns)) | none |
| between | the lowest value | the highest value |
| is set, is not set | none | none |

A value is read in the type of its fact: a number with a point or a comma as its decimal separator, such as `12.50` or `12,50`, without thousands separators; a date as `YYYY-MM-DD`; a boolean as yes or no (also true or false, 1 or 0, ja or nein); a text or code as written.

### Saving, releasing and amending

- **Saving a draft** checks it against the facts its trigger declares: a trigger no pack declares, a fact the trigger lacks, a comparison that does not fit the type of the fact, or a value that does not fit is refused with the row it is in. A draft may still lack conditions, and its action and checks are not yet checked.
- **Releasing** is submitting the draft. Only the role Automatisierungsbote Manager may do it. The release checks the rule against everything the packs declare, as the core does before a release: the trigger, the action, the additional checks and whether they apply to the action, the prompt template at the version the rule names, and at least one group of conditions. A rule with a model step is released only when the settings of its company allow model steps. On release the hash of the content is stored, and the state becomes Released.
- **A released version keeps its content.** No field but the state and the mode can change after the release, and those two change only through the actions of the rule. This holds for the form, for REST, for `frappe.client.set_value` and for Data Import, and for the Administrator too. A released version cannot be cancelled or deleted; it is retired.
- **A change is a new version.** The action New Version makes a draft with the same key, the next version number and the content of the version it starts from. Its mode is that of the version it starts from, except Automatic, which becomes Shadow: a new hash has to pass the hit-rate gate again. A key has at most one draft at a time. When the new version is released, every released or suspended version of the same key is retired in the same transaction, with the reason "Replaced by version n".
- **A draft** can be changed, deleted, or discarded with the action Discard, which retires it.

### States and modes

The actions Suspend, Resume, Retire and Discard change the state, and Change Mode changes the mode, as the tables of the core allow ([Rule model](rules.md#states-and-modes)). Each asks for a reason, except Discard; the reason is entered in the timeline of the rule, and the history of the document records who changed what and when. A rule reaches Automatic only from Shadow, only when it is released or suspended, and only when the hit-rate gate passes for it; the action Hit-Rate Gate shows the verdict with the reasons for each condition not met.

## Automation Decision

A decision is the log of one evaluation of one document, as the core decides it ([Rule model](rules.md#decision-record)), and of what a person did with it afterwards.

| Fields | What they record |
|---|---|
| Document Type, Document, Company, Evaluation | the document the decision is about, its company, and the count of the evaluation |
| Outcome, Effective Mode, Executed | the class of the case, the mode it was decided in, and whether its action was executed |
| Rule, Rule Key, Version, Content Hash | the rule version the decision rests on, when it rests on exactly one |
| Result Type, Result Document | the document the executed action created |
| Facts Used, Check Results, Preview, Reasons | the facts, the result of each check with its reason code and detail, what the action would do, and the reasons of the outcome |
| Prompt Template, Template Version, Model, Model Answer, Duration in Milliseconds, Facts Sent, Raw Answer | the model call, for a rule with a model step |
| Review, Reviewed By, Reviewed At, Own Values, Reason for the Review | whether a person confirmed, changed or rejected the decision, who and when, the values the person chose, and the reason of a rejection |
| Undone By, Undone At, Reason for the Undo | who took an executed decision back, when and why |

A decision that rests on several rules, because several match or several could, names them in its reasons and links none.

### Nobody can edit the decision log

The decision log is the record of what the app decided and why. So that it can be relied on, only the app's own code writes it:

- A decision is made and changed only inside a guard of the app. Every other insert or save is refused, whoever makes it and however: in the desk, through REST, with `frappe.client.set_value` or with Data Import, the Administrator and the System Manager included. No role has the right to create, write or delete a decision.
- There is one decision per document and evaluation. A unique index of the database holds it, so a second decision for the same evaluation is refused even when two connections write it at the same moment.
- A decision is not deleted while the document it is about or the document it created exists. Frappe in turn refuses to delete those documents while a decision links them.
- The changes the app makes to a decision, such as a person's confirmation or an undo, are recorded in its history.

Removing the app drops its tables, decisions included; the guard does not stand in the way of that.

## Automation Company Settings

One document per company, named by the company.

| Field | Meaning |
|---|---|
| Evaluate Documents | whether the documents of the company are evaluated at all |
| Evaluate From | documents dated before this day are not evaluated |
| Allow Automatic Execution | the master switch: while it is off, every rule of the company goes at most as far as a proposal |
| Acting User | the user under whose name the app creates documents |
| Allow Model Steps, Model | whether rules with a model step may be released, and the Flow Model they use |

Evaluating documents needs an acting user and the day from which documents are evaluated. The acting user is an enabled system user with the role Automatisierungsbote; the Administrator and the Guest are refused. The acting user is checked again each time the app acts, so a user who was disabled or lost the role since the settings were saved no longer acts.

The model is a Flow Model of Frappe's Flow module that is enabled and not meant for embeddings. On a site whose Frappe has no Flow module, the app installs and works as before, but model steps cannot be allowed and no model can be chosen.

## Who may do what

| Role | Automation Rule | Automation Decision | Automation Company Settings |
|---|---|---|---|
| Automatisierungsbote Manager | read, create, write and delete drafts, release, change state and mode, make a new version | read; confirm, change, reject and undo | read, create, write |
| Automatisierungsbote | read; suspend | read | read |
| Accounts Manager | read, report, export, print | read, report, export, print | – |
| Accounts User | read, print | read, print | – |
| Auditor | read, report, export, print | read, report, export, print | – |
| System Manager | read, report, export, print | read, report, export, print | read |

Nobody cancels or amends a rule through Frappe's own buttons, imports rules or decisions, or creates, writes or deletes a decision.
