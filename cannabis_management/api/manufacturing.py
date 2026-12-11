import frappe
from frappe import _
from frappe.utils import flt


@frappe.whitelist()
def create_work_orders_from_mr(material_request):
    mr = frappe.get_doc("Material Request", material_request)

    if mr.docstatus != 1:
        frappe.throw(_("Material Request must be submitted."))

    if mr.material_request_type != "Manufacture":
        frappe.throw(_("Material Request type must be Manufacture."))

    if not mr.get("custom_finished_goods"):
        frappe.throw(_("Material Request has no Finished Goods rows."))

    from cannabis_management.doc_hooks.material_request import _create_boms_from_mr

    # one entry per Finished Goods row, each carrying that run's BOM
    plan = _create_boms_from_mr(mr)

    if not any(e["bom"] for e in plan):
        frappe.throw(
            _("No active BOMs could be created or found for this Material Request.")
        )

    existing_wos = frappe.get_all(
        "Work Order",
        filters={"material_request": mr.name, "docstatus": ["!=", 2]},
        fields=["name", "bom_no", "production_item", "fg_warehouse"],
        order_by="creation asc",
    )

    default_fg_warehouse = frappe.db.get_single_value(
        "Manufacturing Settings", "default_fg_warehouse"
    ) or ""

    created = []
    prev_target = None

    for entry in plan:
        row = entry["fg_row"]
        step = entry["step"]
        bom_name = entry["bom"]

        if step == 0:
            prev_target = None

        if not bom_name:
            frappe.msgprint(
                _("Finished Goods row {0}: no BOM yet — Work Order not created.").format(row.idx),
                alert=True,
            )
            prev_target = row.get("target_warehouse") or default_fg_warehouse
            continue

        match = next(
            (w for w in existing_wos if w.bom_no == bom_name and w.production_item == row.item),
            None,
        )
        if match:
            existing_wos.remove(match)
            frappe.msgprint(
                _("Work Order {0} already exists for Finished Goods row {1} — skipping.").format(
                    match.name, row.idx
                ),
                alert=True,
            )
            prev_target = match.fg_warehouse or row.get("target_warehouse") or default_fg_warehouse
            continue

        bom = frappe.db.get_value("BOM", bom_name, ["name", "item", "quantity", "uom"], as_dict=True)
        qty = flt(row.finished_qty_grams) or bom.quantity

        wo = frappe.new_doc("Work Order")
        wo.production_item = bom.item
        wo.bom_no = bom.name
        wo.qty = qty
        wo.custom_expected_yield_qty = qty
        wo.company = mr.company
        wo.project = mr.custom_project
        wo.material_request = mr.name
        wo.use_multi_level_bom = 0
        wo.skip_transfer = 0

        if step == 0:
            wo.source_warehouse = row.get("source_warehouse") or mr.set_warehouse or ""
        else:
            # later steps consume what the previous step produced
            wo.source_warehouse = (
                row.get("source_warehouse") or prev_target or default_fg_warehouse
            )
        wo.wip_warehouse = row.get("wip_warehouse") or ""
        wo.fg_warehouse = row.get("target_warehouse") or ""

        bom_doc = frappe.get_doc("BOM", bom.name)

        for bom_op in bom_doc.operations:
            frappe.errprint(f"BOM Op: operation={bom_op.operation}, "
                           f"workstation={bom_op.workstation}, "
                           f"workstation_type={bom_op.workstation_type}")

            workstation = bom_op.workstation or ""
            if not workstation and bom_op.workstation_type:
                workstation = frappe.db.get_value(
                    "Workstation",
                    {"workstation_type": bom_op.workstation_type},
                    "name"
                ) or ""
                frappe.errprint(f"Resolved workstation from type '{bom_op.workstation_type}': '{workstation}'")

            if not workstation and bom_op.workstation_type:
                if frappe.db.exists("Workstation", bom_op.workstation_type):
                    workstation = bom_op.workstation_type
                    frappe.errprint(f"workstation_type IS the workstation: '{workstation}'")

            frappe.errprint(f"Final workstation for WO: '{workstation}'")

            wo.append("operations", {
                "operation": bom_op.operation,
                "workstation_type": bom_op.workstation_type or "",
                "workstation": workstation,
                "time_in_mins": bom_op.time_in_mins or 60,
                "bom": bom.name,
            })

        wo.flags.ignore_permissions = True
        wo.insert()
        wo.submit()

        created.append(wo.name)
        prev_target = wo.fg_warehouse or default_fg_warehouse

        frappe.msgprint(
            _("Work Order <b>{0}</b> created for {1} ({2} {3})").format(
                wo.name, bom.item, qty, bom.uom
            ),
            alert=True,
        )

    frappe.db.commit()
    return created
