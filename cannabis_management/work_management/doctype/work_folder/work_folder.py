import frappe
from frappe import _
from frappe.model.document import Document


class WorkFolder(Document):
	def validate(self):
		self.folder_name = (self.folder_name or "").strip()
		clash = frappe.db.exists(
			"Work Folder", {"space": self.space, "folder_name": self.folder_name, "name": ("!=", self.name)}
		)
		if clash:
			frappe.throw(_("This Space already has a folder named {0}.").format(frappe.bold(self.folder_name)))

	def on_trash(self):
		if frappe.db.exists("Work List", {"folder": self.name}):
			frappe.throw(_("This folder still has lists. Move or archive them first."))
