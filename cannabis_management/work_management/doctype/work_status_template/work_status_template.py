"""A set of board statuses. Each status has a category that sets the standard
Task status, so ERPNext reports keep working whatever the board calls things."""

import frappe
from frappe import _
from frappe.model.document import Document


class WorkStatusTemplate(Document):
	def validate(self):
		if not self.statuses:
			frappe.throw(_("Add at least one status."))
		seen = set()
		for i, row in enumerate(self.statuses, 1):
			row.status_label = (row.status_label or "").strip()
			if not row.status_label:
				frappe.throw(_("Row {0}: give the status a name.").format(i))
			key = row.status_label.lower()
			if key in seen:
				frappe.throw(_("Status {0} is listed twice.").format(frappe.bold(row.status_label)))
			seen.add(key)
			row.category = row.category or "Not Started"
			row.sort_order = i

		# statuses renamed in place: carry the new name onto existing tasks
		self._renames = []
		if not self.is_new():
			before = {r.name: r.status_label for r in (self.get_doc_before_save() or frappe._dict()).get("statuses", [])}
			for row in self.statuses:
				old = before.get(row.name)
				if old and old != row.status_label:
					self._renames.append((old, row.status_label))

	def on_update(self):
		if self.is_default:
			frappe.db.sql(
				"update `tabWork Status Template` set is_default = 0 where name != %s and is_default = 1",
				self.name,
			)
		if self._renames:
			lists = _lists_using(self.name)
			for old, new in self._renames:
				if lists:
					frappe.db.sql(
						"""update `tabTask` set custom_board_status = %s
						where custom_board_status = %s and custom_work_list in %s""",
						(new, old, lists),
					)

	def on_trash(self):
		if frappe.db.exists("Work Space", {"status_template": self.name}) or frappe.db.exists(
			"Work List", {"status_template": self.name}
		):
			frappe.throw(_("This template is used by a Space or List. Point them at another template first."))


def _lists_using(template):
	from cannabis_management.work_management.utils import default_template

	is_default = default_template() == template
	rows = frappe.db.sql(
		"""select wl.name from `tabWork List` wl
		left join `tabWork Space` ws on ws.name = wl.space
		where wl.status_template = %(t)s
			or (ifnull(wl.status_template, '') = '' and ws.status_template = %(t)s)
			or (%(d)s and ifnull(wl.status_template, '') = '' and ifnull(ws.status_template, '') = '')""",
		{"t": template, "d": 1 if is_default else 0},
	)
	return tuple(r[0] for r in rows)
