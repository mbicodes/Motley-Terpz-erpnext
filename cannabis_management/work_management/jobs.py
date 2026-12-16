"""Scheduled Work Hub jobs."""

import frappe
from frappe import _
from frappe.utils import add_to_date, get_url, getdate, now_datetime, nowdate

from cannabis_management.work_management.access import can_use
from cannabis_management.work_management.utils import notify, task_label

MAX_TIMER_HOURS = 12


def stop_stale_timers():
	"""Hourly: a timer left running over 12 hours is stopped at the 12-hour mark,
	so a forgotten timer does not book a whole day, and its owner is told."""
	cutoff = add_to_date(now_datetime(), hours=-MAX_TIMER_HOURS)
	for row in frappe.get_all(
		"Work Time Log",
		filters={"is_running": 1, "from_time": ["<", cutoff]},
		fields=["name", "user", "task", "subject", "from_time"],
	):
		log = frappe.get_doc("Work Time Log", row.name)
		log.is_running = 0
		log.to_time = add_to_date(log.from_time, hours=MAX_TIMER_HOURS)
		log.note = ((log.note or "") + "\n" + _("Stopped automatically after {0} hours.").format(MAX_TIMER_HOURS)).strip()
		log.flags.ignore_permissions = True
		log.save()
		notify(
			row.user,
			_("Your timer on {0} ran for {1} hours and was stopped. Check the time logged.").format(
				task_label(row.task, row.subject), MAX_TIMER_HOURS
			),
			task=row.task,
			from_user="Administrator",
			link=f"/app/work-hub/task/{row.task}",
		)
	frappe.db.commit()


def send_overdue_digest():
	"""Daily: one bell notification and one email per person listing their
	overdue Work Hub tasks."""
	rows = frappe.db.sql(
		"""select td.allocated_to as user, t.name, t.subject, t.exp_end_date, t.custom_board_status
		from `tabToDo` td join `tabTask` t on t.name = td.reference_name
		where td.reference_type = 'Task' and td.status = 'Open'
			and ifnull(t.custom_work_list, '') != ''
			and t.status not in ('Completed', 'Cancelled')
			and t.exp_end_date < %s
		order by t.exp_end_date asc""",
		nowdate(),
		as_dict=True,
	)
	by_user = {}
	for r in rows:
		by_user.setdefault(r.user, {})[r.name] = r
	today = getdate(nowdate())
	for user, tasks in by_user.items():
		if not frappe.db.get_value("User", user, "enabled") or not can_use(user):
			continue
		tasks = list(tasks.values())
		count = len(tasks)
		subject = (
			_("You have 1 overdue task in Work Hub")
			if count == 1
			else _("You have {0} overdue tasks in Work Hub").format(count)
		)
		try:
			notify(user, subject, task=tasks[0].name if count == 1 else None, from_user="Administrator",
				link="/app/work-hub")
			lines = "".join(
				"<tr><td style='padding:4px 10px'><a href='{url}'>{label}</a></td>"
				"<td style='padding:4px 10px'>{status}</td>"
				"<td style='padding:4px 10px;color:#b91c1c'>{due} ({days} days late)</td></tr>".format(
					url=get_url(f"/app/work-hub/task/{t.name}"),
					label=frappe.utils.escape_html(task_label(t.name, t.subject)),
					status=frappe.utils.escape_html(t.custom_board_status or ""),
					due=frappe.utils.formatdate(t.exp_end_date),
					days=(today - getdate(t.exp_end_date)).days,
				)
				for t in tasks
			)
			frappe.sendmail(
				recipients=[user],
				subject=subject,
				message=(
					f"<p>{_('These tasks assigned to you are past their due date:')}</p>"
					f"<table style='border-collapse:collapse'>{lines}</table>"
					f"<p><a href='{get_url('/app/work-hub')}'>{_('Open Work Hub')}</a></p>"
				),
				now=False,
			)
		except Exception:
			frappe.log_error("Work Hub overdue digest", frappe.get_traceback())
	frappe.db.commit()
