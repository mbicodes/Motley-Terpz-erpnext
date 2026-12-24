"""DocType Bank Transfer is now Inter Bank Transaction."""

import frappe

OLD, NEW = "Bank Transfer", "Inter Bank Transaction"


def execute():
	if not frappe.db.exists("DocType", OLD) or frappe.db.exists("DocType", NEW):
		return
	# the files in the app are already renamed: in_patch keeps rename_doc off them,
	# in_migrate stops developer mode from writing the linked doctypes back with the old names
	flags = frappe.flags
	was = flags.in_patch, flags.in_migrate
	flags.in_patch = flags.in_migrate = True
	try:
		frappe.rename_doc("DocType", OLD, NEW, force=True)
	finally:
		flags.in_patch, flags.in_migrate = was
	for bank in ("7008", "1115", "0521", "6502"):
		doctype = f"Bank {bank} Tracking"
		if frappe.db.table_exists(doctype):
			frappe.db.sql(f"update `tab{doctype}` set transaction_type=%s where transaction_type=%s", (NEW, OLD))
