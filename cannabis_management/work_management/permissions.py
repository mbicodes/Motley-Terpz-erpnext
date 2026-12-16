"""Work Hub access rules.

Access follows Space membership. A user sees a Space, its Folders, Lists and
Tasks when they are a member or the Space is not private. A task assigned to
someone is always visible to that person, even outside their Spaces.

    Work Hub Admin / System Manager   everything
    Space Owner                       folders, lists and every task action
    Space Member                      create, edit, assign, comment, log time
    Space Viewer                      read; edit and log time on tasks assigned to them
    Anyone, public Space              same as Member
    Assignee outside the Space        read and update only the tasks assigned to them

For Task the rule applies only when custom_work_list is set, so ordinary
ERPNext tasks and project tasks keep the permissions they had. Every Work Hub
user also holds the "Work Hub User" role, which grants Task read/write/create;
that grant is limited here to Work Hub tasks, so the role does not open other
tasks to people who could not see them before.
"""

import frappe
from frappe.utils.caching import request_cache

from cannabis_management.work_management.access import can_use

USER_ROLE = "Work Hub User"
EDIT_ACCESS = {"admin", "Owner", "Member", "Public"}
MANAGE_ACCESS = {"admin", "Owner"}
READ_PTYPES = {"read", "print", "email", "report", "export", "share", "select"}
WRITE_PTYPES = {"write", "submit", "cancel", "amend"}


def _user(user=None):
	return user or frappe.session.user


def is_admin(user=None) -> bool:
	"""Administrator, Work Hub Admin, or a System Manager who may use Work Hub."""
	user = _user(user)
	if user == "Administrator":
		return True
	roles = set(frappe.get_roles(user))
	return "Work Hub Admin" in roles or ("System Manager" in roles and USER_ROLE in roles)


@request_cache
def _memberships(user) -> dict:
	"""{space: role} for the spaces the user is a member of."""
	rows = frappe.get_all(
		"Work Space Member",
		filters={"user": user, "parenttype": "Work Space"},
		fields=["parent", "space_role"],
		ignore_permissions=True,
	)
	return {r.parent: r.space_role or "Member" for r in rows}


@request_cache
def _space_flags(space) -> frappe._dict | None:
	return frappe.db.get_value("Work Space", space, ["is_private", "archived"], as_dict=True)


def space_access(space, user=None) -> str | None:
	"""admin, Owner, Member, Viewer, Public, or None (no access)."""
	user = _user(user)
	if not space:
		return None
	if is_admin(user):
		return "admin"
	role = _memberships(user).get(space)
	if role:
		return role
	flags = _space_flags(space)
	if flags and not flags.is_private:
		return "Public"
	return None


def can_manage_space(space, user=None) -> bool:
	return space_access(space, user) in MANAGE_ACCESS


def can_edit_in_space(space, user=None) -> bool:
	return space_access(space, user) in EDIT_ACCESS


@request_cache
def readable_spaces(user) -> list[str]:
	if is_admin(user):
		return frappe.get_all("Work Space", pluck="name", ignore_permissions=True)
	public = frappe.get_all("Work Space", filters={"is_private": 0}, pluck="name", ignore_permissions=True)
	return sorted(set(public) | set(_memberships(user)))


def is_assigned(task_name, user=None) -> bool:
	"""An open or completed (not removed) assignment of this task to the user."""
	if not task_name:
		return False
	return bool(
		frappe.db.exists(
			"ToDo",
			{
				"reference_type": "Task",
				"reference_name": task_name,
				"allocated_to": _user(user),
				"status": ("!=", "Cancelled"),
			},
		)
	)


@request_cache
def _plain_task_perms(user) -> dict:
	"""Task rights the user holds through roles other than Work Hub User.

	{ptype: "all" | "owner"}; a ptype that is missing is not granted.
	"""
	out = {}
	for p in frappe.permissions.get_valid_perms("Task", user):
		if p.get("role") == USER_ROLE or int(p.get("permlevel") or 0) != 0:
			continue
		for ptype in ("read", "write", "create", "delete", "report", "export", "print", "email", "share"):
			if not p.get(ptype):
				continue
			scope = "owner" if p.get("if_owner") else "all"
			if out.get(ptype) != "all":
				out[ptype] = scope
	return out


def _plain_task_allowed(doc, ptype, user) -> bool:
	scope = _plain_task_perms(user).get("read" if ptype in ("select",) else ptype)
	if scope == "all":
		return True
	if scope == "owner":
		return (doc.get("owner") or user) == user
	return False


# ── has_permission hooks (can only deny; returning None means no objection) ──


def task_has_permission(doc, ptype=None, user=None, debug=False):
	user = _user(user)
	ptype = ptype or "read"
	if is_admin(user):
		return None

	if not doc.get("custom_work_list"):
		return None if _plain_task_allowed(doc, ptype, user) else False
	if not can_use(user):
		return False

	space = doc.get("custom_work_space") or frappe.db.get_value("Work List", doc.custom_work_list, "space")
	access = space_access(space, user)
	is_new = doc.is_new() if hasattr(doc, "is_new") else not doc.get("name")
	mine = (not is_new) and is_assigned(doc.name, user)
	creator = (doc.get("owner") or "") == user

	if ptype in READ_PTYPES:
		return None if (access or mine or creator) else False
	if ptype == "create":
		return None if access in EDIT_ACCESS else False
	if ptype in WRITE_PTYPES:
		return None if (access in EDIT_ACCESS or mine) else False
	if ptype == "delete":
		return None if (access in MANAGE_ACCESS or (creator and access in EDIT_ACCESS)) else False
	return None


def space_has_permission(doc, ptype=None, user=None, debug=False):
	user = _user(user)
	if not can_use(user):
		return False
	if is_admin(user):
		return None
	if (ptype or "read") in READ_PTYPES:
		if doc.is_new() or not doc.get("is_private") or doc.name in _memberships(user):
			return None
		return False
	# creating, renaming, archiving and member changes are for admins only
	return False


def _node_has_permission(doc, ptype, user):
	user = _user(user)
	if not can_use(user):
		return False
	if is_admin(user):
		return None
	access = space_access(doc.get("space"), user)
	if (ptype or "read") in READ_PTYPES:
		return None if access else False
	return None if access in MANAGE_ACCESS else False


def folder_has_permission(doc, ptype=None, user=None, debug=False):
	return _node_has_permission(doc, ptype, user)


def list_has_permission(doc, ptype=None, user=None, debug=False):
	return _node_has_permission(doc, ptype, user)


def time_log_has_permission(doc, ptype=None, user=None, debug=False):
	user = _user(user)
	if not can_use(user):
		return False
	if is_admin(user):
		return None
	return None if (doc.get("user") or user) == user else False


# ── list query conditions ─────────────────────────────────────────────────────


def _in(values) -> str:
	return ", ".join(frappe.db.escape(v) for v in values) if values else "''"


def _visible_spaces_sql(user) -> str:
	u = frappe.db.escape(user)
	return (
		"(select ws.name from `tabWork Space` ws where ws.is_private = 0 or ws.name in "
		f"(select m.parent from `tabWork Space Member` m where m.parenttype = 'Work Space' and m.user = {u}))"
	)


def space_query(user=None):
	user = _user(user)
	if not can_use(user):
		return "1 = 0"
	if is_admin(user):
		return ""
	u = frappe.db.escape(user)
	return (
		"(`tabWork Space`.is_private = 0 or `tabWork Space`.name in "
		f"(select m.parent from `tabWork Space Member` m where m.parenttype = 'Work Space' and m.user = {u}))"
	)


def folder_query(user=None):
	user = _user(user)
	if not can_use(user):
		return "1 = 0"
	if is_admin(user):
		return ""
	return f"`tabWork Folder`.space in {_visible_spaces_sql(user)}"


def list_query(user=None):
	user = _user(user)
	if not can_use(user):
		return "1 = 0"
	if is_admin(user):
		return ""
	return f"`tabWork List`.space in {_visible_spaces_sql(user)}"


def time_log_query(user=None):
	user = _user(user)
	if not can_use(user):
		return "1 = 0"
	if is_admin(user):
		return ""
	return f"`tabWork Time Log`.user = {frappe.db.escape(user)}"


def task_query(user=None):
	user = _user(user)
	if is_admin(user):
		return ""
	u = frappe.db.escape(user)
	wh = "ifnull(`tabTask`.custom_work_list, '') != ''"
	parts = [] if not can_use(user) else [
		f"({wh} and `tabTask`.custom_work_space in {_visible_spaces_sql(user)})",
		f"({wh} and `tabTask`.owner = {u})",
		f"({wh} and `tabTask`.name in (select t.reference_name from `tabToDo` t "
		f"where t.reference_type = 'Task' and t.allocated_to = {u} and t.status != 'Cancelled'))",
	]
	scope = _plain_task_perms(user).get("read")
	if scope == "all":
		parts.append(f"not ({wh})")
	elif scope == "owner":
		parts.append(f"(not ({wh}) and `tabTask`.owner = {u})")
	return "(" + " or ".join(parts) + ")" if parts else "1 = 0"
