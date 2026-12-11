import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, get_link_to_form

LOAN_TAKEN = "Loan Taken"
LOAN_GIVEN = "Loan Given"
SAFE_TYPE = "Loan"


class LoanTracking(Document):
    def validate(self):
        self.calculate_schedule()
        if self.cash_tracker_person:
            self.user = frappe.db.get_value("Cash Tracker Person", self.cash_tracker_person, "user")
            if not self.party_name:
                self.party_name = frappe.db.get_value("Cash Tracker Person", self.cash_tracker_person, "full_name")
        if self.through_safe:
            if not self.safe_person:
                from cannabis_management.cash_management.doctype.personal_cash_tracking.personal_cash_tracking import (
                    get_default_safe_person,
                )
                self.safe_person = get_default_safe_person()
            safe = self.safe_person and frappe.db.get_value(
                "Cash Tracker Person", self.safe_person, ["is_active", "allow_for_safe"], as_dict=True
            )
            if not safe or not safe.is_active or not safe.allow_for_safe:
                frappe.throw(_("Please select an active Safe."))
        if self.docstatus == 0:
            self.status = "Draft"
            self.outstanding_amount = self.total_amount

    def calculate_schedule(self):
        if flt(self.principal_amount) <= 0:
            frappe.throw(_("Loan Amount must be more than zero."))
        if flt(self.monthly_principal) <= 0:
            frappe.throw(_("Monthly Principal must be more than zero."))
        if flt(self.monthly_principal) > flt(self.principal_amount):
            frappe.throw(_("Monthly Principal cannot be more than the Loan Amount."))
        if flt(self.monthly_interest) < 0:
            frappe.throw(_("Monthly Interest cannot be negative."))
        self.months_to_pay = months_needed(self.principal_amount, self.monthly_principal)
        self.monthly_payment = flt(self.monthly_principal) + flt(self.monthly_interest)
        self.interest_amount = flt(self.monthly_interest) * self.months_to_pay
        self.total_amount = flt(self.principal_amount) + flt(self.interest_amount)

    def on_submit(self):
        if self.through_safe:
            safe = make_safe_entry(
                safe_person=self.safe_person,
                money_in=flt(self.principal_amount) if self.loan_type == LOAN_TAKEN else 0,
                money_out=flt(self.principal_amount) if self.loan_type == LOAN_GIVEN else 0,
                business=self.business,
                notes=f"{self.loan_type} — {self.party_name} — {self.name} (principal). {self.notes or ''}".strip(),
                receipt=self.receipt,
                links={"loan_entry": self.name},
                date=self.loan_date,
            )
            self.db_set("safe_entry", safe.name)
            frappe.msgprint(_("Safe entry {0} has been created.").format(get_link_to_form("Safe Cash Tracking", safe.name)), alert=True)
        update_loan_balance(self.name)

    def before_cancel(self):
        if frappe.db.exists("Loan Repayment", {"loan": self.name, "docstatus": 1}):
            frappe.throw(_("This loan has approved repayments. Cancel those first."))
        if frappe.db.exists("Loan Expense", {"loan": self.name, "docstatus": 1}):
            frappe.throw(_("This loan has purchases recorded against it. Cancel those first."))

    def on_cancel(self):
        for name in frappe.get_all("Loan Repayment", filters={"loan": self.name, "docstatus": 0, "status": "Pending Approval"}, pluck="name"):
            frappe.db.set_value("Loan Repayment", name, "status", "Cancelled")
        cancel_safe_entry(self.safe_entry)
        self.db_set("status", "Cancelled")


def months_needed(amount, monthly_principal):
    import math

    amount, monthly_principal = flt(amount, 2), flt(monthly_principal, 2)
    if monthly_principal <= 0:
        return 0
    return int(math.ceil(round(amount / monthly_principal, 6)))


def make_safe_entry(safe_person, money_in, money_out, business, notes, receipt, links, date=None):
    safe = frappe.get_doc({
        "doctype": "Safe Cash Tracking",
        "cash_tracker_person": safe_person,
        "transaction_date": date or frappe.utils.today(),
        "money_in": money_in,
        "money_out": money_out,
        "transaction_type": SAFE_TYPE,
        "business": business,
        "transaction_notes": notes,
        "receipt": receipt,
        **links,
    })
    safe.flags.ignore_permissions = True
    safe.insert()
    safe.submit()
    return safe


def cancel_safe_entry(name):
    if not name:
        return
    safe = frappe.get_doc("Safe Cash Tracking", name)
    if safe.docstatus != 1:
        return
    frappe.flags.from_loan_tracking = True
    try:
        safe.flags.ignore_permissions = True
        safe.cancel()
    finally:
        frappe.flags.from_loan_tracking = False


def update_loan_balance(loan):
    total, docstatus = frappe.db.get_value("Loan Tracking", loan, ["total_amount", "docstatus"])
    repaid = flt(frappe.db.sql(
        "select sum(amount) from `tabLoan Repayment` where loan=%s and docstatus=1", loan)[0][0])
    pending = flt(frappe.db.sql(
        "select sum(amount) from `tabLoan Repayment` where loan=%s and docstatus=0 and status='Pending Approval'", loan)[0][0])
    outstanding = flt(total) - repaid
    principal = flt(frappe.db.get_value("Loan Tracking", loan, "principal_amount"))
    spent = flt(frappe.db.sql(
        "select sum(amount) from `tabLoan Expense` where loan=%s and docstatus=1", loan)[0][0]) if frappe.db.table_exists("Loan Expense") else 0
    if docstatus == 2:
        status = "Cancelled"
    elif docstatus == 0:
        status = "Draft"
    elif outstanding <= 0.005:
        status = "Repaid"
    elif repaid:
        status = "Partially Repaid"
    else:
        status = "Open"
    frappe.db.set_value("Loan Tracking", loan, {
        "repaid_amount": repaid, "pending_amount": pending,
        "outstanding_amount": outstanding, "status": status,
        "spent_amount": spent, "available_amount": principal - spent,
    }, update_modified=False)
