import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, now_datetime

from cannabis_management.cash_management.doctype.loan_tracking.loan_tracking import (
    LOAN_GIVEN,
    LOAN_TAKEN,
    cancel_safe_entry,
    make_safe_entry,
    update_loan_balance,
)

APPROVER_ROLE = "Reimbursement Approver"


class LoanRepayment(Document):
    def validate(self):
        loan = frappe.db.get_value(
            "Loan Tracking", self.loan,
            ["docstatus", "loan_type", "party_name", "business", "total_amount", "safe_person", "repay_from", "repay_from_details"], as_dict=True,
        )
        if not loan or loan.docstatus != 1:
            frappe.throw(_("Loan {0} must be submitted before a repayment can be requested.").format(self.loan))
        self.loan_type, self.party_name, self.business = loan.loan_type, loan.party_name, loan.business
        if not self.requested_by:
            self.requested_by = frappe.session.user
        if not self.status:
            self.status = "Pending Approval"
        if not self.repay_from:
            self.repay_from = loan.repay_from or "Safe"
            if not self.repay_from_details:
                self.repay_from_details = loan.repay_from_details
        if self.repay_from == "Safe" and not self.safe_person:
            from cannabis_management.cash_management.doctype.personal_cash_tracking.personal_cash_tracking import (
                get_default_safe_person,
            )
            self.safe_person = loan.safe_person or get_default_safe_person()
        if self.repay_from == "Safe" and not self.safe_person:
            frappe.throw(_("No active Safe is set up. Please contact Finance."))
        if flt(self.amount) <= 0:
            frappe.throw(_("Amount must be more than zero."))
        if self.status == "Pending Approval":
            others = flt(frappe.db.sql(
                """select sum(amount) from `tabLoan Repayment` where loan=%s and name!=%s
                   and (docstatus=1 or (docstatus=0 and status='Pending Approval'))""",
                (self.loan, self.name or ""))[0][0])
            left = flt(loan.total_amount) - others
            if flt(self.amount) > left + 0.005:
                frappe.throw(_("Amount is more than what is left on this loan ({0}), counting other pending requests.")
                             .format(frappe.format_value(left, {"fieldtype": "Currency"})))
        before = self.get_doc_before_save()
        if before and before.status != "Pending Approval" and self.docstatus == 0 and not self.flags.from_loan_action:
            frappe.throw(_("This request is {0} and cannot be changed.").format(before.status))

    def before_submit(self):
        if not self.flags.from_loan_action:
            frappe.throw(_("Loan repayments are submitted by approving them from the Safe panel."))

    def on_update(self):
        update_loan_balance(self.loan)

    def on_submit(self):
        update_loan_balance(self.loan)

    def on_cancel(self):
        cancel_safe_entry(self.safe_entry)
        self.db_set("status", "Cancelled")
        update_loan_balance(self.loan)

    def after_delete(self):
        update_loan_balance(self.loan)


def _is_requester(doc, user):
    if user == "Administrator":
        return False
    loan_user = frappe.db.get_value("Loan Tracking", doc.loan, "user")
    return user in (doc.requested_by, doc.owner, loan_user)


def can_act(doc, user=None):
    from cannabis_management.cash_management.permissions import sees_all_loans

    user = user or frappe.session.user
    return sees_all_loans(user) and not _is_requester(doc, user)


@frappe.whitelist(methods=["POST"])
def request_repayment(loan, amount, notes=None, request_date=None, repay_from=None, repay_from_details=None):
    from cannabis_management.cash_management.permissions import sees_all_loans

    if not sees_all_loans():
        frappe.throw(_("Not permitted."), frappe.PermissionError)
    doc = frappe.get_doc({
        "doctype": "Loan Repayment",
        "loan": loan,
        "amount": flt(amount),
        "notes": notes,
        "request_date": request_date or frappe.utils.today(),
        "status": "Pending Approval",
        "repay_from": repay_from,
        "repay_from_details": repay_from_details,
    })
    doc.insert()
    return {"name": doc.name, "message": _("Request {0} has been sent to the Safe for approval.").format(doc.name)}


@frappe.whitelist(methods=["POST"])
def loan_repayment_action(name, action, reason=None):
    if action not in ("Approve", "Reject"):
        frappe.throw(_("Unknown action."), frappe.PermissionError)
    status = frappe.db.get_value("Loan Repayment", name, "status", for_update=True)
    doc = frappe.get_doc("Loan Repayment", name)
    if status != "Pending Approval" or doc.docstatus != 0 or not can_act(doc):
        frappe.throw(_("You are not allowed to perform this action on this request."), frappe.PermissionError)

    doc.flags.from_loan_action = True
    doc.flags.ignore_permissions = True
    if action == "Reject":
        reason = (reason or "").strip()
        if not reason:
            frappe.throw(_("Please enter a reason for rejecting this request."))
        doc.status = "Rejected"
        doc.rejection_reason = reason
        doc.save()
        return {"status": doc.status, "message": _("Request rejected.")}

    doc.status = "Approved"
    doc.approved_by = frappe.session.user
    doc.approved_on = now_datetime()
    doc.submit()
    if doc.repay_from != "Safe":
        update_loan_balance(doc.loan)
        frappe.local.message_log = []
        where = doc.repay_from + (f" ({doc.repay_from_details})" if doc.repay_from_details else "")
        return {"status": "Approved", "safe_entry": None,
                "message": _("Approved. Recorded as paid through {0}; no Safe entry was created.").format(where)}
    verb = "Repayment to" if doc.loan_type == LOAN_TAKEN else "Recovery from"
    safe = make_safe_entry(
        safe_person=doc.safe_person,
        money_in=flt(doc.amount) if doc.loan_type == LOAN_GIVEN else 0,
        money_out=flt(doc.amount) if doc.loan_type == LOAN_TAKEN else 0,
        business=doc.business,
        notes=f"Loan {verb.lower()} {doc.party_name} — {doc.loan} / {doc.name}. "
              f"Approved by {frappe.utils.get_fullname(frappe.session.user)}. {doc.notes or ''}".strip(),
        receipt=doc.receipt,
        links={"loan_entry": doc.loan, "loan_repayment": doc.name},
    )
    doc.db_set("safe_entry", safe.name)
    update_loan_balance(doc.loan)
    frappe.local.message_log = []
    direction = "out of" if doc.loan_type == LOAN_TAKEN else "into"
    return {"status": "Approved", "safe_entry": safe.name,
            "message": _("Approved. Safe entry {0} posted ({1} the Safe).").format(safe.name, direction)}
