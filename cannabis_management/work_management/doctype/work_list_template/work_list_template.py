import frappe
from frappe import _
from frappe.model.document import Document


class WorkListTemplate(Document):
	def validate(self):
		if not self.tasks:
			frappe.throw(_("Add at least one task."))
		count = len(self.tasks)
		for i, row in enumerate(self.tasks, 1):
			row.subject = (row.subject or "").strip()
			row.duration = max(1, row.duration or 1)
			row.start_offset = max(0, row.start_offset or 0)
			if row.depends_on_row and not (1 <= row.depends_on_row <= count and row.depends_on_row != i):
				frappe.throw(_("Row {0}: After Row # must point at another row of this table.").format(i))
