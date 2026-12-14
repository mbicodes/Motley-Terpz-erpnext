import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class SalesCommissionEntry(Document):
    def validate(self):
        dup = frappe.db.get_value(
            "Sales Commission Entry",
            {"sales_invoice": self.sales_invoice, "sales_person": self.sales_person, "name": ["!=", self.name or ""]},
        )
        if dup:
            frappe.throw(_("{0} already has commission row {1} for {2}.").format(self.sales_invoice, dup, self.sales_person))
        self.paid_amount = flt(sum(flt(p.amount) for p in self.payments), 2)
        if not self.accrual_journal_entry:
            self.outstanding_amount = 0
