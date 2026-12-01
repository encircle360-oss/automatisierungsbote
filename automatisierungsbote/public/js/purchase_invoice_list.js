// Upload Documents on the list of Purchase Invoices: the files chosen or dropped in the dialog go to the server in one
// request and are stored in the incoming folder of the company as one bundle.
(function () {
	const METHOD = "automatisierungsbote.documents_upload.upload_documents";
	const settings = (frappe.listview_settings["Purchase Invoice"] =
		frappe.listview_settings["Purchase Invoice"] || {});
	if (settings.automatisierungsbote_upload) {
		return;
	}
	settings.automatisierungsbote_upload = true;
	const previous = settings.onload;
	settings.onload = function (listview) {
		if (previous) {
			previous.call(this, listview);
		}
		listview.page.add_inner_button(__("Upload Documents"), open_upload);
	};

	function server_message(response) {
		try {
			const messages = JSON.parse(response._server_messages || "[]");
			return messages.map((message) => frappe.utils.escape_html(JSON.parse(message).message)).join("<br>");
		} catch (error) {
			return "";
		}
	}

	function open_upload() {
		let chosen = [];
		const input = $("<input type='file' multiple style='display: none'>");
		const zone = $("<div></div>").css({
			border: "2px dashed var(--border-color)",
			"border-radius": "var(--border-radius-md)",
			padding: "var(--padding-lg)",
			"text-align": "center",
		});
		const hint = $("<p></p>").text(__("Drop the files here or choose them."));
		const choose = $("<button type='button' class='btn btn-default btn-sm'></button>").text(__("Choose Files"));
		const listed = $("<p class='text-muted'></p>");
		zone.append(hint, choose, input, listed);

		const dialog = new frappe.ui.Dialog({
			title: __("Upload Documents"),
			fields: [
				{
					fieldname: "company",
					fieldtype: "Link",
					options: "Company",
					label: __("Company"),
					reqd: 1,
					default: frappe.defaults.get_user_default("Company"),
				},
				{ fieldname: "files", fieldtype: "HTML" },
			],
			primary_action_label: __("Upload"),
			primary_action: (values) => upload(values.company),
		});
		dialog.fields_dict.files.$wrapper.append(zone);

		function take(files) {
			chosen = chosen.concat(Array.from(files));
			listed.text(__("{0} files chosen", [chosen.length]));
		}
		choose.on("click", () => input.trigger("click"));
		input.on("change", () => take(input[0].files));
		zone.on("dragover", (event) => event.preventDefault());
		zone.on("drop", (event) => {
			event.preventDefault();
			take(event.originalEvent.dataTransfer.files);
		});

		function upload(company) {
			if (!chosen.length) {
				frappe.msgprint(__("Choose at least one file."));
				return;
			}
			const body = new FormData();
			body.append("company", company);
			chosen.forEach((file) => body.append("files", file, file.name));
			dialog.disable_primary_action();
			fetch("/api/method/" + METHOD, {
				method: "POST",
				headers: { "X-Frappe-CSRF-Token": frappe.csrf_token, Accept: "application/json" },
				credentials: "same-origin",
				body: body,
			})
				.then((response) => response.json().then((data) => ({ ok: response.ok, data: data })))
				.then(({ ok, data }) => {
					if (ok) {
						dialog.hide();
						frappe.show_alert({
							message: __("{0} documents uploaded.", [data.message.files.length]),
							indicator: "green",
						});
						return;
					}
					dialog.enable_primary_action();
					frappe.msgprint(server_message(data) || __("The upload failed."));
				})
				.catch(() => {
					dialog.enable_primary_action();
					frappe.msgprint(__("The upload failed."));
				});
		}
		dialog.show();
	}
})();
