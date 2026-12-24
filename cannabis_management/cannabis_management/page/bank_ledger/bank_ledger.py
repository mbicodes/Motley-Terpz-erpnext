# Copyright (c) 2026, alltechvirtual.com and contributors
"""Bank Tracking (route bank-ledger): the submitted entries of the four bank doctypes, like Cash Tracking.
Nothing here reads or posts accounting entries."""
import frappe
from frappe import _
from frappe.utils import cint

from cannabis_management.cash_management.bank_tracking import (
	BANKS,
	ENTRY_ROLES,
	PROCESS_ROLES,
	VIEW_ROLES,
	has_role,
	processed_values,
)


@frappe.whitelist()
def get_entries():
	if not has_role(VIEW_ROLES):
		frappe.throw(_("You are not permitted to use this page."), frappe.PermissionError)
	rows = []
	for bank, doctype in BANKS.items():
		for r in frappe.get_all(
			doctype,
			filters={"docstatus": 1},
			fields=["name", "transaction_date as date", "entered_by", "transaction_type as type",
				"transaction_notes as notes", "business", "invoice_number as sales_order",
				"money_in", "money_out", "processed", "processed_by", "processed_on", "creation"],
		):
			rows.append(r.update({"bank": bank, "status": "Submitted"}))
	names = {u: frappe.utils.get_fullname(u) for u in {r.entered_by for r in rows}}
	for r in rows:
		r.user = names[r.entered_by]
	rows.sort(key=lambda r: (r.date, r.creation), reverse=True)
	return {
		"rows": rows,
		"banks": list(BANKS.items()),
		"can_create": has_role(ENTRY_ROLES),
		"can_process": has_role(PROCESS_ROLES),
	}


@frappe.whitelist(methods=["POST"])
def set_processed(bank, name, processed):
	if not has_role(PROCESS_ROLES):
		frappe.throw(_("Only the finance team can mark an entry as processed."), frappe.PermissionError)
	doctype = BANKS.get(bank)
	if not doctype or frappe.db.get_value(doctype, name, "docstatus") != 1:
		frappe.throw(_("Submitted entry {0} was not found.").format(frappe.utils.escape_html(name)))
	values = processed_values(cint(processed))
	frappe.db.set_value(doctype, name, values, update_modified=False)
	return values
