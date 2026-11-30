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

The workspace shows first the card Open Proposals: the number of decisions in the mode Proposal that nobody has handled yet and that no later evaluation of their document supersedes; a click opens their list. Each row of the list shows the date, the amount with its direction (a withdrawal with a minus sign), the counterparty and a short text of its document, and beside the mode the title of its rule. The list asks for these once per page, only for the decisions the user may read and for at most 500 at a time; without them it shows the name of the document as before.

The form of a decision begins with what a person needs to judge it, in the language of the user, with amounts and dates as the site writes them:

- **The headline** in two sentences: what the document is, such as a withdrawal with its amount, date, counterparty and text, and what is proposed, such as a bank fee posted to the fee account against the bank account.
- **The document**: what is known of it, such as the date, the amount with its direction, the own bank account, the counterparty with its IBAN shown only by its first and last four characters, the text and the reference; what matters and is not known is named in one line.
- **The proposed voucher** as a bookkeeper writes it: its kind and date, its lines by account with debit, credit and party and their sums, or for a payment the party, the amount paid and the invoice it is allocated to; and its remark. When no voucher is proposed, one sentence says why.
- **Why**: the reasons of the pack in plain sentences with their values.
- **The checks**: those that did not pass first, each with its title and its reason; those that could judge nothing because no voucher was proposed apart; those that passed folded into one line that opens.
- **What happened**: the mode and the outcome in words, the shadow comparison, the document the action created, who confirmed, changed, rejected or undid it, when and why, a later evaluation that supersedes it, and the rule with its title, key and version.
- **The technical details**, last and folded: the facts and the preview as stored, the reasons, the hash of the rule and the digest. The stored fields of the decision follow below, folded as well.

A pack decides how its document and its proposal read ([Architecture](architecture.md#the-registry)); for a pack that does not, the form shows the facts with their labels and the preview as a table. A manager handles a decision with a button:

- **Confirm** shows the proposed voucher again and asks, then runs the checks again on the stored facts and executes the proposed action as the acting user. The decision records the document it created, who confirmed it and when.
- **Change** asks for the person's own values, as a JSON object, in place of the rule's parameters, listing the parameters the action takes with their labels and help texts, builds the action anew, runs the checks and executes it as the acting user. The decision keeps the proposed action and records the person's values beside it.
- **Reject** asks for a reason and executes nothing; the document stays for a person to handle. A candidate, which no rule matched on known facts, can only be rejected.
- **Evaluate Again** has the document evaluated anew in the next generation, with the rules released now; it is refused while an executed decision about the document is not undone. A proposal that a later evaluation supersedes can no longer be confirmed or changed, and the message names the newer decision.
- **Undo** takes an executed decision back with the undo of its action, as the acting user, and records who did it, when and why. What undo means depends on the action; for a document that can be cancelled, the action cancels it explicitly.

A decision that waits for something, such as the bank row of a transfer whose other record has not arrived, an invoice that is not yet submitted or a liability that is not yet posted, needs no button: every 15 minutes the sweep evaluates such open decisions again, for 60 days after the first evaluation of their document, and records the next generation when the result has changed ([Engine](engine.md#second-look-at-open-decisions)). The new decision names the reason "Evaluated again by the sweep because the result changed."; the one before shows as Superseded and links it. In Automatic the sweep posts a case that has become certain as a first evaluation would. A decision a person has confirmed, changed or rejected, a document with an executed decision, also an undone one, a decision with a model step and a decision older than 60 days are not looked at again: for these, and whenever a person wants a new evaluation at once, **Evaluate Again** is the way. The health of the engine counts the open decisions past the 60 days.

Every reader of a decision can check it with the button **Verify** against its canonical form and digest; each field that differs is named.

A proposal is executed only while its rule version is released with the same hash, the acting user is valid, and every check passes; otherwise nothing is executed and the reason is shown. Two people cannot handle the same decision at once: the first one locks it.

## Reports

The workspace and the sidebar lead to four reports: Automatic Postings by Month with the monthly list of the automatic postings, Open Money in Transit, Shadow Comparison and Rule Register. The button Rule Sheet on the form of a rule opens its rule sheet to print or save as PDF. What each shows and what a company files for the documentation of its procedure is described in [Reports](reports.md).
