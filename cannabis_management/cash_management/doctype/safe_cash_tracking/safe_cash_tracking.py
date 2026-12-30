import frappe
from frappe.model.document import Document

from cannabis_management.cash_management.doctype.motley_cash_tracking.motley_cash_tracking import (
    INVOICE_REQUIRED_TYPES,
    get_person_for_user,
    validate_money_in_out,
)

# These types show the Sales Order field; every other type shows Purchase Order.
# Keep the same list in depends_on of both fields (safe_cash_tracking.json) and in the .js file.
SALES_TYPES = (*INVOICE_REQUIRED_TYPES, "Collecting OLD AR")


class SafeCashTracking(Document):
    def validate(self):
        self.set_person_links()
        self.validate_safe_allowed()
        validate_money_in_out(self)
        self.keep_one_order()
        if self.transaction_type in INVOICE_REQUIRED_TYPES and not self.invoice_number:
            frappe.throw(
                f"Invoice # (Sales Order) is required for '{self.transaction_type}' transactions."
            )

    def keep_one_order(self):
        """An entry links a Sales Order or a Purchase Order, never both."""
        if self.transaction_type in SALES_TYPES:
            self.purchase_order = None
        elif self.purchase_order:
            self.invoice_number = None

    def before_cancel(self):
        if self.personal_entry and not frappe.flags.get("from_personal_reimbursement"):
            frappe.throw(
                frappe._("This entry was created by reimbursement {0}. Cancel that entry instead.").format(
                    self.personal_entry
                )
            )

        if (self.get("loan_entry") or self.get("loan_repayment") or self.get("loan_expense")) and not frappe.flags.get("from_loan_tracking"):
            frappe.throw(
                frappe._("This entry was created by {0}. Cancel that instead.").format(
                    self.get("loan_expense") or self.get("loan_repayment") or self.get("loan_entry")
                )
            )

    def validate_safe_allowed(self):
        from cannabis_management.cash_management.permissions import (
            can_use_safe,
            person_allows_safe,
        )

        if person_allows_safe(self.cash_tracker_person):
            return

        if not self.cash_tracker_person and can_use_safe():
            return

        who = self.cash_tracker_person or frappe.session.user
        frappe.throw(
            f"{who} is not allowed to file Safe entries. "
            "Tick <b>Allow For Safe</b> on their Cash Tracker Person record first.",
            frappe.PermissionError,
            title="Not allowed for Safe",
        )

    def set_person_links(self):
        if not self.cash_tracker_person:
            self.cash_tracker_person = get_person_for_user(frappe.session.user)
        if self.cash_tracker_person:
            person = frappe.db.get_value(
                "Cash Tracker Person", self.cash_tracker_person, ["user", "employee"], as_dict=True
            )
            self.user = person.user
            self.employee = person.employee
