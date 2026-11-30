// Decisions by outcome: an open proposal stands out, so that the review queue reads at a glance. Each row shows the
// date, the amount, the counterparty and a short text of its document and the title of its rule: after a page is
// shown, the summaries of its rows come in one call, and the page is drawn again with them. Without them the list
// stays as it is.
const SUMMARIES = "automatisierungsbote.decisions.summaries";
const SUMMARY_LIMIT = 500;
const summaries = {};
let asking = false;

function e(value) {
	return frappe.utils.escape_html(value === null || value === undefined ? "" : String(value));
}

function rule_html(summary) {
	return summary && summary.rule ? " · " + `<span title="${e(summary.rule)}">${e(summary.rule)}</span>` : "";
}

frappe.listview_settings["Automation Decision"] = {
	add_fields: ["outcome", "mode", "executed", "review", "undone_at", "rule"],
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
	formatters: {
		// The subject is written as text, never as markup, so the line needs no escaping.
		subject(value, df, doc) {
			const summary = summaries[doc.name];
			return summary && summary.line ? summary.line : value;
		},
		mode(value, df, doc) {
			return `<span>${e(__(value || ""))}</span>${rule_html(summaries[doc.name])}`;
		},
	},
	refresh(listview) {
		const names = (listview.data || [])
			.map((doc) => doc.name)
			.filter((name) => !(name in summaries))
			.slice(0, SUMMARY_LIMIT);
		if (!names.length || asking) {
			return;
		}
		asking = true;
		frappe
			.call({ method: SUMMARIES, args: { names }, quiet: true, silent: true })
			.then(
				({ message }) => {
					for (const name of names) {
						summaries[name] = null;
					}
					for (const summary of message || []) {
						summaries[summary.name] = summary;
					}
					listview.render_list();
				},
				() => {}
			)
			.then(() => {
				asking = false;
			});
	},
};
