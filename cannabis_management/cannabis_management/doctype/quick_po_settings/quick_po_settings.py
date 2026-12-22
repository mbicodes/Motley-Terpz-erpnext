# Copyright (c) 2026, alltechvirtual.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class QuickPOSettings(Document):
	def validate(self):
		company = self.company
		for field in ("shipping_account", "sales_tax_account", "default_expense_account"):
			if self.get(field):
				self._same_company("Account", self.get(field), company)
		for field in ("new_item_group", "project_item_group"):
			if self.get(field) and frappe.db.get_value("Item Group", self.get(field), "is_group") is None:
				frappe.throw(_("Item Group {0} not found.").format(self.get(field)))
		if self.new_item_group and frappe.db.get_value("Item Group", self.new_item_group, "is_group"):
			frappe.throw(_("New Item Group must not be a group of groups."))
		if self.cost_center:
			self._same_company("Cost Center", self.cost_center, company)
		for row in self.warehouses:
			self._same_company("Warehouse", row.warehouse, company)
		if self.default_warehouse:
			self._same_company("Warehouse", self.default_warehouse, company)
			if self.default_warehouse not in [r.warehouse for r in self.warehouses]:
				self.append("warehouses", {"warehouse": self.default_warehouse})

	def _same_company(self, doctype, name, company):
		if frappe.db.get_value(doctype, name, "company") != company:
			frappe.throw(_("{0} {1} does not belong to {2}.").format(_(doctype), name, company))
