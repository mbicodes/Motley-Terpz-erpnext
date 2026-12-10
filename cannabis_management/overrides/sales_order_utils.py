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
