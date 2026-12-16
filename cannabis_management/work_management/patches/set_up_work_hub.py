"""One-time Work Hub setup on an existing site.

1. Every enabled desk user lands on My Dashboard after login. The previous
   defaults are saved to sites/<site>/work_hub_default_workspace_backup.json.
2. Every enabled desk user gets the Work Hub User role.
3. The suggested starting layout: Space "MTM Production" -> Folder
   "Batches 2026" -> a List per recent MTM batch project, plus "Tolling Intake"
   directly under the Space. Lists only, no tasks.
"""

import json

import frappe

from cannabis_management.work_management.install import MY_DASHBOARD, USER_ROLE, install

SPACE = "MTM Production"
FOLDER = "Batches 2026"
BATCH_PROJECTS = ("PROJ-0070", "PROJ-0071")


def execute():
	install()
	set_landing_page()
	grant_role()
	seed_layout()
	frappe.db.commit()


def _desk_users():
	return frappe.get_all(
		"User",
		filters={"enabled": 1, "user_type": "System User", "name": ["not in", ["Administrator", "Guest"]]},
		fields=["name", "default_workspace"],
	)


def set_landing_page():
	if not frappe.db.exists("Workspace", MY_DASHBOARD):
		return
	users = _desk_users()
	backup = {u.name: u.default_workspace for u in users if u.default_workspace != MY_DASHBOARD}
	if backup:
		with open(frappe.get_site_path("work_hub_default_workspace_backup.json"), "w") as fh:
			json.dump(backup, fh, indent=1, sort_keys=True)
	for user in backup:
		frappe.db.set_value("User", user, "default_workspace", MY_DASHBOARD, update_modified=False)


def grant_role():
	if not frappe.db.exists("Role", USER_ROLE):
		return
	has = set(frappe.get_all("Has Role", filters={"role": USER_ROLE, "parenttype": "User"}, pluck="parent"))
	for user in _desk_users():
		if user.name in has:
			continue
		frappe.get_doc(
			{"doctype": "Has Role", "parent": user.name, "parenttype": "User", "parentfield": "roles", "role": USER_ROLE}
		).db_insert()
		frappe.clear_cache(user=user.name)


def seed_layout():
	if frappe.db.count("Work Space"):
		return
	space = frappe.get_doc({"doctype": "Work Space", "space_name": SPACE, "color": "#166534", "sort_order": 1})
	space.insert(ignore_permissions=True)
	folder = frappe.get_doc({"doctype": "Work Folder", "space": space.name, "folder_name": FOLDER, "sort_order": 1})
	folder.insert(ignore_permissions=True)
	for i, project in enumerate(BATCH_PROJECTS, 1):
		name = frappe.db.get_value("Project", project, "project_name")
		if not name:
			continue
		frappe.get_doc(
			{"doctype": "Work List", "space": space.name, "folder": folder.name, "list_name": name,
			 "project": project, "sort_order": i}
		).insert(ignore_permissions=True)
	frappe.get_doc(
		{"doctype": "Work List", "space": space.name, "list_name": "Tolling Intake", "sort_order": 1}
	).insert(ignore_permissions=True)
