# First steps for bookkeeping

[Deutsch](../de/first-steps.md)

This page leads a bookkeeper from an empty company to the first rows that Automatisierungsbote posts on its own, and back when something was wrong. Every step is done by a person with the role Automatisierungsbote Manager; nothing is posted until the last steps. Working through the proposals afterwards needs only the role Automatisierungsbote Reviewer ([Operation](operation.md#roles)). The details are in [Operation](operation.md) and [Accounting pack](accounting.md).

## 1. Settings

- **Automation Company Settings** of the company: Evaluate From, the day from which documents are evaluated; the acting user, a system user with the roles Automatisierungsbote and Accounts User; Allow Automatic Execution stays off for now.
- **Bank Posting Settings** of the company: the start date, the transit account, the most a row may be to be posted automatically (the mode Shadow does not need it: until it is set, nothing is posted without a person, and shadow decisions are measured all the same), the patterns of the invoice numbers, the accounts of fees and interest, the own banks of the Bank Accounts, the payment service, the liability accounts with their payees, and the stop list. A setting left empty only means that the rules which need it are not loaded. The own banks and the liabilities show a summary with **Edit**: one section per Bank Account of the company for the names and IBANs of its bank, and a table of the liability accounts by role with the list of their payees. Apply checks the entries as saving does and names each problem with its row.

## 2. Load the starter rules

In the Bank Posting Settings, **Load Starter Rules** loads one rule for each case the pack posts as a draft in the mode Shadow: transfers between own accounts and with the payment service, the payment of one sales or purchase invoice, bank fees, interest, wage tax, social security and net wages. The answer names the rules that were loaded, those that are unchanged, those of which the app now ships a newer starter version, with an offer to make it the next version as a draft, and those not loaded with the setting each needs. Fill in the setting and load again; nothing that is there is changed.

## 3. Review and release in shadow

Open each draft under Automation Rules: its conditions, its parameters such as the phrases and the largest fee, and the remark of its voucher; **Edit Parameters** edits them with a field for each. Change what does not fit the bank of the company, discard what is not wanted, and release the rest (Submit). The bank fee rule also takes the bank's closing of the account (Abschluss) as a fee: check in the bank's statements of the closing that they hold no debit interest before you release it ([Starter rules](accounting.md#starter-rules)). A released rule in the mode Shadow decides every row it matches and posts nothing.

## 4. Compare

Keep reconciling the rows by hand as before. Every 15 minutes the sweep compares each shadow decision with what was posted for its row: the same voucher in substance agrees, anything else disagrees, and a row nobody has reconciled yet waits. The decisions show the comparison under Shadow Comparison.

## 5. Proposal or automatic

- **Proposal:** Change Mode to Proposal puts each decision of the rule into the queue; the card Open Proposals in the workspace counts them. Confirm posts the proposed voucher, Reject leaves the row for a person.
- **Automatic:** Hit-Rate Gate on the rule shows whether its shadow decisions allow it: at least 15, over at least one calendar month, all agreeing. Once it passes, Change Mode to Automatic and turn on Allow Automatic Execution in the Automation Company Settings. From then on a row that every check passes is posted and reconciled without a person; everything else is a proposal. Interest is always a proposal.

## 6. Undo

When a voucher of a decision was wrong, **Undo** on the decision cancels it, with a reason, and the row is unreconciled again. If the rule itself was wrong, suspend it, amend it into a new version, and let it prove itself in shadow again.

## 7. Review each month

At the end of each month, open Automatic Postings by Month with List the Postings for the list of what was posted automatically, and Open Money in Transit for the legs of transfers whose other leg is still missing; Shadow Comparison shows how the rules in shadow compare with what was posted by hand. File the Rule Register and a rule sheet of each released rule with the documentation of the procedure ([Reports](reports.md)).
