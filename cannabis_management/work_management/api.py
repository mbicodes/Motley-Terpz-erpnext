"""Work Hub server methods.

Every method checks access with the standard permission system
(Document.check_permission / has_permission, which run the Work Hub rules in
permissions.py). Nothing trusts the client, and no method takes a user from it.
"""

import functools
import json
import math

import frappe
from frappe import _
from frappe.utils import (
	add_days,
	add_to_date,
	cint,
	flt,
	get_datetime,
	get_first_day_of_week,
	getdate,
	now_datetime,
	nowdate,
	strip_html,
	time_diff_in_seconds,
)

from cannabis_management.work_management import permissions as P
from cannabis_management.work_management.access import ACCESS_ROLES, can_use
from cannabis_management.work_management.utils import (
	CLOSED_STATUSES,
	PRIORITIES,
	assignees_of,
	category_of,
	checklist_counts,
	default_template,
	first_status,
	get_statuses,
	list_paths,
	match_status,
	open_assignees,
	template_of_list,
)

TASK_FIELDS = [
	"name",
	"subject",
	"status",
	"priority",
	"exp_start_date",
	"exp_end_date",
	"expected_time",
	"custom_board_status",
	"custom_logged_minutes",
	"custom_sort_order",
	"parent_task",
	"is_group",
	"custom_work_list",
	"project",
	"depends_on_tasks",
	"owner",
	"creation",
	"modified",
]
EDITABLE = {
	"subject",
	"description",
	"exp_start_date",
	"exp_end_date",
	"priority",
	"expected_time",
	"custom_board_status",
}
NODE_TITLES = {"Work Space": "space_name", "Work Folder": "folder_name", "Work List": "list_name"}
ACTIVITY_FIELDS = {
	"custom_board_status": "status",
	"subject": "title",
	"priority": "priority",
	"exp_end_date": "due date",
	"exp_start_date": "start date",
	"expected_time": "estimate",
	"custom_work_list": "list",
}
ACTIVITY_COMMENTS = ("Assigned", "Assignment Completed", "Attachment", "Attachment Removed", "Info")


def _user():
	return frappe.session.user


def _gated(fn):
	"""Only people who may use Work Hub reach these methods (see access.py)."""

	@functools.wraps(fn)
	def wrapper(*args, **kwargs):
		if not can_use():
			frappe.throw(_("Work Hub is not available to you yet."), frappe.PermissionError)
		return fn(*args, **kwargs)

	return wrapper


def _parse(value):
	if isinstance(value, str):
		try:
			return json.loads(value)
		except ValueError:
			return value
	return value


# ── tree, users ───────────────────────────────────────────────────────────────


def _users():
	"""People who can be assigned: Administrator and holders of a Work Hub role."""
	holders = frappe.get_all(
		"Has Role", filters={"role": ["in", list(ACCESS_ROLES)], "parenttype": "User"}, pluck="parent"
	)
	return frappe.get_all(
		"User",
		filters={"enabled": 1, "name": ["in", list(set(holders) | {"Administrator"})]},
		fields=["name", "full_name", "user_image"],
		order_by="full_name asc",
	)


@frappe.whitelist()
@_gated
def get_tree():
	user = _user()
	admin = P.is_admin(user)
	spaces = frappe.get_list(
		"Work Space",
		filters={"archived": 0},
		fields=["name", "space_name", "color", "icon", "is_private", "status_template", "sort_order"],
		order_by="sort_order asc, space_name asc",
		limit_page_length=0,
	)
	names = [s.name for s in spaces]
	folders, lists, counts = [], [], {}
	if names:
		folders = frappe.get_all(
			"Work Folder",
			filters={"space": ["in", names], "archived": 0},
			fields=["name", "folder_name", "space", "sort_order"],
			order_by="sort_order asc, folder_name asc",
		)
		lists = frappe.get_all(
			"Work List",
			filters={"space": ["in", names], "archived": 0},
			fields=["name", "list_name", "space", "folder", "project", "sort_order"],
			order_by="sort_order asc, list_name asc",
		)
	if lists:
		for list_name, count in frappe.db.sql(
			"""select custom_work_list, count(*) from `tabTask`
			where custom_work_list in %(l)s and status not in ('Completed', 'Cancelled')
			group by custom_work_list""",
			{"l": [l.name for l in lists]},
		):
			counts[list_name] = count

	active_folders = {f.name for f in folders}
	by_space = {}
	for s in spaces:
		access = P.space_access(s.name, user)
		by_space[s.name] = {
			"name": s.name,
			"space_name": s.space_name,
			"color": s.color,
			"icon": s.icon or (s.space_name or "?")[:1].upper(),
			"is_private": s.is_private,
			"access": access,
			"can_manage": access in P.MANAGE_ACCESS,
			"can_edit": access in P.EDIT_ACCESS,
			"folders": [],
			"lists": [],
		}
	folder_nodes = {}
	for f in folders:
		node = {"name": f.name, "folder_name": f.folder_name, "space": f.space, "lists": []}
		folder_nodes[f.name] = node
		by_space[f.space]["folders"].append(node)
	for l in lists:
		node = {
			"name": l.name,
			"list_name": l.list_name,
			"space": l.space,
			"folder": l.folder,
			"project": l.project,
			"open": counts.get(l.name, 0),
		}
		if l.folder:
			if l.folder in active_folders:
				folder_nodes[l.folder]["lists"].append(node)
		else:
			by_space[l.space]["lists"].append(node)

	return {
		"me": user,
		"is_admin": admin,
		"spaces": [by_space[s.name] for s in spaces],
		"users": _users(),
		"templates": frappe.get_all("Work Status Template", pluck="name", order_by="template_name asc"),
		"default_template": default_template(),
		"list_templates": frappe.get_all("Work List Template", pluck="name", order_by="template_name asc"),
		"priorities": list(PRIORITIES),
	}


# ── rows ──────────────────────────────────────────────────────────────────────


def _decorate(tasks):
	names = [t.name for t in tasks]
	assignees = assignees_of(names)
	checklist = checklist_counts(names)
	# "Waits on N": open tasks this one depends on, not counting its own subtasks
	waits = {}
	if names:
		for parent, count in frappe.db.sql(
			"""select d.parent, count(*) from `tabTask Depends On` d
			join `tabTask` dep on dep.name = d.task
			where d.parent in %(t)s and dep.status not in ('Completed', 'Cancelled')
				and ifnull(dep.parent_task, '') != d.parent
			group by d.parent""",
			{"t": names},
		):
			waits[parent] = count
	for t in tasks:
		t.assignees = assignees.get(t.name, [])
		t.checklist = checklist.get(t.name) or {"total": 0, "done": 0}
		t.deps = [d for d in (t.depends_on_tasks or "").split(",") if d]
		t.minutes = cint(t.custom_logged_minutes)
		t.closed = t.status in CLOSED_STATUSES
		t.waits = waits.get(t.name, 0)
		t.pop("depends_on_tasks", None)
	return tasks


def _row(name):
	rows = frappe.get_all("Task", filters={"name": name}, fields=TASK_FIELDS)
	return _decorate(rows)[0] if rows else None


@frappe.whitelist()
@_gated
def get_list(work_list):
	doc = frappe.get_doc("Work List", work_list)
	doc.check_permission("read")
	path = list_paths([work_list]).get(work_list) or {}
	access = P.space_access(doc.space)
	tasks = frappe.get_list(
		"Task",
		filters={"custom_work_list": work_list},
		fields=TASK_FIELDS,
		order_by="custom_sort_order asc, creation asc",
		limit_page_length=0,
	)
	return {
		"list": dict(
			path,
			archived=doc.archived,
			description=doc.description,
			list_template=doc.list_template,
			can_manage=access in P.MANAGE_ACCESS,
			can_edit=access in P.EDIT_ACCESS,
		),
		"statuses": get_statuses(path.get("template")),
		"tasks": _decorate(tasks),
	}


@frappe.whitelist()
@_gated
def get_my_tasks(include_done=0):
	"""Work Hub tasks assigned to the session user, across every Space."""
	status = ["in", ["Open", "Closed"]] if cint(include_done) else "Open"
	names = frappe.get_all(
		"ToDo",
		filters={"allocated_to": _user(), "reference_type": "Task", "status": status},
		pluck="reference_name",
	)
	tasks = []
	if names:
		tasks = frappe.get_all(
			"Task",
			filters={"name": ["in", list(set(names))], "custom_work_list": ["is", "set"]},
			fields=TASK_FIELDS,
			order_by="exp_end_date is null, exp_end_date asc, creation asc",
		)
		if not cint(include_done):
			tasks = [t for t in tasks if t.status not in CLOSED_STATUSES]
	paths = list_paths([t.custom_work_list for t in tasks])
	templates = {p["template"] for p in paths.values()}
	return {
		"tasks": _decorate(tasks),
		"paths": paths,
		"statuses": {t: get_statuses(t) for t in templates},
	}


# ── task drawer ───────────────────────────────────────────────────────────────


def _activity(name):
	items = []
	for v in frappe.get_all(
		"Version",
		filters={"ref_doctype": "Task", "docname": name},
		fields=["owner", "creation", "data"],
		order_by="creation desc",
		limit_page_length=40,
	):
		try:
			data = json.loads(v.data or "{}")
		except ValueError:
			continue
		for field, old, new in data.get("changed") or []:
			label = ACTIVITY_FIELDS.get(field)
			if not label:
				continue
			if field == "custom_work_list":
				old = frappe.db.get_value("Work List", old, "list_name") or old
				new = frappe.db.get_value("Work List", new, "list_name") or new
			items.append(
				{
					"by": v.owner,
					"at": v.creation,
					"text": _("changed {0} from {1} to {2}").format(
						label, frappe.bold(old or "—"), frappe.bold(new or "—")
					),
				}
			)
	for c in frappe.get_all(
		"Comment",
		filters={
			"reference_doctype": "Task",
			"reference_name": name,
			"comment_type": ["in", ACTIVITY_COMMENTS],
		},
		fields=["owner", "creation", "content", "comment_type"],
		order_by="creation desc",
		limit_page_length=40,
	):
		text = strip_html(c.content or "").strip()
		if text:
			items.append({"by": c.owner, "at": c.creation, "text": frappe.utils.escape_html(text)})
	items.sort(key=lambda i: get_datetime(i["at"]), reverse=True)
	return items[:40]


def _timer_payload(user=None):
	rows = frappe.get_all(
		"Work Time Log",
		filters={"user": user or _user(), "is_running": 1},
		fields=["name", "task", "subject", "work_list", "from_time"],
		limit_page_length=1,
	)
	if not rows:
		return None
	row = rows[0]
	row.seconds = max(0, int(time_diff_in_seconds(now_datetime(), row.from_time)))
	return row


@frappe.whitelist()
@_gated
def get_task(name):
	doc = frappe.get_doc("Task", name)
	doc.check_permission("read")
	if not doc.custom_work_list:
		return {"work_hub": 0, "name": doc.name, "route": f"/app/task/{doc.name}"}

	path = list_paths([doc.custom_work_list]).get(doc.custom_work_list) or {}
	statuses = get_statuses(path.get("template"))

	children = frappe.get_all(
		"Task",
		filters={"parent_task": name},
		fields=["name", "subject", "status", "custom_board_status", "exp_end_date", "priority"],
		order_by="custom_sort_order asc, creation asc",
	)
	child_names = [c.name for c in children]
	people = assignees_of([name] + child_names)
	for c in children:
		c.assignees = people.get(c.name, [])
		c.closed = c.status in CLOSED_STATUSES

	deps = []
	dep_names = [d.task for d in doc.depends_on if d.task and d.task not in child_names]
	if dep_names:
		found = {
			r.name: r
			for r in frappe.get_all(
				"Task",
				filters={"name": ["in", dep_names]},
				fields=["name", "subject", "status", "custom_board_status"],
			)
		}
		for dep in dep_names:
			r = found.get(dep)
			if r:
				deps.append(
					{
						"name": r.name,
						"subject": r.subject,
						"status": r.custom_board_status or r.status,
						"done": r.status in CLOSED_STATUSES,
					}
				)

	can_write = bool(doc.has_permission("write"))
	parent_subject = frappe.db.get_value("Task", doc.parent_task, "subject") if doc.parent_task else None
	my_logs = frappe.get_all(
		"Work Time Log",
		filters={"task": name, "user": _user(), "is_running": 0},
		fields=["name", "from_time", "minutes", "source", "note"],
		order_by="from_time desc",
		limit_page_length=5,
	)

	return {
		"work_hub": 1,
		"task": {
			"name": doc.name,
			"subject": doc.subject,
			"description": doc.description,
			"status": doc.status,
			"custom_board_status": doc.custom_board_status,
			"priority": doc.priority,
			"exp_start_date": doc.exp_start_date,
			"exp_end_date": doc.exp_end_date,
			"expected_time": doc.expected_time,
			"minutes": cint(doc.custom_logged_minutes),
			"project": doc.project,
			"parent_task": doc.parent_task,
			"parent_subject": parent_subject,
			"custom_work_list": doc.custom_work_list,
			"owner": doc.owner,
			"creation": doc.creation,
			"closed": doc.status in CLOSED_STATUSES,
		},
		"path": path,
		"statuses": statuses,
		"assignees": people.get(name, []),
		"open_assignees": open_assignees(name),
		"deps": deps,
		"checklist": [
			{"name": r.name, "item": r.item, "is_done": cint(r.is_done), "done_by": r.done_by}
			for r in doc.get("custom_checklist") or []
		],
		"subtasks": children,
		"comments": frappe.get_all(
			"Comment",
			filters={"reference_doctype": "Task", "reference_name": name, "comment_type": "Comment"},
			fields=["name", "content", "comment_email", "owner", "creation"],
			order_by="creation asc",
		),
		"activity": _activity(name),
		"files": frappe.get_all(
			"File",
			filters={"attached_to_doctype": "Task", "attached_to_name": name},
			fields=["name", "file_name", "file_url", "is_private", "file_size", "creation", "owner"],
			order_by="creation desc",
		),
		"my_logs": my_logs,
		"can_write": can_write,
		"can_delete": bool(doc.has_permission("delete")),
		"timer": _timer_payload(),
	}


# ── task changes ──────────────────────────────────────────────────────────────


def _todo_priority(priority):
	return "High" if priority in ("High", "Urgent") else ("Low" if priority == "Low" else "Medium")


def _assign(task, users):
	from frappe.desk.form import assign_to

	users = [u for u in users if u]
	if not users:
		return
	blocked = [u for u in users if not can_use(u)]
	if blocked:
		frappe.throw(
			_("{0} cannot use Work Hub yet, so they cannot be assigned.").format(", ".join(blocked)),
			title=_("Not assigned"),
		)
	assign_to.add(
		{
			"assign_to": users,
			"doctype": "Task",
			"name": task.name,
			"description": task.subject,
			"date": task.exp_end_date,
			"priority": _todo_priority(task.priority),
		}
	)


@frappe.whitelist()
@_gated
def create_task(work_list, subject, parent_task=None, board_status=None, assign_to_me=1, assignees=None,
		exp_end_date=None, priority=None):
	subject = (subject or "").strip()
	if not subject:
		frappe.throw(_("Give the task a title."))
	frappe.get_doc("Work List", work_list).check_permission("read")

	if parent_task:
		parent = frappe.get_doc("Task", parent_task)
		parent.check_permission("write")
		if parent.custom_work_list != work_list:
			frappe.throw(_("A subtask must be in the same list as its parent."))
		if not parent.is_group:
			# ERPNext only accepts children under a group task
			parent.db_set("is_group", 1, update_modified=False)

	statuses = get_statuses(template_of_list(work_list))
	task = frappe.new_doc("Task")
	task.update(
		{
			"subject": subject,
			"custom_work_list": work_list,
			"custom_board_status": match_status(statuses, board_status) or first_status(statuses),
			"priority": priority if priority in PRIORITIES else "Medium",
			"exp_end_date": getdate(exp_end_date) if exp_end_date else None,
			"parent_task": parent_task or None,
		}
	)
	task.insert()

	users = _parse(assignees) or ([_user()] if cint(assign_to_me) else [])
	_assign(task, list(dict.fromkeys(users)))
	return _row(task.name)


@frappe.whitelist()
@_gated
def update_task(name, field, value=None):
	if field not in EDITABLE:
		frappe.throw(_("{0} cannot be changed here.").format(field))
	doc = frappe.get_doc("Task", name)
	if field in ("exp_start_date", "exp_end_date"):
		value = getdate(value) if value else None
	elif field == "expected_time":
		value = flt(value) or 0
	elif field == "priority":
		if value not in PRIORITIES:
			frappe.throw(_("Pick a priority: {0}.").format(", ".join(PRIORITIES)))
	elif field == "subject":
		value = (value or "").strip()
		if not value:
			frappe.throw(_("Give the task a title."))
	doc.set(field, value)
	doc.save()
	return _row(doc.name)


@frappe.whitelist()
@_gated
def set_board_status(task, status):
	return update_task(task, "custom_board_status", status)


@frappe.whitelist()
@_gated
def set_dates(name, start=None, end=None):
	doc = frappe.get_doc("Task", name)
	doc.exp_start_date = getdate(start) if start else None
	doc.exp_end_date = getdate(end) if end else None
	doc.save()
	return _row(doc.name)


@frappe.whitelist()
@_gated
def move_card(name, status, prev=None, next=None):
	"""Board drag and drop: new column and position between two neighbours."""
	doc = frappe.get_doc("Task", name)
	prev_o = frappe.db.get_value("Task", prev, "custom_sort_order") if prev else None
	next_o = frappe.db.get_value("Task", next, "custom_sort_order") if next else None
	if prev_o is not None and next_o is not None:
		order = (flt(prev_o) + flt(next_o)) / 2
	elif prev_o is not None:
		order = flt(prev_o) + 1
	elif next_o is not None:
		order = flt(next_o) - 1
	else:
		order = doc.custom_sort_order
	doc.custom_board_status = status
	doc.custom_sort_order = order
	doc.save()
	return _row(doc.name)


@frappe.whitelist()
@_gated
def set_assignees(name, users):
	from frappe.desk.form import assign_to

	doc = frappe.get_doc("Task", name)
	doc.check_permission("write")
	wanted = list(dict.fromkeys(u for u in (_parse(users) or []) if u))
	current = open_assignees(name)
	_assign(doc, [u for u in wanted if u not in current])
	for u in current:
		if u not in wanted:
			assign_to.remove("Task", name, u)
	return _row(name)


@frappe.whitelist()
@_gated
def move_task(name, work_list):
	"""Move a task (and its subtasks) to another list."""
	doc = frappe.get_doc("Task", name)
	doc.check_permission("write")
	target = frappe.get_doc("Work List", work_list)
	if not P.can_edit_in_space(target.space):
		frappe.throw(_("You cannot add tasks to {0}.").format(frappe.bold(target.list_name)), frappe.PermissionError)
	old = get_statuses(template_of_list(doc.custom_work_list)) if doc.custom_work_list else []
	new = get_statuses(template_of_list(work_list))

	def place(task):
		label = match_status(new, task.custom_board_status) or first_status(
			new, category_of(old, task.custom_board_status)
		) or first_status(new)
		task.custom_work_list = work_list
		task.custom_board_status = label
		task.custom_sort_order = 0
		task.save()

	if doc.parent_task and frappe.db.get_value("Task", doc.parent_task, "custom_work_list") != work_list:
		doc.parent_task = None
	place(doc)
	for child in frappe.get_all("Task", filters={"parent_task": name}, pluck="name"):
		place(frappe.get_doc("Task", child))
	return _row(name)


@frappe.whitelist()
@_gated
def delete_task(name):
	doc = frappe.get_doc("Task", name)
	if frappe.get_all("Task", filters={"parent_task": name}, limit_page_length=1):
		frappe.throw(_("Delete or move its subtasks first."))
	doc.delete()
	return {"deleted": name}


@frappe.whitelist()
@_gated
def add_dependency(name, depends_on):
	if name == depends_on:
		frappe.throw(_("A task cannot wait on itself."))
	doc = frappe.get_doc("Task", name)
	frappe.get_doc("Task", depends_on).check_permission("read")
	if any(d.task == depends_on for d in doc.depends_on):
		return get_task(name)
	doc.append("depends_on", {"task": depends_on})
	doc.save()
	return get_task(name)


@frappe.whitelist()
@_gated
def remove_dependency(name, depends_on):
	doc = frappe.get_doc("Task", name)
	if frappe.db.get_value("Task", depends_on, "parent_task") == name:
		frappe.throw(_("Subtasks always block their parent. Close or move the subtask instead."))
	doc.depends_on = [d for d in doc.depends_on if d.task != depends_on]
	doc.save()
	return get_task(name)


@frappe.whitelist()
@_gated
def checklist(name, action, row=None, item=None, is_done=None):
	doc = frappe.get_doc("Task", name)
	rows = {r.name: r for r in doc.get("custom_checklist") or []}
	if action == "add":
		item = (item or "").strip()
		if not item:
			frappe.throw(_("Write the item first."))
		doc.append("custom_checklist", {"item": item})
	elif row not in rows:
		frappe.throw(_("That checklist item no longer exists. Refresh the task."))
	elif action == "toggle":
		r = rows[row]
		r.is_done = cint(is_done)
		r.done_by = _user() if r.is_done else None
		r.done_on = now_datetime() if r.is_done else None
	elif action == "rename":
		item = (item or "").strip()
		if not item:
			frappe.throw(_("Write the item first."))
		rows[row].item = item
	elif action == "remove":
		doc.remove(rows[row])
	else:
		frappe.throw(_("Unknown checklist action."))
	doc.save()
	return [
		{"name": r.name, "item": r.item, "is_done": cint(r.is_done), "done_by": r.done_by}
		for r in doc.get("custom_checklist") or []
	]


# ── time tracking ─────────────────────────────────────────────────────────────


def _stop_running(user, at=None, note=None):
	stopped = []
	for name in frappe.get_all("Work Time Log", filters={"user": user, "is_running": 1}, pluck="name"):
		log = frappe.get_doc("Work Time Log", name)
		log.is_running = 0
		log.source = "Timer"
		log.to_time = at(log) if callable(at) else (at or now_datetime())
		if note:
			log.note = note
		log.flags.ignore_permissions = True
		log.save()
		stopped.append(log.task)
	return stopped


def _check_can_log(task):
	doc = frappe.get_doc("Task", task)
	if not doc.has_permission("write"):
		frappe.throw(_("You can log time only on tasks you can edit."), frappe.PermissionError)
	return doc


@frappe.whitelist()
@_gated
def get_timer():
	return _timer_payload()


@frappe.whitelist()
@_gated
def start_timer(task):
	doc = _check_can_log(task)
	_stop_running(_user())
	log = frappe.new_doc("Work Time Log")
	log.update({"user": _user(), "task": doc.name, "from_time": now_datetime(), "is_running": 1, "source": "Timer"})
	log.insert(ignore_permissions=True)
	return _timer_payload()


@frappe.whitelist()
@_gated
def stop_timer():
	stopped = _stop_running(_user())
	return {
		"stopped": stopped,
		"minutes": {t: cint(frappe.db.get_value("Task", t, "custom_logged_minutes")) for t in stopped},
	}


@frappe.whitelist()
@_gated
def add_time(task, minutes, date=None, note=None):
	doc = _check_can_log(task)
	minutes = cint(minutes)
	if minutes <= 0:
		frappe.throw(_("Enter the minutes spent."))
	day = getdate(date) if date else getdate(nowdate())
	if day == getdate(nowdate()):
		start = add_to_date(now_datetime(), minutes=-minutes)
	else:
		start = get_datetime(f"{day} 09:00:00")
	log = frappe.new_doc("Work Time Log")
	log.update(
		{"user": _user(), "task": doc.name, "from_time": start, "minutes": minutes, "source": "Manual",
		 "note": (note or "").strip() or None}
	)
	log.insert(ignore_permissions=True)
	return {"minutes": cint(frappe.db.get_value("Task", doc.name, "custom_logged_minutes"))}


@frappe.whitelist()
@_gated
def delete_time_log(name):
	log = frappe.get_doc("Work Time Log", name)
	log.check_permission("delete")
	task = log.task
	log.delete()
	return {"minutes": cint(frappe.db.get_value("Task", task, "custom_logged_minutes"))}


# ── spaces, folders, lists ────────────────────────────────────────────────────


def _only_admin():
	if not P.is_admin():
		frappe.throw(_("Only Work Hub Admins can do this."), frappe.PermissionError)


def _members(rows):
	out = []
	for r in _parse(rows) or []:
		if r.get("user"):
			out.append({"user": r["user"], "space_role": r.get("space_role") or "Member"})
	return out


@frappe.whitelist()
@_gated
def get_space(space):
	doc = frappe.get_doc("Work Space", space)
	doc.check_permission("read")
	return {
		"name": doc.name,
		"space_name": doc.space_name,
		"color": doc.color,
		"icon": doc.icon,
		"is_private": doc.is_private,
		"status_template": doc.status_template,
		"description": doc.description,
		"members": [{"user": m.user, "space_role": m.space_role} for m in doc.members],
		"can_admin": P.is_admin(),
	}


@frappe.whitelist()
@_gated
def save_space(space_name, space=None, color=None, icon=None, is_private=0, status_template=None, members=None,
		description=None):
	_only_admin()
	space_name = (space_name or "").strip()
	if not space_name:
		frappe.throw(_("Give the Space a name."))
	if space:
		doc = frappe.get_doc("Work Space", space)
	else:
		doc = frappe.new_doc("Work Space")
		doc.space_name = space_name
		top = frappe.db.sql("select max(sort_order) from `tabWork Space`")[0][0]
		doc.sort_order = (top or 0) + 1
	doc.update(
		{
			"color": color or doc.color,
			"icon": icon,
			"is_private": cint(is_private),
			"status_template": status_template or doc.status_template,
			"description": description,
		}
	)
	if members is not None:
		doc.set("members", [])
		for m in _members(members):
			doc.append("members", m)
	doc.save() if space else doc.insert()
	if space and space_name != doc.space_name:
		new_name = frappe.rename_doc("Work Space", doc.name, space_name)
		frappe.db.set_value("Work Space", new_name, "space_name", space_name)
		return {"name": new_name}
	return {"name": doc.name}


@frappe.whitelist()
@_gated
def create_folder(space, folder_name):
	folder_name = (folder_name or "").strip()
	if not folder_name:
		frappe.throw(_("Give the folder a name."))
	_require_owner(space)
	top = frappe.db.sql("select max(sort_order) from `tabWork Folder` where space = %s", space)[0][0]
	doc = frappe.new_doc("Work Folder")
	doc.update({"space": space, "folder_name": folder_name, "sort_order": (top or 0) + 1})
	doc.insert()
	return {"name": doc.name}


@frappe.whitelist()
@_gated
def create_list(space, list_name, folder=None, project=None, status_template=None, list_template=None,
		start_date=None):
	list_name = (list_name or "").strip()
	if not list_name:
		frappe.throw(_("Give the list a name."))
	_require_owner(space)
	if list_template and not status_template:
		status_template = frappe.db.get_value("Work List Template", list_template, "status_template")
	top = frappe.db.sql(
		"select max(sort_order) from `tabWork List` where space = %s and ifnull(folder, '') = %s",
		(space, folder or ""),
	)[0][0]
	doc = frappe.new_doc("Work List")
	doc.update(
		{
			"space": space,
			"folder": folder or None,
			"list_name": list_name,
			"project": project or None,
			"status_template": status_template or None,
			"sort_order": (top or 0) + 1,
		}
	)
	doc.insert()
	if list_template:
		_apply_list_template(doc, list_template, start_date)
	return {"name": doc.name}


def _apply_list_template(list_doc, template, start_date=None):
	tpl = frappe.get_doc("Work List Template", template)
	start = getdate(start_date) if start_date else getdate(nowdate())
	first = first_status(get_statuses(template_of_list(list_doc.name)))
	created = {}
	for row in sorted(tpl.tasks, key=lambda r: r.idx):
		task = frappe.new_doc("Task")
		begin = add_days(start, cint(row.start_offset))
		task.update(
			{
				"subject": row.subject,
				"custom_work_list": list_doc.name,
				"custom_board_status": first,
				"priority": row.priority or "Medium",
				"expected_time": flt(row.expected_time),
				"description": row.description,
				"exp_start_date": begin,
				"exp_end_date": add_days(begin, max(1, cint(row.duration)) - 1),
				"custom_sort_order": row.idx,
			}
		)
		for line in (row.checklist or "").splitlines():
			if line.strip():
				task.append("custom_checklist", {"item": line.strip()})
		task.insert()
		created[row.idx] = task.name
	for row in tpl.tasks:
		if row.depends_on_row and created.get(row.depends_on_row):
			task = frappe.get_doc("Task", created[row.idx])
			task.append("depends_on", {"task": created[row.depends_on_row]})
			task.save()
	list_doc.db_set("list_template", template)


def _require_owner(space):
	"""Folders and lists are made and changed by the Space Owner, a Work Hub Admin or a System Manager."""
	if P.can_manage_space(space) or "System Manager" in frappe.get_roles():
		return
	frappe.throw(_("Only the Space owner can do this."), frappe.PermissionError)


def _check_node(doctype):
	if doctype not in NODE_TITLES:
		frappe.throw(_("Unknown item."))


@frappe.whitelist()
@_gated
def rename_node(doctype, name, title):
	_check_node(doctype)
	title = (title or "").strip()
	if not title:
		frappe.throw(_("The name cannot be empty."))
	if doctype == "Work Space":
		return save_space(title, space=name, **{
			k: v for k, v in get_space(name).items()
			if k in ("color", "icon", "is_private", "status_template", "description")
		})
	doc = frappe.get_doc(doctype, name)
	_require_owner(doc.space)
	doc.set(NODE_TITLES[doctype], title)
	doc.save()
	return {"name": doc.name}


@frappe.whitelist()
@_gated
def archive_node(doctype, name, archived=1):
	_check_node(doctype)
	if doctype == "Work Space":
		_only_admin()
	doc = frappe.get_doc(doctype, name)
	if doctype != "Work Space":
		_require_owner(doc.space)
	doc.archived = cint(archived)
	doc.save()
	return {"name": doc.name}


@frappe.whitelist()
@_gated
def move_node(doctype, name, direction):
	"""Move a space, folder or list one place up or down among its siblings."""
	_check_node(doctype)
	doc = frappe.get_doc(doctype, name)
	if doctype == "Work Space":
		_only_admin()
	else:
		_require_owner(doc.space)
	title = NODE_TITLES[doctype]
	filters = {"archived": 0}
	if doctype == "Work Folder":
		filters["space"] = doc.space
	elif doctype == "Work List":
		filters["space"] = doc.space
		filters["folder"] = doc.folder or ("is", "not set")
	siblings = frappe.get_all(doctype, filters=filters, fields=["name"], order_by=f"sort_order asc, {title} asc")
	order = [s.name for s in siblings]
	if name not in order:
		return {"name": name}
	i = order.index(name)
	j = i - 1 if direction == "up" else i + 1
	if 0 <= j < len(order):
		order[i], order[j] = order[j], order[i]
	for pos, sibling in enumerate(order, 1):
		frappe.db.set_value(doctype, sibling, "sort_order", pos, update_modified=False)
	return {"name": name}


@frappe.whitelist()
@_gated
def move_list(work_list, folder=None):
	doc = frappe.get_doc("Work List", work_list)
	_require_owner(doc.space)
	doc.folder = folder or None
	doc.save()
	return {"name": doc.name}


@frappe.whitelist()
@_gated
def update_list(work_list, project=None, status_template=None, description=None):
	doc = frappe.get_doc("Work List", work_list)
	_require_owner(doc.space)
	doc.project = project or None
	if status_template:
		doc.status_template = status_template
	doc.description = description
	doc.save()
	return {"name": doc.name}


# ── project strip ─────────────────────────────────────────────────────────────


@frappe.whitelist()
@_gated
def get_project_strip(work_list):
	doc = frappe.get_doc("Work List", work_list)
	doc.check_permission("read")
	if not doc.project:
		return None
	if not frappe.has_permission("Project", "read", doc.project):
		return {"project": doc.project, "restricted": 1}

	key = f"work_hub_strip:{doc.project}:{_user()}"
	cached = frappe.cache.get_value(key)
	if cached:
		return cached

	p = frappe.db.get_value(
		"Project",
		doc.project,
		["project_name", "status", "percent_complete", "expected_end_date", "total_costing_amount",
		 "total_purchase_cost", "total_consumed_material_cost", "total_expense_claim", "company"],
		as_dict=True,
	)
	out = {
		"project": doc.project,
		"project_name": p.project_name,
		"status": p.status,
		"percent_complete": flt(p.percent_complete),
		"expected_end_date": p.expected_end_date,
		"tracker": 0,
	}
	show_cost = False
	try:
		from cannabis_management.cannabis_management.page.project_tracker import project_tracker as pt

		roles = set(frappe.get_roles())
		show_cost = _user() == "Administrator" or bool(pt.COST_ROLES & roles)
		if _user() == "Administrator" or pt.PAGE_ROLES & roles:
			projects = pt.load_projects([doc.project])
			if projects:
				acc = pt.compute(projects, pt.get_settings())[doc.project]
				row = pt._row(acc, show_cost)
				out.update(
					tracker=1,
					stage=row.get("status"),
					ff_sent=row.get("ff_sent"),
					hash_pct=row.get("hash_pct"),
					rosin_pct=row.get("rosin_pct"),
					overall_pct=row.get("overall_pct"),
					cost=row.get("cost") if show_cost else None,
				)
	except Exception:
		frappe.log_error("Work Hub project strip", frappe.get_traceback())
	if show_cost and out.get("cost") is None:
		out["cost"] = sum(
			flt(p.get(f))
			for f in ("total_costing_amount", "total_purchase_cost", "total_consumed_material_cost", "total_expense_claim")
		)
	out["show_cost"] = show_cost
	if show_cost and p.company:
		out["currency"] = frappe.get_cached_value("Company", p.company, "default_currency")
	frappe.cache.set_value(key, out, expires_in_sec=600)
	return out


# ── My Dashboard: My Work ─────────────────────────────────────────────────────


@frappe.whitelist()
def get_my_dashboard():
	"""Everything the My Work section of My Dashboard shows, for the session user."""
	user = _user()
	if not can_use(user):
		return {"hidden": 1}
	today = getdate(nowdate())

	names = frappe.get_all(
		"ToDo",
		filters={"allocated_to": user, "reference_type": "Task", "status": "Open"},
		pluck="reference_name",
	)
	tasks = []
	if names:
		tasks = frappe.get_all(
			"Task",
			filters={"name": ["in", list(set(names))], "status": ["not in", CLOSED_STATUSES]},
			fields=["name", "subject", "status", "priority", "exp_end_date", "custom_board_status",
					"custom_work_list", "project"],
			order_by="exp_end_date asc, creation asc",
		)
	paths = list_paths([t.custom_work_list for t in tasks])
	colors = {}
	for template in {p["template"] for p in paths.values()}:
		colors[template] = {s["label"]: s["color"] for s in get_statuses(template)}

	groups = {"overdue": [], "today": [], "upcoming": [], "no_date": []}
	for t in tasks:
		path = paths.get(t.custom_work_list)
		row = {
			"name": t.name,
			"subject": t.subject,
			"status": (t.custom_board_status if path else None) or t.status,
			"color": (colors.get(path["template"], {}).get(t.custom_board_status) if path else None),
			"path": path["path"] if path else (t.project or _("Task")),
			"priority": t.priority,
			"due": t.exp_end_date,
			"work_hub": 1 if path else 0,
		}
		if not t.exp_end_date:
			groups["no_date"].append(row)
		elif getdate(t.exp_end_date) < today:
			groups["overdue"].append(row)
		elif getdate(t.exp_end_date) == today:
			groups["today"].append(row)
		else:
			groups["upcoming"].append(row)

	mentions = []
	for n in frappe.get_all(
		"Notification Log",
		filters={"for_user": user, "type": "Mention"},
		fields=["name", "subject", "email_content", "document_type", "document_name", "from_user", "read", "creation"],
		order_by="creation desc",
		limit_page_length=8,
	):
		mentions.append(
			{
				"name": n.name,
				"from_user": n.from_user,
				"title": strip_html(n.subject or "").strip(),
				"text": strip_html(n.email_content or "").strip()[:200],
				"document_type": n.document_type,
				"document_name": n.document_name,
				"read": n.read,
				"creation": n.creation,
			}
		)

	week_start = get_first_day_of_week(today)
	rows = frappe.db.sql(
		"""select task, max(subject) as subject, sum(minutes) as minutes from `tabWork Time Log`
		where user = %s and is_running = 0 and from_time >= %s group by task order by sum(minutes) desc""",
		(user, week_start),
		as_dict=True,
	)
	week = {r.task: {"task": r.task, "subject": r.subject, "minutes": cint(r.minutes)} for r in rows}
	timer = _timer_payload(user)
	if timer and getdate(timer.from_time) >= week_start:
		running = week.setdefault(timer.task, {"task": timer.task, "subject": timer.subject, "minutes": 0})
		running["minutes"] += math.ceil(timer.seconds / 60)
		running["running"] = 1
	week_rows = sorted(week.values(), key=lambda r: -r["minutes"])
	week_total = sum(r["minutes"] for r in week_rows)

	return {
		"counts": {
			"open": len(tasks),
			"overdue": len(groups["overdue"]),
			"today": len(groups["today"]),
			"week_minutes": week_total,
		},
		"groups": groups,
		"mentions": mentions,
		"week": {"start": week_start, "rows": week_rows, "total": week_total},
		"timer": timer,
	}
