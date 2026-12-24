"""Bank Tracking: the rules shared by the four bank doctypes and the page /app/bank-ledger.
Entries are typed by hand, like Cash Tracking. Nothing here reads or posts accounting entries."""
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, now_datetime

BANKS = {
	"7008": "Bank 7008 Tracking",
	"1115": "Bank 1115 Tracking",
	"0521": "Bank 0521 Tracking",
	"6502": "Bank 6502 Tracking",
}
OPENING_TYPE = "Opening Balance"
TRANSFER_TYPE = "Inter Bank Transaction"

USER_ROLE = "Bank Ledger User"
VIEW_ROLES = {USER_ROLE, "Accounts Manager", "System Manager"}
ENTRY_ROLES = {USER_ROLE}  # Administrator holds every role
PROCESS_ROLES = {"Accounts Manager", "System Manager"}


def has_role(roles):
	return bool(roles.intersection(frappe.get_roles()))


class BankEntry(Document):
	def before_insert(self):
		self.entered_by = frappe.session.user
		# an amended copy starts unprocessed
		self.processed, self.processed_by, self.processed_on = 0, None, None

	def validate(self):
		if not self.is_new():
			self.entered_by = self.get_db_value("entered_by")
		self.validate_amounts()
		self.validate_transfer()
		self.validate_single_opening()

	def before_update_after_submit(self):
		if self.has_value_changed("processed"):
			self.update(processed_values(self.processed))

	def before_cancel(self):
		if self.bank_transfer and self.flags.bank_transfer != self.bank_transfer:
			frappe.throw(
				_("This entry was created by Inter Bank Transaction {0}. Cancel the transfer instead.").format(
					frappe.utils.get_link_to_form("Inter Bank Transaction", self.bank_transfer)
				),
				title=_("Cancel the Transfer"),
			)

	def validate_amounts(self):
		self.money_in, self.money_out = flt(self.money_in, 2), flt(self.money_out, 2)
		if self.money_in < 0 or self.money_out < 0:
			frappe.throw(_("Amounts cannot be negative."))
		if self.money_in and self.money_out:
			frappe.throw(_("Fill only ONE of Money In or Money Out, not both."))
		if not self.money_in and not self.money_out:
			frappe.throw(_("Fill Money In or Money Out. The amount must be greater than zero."))

	def validate_transfer(self):
		if self.transaction_type != TRANSFER_TYPE and not self.bank_transfer:
			return
		# the flag is set only by Inter Bank Transaction itself
		if not self.flags.bank_transfer or self.flags.bank_transfer != self.bank_transfer:
			frappe.throw(_("Inter Bank Transaction entries are created only by an Inter Bank Transaction. Use + Inter Bank Transaction."))

	def validate_single_opening(self):
		if self.transaction_type != OPENING_TYPE:
			return
		# locked on submit, so two users cannot submit an opening balance at the same moment
		other = frappe.db.get_value(
			self.doctype,
			{"transaction_type": OPENING_TYPE, "docstatus": 1, "name": ["!=", self.name or ""]},
			"name",
			for_update=self.docstatus == 1,
		)
		if other:
			frappe.throw(
				_("This bank already has an Opening Balance: {0}.").format(
					frappe.utils.get_link_to_form(self.doctype, other)
				)
			)


def processed_values(processed):
	return {
		"processed": 1 if processed else 0,
		"processed_by": frappe.session.user if processed else None,
		"processed_on": now_datetime() if processed else None,
	}
