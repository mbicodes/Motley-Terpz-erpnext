"""Commission Dashboard: Sales Commission Entry rows (one per Sales Invoice per sales person), the accrual and payment
Journal Entries posted from the page, the payables ledger and the rep statement.

Rule: commission = invoice base_net_total x Sales Team share % x Sales Person commission_rate %, frozen when the
invoice is submitted. Credit notes give a negative row. Internal / intercompany customers get no row."""

import json
from collections import OrderedDict, defaultdict

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, nowdate

DT = "Sales Commission Entry"
SETTINGS = "Commission Settings"
WRITE_ROLES = ("Accounts Manager", "System Manager")
VIEW_ALL_ROLES = WRITE_ROLES + ("Sales Manager",)
LOCKED = ("Accrued", "Partly Paid", "Paid")
PREFIX_ACCRUAL = "Commission payable"
PREFIX_PAYMENT = "Commission payment"
PREFIX_REVERSAL = "Commission reversal"
BACKFILL_FROM = "2026-11-01"


# ---------------------------------------------------------------- access

def _roles(user=None):
    return set(frappe.get_roles(user or frappe.session.user))


def can_write(user=None):
    return bool(_roles(user) & set(WRITE_ROLES))


def _require_write():
    if not can_write():
        frappe.throw(_("Only Accounts Manager or System Manager can do this."), frappe.PermissionError)


def own_sales_persons(user=None):
    """None = may see every rep. Otherwise the Sales Persons linked to the user's Employee."""
    user = user or frappe.session.user
    if user == "Administrator" or _roles(user) & set(VIEW_ALL_ROLES):
        return None
    employees = frappe.get_all("Employee", filters={"user_id": user}, pluck="name")
    if not employees:
        return []
    return frappe.get_all("Sales Person", filters={"employee": ["in", employees]}, pluck="name")


def entry_query_conditions(user=None):
    sps = own_sales_persons(user)
    if sps is None:
        return ""
    if not sps:
        return "1=0"
    return "`tabSales Commission Entry`.sales_person in ({})".format(", ".join(frappe.db.escape(s) for s in sps))


def entry_has_permission(doc, ptype="read", user=None):
    sps = own_sales_persons(user)
    if sps is None:
        return True
    return ptype == "read" and doc.sales_person in sps


# ---------------------------------------------------------------- helpers

def _rate(value):
    try:
        return flt(str(value or "").replace("%", "").strip())
    except Exception:
        return 0.0


def _excluded_customers():
    from cannabis_management.api.jamie import _get_excluded_customers

    return set(_get_excluded_customers())


def _money(n, places=2):
    s = "{:,.2f}".format(abs(flt(n)))
    if places == 0 and s.endswith(".00"):
        s = s[:-3]
    return ("-$" if flt(n) < 0 else "$") + s


def _pct(n):
    return "{:g}%".format(flt(n, 4))


def _settings_row(company):
    row = frappe.db.get_value(
        "Commission Settings Company", {"parent": SETTINGS, "company": company},
        ["expense_account", "payable_account", "default_payment_account", "cost_center"], as_dict=True,
    )
    if not row or not row.expense_account or not row.payable_account:
        frappe.throw(_("Set the commission accounts for {0} in Commission Settings first.").format(company))
    if not row.cost_center:
        row.cost_center = frappe.get_cached_value("Company", company, "cost_center")
    return row


def _parse_list(entries):
    if isinstance(entries, str):
        entries = json.loads(entries) if entries.strip().startswith("[") else [e.strip() for e in entries.split(",")]
    return [e for e in (entries or []) if e]


def _lock(entries):
    names = _parse_list(entries)
    if not names:
        frappe.throw(_("Select at least one commission row."))
    frappe.db.sql("select name from `tabSales Commission Entry` where name in %s for update", (tuple(names),))
    docs = [frappe.get_doc(DT, n) for n in names]
    sps = own_sales_persons()
    if sps is not None:
        frappe.throw(_("Not permitted."), frappe.PermissionError)
    return docs


def _employee_label(doc):
    return "{} ({})".format(doc.sales_person, doc.employee or "no employee")


# ---------------------------------------------------------------- building rows from an invoice

def _team(si):
    team = [(r.sales_person, flt(r.allocated_percentage)) for r in si.get("sales_team") or [] if r.sales_person]
    if not team and si.is_return and si.return_against:
        team = [tuple(r) for r in frappe.db.sql(
            "select sales_person, allocated_percentage from `tabSales Team` "
            "where parenttype='Sales Invoice' and parent=%s and ifnull(sales_person,'')!='' order by idx",
            si.return_against)]
    return [(sp, share) for sp, share in team if share > 0]


def _wanted_rows(si):
    """{sales_person: values} the invoice should have. Empty for excluded customers."""
    if si.customer in _excluded_customers():
        return OrderedDict()
    out = OrderedDict()
    net = flt(si.base_net_total)
    for sp, share in _team(si):
        info = frappe.db.get_value("Sales Person", sp, ["employee", "commission_rate"], as_dict=True) or {}
        rate = _rate(info.get("commission_rate"))
        out[sp] = frappe._dict(
            sales_invoice=si.name, is_return=cint(si.is_return), posting_date=si.posting_date, company=si.company,
            customer=si.customer, sales_person=sp, employee=info.get("employee"), net_amount=net,
            share_percent=share, commission_rate=rate, no_rate=0 if rate > 0 else 1,
            commission_amount=flt(net * share / 100.0 * rate / 100.0, 2),
        )
    return out


def sync_invoice(si, rebuild=False, rerate_no_rate=False):
    """Create the missing commission rows of a submitted invoice. rebuild: make Earned rows match the current Sales
    Team (blocks if an Accrued / Paid row would change). rerate_no_rate: Earned rows with no rate take today's rate."""
    if isinstance(si, str):
        si = frappe.get_doc("Sales Invoice", si)
    if si.docstatus != 1:
        return 0
    wanted = _wanted_rows(si)
    existing = {r.sales_person: r for r in frappe.get_all(
        DT, filters={"sales_invoice": si.name},
        fields=["name", "sales_person", "status", "share_percent", "no_rate", "commission_amount"])}
    _sync_header(si.name)

    if rebuild:
        for sp, row in existing.items():
            if row.status not in LOCKED:
                continue
            w = wanted.get(sp)
            if not w or abs(flt(w.share_percent) - flt(row.share_percent)) > 0.0001:
                frappe.throw(_("Commission is already accrued for this invoice."), title=_("Commission accrued"))
        for w in wanted.values():
            if w.sales_person not in existing and any(r.status in LOCKED for r in existing.values()):
                frappe.throw(_("Commission is already accrued for this invoice."), title=_("Commission accrued"))

    changed = 0
    for sp, w in wanted.items():
        row = existing.get(sp)
        if not row:
            doc = frappe.get_doc(dict(doctype=DT, status="Earned", paid_amount=0, outstanding_amount=0, **w))
            doc.flags.ignore_permissions = True
            doc.insert()
            changed += 1
        elif row.status == "Earned" and (rebuild or (rerate_no_rate and row.no_rate and not w.no_rate)):
            doc = frappe.get_doc(DT, row.name)
            if not (rerate_no_rate and row.no_rate and not w.no_rate):
                # rate stays frozen at what it was on submit; only share / net change
                w.commission_rate, w.no_rate = flt(doc.commission_rate), cint(doc.no_rate)
                w.commission_amount = flt(w.net_amount * w.share_percent / 100.0 * w.commission_rate / 100.0, 2)
            if any(flt(doc.get(k)) != flt(w.get(k)) for k in ("share_percent", "commission_rate", "commission_amount", "net_amount")) \
                    or doc.employee != w.employee:
                doc.update(w)
                doc.flags.ignore_permissions = True
                doc.save()
                changed += 1
    if rebuild:
        for sp, row in existing.items():
            if sp not in wanted and row.status == "Earned":
                frappe.delete_doc(DT, row.name, ignore_permissions=True, force=True)
                changed += 1
    return changed


def _sync_header(invoice=None):
    """Rows carry the invoice's posting date, customer and company, whatever their status. An invoice's posting date
    can be moved after its rows were made, so copy it again. invoice=None: every row."""
    cond, vals = "", {}
    if invoice:
        cond, vals = " and e.sales_invoice=%(si)s", {"si": invoice}
    stale = frappe.db.sql("""select e.name from `tabSales Commission Entry` e
        join `tabSales Invoice` si on si.name=e.sales_invoice
        where (e.posting_date <=> si.posting_date) = 0 or (e.customer <=> si.customer) = 0
            or (e.company <=> si.company) = 0{}""".format(cond), vals, pluck=True)
    if stale:
        frappe.db.sql("""update `tabSales Commission Entry` e join `tabSales Invoice` si on si.name=e.sales_invoice
            set e.posting_date=si.posting_date, e.customer=si.customer, e.company=si.company
            where e.name in %s""", (tuple(stale),))
    return stale


# ---------------------------------------------------------------- Sales Invoice hooks

def on_invoice_submit(doc, method=None):
    sync_invoice(doc)


def on_invoice_update_after_submit(doc, method=None):
    """Sales Team edited on a submitted invoice. Does nothing unless the team really differs from the rows."""
    if doc.customer in _excluded_customers():
        return
    team = {sp: share for sp, share in _team(doc)}
    rows = {r.sales_person: flt(r.share_percent) for r in frappe.get_all(
        DT, filters={"sales_invoice": doc.name, "status": ["!=", "Cancelled"]}, fields=["sales_person", "share_percent"])}
    if set(team) == set(rows) and all(abs(team[sp] - rows[sp]) < 0.0001 for sp in team):
        return
    sync_invoice(doc, rebuild=True)


def before_sales_team_change(name, rows):
    """Called by the Sales Team button before it rewrites a submitted invoice's team."""
    current = {r.sales_person: r for r in frappe.get_all(
        DT, filters={"sales_invoice": name, "status": ["in", LOCKED]}, fields=["sales_person", "share_percent"])}
    if not current:
        return
    new = {sp: flt(pct) for sp, pct in rows}
    if set(new) != set(current) or any(abs(new[sp] - flt(current[sp].share_percent)) > 0.0001 for sp in current):
        frappe.throw(_("Commission is already accrued for this invoice."), title=_("Commission accrued"))


def after_sales_team_change(name):
    si = frappe.get_doc("Sales Invoice", name)
    if si.docstatus == 1:
        sync_invoice(si, rebuild=True)


def on_invoice_cancel(doc, method=None):
    for name in frappe.get_all(DT, filters={"sales_invoice": doc.name, "status": ["!=", "Cancelled"]}, pluck="name"):
        e = frappe.get_doc(DT, name)
        if e.accrual_journal_entry:
            je = _post_reversal(e, doc)
            e.reversal_journal_entry = je.name
            e.outstanding_amount = flt(-flt(e.paid_amount), 2)
            if flt(e.paid_amount):
                e.notes = ((e.notes or "") + "\n" if e.notes else "") + _(
                    "Invoice cancelled after {0} was paid: the rep owes it back.").format(_money(e.paid_amount))
        else:
            e.outstanding_amount = 0
        e.status = "Cancelled"
        e.flags.ignore_permissions = True
        e.save()


# ---------------------------------------------------------------- journal entries

def _line(account, amount, cost_center, remark, party=None):
    """amount > 0 = debit, < 0 = credit."""
    row = {
        "account": account, "cost_center": cost_center, "user_remark": remark,
        "debit_in_account_currency": flt(amount, 2) if amount > 0 else 0,
        "credit_in_account_currency": flt(-amount, 2) if amount < 0 else 0,
    }
    if party:
        row.update(party_type="Employee", party=party)
    return row


def _make_je(company, posting_date, remark, lines, entries, title, **extra):
    je = frappe.get_doc({
        "doctype": "Journal Entry", "voucher_type": "Journal Entry", "company": company,
        "posting_date": posting_date or nowdate(), "user_remark": remark, "title": title[:140],
        "accounts": lines, "custom_is_commission": 1, "custom_commission_entries": ", ".join(entries), **extra,
    })
    je.flags.ignore_permissions = True
    je.insert()
    je.submit()
    return je


def _invoice_bit(e):
    return "{} ({}, net {}, {} x {}) = {}".format(
        e.sales_invoice, e.customer, _money(e.net_amount, 0), _pct(e.share_percent), _pct(e.commission_rate),
        _money(e.commission_amount))


def _post_reversal(e, si):
    s = _settings_row(e.company)
    amt = flt(e.commission_amount, 2)
    remark = "{} | {} | {} cancelled | {} | {}".format(
        PREFIX_REVERSAL, _employee_label(e), e.sales_invoice, e.name, _money(amt))
    lines = [
        _line(s.payable_account, amt, s.cost_center, e.sales_invoice + " cancelled", e.employee),
        _line(s.expense_account, -amt, s.cost_center, e.sales_invoice + " cancelled"),
    ]
    return _make_je(e.company, nowdate(), remark, lines, [e.name], "Commission reversal - " + e.sales_person)


@frappe.whitelist(methods=["POST"])
def create_payable(entries, posting_date=None, note=None):
    _require_write()
    docs = _lock(entries)
    done = [d.name for d in docs if d.status != "Earned"]
    if done:
        frappe.throw(_("Already accrued: {0}").format(", ".join(done)))
    skipped = [d for d in docs if not flt(d.commission_amount)]
    docs = [d for d in docs if flt(d.commission_amount)]
    if not docs:
        frappe.throw(_("Nothing to accrue: every selected row is $0 (No rate)."))

    groups = OrderedDict()
    for d in sorted(docs, key=lambda d: (d.sales_person, d.company, str(d.posting_date), d.name)):
        groups.setdefault((d.sales_person, d.company), []).append(d)

    for (sp, company), rows in groups.items():
        if flt(sum(flt(r.commission_amount) for r in rows), 2) <= 0:
            frappe.throw(_("{0} in {1}: Net commission is negative. Adjust before accrual.").format(sp, company))
        missing = [r.name for r in rows if not r.employee]
        if missing:
            frappe.throw(_("Link Sales Person {0} to an Employee first (rows {1}).").format(sp, ", ".join(missing)))
        _settings_row(company)

    out = []
    for (sp, company), rows in groups.items():
        s = _settings_row(company)
        emp = rows[0].employee
        total = flt(sum(flt(r.commission_amount) for r in rows), 2)
        lines = []
        for r in rows:
            amt = flt(r.commission_amount, 2)
            bit = "{} {}".format(r.sales_invoice, r.customer)
            lines.append(_line(s.expense_account, amt, s.cost_center, bit))
            lines.append(_line(s.payable_account, -amt, s.cost_center, bit, emp))
        remark = "{} | {} | {} | Total {} | {}".format(
            PREFIX_ACCRUAL, _employee_label(rows[0]), "; ".join(_invoice_bit(r) for r in rows), _money(total),
            ", ".join(r.name for r in rows))
        if note:
            remark += " | Note: " + note
        je = _make_je(company, posting_date, remark, lines, [r.name for r in rows], "Commission payable - " + sp)
        for r in rows:
            r.status = "Accrued"
            r.accrual_journal_entry = je.name
            r.paid_amount = 0
            r.outstanding_amount = flt(r.commission_amount, 2)
            r.flags.ignore_permissions = True
            r.save()
        out.append({"journal_entry": je.name, "sales_person": sp, "company": company, "total": total, "rows": len(rows)})
    return {"journal_entries": out, "skipped_no_rate": [d.name for d in skipped]}


@frappe.whitelist(methods=["POST"])
def record_payment(entries, amount, account=None, mode=None, ref_no=None, ref_date=None, posting_date=None):
    _require_write()
    docs = _lock(entries)
    bad = [d.name for d in docs if not d.accrual_journal_entry]
    if bad:
        frappe.throw(_("Create the payable first: {0}").format(", ".join(bad)))
    docs = [d for d in docs if abs(flt(d.outstanding_amount)) >= 0.005]
    if not docs:
        frappe.throw(_("Nothing outstanding on the selected rows."))
    keys = {(d.sales_person, d.company) for d in docs}
    if len(keys) > 1:
        frappe.throw(_("Record a payment for one rep and one company at a time."))
    sp, company = keys.pop()
    emp = docs[0].employee
    amount = flt(amount, 2)
    outstanding = flt(sum(flt(d.outstanding_amount) for d in docs), 2)
    if amount <= 0:
        frappe.throw(_("Enter an amount above zero."))
    if amount > outstanding + 0.005:
        frappe.throw(_("Payment {0} cannot exceed the outstanding {1}.").format(_money(amount), _money(outstanding)))
    s = _settings_row(company)
    account = account or s.default_payment_account
    if not account:
        frappe.throw(_("Pick the payment account."))
    if frappe.db.get_value("Account", account, "company") != company:
        frappe.throw(_("Account {0} is not in {1}.").format(account, company))

    # credit notes / cancelled overpayments first, then FIFO by invoice date
    pool, alloc = amount, OrderedDict()
    for d in [d for d in docs if flt(d.outstanding_amount) < 0]:
        alloc[d.name] = flt(d.outstanding_amount, 2)
        pool -= alloc[d.name]
    for d in sorted([d for d in docs if flt(d.outstanding_amount) > 0], key=lambda d: (str(d.posting_date), d.name)):
        if pool < 0.005:
            break
        a = flt(min(pool, flt(d.outstanding_amount)), 2)
        alloc[d.name] = a
        pool = flt(pool - a, 2)

    paid_docs = [d for d in docs if d.name in alloc]
    ref = " ".join(x for x in (mode, ref_no) if x) or "Payment"
    remark = "{} | {} | {} | against {} | {}".format(
        PREFIX_PAYMENT, _employee_label(docs[0]), ref, ", ".join(d.name for d in paid_docs), _money(amount))
    bit = ", ".join(sorted({d.sales_invoice for d in paid_docs}))
    lines = [
        _line(s.payable_account, amount, s.cost_center, bit, emp),
        _line(account, -amount, s.cost_center, bit),
    ]
    extra = {}
    if ref_no:
        extra.update(cheque_no=ref_no, cheque_date=ref_date or posting_date or nowdate())
    if mode:
        extra["mode_of_payment"] = mode
    je = _make_je(company, posting_date, remark, lines, [d.name for d in paid_docs], "Commission payment - " + sp, **extra)

    for d in paid_docs:
        a = alloc[d.name]
        d.append("payments", {"journal_entry": je.name, "posting_date": je.posting_date, "amount": a,
                              "mode_of_payment": mode, "reference_no": ref_no})
        d.paid_amount = flt(flt(d.paid_amount) + a, 2)
        d.outstanding_amount = flt(flt(d.outstanding_amount) - a, 2)
        if d.status != "Cancelled":
            d.status = "Paid" if abs(d.outstanding_amount) < 0.005 else "Partly Paid"
        d.flags.ignore_permissions = True
        d.save()
    return {"journal_entry": je.name, "allocated": alloc}


@frappe.whitelist(methods=["POST"])
def backfill(from_date=BACKFILL_FROM):
    """Create rows for submitted invoices whose posting date (not creation date) is on or after from_date.
    Intercompany customers are skipped. Every existing row takes its invoice's posting date again. Earned rows saved
    with No rate take the rep's rate if one is set now. Safe to run again."""
    _require_write()
    redated = _sync_header()
    names = frappe.get_all("Sales Invoice", filters={"docstatus": 1, "posting_date": [">=", from_date]},
                           pluck="name", order_by="posting_date, name")
    changed = sum(sync_invoice(n, rerate_no_rate=True) for n in names)
    return {"invoices": len(names), "rows_changed": changed, "rows_redated": len(redated)}


# ---------------------------------------------------------------- reading

def _filters(filters):
    f = frappe._dict(frappe.parse_json(filters) if isinstance(filters, str) else (filters or {}))
    f.from_date = f.from_date or nowdate()[:8] + "01"
    f.to_date = f.to_date or nowdate()
    return f


def _pay_status(r, today):
    if r.si_is_return:
        return "Return"
    if flt(r.si_outstanding) <= 0.005:
        return "Paid"
    if r.due_date and getdate(r.due_date) < today:
        return "Overdue"
    if flt(r.si_outstanding) < flt(r.si_grand_total) - 0.005:
        return "Partly Paid"
    return "Unpaid"


def _entries(f):
    cond, vals = ["e.posting_date between %(from_date)s and %(to_date)s"], dict(f)
    if f.get("company"):
        cond.append("e.company = %(company)s")
    if f.get("sales_person"):
        cond.append("e.sales_person = %(sales_person)s")
    if f.get("status"):
        cond.append("e.status = %(status)s")
    else:
        cond.append("e.status != 'Cancelled'")
    sps = own_sales_persons()
    if sps is not None:
        if not sps:
            return []
        cond.append("e.sales_person in %(own)s")
        vals["own"] = tuple(sps)
    rows = frappe.db.sql("""
        select e.name, e.sales_invoice, e.is_return, e.posting_date, e.company, e.customer, e.sales_person, e.employee,
               e.net_amount, e.share_percent, e.commission_rate, e.commission_amount, e.status, e.no_rate,
               e.accrual_journal_entry, e.reversal_journal_entry, e.paid_amount, e.outstanding_amount,
               si.outstanding_amount si_outstanding, si.grand_total si_grand_total, si.due_date, si.is_return si_is_return,
               c.customer_name
        from `tabSales Commission Entry` e
        join `tabSales Invoice` si on si.name = e.sales_invoice
        left join `tabCustomer` c on c.name = e.customer
        where {} order by e.posting_date, e.name""".format(" and ".join(cond)), vals, as_dict=True)
    today = getdate(nowdate())
    for r in rows:
        r.pay_status = _pay_status(r, today)
        r.payments = []
    want = f.get("payment_status")
    if want:
        rows = [r for r in rows if r.pay_status == want]
    by_name = {r.name: r for r in rows}
    if rows:
        for p in frappe.db.sql("""select parent, journal_entry, posting_date, amount, mode_of_payment, reference_no
                from `tabCommission Payment Detail` where parenttype=%s and parent in %s order by posting_date, idx""",
                               (DT, tuple(r.name for r in rows)), as_dict=True):
            by_name[p.parent].payments.append(p)
    return rows


@frappe.whitelist()
def get_dashboard(filters=None):
    f = _filters(filters)
    rows = _entries(f)
    own = own_sales_persons()
    sp_info = {s.name: s for s in frappe.get_all(
        "Sales Person", filters={"is_group": 0}, fields=["name", "employee", "commission_rate", "enabled"])}
    emp_names = dict(frappe.get_all("Employee", fields=["name", "employee_name"], as_list=True))

    reps = OrderedDict()
    for r in rows:
        rep = reps.get(r.sales_person)
        if not rep:
            info = sp_info.get(r.sales_person) or frappe._dict()
            rep = reps[r.sales_person] = frappe._dict(
                sales_person=r.sales_person, employee=info.get("employee"),
                employee_name=emp_names.get(info.get("employee")), rate=_rate(info.get("commission_rate")),
                invoices=set(), net_sales=0, earned=0, accrued=0, paid=0, outstanding=0, not_accrued=0, no_rate=0)
        live = r.status != "Cancelled"
        rep.invoices.add(r.sales_invoice)
        if live:
            rep.net_sales += flt(r.net_amount) * flt(r.share_percent) / 100.0
            rep.earned += flt(r.commission_amount)
            if r.accrual_journal_entry:
                rep.accrued += flt(r.commission_amount)
            if r.status == "Earned":
                rep.not_accrued += flt(r.commission_amount)
            rep.no_rate += cint(r.no_rate)
        rep.paid += flt(r.paid_amount)
        rep.outstanding += flt(r.outstanding_amount)
    for rep in reps.values():
        rep.invoices = len(rep.invoices)
    reps = sorted(reps.values(), key=lambda x: -x.earned)

    live = [r for r in rows if r.status != "Cancelled"]
    kpi = {
        "earned": sum(flt(r.commission_amount) for r in live),
        "not_accrued": sum(flt(r.commission_amount) for r in live if r.status == "Earned"),
        "payable": sum(flt(r.outstanding_amount) for r in rows),
        "paid": sum(flt(r.paid_amount) for r in rows),
        "no_rate": sum(1 for r in live if r.no_rate),
    }
    settings = frappe.get_all("Commission Settings Company", filters={"parent": SETTINGS},
                              fields=["company", "default_payment_account"])
    return {
        "filters": f, "kpi": kpi, "reps": reps, "rows": rows, "can_write": can_write(),
        "own_only": own is not None, "settings": settings,
        "sales_persons": sorted(s for s, i in sp_info.items() if i.enabled and (own is None or s in own)),
    }


def _je_kind(remark):
    remark = remark or ""
    for prefix, kind in ((PREFIX_ACCRUAL, "Accrual"), (PREFIX_PAYMENT, "Payment"), (PREFIX_REVERSAL, "Reversal")):
        if remark.startswith(prefix):
            return kind
    return "Other"


@frappe.whitelist()
def get_ledger(filters=None):
    f = _filters(filters)
    cond, vals = ["je.docstatus = 1", "je.custom_is_commission = 1",
                  "je.posting_date between %(from_date)s and %(to_date)s"], dict(f)
    if f.get("company"):
        cond.append("je.company = %(company)s")
    jes = frappe.db.sql("""select je.name, je.posting_date, je.company, je.total_debit, je.user_remark,
            je.custom_commission_entries, je.cheque_no, je.mode_of_payment
        from `tabJournal Entry` je where {} order by je.posting_date desc, je.name desc""".format(" and ".join(cond)),
                        vals, as_dict=True)
    ids = {i.strip() for j in jes for i in (j.custom_commission_entries or "").split(",") if i.strip()}
    emap = {e.name: e for e in frappe.get_all(DT, filters={"name": ["in", list(ids)]},
                                              fields=["name", "sales_person", "sales_invoice"])} if ids else {}
    sps = own_sales_persons()
    out = []
    for j in jes:
        es = [emap[i.strip()] for i in (j.custom_commission_entries or "").split(",") if i.strip() in emap]
        reps = sorted({e.sales_person for e in es})
        if f.get("sales_person") and f.sales_person not in reps:
            continue
        if sps is not None and not set(reps) & set(sps):
            continue
        out.append({
            "journal_entry": j.name, "posting_date": j.posting_date, "company": j.company, "kind": _je_kind(j.user_remark),
            "sales_person": ", ".join(reps), "amount": flt(j.total_debit), "invoices": sorted({e.sales_invoice for e in es}),
            "entries": [e.name for e in es], "reference": " ".join(x for x in (j.mode_of_payment, j.cheque_no) if x),
            "remark": j.user_remark,
        })
    return out


@frappe.whitelist()
def get_statement(sales_person, from_date=None, to_date=None, company=None):
    sps = own_sales_persons()
    if sps is not None and sales_person not in sps:
        frappe.throw(_("Not permitted."), frappe.PermissionError)
    f = _filters({"from_date": from_date, "to_date": to_date, "company": company})
    emp = frappe.db.get_value("Sales Person", sales_person, "employee")
    rows = _entries(frappe._dict(f, sales_person=sales_person, status=None))
    payable = frappe.get_all("Commission Settings Company", filters={"parent": SETTINGS}, pluck="payable_account")
    opening = movement = None
    gl = []
    if emp and payable:
        cond = ["gl.party_type='Employee'", "gl.party=%(emp)s", "gl.is_cancelled=0", "gl.account in %(acc)s"]
        vals = {"emp": emp, "acc": tuple(payable), "from_date": f.from_date, "to_date": f.to_date, "company": company}
        if company:
            cond.append("gl.company=%(company)s")
        where = " and ".join(cond)
        opening = flt(frappe.db.sql("select sum(credit-debit) from `tabGL Entry` gl where {} and gl.posting_date < %(from_date)s"
                                    .format(where), vals)[0][0])
        gl = frappe.db.sql("""select gl.posting_date, gl.voucher_no, gl.company, sum(gl.credit) credit, sum(gl.debit) debit,
                je.user_remark from `tabGL Entry` gl left join `tabJournal Entry` je on je.name = gl.voucher_no
            where {} and gl.posting_date between %(from_date)s and %(to_date)s
            group by gl.voucher_no, gl.posting_date, gl.company, je.user_remark order by gl.posting_date, gl.voucher_no"""
                           .format(where), vals, as_dict=True)
        for g in gl:
            g.kind = _je_kind(g.user_remark)
    accrued = sum(flt(g.credit) - flt(g.debit) for g in gl if g.kind != "Payment")
    paid = sum(flt(g.debit) - flt(g.credit) for g in gl if g.kind == "Payment")
    live = [r for r in rows if r.status != "Cancelled"]
    return {
        "sales_person": sales_person, "employee": emp,
        "employee_name": frappe.db.get_value("Employee", emp, "employee_name") if emp else None,
        "from_date": f.from_date, "to_date": f.to_date, "company": company,
        "opening": opening or 0, "earned": sum(flt(r.commission_amount) for r in live), "accrued": accrued,
        "paid": paid, "closing": (opening or 0) + accrued - paid, "rows": rows, "journal": gl,
        "no_employee": not emp,
    }


def _xlsx(name, sheets):
    from frappe.utils.xlsxutils import make_xlsx

    if len(sheets) == 1:
        data = make_xlsx(sheets[0][1], sheets[0][0]).getvalue()
    else:
        from openpyxl import Workbook
        from io import BytesIO
        wb = Workbook()
        wb.remove(wb.active)
        for title, data_rows in sheets:
            ws = wb.create_sheet(title[:31])
            for r in data_rows:
                ws.append(r)
        buf = BytesIO()
        wb.save(buf)
        data = buf.getvalue()
    frappe.response["filename"] = name
    frappe.response["filecontent"] = data
    frappe.response["type"] = "binary"


ROW_HEAD = ["Commission Entry", "Invoice", "Date", "Company", "Customer", "Sales Person", "Net", "Share %", "Rate %",
            "Commission", "Customer payment", "Status", "Payable JE", "Paid", "Outstanding"]


def _row_cells(r):
    return [r.name, r.sales_invoice, str(r.posting_date), r.company, r.customer_name or r.customer, r.sales_person,
            flt(r.net_amount, 2), flt(r.share_percent), flt(r.commission_rate), flt(r.commission_amount, 2),
            r.pay_status, r.status + (" (No rate)" if r.no_rate else ""), r.accrual_journal_entry or "",
            flt(r.paid_amount, 2), flt(r.outstanding_amount, 2)]


@frappe.whitelist()
def export_dashboard(filters=None):
    d = get_dashboard(filters)
    k = d["kpi"]
    summary = [["Commission Dashboard", "{} to {}".format(d["filters"].from_date, d["filters"].to_date)], [],
               ["Earned", flt(k["earned"], 2)], ["Not yet accrued", flt(k["not_accrued"], 2)],
               ["Payable (accrued, unpaid)", flt(k["payable"], 2)], ["Paid", flt(k["paid"], 2)], ["No rate rows", k["no_rate"]], [],
               ["Sales Person", "Employee", "Rate %", "Invoices", "Net sales credited", "Earned", "Accrued", "Paid",
                "Outstanding", "Not yet accrued"]]
    for r in d["reps"]:
        summary.append([r.sales_person, r.employee or "", r.rate, r.invoices, flt(r.net_sales, 2), flt(r.earned, 2),
                        flt(r.accrued, 2), flt(r.paid, 2), flt(r.outstanding, 2), flt(r.not_accrued, 2)])
    _xlsx("Commission {} to {}.xlsx".format(d["filters"].from_date, d["filters"].to_date),
          [("Summary", summary), ("Invoices", [ROW_HEAD] + [_row_cells(r) for r in d["rows"]])])


@frappe.whitelist()
def export_statement(sales_person, from_date=None, to_date=None, company=None):
    s = get_statement(sales_person, from_date, to_date, company)
    head = [["Commission statement", sales_person, s["employee"] or "no employee linked"],
            ["Period", "{} to {}".format(s["from_date"], s["to_date"])], [],
            ["Opening payable", flt(s["opening"], 2)], ["Earned (invoices in period)", flt(s["earned"], 2)],
            ["Accrued (net of reversals)", flt(s["accrued"], 2)], ["Paid", flt(s["paid"], 2)],
            ["Closing payable", flt(s["closing"], 2)], []]
    journal = [["Date", "Journal Entry", "Type", "Company", "Credit (payable up)", "Debit (payable down)"]] + [
        [str(g.posting_date), g.voucher_no, g.kind, g.company, flt(g.credit, 2), flt(g.debit, 2)] for g in s["journal"]]
    _xlsx("Commission statement {} {} to {}.xlsx".format(sales_person, s["from_date"], s["to_date"]),
          [("Statement", head + [ROW_HEAD] + [_row_cells(r) for r in s["rows"]]), ("Journal", journal)])


# ---------------------------------------------------------------- install (after_migrate, idempotent)

SEED = {
    "Master Touch Manufacturing": ("Commission on Sales - MTM", "Commission Payable - MTM"),
    "MTPZ": ("Commission on Sales - MTPZ", "Commission Payable - MTPZ"),
    "TSBC Ranch": ("Commission on Sales - TSBC", "Commission Payable - TSBC"),
    "Motley Terpz": ("5202 - Commission on Sales - MT", "Commission Payable - MT"),
}


def _bank_account(company):
    ba = frappe.get_cached_value("Company", company, "default_bank_account")
    acc = frappe.db.get_value("Bank Account", ba, "account") if ba else None
    return acc or frappe.db.get_value("Account", {"company": company, "account_type": "Bank", "is_group": 0, "disabled": 0}, "name")


def install():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    create_custom_fields({
        "Journal Entry": [
            {"fieldname": "custom_is_commission", "label": "Is Commission", "fieldtype": "Check", "read_only": 1,
             "insert_after": "user_remark", "no_copy": 1},
            {"fieldname": "custom_commission_entries", "label": "Commission Entries", "fieldtype": "Small Text",
             "read_only": 1, "insert_after": "custom_is_commission", "no_copy": 1,
             "depends_on": "eval:doc.custom_is_commission"},
        ],
        "Sales Person": [
            {"fieldname": "custom_payee_type", "label": "Payee Type", "fieldtype": "Select", "options": "Employee",
             "default": "Employee", "read_only": 1, "insert_after": "employee"},
        ],
    }, update=True)
    if frappe.db.table_exists(DT):
        try:
            frappe.db.add_unique(DT, ["sales_invoice", "sales_person"], constraint_name="unique_invoice_sales_person")
        except Exception:
            pass  # already there
    if frappe.db.table_exists("Commission Settings Company") and not frappe.db.count(
            "Commission Settings Company", {"parent": SETTINGS}):
        doc = frappe.get_single(SETTINGS)
        for company, (exp, pay) in SEED.items():
            if frappe.db.exists("Account", exp) and frappe.db.exists("Account", pay):
                doc.append("companies", {
                    "company": company, "expense_account": exp, "payable_account": pay,
                    "default_payment_account": _bank_account(company),
                    "cost_center": frappe.get_cached_value("Company", company, "cost_center"),
                })
        doc.flags.ignore_permissions = True
        doc.save()
