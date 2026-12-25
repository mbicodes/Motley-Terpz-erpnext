# Copyright (c) 2026, alltechvirtual.com and contributors
"""User Access Monitor (route user-access): who can open which page, doctype and report, and through which role.
Read only. Nothing here changes a user, a role or a permission."""
import frappe
from frappe.utils import cint, now

VIEW_ROLE = "Access Monitor User"  # also the only role on the Page record

# Bit order is shared with user_access.js
RIGHTS = ("read", "write", "create", "delete", "submit", "cancel", "amend", "export", "print", "report")
# Frappe always uses the standard rows of these, see Meta.set_custom_permissions
STANDARD_ONLY = ("DocType", "DocField", "DocPerm", "Custom DocPerm")


def roles_by_parent(parenttype):
	out = {}
	for r in frappe.get_all("Has Role", filters={"parenttype": parenttype}, fields=["parent", "role"]):
		out.setdefault(r.parent, set()).add(r.role)
	return out


@frappe.whitelist()
def get_access():
	frappe.only_for(VIEW_ROLE)

	names, index = [], {}

	def ids(roles):
		for role in sorted(roles):
			if role not in index:
				index[role] = len(names)
				names.append(role)
		return [index[role] for role in sorted(roles)]

	# User Permissions: which records a user is limited to
	limits = {}
	for p in frappe.get_all("User Permission", fields=["user", "allow", "for_value", "applicable_for"]):
		limits.setdefault(p.user, []).append([p.allow, p.for_value, p.applicable_for or ""])

	assigned = roles_by_parent("User")
	users = []
	for u in frappe.get_all(
		"User",
		filters={"name": ["!=", "Guest"]},
		fields=["name", "full_name", "enabled", "user_type", "last_active"],
	):
		own = assigned.get(u.name, set())
		users.append({
			"id": u.name,
			"name": u.full_name or u.name,
			"on": cint(u.enabled),
			"type": u.user_type,
			"seen": str(u.last_active)[:10] if u.last_active else "",
			"roles": ids(own),
			"auto": ids(set(frappe.get_roles(u.name)) - own) if u.name != "Administrator" else [],
			"all": int(u.name == "Administrator"),
			"limits": limits.get(u.name, []),
		})

	# Once a doctype has any Custom DocPerm, Frappe ignores its standard DocPerm rows
	perms = {}
	for table in ("DocPerm", "Custom DocPerm"):
		rows = {}
		for p in frappe.get_all(table, filters={"permlevel": 0}, fields=["*"]):
			if table == "Custom DocPerm" and p.parent in STANDARD_ONLY:
				continue
			mask = sum(1 << i for i, right in enumerate(RIGHTS) if cint(p.get(right)))
			rows.setdefault(p.parent, []).append([ids([p.role])[0], mask, cint(p.if_owner)])
		perms.update(rows)

	doctypes = [
		{"id": d.name, "module": d.module, "sub": cint(d.is_submittable), "perms": perms.get(d.name, [])}
		for d in frappe.get_all("DocType", filters={"istable": 0}, fields=["name", "module", "is_submittable"])
	]

	page_roles, report_roles = roles_by_parent("Page"), roles_by_parent("Report")
	custom_roles = roles_by_parent("Custom Role")
	for c in frappe.get_all("Custom Role", fields=["name", "page", "report"]):
		extra = custom_roles.get(c.name, set())
		if c.page:  # added to the page's own roles
			page_roles[c.page] = page_roles.get(c.page, set()) | extra
		elif c.report and extra:  # replaces the report's own roles
			report_roles[c.report] = extra

	pages = [
		{"id": p.name, "title": p.title or p.name, "module": p.module, "roles": ids(page_roles.get(p.name, []))}
		for p in frappe.get_all("Page", fields=["name", "title", "module"])
	]
	reports = [
		{"id": r.name, "module": r.module, "ref": r.ref_doctype, "roles": ids(report_roles.get(r.name, []))}
		for r in frappe.get_all("Report", filters={"disabled": 0}, fields=["name", "module", "ref_doctype"])
	]
	return {"at": now()[:16], "roles": names, "users": users, "doctypes": doctypes, "pages": pages, "reports": reports}
