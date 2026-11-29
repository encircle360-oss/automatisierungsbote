## What changes?

<!-- One topic per pull request. What changes for whoever runs the app, and what internally? -->

## Checklist

- [ ] Test first: every change has a test that fails without it. No test was weakened.
- [ ] `pytest --cov` passes (100 % of the modules without Frappe); for changes to Frappe parts, the CI job "Frappe site (ERPNext v16)" passes too.
- [ ] `pre-commit run --all-files` passes.
- [ ] Documentation in `docs/en/` and `docs/de/`, the READMEs and both changelogs match the code.
- [ ] Every new text of the user interface has its German row in `translations/de.csv`.
- [ ] No new DocType or custom field without the maintainer's approval.
- [ ] No real names, companies, IBANs, amounts, credentials or host names in code, tests, logs or screenshots.
- [ ] Money is `Decimal`, never `float`; nothing uncertain is posted automatically.
