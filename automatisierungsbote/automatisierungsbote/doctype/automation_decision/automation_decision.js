// The form of a decision: nothing in it can be edited. It shows the facts and the proposed action as a table, for a
// model step the model, the facts sent and the raw answer as it came, escaped, and the manager handles an open
// proposal, undoes an executed decision or has the document evaluated again with the buttons. Every reader can
// verify it against its canonical form and digest.
const DECISIONS = "automatisierungsbote.decisions";

function as_rows(text) {
	let value = {};
	try {
		value = JSON.parse(text || "{}") || {};
	} catch (error) {
		return "";
	}
	const show = (item) => {
		if (item && typeof item === "object") {
			const tag = Object.keys(item)[0];
			if (tag && tag.startsWith("$")) {
				return item[tag];
			}
			return JSON.stringify(item);
		}
		return item === null || item === undefined ? "" : String(item);
	};
	return Object.entries(value)
		.map(
			([key, item]) =>
				`<tr><td>${frappe.utils.escape_html(key)}</td><td>${frappe.utils.escape_html(show(item))}</td></tr>`
		)
		.join("");
}

function model_step(frm) {
	if (!frm.doc.prompt_template) {
		return "";
	}
	const escape = frappe.utils.escape_html;
	const rows = as_rows(frm.doc.facts_sent);
	return [
		`<h6>${__("Model Step")}</h6>`,
		`<p>${escape(frm.doc.prompt_template)} v${escape(String(frm.doc.template_version || ""))}, ${escape(frm.doc.model || "")}: ${escape(__(frm.doc.model_answer || ""))}</p>`,
		`<h6>${__("Facts Sent")}</h6>`,
		rows ? `<table class="table table-bordered table-sm"><tbody>${rows}</tbody></table>` : "",
		`<h6>${__("Raw Answer")}</h6>`,
		`<pre>${escape(frm.doc.raw_answer || "")}</pre>`,
	].join("");
}

function call(frm, method, args) {
	return frappe.call({ method: `${DECISIONS}.${method}`, args: { decision: frm.doc.name, ...args } }).then(() => frm.reload_doc());
}

function ask(frm, method, title) {
	frappe.prompt(
		[{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 }],
		({ reason }) => call(frm, method, { reason }),
		title,
		__("Confirm")
	);
}

frappe.ui.form.on("Automation Decision", {
	refresh(frm) {
		frm.disable_save();
		const tables = [
			[__("Facts Used"), frm.doc.facts],
			[__("Preview"), frm.doc.preview],
		]
			.map(([title, text]) => [title, as_rows(text)])
			.filter(([, rows]) => rows)
			.map(
				([title, rows]) =>
					`<h6>${title}</h6><table class="table table-bordered table-sm"><tbody>${rows}</tbody></table>`
			)
			.join("");
		if (tables) {
			frm.dashboard.add_section(tables, __("Facts and Proposed Action"));
		}
		const asked = model_step(frm);
		if (asked) {
			frm.dashboard.add_section(asked, __("Model Step"));
		}
		frm.add_custom_button(__("Verify"), () =>
			frappe.call(`${DECISIONS}.verify`, { decision: frm.doc.name }).then(({ message }) => {
				const items = message.problems.map((problem) => `<li>${frappe.utils.escape_html(problem.text)}</li>`).join("");
				frappe.msgprint({
					title: __("Verify"),
					indicator: message.valid ? "green" : "red",
					message: message.valid
						? __("The decision is as it was made: its digest and its fields match its canonical form.")
						: `<ul>${items}</ul>`,
				});
			})
		);
		if (!frappe.user.has_role("Automatisierungsbote Manager")) {
			return;
		}
		const open = frm.doc.mode === "Proposal" && !frm.doc.review && !frm.doc.executed;
		if (open && frm.doc.outcome === "Proposal" && frm.doc.preview && frm.doc.rule) {
			frm.add_custom_button(__("Confirm"), () =>
				frappe.confirm(__("Execute the proposed action?"), () => call(frm, "confirm", {}))
			);
			frm.add_custom_button(__("Change"), () =>
				frappe.prompt(
					[
						{
							fieldname: "values",
							fieldtype: "Code",
							options: "JSON",
							label: __("Own Values"),
							description: __("The parameters of the action that replace those of the rule, as a JSON object."),
							reqd: 1,
						},
					],
					({ values }) => call(frm, "change", { values }),
					__("Change"),
					__("Execute")
				)
			);
		}
		if (open && ["Proposal", "Candidate"].includes(frm.doc.outcome)) {
			frm.add_custom_button(__("Reject"), () => ask(frm, "reject", __("Reject")));
		}
		if (frm.doc.executed && frm.doc.result_document && !frm.doc.undone_at) {
			frm.add_custom_button(__("Undo"), () => ask(frm, "undo", __("Undo")));
		}
		if (!frm.doc.executed || frm.doc.undone_at) {
			frm.add_custom_button(__("Evaluate Again"), () =>
				frappe.confirm(__("Evaluate the document again with the rules released now?"), () =>
					frappe
						.call({
							method: "automatisierungsbote.engine.reevaluate",
							args: { subject_type: frm.doc.subject_type, subject: frm.doc.subject },
						})
						.then(() => frappe.show_alert(__("The document will be evaluated again shortly.")))
				)
			);
		}
	},
});
