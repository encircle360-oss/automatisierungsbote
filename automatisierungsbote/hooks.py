app_name = "automatisierungsbote"
app_title = "Automatisierungsbote"
app_publisher = "encircle360 GmbH"
app_description = (
	"Rule-based automation of business transactions in ERPNext, with fixed checks, a review queue and a "
	"decision log"
)
app_email = "oss@encircle360.com"
app_license = "AGPL-3.0-or-later"

required_apps = ["frappe/erpnext"]

# The icon of the module on the rail of ERPNext (dock/automatisierungsbote) and in the header of its sidebar.
app_include_icons = ["/assets/automatisierungsbote/icons/module-icons.svg"]

# The block Über Automatisierungsbote at the bottom of the workspace is a Custom HTML Block, which has no module;
# bench migrate imports it anew each time, and removing the app removes it (install.after_uninstall).
fixtures = [{"dt": "Custom HTML Block", "filters": [["name", "=", "Über Automatisierungsbote"]]}]

# The roles Automatisierungsbote Manager and Automatisierungsbote exist after every install and migrate; removing the
# app takes them away with what else it made (install.py).
after_install = ["automatisierungsbote.install.after_install"]
after_migrate = ["automatisierungsbote.install.after_migrate"]
after_uninstall = ["automatisierungsbote.install.after_uninstall"]

# A voucher of the accounting pack links the decision that records it as its result (packs/accounting/site.py).
doc_events = {
	"Automation Decision": {
		"after_insert": ["automatisierungsbote.packs.accounting.site.link_decision"],
		"on_update": ["automatisierungsbote.packs.accounting.site.link_decision"],
	}
}
