// The form of a decision: nothing in it can be edited. Above the fields it shows what a person needs to judge the
// decision, as the server presents it in the language of the user: the headline, the document, the proposed voucher,
// why, the checks, what happened, and last and collapsed the technical details. Every text from the server is
// escaped here; markup is only what this script writes. The manager handles an open proposal, undoes an executed
// decision or has the document evaluated again with the buttons; every reader can verify it against its canonical
// form and digest.
const DECISIONS = "automatisierungsbote.decisions";
const COLORS = ["orange", "green", "gray", "blue", "red"];
const STYLE_ID = "automatisierungsbote-decision-style";
const STYLE = `
.abote-decision { display: flex; flex-direction: column; gap: var(--padding-lg, 20px); color: var(--text-color); }
.abote-decision .abote-head { display: flex; flex-direction: column; gap: var(--padding-xs, 5px); }
.abote-decision .abote-headline { font-size: var(--text-xl, 18px); font-weight: var(--weight-semibold, 600); }
.abote-decision .abote-proposed { font-size: var(--text-lg, 16px); }
.abote-decision .abote-columns { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 340px), 1fr)); gap: var(--padding-lg, 20px); }
.abote-decision h5 { font-size: var(--text-md, 14px); font-weight: var(--weight-semibold, 600); color: var(--heading-color, var(--text-color)); margin: 0 0 var(--padding-sm, 8px); }
.abote-decision table { margin: 0; }
.abote-decision th { color: var(--text-muted); font-weight: var(--weight-medium, 500); }
.abote-decision th, .abote-decision td { padding: var(--padding-xs, 5px) var(--padding-sm, 8px); vertical-align: top; }
.abote-decision .abote-amount { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
.abote-decision tfoot td { font-weight: var(--weight-semibold, 600); }
.abote-decision .abote-note { color: var(--text-muted); margin: var(--padding-xs, 5px) 0 0; }
.abote-decision ul { margin: 0; padding-left: var(--padding-lg, 20px); }
.abote-decision li + li { margin-top: var(--padding-xs, 5px); }
.abote-decision details > summary { cursor: pointer; color: var(--text-muted); margin-top: var(--padding-xs, 5px); }
.abote-decision .abote-group { margin-top: var(--padding-sm, 8px); }
.abote-decision .abote-group-title { font-weight: var(--weight-semibold, 600); }
.abote-decision pre { white-space: pre-wrap; word-break: break-word; }
`;

function e(value) {
	return frappe.utils.escape_html(value === null || value === undefined ? "" : String(value));
}

function add_style() {
	if (!document.getElementById(STYLE_ID)) {
		const style = document.createElement("style");
		style.id = STYLE_ID;
		style.textContent = STYLE;
		document.head.appendChild(style);
	}
}

function href_html(doctype, name) {
	return e(`/app/${frappe.router.slug(doctype)}/${encodeURIComponent(name)}`);
}

function link_html(link, text) {
	if (!link || !link.doctype || !link.name) {
		return e(text);
	}
	return `<a href="${href_html(link.doctype, link.name)}">${e(link.label || text || link.name)}</a>`;
}

function cell_html(cell) {
	return cell ? link_html(cell.link, cell.text) : "";
}

function cell_class_html(cell) {
	return cell && cell.amount ? ' class="abote-amount"' : "";
}

function rows_html(rows) {
	if (!rows || !rows.length) {
		return "";
	}
	const body_html = rows
		.map((row) => `<tr><th scope="row">${e(row.label)}</th><td${cell_class_html(row.value)}>${cell_html(row.value)}</td></tr>`)
		.join("");
	return `<table class="table table-sm table-bordered"><tbody>${body_html}</tbody></table>`;
}

function lines_html(voucher) {
	if (!voucher.lines || !voucher.lines.length) {
		return "";
	}
	const parties = voucher.lines.some((line) => line.party && line.party.text);
	const columns = [
		[__("Account"), false],
		[__("Debit"), true],
		[__("Credit"), true],
	].concat(parties ? [[__("Party"), false]] : []);
	const head_html = columns.map(([label, amount]) => `<th scope="col"${cell_class_html({ amount })}>${e(label)}</th>`).join("");
	const party_html = (line) => (parties ? `<td>${cell_html(line.party)}</td>` : "");
	const body_html = voucher.lines
		.map(
			(line) =>
				`<tr><td>${cell_html(line.account)}</td><td class="abote-amount">${cell_html(line.debit)}</td>` +
				`<td class="abote-amount">${cell_html(line.credit)}</td>${party_html(line)}</tr>`
		)
		.join("");
	const empty_html = parties ? "<td></td>" : "";
	const totals_html = voucher.totals
		? `<tfoot><tr><td>${e(__("Sum"))}</td><td class="abote-amount">${cell_html(voucher.totals.debit)}</td>` +
			`<td class="abote-amount">${cell_html(voucher.totals.credit)}</td>${empty_html}</tr></tfoot>`
		: "";
	return `<table class="table table-sm table-bordered"><thead><tr>${head_html}</tr></thead><tbody>${body_html}</tbody>${totals_html}</table>`;
}

function voucher_html(proposal) {
	if (!proposal.voucher) {
		return proposal.no_voucher ? `<p>${e(proposal.no_voucher)}</p>` : `<p class="abote-note">${e(__("Nothing is proposed."))}</p>`;
	}
	const voucher = proposal.voucher;
	const remark_html = voucher.remark ? `<p class="abote-note">${e(__("Remark"))}: ${e(voucher.remark)}</p>` : "";
	return `<p>${e(voucher.title)}</p>${rows_html(voucher.rows)}${lines_html(voucher)}${remark_html}`;
}

function document_html(view) {
	const unknown_html = view.document.unknown ? `<p class="abote-note">${e(view.document.unknown)}</p>` : "";
	const doctype_html = e(__(view.document.link.doctype));
	return `<p>${doctype_html} ${link_html(view.document.link, view.document.link.name)}</p>${rows_html(view.document.rows)}${unknown_html}`;
}

function list_html(items) {
	if (!items || !items.length) {
		return "";
	}
	const items_html = items.map((item) => `<li>${e(item)}</li>`).join("");
	return `<ul>${items_html}</ul>`;
}

function check_items_html(items) {
	const items_html = items
		.map((item) => `<li><span title="${e(item.name)}">${e(item.title)}</span>: ${e(item.text)}</li>`)
		.join("");
	return `<ul>${items_html}</ul>`;
}

function checks_html(checks) {
	const parts_html = [];
	if (checks.failed.length) {
		parts_html.push(`<div class="abote-group"><div class="abote-group-title">${e(__("Did not pass"))}</div>${check_items_html(checks.failed)}</div>`);
	}
	if (checks.not_evaluated.length) {
		parts_html.push(
			`<details class="abote-group"><summary>${e(__("Not evaluated, because no voucher was proposed: {0}", [checks.not_evaluated.length]))}</summary>${check_items_html(checks.not_evaluated)}</details>`
		);
	}
	if (checks.passed.length) {
		parts_html.push(`<details class="abote-group"><summary>${e(checks.passed_summary)}</summary>${check_items_html(checks.passed)}</details>`);
	}
	return parts_html.length ? parts_html.join("") : `<p class="abote-note">${e(__("No checks were run."))}</p>`;
}

function happened_link_html(item) {
	return item.link ? " " + link_html(item.link, item.link.name) : "";
}

function happened_html(items) {
	const entries_html = items.map((item) => `<li>${e(item.text)}${happened_link_html(item)}</li>`).join("");
	return `<ul>${entries_html}</ul>`;
}

function stored_rows(text) {
	let value = {};
	try {
		value = JSON.parse(text || "{}") || {};
	} catch (error) {
		return [];
	}
	const show = (item) => {
		if (item && typeof item === "object") {
			const tag = Object.keys(item)[0];
			return tag && tag.startsWith("$") ? item[tag] : JSON.stringify(item);
		}
		return item === null || item === undefined ? "" : String(item);
	};
	return Object.entries(value).map(([key, item]) => ({ label: key, value: { text: show(item) } }));
}

function technical_html(frm) {
	const facts_html = rows_html(stored_rows(frm.doc.facts));
	const preview_html = rows_html(stored_rows(frm.doc.preview));
	return (
		`<details><summary>${e(__("Technical details"))}</summary>` +
		`<h5 class="abote-group">${e(__("Facts Used"))}</h5>${facts_html}` +
		`<h5 class="abote-group">${e(__("Preview"))}</h5>${preview_html}` +
		`<h5 class="abote-group">${e(__("Reasons"))}</h5><pre>${e(frm.doc.reasons || "")}</pre>` +
		`<p class="abote-note">${e(__("Content Hash"))}: ${e(frm.doc.rule_hash || "")}<br>${e(__("Digest"))}: ${e(frm.doc.digest || "")}</p>` +
		`</details>`
	);
}

function section_html(title, body_html) {
	return body_html ? `<section><h5>${e(title)}</h5>${body_html}</section>` : "";
}

function presentation_html(frm, view) {
	const color = COLORS.includes(view.status.color) ? view.status.color : "gray";
	return (
		`<div class="abote-decision">` +
		`<div class="abote-head"><div><span class="indicator-pill ${e(color)}">${e(view.status.label)}</span></div>` +
		`<div class="abote-headline">${e(view.headline[0])}</div><div class="abote-proposed">${e(view.headline[1])}</div></div>` +
		`<div class="abote-columns">` +
		section_html(__("The document"), document_html(view)) +
		section_html(__("Proposed voucher"), voucher_html(view.proposal)) +
		`</div>` +
		section_html(__("Why"), list_html(view.proposal.why)) +
		section_html(__("Checks"), checks_html(view.checks)) +
		section_html(__("What happened"), happened_html(view.happened)) +
		technical_html(frm) +
		`</div>`
	);
}

function model_step_html(frm) {
	if (!frm.doc.prompt_template) {
		return "";
	}
	const facts_html = rows_html(stored_rows(frm.doc.facts_sent));
	return [
		`<h6>${e(__("Model Step"))}</h6>`,
		`<p>${e(frm.doc.prompt_template)} v${e(frm.doc.template_version || "")}, ${e(frm.doc.model || "")}: ${e(__(frm.doc.model_answer || ""))}</p>`,
		`<h6>${e(__("Facts Sent"))}</h6>`,
		facts_html,
		`<h6>${e(__("Raw Answer"))}</h6>`,
		`<pre>${e(frm.doc.raw_answer || "")}</pre>`,
	].join("");
}

function confirm_html(view) {
	const question_html = `<p>${e(__("Execute the proposed action?"))}</p>`;
	if (!view || !view.proposal.voucher) {
		return question_html;
	}
	return `<p>${e(view.headline[1])}</p>${voucher_html(view.proposal)}${question_html}`;
}

function parameter_html(item) {
	const help_html = item.text ? ": " + e(item.text) : "";
	return `<strong>${e(item.label)}</strong> (<code>${e(item.name)}</code>)${help_html}`;
}

function parameters_html(view) {
	const intro_html = e(__("The parameters of the action that replace those of the rule, as a JSON object."));
	if (!view || !view.parameters.length) {
		return intro_html;
	}
	const items_html = view.parameters.map((item) => `<li>${parameter_html(item)}</li>`).join("");
	return `${intro_html}<br>${e(__("The action takes:"))}<ul>${items_html}</ul>`;
}

function call(frm, method, args) {
	return frappe.call({ method: DECISIONS + "." + method, args: { decision: frm.doc.name, ...args } }).then(() => frm.reload_doc());
}

function ask(frm, method, title) {
	frappe.prompt(
		[{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 }],
		({ reason }) => call(frm, method, { reason }),
		title,
		__("Confirm")
	);
}

function show(frm) {
	const name = frm.doc.name;
	frm.automatisierungsbote_view = null;
	const shown = (message) => {
		if (frm.doc.name !== name) {
			return;
		}
		if (message) {
			frm.automatisierungsbote_view = message;
			add_style();
			frm.dashboard.add_section(presentation_html(frm, message));
		}
		const asked_html = model_step_html(frm);
		if (asked_html) {
			frm.dashboard.add_section(asked_html, __("Model Step"));
		}
		frm.dashboard.show();
	};
	frappe
		.call({ method: DECISIONS + ".presentation", args: { decision: name } })
		.then(({ message }) => shown(message), () => shown(null));
}

frappe.ui.form.on("Automation Decision", {
	refresh(frm) {
		frm.disable_save();
		show(frm);
		frm.add_custom_button(__("Verify"), () =>
			frappe.call(DECISIONS + ".verify", { decision: frm.doc.name }).then(({ message }) => {
				const items_html = message.problems.map((problem) => `<li>${e(problem.text)}</li>`).join("");
				frappe.msgprint({
					title: __("Verify"),
					indicator: message.valid ? "green" : "red",
					message: message.valid
						? e(__("The decision is as it was made: its digest and its fields match its canonical form."))
						: `<ul>${items_html}</ul>`,
				});
			})
		);
		if (!frappe.user.has_role("Automatisierungsbote Manager")) {
			return;
		}
		const open = frm.doc.mode === "Proposal" && !frm.doc.review && !frm.doc.executed;
		if (open && frm.doc.outcome === "Proposal" && frm.doc.preview && frm.doc.rule) {
			frm.add_custom_button(__("Confirm"), () =>
				frappe.confirm(confirm_html(frm.automatisierungsbote_view), () => call(frm, "confirm", {}))
			);
			frm.add_custom_button(__("Change"), () =>
				frappe.prompt(
					[
						{
							fieldname: "values",
							fieldtype: "Code",
							options: "JSON",
							label: __("Own Values"),
							description: parameters_html(frm.automatisierungsbote_view),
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
