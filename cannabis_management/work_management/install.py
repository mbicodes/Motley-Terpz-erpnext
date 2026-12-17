"""Work Hub setup. Runs after every migrate (hooks.after_migrate); safe to re-run.

One-time steps (landing page for existing users, role grants, the suggested
starting layout) live in patches/set_up_work_hub.py instead, so they do not
undo later changes.
"""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from cannabis_management.work_management.access import is_open
from cannabis_management.work_management.utils import DEFAULT_STATUSES, DEFAULT_TEMPLATE

ROLES = ("Work Hub Admin", "Work Hub User")
USER_ROLE = "Work Hub User"
MY_DASHBOARD = "My Dashboard"
DUE_NOTIFICATION = "Work Hub: Task due tomorrow"
DEFAULT_WORKSPACE_SCRIPT = "Default Workspace"

TASK_FIELDS = {
	"Task": [
		{
			"fieldname": "custom_work_hub_section",
			"permlevel": 1,
			"fieldtype": "Section Break",
			"label": "Work Hub",
			"insert_after": "depends_on_tasks",
		},
		{
			"fieldname": "custom_work_list",
			"permlevel": 1,
			"fieldtype": "Link",
			"label": "Work List",
			"options": "Work List",
			"insert_after": "custom_work_hub_section",
			"search_index": 1,
		},
		{
			"fieldname": "custom_work_space",
			"permlevel": 1,
			"fieldtype": "Link",
			"label": "Work Space",
			"options": "Work Space",
			"insert_after": "custom_work_list",
			"fetch_from": "custom_work_list.space",
			"read_only": 1,
			"search_index": 1,
		},
		{
			"fieldname": "custom_work_folder",
			"permlevel": 1,
			"fieldtype": "Link",
			"label": "Work Folder",
			"options": "Work Folder",
			"insert_after": "custom_work_space",
			"fetch_from": "custom_work_list.folder",
			"read_only": 1,
		},
		{
			"fieldname": "custom_work_hub_cb",
			"permlevel": 1,
			"fieldtype": "Column Break",
			"insert_after": "custom_work_folder",
		},
		{
			"fieldname": "custom_board_status",
			"permlevel": 1,
			"fieldtype": "Data",
			"label": "Board Status",
			"insert_after": "custom_work_hub_cb",
			"description": "One of the list's statuses. Sets the Status above.",
			"depends_on": "eval:doc.custom_work_list",
		},
		{
			"fieldname": "custom_logged_minutes",
			"permlevel": 1,
			"fieldtype": "Int",
			"label": "Logged Minutes",
			"insert_after": "custom_board_status",
			"read_only": 1,
			"depends_on": "eval:doc.custom_work_list",
		},
		{
			"fieldname": "custom_sort_order",
			"permlevel": 1,
			"fieldtype": "Float",
			"label": "Sort Order",
			"insert_after": "custom_logged_minutes",
			"hidden": 1,
		},
		{
			"fieldname": "custom_checklist_section",
			"permlevel": 1,
			"fieldtype": "Section Break",
			"label": "Checklist",
			"insert_after": "custom_sort_order",
			"depends_on": "eval:doc.custom_work_list",
		},
		{
			"fieldname": "custom_checklist",
			"permlevel": 1,
			"fieldtype": "Table",
			"label": "Checklist",
			"options": "Work Checklist Item",
			"insert_after": "custom_checklist_section",
		},
	]
}


def install():
	ensure_roles()
	ensure_default_template()
	create_custom_fields(TASK_FIELDS, update=True)
	ensure_task_permissions()
	ensure_task_history()
	ensure_due_notification()
	ensure_default_workspace_script()
	frappe.db.commit()


def ensure_roles():
	for role in ROLES:
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(ignore_permissions=True)


def ensure_default_template():
	if frappe.db.exists("Work Status Template", DEFAULT_TEMPLATE):
		return
	doc = frappe.new_doc("Work Status Template")
	doc.template_name = DEFAULT_TEMPLATE
	doc.is_default = 0 if frappe.db.exists("Work Status Template", {"is_default": 1}) else 1
	doc.description = "To Do, In Progress, Review, Done."
	for label, category, color in DEFAULT_STATUSES:
		doc.append("statuses", {"status_label": label, "category": category, "color": color})
	doc.insert(ignore_permissions=True)


def ensure_task_permissions():
	"""Work Hub User: read, write and create on Task. permissions.py narrows this
	to Work Hub tasks, so the role does not open other tasks."""
	from frappe.permissions import add_permission, update_permission_property

	if not frappe.db.exists("Custom DocPerm", {"parent": "Task", "role": USER_ROLE, "permlevel": 0, "if_owner": 0}):
		add_permission("Task", USER_ROLE, 0)
	for ptype in ("read", "write", "create", "report", "print", "email"):
		update_permission_property("Task", USER_ROLE, 0, ptype, 1, validate=False)
	# The Work Hub fields on Task sit at permlevel 1: only Work Hub roles see them.
	for role in ROLES:
		if not frappe.db.exists("Custom DocPerm", {"parent": "Task", "role": role, "permlevel": 1, "if_owner": 0}):
			frappe.get_doc(
				{"doctype": "Custom DocPerm", "parent": "Task", "parenttype": "DocType", "parentfield": "permissions",
				 "role": role, "permlevel": 1, "read": 1, "write": 1}
			).insert(ignore_permissions=True)
	frappe.clear_cache(doctype="Task")


def ensure_task_history():
	"""Version log on Task, for the activity feed in the task drawer."""
	from frappe.custom.doctype.property_setter.property_setter import make_property_setter

	if frappe.db.exists("Property Setter", {"doc_type": "Task", "property": "track_changes", "value": "1"}):
		return
	frappe.db.delete("Property Setter", {"doc_type": "Task", "property": "track_changes"})
	make_property_setter("Task", None, "track_changes", "1", "Check", for_doctype=True)
	frappe.clear_cache(doctype="Task")


def ensure_due_notification():
	if frappe.db.exists("Notification", DUE_NOTIFICATION):
		return
	doc = frappe.new_doc("Notification")
	doc.update(
		{
			"name": DUE_NOTIFICATION,
			"subject": "Due tomorrow: {{ doc.subject }}",
			"document_type": "Task",
			"event": "Days Before",
			"date_changed": "exp_end_date",
			"days_in_advance": 1,
			"channel": "System Notification",
			"send_to_all_assignees": 1,
			"enabled": 1 if is_open() else 0,
			"module": "Work Management",
			"condition": 'doc.custom_work_list and doc.status not in ("Completed", "Cancelled")',
			"message": (
				"<p>{{ doc.name }} · {{ doc.subject }} is due tomorrow.</p>"
				'<p><a href="/app/work-hub/task/{{ doc.name }}">Open in Work Hub</a></p>'
			),
		}
	)
	doc.insert(ignore_permissions=True)


def ensure_default_workspace_script():
	"""The DB Server Script that fills an empty User default now points at My
	Dashboard (it used to say USA Payroll). New users get it from
	task_hooks.user_before_insert as well, which lives in git."""
	if not frappe.db.exists("Server Script", DEFAULT_WORKSPACE_SCRIPT):
		return
	script = (
		"# New users with no default workspace land on My Dashboard\n"
		"if not doc.default_workspace:\n"
		'    doc.default_workspace = "My Dashboard"\n'
	)
	doc = frappe.get_doc("Server Script", DEFAULT_WORKSPACE_SCRIPT)
	if doc.script != script or doc.doctype_event != "Before Insert":
		doc.script = script
		doc.doctype_event = "Before Insert"
		doc.flags.ignore_permissions = True
		doc.save()  # its on_update clears the cached script map
