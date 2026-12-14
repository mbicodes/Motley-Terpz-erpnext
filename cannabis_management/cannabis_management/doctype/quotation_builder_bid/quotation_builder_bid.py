import frappe
from frappe import _
from frappe.model.document import Document


class QuotationBuilderBid(Document):
	def validate(self):
		from cannabis_management.api.quotation_builder import EDITABLE, calculate, get_settings
		if self.is_new() or self.status in EDITABLE or self.flags.qb_allow_calc:
			if len(self.lines or []) > 20:
				frappe.throw(_("A bid can have at most 20 SKU lines."))
			calculate(self, get_settings())
		elif not self.flags.qb_status_change:
			frappe.throw(_("Bid {0} is {1} and locked. Use the Quotation Builder page.").format(self.name, self.status))
