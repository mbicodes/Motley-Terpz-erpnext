// Duplicate keeps dates and remarks.
//
// Frappe's Duplicate skips "no copy" fields, so posting_date / transaction_date
// fall back to today and remarks / user_remark come out blank. On transactions
// (submittable doctypes) we copy those fields from the source as well.
// Amend is untouched (it already copies everything).
(function () {
	if (!frappe.model || !frappe.model.copy_doc || frappe.model.copy_doc.__keep_dates) return;

	// Fields that must never be carried over: bank clearing and status stamps.
	const SKIP = new Set([
		"amendment_date",
		"clearance_date",
		"service_stop_date",
		"custom_released_on",
		"custom_pull_sheet_on",
		"custom_update_ack_on",
	]);
	const DATE_TYPES = new Set(["Date", "Datetime", "Time"]);
	const TEXT_RE = /(^|_)(remarks?|user_remark|description|notes?)$/;

	function is_transaction(doc, parent_doc) {
		const dt = parent_doc ? parent_doc.doctype : doc.doctype;
		const meta = frappe.get_meta(dt);
		return !!(meta && meta.is_submittable);
	}

	const original = frappe.model.copy_doc;
	const wrapped = function (doc, from_amend, parent_doc, parentfield) {
		const newdoc = original.apply(this, arguments);
		if (from_amend || !newdoc || !is_transaction(doc, parent_doc)) return newdoc;

		for (const key in doc) {
			if (SKIP.has(key) || doc[key] == null || doc[key] === "") continue;
			const df = frappe.meta.get_docfield(doc.doctype, key);
			if (!df || !cint(df.no_copy)) continue;
			if (DATE_TYPES.has(df.fieldtype) || TEXT_RE.test(key)) {
				newdoc[key] = doc[key];
			}
		}

		// Without "Edit Posting Date and Time" the server resets posting_date to today on save.
		if (!parent_doc && newdoc.posting_date && frappe.meta.get_docfield(doc.doctype, "set_posting_time")
			&& newdoc.posting_date !== frappe.datetime.get_today()) {
			newdoc.set_posting_time = 1;
		}
		// Payment Entry rebuilds remarks on save unless "Custom Remarks" is ticked.
		if (!parent_doc && newdoc.remarks && frappe.meta.get_docfield(doc.doctype, "custom_remarks")) {
			newdoc.custom_remarks = 1;
		}
		return newdoc;
	};
	wrapped.__keep_dates = true;
	frappe.model.copy_doc = wrapped;
})();
