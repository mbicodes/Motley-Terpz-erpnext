"""Bank Tracking (route bank-ledger): every bank, transfers between banks and pending payments on one desk page.

Balances and rows come straight from the GL. Writing always goes through standard documents:
- transfer between two banks of one company: Journal Entry
- invoice paid / received in a bank of its own company: Payment Entry against the invoice
- invoice of a company without that bank (e.g. MTM): the bank is TSBC Ranch's, so two Journal
  Entries are posted, one per company, through the IC accounts (same as finance books them by hand)
The user's own Journal Entry / Payment Entry permissions apply; nothing ignores permissions.
"""

import re

import frappe
from frappe import _
from frappe.utils import cstr, flt, getdate, nowdate

ROLES = {"Accounts Manager", "Accounts User", "System Manager"}
BANK_ORDER = ["7008", "1115", "0521", "6502"]
BANK_OWNER = "TSBC Ranch"  # pays / receives for companies that do not have the bank
UNDO_SECONDS = 15 * 60

# the bank owner's and the invoice company's intercompany accounts, per invoice company
IC = {
	"Master Touch Manufacturing": {
		"owner_receivable": "IC Receivable MTM - TSBC",
		"owner_payable": "IC Payable - MTM - TSBC",
		"receivable": "IC Receivable - TSBC - MTM",
		"payable": "IC Payable - TSBC - MTM",
	},
	"Motley Terpz": {
		"owner_receivable": "IC Receivable Motley - TSBC",
		"owner_payable": "IC Payable MT - TSBC",
		"receivable": "IC Receivable - TSBC - MT",
		"payable": "Inter-Company Payable TSBC - MT",
	},
}


# ── access ────────────────────────────────────────────────────────────────


def _check():
	if frappe.session.user != "Administrator" and not ROLES & set(frappe.get_roles()):
		frappe.throw(_("You are not permitted to use this page."), frappe.PermissionError)


def _companies():
	"""Companies the user may see (Company user permissions), None = all."""
	allowed = frappe.permissions.get_user_permissions(frappe.session.user).get("Company")
	return {d.get("doc") for d in allowed} if allowed else None


def _check_company(*companies):
	allowed = _companies()
	for company in companies:
		if allowed is not None and company not in allowed:
			frappe.throw(_("You do not have access to {0}.").format(company), frappe.PermissionError)


def _banks():
	"""[{account, bank, company}] for the bank accounts named after their last four digits."""
	allowed, out = _companies(), []
	for a in frappe.get_all(
		"Account",
		filters={"account_type": "Bank", "is_group": 0, "disabled": 0},
		fields=["name", "company", "account_name"],
	):
		m = re.match(r"^Bank\s*-\s*(\d{4})$", cstr(a.account_name).strip())
		if m and (allowed is None or a.company in allowed):
			out.append(frappe._dict(account=a.name, bank=m.group(1), company=a.company))
	order = {b: i for i, b in enumerate(BANK_ORDER)}
	return sorted(out, key=lambda r: (order.get(r.bank, 99), r.bank, r.company))


def _account(bank, company):
	return next((b.account for b in _banks() if b.bank == cstr(bank) and b.company == company), None)


# ── reading ───────────────────────────────────────────────────────────────


@frappe.whitelist()
def get_data():
	_check()
	banks = _banks()
	allowed = _companies()
	today = getdate(nowdate())
	companies = frappe.get_all("Company", fields=["name", "abbr"], order_by="name")
	return {
		"today": cstr(today),
		"companies": [c for c in companies if allowed is None or c.name in allowed],
		"bank_owner": BANK_OWNER,
		"ic": [c for c in IC if allowed is None or {c, BANK_OWNER} <= allowed],
		"banks": _balances(banks),
		"rows": _rows(banks),
		"pay": _invoices("Purchase Invoice", allowed),
		"get": _invoices("Sales Invoice", allowed),
		"draft": _drafts(banks, allowed),
		"can_transfer": bool(frappe.has_permission("Journal Entry", "submit")),
		"can_pay": bool(frappe.has_permission("Payment Entry", "submit")),
	}


def _balances(banks):
	if not banks:
		return []
	sums = {
		r.account: r
		for r in frappe.db.sql(
			"""select account, sum(debit - credit) balance, max(posting_date) last
			from `tabGL Entry` where is_cancelled = 0 and account in %s group by account""",
			(tuple(b.account for b in banks),),
			as_dict=True,
		)
	}
	return [
		{**b, "balance": flt(sums[b.account].balance, 2) if b.account in sums else 0,
			"last": cstr(sums[b.account].last) if b.account in sums else ""}
		for b in banks
	]


def _rows(banks):
	"""Every bank entry there is, newest first; user is who made the voucher."""
	if not banks:
		return []
	by_account = {b.account: b for b in banks}
	accounts = tuple(by_account)
	gl = frappe.db.sql(
		"""select gl.posting_date, gl.account, gl.debit, gl.credit, gl.voucher_type, gl.voucher_no, gl.against,
			je.user_remark, pe.party_type, pe.party_name, pe.party, coalesce(je.owner, pe.owner, gl.owner) owner
		from `tabGL Entry` gl
		left join `tabJournal Entry` je on gl.voucher_type = 'Journal Entry' and je.name = gl.voucher_no
		left join `tabPayment Entry` pe on gl.voucher_type = 'Payment Entry' and pe.name = gl.voucher_no
		where gl.is_cancelled = 0 and gl.account in %(accounts)s
		order by gl.posting_date desc, gl.creation desc, gl.name desc""",
		{"accounts": accounts},
		as_dict=True,
	)
	suffixes = tuple(f" - {a}" for a in frappe.get_all("Company", pluck="abbr"))
	users = _user_names({r.owner for r in gl})
	out = []
	for r in gl:
		b = by_account[r.account]
		against = [x.strip() for x in cstr(r.against).split(",") if x.strip()]
		other = next((by_account[x] for x in against if x in by_account and x != r.account), None)
		if other and len(against) == 1:
			kind, detail = "Bank Transfer", _("Bank {0}").format(other.bank)
		elif r.voucher_type == "Payment Entry":
			kind = {
				("Customer", True): "Customer Receipt", ("Customer", False): "Customer Refund",
				("Supplier", False): "Supplier Payment", ("Supplier", True): "Supplier Refund",
			}.get((r.party_type, bool(flt(r.debit))), "Payment Entry")
			detail = r.party_name or r.party or ", ".join(against)
		else:
			kind = "Journal Entry" if r.voucher_type == "Journal Entry" else r.voucher_type
			detail = ", ".join(_strip(x, suffixes) for x in against[:2])
			if len(against) > 2:
				detail += _(" and {0} more").format(len(against) - 2)
		out.append({
			"date": cstr(r.posting_date), "bank": b.bank, "company": b.company,
			"in": flt(r.debit, 2), "out": flt(r.credit, 2),
			"dt": r.voucher_type, "no": r.voucher_no, "type": kind,
			"detail": detail, "note": cstr(r.user_remark).strip()[:500], "user": users[r.owner],
		})
	return out


def _user_names(ids):
	"""{user id: name to show}. Administrator is shared, so it is not shown as one person's name."""
	full = dict(frappe.get_all("User", filters={"name": ["in", list(ids)]}, fields=["name", "full_name"], as_list=True)) if ids else {}
	out = {}
	for user in ids:
		name = user if user == "Administrator" else cstr(full.get(user)).strip() or cstr(user).split("@")[0]
		out[user] = name.title() if name.islower() else name
	return out


def _strip(name, suffixes):
	for s in suffixes:
		if name.endswith(s):
			return name[: -len(s)].strip()
	return name


def _invoices(doctype, allowed):
	"""Open invoices of outside parties. Invoices between our own companies are not payments."""
	party, internal = (
		("supplier", "is_internal_supplier") if doctype == "Purchase Invoice" else ("customer", "is_internal_customer")
	)
	master = party.title()
	cond = "and i.company in %(companies)s" if allowed is not None else ""
	return frappe.db.sql(
		f"""select i.name no, ifnull(i.{party}_name, i.{party}) who, i.company,
			cast(ifnull(i.due_date, i.posting_date) as char) due, round(i.outstanding_amount, 2) amount
		from `tab{doctype}` i left join `tab{master}` p on p.name = i.{party}
		where i.docstatus = 1 and i.outstanding_amount > 0.004 and ifnull(p.{internal}, 0) = 0 {cond}
		order by due desc, i.name desc""",
		{"companies": tuple(allowed or [""])},
		as_dict=True,
	)


def _drafts(banks, allowed):
	"""Draft Payment Entries that touch a bank."""
	by_account = {b.account: b for b in banks}
	if not by_account:
		return []
	rows = frappe.db.sql(
		"""select name no, ifnull(party_name, party) who, company, cast(posting_date as char) due,
			round(paid_amount, 2) amount, payment_type, paid_from, paid_to
		from `tabPayment Entry` where docstatus = 0 and payment_type in ('Pay', 'Receive')
			and (paid_from in %(a)s or paid_to in %(a)s) order by posting_date desc, name desc""",
		{"a": tuple(by_account)},
		as_dict=True,
	)
	out = []
	for r in rows:
		if allowed is not None and r.company not in allowed:
			continue
		b = by_account.get(r.pop("paid_to") if r.payment_type == "Receive" else r.paid_from)
		if not b:
			continue
		twins = [x.no for x in rows if x.no != r.no and (x.who, x.company, x.due, x.amount, x.payment_type)
			== (r.who, r.company, r.due, r.amount, r.payment_type)]
		out.append({
			"no": r.no, "who": r.who, "company": r.company, "due": r.due, "amount": r.amount,
			"bank": b.bank, "inward": r.payment_type == "Receive",
			"flag": _("Possible duplicate of {0}").format(twins[0]) if twins else "",
			"blocked": _("Bank {0} belongs to {1}, not {2}. Correct this draft in ERPNext.").format(
				b.bank, b.company, r.company) if b.company != r.company else "",
		})
	return out


# ── writing ───────────────────────────────────────────────────────────────


def _amount(value):
	amount = flt(value, 2)
	if amount <= 0:
		frappe.throw(_("Enter an amount greater than zero."))
	return amount


def _once(request_id):
	"""A repeated click or a retried request must not post twice."""
	key = cstr(request_id).strip()
	if not re.fullmatch(r"[A-Za-z0-9-]{8,64}", key):
		frappe.throw(_("Reload the page and try again."))
	cache_key = frappe.cache.make_key(f"bank_ledger_req:{frappe.session.user}:{key}")
	if not frappe.cache.set(cache_key, 1, nx=True, ex=3600):
		frappe.throw(_("This entry was already sent. Refresh the page to see it."))
	# a failed attempt may be sent again
	frappe.db.after_rollback.add(lambda: frappe.cache.delete(cache_key))


def _journal(company, date, lines, remark):
	je = frappe.new_doc("Journal Entry")
	je.voucher_type = "Journal Entry"
	je.company = company
	je.posting_date = date
	je.cheque_no = "JE"
	je.cheque_date = date
	je.user_remark = remark
	cost_center = frappe.get_cached_value("Company", company, "cost_center")
	for line in lines:
		je.append("accounts", {"cost_center": cost_center, **line})
	je.insert()
	return je


def _remember(docs):
	"""Undo is offered only for what this user just posted here, for 15 minutes."""
	token = frappe.generate_hash(length=20)
	vouchers = [[d.doctype, d.name] for d in docs]
	frappe.cache.set_value(
		f"bank_ledger_undo:{token}", {"user": frappe.session.user, "vouchers": vouchers},
		expires_in_sec=UNDO_SECONDS,
	)
	return {"undo": token, "vouchers": vouchers}


@frappe.whitelist(methods=["POST"])
def transfer(from_bank, to_bank, company, amount, request_id, date=None, note=None):
	_check()
	_check_company(company)
	amount = _amount(amount)
	source, target = _account(from_bank, company), _account(to_bank, company)
	if cstr(from_bank) == cstr(to_bank):
		frappe.throw(_("From and To must be different banks."))
	if not source or not target:
		frappe.throw(_("{0} does not have both of these bank accounts.").format(company))
	_once(request_id)
	je = _journal(company, getdate(date or nowdate()), [
		{"account": target, "debit_in_account_currency": amount},
		{"account": source, "credit_in_account_currency": amount},
	], cstr(note).strip()[:500] or _("Interbank transfer"))
	je.submit()
	return _remember([je])


@frappe.whitelist(methods=["POST"])
def pay_invoice(doctype, name, bank, amount, request_id):
	"""Pay a Purchase Invoice from, or receive a Sales Invoice into, the bank."""
	_check()
	if doctype not in ("Purchase Invoice", "Sales Invoice"):
		frappe.throw(_("Choose a purchase or sales invoice."))
	amount = _amount(amount)
	inv = frappe.get_doc(doctype, name, for_update=True)
	_check_company(inv.company)
	if inv.docstatus != 1:
		frappe.throw(_("{0} is not submitted.").format(name))
	if amount > flt(inv.outstanding_amount, 2):
		frappe.throw(_("Amount is more than the pending {0}. Refresh the page.").format(
			frappe.utils.fmt_money(inv.outstanding_amount, currency="USD")))
	_once(request_id)
	account = _account(bank, inv.company)
	docs = [_payment_entry(inv, account, amount)] if account else _intercompany(inv, bank, amount)
	for d in docs:
		d.submit()
	return _remember(docs)


def _payment_entry(inv, account, amount):
	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

	pe = get_payment_entry(inv.doctype, inv.name, party_amount=amount, bank_account=account)
	pe.posting_date = pe.reference_date = nowdate()
	pe.reference_no = inv.name
	pe.set("deductions", [])  # no early payment discount: the amount typed is what the bank moved
	pe.paid_amount = pe.received_amount = amount
	left = amount
	for ref in pe.references:
		ref.allocated_amount = min(left, flt(ref.outstanding_amount or ref.allocated_amount, 2))
		left = flt(left - ref.allocated_amount, 2)
	if left:
		pe.references[0].allocated_amount += left
	pe.set("references", [r for r in pe.references if r.allocated_amount])
	pe.insert()
	if (pe.paid_to if pe.payment_type == "Receive" else pe.paid_from) != account:
		frappe.throw(_("The bank account could not be set. Record this payment in ERPNext."))
	return pe


def _internal(doctype, company):
	field = "is_internal_" + doctype.lower()
	party = frappe.db.get_value(doctype, {field: 1, "represents_company": company, "disabled": 0})
	if not party:
		frappe.throw(_("No internal {0} is set up for {1}.").format(_(doctype), company))
	return party


def _intercompany(inv, bank, amount):
	account, ic = _account(bank, BANK_OWNER), IC.get(inv.company)
	if not account or not ic:
		frappe.throw(_("{0} cannot use bank {1}. Choose another bank.").format(inv.company, bank))
	_check_company(BANK_OWNER)
	date, dr, cr = nowdate(), "debit_in_account_currency", "credit_in_account_currency"
	ref = {"reference_type": inv.doctype, "reference_name": inv.name}
	if inv.doctype == "Purchase Invoice":
		who = inv.supplier_name or inv.supplier
		remark = _("{0} paid from bank {1} for {2} ({3})").format(who, bank, inv.company, inv.name)
		owner = [
			{"account": ic["owner_receivable"], "party_type": "Customer", "party": _internal("Customer", inv.company), dr: amount},
			{"account": account, cr: amount},
		]
		other = [
			{"account": inv.credit_to, "party_type": "Supplier", "party": inv.supplier, dr: amount, **ref},
			{"account": ic["payable"], "party_type": "Supplier", "party": _internal("Supplier", BANK_OWNER), cr: amount},
		]
	else:
		who = inv.customer_name or inv.customer
		remark = _("{0} received in bank {1} for {2} ({3})").format(who, bank, inv.company, inv.name)
		owner = [
			{"account": account, dr: amount},
			{"account": ic["owner_payable"], "party_type": "Supplier", "party": _internal("Supplier", inv.company), cr: amount},
		]
		other = [
			{"account": ic["receivable"], "party_type": "Customer", "party": _internal("Customer", BANK_OWNER), dr: amount},
			{"account": inv.debit_to, "party_type": "Customer", "party": inv.customer, cr: amount, **ref},
		]
	return [_journal(BANK_OWNER, date, owner, remark), _journal(inv.company, date, other, remark)]


@frappe.whitelist(methods=["POST"])
def post_draft(name):
	"""Submit a draft Payment Entry exactly as it was saved."""
	_check()
	pe = frappe.get_doc("Payment Entry", name, for_update=True)
	_check_company(pe.company)
	if pe.docstatus != 0:
		frappe.throw(_("{0} is no longer a draft. Refresh the page.").format(name))
	account = pe.paid_to if pe.payment_type == "Receive" else pe.paid_from
	if account not in {b.account for b in _banks() if b.company == pe.company}:
		frappe.throw(_("The bank on {0} does not belong to {1}. Correct this draft in ERPNext.").format(name, pe.company))
	pe.submit()
	return {"vouchers": [[pe.doctype, pe.name]]}


@frappe.whitelist(methods=["POST"])
def undo(token):
	"""Cancel the documents of the last entry."""
	_check()
	key = f"bank_ledger_undo:{cstr(token)}"
	saved = frappe.cache.get_value(key)
	if not saved or saved.get("user") != frappe.session.user:
		frappe.throw(_("This entry can no longer be undone here. Cancel it in ERPNext."))
	for doctype, name in reversed(saved["vouchers"]):
		doc = frappe.get_doc(doctype, name, for_update=True)
		if doc.docstatus == 1:
			doc.cancel()
	frappe.db.after_commit.add(lambda: frappe.cache.delete_value(key))
