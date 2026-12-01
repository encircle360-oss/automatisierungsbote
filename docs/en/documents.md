# Documents pack

[Deutsch](../de/documents.md)

The documents pack (`automatisierungsbote/packs/documents/`) is the chain from a file that arrives in the incoming folder to a purchase invoice. This page describes the first part of it, the intake: the folders, how a file becomes a case, which company and which day it belongs to, how files that arrive together are one case, and what happens to a file today. The parts that read a document, apply the fixed rules and book are described where they are built.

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
