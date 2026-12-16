"""Shared Work Hub helpers: status templates, category mapping, list paths."""

import frappe
from frappe import _

# Board status category -> standard Task status, so ERPNext reports and
# Project % complete keep working.
CATEGORY_STATUS = {
	"Not Started": "Open",
	"Active": "Working",
	"Review": "Pending Review",
	"Done": "Completed",
	"Closed": "Cancelled",
}
# Standard Task status -> category, used when someone changes the status on
# the normal Task form.
STATUS_CATEGORY = {
	"Open": "Not Started",
	"Working": "Active",
	"Pending Review": "Review",
	"Completed": "Done",
	"Cancelled": "Closed",
}
CLOSED_STATUSES = ("Completed", "Cancelled")
PRIORITIES = ("Low", "Medium", "High", "Urgent")

DEFAULT_TEMPLATE = "Default"
DEFAULT_STATUSES = (
	("To Do", "Not Started", "#78716c"),
	("In Progress", "Active", "#1d4ed8"),
	("Review", "Review", "#b45309"),
	("Done", "Done", "#15803d"),
)
DEFAULT_COLOR = "#166534"


def default_template() -> str | None:
	name = frappe.db.get_value("Work Status Template", {"is_default": 1}, "name")
	if name:
		return name
	if frappe.db.exists("Work Status Template", DEFAULT_TEMPLATE):
		return DEFAULT_TEMPLATE
	return frappe.db.get_value("Work Status Template", {}, "name", order_by="creation asc")


def template_of_list(work_list) -> str | None:
	row = frappe.db.get_value("Work List", work_list, ["status_template", "space"], as_dict=True)
	if not row:
		return None
	if row.status_template:
		return row.status_template
	return frappe.db.get_value("Work Space", row.space, "status_template") or default_template()


def get_statuses(template) -> list[dict]:
	"""[{label, category, color}] in board order."""
	if not template:
		template = default_template()
	if not template:
		return [{"label": l, "category": c, "color": col} for l, c, col in DEFAULT_STATUSES]
	doc = frappe.get_cached_doc("Work Status Template", template)
	rows = sorted(doc.statuses, key=lambda r: (r.sort_order or r.idx, r.idx))
	return [
		{"label": r.status_label, "category": r.category or "Not Started", "color": r.color or "#78716c"}
		for r in rows
	]


def category_of(statuses, label) -> str | None:
	for s in statuses:
		if s["label"] == label:
			return s["category"]
	return None


def first_status(statuses, category=None) -> str | None:
	for s in statuses:
		if category is None or s["category"] == category:
			return s["label"]
	return None


def match_status(statuses, label) -> str | None:
	"""The template's spelling of label, matched without case; None if absent."""
	key = (label or "").strip().lower()
	for s in statuses:
		if s["label"].lower() == key:
			return s["label"]
	return None


def list_paths(list_names) -> dict:
	"""{work list: {space, space_name, color, folder, folder_name, list_name, path, project, template}}"""
	list_names = [l for l in set(list_names or []) if l]
	if not list_names:
		return {}
	lists = frappe.get_all(
		"Work List",
		filters={"name": ["in", list_names]},
		fields=["name", "list_name", "space", "folder", "project", "status_template"],
	)
	spaces = {
		s.name: s
		for s in frappe.get_all(
			"Work Space",
			filters={"name": ["in", list({l.space for l in lists})]},
			fields=["name", "space_name", "color", "status_template"],
		)
	}
	folders = {
		f.name: f.folder_name
		for f in frappe.get_all(
			"Work Folder", filters={"name": ["in", list({l.folder for l in lists if l.folder}) or [""]]},
			fields=["name", "folder_name"],
		)
	}
	fallback = default_template()
	out = {}
	for l in lists:
		space = spaces.get(l.space) or frappe._dict(space_name=l.space, color=DEFAULT_COLOR)
		folder_name = folders.get(l.folder) if l.folder else None
		parts = [space.space_name] + ([folder_name] if folder_name else []) + [l.list_name]
		out[l.name] = {
			"list": l.name,
			"list_name": l.list_name,
			"space": l.space,
			"space_name": space.space_name,
			"color": space.color or DEFAULT_COLOR,
			"folder": l.folder,
			"folder_name": folder_name,
			"project": l.project,
			"path": " / ".join(parts),
			"template": l.status_template or space.get("status_template") or fallback,
		}
	return out


def assignees_of(task_names) -> dict:
	"""{task: [users]} from assignments that were not removed (open ones first)."""
	task_names = [t for t in set(task_names or []) if t]
	if not task_names:
		return {}
	rows = frappe.db.sql(
		"""select reference_name, allocated_to, status from `tabToDo`
		where reference_type = 'Task' and reference_name in %(t)s and status != 'Cancelled'
		order by (status = 'Open') desc, creation asc""",
		{"t": task_names},
		as_dict=True,
	)
	out = {}
	for r in rows:
		users = out.setdefault(r.reference_name, [])
		if r.allocated_to and r.allocated_to not in users:
			users.append(r.allocated_to)
	return out


def open_assignees(task_name) -> list[str]:
	return frappe.get_all(
		"ToDo",
		filters={"reference_type": "Task", "reference_name": task_name, "status": "Open"},
		pluck="allocated_to",
		order_by="creation asc",
	)


def checklist_counts(task_names) -> dict:
	task_names = [t for t in set(task_names or []) if t]
	if not task_names:
		return {}
	rows = frappe.db.sql(
		"""select parent, count(*) as total, sum(is_done) as done from `tabWork Checklist Item`
		where parenttype = 'Task' and parent in %(t)s group by parent""",
		{"t": task_names},
		as_dict=True,
	)
	return {r.parent: {"total": int(r.total or 0), "done": int(r.done or 0)} for r in rows}


def update_task_minutes(task):
	if not task or not frappe.db.exists("Task", task):
		return
	minutes = frappe.db.sql(
		"select coalesce(sum(minutes), 0) from `tabWork Time Log` where task = %s and is_running = 0", task
	)[0][0]
	frappe.db.set_value("Task", task, "custom_logged_minutes", int(minutes or 0), update_modified=False)


def notify(user, subject, task=None, from_user=None, link=None):
	"""A bell notification (Notification Log, type Alert) for one user."""
	if not user or user in ("Administrator", "Guest"):
		return
	doc = frappe.new_doc("Notification Log")
	doc.update(
		{
			"for_user": user,
			"type": "Alert",
			"subject": subject,
			"document_type": "Task" if task else None,
			"document_name": task,
			"from_user": from_user or frappe.session.user,
			"link": link,
		}
	)
	doc.insert(ignore_permissions=True)


def task_label(name, subject=None) -> str:
	subject = subject if subject is not None else frappe.db.get_value("Task", name, "subject")
	return f"{name} · {subject}" if subject else name


def throw_bad_status(label, statuses):
	frappe.throw(
		_("{0} is not a status of this list. Use one of: {1}.").format(
			frappe.bold(label or _("(blank)")), ", ".join(s["label"] for s in statuses)
		),
		title=_("Unknown status"),
	)
