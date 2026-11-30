# Operation

[Deutsch](../de/operation.md)

This page describes how the app is set up and used on a site: its roles, the settings of a company, the work with rules, and what a person does with a decision. What the DocTypes hold is described in [Data model](data-model.md). How the engine evaluates documents is described in [Engine](engine.md).

## Roles

Installing the app makes two roles, and every migrate makes them again if they are missing:

- **Automatisierungsbote Manager** writes and releases rules, changes their state and mode, keeps the settings of the companies, and confirms, changes, rejects and undoes decisions.
- **Automatisierungsbote** is the role of the acting user, under whose name the app creates documents. It reads rules, decisions and settings and may suspend a rule; it may not release one or change a mode.

Accounts Manager, Accounts User and Auditor read rules and decisions; the System Manager reads them and the settings. The full matrix is in [Data model](data-model.md#who-may-do-what). Removing the app removes both roles with every assignment of them.

## The settings of a company

A manager makes one Automation Company Settings document per company:

1. Make an acting user: a system user, enabled, with the role Automatisierungsbote and the roles the actions of the packs need to create their documents; the accounting pack needs Accounts User. It is used by the app alone; it is not the Administrator.
2. Set the acting user and the day from which documents are evaluated, and turn on Evaluate Documents.
3. Leave Allow Automatic Execution off until rules have proven themselves in shadow. While it is off, every rule of the company goes at most as far as a proposal.
4. Allow model steps only with a Flow Model of Frappe's Flow module. A site without the Flow module offers no model, and model steps stay off. Which model is used, and with it where the facts a template sends go, is the operator's choice ([Model steps](model-steps.md#configuration)).

## Rules

A manager writes a rule as a draft: the key, the title, the company, the trigger, the conditions, the action with its parameters, and the mode it starts in (Off, Shadow or Proposal). The parameters show as a table; **Edit Parameters** edits each parameter the action declares with a field of its own and keeps everything else as JSON ([Rule model](rules.md#parameters)). Saving checks the conditions against the facts of the trigger. Submitting releases the rule after it has been checked against everything the packs declare.

A release that the rule does not pass names each problem in the language of the user. The buttons under Actions change a released rule: Suspend, Resume and Retire with a reason, Change Mode with the new mode and a reason, and Hit-Rate Gate, which shows whether its shadow decisions allow the switch to Automatic. New Version makes a draft of the next version; releasing it retires the version before it. A draft can be discarded. The reason of each change is shown on the rule as Reason for the Last Change, and its history lists every change with its reason.

## Decisions

The workspace shows first the card Open Proposals: the number of decisions in the mode Proposal that nobody has handled yet and that no later evaluation of their document supersedes; a click opens their list. The form of a decision shows its facts, its checks and what its action would do, and a manager handles it with a button:

- **Confirm** runs the checks again on the stored facts and executes the proposed action as the acting user. The decision records the document it created, who confirmed it and when.
- **Change** asks for the person's own values, as a JSON object, in place of the rule's parameters, builds the action anew, runs the checks and executes it as the acting user. The decision keeps the proposed action and records the person's values beside it.
- **Reject** asks for a reason and executes nothing; the document stays for a person to handle. A candidate, which no rule matched on known facts, can only be rejected.
- **Evaluate Again** has the document evaluated anew in the next generation, with the rules released now; it is refused while an executed decision about the document is not undone. A proposal that a later evaluation supersedes can no longer be confirmed or changed.
- **Undo** takes an executed decision back with the undo of its action, as the acting user, and records who did it, when and why. What undo means depends on the action; for a document that can be cancelled, the action cancels it explicitly.

Every reader of a decision can check it with the button **Verify** against its canonical form and digest; each field that differs is named.

A proposal is executed only while its rule version is released with the same hash, the acting user is valid, and every check passes; otherwise nothing is executed and the reason is shown. Two people cannot handle the same decision at once: the first one locks it.
