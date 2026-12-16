"""Time spent on a task, from the Work Hub timer or added by hand. Kept apart
from Timesheet because a Timesheet needs an Employee and not every user has one."""

import math

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_to_date, cint, get_datetime, time_diff_in_seconds

from cannabis_management.work_management.utils import update_task_minutes


class WorkTimeLog(Document):
	def validate(self):
		self.user = self.user or frappe.session.user
		if self.is_running:
			self.to_time = None
			self.minutes = 0
			other = frappe.db.exists(
				"Work Time Log", {"user": self.user, "is_running": 1, "name": ("!=", self.name)}
			)
			if other:
				frappe.throw(_("A timer is already running for {0}.").format(self.user))
			return

		if self.source == "Manual":
			if cint(self.minutes) <= 0:
				frappe.throw(_("Enter the minutes spent."))
			self.to_time = add_to_date(get_datetime(self.from_time), minutes=cint(self.minutes))
			return

		if not self.to_time:
			frappe.throw(_("A stopped timer needs an end time."))
		seconds = time_diff_in_seconds(self.to_time, self.from_time)
		if seconds < 0:
			frappe.throw(_("The end time is before the start time."))
		self.minutes = max(1, math.ceil(seconds / 60))

	def on_update(self):
		update_task_minutes(self.task)
		before = self.get_doc_before_save()
		if before and before.task != self.task:
			update_task_minutes(before.task)

	def on_trash(self):
		self.flags.task_to_update = self.task

	def after_delete(self):
		update_task_minutes(self.flags.task_to_update or self.task)
