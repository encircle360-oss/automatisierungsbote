// Rules by state and mode: the state as the indicator, filters on both.
frappe.listview_settings["Automation Rule"] = {
	add_fields: ["state", "mode", "docstatus"],
	filters: [["state", "!=", "Retired"]],
	get_indicator(doc) {
		const colours = { Draft: "red", Released: "green", Suspended: "orange", Retired: "gray" };
		return [__(doc.state), colours[doc.state] || "gray", `state,=,${doc.state}`];
	},
};
