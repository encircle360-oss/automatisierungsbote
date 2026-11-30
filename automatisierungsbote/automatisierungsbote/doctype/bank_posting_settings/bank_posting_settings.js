// The manager loads the starter rules of the accounting pack into the company as drafts in the mode Shadow.
//
// The two JSON fields, the own banks and the liabilities, show a summary and an editor in place of the code editor,
// which stays reachable with Show as JSON. The server reads, writes and checks the values; applying an editor only
// sets its field, and saving the settings validates them as always.
const SETTINGS = "automatisierungsbote.automatisierungsbote.doctype.bank_posting_settings.bank_posting_settings";
const EDITED = ["own_banks", "liabilities"];
const html = (text) => frappe.utils.escape_html(text == null ? "" : String(text));
const period_label = (period) => ({ month: __("Month"), quarter: __("Quarter") })[period] || period;

frappe.ui.form.on("Bank Posting Settings", {
	refresh(frm) {
		show_summaries(frm);
		if (frm.is_new() || !frappe.user.has_role("Automatisierungsbote Manager")) {
			return;
		}
		frm.add_custom_button(__("Load Starter Rules"), () => {
			frappe
				.call({
					method: `${SETTINGS}.load_starter_rules`,
					args: { company: frm.doc.company },
					freeze: true,
				})
				.then((response) => show_starter_rules(response.message));
		});
	},
	own_banks(frm) {
		show_summaries_later(frm);
	},
	liabilities(frm) {
		show_summaries_later(frm);
	},
});

function show_starter_rules(result) {
	const list = (keys) => keys.map((key) => frappe.utils.escape_html(key)).join(", ");
	const parts = [];
	if (result.loaded.length) {
		parts.push(__("Loaded as drafts in the mode Shadow: {0}", [list(result.loaded)]));
	}
	if (result.existing.length) {
		parts.push(__("Already there and left as they are: {0}", [list(result.existing)]));
	}
	if (result.missing.length) {
		const rows = result.missing.map(
			(item) =>
				`<li>${__("{0} needs {1}", [
					frappe.utils.escape_html(item.title),
					frappe.utils.escape_html(item.settings),
				])}</li>`
		);
		parts.push(`${__("Not loaded, because a setting is missing:")}<ul>${rows.join("")}</ul>`);
	}
	frappe.msgprint({
		title: __("Starter Rules"),
		message: parts.map((part) => `<p>${part}</p>`).join(""),
		indicator: result.missing.length ? "orange" : "green",
	});
}

function show_summaries_later(frm) {
	clearTimeout(frm.automation_summary_timer);
	frm.automation_summary_timer = setTimeout(() => show_summaries(frm), 400);
}

function show_summaries(frm) {
	frappe
		.call(`${SETTINGS}.editor_summary`, {
			own_banks: frm.doc.own_banks || null,
			liabilities: frm.doc.liabilities || null,
		})
		.then(({ message }) => {
			render_area(frm, "own_banks", message.own_banks, own_banks_lines, edit_own_banks);
			render_area(frm, "liabilities", message.liabilities, liability_lines, edit_liabilities);
		});
}

// The area above the code editor of a field: the summary, the button of the editor and Show as JSON.
function render_area(frm, fieldname, summary, lines, edit) {
	const field = frm.fields_dict[fieldname];
	if (!field || !field.$wrapper) {
		return;
	}
	let area = field.$wrapper.find(".automation-editor-area");
	if (!area.length) {
		area = $('<div class="automation-editor-area"></div>');
		field.$wrapper.find(".control-input-wrapper").before(area);
	}
	const readable = summary !== null && summary !== undefined;
	const content = readable
		? lines(summary)
		: [
				`<span class="text-danger">${html(
					__("{0} does not have the documented form; correct it as JSON.", [__(field.df.label)])
				)}</span>`,
		  ];
	area.html(`
		<div class="automation-summary" style="margin-bottom: var(--margin-sm); color: var(--text-color);">
			${content.map((line) => `<div>${line}</div>`).join("")}
		</div>
		<div class="automation-buttons" style="margin-bottom: var(--margin-sm);"></div>
	`);
	const buttons = area.find(".automation-buttons");
	const editable = frm.has_perm("write") && readable;
	if (editable) {
		$(`<button type="button" class="btn btn-xs btn-default">${html(__("Edit"))}</button>`)
			.on("click", () => edit(frm))
			.appendTo(buttons);
	}
	const raw = field.$wrapper.find(".control-input-wrapper");
	const shown = !readable || Boolean(field.automation_json_shown);
	raw.toggle(shown);
	$(
		`<button type="button" class="btn btn-xs btn-link" aria-expanded="${shown}">${html(
			shown ? __("Hide JSON") : __("Show as JSON")
		)}</button>`
	)
		.on("click", () => {
			field.automation_json_shown = !shown;
			render_area(frm, fieldname, summary, lines, edit);
			field.editor?.resize?.();
		})
		.appendTo(buttons)
		.toggle(readable);
}

function own_banks_lines(summary) {
	if (!summary.length) {
		return [`<span class="text-muted">${html(__("No own bank is set."))}</span>`];
	}
	return summary.map((item) => {
		const parts = [...item.names, ...item.ibans].map(html).join(" · ");
		return `<strong>${html(item.bank_account)}</strong>: ${parts || html(__("nothing"))}`;
	});
}

function liability_lines(summary) {
	if (!summary.accounts.length && !summary.payees.length) {
		return [`<span class="text-muted">${html(__("No liability account is set."))}</span>`];
	}
	const accounts = summary.accounts.map(
		(item) =>
			`<strong>${html(item.role_label)}</strong>: ${html(item.account)} (${html(
				period_label(item.period)
			)})`
	);
	const payees = summary.payees.map((item, index) => {
		const parts = [
			html(item.role_labels.join(", ")),
			html(__("IBANs: {0}", [item.ibans])),
			html(__("Creditor IDs: {0}", [item.creditor_ids])),
		];
		if (item.party) {
			parts.push(html(__("Party: {0}", [item.party])));
		}
		return `<strong>${html(__("Payee {0}", [index + 1]))}</strong>: ${parts.join(" · ")}`;
	});
	return [...accounts, ...payees];
}

function show_problems(dialog, problems) {
	const area = dialog.fields_dict.problems.$wrapper;
	if (!problems.length) {
		area.empty();
		return;
	}
	area.html(
		`<div class="alert alert-danger" role="alert"><ul style="margin: 0; padding-left: var(--padding-md);">${problems
			.map((problem) => `<li>${html(problem)}</li>`)
			.join("")}</ul></div>`
	);
	dialog.$wrapper.scrollTop(0);
}

// Applying asks the server for the value and its problems; with problems the dialog stays open and the form is
// unchanged, without them the field is set and the dialog closes.
function apply(frm, dialog, fieldname, method, args) {
	frappe.call({ method, args, freeze: true }).then(({ message }) => {
		show_problems(dialog, message.problems);
		if (message.problems.length) {
			return;
		}
		frm.set_value(fieldname, message.value || null);
		dialog.hide();
	});
}

// A text area of the editor as tall as its lines and one more, between two and six lines.
function compact_height(text) {
	const lines = (text || "").split("\n").length + 1;
	return `${Math.min(6, Math.max(2, lines)) * 1.6}em`;
}

function edit_own_banks(frm) {
	frappe
		.call(`${SETTINGS}.own_banks_editor`, { company: frm.doc.company, own_banks: frm.doc.own_banks || null })
		.then(({ message }) => {
			const rows = message.rows;
			if (!rows) {
				return;
			}
			const fields = [{ fieldtype: "HTML", fieldname: "problems" }];
			if (!rows.length) {
				fields.push({
					fieldtype: "HTML",
					options: `<p class="text-muted">${html(__("The company has no company Bank Account yet."))}</p>`,
				});
			}
			rows.forEach((row, index) => {
				fields.push(
					{
						fieldtype: "Section Break",
						label: html(row.bank_account),
						description: row.of_company
							? ""
							: html(
									__(
										"This is not a company Bank Account of the company; empty both fields to remove it."
									)
							  ),
					},
					{
						fieldtype: "Small Text",
						fieldname: `names_${index}`,
						label: __("Names of the Bank"),
						default: row.names,
						max_height: compact_height(row.names),
						description: html(
							__("How the bank appears as the counterparty of its fees and interest, one per line.")
						),
					},
					{ fieldtype: "Column Break" },
					{
						fieldtype: "Small Text",
						fieldname: `ibans_${index}`,
						label: __("IBANs of the Bank"),
						default: row.ibans,
						max_height: compact_height(row.ibans),
						description: html(__("One per line.")),
					}
				);
			});
			const dialog = new frappe.ui.Dialog({
				title: __("Own Banks of the Bank Accounts"),
				size: "large",
				fields,
				primary_action_label: __("Apply"),
				primary_action() {
					const values = dialog.get_values(true) || {};
					const edited = rows.map((row, index) => ({
						bank_account: row.bank_account,
						names: values[`names_${index}`] || "",
						ibans: values[`ibans_${index}`] || "",
					}));
					apply(frm, dialog, "own_banks", `${SETTINGS}.apply_own_banks`, {
						company: frm.doc.company,
						rows: JSON.stringify(edited),
					});
				},
			});
			dialog.show();
		});
}

function edit_liabilities(frm) {
	frappe
		.call(`${SETTINGS}.liabilities_editor`, { liabilities: frm.doc.liabilities || null })
		.then(({ message }) => {
			if (!message.rows) {
				return;
			}
			const labels = Object.fromEntries(message.roles.map((role) => [role.value, role.label]));
			// The table holds the label of a role; the server writes it as the role, and a role of its own as typed.
			const roles_of = Object.fromEntries(message.roles.map((role) => [role.label, role.value]));
			const payees = message.rows.payees.map((payee) => ({ ...payee }));
			const dialog = new frappe.ui.Dialog({
				title: __("Liability Accounts and Payees"),
				size: "extra-large",
				fields: [
					{ fieldtype: "HTML", fieldname: "problems" },
					{
						fieldtype: "Section Break",
						label: __("Liability Accounts"),
						description: html(
							__(
								"One row per role: the liability account its liabilities are posted to, and whether they are counted per month or per quarter."
							)
						),
					},
					{
						fieldtype: "Table",
						fieldname: "accounts",
						label: __("Liability Accounts"),
						cannot_add_rows: false,
						in_place_edit: true,
						data: message.rows.accounts.map((row) => ({ ...row })),
						fields: [
							{
								fieldtype: "Autocomplete",
								fieldname: "role",
								label: __("Role"),
								options: message.roles.map((role) => role.label),
								in_list_view: 1,
								columns: 3,
							},
							{
								fieldtype: "Link",
								fieldname: "account",
								label: __("Liability Account"),
								options: "Account",
								in_list_view: 1,
								columns: 5,
								get_query: () => ({
									query: `${SETTINGS}.liability_accounts`,
									filters: { company: frm.doc.company },
								}),
							},
							{
								fieldtype: "Select",
								fieldname: "period",
								label: __("Period"),
								options: message.periods.map((period) => ({
									value: period,
									label: period_label(period),
								})),
								default: "month",
								in_list_view: 1,
								columns: 2,
							},
						],
					},
					{
						fieldtype: "Section Break",
						label: __("Payees"),
						description: html(
							__(
								"Who is paid for the liabilities: an authority, a fund or an employee, recognised by an IBAN or a creditor ID."
							)
						),
					},
					{ fieldtype: "HTML", fieldname: "payees" },
				],
				primary_action_label: __("Apply"),
				primary_action() {
					const accounts = (dialog.get_value("accounts") || []).map((row) => ({
						role: row.role || "",
						account: row.account || "",
						period: row.period || "month",
					}));
					apply(frm, dialog, "liabilities", `${SETTINGS}.apply_liabilities`, {
						company: frm.doc.company,
						accounts: JSON.stringify(accounts),
						payees: JSON.stringify(payees),
					});
				},
			});
			const roles_with_accounts = () =>
				(dialog.get_value("accounts") || []).map((row) => roles_of[row.role] || row.role).filter(Boolean);
			const render_payees = () =>
				render_payee_list(dialog, payees, labels, (index) =>
					edit_payee(payees, index, roles_with_accounts(), labels, render_payees)
				);
			render_payees();
			dialog.show();
		});
}

function render_payee_list(dialog, payees, labels, edit) {
	const area = dialog.fields_dict.payees.$wrapper;
	const lines = (text) => (text || "").split("\n").filter((line) => line.trim()).length;
	const rows = payees.map(
		(payee, index) => `
		<tr>
			<td>${html(payee.roles.map((role) => labels[role] || role).join(", "))}</td>
			<td>${lines(payee.ibans)}</td>
			<td>${lines(payee.creditor_ids)}</td>
			<td>${html(payee.party)}</td>
			<td class="text-right">
				<button type="button" class="btn btn-xs btn-default" data-edit="${index}">${html(__("Edit"))}</button>
				<button type="button" class="btn btn-xs btn-default" data-remove="${index}">${html(
					__("Remove")
				)}</button>
			</td>
		</tr>`
	);
	area.html(`
		<table class="table table-bordered" style="margin-bottom: var(--margin-sm);">
			<thead>
				<tr>
					<th scope="col">${html(__("Roles"))}</th>
					<th scope="col">${html(__("IBANs"))}</th>
					<th scope="col">${html(__("Creditor IDs"))}</th>
					<th scope="col">${html(__("Party"))}</th>
					<th scope="col"><span class="sr-only">${html(__("Actions"))}</span></th>
				</tr>
			</thead>
			<tbody>${
				rows.join("") ||
				`<tr><td colspan="5" class="text-muted">${html(__("No payee is set."))}</td></tr>`
			}</tbody>
		</table>
		<button type="button" class="btn btn-xs btn-default" data-add="1">${html(__("Add Payee"))}</button>
	`);
	area.find("[data-edit]").on("click", (event) => edit(Number(event.currentTarget.dataset.edit)));
	area.find("[data-remove]").on("click", (event) => {
		payees.splice(Number(event.currentTarget.dataset.remove), 1);
		render_payee_list(dialog, payees, labels, edit);
	});
	area.find("[data-add]").on("click", () => edit(payees.length));
}

function edit_payee(payees, index, roles, labels, done) {
	const payee = payees[index] || { roles: [], ibans: "", creditor_ids: "", party: "" };
	const offered = [...new Set([...roles, ...payee.roles])];
	const no_roles = offered.length
		? ""
		: `<p class="text-muted">${html(__("Enter a liability account with its role first."))}</p>`;
	const dialog = new frappe.ui.Dialog({
		title: index < payees.length ? __("Payee {0}", [index + 1]) : __("New Payee"),
		fields: [
			{
				fieldtype: "HTML",
				options: `<p class="text-muted">${html(
					__("A payee needs at least one role with a liability account, and an IBAN or a creditor ID.")
				)}</p>${no_roles}`,
			},
			{
				fieldtype: "MultiCheck",
				fieldname: "roles",
				label: __("Roles"),
				options: offered.map((role) => ({
					label: html(labels[role] || role),
					value: role,
					checked: payee.roles.includes(role),
				})),
				columns: 2,
			},
			{
				fieldtype: "Small Text",
				fieldname: "ibans",
				label: __("IBANs"),
				default: payee.ibans,
				description: html(__("One per line.")),
			},
			{
				fieldtype: "Small Text",
				fieldname: "creditor_ids",
				label: __("Creditor IDs"),
				default: payee.creditor_ids,
				description: html(__("One per line.")),
			},
			{
				fieldtype: "Data",
				fieldname: "party",
				label: __("Party"),
				default: payee.party,
				description: html(
					__(
						"Only for a payee who is a party on the ledger of the liability account, such as the employee for net wages: the party as it stands there. Empty for an authority or a fund."
					)
				),
			},
		],
		primary_action_label: __("Apply"),
		primary_action() {
			const values = dialog.get_values(true) || {};
			payees[index] = {
				roles: values.roles || [],
				ibans: values.ibans || "",
				creditor_ids: values.creditor_ids || "",
				party: values.party || "",
			};
			dialog.hide();
			done();
		},
	});
	dialog.show();
}
