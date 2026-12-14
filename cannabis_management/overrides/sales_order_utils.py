import frappe
from frappe import _
from frappe.utils import flt


@frappe.whitelist()
def create_material_transfer_from_so(sales_order, source_warehouse, target_warehouse):
    if not sales_order or not source_warehouse or not target_warehouse:
        frappe.throw(_("Sales Order, Source Warehouse, and Target Warehouse are required."))

    if source_warehouse == target_warehouse:
        frappe.throw(_("Source and Target Warehouse cannot be the same."))

    so = frappe.get_doc("Sales Order", sales_order)

    se = frappe.new_doc("Stock Entry")
    se.stock_entry_type = "Material Transfer"
    se.company = so.company or "Motley Terpz"
    se.custom_sales_order = sales_order

    has_items = False
    skipped_items = []

    project_mandatory_items = set(
        frappe.get_all(
            "Item",
            filters={
                "name": ["in", [row.item_code for row in so.items if row.item_code]],
                "custom_project_mandatory": 1,
            },
            pluck="name",
        )
    )

    for row in so.items:
        if not row.item_code:
            continue

        if flt(row.qty) <= 0:
            continue

        requested_qty = flt(row.stock_qty or row.qty)
        if requested_qty <= 0:
            continue

        if row.item_code in project_mandatory_items:
            skipped_items.append(
                "{0} (Project is mandatory for this item — transfer it manually via Stock Entry)".format(
                    row.item_code
                )
            )
            continue

        available_qty = flt(
            frappe.db.get_value(
                "Bin",
                {"item_code": row.item_code, "warehouse": source_warehouse},
                "actual_qty",
            )
            or 0
        )

        transfer_qty = min(requested_qty, available_qty)

        if transfer_qty <= 0:
            skipped_items.append(
                "{0} (requested {1}, available {2})".format(
                    row.item_code, requested_qty, available_qty
                )
            )
            continue

        se.append(
            "items",
            {
                "item_code": row.item_code,
                "qty": transfer_qty,
                "s_warehouse": source_warehouse,
                "t_warehouse": target_warehouse,
                "allow_zero_valuation_rate": 1,
            },
        )
        has_items = True

        if transfer_qty < requested_qty:
            skipped_items.append(
                "{0} (requested {1}, only {2} available — transferred {2})".format(
                    row.item_code, requested_qty, available_qty
                )
            )

    if not has_items:
        frappe.throw(
            _("No items could be transferred. None of the order items have stock in {0}.").format(
                source_warehouse
            )
        )

    se.insert(ignore_permissions=True)

    msg = _("Draft Stock Entry {0} created.").format(
        '<a href="/app/stock-entry/{0}">{0}</a>'.format(se.name)
    )

    if skipped_items:
        msg += "<br><br><b>" + _("Partial / Skipped Items:") + "</b><br>"
        msg += "<br>".join(skipped_items)

    return {"stock_entry": se.name, "message": msg}


@frappe.whitelist()
def add_sales_person_to_customer(customer, sales_person):
    frappe.has_permission("Sales Order", "create", throw=True)
    frappe.has_permission("Customer", "read", doc=customer, throw=True)
    if not frappe.db.exists("Sales Person", {"name": sales_person, "enabled": 1, "is_group": 0}):
        frappe.throw(_("{0} is not an enabled Sales Person.").format(sales_person))

    cust = frappe.get_doc("Customer", customer)
    if any(row.sales_person == sales_person for row in cust.sales_team):
        return False

    if cust.sales_team:
        return False  # the Customer already has a mapping: never touch it from the order popup
    cust.append("sales_team", {"sales_person": sales_person, "allocated_percentage": 100})
    cust.flags.ignore_permissions = True
    cust.save()
    return True


def _customer_sales_team(customer):
    return frappe.get_all(
        "Sales Team",
        filters={"parenttype": "Customer", "parentfield": "sales_team", "parent": customer},
        fields=["sales_person", "allocated_percentage", "commission_rate"],
        order_by="idx",
    )


@frappe.whitelist()
def get_customer_sales_team(customer):
    frappe.has_permission("Customer", "read", doc=customer, throw=True)
    return _customer_sales_team(customer)


def refill_sales_team(doc, method=None):
    """before_save on Sales Order / Sales Invoice: the Customer's Sales Team mapping wins."""
    if not doc.customer:
        return
    if doc.get("custom_sales_team_locked"):
        return  # edited by hand from the Sales Team button: keep it
    team = _customer_sales_team(doc.customer)
    if not team:
        return
    current = [(r.sales_person, flt(r.allocated_percentage)) for r in doc.get("sales_team") or []]
    if current == [(r.sales_person, flt(r.allocated_percentage)) for r in team]:
        return
    doc.set("sales_team", [])
    for r in team:
        doc.append("sales_team", r)
    doc.calculate_contribution()  # validate already ran, so recompute allocated amounts


SALES_TEAM_DOCTYPES = ("Sales Order", "Sales Invoice")


def _commission_base(doc):
    return flt(doc.get("amount_eligible_for_commission") or doc.get("base_net_total"))


@frappe.whitelist()
def get_sales_team(doctype, name):
    if doctype not in SALES_TEAM_DOCTYPES:
        frappe.throw(_("Not allowed."))
    doc = frappe.get_doc(doctype, name)
    doc.check_permission("read")
    return {
        "rows": [
            {"sales_person": r.sales_person, "allocated_percentage": r.allocated_percentage,
             "allocated_amount": r.allocated_amount, "commission_rate": r.commission_rate, "incentives": r.incentives}
            for r in doc.get("sales_team") or []
        ],
        "base": _commission_base(doc),
        "can_edit": doc.docstatus < 2 and frappe.has_permission(doctype, "write", doc=doc),
        "docstatus": doc.docstatus,
    }


@frappe.whitelist(methods=["POST"])
def update_sales_team(doctype, name, rows):
    """Replace the Sales Team (Sales Contributions and Incentives) of a Sales Order / Sales Invoice,
    also after submit. Writes the child rows directly so no other field of the document changes."""
    if doctype not in SALES_TEAM_DOCTYPES:
        frappe.throw(_("Not allowed."))
    doc = frappe.get_doc(doctype, name)
    if doc.docstatus == 2:
        frappe.throw(_("A cancelled {0} cannot be changed.").format(doctype))
    if not frappe.has_permission(doctype, "write", doc=doc):
        frappe.throw(_("You are not allowed to change the Sales Team of {0}.").format(name), frappe.PermissionError)

    rows = frappe.parse_json(rows) or []
    clean, seen = [], set()
    for i, r in enumerate(rows, 1):
        sp = (r.get("sales_person") or "").strip()
        pct = flt(r.get("allocated_percentage"))
        if not sp and not pct:
            continue
        if not sp:
            frappe.throw(_("Row {0}: select a Sales Person.").format(i))
        if sp in seen:
            frappe.throw(_("Row {0}: {1} is listed twice.").format(i, sp))
        seen.add(sp)
        info = frappe.db.get_value("Sales Person", sp, ["enabled", "is_group", "commission_rate"], as_dict=True)
        if not info or not info.enabled or info.is_group:
            frappe.throw(_("Row {0}: {1} is not an enabled Sales Person.").format(i, sp))
        if pct <= 0:
            frappe.throw(_("Row {0}: Contribution (%) must be more than zero.").format(i))
        clean.append((sp, pct, info.commission_rate))
    if clean and abs(sum(p for _sp, p, _c in clean) - 100) > 0.01:
        frappe.throw(_("Total Contribution (%) must be 100. It is {0}.").format(sum(p for _sp, p, _c in clean)))

    commission = doctype == "Sales Invoice" and doc.docstatus == 1
    if commission:
        from cannabis_management.cannabis_management.page.commission_dashboard import commission_dashboard as _cd
        _cd.before_sales_team_change(name, [(sp, pct) for sp, pct, _c in clean])
    before = ", ".join(f"{r.sales_person} {flt(r.allocated_percentage):g}%" for r in doc.get("sales_team") or []) or "—"
    base = _commission_base(doc)
    frappe.db.delete("Sales Team", {"parenttype": doctype, "parent": name, "parentfield": "sales_team"})
    for idx, (sp, pct, rate) in enumerate(clean, 1):
        amount = flt(base * pct / 100.0, 2)
        child = frappe.get_doc({
            "doctype": "Sales Team",
            "parenttype": doctype, "parent": name, "parentfield": "sales_team", "idx": idx,
            "docstatus": doc.docstatus,
            "sales_person": sp,
            "contact_no": frappe.db.get_value("Sales Person", sp, "contact_no") if frappe.get_meta("Sales Person").has_field("contact_no") else None,
            "allocated_percentage": pct,
            "allocated_amount": amount,
            "commission_rate": rate,
            "incentives": flt(amount * flt(rate) / 100.0, 2),
        })
        child.db_insert()
    if frappe.get_meta(doctype).has_field("custom_sales_team_locked"):
        frappe.db.set_value(doctype, name, "custom_sales_team_locked", 1, update_modified=False)
    after = ", ".join(f"{sp} {pct:g}%" for sp, pct, _c in clean) or "—"
    doc.add_comment("Info", _("Sales Team changed from {0} to {1}.").format(before, after))
    frappe.clear_document_cache(doctype, name)
    if commission:
        _cd.after_sales_team_change(name)
    return {"message": _("Sales Team updated: {0}").format(after)}
