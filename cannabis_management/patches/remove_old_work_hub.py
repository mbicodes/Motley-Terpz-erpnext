"""Remove the old Work Hub (Work Management module).

Work Hub now lives in its own app, motley_ops, at /workhub. The old desk page
/app/work-hub and its doctypes were never used for real work: on Live all its
doctypes were empty except the "Default" Work Status Template.

Removes, in this order:
- the Task custom fields it added (custom_work_* plus the board status, logged
  minutes, sort order and checklist fields) and their columns;
- the "Work Hub: Task due tomorrow" notification;
- the Work Hub User / Work Hub Admin roles, with their user grants and Task
  permission rows;
- the work-hub page;
- the 10 doctypes, their tables and the "Deleted" comments left on them;
- the Work Management module, its scheduled jobs and the work_hub_open default.

Every name is listed exactly: Work Order shares the "Work " prefix and must
not be touched. Safe to run again.
"""

import frappe

MODULE = "Work Management"
PAGE = "work-hub"
NOTIFICATION = "Work Hub: Task due tomorrow"
ROLES = ("Work Hub User", "Work Hub Admin")

# child tables last: a parent's Table field must go before the table it uses
DOCTYPES = (
	"Work Time Log",
	"Work List",
	"Work Folder",
	"Work Space",
	"Work List Template",
	"Work Status Template",
	"Work Space Member",
	"Work Status Row",
	"Work List Template Task",
	"Work Checklist Item",
)

TASK_FIELDS = (
	"custom_work_hub_section",
	"custom_work_list",
	"custom_work_space",
	"custom_work_folder",
	"custom_work_hub_cb",
	"custom_board_status",
	"custom_logged_minutes",
	"custom_sort_order",
	"custom_checklist_section",
	"custom_checklist",
)


def execute():
	remove_task_fields()

	if frappe.db.exists("Notification", NOTIFICATION):
		frappe.delete_doc("Notification", NOTIFICATION, force=True, ignore_permissions=True)

	remove_roles()

	if frappe.db.exists("Page", PAGE):
		frappe.delete_doc("Page", PAGE, force=True, ignore_permissions=True)

	for doctype in DOCTYPES:
		if frappe.db.exists("DocType", doctype):
			frappe.delete_doc("DocType", doctype, force=True, ignore_permissions=True, ignore_missing=True)
		frappe.db.sql_ddl(f"drop table if exists `tab{doctype}`")
	frappe.db.delete("Comment", {"reference_doctype": ["in", DOCTYPES]})

	frappe.db.delete("Scheduled Job Type", {"method": ["like", "cannabis_management.work_management.%"]})
	if frappe.db.exists("Module Def", MODULE):
		frappe.delete_doc("Module Def", MODULE, force=True, ignore_permissions=True)
	frappe.db.set_default("work_hub_open", None)

	frappe.clear_cache(doctype="Task")
	frappe.db.commit()


def remove_task_fields():
	for fieldname in TASK_FIELDS:
		name = frappe.db.get_value("Custom Field", {"dt": "Task", "fieldname": fieldname})
		if name:
			frappe.delete_doc("Custom Field", name, force=True, ignore_permissions=True)
	frappe.db.delete("Property Setter", {"doc_type": "Task", "field_name": ["in", TASK_FIELDS]})
	columns = set(frappe.db.get_table_columns("Task"))
	drop = [f for f in TASK_FIELDS if f in columns]
	if drop:
		frappe.db.sql_ddl("alter table `tabTask` " + ", ".join(f"drop column `{f}`" for f in drop))


def remove_roles():
	frappe.db.delete("Has Role", {"role": ["in", ROLES]})
	frappe.db.delete("Custom DocPerm", {"role": ["in", ROLES]})
	frappe.db.delete("DocPerm", {"role": ["in", ROLES]})
	for role in ROLES:
		if frappe.db.exists("Role", role):
			frappe.delete_doc("Role", role, force=True, ignore_permissions=True)
	frappe.clear_cache()
