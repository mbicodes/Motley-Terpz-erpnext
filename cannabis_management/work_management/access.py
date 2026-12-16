"""Who may use Work Hub at all.

A user can use Work Hub when they are Administrator or hold the Work Hub User
or Work Hub Admin role. Everything else (page, sidebar link, doctypes, the My
Work section on My Dashboard, the Work Hub fields on Task, notifications) hangs
off that.

Since 2026-12-16 Work Hub is locked: only Administrator uses it while it is
being tried out. lock() takes the role away from everyone; open_work_hub()
gives it back to every desk user and lets new desk users receive it again.
"""

import frappe
from frappe.utils import cint

USER_ROLE = "Work Hub User"
ADMIN_ROLE = "Work Hub Admin"
ACCESS_ROLES = {USER_ROLE, ADMIN_ROLE}
OPEN_KEY = "work_hub_open"
DUE_NOTIFICATION = "Work Hub: Task due tomorrow"


def can_use(user=None) -> bool:
	user = user or frappe.session.user
	if user == "Administrator":
		return True
	if user == "Guest":
		return False
	return bool(ACCESS_ROLES & set(frappe.get_roles(user)))


def is_open() -> bool:
	"""True once Work Hub has been opened to every desk user."""
	return bool(cint(frappe.db.get_default(OPEN_KEY)))


def boot_session(bootinfo):
	bootinfo.work_hub = 1 if can_use() else 0


def _holders(role):
	return frappe.get_all(
		"Has Role", filters={"role": role, "parenttype": "User", "parent": ["!=", "Administrator"]}, pluck="parent"
	)


def lock():
	"""Only Administrator: remove the Work Hub roles from every other user."""
	users = set(_holders(USER_ROLE)) | set(_holders(ADMIN_ROLE))
	frappe.db.delete(
		"Has Role", {"role": ["in", list(ACCESS_ROLES)], "parenttype": "User", "parent": ["!=", "Administrator"]}
	)
	frappe.db.set_default(OPEN_KEY, "0")
	if frappe.db.exists("Notification", DUE_NOTIFICATION):
		frappe.db.set_value("Notification", DUE_NOTIFICATION, "enabled", 0)
	for user in users:
		frappe.clear_cache(user=user)
	frappe.db.commit()
	return sorted(users)


def open_work_hub():
	"""Every enabled desk user gets Work Hub User; new desk users get it too."""
	has = set(_holders(USER_ROLE))
	users = frappe.get_all(
		"User",
		filters={"enabled": 1, "user_type": "System User", "name": ["not in", ["Administrator", "Guest"]]},
		pluck="name",
	)
	for user in users:
		if user in has:
			continue
		frappe.get_doc(
			{"doctype": "Has Role", "parent": user, "parenttype": "User", "parentfield": "roles", "role": USER_ROLE}
		).db_insert()
		frappe.clear_cache(user=user)
	frappe.db.set_default(OPEN_KEY, "1")
	if frappe.db.exists("Notification", DUE_NOTIFICATION):
		frappe.db.set_value("Notification", DUE_NOTIFICATION, "enabled", 1)
	frappe.db.commit()
	return len(users)
