import frappe
from frappe import _
from frappe.model.document import Document

from cannabis_management.work_management.utils import DEFAULT_COLOR, default_template


class WorkSpace(Document):
	def validate(self):
		self.space_name = (self.space_name or "").strip()
		self.color = self.color or DEFAULT_COLOR
		self.icon = (self.icon or "").strip()[:2]
		if not self.status_template:
			self.status_template = default_template()
		seen = set()
		for row in self.members:
			if row.user in seen:
				frappe.throw(_("{0} is listed twice in Members.").format(frappe.bold(row.user)))
			seen.add(row.user)
			row.space_role = row.space_role or "Member"

	def on_trash(self):
		if frappe.db.exists("Work List", {"space": self.name}) or frappe.db.exists("Work Folder", {"space": self.name}):
			frappe.throw(_("This Space still has folders or lists. Archive it instead."))
