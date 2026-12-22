# Copyright (c) 2026, alltechvirtual.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class QuickPOSettings(Document):
	def validate(self):
		company = self.company
		keys = set()
		for row in self.item_types:
			row.type_key = (row.type_key or "").strip().lower()
			if row.type_key in keys:
				frappe.throw(_("Item type key {0} is used twice.").format(row.type_key))
			keys.add(row.type_key)
			if row.expense_account:
				self._same_company("Account", row.expense_account, company)
			if row.select_from_items and not (row.item_groups or "").strip():
				frappe.throw(_("Item type {0} needs at least one item group.").format(row.label))
		for field in ("shipping_account", "sales_tax_account"):
			if self.get(field):
				self._same_company("Account", self.get(field), company)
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
