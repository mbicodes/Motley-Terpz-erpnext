# Copyright (c) 2026, alltechvirtual.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class QuickPOSettings(Document):
	def validate(self):
		seen = {self.company}
		self._check_accounts(self)
		for row in self.companies:
			if row.company in seen:
				frappe.throw(_("{0} is listed more than once.").format(row.company))
			seen.add(row.company)
			self._check_accounts(row)
		for field in ("new_item_group", "project_item_group"):
			if self.get(field) and frappe.db.get_value("Item Group", self.get(field), "is_group") is None:
				frappe.throw(_("Item Group {0} not found.").format(self.get(field)))
		if self.new_item_group and frappe.db.get_value("Item Group", self.new_item_group, "is_group"):
			frappe.throw(_("New Item Group must not be a group of groups."))
		for row in self.warehouses:
			company = frappe.db.get_value("Warehouse", row.warehouse, "company")
			if company not in seen:
				frappe.throw(_("Warehouse {0} belongs to {1}, which is not a company of this page.").format(
					row.warehouse, company))

	def _check_accounts(self, row):
		"""Accounts, cost center and default warehouse of one company (the main one or a table row)."""
		for field in ("shipping_account", "sales_tax_account", "default_expense_account"):
			if row.get(field):
				self._same_company("Account", row.get(field), row.company)
		if row.cost_center:
			self._same_company("Cost Center", row.cost_center, row.company)
		if row.default_warehouse:
			self._same_company("Warehouse", row.default_warehouse, row.company)
			if row.default_warehouse not in [r.warehouse for r in self.warehouses]:
				self.append("warehouses", {"warehouse": row.default_warehouse})

	def _same_company(self, doctype, name, company):
		if frappe.db.get_value(doctype, name, "company") != company:
			frappe.throw(_("{0} {1} does not belong to {2}.").format(_(doctype), name, company))
