frappe.query_reports["Batch Yield Report"] = {
	filters: [
		{ fieldname: "project", label: __("Batch (Project)"), fieldtype: "Link", options: "Project", reqd: 1 },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (!data) return value;
		const low = { ff_to_bubble: "low_bubble", bubble_to_rosin: "low_rosin", ff_to_rosin: "low_overall" }[column.fieldname];
		if (low && data[low]) value = `<span style="color:#c0262d;font-weight:600">${value}</span>`;
		if (column.fieldname === "strain" && data.low) value = `<span style="color:#c0262d">${value}</span>`;
		if (data.is_total) value = `<b>${value}</b>`;
		return value;
	},
	onload(report) {
		report.page.add_inner_button(__("PDF"), () => {
			const p = report.get_filter_value("project");
			if (p) window.open(`/api/method/cannabis_management.api.batch_report.download_batch_report?fmt=pdf&project=${encodeURIComponent(p)}`);
		});
		report.page.add_inner_button(__("Excel"), () => {
			const p = report.get_filter_value("project");
			if (p) window.open(`/api/method/cannabis_management.api.batch_report.download_batch_report?fmt=xlsx&project=${encodeURIComponent(p)}`);
		});
	},
};
