import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from cannabis_management.cash_management.bank_tracking import BANKS, TRANSFER_TYPE


class InterBankTransaction(Document):
	"""Money moved between two banks: one Money Out entry and one Money In entry. Posts nothing to accounts."""

	def validate(self):
		self.amount = flt(self.amount, 2)
		if self.from_bank == self.to_bank:
			frappe.throw(_("From Bank and To Bank must be different."))
		if self.amount <= 0:
			frappe.throw(_("Amount must be greater than zero."))
		if self.docstatus == 0:
			self.from_doctype = self.from_entry = self.to_doctype = self.to_entry = None

	def on_submit(self):
		# an error in either entry rolls back the whole request, this transfer included
		self.make_entry("from", self.from_bank, "money_out")
		self.make_entry("to", self.to_bank, "money_in")

	def on_cancel(self):
		for side in ("from", "to"):
			entry = frappe.get_doc(self.get(f"{side}_doctype"), self.get(f"{side}_entry"))
			if entry.docstatus == 1:
				entry.flags.bank_transfer = self.name
				entry.cancel()

	def make_entry(self, side, bank, amount_field):
		entry = frappe.new_doc(BANKS[bank])
		entry.update({
			"transaction_date": self.transaction_date,
			amount_field: self.amount,
			"transaction_type": TRANSFER_TYPE,
			"business": self.business,
			"transaction_notes": self.transaction_notes,
			"receipt": self.receipt,
			"bank_transfer": self.name,
		})
		entry.flags.bank_transfer = self.name
		entry.insert()
		entry.submit()
		self.db_set({f"{side}_doctype": entry.doctype, f"{side}_entry": entry.name})
