# Development

[Deutsch](../de/development.md)

## Set-up

The app needs Python 3.14. The tests without a bench, the linters and the security tools come from `requirements-dev.txt`:

```sh
python3.14 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pre-commit install
```

## Tests

- **Without a bench:** `pytest --cov` runs the tests of the modules without Frappe (the core, the packs and the block "About Automatisierungsbote") and the tests that read the files of the app, the menu, the translations and the documentation. Lines and branches of the modules without Frappe are covered to 100 %, and the run fails below that. Only the test files listed under `testpaths` in `pyproject.toml` run without a bench, so a new test file of a module without Frappe is added there.
- **With a bench:** `bench --site <site> run-tests --app automatisierungsbote` runs every test, including those of the desk in `automatisierungsbote/tests/test_desk.py`. A bench needs a database and several gigabytes of memory; the CI job "Frappe site (ERPNext v16)" builds one from Frappe and ERPNext `version-16`, installs the app on a fresh site, migrates, runs the tests, removes the app and checks the site without it.

## Linters

`pre-commit run --all-files` runs the checks of `.pre-commit-config.yaml`, among them `ruff` (tabs, 110 characters, double quotes, see `pyproject.toml`) and `zizmor` for the workflows. The CI also runs the semgrep rules of Frappe.

## Translations

The source texts of the user interface are English. Every text a user reads has a German row in `automatisierungsbote/translations/de.csv`; `test_translations.py` fails for a text without one, and for a row whose text the app no longer has. The label of each field of the app's DocTypes has a second row with its DocType as the third column, the context the desk translates a label in: Frappe takes a row with that context before a row without one of any app, so another app installed beside this one that translates a short text such as "Outcome" for its own purpose never changes this app's label. The test fails for a field without such a row. The sentences a decision is presented with are listed in `TEXTS` of `records/presentation.py` and of the views of a pack (`packs/accounting/views.py`); a named placeholder such as `{amount}` stays in the German text, and every reason code of a pack and of the core has a sentence, which the tests of the views and of the presentation check.

The documentation exists in English (`docs/en/`, `README.md`, `CHANGELOG.md`) and German (`docs/de/`, `README.de.md`, `CHANGELOG.de.md`). `test_docs.py` keeps them in step:

- Every English page has a German page of the same name and the other way round.
- Both have the same headings, in the same order and at the same levels.
- Each page links its mirror.
- The first line of each German page names the English page it was translated from and the SHA-256 of that page, such as `<!-- translated from docs/en/index.md sha256 … -->`. Any change to the English page changes its SHA-256, and the test fails until the German page is updated and its first line carries the new SHA-256. The failure message shows the line the test expects.

A change to the documentation therefore comes with both languages in the same pull request. Write the English page first, then the German one, then copy the expected first line from the failing test.

## A change

- Test first: a commit with the failing test before the commit that makes it pass.
- One pull request, one topic, with its documentation in both languages and its row in both changelogs.
- The CI must be green before a merge: tests with and without a bench, linters and the security checks.

See [CONTRIBUTING.md](../../CONTRIBUTING.md) and [AGENTS.md](../../AGENTS.md) for the rules of a contribution.
