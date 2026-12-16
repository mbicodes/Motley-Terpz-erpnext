"""Document hooks that tie Work Hub to the standard Task, ToDo, Comment and User."""

import frappe
from frappe import _
from frappe.utils import cint, nowdate, strip_html

from cannabis_management.work_management.utils import (
	CATEGORY_STATUS,
	CLOSED_STATUSES,
	STATUS_CATEGORY,
	category_of,
	first_status,
	get_statuses,
	match_status,
	notify,
	task_label,
	template_of_list,
	throw_bad_status,
)

from cannabis_management.work_management.access import can_use, is_open

MY_DASHBOARD = "My Dashboard"
USER_ROLE = "Work Hub User"


# ── Task ──────────────────────────────────────────────────────────────────────


def task_before_validate(doc, method=None):
	"""Board status -> standard status, project from the list, dependency guard.

	Runs before ERPNext's own Task.validate so its checks see the final status.
	"""
	if not doc.get("custom_work_list") or doc.get("is_template"):
		return

	wl = frappe.db.get_value(
		"Work List", doc.custom_work_list, ["space", "folder", "project"], as_dict=True
	)
	if not wl:
		frappe.throw(_("Work List {0} does not exist.").format(frappe.bold(doc.custom_work_list)))

	doc.custom_work_space = wl.space
	doc.custom_work_folder = wl.folder
	if wl.project and doc.project != wl.project:
		doc.project = wl.project

	statuses = get_statuses(template_of_list(doc.custom_work_list))
	is_new = doc.is_new()
	board_changed = is_new or doc.has_value_changed("custom_board_status")
	status_changed = (not is_new) and doc.has_value_changed("status")

	# Someone changed the status on the standard Task form: follow it on the board.
	if status_changed and not board_changed:
		wanted = STATUS_CATEGORY.get(doc.status)
		if wanted and category_of(statuses, doc.custom_board_status) != wanted:
			doc.custom_board_status = first_status(statuses, wanted) or doc.custom_board_status

	if not doc.custom_board_status:
		doc.custom_board_status = first_status(statuses)
	label = match_status(statuses, doc.custom_board_status)
	if not label:
		throw_bad_status(doc.custom_board_status, statuses)
	doc.custom_board_status = label

	new_status = CATEGORY_STATUS.get(category_of(statuses, label), "Open")

	if new_status == "Completed" and doc.status != "Completed":
		blockers = _open_dependencies(doc)
		if blockers:
			frappe.throw(
				_("This task is waiting on {0}. Finish or close it first.").format(
					", ".join(frappe.bold(b) for b in blockers)
				),
				title=_("Task is blocked"),
			)

	# ERPNext marks late tasks Overdue every night; keep that until the board
	# moves the task somewhere that is not just "still open".
	if not (doc.status == "Overdue" and new_status in ("Open", "Working") and not board_changed):
		doc.status = new_status

	if new_status == "Completed":
		doc.completed_on = doc.completed_on or nowdate()
		doc.completed_by = doc.completed_by or frappe.session.user
	elif doc.status not in CLOSED_STATUSES and doc.completed_on:
		# reopened
		doc.completed_on = None
		doc.completed_by = None

	if is_new and not doc.get("custom_sort_order"):
		top = frappe.db.sql(
			"select max(custom_sort_order) from `tabTask` where custom_work_list = %s", doc.custom_work_list
		)[0][0]
		doc.custom_sort_order = (top or 0) + 1


def _open_dependencies(doc) -> list[str]:
	names = [d.task for d in doc.get("depends_on") or [] if d.task]
	if not names:
		return []
	rows = frappe.get_all(
		"Task",
		filters={"name": ["in", names], "status": ["not in", CLOSED_STATUSES]},
		fields=["name", "subject"],
	)
	return [task_label(r.name, r.subject) for r in rows]


def task_on_update(doc, method=None):
	if not doc.get("custom_work_list"):
		return
	before = doc.get_doc_before_save()

	# keep the due date on the assignees' to-do entries
	if before is None or before.exp_end_date != doc.exp_end_date:
		frappe.db.sql(
			"""update `tabToDo` set date = %s
			where reference_type = 'Task' and reference_name = %s and status = 'Open'""",
			(doc.exp_end_date, doc.name),
		)

	if before is None:
		return

	# reopened: ERPNext closed the assignments when it was completed; open them again
	if before.status == "Completed" and doc.status not in CLOSED_STATUSES:
		for todo in frappe.get_all(
			"ToDo",
			filters={"reference_type": "Task", "reference_name": doc.name, "status": "Closed"},
			pluck="name",
		):
			t = frappe.get_doc("ToDo", todo)
			t.status = "Open"
			t.flags.ignore_permissions = True
			t.save()

	if before.status != "Completed" and doc.status == "Completed":
		_notify_dependents(doc)


def _notify_dependents(doc):
	"""Bell notification to assignees of tasks that were waiting on this one."""
	rows = frappe.db.sql(
		"""select distinct t.name, t.subject from `tabTask Depends On` d
		join `tabTask` t on t.name = d.parent
		where d.task = %s and t.status not in ('Completed', 'Cancelled')""",
		doc.name,
		as_dict=True,
	)
	for row in rows:
		dep_doc = frappe.get_doc("Task", row.name)
		still_open = [b for b in _open_dependencies(dep_doc)]
		if still_open:
			text = _("{0} is done. {1} is still waiting on {2}.").format(
				task_label(doc.name, doc.subject), task_label(row.name, row.subject), ", ".join(still_open)
			)
		else:
			text = _("{0} is done. {1} is no longer blocked.").format(
				task_label(doc.name, doc.subject), task_label(row.name, row.subject)
			)
		for user in frappe.get_all(
			"ToDo",
			filters={"reference_type": "Task", "reference_name": row.name, "status": "Open"},
			pluck="allocated_to",
		):
			if user != frappe.session.user and can_use(user):
				notify(user, text, task=row.name, link=f"/app/work-hub/task/{row.name}")


def task_on_trash(doc, method=None):
	frappe.db.delete("Work Time Log", {"task": doc.name})


# ── ToDo (assignments) ────────────────────────────────────────────────────────


def todo_before_insert(doc, method=None):
	"""An assignment's date is the task's due date, and its text the task's title."""
	if doc.reference_type != "Task" or not doc.reference_name:
		return
	task = frappe.db.get_value(
		"Task", doc.reference_name, ["custom_work_list", "exp_end_date", "subject"], as_dict=True
	)
	if not task or not task.custom_work_list:
		return
	doc.date = task.exp_end_date
	generic = _("Assignment for {0} {1}").format("Task", doc.reference_name)
	if not strip_html(doc.description or "").strip() or strip_html(doc.description or "").strip() == generic:
		doc.description = task.subject


def todo_after_insert(doc, method=None):
	if doc.reference_type != "Task" or doc.allocated_to == doc.assigned_by:
		return
	if not frappe.db.get_value("Task", doc.reference_name, "custom_work_list"):
		return
	_queue_slack(
		[doc.allocated_to],
		_("{0} assigned you a task: {1}").format(
			_full_name(doc.assigned_by), task_label(doc.reference_name)
		),
		doc.reference_name,
	)


# ── Comment (@mentions to Slack) ──────────────────────────────────────────────


def comment_after_insert(doc, method=None):
	if doc.comment_type != "Comment" or doc.reference_doctype != "Task":
		return
	if not frappe.db.get_value("Task", doc.reference_name, "custom_work_list"):
		return
	from frappe.desk.notifications import extract_mentions

	users = [u for u in extract_mentions(doc.content) if u != frappe.session.user]
	if users:
		_queue_slack(
			users,
			_("{0} mentioned you on {1}: {2}").format(
				_full_name(doc.owner), task_label(doc.reference_name), strip_html(doc.content or "")[:280]
			),
			doc.reference_name,
		)


def _full_name(user):
	return frappe.utils.get_fullname(user) if user else _("Someone")


def _queue_slack(users, text, task):
	users = [u for u in users if can_use(u)]
	if not users:
		return
	try:
		from cannabis_management.mt_dispatch import notify as dispatch_notify

		if not dispatch_notify.slack_enabled():
			return
	except Exception:
		return
	frappe.enqueue(
		"cannabis_management.work_management.task_hooks.send_slack",
		users=users,
		text=text,
		task=task,
		queue="short",
		enqueue_after_commit=True,
	)


def send_slack(users, text, task):
	"""Direct message through the MT Dispatch Slack bot. Best effort."""
	from cannabis_management.mt_dispatch.slack import client
	from cannabis_management.mt_dispatch.slack.identity import slack_id_for

	url = frappe.utils.get_url(f"/app/work-hub/task/{task}")
	for user in users:
		try:
			slack_id = slack_id_for(user)
			if not slack_id:
				continue
			channel = client.open_dm(slack_id)
			client.post(channel, f"{text}\n<{url}|Open in Work Hub>")
		except Exception:
			frappe.log_error("Work Hub Slack alert", frappe.get_traceback())


# ── User ──────────────────────────────────────────────────────────────────────


def user_before_insert(doc, method=None):
	"""New desk users land on My Dashboard."""
	if not doc.get("default_workspace") and frappe.db.exists("Workspace", MY_DASHBOARD):
		doc.default_workspace = MY_DASHBOARD


def user_on_update(doc, method=None):
	"""Once Work Hub is open, anyone who becomes a desk user gets Work Hub User."""
	if doc.user_type != "System User" or doc.name in ("Administrator", "Guest") or not is_open():
		return
	before = doc.get_doc_before_save()
	if before is not None and before.user_type == "System User":
		return
	if any(r.role == USER_ROLE for r in doc.roles) or not frappe.db.exists("Role", USER_ROLE):
		return
	row = doc.append("roles", {"role": USER_ROLE})
	row.db_insert()
	frappe.clear_cache(user=doc.name)
