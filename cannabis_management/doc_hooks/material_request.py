import frappe
from frappe import _
from frappe.utils import flt

LBS_TO_GRAM = 453.592


def validate(doc, method=None):
    if doc.work_order and not doc.set_warehouse:
        src = frappe.db.get_value("Work Order", doc.work_order, "source_warehouse")
        if not src:
            src = frappe.db.get_single_value("Manufacturing Settings", "default_fg_warehouse")
        if src:
            doc.set_warehouse = src


def on_submit(doc, method=None):
    if not doc.get("custom_finished_goods") or not doc.items:
        return

    _create_boms_from_mr(doc)


def _create_boms_from_mr(doc):
    """Resolve (or create) exactly one BOM per Finished Goods row.

    Returns a list in FG-row order: {"fg_row", "rm_row", "step", "bom"}.
    bom is None when the row is not ready (no item / yield) or its chain broke.
    """
    if not doc.custom_routing:
        frappe.throw(_("Routing is required for Manufacture requests."))

    routing_doc = frappe.get_doc("Routing", doc.custom_routing)
    routing_ops = sorted(routing_doc.operations, key=lambda r: r.idx)

    if not routing_ops:
        frappe.throw(_("Routing '{0}' has no operations.").format(doc.custom_routing))

    n_ops = len(routing_ops)
    n_rms = len(doc.items)
    n_fgs = len(doc.custom_finished_goods)
    expected_fgs = n_rms * n_ops

    if n_fgs != expected_fgs:
        frappe.throw(
            _("Expected {0} Finished Goods rows ({1} raw materials × {2} operations) "
              "but found {3}.").format(expected_fgs, n_rms, n_ops, n_fgs)
        )

    fg_rows = list(doc.custom_finished_goods)
    plan = []

    for rm_idx, rm_row in enumerate(doc.items):
        rm_item_code = rm_row.item_code
        rm_uom = frappe.db.get_value("Item", rm_item_code, "stock_uom") or "LBS"

        fg_slice = fg_rows[rm_idx * n_ops : (rm_idx + 1) * n_ops]

        input_item = rm_item_code
        input_uom = rm_uom

        for op_idx, fg_row in enumerate(fg_slice):
            entry = {"fg_row": fg_row, "rm_row": rm_row, "step": op_idx, "bom": None}
            plan.append(entry)

            fg_item = fg_row.item
            routing_op = routing_ops[op_idx]
            operation = routing_op.operation
            yield_pct = flt(fg_row.expected_yield_)

            if not input_item:
                continue

            if not fg_item or not yield_pct:
                frappe.msgprint(
                    _("Finished Goods row {0}: skipping BOM for now — {1} not set yet.").format(
                        fg_row.idx, _("Finished Item") if not fg_item else _("Expected Yield")
                    ),
                    alert=True,
                )
                if not fg_item:
                    input_item = None
                else:
                    input_item = fg_item
                    input_uom = frappe.db.get_value("Item", fg_item, "stock_uom") or "Gram"
                continue

            fg_uom = frappe.db.get_value("Item", fg_item, "stock_uom") or "Gram"
            yield_fraction = yield_pct / 100.0

            if input_uom == "LBS":
                bom_rm_qty = (1.0 / yield_fraction) / LBS_TO_GRAM
            else:
                bom_rm_qty = 1.0 / yield_fraction

            workstation_type = routing_op.workstation_type or ""
            workstation = getattr(routing_op, "workstation", "") or ""

            existing_bom = _find_existing_bom(fg_item, input_item, operation, bom_rm_qty, doc.name)
            if existing_bom:
                entry["bom"] = existing_bom
                input_item = fg_item
                input_uom = fg_uom
                continue

            bom = frappe.new_doc("BOM")
            bom.item = fg_item
            bom.quantity = 1
            bom.uom = fg_uom
            bom.company = doc.company
            bom.with_operations = 1
            bom.custom_material_request = doc.name
            bom.project = ""

            bom.append("items", {
                "item_code": input_item,
                "qty": bom_rm_qty,
                "uom": input_uom,
                "stock_uom": input_uom,
                "include_item_in_manufacturing": 1,
            })

            bom.append("operations", {
                "operation": operation,
                "workstation_type": workstation_type,
                "workstation": workstation,
                "time_in_mins": routing_op.time_in_mins or 60,
            })

            bom.flags.ignore_permissions = True
            bom.insert()
            bom.submit()
            entry["bom"] = bom.name

            frappe.msgprint(
                _("BOM <b>{0}</b>: {1} → {2} ({3})").format(
                    bom.name, input_item, fg_item, operation
                ),
                alert=True,
            )

            input_item = fg_item
            input_uom = fg_uom

    return plan


def _find_existing_bom(fg_item, rm_item, operation, rm_qty, material_request=None):
    """Every run gets its own BOM. Only a BOM already created for THIS Material
    Request (same output, input, yield qty and operation) is reused, so submit
    followed by Release does not create it twice."""
    if not material_request:
        return None
    rows = frappe.db.sql("""
        SELECT b.name
        FROM `tabBOM` b
        WHERE b.item = %(fg)s AND b.docstatus = 1 AND b.is_active = 1
          AND b.custom_material_request = %(mr)s
          AND EXISTS (SELECT 1 FROM `tabBOM Item` bi WHERE bi.parent = b.name
                      AND bi.item_code = %(rm)s
                      AND ABS(bi.qty - %(qty)s) <= GREATEST(ABS(%(qty)s) * 0.000001, 0.0000001))
          AND EXISTS (SELECT 1 FROM `tabBOM Operation` bo WHERE bo.parent = b.name
                      AND bo.operation = %(op)s)
        ORDER BY b.creation DESC
        LIMIT 1
    """, {"fg": fg_item, "rm": rm_item, "qty": flt(rm_qty), "op": operation, "mr": material_request})
    return rows[0][0] if rows else None
