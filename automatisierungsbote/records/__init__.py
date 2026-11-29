"""The stored form of the core's values: how the DocTypes of the app hold rules, conditions, decisions and settings,
and back. Like the core, these modules import no Frappe, so their tests run without a bench; the controllers of the
DocTypes read and write the documents and leave every rule of behaviour to the core and to these modules."""
