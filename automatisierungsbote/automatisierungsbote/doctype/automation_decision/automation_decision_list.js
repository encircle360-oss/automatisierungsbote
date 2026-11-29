// Decisions by outcome: an open proposal stands out, so that the review queue reads at a glance.
frappe.listview_settings["Automation Decision"] = {
	add_fields: ["outcome", "mode", "executed", "review", "undone_at"],
	get_indicator(doc) {
		if (doc.undone_at) {
			return [__("Undone"), "gray", "undone_at,is,set"];
		}
		if (doc.executed) {
			return [__("Executed"), "green", "executed,=,1"];
		}
		if (doc.review) {
			return [__(doc.review), "blue", `review,=,${doc.review}`];
		}
		if (doc.outcome === "Proposal" && doc.mode === "Proposal") {
			return [__("Open Proposal"), "orange", "outcome,=,Proposal|mode,=,Proposal|executed,=,0"];
		}
		return [__(doc.outcome), "gray", `outcome,=,${doc.outcome}`];
	},
};
