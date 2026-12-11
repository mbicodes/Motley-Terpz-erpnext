import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from cannabis_management.cash_management.doctype.loan_tracking.loan_tracking import (
    LOAN_TAKEN,
    cancel_safe_entry,
    make_safe_entry,
    update_loan_balance,
)


class LoanExpense(Document):
    def validate(self):
        loan = frappe.db.get_value(
            "Loan Tracking", self.loan,
            ["docstatus", "loan_type", "party_name", "business", "principal_amount", "safe_person"], as_dict=True,
        )
        if not loan or loan.docstatus != 1:
            frappe.throw(_("Loan {0} must be submitted before money can be spent from it.").format(self.loan))
        if loan.loan_type != LOAN_TAKEN:
            frappe.throw(_("Purchases can only be recorded against a Loan Taken."))
        self.party_name, self.business = loan.party_name, loan.business
        if flt(self.amount) <= 0:
            frappe.throw(_("Amount must be more than zero."))
        spent = flt(frappe.db.sql(
            "select sum(amount) from `tabLoan Expense` where loan=%s and docstatus=1 and name!=%s",
            (self.loan, self.name or ""))[0][0])
        left = flt(loan.principal_amount) - spent
        if flt(self.amount) > left + 0.005:
            frappe.throw(_("Only {0} of this loan is left to spend.").format(
                frappe.format_value(left, {"fieldtype": "Currency"})))
        if self.paid_from == "Safe" and not self.safe_person:
            from cannabis_management.cash_management.doctype.personal_cash_tracking.personal_cash_tracking import (
                get_default_safe_person,
            )
            self.safe_person = loan.safe_person or get_default_safe_person()
            if not self.safe_person:
                frappe.throw(_("No active Safe is set up. Please contact Finance."))

    def on_submit(self):
        if self.paid_from == "Safe":
            what = (self.description or "").strip()
            safe = make_safe_entry(
                safe_person=self.safe_person,
                money_in=0,
                money_out=flt(self.amount),
                business=self.business,
                notes=f"Bought with loan {self.loan} ({self.party_name}) — {self.name}: {what}"
                      + (f" — paid to {self.vendor}" if self.vendor else ""),
                receipt=self.receipt,
                links={"loan_entry": self.loan, "loan_expense": self.name},
                date=self.expense_date,
            )
            safe.db_set("transaction_type", self.category or "Loan")
            self.db_set("safe_entry", safe.name)
        update_loan_balance(self.loan)

    def on_cancel(self):
        cancel_safe_entry(self.safe_entry)
        update_loan_balance(self.loan)


@frappe.whitelist(methods=["POST"])
def create_loan_expense(values):
    from cannabis_management.cash_management.permissions import sees_all_loans

    if not sees_all_loans():
        frappe.throw(_("Not permitted."), frappe.PermissionError)
    values = frappe.parse_json(values) or {}
    keys = ("loan", "expense_date", "amount", "description", "vendor", "category", "paid_from", "paid_from_details", "receipt")
    doc = frappe.get_doc({"doctype": "Loan Expense", **{k: values.get(k) for k in keys if values.get(k) not in (None, "")}})
    doc.insert()
    doc.submit()
    msg = _("Recorded {0}.").format(doc.name)
    if doc.safe_entry:
        msg += " " + _("Safe entry {0} posted (Money Out).").format(doc.safe_entry)
    return {"name": doc.name, "safe_entry": doc.safe_entry, "message": msg}
