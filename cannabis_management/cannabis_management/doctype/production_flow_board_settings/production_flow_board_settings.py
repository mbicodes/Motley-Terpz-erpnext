from frappe.model.document import Document


class ProductionFlowBoardSettings(Document):
	def validate(self):
		if (self.ff_tolerance or 0) < 0 or (self.hash_tolerance or 0) < 0:
			import frappe

			frappe.throw(frappe._("Tolerances cannot be negative."))
