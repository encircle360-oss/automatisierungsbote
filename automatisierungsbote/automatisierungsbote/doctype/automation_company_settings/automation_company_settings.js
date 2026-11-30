// The field Model offers the Flow Models of the site; without Frappe's Flow module there are none to offer, and
// model steps cannot be allowed.
//
// An Autocomplete reads its options once, when its input is made, which can be before the models arrive; setting the
// options of the field later does not reach the list. So the models are handed to the control of the field as well,
// which offers them as soon as the field is focused.
const SETTINGS =
	"automatisierungsbote.automatisierungsbote.doctype.automation_company_settings.automation_company_settings";

function offer_models(frm) {
	if (!frm.flow) {
		return;
	}
	const models = frm.flow.models.map((name) => ({ value: name, label: name }));
	frm.set_df_property("model", "options", models);
	const control = frm.get_field("model");
	if (control && control.set_data) {
		control.set_data(models.map((item) => ({ ...item })));
	}
	let description = __("The Flow Model the model steps of the company use.");
	if (frm.flow.available && !models.length) {
		description = __("This site has no enabled Flow Model yet. Create one under Flow Model, then choose it here.");
	}
	frm.set_df_property("model", "description", description);
}

function load_models(frm) {
	return frappe.call(`${SETTINGS}.model_options`).then(({ message }) => {
		frm.flow = message;
		offer_models(frm);
		frm.trigger("refresh");
	});
}

frappe.ui.form.on("Automation Company Settings", {
	onload(frm) {
		frm.set_query("acting_user", () => ({ filters: { enabled: 1, user_type: "System User" } }));
		load_models(frm);
	},
	refresh(frm) {
		const available = !frm.flow || frm.flow.available;
		frm.toggle_enable("model_steps_allowed", available || frm.doc.model_steps_allowed);
		if (!available) {
			frm.set_df_property("model_steps_allowed", "description", __("This site has no Flow module, so model steps cannot be allowed."));
		}
		offer_models(frm);
	},
	company(frm) {
		offer_models(frm);
	},
	model_steps_allowed(frm) {
		offer_models(frm);
	},
});
