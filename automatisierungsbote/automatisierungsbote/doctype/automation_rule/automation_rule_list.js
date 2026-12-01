// Rules by state and mode: the state as the indicator, filters on both. The trigger and the action read as the form
// offers them, in words and by title, once the labels have come with one call.
const labels = { rule_trigger: {}, action: {} };

function label_of(fieldname, value) {
	const text = (value && labels[fieldname][value]) || value || "";
	return frappe.utils.escape_html(String(text));
}

// A model question whose setup changed lately is noted above the list with its version, the day and how many decisions of
// the question were made since, so that a change of the answers can be read against the change of the setup. The text of
// the setup is not shown.
function show_setup_changes(listview) {
	if (listview.automation_setup_asked) {
		return;
	}
	listview.automation_setup_asked = true;
	frappe
		.call({ method: "automatisierungsbote.model_setup.recent_changes", type: "GET", quiet: true, silent: true })
		.then(
			({ message }) => {
				const lines = (message || []).map((change) =>
					frappe.utils.escape_html(
						__("The setup of {0} changed in {1}: version {2} since {3}, {4} decisions since.", [
							change.title,
							change.company,
							change.version,
							frappe.datetime.str_to_user(change.changed_at),
							change.since,
						])
					)
				);
				if (lines.length && listview.$frappe_list) {
					$(`<div class="text-muted" style="margin-bottom: var(--margin-sm);">${lines.map((line) => `<div>${line}</div>`).join("")}</div>`).insertBefore(
						listview.$frappe_list
					);
				}
			},
			() => {}
		);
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
		show_setup_changes(listview);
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
