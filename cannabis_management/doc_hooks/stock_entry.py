import frappe
from frappe import _
from frappe.utils import flt

STANDARD_OP_COST_DESC = "Operating Cost as per Work Order / BOM"


def sync_row_uom_with_item(doc, method=None):
    for row in doc.get("items", []):
        if not row.item_code:
            continue

        stock_uom = frappe.get_cached_value("Item", row.item_code, "stock_uom")
        if not stock_uom:
            continue

        if row.uom == stock_uom and row.stock_uom == stock_uom:
            continue

        if row.uom != stock_uom and flt(row.conversion_factor or 1) != 1:
            continue

        row.uom = stock_uom
        row.stock_uom = stock_uom
        row.conversion_factor = 1
        row.transfer_qty = flt(row.qty)


def populate_micron_finished_goods(doc, method=None):
    if doc.purpose != "Manufacture" or not doc.work_order:
        return

    job_cards = frappe.get_all(
        "Job Card",
        filters={"work_order": doc.work_order},
        fields=["name"],
    )

    micron_items = []
    for jc in job_cards:
        jc_doc = frappe.get_doc("Job Card", jc.name)

        use_micron = bool(frappe.db.get_value(
            "Operation", jc_doc.operation, "custom_stock_entry_based_on_micron"
        )) if jc_doc.operation else False

        if not use_micron:
            continue

        for row in (jc_doc.custom_micron_collection_detail or []):
            if row.item and flt(row.grams_collected) > 0:
                micron_items.append({
                    "item_code": row.item,
                    "qty": flt(row.grams_collected),
                })

    if not micron_items:
        return

    t_warehouse = None
    expense_account = None
    cost_center = None
    for se_item in doc.items:
        if getattr(se_item, "is_finished_item", 0):
            if se_item.t_warehouse and not t_warehouse:
                t_warehouse = se_item.t_warehouse
            if se_item.expense_account and not expense_account:
                expense_account = se_item.expense_account
            if se_item.cost_center and not cost_center:
                cost_center = se_item.cost_center
    if not t_warehouse:
        t_warehouse = frappe.db.get_value("Work Order", doc.work_order, "fg_warehouse") or ""
    if not expense_account or not cost_center:
        co = frappe.db.get_value(
            "Company", doc.company,
            ["stock_adjustment_account", "cost_center"],
            as_dict=1,
        ) or {}
        if not expense_account:
            expense_account = co.get("stock_adjustment_account") or ""
        if not cost_center:
            cost_center = co.get("cost_center") or ""

    total_rm_value = sum(
        flt(i.basic_amount)
        for i in doc.items
        if i.s_warehouse and not i.t_warehouse and not getattr(i, "is_finished_item", 0)
    )

    total_grams = sum(r["qty"] for r in micron_items)
    rate_per_gram = (total_rm_value / total_grams) if total_grams else 0.0

    doc.items = [i for i in doc.items if not getattr(i, "is_finished_item", 0)]

    for row in micron_items:
        stock_uom = frappe.db.get_value("Item", row["item_code"], "stock_uom") or "Gram"
        doc.append("items", {
            "item_code": row["item_code"],
            "qty": row["qty"],
            "transfer_qty": row["qty"],
            "uom": "Gram",
            "stock_uom": stock_uom,
            "conversion_factor": 1.0,
            "t_warehouse": t_warehouse,
            "is_finished_item": 1,
            "basic_rate": rate_per_gram,
            "basic_amount": rate_per_gram * row["qty"],
            "valuation_rate": rate_per_gram,
            "amount": rate_per_gram * row["qty"],
            "expense_account": expense_account,
            "cost_center": cost_center,
        })

    doc.fg_completed_qty = flt(
        total_grams + flt(doc.process_loss_qty),
        frappe.get_precision("Stock Entry", "fg_completed_qty"),
    )


def is_vrr_manufacture(doc):
    """Oven, vape and jar runs of the VRR Manufacturing page."""
    return doc.purpose == "Manufacture" and bool(doc.work_order) and any(
        frappe.db.get_value("Work Order", doc.work_order, ["custom_oven_run_id", "custom_fill_process"]) or ()
    )


def set_vrr_difference_account(doc, method=None):
    """One difference account on every row of a VRR page run: the materials out and the product in cancel each other on
    it, so the value goes to Inventory with no COGS or Stock Adjustment posting. ERPNext resets the account of Manufacture
    rows to each item's own expense account on every validate."""
    if not is_vrr_manufacture(doc):
        return
    account = frappe.get_cached_value("Company", doc.company, "stock_adjustment_account")
    cost_center = next((d.cost_center for d in doc.items if d.is_finished_item), None)
    for d in doc.items:
        d.expense_account = account
        d.cost_center = cost_center or d.cost_center


def _build_cost_map(work_order_name, company):
    cost_map = {}

    job_cards = frappe.get_all(
        "Job Card",
        filters={"work_order": work_order_name, "docstatus": 1},
        fields=["name", "workstation"],
    )

    ws_components_cache = {}
    comp_account_cache = {}

    for jc in job_cards:
        jc_doc = frappe.get_doc("Job Card", jc.name)

        for row in (jc_doc.time_logs or []):
            ws_name = row.get("custom_workstation") or jc.workstation or ""
            if not ws_name:
                continue

            time_hrs = flt(row.get("time_in_mins") or 0) / 60.0
            if not time_hrs:
                continue

            if ws_name not in ws_components_cache:
                ws_components_cache[ws_name] = frappe.get_all(
                    "Workstation Operating Cost",
                    filters={"parent": ws_name, "parenttype": "Workstation"},
                    fields=["operating_component", "operating_cost"],
                )

            for comp in ws_components_cache[ws_name]:
                if not comp.operating_component or not flt(comp.operating_cost):
                    continue

                cache_key = (comp.operating_component, company)
                if cache_key not in comp_account_cache:
                    comp_account_cache[cache_key] = frappe.db.get_value(
                        "Operating Component Account",
                        {"parent": comp.operating_component,
                         "parenttype": "Operating Component",
                         "company": company},
                        "expense_account",
                    ) or ""
                expense_account = comp_account_cache[cache_key]
                if not expense_account:
                    continue

                component_cost = time_hrs * flt(comp.operating_cost)
                if expense_account not in cost_map:
                    cost_map[expense_account] = {"amount": 0.0, "label": comp.operating_component}
                cost_map[expense_account]["amount"] += component_cost

    return cost_map


def set_operating_cost_accounts(doc, method=None):
    if doc.purpose != "Manufacture" or not doc.work_order:
        return

    if is_vrr_manufacture(doc):
        # product value = material value / output. One oven holds several batches, so its hourly cost must not be
        # added in full to each of them.
        doc.additional_costs = []
        return

    cost_map = _build_cost_map(doc.work_order, doc.company)

    doc.additional_costs = []

    if cost_map:
        for expense_account, info in cost_map.items():
            if info["amount"] > 0:
                doc.append("additional_costs", {
                    "expense_account": expense_account,
                    "description": info["label"],
                    "amount": info["amount"],
                    "base_amount": info["amount"],
                    "exchange_rate": 1.0,
                })
    else:
        wo = frappe.get_doc("Work Order", doc.work_order)
        wo_total = flt(wo.total_operating_cost)
        if wo_total and flt(wo.qty):
            amount = (wo_total / flt(wo.qty)) * flt(doc.fg_completed_qty)
            company_account = frappe.db.get_value(
                "Company", doc.company,
                ["expenses_included_in_valuation", "default_operating_cost_account"],
                as_dict=1,
            )
            expense_account = (
                company_account.default_operating_cost_account
                or company_account.expenses_included_in_valuation
            )
            doc.append("additional_costs", {
                "expense_account": expense_account,
                "description": STANDARD_OP_COST_DESC,
                "amount": amount,
                "base_amount": amount,
                "exchange_rate": 1.0,
            })


@frappe.whitelist()
def get_wo_cost_breakdown(work_order, company, fg_completed_qty=None, wo_qty=None):
    cost_map = _build_cost_map(work_order, company)

    if cost_map:
        return [
            {"expense_account": acc, "description": info["label"], "amount": info["amount"]}
            for acc, info in cost_map.items()
            if info["amount"] > 0
        ]

    wo_total = flt(frappe.db.get_value("Work Order", work_order, "total_operating_cost"))
    qty = flt(wo_qty) or flt(frappe.db.get_value("Work Order", work_order, "qty")) or 1
    fg_qty = flt(fg_completed_qty) or qty
    amount = (wo_total / qty) * fg_qty if wo_total else 0

    if not amount:
        return []

    company_account = frappe.db.get_value(
        "Company", company,
        ["expenses_included_in_valuation", "default_operating_cost_account"],
        as_dict=1,
    )
    expense_account = (
        company_account.default_operating_cost_account
        or company_account.expenses_included_in_valuation
    )
    return [{"expense_account": expense_account, "description": STANDARD_OP_COST_DESC, "amount": amount}]


def carry_produced_qty_to_sibling_work_order(doc, method=None):
    if doc.purpose != "Manufacture" or not doc.work_order:
        return

    wo = frappe.db.get_value(
        "Work Order",
        doc.work_order,
        ["name", "status", "material_request", "production_item", "produced_qty"],
        as_dict=True,
    )
    if not wo or wo.status != "Completed" or not wo.material_request:
        return

    siblings = frappe.get_all(
        "Work Order",
        filters={
            "material_request": wo.material_request,
            "name": ["!=", wo.name],
            "docstatus": ["<", 2],
            "status": ["not in", ["Completed", "Closed", "Cancelled"]],
        },
        pluck="name",
    )
    for sibling in siblings:
        rows = frappe.get_all(
            "Work Order Item",
            filters={"parent": sibling, "item_code": wo.production_item},
            pluck="name",
        )
        for row in rows:
            frappe.db.set_value("Work Order Item", row, "required_qty", flt(wo.produced_qty))
        if rows:
            frappe.get_doc("Work Order", sibling).add_comment(
                "Info",
                f"Required qty of {wo.production_item} set to {flt(wo.produced_qty)}, "
                f"the produced qty of completed Work Order {wo.name}.",
            )


def block_rosin_above_hash(doc, method=None):
    """A Rosin Pressing Manufacture entry may not put out more rosin than the hash it consumes."""
    if doc.purpose != "Manufacture" or not doc.work_order:
        return
    if not frappe.db.exists("Work Order Operation", {"parent": doc.work_order, "operation": "Rosin Pressing"}):
        return
    finished = [d for d in doc.items if d.is_finished_item]
    if not finished:
        return
    fg_uoms = {d.stock_uom for d in finished}
    consumed = sum(
        flt(d.transfer_qty) for d in doc.items
        if d.s_warehouse and not d.t_warehouse and not d.is_finished_item and d.stock_uom in fg_uoms
    )
    output = sum(flt(d.transfer_qty) for d in finished)
    if consumed and output > consumed + 0.0005:
        frappe.throw(
            _("Rosin output {0} g is more than the {1} g of hash consumed. Correct the press Microns.").format(
                flt(output, 3), flt(consumed, 3)),
            title=_("Rosin above hash"),
        )
