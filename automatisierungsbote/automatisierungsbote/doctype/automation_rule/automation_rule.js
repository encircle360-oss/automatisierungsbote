// The form of a rule. The fields Trigger, Action, Prompt Template and Fact offer what the packs declare, a condition
// shows the label of its fact, and the state and mode change only by the buttons, each asking for a reason. The model
// step can be chosen only while the settings of the company allow model steps; choosing a template sets its version.
// The parameters show as a table of what the action declares, edited in a dialog with a control for each; the code
// editor stays reachable with Show as JSON. The server reads and writes the values, and applying the dialog only sets
// the field, which saving the rule validates as always.
const RULES = "automatisierungsbote.rules";
const html = (text) => frappe.utils.escape_html(text == null ? "" : String(text));
const STATE_COLOURS = { Draft: "red", Released: "green", Suspended: "orange", Retired: "gray" };

const MODEL_STEP = ["prompt_template", "template_version", "answer_as"];

function show_model_step(frm) {
	const options = frm.rule_options;
	if (!options) {
		return;
	}
	const draft = frm.doc.docstatus === 0;
	const allowed = options.model_steps || Boolean(frm.doc.prompt_template);
	for (const field of MODEL_STEP) {
		frm.toggle_enable(field, draft && allowed && field !== "template_version");
	}
	frm.set_df_property(
		"model_step_section",
		"description",
		options.model_steps ? "" : __("The settings of the company do not allow model steps.")
	);
	const template = options.templates.find((item) => item.value === frm.doc.prompt_template);
	frm.set_df_property(
		"template_version",
		"description",
		template ? __("The pack declares version {0} of this template.", [template.version]) : ""
	);
}

function load_options(frm) {
	return frappe
		.call(`${RULES}.rule_options`, {
			trigger: frm.doc.rule_trigger || null,
			action: frm.doc.action || null,
			company: frm.doc.company || null,
			template: frm.doc.prompt_template || null,
			answer_as: frm.doc.answer_as || null,
		})
		.then(({ message }) => {
			frm.rule_options = message;
			frm.set_df_property("rule_trigger", "options", message.triggers);
			frm.set_df_property("action", "options", message.actions);
			frm.set_df_property("prompt_template", "options", message.templates);
			show_model_step(frm);
			const labels = Object.fromEntries(message.facts.map((fact) => [fact.value, fact.label]));
			frm.fields_dict.conditions.grid.update_docfield_property("fact", "options", message.facts);
			const docfield = frappe.meta.docfield_map["Automation Rule Condition"]?.fact;
			if (docfield) {
				docfield.formatter = (value) => (value && labels[value] ? frappe.utils.escape_html(labels[value]) : value);
			}
			frm.refresh_field("conditions");
		});
}

function ask_for_reason(title, action) {
	frappe.prompt(
		[{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 }],
		({ reason }) => action(reason),
		title,
		__("Confirm")
	);
}

function change_state(frm, change, title) {
	const run = (reason) =>
		frappe.call(`${RULES}.change_state`, { rule: frm.doc.name, change, reason }).then(() => frm.reload_doc());
	if (change === "discard") {
		frappe.confirm(__("Discard this draft? It is kept as a retired version."), () => run(""));
	} else {
		ask_for_reason(title, run);
	}
}

function change_mode(frm) {
	const modes = ["Off", "Shadow", "Proposal", "Automatic"].filter((mode) => mode !== frm.doc.mode);
	frappe.prompt(
		[
			{
				fieldname: "mode",
				fieldtype: "Select",
				label: __("New Mode"),
				options: modes.map((mode) => ({ value: mode, label: __(mode) })),
				reqd: 1,
			},
			{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 },
		],
		({ mode, reason }) =>
			frappe
				.call(`${RULES}.change_mode`, { rule: frm.doc.name, mode, reason })
				.then(() => frm.reload_doc()),
		__("Change Mode"),
		__("Change Mode")
	);
}

function show_gate(frm) {
	frappe.call(`${RULES}.gate`, { rule: frm.doc.name }).then(({ message }) => {
		const reasons = message.reasons.map((reason) => `<li>${frappe.utils.escape_html(reason.text)}</li>`).join("");
		frappe.msgprint({
			title: __("Hit-Rate Gate"),
			indicator: message.passed ? "green" : "orange",
			message: `<p>${frappe.utils.escape_html(message.summary)}</p>${reasons ? `<ul>${reasons}</ul>` : ""}`,
		});
	});
}

function show_parameters_later(frm) {
	clearTimeout(frm.automation_parameters_timer);
	frm.automation_parameters_timer = setTimeout(() => show_parameters(frm), 400);
}

function show_parameters(frm) {
	frappe
		.call(`${RULES}.parameter_form`, { action: frm.doc.action || null, parameters: frm.doc.parameters || null })
		.then(({ message }) => render_parameters(frm, message));
}

function shown_value(parameter, value) {
	if (parameter.type === "check") {
		return html(value ? __("Yes") : __("No"));
	}
	if (value === "" || value == null) {
		return `<span class="text-muted">${html(__("not set"))}</span>`;
	}
	return html(value).replace(/\n/g, "<br>");
}

// The table of the parameters above the code editor of the field, with Edit Parameters on a draft.
function render_parameters(frm, form) {
	const field = frm.fields_dict.parameters;
	if (!field || !field.$wrapper) {
		return;
	}
	let area = field.$wrapper.find(".automation-editor-area");
	if (!area.length) {
		area = $('<div class="automation-editor-area"></div>');
		field.$wrapper.find(".control-input-wrapper").before(area);
	}
	const readable = form.values !== null;
	let content = "";
	if (!readable) {
		content = `<p class="text-danger">${html(form.problem)}</p>`;
	} else if (form.parameters.length || form.other) {
		const rows = form.parameters.map(
			(parameter) =>
				`<tr><th scope="row" style="width: 40%; font-weight: var(--weight-medium);">${html(
					parameter.label
				)}</th><td>${shown_value(parameter, form.values[parameter.key])}</td></tr>`
		);
		if (form.other) {
			rows.push(
				`<tr><th scope="row" style="font-weight: var(--weight-medium);">${html(
					__("Other Parameters")
				)}</th><td><pre style="margin: 0; white-space: pre-wrap; background: none; padding: 0; color: var(--text-color);">${html(
					form.other
				)}</pre></td></tr>`
			);
		}
		content = `<table class="table table-bordered" style="margin-bottom: var(--margin-sm);"><tbody>${rows.join(
			""
		)}</tbody></table>`;
	} else {
		content = `<p class="text-muted">${html(__("The action declares no parameters, and the rule gives none."))}</p>`;
	}
	area.html(`${content}<div class="automation-buttons" style="margin-bottom: var(--margin-sm);"></div>`);
	const buttons = area.find(".automation-buttons");
	if (readable && frm.doc.docstatus === 0 && frm.has_perm("write")) {
		$(`<button type="button" class="btn btn-xs btn-default">${html(__("Edit Parameters"))}</button>`)
			.on("click", () => edit_parameters(frm, form))
			.appendTo(buttons);
	}
	const raw = field.$wrapper.find(".control-input-wrapper");
	const shown = !readable || Boolean(field.automation_json_shown);
	raw.toggle(shown);
	if (readable) {
		$(
			`<button type="button" class="btn btn-xs btn-link" aria-expanded="${shown}">${html(
				shown ? __("Hide JSON") : __("Show as JSON")
			)}</button>`
		)
			.on("click", () => {
				field.automation_json_shown = !shown;
				render_parameters(frm, form);
				field.editor?.resize?.();
			})
			.appendTo(buttons);
	}
}

function parameter_field(parameter, value) {
	const help = [parameter.help];
	if (parameter.type === "number") {
		help.push(__("An exact number such as 100.50, without thousands separators."));
	}
	if (parameter.type === "lines") {
		help.push(__("One per line."));
	}
	if (parameter.placeholders.length) {
		help.push(__("Placeholders: {0}", [parameter.placeholders.join(", ")]));
	}
	const field = {
		fieldname: parameter.key,
		label: html(parameter.label),
		description: html(help.filter(Boolean).join(" ")),
	};
	if (parameter.type === "check") {
		return { ...field, fieldtype: "Check", default: value ? 1 : 0 };
	}
	if (parameter.type === "number") {
		return { ...field, fieldtype: "Data", default: value };
	}
	return { ...field, fieldtype: "Small Text", default: value };
}

function edit_parameters(frm, form) {
	const dialog = new frappe.ui.Dialog({
		title: __("Parameters of the Action"),
		size: "large",
		fields: [
			{ fieldtype: "HTML", fieldname: "problems" },
			...form.parameters.map((parameter) => parameter_field(parameter, form.values[parameter.key])),
			{
				fieldtype: "Section Break",
				label: __("Other Parameters"),
				collapsible: 1,
				collapsible_depends_on: form.other ? "eval:true" : "",
			},
			{
				fieldtype: "Code",
				fieldname: "other",
				label: __("Other Parameters"),
				options: "JSON",
				default: form.other,
				description: html(
					__("Parameters the action does not declare, as a JSON object; they are kept as they are.")
				),
			},
		],
		primary_action_label: __("Apply"),
		primary_action() {
			const values = dialog.get_values(true) || {};
			const controls = Object.fromEntries(
				form.parameters.map((parameter) => [parameter.key, values[parameter.key] ?? ""])
			);
			frappe
				.call({
					method: `${RULES}.parameters_from_form`,
					args: {
						action: frm.doc.action || null,
						values: JSON.stringify(controls),
						other: values.other || "",
					},
					freeze: true,
				})
				.then(({ message }) => {
					const area = dialog.fields_dict.problems.$wrapper;
					if (message.problems.length) {
						area.html(
							`<div class="alert alert-danger" role="alert"><ul style="margin: 0; padding-left: var(--padding-md);">${message.problems
								.map((problem) => `<li>${html(problem)}</li>`)
								.join("")}</ul></div>`
						);
						dialog.$wrapper.scrollTop(0);
						return;
					}
					frm.set_value("parameters", message.parameters);
					dialog.hide();
				});
		},
	});
	dialog.show();
}

// The print view of the format Rule Sheet in a tab of its own; the print button of the form offers it too.
function open_rule_sheet(frm) {
	const query = new URLSearchParams({
		doctype: frm.doctype,
		name: frm.doc.name,
		format: "Rule Sheet",
		no_letterhead: 1,
	});
	window.open(`/printview?${query.toString()}`, "_blank", "noopener");
}

// A draft made from a decision carries notes from the server: what is only a suggestion and what is still to choose.
function show_draft_notes(frm) {
	const notes = (frappe.automatisierungsbote_rule_notes || {})[frm.doc.name];
	if (notes && notes.length) {
		frm.set_intro(notes.map((note) => html(note)).join("<br>"), "blue");
	}
}

frappe.ui.form.on("Automation Rule", {
	onload(frm) {
		load_options(frm);
	},
	rule_trigger(frm) {
		load_options(frm);
	},
	action(frm) {
		load_options(frm);
		show_parameters(frm);
	},
	parameters(frm) {
		show_parameters_later(frm);
	},
	company(frm) {
		load_options(frm);
	},
	prompt_template(frm) {
		const template = (frm.rule_options?.templates || []).find((item) => item.value === frm.doc.prompt_template);
		frm.set_value("template_version", template ? template.version : 0);
		load_options(frm);
	},
	answer_as(frm) {
		load_options(frm);
	},
	refresh(frm) {
		show_model_step(frm);
		show_parameters(frm);
		frm.toggle_enable("mode", frm.is_new());
		if (frm.is_new()) {
			show_draft_notes(frm);
			return;
		}
		const state = frm.doc.state;
		frm.page.set_indicator(__(state), STATE_COLOURS[state] || "gray");
		frm.add_custom_button(__("Rule Sheet"), () => open_rule_sheet(frm));
		const actions = __("Actions");
		if (frm.doc.docstatus === 0 && state === "Draft") {
			frm.add_custom_button(__("Discard"), () => change_state(frm, "discard", __("Discard")), actions);
		}
		if (frm.doc.docstatus === 1 && state === "Released") {
			frm.add_custom_button(__("Suspend"), () => change_state(frm, "suspend", __("Suspend")), actions);
		}
		if (frm.doc.docstatus === 1 && state === "Suspended") {
			frm.add_custom_button(__("Resume"), () => change_state(frm, "resume", __("Resume")), actions);
		}
		if (frm.doc.docstatus === 1 && state !== "Retired") {
			frm.add_custom_button(__("Retire"), () => change_state(frm, "retire", __("Retire")), actions);
		}
		if (state !== "Retired") {
			frm.add_custom_button(__("Change Mode"), () => change_mode(frm), actions);
		}
		if (frm.doc.docstatus === 1) {
			frm.add_custom_button(__("Hit-Rate Gate"), () => show_gate(frm), actions);
			frm.add_custom_button(__("New Version"), () =>
				frappe
					.call(`${RULES}.amend`, { rule: frm.doc.name })
					.then(({ message }) => frappe.set_route("Form", "Automation Rule", message))
			);
		}
	},
});
