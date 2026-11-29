// The form of a rule. The fields Trigger, Action, Prompt Template and Fact offer what the packs declare, a condition
// shows the label of its fact, and the state and mode change only by the buttons, each asking for a reason.
const RULES = "automatisierungsbote.rules";
const STATE_COLOURS = { Draft: "red", Released: "green", Suspended: "orange", Retired: "gray" };

function load_options(frm) {
	return frappe
		.call(`${RULES}.rule_options`, { trigger: frm.doc.rule_trigger || null, action: frm.doc.action || null })
		.then(({ message }) => {
			frm.rule_options = message;
			frm.set_df_property("rule_trigger", "options", message.triggers);
			frm.set_df_property("action", "options", message.actions);
			frm.set_df_property("prompt_template", "options", message.templates);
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

frappe.ui.form.on("Automation Rule", {
	onload(frm) {
		load_options(frm);
	},
	rule_trigger(frm) {
		load_options(frm);
	},
	action(frm) {
		load_options(frm);
	},
	refresh(frm) {
		frm.toggle_enable("mode", frm.is_new());
		if (frm.is_new()) {
			return;
		}
		const state = frm.doc.state;
		frm.page.set_indicator(__(state), STATE_COLOURS[state] || "gray");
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
