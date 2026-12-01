# Documents pack

[Deutsch](../de/documents.md)

The documents pack (`automatisierungsbote/packs/documents/`) is the chain from a file that arrives in the incoming folder to a purchase invoice. This page describes the intake (the folders, how a file becomes a case, which company and which day it belongs to, how files that arrive together are one case, and what happens to a file today) and how the readings of a document are settled into a record. The parts that apply the fixed rules and book are described where they are built.

The pack is called "Documents" ("Belege" in German). It is registered in `packs/documents/__init__.py`, which names what each part of the chain declares in one function (`intake_declarations` for the intake), so that a part is added by naming its function in `declarations`. Today it declares the trigger `documents.file_received` and the fact provider `documents.intake`; it declares no template, action, check or rule yet.

## The folders

The intake uses two folders of the file manager, both private. They are made when the app is installed and, on a site that had the app before, by the patch `make_incoming_folders` at the next migrate; a folder that exists is left as it is.

- **Incoming Documents** (German title "Belegeingang") is where files arrive.
- **To Clarify** (German title "Zu klären") lies in it and holds a file the intake could not place, with a comment on the file that says why. Nothing in it is a case. A person who moves a file back into the incoming folder has it picked up by the next sweep.

The folders are ordinary Files with `is_folder`; the app adds no DocType and no field. The German title comes from the translation of the folder name, not from a second folder. Removing the app removes the two folders when nothing lies in them, and leaves the documents of a person alone.

Below the incoming folder:

- a sub-folder named exactly like a company is the **folder of that company**;
- any other sub-folder, directly below the incoming folder or below the folder of a company, is one **bundle** ([below](#bundles));
- a file that lies in the incoming folder or in the folder of a company itself is a bundle of one.

## Which file is a case

A File inserted into the incoming folder starts an evaluation through the insert event (`after_insert`, [Engine](engine.md#the-hook)). The filter of the trigger reads the file's own fields: it is a case when it is no folder, is not attached to a record, and lies in the incoming folder or below it but not in To Clarify. The app never writes into the incoming folder; a page it renders or a file it attaches to a record is attached or lies elsewhere, and so is never a case. In a bundle folder the filter asks the database once, to find out whether the file leads its bundle.

## Company and day

A File has no company and no date, so the trigger computes both.

- **Company:** the company whose folder the file lies in; otherwise the one company whose settings allow model steps. Without a folder of a company, a site with several such companies, or with none, cannot tell which company a file belongs to. Such a file is moved to To Clarify when it is inserted, with a comment that names the reason (`company_unknown` or `company_none`), and no evaluation starts. Put the file in the folder of its company, or in the incoming folder once only one company allows model steps.
- **Day:** the day the file arrived, the day it was made. The company's Evaluate From applies to it as to any document.

For the sweep the trigger names a query (`Trigger.missed`): the files that arrived from Evaluate From in the folder of the company and, where the company is the one that allows model steps, those in no folder of a company; the engine adds the exclusion of the files that have a decision and asks the filter and the scope again for each.

## Bundles

Files that arrive together are one case, not several: a PDF and a separate XML of the same invoice are one document. A bundle has no record of its own. It is the sub-folder and the files in it, and the **lead** is the first file of the folder by the time it was made and then its name, so that of two files with exactly the same time the one with the lower name leads. The hook, the job and the sweep all order the folder this way, so a bundle has one lead and gets one decision. Only the lead is a case; the evaluation reads the other files as its members and records them in the decision, so that one decision covers the bundle.

How files come to be in one folder:

- **Upload from the list of Purchase Invoices:** the action Upload Documents sends all files of one upload in one request, and the server stores them in a new sub-folder of the folder of the company, `Upload <date> <time> <token>`, in one transaction, so that the evaluation that follows the commit sees the whole bundle.
- **A sub-folder made by a person:** files put into one sub-folder one after another are one bundle; the lead is the first of them. Such a bundle is not evaluated while its files arrive: the hook schedules nothing for it, and it is evaluated only when no file has been added to the folder for 3 minutes (`SETTLE_SECONDS`), by the next sweep. A file that arrives after the lead was evaluated is a member of a bundle that has a decision already and is not evaluated again by itself.
- **Later, the attachments of one e-mail** ([below](#the-e-mail-path)).

### What each file of a bundle is

The decision records, for each file of the bundle, its File, its name, the SHA-256 of its content, its role and the reason where there is one (`bundle_files`). The reader of e-invoices (`einvoice.read`) decides the role:

- `data`: an XML file that is an e-invoice of EN 16931 (CII or UBL);
- `embedded_data`: a PDF that carries such an XML;
- `unreadable_data`: an XML file, or a PDF carrying one, that cannot be read; the reason is that of the reader (`not_xml`, `doctype`, `not_an_einvoice`, `too_large`, or `no_content` for a file that was not read);
- `document`: a PDF without an XML, or an image;
- `other`: anything else.

An XML that cannot be read never lets the bundle pass silently: the bundle is held with the code `xml_unreadable`, which is the fact `bundle_hold`. A bundle with more than 50 files is read up to 50 and held with `bundle_too_large`. Pairing a PDF with its separate XML by number and totals, and what to do when they differ, belong to the parts that read and decide; the roles are what they start from.

### Facts

| Fact | Meaning |
|---|---|
| `intake_file_name` | The file name of the lead. |
| `bundle_size` | How many files the bundle has. |
| `bundle_data_files` | How many of them carry an e-invoice. |
| `bundle_files` | The files of the bundle as JSON, each with File, name, role, hash and reason. |
| `bundle_hold` | Why the bundle is held: `xml_unreadable` or `bundle_too_large`; empty otherwise. |

### Filing by hand

Make one sub-folder for each bundle of documents (the PDF and the XML of an invoice, or the attachments that belong together) and put its files in. The bundle is evaluated once the folder has been quiet for 3 minutes, and the sweep that takes it up runs every 15 minutes, so it is evaluated between 3 and 18 minutes after the last file arrived (on average about 10 minutes). Adding a file to the folder restarts the wait while the bundle has no decision. A single file put directly into the incoming folder or into the folder of a company, and an upload from the list of Purchase Invoices, are evaluated at once and do not wait.

## What happens to a file

1. The file is inserted into the incoming folder, by an upload, by the file manager or by a patch. If its company cannot be told, it moves to To Clarify with a comment, and nothing more happens.
2. Otherwise the hook schedules the evaluation for after the commit, for the company and the day computed as above, except for a bundle a person made, which waits to settle; the sweep schedules every 15 minutes the files the hook missed and the bundles that have settled.
3. The job reads the files of the bundle, gives the facts above to the engine and evaluates the rules of the company on the trigger `documents.file_received`.
4. With no rule released for the trigger, the result is the decision `none` with the reason `no_rule_matches`: a clean decision, not an error. It is recorded once for the file, and neither the sweep nor a second look at open decisions records another one while nothing changes.

Starter rules, templates and actions of the chain are added by the parts that build them; a rule on this trigger is written and released as for any other ([Rule model](rules.md)).

## Upload from the list of Purchase Invoices

The list of Purchase Invoices has the action **Upload Documents**. Its dialog asks for the company (the user's default is preset) and takes several files, chosen or dropped. One upload takes at most 50 files of the types PDF, XML, PNG, JPEG and WEBP, each at most 25 MB; a file that is not taken refuses the whole upload before anything is written. The method `automatisierungsbote.documents_upload.upload_documents` needs the right to make Purchase Invoices and to read the company, and stores the files as private Files in the new bundle folder.

## The e-mail path

An e-mail account for documents is not named or approved yet, and the app does not read mail. The seam it leaves is the bundle: the attachments of one e-mail are one bundle, so whatever collects them stores them in one sub-folder of the folder of the company, in one transaction, exactly as the upload does (`documents_upload.upload_documents` shows how), and the rest of the chain needs no change. The lead of such a bundle is its first attachment.

## Readings and the consensus

A document is read twice, from its text layer and from its page images, and the two readings are settled into one record. The pack asks the question once: `structure(load)` in `structure_templates.py` is the template `documents.structure` (version 1) with a text reading and a reading of the page images, `core_fields` from the structure definition, and the answer of `schema.record()`. The engine asks every reading of the model of the company and, where the company names a second one, of the second as well ([Model steps](model-steps.md#readings-and-a-second-model)). A file without a text layer has no text reading, so the template is not asked and the file stays with a person. The two single-reading templates, `documents.structure_text` and `documents.structure_pages`, stay as the parts the readings are made of; the pack declares `documents.structure`.

### What the engine does and what the consensus does

The engine settles the answers of one template, field by field: silence does not contradict a value, lists are compared entry by entry, and the settled answer takes the first value any reading gives. It compares what it is given exactly. So the template names to the engine only the fields whose text the instruction fixes (`consensus.ENGINE_FIELDS`: the document type, the issue date, the currency and the kind of the addressee); a reading that disagrees there is `readings_disagree` before anything else.

The rest is `consensus.py`, a module without Frappe that calls the engine's own function, `readings.settle`, so that the comparison is not written twice. What it adds is what a booking needs and a single question does not know. It first brings each reading to a canonical form: amounts to the cent without sign, rates without trailing zeros, identifiers and IBANs without blanks and punctuation, units to their group (`H87`, `EA` and `Stk` are one), names without case, accents and punctuation, the rows of the VAT breakdown in the order of their rates. The names of one party that contain each other (or are at least 92 % alike) are made one. Then `settle` compares the canonical readings in `CORE_FIELDS`: type, number, date, currency, the number of the preceding invoice, seller and buyer (name, VAT ID, tax number), the kind of the addressee, the debited account and mandate, the four totals and the VAT breakdown. A street, a reference, a note or an exemption wording never unsettles a document.

`settle_document(readings, reference, einvoice=None, bundle_hold=None)` takes the valid answers of the readings as the engine records them (`Given(label, facts)` with the labels `text`, `pages`, and `text#2`, `pages#2` for a second model; `given_of` makes one from a structure and `structure_of` turns facts back into one), the day the document is judged on, the structure of the e-invoice where the bundle has one and the `bundle_hold` of the intake. The result is a `Consensus` in one of four states.

| State | Meaning |
|---|---|
| `settled` | Core and lines are settled. `structure` is the record of the document. |
| `settled_without_lines` | Core, totals and VAT breakdown are settled, the lines are not ([below](#settled-without-lines)). |
| `held` | The document is held for a reason that is no question of agreement. |
| `not_settled` | The readings do not settle the document. |

### The rules

- **A reading that fails its checks is not usable** (`reading_checks`: the amounts are numbers, the lines add up, base times rate is the tax, net plus VAT is the gross total, the IBANs and VAT IDs are well formed, the dates are plausible, the further documents are counted). A reading that fails only the checks of its lines is used without them and the observation `reading_lines_dropped` says so.
- **Rule A.** At least one usable text reading and one usable reading of the page images, none of which contradicts another in a core field. Otherwise `no_reading`, `readings_unusable` (with the codes of the failed checks per reading), `reading_kind_missing` (which kind) or `readings_disagree` (which readings differ in which field, as the engine words it). With a second model all four readings must agree.
- **Confirmed values.** A money or identity value (number, date, the seller's VAT ID or else tax number, the four totals, the debited account, the kind of the addressee, the VAT breakdown) that only one kind of reading gives is not confirmed: `core_field_weak` with the field. Another core value needs two readings. A value a booking cannot do without (number, date, net and gross total, seller name) that no reading gives is `core_field_missing`. A value no reading gives and a booking does without is silent. The settled document must itself pass its checks, or it is `settled_checks_failed`.
- **The e-invoice is the data where there is one**, standalone or embedded in a PDF. Its own checks must pass, or the bundle is held with `xml_unreadable` and the codes of the failed checks; an XML is never treated as absent. Readings are then not needed. What the page says differently is an observation (`page_differs_from_xml`, the field and the reading), not an error, with one exception: when the page readings agree with each other (a text and an image reading, none contradicting) and contradict the e-invoice in the number, the date or one of the totals, the document is held with `xml_differs_from_page` and the fields.
- **The payment method.** A printed direct-debit statement wins over the code of the e-invoice, and over a reading without one. A reading counts as printing it when it says `direct_debit` and prints the statement, the debited account or the mandate. The result is `direct_debit` and the record names the override (`overrides`, `payment_means_from_statement`).
- **Accounts.** An account only one kind of reading prints is dropped, with the observation `account_unconfirmed`; it never blocks.
- **Several documents in one file** hold the document with `several_documents_in_file`; the count is the largest any reading gives, and the reading that lists the most gives their kind, pages, number and total. Readings that are not usable count as well. A **bundle hold** of the intake (`xml_unreadable`, `bundle_too_large`) is the reason, before any other.

### Representation differences

The same fact written differently is no contradiction. Values are compared in the canonical form above. Lines are compared by quantity, unit price, net amount and VAT rate only; a quantity and a price whose product is the net amount stand aside for the net amount, so that a price per hundred and a price per piece are one fact; the unit, the position, the names and the descriptions are not compared. A line that one reading prints and another prints as a charge in the totals block (the net amount equals `totals.charges` and takes the readings to the same number of lines) is taken out of the reading that prints it as a line, and the observation `charge_printed_in_totals` says so; where the charge fits more than one line, nothing is guessed. The same pairing applies between the page and an e-invoice.

### Settled without lines

A document is not stuck only because of its lines. When the core, the totals and the VAT breakdown are settled and the lines are not (`lines_missing`: no reading has lines; `lines_not_confirmed`: only one kind has them; `lines_disagree`: the readings contradict each other in a line; `lines_checks_failed`: the settled lines do not add up to the totals), the state is `settled_without_lines`: the record has no lines, `reason` is the reason of the lines, and `rate_lines` holds one `RateLine(category, rate, net, tax)` per row of the VAT breakdown (for a document without VAT and with equal net and gross total, one line at rate 0). A later draft can book one line per tax rate and mark it as made from the totals. Where even that is impossible, the document is `not_settled` with `no_rate_lines`.

## The record

`record.py` makes the settled document and how it came about a JSON attachment of the case. `build(consensus, bundle_files)` makes the record as plain values, `dump` writes it as canonical JSON (sorted keys, no blanks), `load` reads one back and refuses a text that is no record of this layout, and `write(consensus, store, bundle_files)` hands the name `document-record.json` and the bytes to the `store(name, content)` of the caller, which attaches them as a private file. A record holds:

- `format` (the layout, 1), `state`, `settled`, `lines_settled` and `reason` (`code`, `detail`);
- `document`: the settled structure of `schema.py`, or none;
- `data_source` (`einvoice` or `readings`), `einvoice_fields` (the fields that came from the e-invoice) and `overrides` (the fields that came from elsewhere, such as `payment.means`);
- `readings`: for each reading its label, whether it was usable, the codes of the core checks it failed and whether its lines were left out, never its values;
- `observations`, `rate_lines`, `further_documents` and `further`, and `bundle_files` as the intake recorded them.

No reason and no observation carries a value of the document, only codes, fields and reading labels.

## Facts of a consensus

`facts.py` declares the scalar facts of a consensus for conditions (`FACTS`) and gives their values (`facts(consensus)`). A value the document does not give is empty, and so is every value of a document that is not settled.

| Fact | Meaning |
|---|---|
| `reading_settled`, `lines_settled` | Whether the document is settled, and whether its lines are. |
| `reading_state`, `reading_reason` | The state and the reason code. |
| `document_type`, `document_number`, `document_date`, `document_currency` | The type, number, issue date and currency. |
| `total_net`, `total_vat`, `total_gross` | The totals. |
| `seller_name`, `seller_vat_id`, `seller_tax_number` | The identity of the seller. |
| `addressee_kind`, `payment_means` | Who the document is addressed to and how it is paid. |
| `further_documents` | How many further documents the file holds. |
| `einvoice_present` | Whether the data are an e-invoice. |
| `observation_count` | How many observations the consensus recorded. |

The pack registers no provider for these facts. A consensus is made from the readings a decision has recorded, which no provider sees before the evaluation, so an action that settles the readings and writes the record calls `facts` and adds the result to the facts of the case.
