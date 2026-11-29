// The field Model offers the Flow Models of the site; without Frappe's Flow module there are none to offer, and
// model steps cannot be allowed.
frappe.ui.form.on("Automation Company Settings", {
	onload(frm) {
		frm.set_query("acting_user", () => ({ filters: { enabled: 1, user_type: "System User" } }));
		frappe
			.call("automatisierungsbote.automatisierungsbote.doctype.automation_company_settings.automation_company_settings.model_options")
			.then(({ message }) => {
				frm.flow = message;
				frm.set_df_property("model", "options", message.models);
				frm.trigger("refresh");
			});
	},
	refresh(frm) {
		const available = !frm.flow || frm.flow.available;
		frm.toggle_enable("model_steps_allowed", available || frm.doc.model_steps_allowed);
		if (!available) {
			frm.set_df_property("model_steps_allowed", "description", __("This site has no Flow module, so model steps cannot be allowed."));
		}
	},
});
