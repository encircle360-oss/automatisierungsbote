// Rules by state and mode: the state as the indicator, filters on both. The trigger and the action read as the form
// offers them, in words and by title, once the labels have come with one call.
const labels = { rule_trigger: {}, action: {} };

function label_of(fieldname, value) {
	const text = (value && labels[fieldname][value]) || value || "";
	return frappe.utils.escape_html(String(text));
}

frappe.listview_settings["Automation Rule"] = {
	add_fields: ["state", "mode", "docstatus", "rule_trigger", "action"],
	filters: [["state", "!=", "Retired"]],
	get_indicator(doc) {
		const colours = { Draft: "red", Released: "green", Suspended: "orange", Retired: "gray" };
		return [__(doc.state), colours[doc.state] || "gray", `state,=,${doc.state}`];
	},
	formatters: {
		rule_trigger(value) {
			return label_of("rule_trigger", value);
		},
		action(value) {
			return label_of("action", value);
		},
	},
	onload(listview) {
		frappe
			.call({ method: "automatisierungsbote.rules.rule_options", quiet: true, silent: true })
			.then(({ message }) => {
				for (const item of message.triggers) {
					labels.rule_trigger[item.value] = item.label;
				}
				for (const item of message.actions) {
					labels.action[item.value] = item.label;
				}
				listview.refresh();
			}, () => {});
	},
};
