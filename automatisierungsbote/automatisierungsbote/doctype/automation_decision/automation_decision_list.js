// Decisions by outcome: an open proposal stands out, so that the review queue reads at a glance. Each row shows the
// date, the amount, the counterparty and a short text of its document in the wide first column, the status as the
// form shows it, and the mode with the title of its rule; the ID is not shown. After a page is shown, the summaries
// of its rows come in one call, and the page is drawn again with them. Without them the list stays as it is.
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

// The status and its filter from the fields alone, until the summary gives the status in the words of the form.
function indicator(doc) {
	if (doc.undone_at) {
		return [__("Undone"), "gray", "undone_at,is,set"];
	}
	if (doc.executed) {
		return [__("Executed"), "green", "executed,=,1"];
	}
	if (doc.review) {
		return [__(doc.review), "blue", `review,=,${doc.review}`];
	}
	if (doc.mode === "Shadow") {
		return [__("Shadow"), "gray", `mode,=,Shadow|shadow_agreement,=,${doc.shadow_agreement || "Unknown"}`];
	}
	if (doc.outcome === "Proposal" && doc.mode === "Proposal") {
		return [__("Open Proposal"), "orange", "outcome,=,Proposal|mode,=,Proposal|executed,=,0"];
	}
	return [__(doc.outcome === "None" ? "No rule applies" : doc.outcome), "gray", `outcome,=,${doc.outcome}`];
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

frappe.listview_settings["Automation Decision"] = {
	add_fields: ["outcome", "mode", "executed", "review", "undone_at", "rule", "shadow_agreement"],
	hide_name_column: true,
	get_indicator(doc) {
		const [label, color, filter] = indicator(doc);
		const status = summaries[doc.name] && summaries[doc.name].status;
		return status ? [status.label, status.color, filter] : [label, color, filter];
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
		show_setup_changes(listview);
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
