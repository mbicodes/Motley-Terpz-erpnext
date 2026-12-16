"""A list of tasks. Sits in a Folder or directly under a Space; a list linked to
a Project gives that Project to every task in it."""

import frappe
from frappe import _
from frappe.model.document import Document

from cannabis_management.work_management.utils import (
	default_template,
	first_status,
	get_statuses,
	match_status,
)


class WorkList(Document):
	def validate(self):
		self.list_name = (self.list_name or "").strip()
		if self.folder:
			folder_space = frappe.db.get_value("Work Folder", self.folder, "space")
			if folder_space != self.space:
				frappe.throw(_("Folder {0} belongs to another Space.").format(frappe.bold(self.folder)))
		if not self.status_template:
			self.status_template = frappe.db.get_value("Work Space", self.space, "status_template") or default_template()
		clash = frappe.db.exists(
			"Work List",
			{
				"space": self.space,
				"folder": self.folder or ("is", "not set"),
				"list_name": self.list_name,
				"name": ("!=", self.name),
				"archived": 0,
			},
		)
		if clash:
			frappe.throw(_("There is already a list named {0} here.").format(frappe.bold(self.list_name)))

	def on_update(self):
		if self.is_new() or not self.get_doc_before_save():
			return
		before = self.get_doc_before_save()

		if before.project != self.project:
			frappe.db.sql(
				"update `tabTask` set project = %s where custom_work_list = %s",
				(self.project, self.name),
			)
			for project in {before.project, self.project} - {None, ""}:
				frappe.get_doc("Project", project).update_project()

		if before.folder != self.folder:
			frappe.db.sql(
				"update `tabTask` set custom_work_folder = %s where custom_work_list = %s",
				(self.folder, self.name),
			)

		if before.status_template != self.status_template:
			_remap_statuses(self.name, get_statuses(before.status_template), get_statuses(self.status_template))

	def on_trash(self):
		if frappe.db.exists("Task", {"custom_work_list": self.name}):
			frappe.throw(_("This list still has tasks. Archive it instead."))


def _remap_statuses(work_list, old, new):
	"""Tasks keep their status name when the new template has it, else move to
	the first status of the same category, else to the first status."""
	old_cat = {s["label"]: s["category"] for s in old}
	rows = frappe.db.sql(
		"select name, custom_board_status from `tabTask` where custom_work_list = %s", work_list, as_dict=True
	)
	for row in rows:
		if match_status(new, row.custom_board_status):
			continue
		target = first_status(new, old_cat.get(row.custom_board_status)) or first_status(new)
		frappe.db.set_value("Task", row.name, "custom_board_status", target, update_modified=False)
