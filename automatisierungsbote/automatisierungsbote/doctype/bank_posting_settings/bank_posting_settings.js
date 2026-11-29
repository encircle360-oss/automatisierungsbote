// The manager loads the starter rules of the accounting pack into the company as drafts in the mode Shadow.
frappe.ui.form.on("Bank Posting Settings", {
	refresh(frm) {
		if (frm.is_new() || !frappe.user.has_role("Automatisierungsbote Manager")) {
			return;
		}
		frm.add_custom_button(__("Load Starter Rules"), () => {
			frappe
				.call({
					method: "automatisierungsbote.automatisierungsbote.doctype.bank_posting_settings.bank_posting_settings.load_starter_rules",
					args: { company: frm.doc.company },
					freeze: true,
				})
				.then((response) => show_starter_rules(response.message));
		});
	},
});

function show_starter_rules(result) {
	const list = (keys) => keys.map((key) => frappe.utils.escape_html(key)).join(", ");
	const parts = [];
	if (result.loaded.length) {
		parts.push(__("Loaded as drafts in the mode Shadow: {0}", [list(result.loaded)]));
	}
	if (result.existing.length) {
		parts.push(__("Already there and left as they are: {0}", [list(result.existing)]));
	}
	if (result.missing.length) {
		const rows = result.missing.map(
			(item) =>
				`<li>${__("{0} needs {1}", [
					frappe.utils.escape_html(item.title),
					frappe.utils.escape_html(item.settings),
				])}</li>`
		);
		parts.push(`${__("Not loaded, because a setting is missing:")}<ul>${rows.join("")}</ul>`);
	}
	frappe.msgprint({
		title: __("Starter Rules"),
		message: parts.map((part) => `<p>${part}</p>`).join(""),
		indicator: result.missing.length ? "orange" : "green",
	});
}
