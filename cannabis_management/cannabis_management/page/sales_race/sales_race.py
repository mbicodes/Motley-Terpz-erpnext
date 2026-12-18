import calendar
import json

import frappe
from frappe.utils import add_days, flt, getdate, nowdate

EDIT_ROLES = ("System Manager", "Sales Manager")
EMOJIS = ["🏎", "🚙", "🛻", "🚜", "🏍", "🛵", "🚐", "🦖", "🐢"]
DEFAULT_CONFIG = {"reps": []}
UNASSIGNED = "No rep assigned"


def _hidden(sp):
    # Nikki is kept out of the race entirely: her reps row, her share of sales and of collections.
    return "nikki" in (sp or "").lower()

LINES = [
    {"key": "packaged_goods", "label": "Packaged Goods", "company": "Motley Terpz", "item_groups": ["Packaged goods"]},
    {"key": "rosin", "label": "Rosin", "company": "Motley Terpz", "item_groups": ["Rosins", "Rosin"]},
    {"key": "bubble_cured", "label": "Bubble Cured", "company": "Motley Terpz", "item_groups": ["Bubble Cured"]},
    {"key": "static", "label": "Static", "company": "Motley Terpz", "item_groups": ["Static"]},
    {"key": "pre_rolls", "label": "Pre Rolls", "company": "Motley Terpz", "item_groups": ["Pre Rolls"]},
    {"key": "gummies", "label": "Gummies", "company": "Motley Terpz", "item_groups": ["Gummies"]},
    {"key": "others", "label": "Others", "company": "Motley Terpz", "item_groups": []},
    {"key": "fresh_frozen", "label": "Fresh Frozen Main", "company": "TSBC Ranch",
     "item_groups": ["Fresh Frozen Main", "Frozen"]},
]
OTHERS = "others"
LINE_COMPANY = {l["key"]: l["company"] for l in LINES}
TSBC = "TSBC Ranch"


def _line(gmap, item_group, company):
    key = gmap.get(item_group) or OTHERS
    return key if (LINE_COMPANY[key] == TSBC) == (company == TSBC) else OTHERS


def _get_config():
    raw = frappe.db.get_single_value("Sales Race Settings", "config")
    config = json.loads(raw) if raw else {}
    for k, v in DEFAULT_CONFIG.items():
        config.setdefault(k, json.loads(json.dumps(v)))
    return config


def _seed_reps():
    names = frappe.get_all(
        "Sales Person", filters={"is_group": 0, "enabled": 1}, pluck="name", order_by="name"
    )
    return [
        {"sales_person": n, "emoji": EMOJIS[i % len(EMOJIS)], "active": 1}
        for i, n in enumerate(names)
    ]


def _can_edit():
    return bool(set(EDIT_ROLES) & set(frappe.get_roles()))


def _excluded():
    from cannabis_management.api.jamie import _get_excluded_customers

    return _get_excluded_customers()


def _group_map():
    parent = dict(frappe.db.sql("select name, parent_item_group from `tabItem Group`"))
    own = {ig: l["key"] for l in LINES for ig in l["item_groups"]}
    above = set()
    for ig in own:
        node = parent.get(ig)
        while node and node not in above:
            above.add(node)
            node = parent.get(node)
    mapping = {}
    for name in parent:
        node, seen = name, set()
        while node and node not in own and node not in seen:
            seen.add(node)
            node = parent.get(node)
        mapping[name] = own.get(node, None if name in above else OTHERS)
    return mapping


@frappe.whitelist()
def get_config():
    config = _get_config()
    if not config["reps"]:
        config["reps"] = _seed_reps()
    config["reps"] = [r for r in config["reps"] if not _hidden(r.get("sales_person"))]
    return {"config": config, "can_edit": _can_edit()}


@frappe.whitelist()
def save_config(config):
    if not _can_edit():
        frappe.throw("Not permitted", frappe.PermissionError)
    config = json.loads(config) if isinstance(config, str) else config
    frappe.db.set_single_value("Sales Race Settings", "config", json.dumps(config))
    return True


def _targets(start, end, gmap):
    out = {}
    first = start.replace(day=1)
    while first <= end:
        days = calendar.monthrange(first.year, first.month)[1]
        last = first.replace(day=days)
        share = ((min(last, end) - max(first, start)).days + 1) / days
        _month_targets(first, share, gmap, out)
        first = add_days(last, 1)
    return out


def _month_targets(first, share, gmap, out):
    month = first.strftime("%B")
    for t in frappe.db.sql(
        """
        select td.parent, td.item_group, td.target_qty, td.target_amount, md.percentage_allocation as pct
        from `tabTarget Detail` td
        left join `tabFiscal Year` fy on fy.name = td.fiscal_year
        left join `tabMonthly Distribution Percentage` md
            on md.parent = td.distribution_id and md.month = %(month)s
        where td.parenttype = 'Sales Person'
          and (ifnull(td.fiscal_year, '') = '' or %(d)s between fy.year_start_date and fy.year_end_date)
        """,
        {"d": first, "month": month}, as_dict=True,
    ):
        factor = (flt(t.pct) / 100 if t.pct is not None else 1) * share
        o = out.setdefault(t.parent, {"qty": 0, "amount": 0, "lines": {}})
        o["qty"] += flt(t.target_qty) * factor
        o["amount"] += flt(t.target_amount) * factor
        key = gmap.get(t.item_group, OTHERS) if t.item_group else None
        if key:
            o["lines"][key] = o["lines"].get(key, 0) + flt(t.target_amount) * factor


def _teams(keys):
    by_type = {}
    for parenttype, parent in keys:
        if parent:
            by_type.setdefault(parenttype, set()).add(parent)
    teams = {}
    for parenttype, parents in by_type.items():
        for t in frappe.get_all(
            "Sales Team", filters={"parenttype": parenttype, "parent": ["in", list(parents)]},
            fields=["parent", "sales_person", "allocated_percentage"],
        ):
            teams.setdefault((parenttype, t.parent), []).append(t)
    return teams


def _shares(team):
    team = [t for t in team or [] if flt(t.allocated_percentage) > 0 and t.sales_person]
    total = sum(flt(t.allocated_percentage) for t in team)
    scale = 100 / total if total > 100 else 1
    out = [(t.sales_person, flt(t.allocated_percentage) * scale / 100) for t in team]
    rest = 1 - sum(s for _, s in out)
    out = [(sp, s) for sp, s in out if not _hidden(sp)]
    if rest > 1e-9:
        out.append((None, rest))
    return out




def _sales_rows(doctype, first, last, company, excluded):
    date_field = "transaction_date" if doctype == "Sales Order" else "posting_date"
    items = frappe.db.sql(
        f"""
        select d.name, d.customer, d.customer_name, d.company, d.{date_field} as dt,
               coalesce(it.item_group, i.item_group) as item_group, i.item_code, i.item_name,
               i.base_net_amount as amt, i.stock_qty as qty
        from `tab{doctype}` d
        join `tab{doctype} Item` i on i.parent = d.name
        left join `tabItem` it on it.name = i.item_code
        where d.docstatus = 1 and d.{date_field} between %(a)s and %(b)s
          and d.customer not in %(ic)s
          {"and d.is_return = 0" if doctype == "Sales Invoice" else ""}
          {"and d.company = %(company)s" if company else ""}
        order by d.{date_field}, d.name, i.idx
        """,
        {"a": first, "b": last, "company": company, "ic": excluded}, as_dict=True,
    )
    if not items:
        return [], 0, 0
    teams = _teams({(doctype, r.name) for r in items} | {("Customer", r.customer) for r in items})
    rows = []
    for r in items:
        team = teams.get((doctype, r.name)) or teams.get(("Customer", r.customer))
        for sp, share in _shares(team):
            rows.append(frappe._dict(r, sales_person=sp, share=share, amt=flt(r.amt) * share, qty=flt(r.qty) * share))
    return rows, sum(flt(r.amt) for r in items), len({r.name for r in items})


def _doc_info(doctype, names):
    if not names:
        return {}
    fields = ["name", "status", "grand_total"]
    if doctype == "Sales Invoice":
        fields += ["outstanding_amount", "due_date", "is_return"]
    else:
        fields += ["per_billed", "delivery_date"]
    return {r.name: r for r in frappe.get_all(doctype, filters={"name": ["in", list(names)]}, fields=fields)}


def _round_doc(d):
    d["amount"] = flt(d["amount"], 2)
    d["items"] = sorted(
        (dict(i, amount=flt(i["amount"], 2), qty=flt(i["qty"], 3)) for i in d["items"].values()),
        key=lambda i: -abs(i["amount"]),
    )
    return d


@frappe.whitelist()
def get_race(from_date=None, to_date=None, company=None, basis="Sales Invoice"):
    if company == "All Companies":
        company = None
    today = getdate(nowdate())
    first = getdate(from_date) if from_date else today.replace(day=1)
    last = getdate(to_date) if to_date else first.replace(day=calendar.monthrange(first.year, first.month)[1])
    if last < first:
        frappe.throw("To Date cannot be before From Date")
    days = (last - first).days + 1
    day = min(max((today - first).days + 1, 0), days)
    pace = day / days
    as_of = min(max(today, first), last)

    reps = [r for r in get_config()["config"]["reps"] if r.get("active", 1)]
    emoji = {r["sales_person"]: r.get("emoji") or EMOJIS[i % len(EMOJIS)] for i, r in enumerate(reps)}
    names = [r["sales_person"] for r in reps]
    keys = [l["key"] for l in LINES]
    labels = {l["key"]: l["label"] for l in LINES}
    gmap = _group_map()
    excluded = _excluded()

    doctype = "Sales Order" if basis == "Sales Order" else "Sales Invoice"
    rows, book_total, book_docs = _sales_rows(doctype, first, last, company, excluded)
    info = _doc_info(doctype, {r.name for r in rows})

    week_start = add_days(as_of, -6)

    def bucket():
        return {"sold": 0, "week": 0, "qty": 0, "lines": {k: 0 for k in keys}, "docs": {}}

    stats = {sp: bucket() for sp in names}
    outside = {}
    for row in rows:
        s = stats.get(row.sales_person) if row.sales_person else None
        if s is None:
            s = outside.setdefault(row.sales_person or UNASSIGNED, bucket())
        key = _line(gmap, row.item_group, row.company)
        amt = flt(row.amt)
        s["sold"] += amt
        s["qty"] += flt(row.qty)
        s["lines"][key] += amt
        if week_start <= getdate(row.dt) <= as_of:
            s["week"] += amt
        doc = s["docs"].get(row.name)
        if doc is None:
            h = info.get(row.name) or frappe._dict()
            doc = s["docs"][row.name] = {
                "name": row.name, "date": str(row.dt), "customer": row.customer,
                "customer_name": row.customer_name or row.customer, "company": row.company,
                "share": flt(row.share, 4), "status": h.status or "", "grand_total": flt(h.grand_total, 2),
                "unpaid": flt(h.outstanding_amount, 2), "due_date": str(h.due_date or ""),
                "per_billed": flt(h.per_billed, 1), "amount": 0, "items": {},
            }
        doc["amount"] += amt
        it = doc["items"].setdefault(row.item_code or row.item_name or "", {
            "item_code": row.item_code, "item_name": row.item_name or row.item_code,
            "line": labels[key], "qty": 0, "amount": 0,
        })
        it["qty"] += flt(row.qty)
        it["amount"] += amt

    targets = _targets(first, last, gmap)

    def pack(name, s, kind):
        t = targets.get(name, {}) if kind == "rep" else {}
        quotas = t.get("lines", {})
        docs = sorted((_round_doc(d) for d in s["docs"].values()), key=lambda d: (d["date"], d["name"]), reverse=True)
        return {
            "sales_person": name, "kind": kind, "emoji": emoji.get(name, ""),
            "sold": s["sold"], "week": s["week"], "qty": s["qty"],
            "target_amount": t.get("amount", 0), "target_qty": t.get("qty", 0),
            "lines": {k: {"sold": s["lines"][k], "quota": quotas.get(k, 0)} for k in keys},
            "biggest": max((d["amount"] for d in docs), default=0),
            "docs": docs,
        }

    out_reps = sorted((pack(sp, stats[sp], "rep") for sp in names), key=lambda x: (-x["sold"], x["sales_person"]))
    out_outside = sorted(
        (pack(name, s, "unassigned" if name == UNASSIGNED else "other") for name, s in outside.items()),
        key=lambda x: (x["kind"] == "unassigned", -x["sold"]),
    )

    team = {k: sum(r["lines"][k]["sold"] for r in out_reps) for k in keys}
    leaders = {}
    for k in keys:
        best = max(out_reps, key=lambda r: r["lines"][k]["sold"], default=None)
        if best and best["lines"][k]["sold"] > 0:
            leaders[k] = {"rep": best["sales_person"], "amount": best["lines"][k]["sold"]}
    big = max(out_reps, key=lambda r: r["biggest"], default=None)
    hot = max(out_reps, key=lambda r: r["week"], default=None)

    return {
        "from_date": str(first), "to_date": str(last), "as_of": str(as_of), "company": company or "",
        "day": day, "days": days, "pace": pace,
        "basis": doctype, "reps": out_reps, "outside": out_outside,
        "lines": [dict(l, plan=sum(r["lines"][l["key"]]["quota"] for r in out_reps)) for l in LINES],
        "team": team, "leaders": leaders,
        "biggest": {"rep": big["sales_person"], "amount": big["biggest"]} if big and big["biggest"] else None,
        "hottest": {"rep": hot["sales_person"], "amount": hot["week"]} if hot and hot["week"] else None,
        "target_amount": sum(r["target_amount"] for r in out_reps),
        "target_qty": sum(r["target_qty"] for r in out_reps),
        "sold": sum(r["sold"] for r in out_reps),
        "sold_all": sum(r["sold"] for r in out_reps + out_outside),
        "book_total": book_total, "book_docs": book_docs,
        "qty": sum(r["qty"] for r in out_reps),
        "collection": _collections(first, last, as_of, company, excluded, names, emoji),
    }


def _payments(first, last, company, excluded):
    pes = frappe.db.sql(
        f"""
        select name, posting_date, party_type, party, party_name, mode_of_payment, reference_no,
               paid_amount, base_received_amount, unallocated_amount, company
        from `tabPayment Entry`
        where docstatus = 1 and payment_type = 'Receive' and posting_date between %(a)s and %(b)s
          and not (party_type = 'Customer' and party in %(ic)s)
          {"and company = %(company)s" if company else ""}
        order by posting_date desc, name desc
        """,
        {"a": first, "b": last, "company": company, "ic": excluded}, as_dict=True,
    )
    refs = {}
    if pes:
        for r in frappe.get_all(
            "Payment Entry Reference", filters={"parent": ["in", [p.name for p in pes]]},
            fields=["parent", "reference_doctype", "reference_name", "allocated_amount"], order_by="idx",
        ):
            refs.setdefault(r.parent, []).append(r)
    return pes, refs


def _je_receipts(first, last, company, excluded):
    """Customer receipts booked by Journal Entry: credit rows to a Customer where the entry debits Bank, Cash or an
    IC Receivable (JE_COLLECTION_COND); Credit Notes and set-offs against Creditors are left out; not intercompany."""
    from cannabis_management.api.jamie import JE_COLLECTION_COND
    return frappe.db.sql(
        f"""
        select je.name, je.posting_date, je.company, je.voucher_type, je.cheque_no,
               jea.party, jea.credit, jea.reference_type, jea.reference_name, jea.idx,
               coalesce(c.customer_name, jea.party) as party_name
        from `tabJournal Entry Account` jea
        join `tabJournal Entry` je on je.name = jea.parent
        left join `tabCustomer` c on c.name = jea.party
        where je.docstatus = 1 and jea.party_type = 'Customer' and jea.credit > 0
          and {JE_COLLECTION_COND}
          and je.posting_date between %(a)s and %(b)s
          and jea.party not in %(ic)s
          {"and je.company = %(company)s" if company else ""}
        order by je.posting_date desc, je.name desc, jea.idx
        """,
        {"a": first, "b": last, "company": company, "ic": excluded}, as_dict=True,
    )


def _due(first, last, company, excluded):
    from cannabis_management.api.jamie import JE_COLLECTION_COND
    return frappe.db.sql(
        f"""
        select si.name, si.customer, si.due_date,
            sum(case when ple.voucher_type = 'Sales Invoice' and ple.posting_date <= %(b)s
                     then ple.amount else 0 end) as billed,
            sum(case when ple.voucher_type != 'Sales Invoice' and ple.posting_date < %(a)s
                     then ple.amount else 0 end) as settled,
            sum(case when (ple.voucher_type = 'Payment Entry'
                           or (ple.voucher_type = 'Journal Entry' and {JE_COLLECTION_COND}))
                          and ple.posting_date between %(a)s and %(b)s
                     then ple.amount else 0 end) as paid,
            sum(case when ple.posting_date <= %(b)s then ple.amount else 0 end) as still_open
        from `tabSales Invoice` si
        join `tabPayment Ledger Entry` ple
            on ple.against_voucher_type = 'Sales Invoice' and ple.against_voucher_no = si.name and ple.delinked = 0
        left join `tabJournal Entry` je on ple.voucher_type = 'Journal Entry' and je.name = ple.voucher_no
        where si.docstatus = 1 and si.is_return = 0 and si.due_date <= %(b)s
          and si.customer not in %(ic)s
          {"and si.company = %(company)s" if company else ""}
        group by si.name, si.customer, si.due_date
        having billed + settled > 0.005
        """,
        {"a": first, "b": last, "company": company, "ic": excluded}, as_dict=True,
    )


def _invoice_info(names):
    if not names:
        return {}
    return {r.name: r for r in frappe.get_all(
        "Sales Invoice", filters={"name": ["in", list(names)]},
        fields=["name", "customer", "customer_name", "posting_date", "due_date", "grand_total",
                "outstanding_amount", "status"],
    )}


def _collections(first, last, as_of, company, excluded, names, emoji):
    pes, refs = _payments(first, last, company, excluded)
    jes = _je_receipts(first, last, company, excluded)
    due_rows = _due(first, last, company, excluded)
    inv_names = {r.reference_name for rs in refs.values() for r in rs if r.reference_doctype == "Sales Invoice"}
    inv_names |= {j.reference_name for j in jes if j.reference_type == "Sales Invoice" and j.reference_name}
    inv_names |= {r.name for r in due_rows}
    info = _invoice_info(inv_names)
    teams = _teams(
        {("Sales Invoice", n) for n in inv_names}
        | {("Customer", i.customer) for i in info.values()}
        | {("Customer", p.party) for p in pes if p.party_type == "Customer"}
        | {("Customer", j.party) for j in jes}
    )

    def shares(inv, customer=None):
        h = info.get(inv)
        return _shares(teams.get(("Sales Invoice", inv)) or teams.get(("Customer", h.customer if h else customer)))

    def blank():
        return {"collected": 0, "payments": 0, "due": 0, "due_to_date": 0, "collected_due": 0, "open": 0,
                "older": 0, "older_invoices": 0, "overdue": 0, "invoices": 0}

    by = {sp: blank() for sp in names}
    drill = {}

    def drill_row(sp, inv, share, je=None):
        rows = drill.setdefault(sp, {})
        row = rows.get(inv)
        if row is None and je is not None:
            # a Journal Entry receipt that is not against an invoice: its own row under the client
            row = rows[inv] = {
                "name": inv, "doctype": "Journal Entry", "customer": je.party, "customer_name": je.party_name,
                "date": str(je.posting_date), "due_date": "", "grand_total": 0, "unpaid": 0,
                "status": "On account", "share": flt(share, 4), "due": 0, "collected": 0, "payments": [],
            }
        if row is None:
            h = info.get(inv) or frappe._dict()
            row = rows[inv] = {
                "name": inv, "doctype": "Sales Invoice", "customer": h.customer, "customer_name": h.customer_name or h.customer,
                "date": str(h.posting_date or ""), "due_date": str(h.due_date or ""),
                "grand_total": flt(h.grand_total, 2), "unpaid": flt(h.outstanding_amount, 2),
                "status": h.status or "", "share": flt(share, 4), "due": 0, "collected": 0, "payments": [],
            }
        return row

    pay_rows = []
    for p in pes:
        split, amount = {}, 0
        for r in refs.get(p.name, []):
            if r.reference_doctype != "Sales Invoice":
                continue
            amt = flt(r.allocated_amount)
            amount += amt
            for sp, share in shares(r.reference_name, p.party):
                key = sp or UNASSIGNED
                split[key] = split.get(key, 0) + amt * share
                row = drill_row(key, r.reference_name, share)
                row["collected"] += amt * share
                row["payments"].append({
                    "doctype": "Payment Entry", "name": p.name, "date": str(p.posting_date), "mode": p.mode_of_payment or "",
                    "ref_no": p.reference_no or "", "amount": flt(amt * share, 2),
                })
        for key, v in split.items():
            if abs(v) < 0.005:
                continue
            o = by.setdefault(key, blank())
            o["collected"] += v
            o["payments"] += 1
        pay_rows.append({
            "doctype": "Payment Entry", "name": p.name, "date": str(p.posting_date), "customer": p.party_name or p.party,
            "mode": p.mode_of_payment, "ref_no": p.reference_no, "company": p.company,
            "amount": amount, "received": flt(p.base_received_amount),
            "against": [{"doctype": r.reference_doctype, "name": r.reference_name, "amount": flt(r.allocated_amount)}
                        for r in refs.get(p.name, [])],
            "unallocated": flt(p.unallocated_amount),
            "reps": sorted(k for k, v in split.items() if abs(v) >= 0.005),
        })

    by_je = {}
    for j in jes:
        by_je.setdefault(j.name, []).append(j)
    for name, lines in by_je.items():
        head = lines[0]
        split, amount, against = {}, 0, []
        for j in lines:
            amt = flt(j.credit)
            amount += amt
            inv = j.reference_name if j.reference_type == "Sales Invoice" and j.reference_name else None
            if inv:
                against.append({"doctype": "Sales Invoice", "name": inv, "amount": amt})
            for sp, share in shares(inv, j.party):
                key = sp or UNASSIGNED
                split[key] = split.get(key, 0) + amt * share
                row = drill_row(key, inv or name, share, je=None if inv else j)
                row["collected"] += amt * share
                if not inv:
                    row["grand_total"] = flt(row["grand_total"] + amt, 2)
                row["payments"].append({
                    "doctype": "Journal Entry", "name": name, "date": str(j.posting_date),
                    "mode": j.voucher_type or "Journal Entry", "ref_no": j.cheque_no or "", "amount": flt(amt * share, 2),
                })
        for key, v in split.items():
            if abs(v) < 0.005:
                continue
            o = by.setdefault(key, blank())
            o["collected"] += v
            o["payments"] += 1
        pay_rows.append({
            "doctype": "Journal Entry", "name": name, "date": str(head.posting_date), "customer": head.party_name,
            "mode": head.voucher_type or "Journal Entry", "ref_no": head.cheque_no, "company": head.company,
            "amount": amount, "received": amount, "against": against, "unallocated": 0,
            "reps": sorted(k for k, v in split.items() if abs(v) >= 0.005),
        })
    pay_rows.sort(key=lambda x: (x["date"], x["name"]), reverse=True)

    for r in due_rows:
        due_date = getdate(r.due_date)
        owed = flt(r.billed) + flt(r.settled)
        paid = -flt(r.paid)
        still_open = max(flt(r.still_open), 0)
        for sp, share in shares(r.name):
            key = sp or UNASSIGNED
            o = by.setdefault(key, blank())
            if due_date >= first:
                o["due"] += owed * share
                o["collected_due"] += paid * share
                o["open"] += still_open * share
                o["invoices"] += 1
                if due_date <= as_of:
                    o["due_to_date"] += owed * share
                drill_row(key, r.name, share)["due"] += owed * share
            else:
                o["older"] += still_open * share
                if still_open * share >= 0.005:
                    o["older_invoices"] += 1
            if due_date <= as_of:
                o["overdue"] += still_open * share

    race = set(names)
    out = []
    for sp, o in by.items():
        kind = "rep" if sp in race else ("unassigned" if sp == UNASSIGNED else "other")
        if kind != "rep" and not any(abs(o[k]) >= 0.005 for k in ("collected", "due", "open", "older")):
            continue
        invoices = sorted(drill.get(sp, {}).values(), key=lambda x: (x["due_date"], x["name"]), reverse=True)
        for x in invoices:
            x["due"] = flt(x["due"], 2)
            x["collected"] = flt(x["collected"], 2)
        out.append(dict(o, sales_person=sp, kind=kind, emoji=emoji.get(sp, ""), invoices=invoices))
    out.sort(key=lambda x: (x["kind"] != "rep", x["kind"] == "unassigned", -x["collected"], x["sales_person"]))

    biggest = max(pay_rows, key=lambda x: x["amount"], default=None)
    return {
        "total": sum(r["amount"] for r in pay_rows), "count": len(pay_rows), "rows": pay_rows,
        "unallocated": sum(r["unallocated"] for r in pay_rows),
        "by_rep": out,
        "biggest": biggest if biggest and biggest["amount"] > 0 else None,
        "due": sum(o["due"] for o in out),
        "due_to_date": sum(o["due_to_date"] for o in out),
        "collected_due": sum(o["collected_due"] for o in out),
        "open": sum(o["open"] for o in out),
        "older": sum(o["older"] for o in out),
        "overdue": sum(o["overdue"] for o in out),
    }
