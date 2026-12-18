import json
import re

import frappe
from frappe import _
from frappe.utils import flt, now_datetime, get_datetime, format_date, format_datetime

from cannabis_management.doc_hooks.job_card import MICRON_OPERATIONS
from cannabis_management.doc_hooks.job_card import set_output_qty as _set_output_qty

MICRON_OUTPUT_OPERATIONS = {"Hash Processing", "Rosin Pressing"}

# Live / Cured Bubble (spec 2026-12-10): only Subprime microns go to press; the rest is bricked.
LIVE_BUBBLE_ROUTING = "Fresh Frozen to Live Bubble"
CURED_BUBBLE_ROUTING = "Trim to Cured Bubble"
BUBBLE_ROUTINGS = (LIVE_BUBBLE_ROUTING, CURED_BUBBLE_ROUTING)
SUBPRIME_MICRONS = ["150u", "45u"]
SUBPRIME_LABEL = "Subprime (150u + 45u)"
TIERING, BRICK = "Tiering", "Brick"
from cannabis_management.overrides.mr_run_status import work_order_done


@frappe.whitelist()
def get_dashboard(company=None):
    filters_mr = {"material_request_type": "Manufacture"}
    filters_jc = {}
    if company:
        filters_mr["company"] = company
        filters_jc["company"] = company

    mrs = frappe.get_all(
        "Material Request",
        filters={**filters_mr, "status": ["in", ["Pending", "In Progress", "Completed"]]},
        fields=[
            "name", "docstatus", "company", "custom_project", "custom_routing",
            "set_warehouse", "transaction_date", "status",
        ],
        order_by="creation desc",
    )

    mr_names = [m.name for m in mrs]
    mr_items_map = {}
    mr_fg_map = {}
    mr_output_map = {}

    if mr_names:
        for row in frappe.get_all(
            "Material Request Item",
            filters={"parent": ["in", mr_names]},
            fields=["parent", "item_code", "item_name", "qty", "uom"],
        ):
            mr_items_map.setdefault(row.parent, []).append(row)

        for row in frappe.get_all(
            "Finished Goods Detail",
            filters={"parent": ["in", mr_names]},
            fields=["parent", "item", "operation", "expected_yield_",
                     "finished_qty_grams"],
        ):
            mr_fg_map.setdefault(row.parent, []).append(row)

        wo_counts = {}
        for row in frappe.get_all(
            "Work Order",
            filters={"material_request": ["in", mr_names], "docstatus": ["!=", 2]},
            fields=["material_request", "count(name) as cnt"],
            group_by="material_request",
        ):
            wo_counts[row.material_request] = row.cnt

        for row in frappe.get_all(
            "Work Order",
            filters={"material_request": ["in", mr_names], "docstatus": ["!=", 2]},
            fields=["material_request", "item_name"],
            order_by="creation asc",
        ):
            names = mr_output_map.setdefault(row.material_request, [])
            if row.item_name and row.item_name not in names:
                names.append(row.item_name)

        fg_items = list({r.item for rows in mr_fg_map.values() for r in rows if r.item})
        fg_item_names = dict(frappe.get_all(
            "Item", filters={"name": ["in", fg_items]}, fields=["name", "item_name"], as_list=True,
        )) if fg_items else {}
        for rows in mr_fg_map.values():
            for r in rows:
                r["item_name"] = fg_item_names.get(r.item, r.item)
        for mr_name, rows in mr_fg_map.items():
            if mr_name not in mr_output_map:
                names = list(dict.fromkeys(fg_item_names.get(r.item, r.item) for r in rows if r.item))
                if names:
                    mr_output_map[mr_name] = names

    project_ids = list(set(m.custom_project for m in mrs if m.custom_project))
    project_name_map = {}
    if project_ids:
        for p in frappe.get_all("Project", filters={"name": ["in", project_ids]}, fields=["name", "project_name"]):
            project_name_map[p.name] = p.project_name

    for m in mrs:
        m["items"] = mr_items_map.get(m.name, [])
        m["finished_goods"] = mr_fg_map.get(m.name, [])
        m["work_order_count"] = wo_counts.get(m.name, 0) if mr_names else 0
        m["project_name"] = project_name_map.get(m.custom_project, m.custom_project or "")
        first_item = m["items"][0] if m["items"] else None
        m["primary_label"] = first_item["item_name"] if first_item else m.name
        m["primary_qty"] = f"{first_item['qty']} {first_item['uom']}" if first_item else ""
        m["output_label"] = ", ".join(mr_output_map.get(m.name, []))

    stage_statuses = _stage_statuses(mrs)
    for m in mrs:
        m["stage_status"] = stage_statuses.get(m.name) or _plain_status(m)

    active_statuses = ["Open", "Work In Progress", "Material Transferred"]
    job_cards = frappe.get_all(
        "Job Card",
        filters={**filters_jc, "status": ["in", active_statuses], "docstatus": ["<", 2], "operation": ["not in", VRR_PAGE_OPERATIONS]},
        fields=[
            "name", "work_order", "production_item", "operation", "workstation",
            "status", "for_quantity", "total_completed_qty", "total_time_in_mins",
            "posting_date", "docstatus", "custom_sub_op_total_cost",
        ],
        order_by="creation desc",
        limit=50,
    )

    if job_cards:
        wo_names = list(set(jc.work_order for jc in job_cards if jc.work_order))
        wo_data = {}
        if wo_names:
            for wo in frappe.get_all(
                "Work Order",
                filters={"name": ["in", wo_names]},
                fields=["name", "production_item", "item_name", "project",
                         "material_request", "status as wo_status",
                         "qty", "produced_qty"],
            ):
                wo_data[wo.name] = wo

        jc_project_ids = list(set(wo.get("project", "") for wo in wo_data.values() if wo.get("project")))
        jc_project_name_map = {}
        if jc_project_ids:
            for p in frappe.get_all("Project", filters={"name": ["in", jc_project_ids]}, fields=["name", "project_name"]):
                jc_project_name_map[p.name] = p.project_name

        for jc in job_cards:
            wo = wo_data.get(jc.work_order, {})
            jc["item_name"] = frappe.db.get_value("Item", jc.production_item, "item_name") or jc.production_item
            proj_id = wo.get("project", "")
            jc["project"] = jc_project_name_map.get(proj_id, proj_id)
            jc["project_id"] = proj_id
            jc["material_request"] = wo.get("material_request", "")
            jc["wo_status"] = wo.get("wo_status", "")
            jc["wo_qty"] = flt(wo.get("qty", 0))
            jc["wo_produced_qty"] = flt(wo.get("produced_qty", 0))

    completed_today = frappe.db.count("Job Card", {
        "status": "Completed",
        "operation": ["not in", VRR_PAGE_OPERATIONS],
        "modified": [">=", frappe.utils.add_days(frappe.utils.today(), -1)],
    })

    return {
        "material_requests": mrs,
        "job_cards": job_cards,
        "stats": {
            "pending_mrs": len([m for m in mrs if m.docstatus == 0]),
            "submitted_mrs": len([m for m in mrs if m.docstatus == 1]),
            "active_job_cards": len(job_cards),
            "completed_today": completed_today,
        },
    }

# oven, vape and jar runs have their own page (finish-good-packaging)
VRR_PAGE_OPERATIONS = ["Decarb", "Vape Filling", "Jar Filling"]

STAGE_NAMES = {"Hash Processing": "Bubble Hash", "Rosin Pressing": "Rosin"}


def _plain_status(mr):
    return "Draft" if mr.docstatus == 0 else (mr.status or "Submitted")


def _stage_statuses(mrs):
    """Status label per run, same rules as the card badge (_run_stage_badge in the page JS)."""
    live = [m.name for m in mrs if m.docstatus == 1 and m.status not in ("Stopped", "Cancelled")]
    if not live:
        return {}

    wos_by_mr = {}
    for wo in frappe.get_all(
        "Work Order",
        filters={"material_request": ["in", live], "docstatus": ["!=", 2]},
        fields=["name", "material_request", "production_item", "item_name", "status",
                "qty", "produced_qty", "process_loss_qty"],
        order_by="creation asc",
    ):
        wos_by_mr.setdefault(wo.material_request, []).append(wo)

    wo_names = [wo.name for wos in wos_by_mr.values() for wo in wos]
    if not wo_names:
        return {}

    first_op, has_rosin = {}, set()
    for jc in frappe.get_all(
        "Job Card",
        filters={"work_order": ["in", wo_names], "docstatus": ["!=", 2]},
        fields=["work_order", "operation"],
        order_by="creation asc",
    ):
        first_op.setdefault(jc.work_order, jc.operation)
        if jc.operation == "Rosin Pressing":
            has_rosin.add(jc.work_order)

    tiered = set(frappe.get_all(
        "Conversion Entry",
        filters={"custom_work_order": ["in", wo_names], "docstatus": 1, "conversion_purpose": ["!=", BRICK]},
        pluck="custom_work_order",
    ))
    routing = {m.name: m.get("custom_routing") for m in mrs}

    out = {}
    for mr_name, wos in wos_by_mr.items():
        active = next((wo for wo in wos if not work_order_done(wo)), None)
        if active:
            op = first_op.get(active.name)
            item = active.item_name or active.production_item or ""
            stage = STAGE_NAMES.get(op) or re.split(r"\s*-\s*", item)[-1] or op or item
            out[mr_name] = f"Waiting for {stage}"
        elif any(wo.name in has_rosin and wo.name not in tiered for wo in wos):
            out[mr_name] = "Waiting for Tiering"
        elif _brick_pending(routing.get(mr_name), [wo.name for wo in wos if first_op.get(wo.name) == "Hash Processing"]):
            out[mr_name] = "Waiting for Brick"
        else:
            out[mr_name] = "Completed"
    return out


LBS_TO_GRAM = 453.592

ATTACHMENTS_FIELD = "custom_attachments"
ATTACHMENT_DOCTYPE = "Material Request Attachment"


@frappe.whitelist()
def get_run_detail(material_request):
    if not frappe.db.exists("Material Request", material_request):
        frappe.throw(_("Material Request not found."))

    mr = frappe.get_doc("Material Request", material_request)

    items = [{
        "item_code": d.item_code,
        "item_name": d.item_name,
        "qty": flt(d.qty),
        "uom": d.uom,
        "warehouse": d.warehouse,
    } for d in mr.items]

    finished_goods = [{
        "item": d.item,
        "item_name": frappe.db.get_value("Item", d.item, "item_name") or d.item,
        "operation": d.operation,
        "expected_yield_": flt(d.expected_yield_),
        "finished_qty_grams": flt(d.finished_qty_grams),
        "finished_qty_pounds": flt(d.get("finished_qty_pounds")),
        "source_warehouse": d.get("source_warehouse"),
        "wip_warehouse": d.get("wip_warehouse"),
        "target_warehouse": d.get("target_warehouse"),
    } for d in mr.get("custom_finished_goods") or []]

    work_orders = frappe.get_all(
        "Work Order",
        filters={"material_request": mr.name, "docstatus": ["!=", 2]},
        fields=[
            "name", "production_item", "item_name", "status", "docstatus",
            "qty", "produced_qty", "material_transferred_for_manufacturing",
            "project", "process_loss_qty",
        ],
        order_by="creation asc",
    )

    for wo in work_orders:
        wo["qty"] = flt(wo["qty"])
        wo["produced_qty"] = flt(wo["produced_qty"])
        wo["material_transferred_for_manufacturing"] = flt(wo["material_transferred_for_manufacturing"])
        wo["process_loss_qty"] = flt(wo["process_loss_qty"])
        wo["done"] = work_order_done(frappe._dict(wo))
        wo["transferred"] = wo["qty"] > 0 and wo["material_transferred_for_manufacturing"] >= wo["qty"]
        wo["manufacture_entry"] = frappe.db.get_value(
            "Stock Entry",
            {"work_order": wo["name"], "purpose": "Manufacture", "docstatus": 1},
            "name",
        )
        wo["tiering_entry"] = frappe.db.get_value(
            "Conversion Entry",
            {"custom_work_order": wo["name"], "docstatus": 1, "conversion_purpose": ["!=", BRICK]},
            "name",
        )
        wo["tiering_pictures"] = tiering_pictures(wo["tiering_entry"]) if wo["tiering_entry"] else []

        jc_names = frappe.get_all(
            "Job Card",
            filters={"work_order": wo["name"], "docstatus": ["!=", 2]},
            pluck="name",
            order_by="creation asc",
        )
        wo["job_cards"] = [_job_card_full_detail(name) for name in jc_names]
        wo["brick"] = (
            _brick_state(wo["name"], mr.custom_routing)
            if mr.custom_routing in BUBBLE_ROUTINGS and any(jc["operation"] == "Hash Processing" for jc in wo["job_cards"])
            else None
        )

    project_name = ""
    if mr.custom_project:
        project_name = frappe.db.get_value("Project", mr.custom_project, "project_name") or mr.custom_project

    current_step, active_wo, complete = _resolve_run_step(mr, work_orders)

    return {
        "material_request": {
            "name": mr.name,
            "docstatus": mr.docstatus,
            "status": mr.status,
            "company": mr.company,
            "project": mr.custom_project,
            "project_name": project_name,
            "routing": mr.custom_routing,
            "set_warehouse": mr.set_warehouse,
            "transaction_date": mr.transaction_date,
        },
        "items": items,
        "finished_goods": finished_goods,
        "work_orders": work_orders,
        "current_step": current_step,
        "active_work_order": active_wo["name"] if active_wo else None,
        "complete": complete,
        "scoreboard": _build_scoreboard(items, finished_goods, work_orders),
        "attachments": _attachments(mr.name),
    }


def _resolve_run_step(mr, work_orders):
    if mr.docstatus == 0:
        return 1, None, False
    if not work_orders:
        return 2, None, False

    active_wo = next((wo for wo in work_orders if not wo.get("done")), None)
    if not active_wo:
        return 5, None, True

    if active_wo["material_transferred_for_manufacturing"] < active_wo["qty"]:
        return 3, active_wo, False

    jcs = active_wo["job_cards"]
    all_done = bool(jcs) and all(jc["status"] == "Completed" for jc in jcs)
    return (5 if all_done else 4), active_wo, False


def _build_scoreboard(items, finished_goods, work_orders):
    grams_in = sum(flt(d["qty"]) * LBS_TO_GRAM for d in items)
    fg_by_item = {fg["item"]: fg for fg in finished_goods if fg.get("item")}

    fg_rows = []
    for wo in work_orders:
        fg = fg_by_item.get(wo["production_item"])
        produced = wo["produced_qty"]
        fg_rows.append({
            "item": wo["production_item"],
            "item_name": wo["item_name"],
            "produced": produced,
            "target_qty": wo["qty"],
            "expected_yield": flt(fg["expected_yield_"]) if fg else None,
            "yield_pct": (produced / grams_in * 100) if grams_in else 0,
        })

    return {
        "grams_in": grams_in,
        "finished_goods": fg_rows,
        "total_cost": sum(flt(jc["total_cost"]) for wo in work_orders for jc in wo["job_cards"]),
        "total_time_mins": sum(flt(jc["total_time_in_mins"]) for wo in work_orders for jc in wo["job_cards"]),
    }


@frappe.whitelist()
def create_material_request(payload):
    if isinstance(payload, str):
        payload = json.loads(payload)

    company = payload.get("company")
    project = payload.get("project")
    items = payload.get("items") or []
    fg_rows = payload.get("finished_goods") or []
    routing = payload.get("routing")
    warehouse = payload.get("warehouse")
    schedule_date = payload.get("schedule_date") or frappe.utils.today()
    transaction_date = payload.get("transaction_date") or frappe.utils.today()

    if not company:
        frappe.throw(_("Company is required."))
    if not items:
        frappe.throw(_("At least one raw material item is required."))

    mr = frappe.new_doc("Material Request")
    mr.material_request_type = "Manufacture"
    mr.company = company
    mr.custom_project = project
    mr.custom_routing = routing
    mr.set_warehouse = warehouse
    mr.transaction_date = transaction_date
    mr.schedule_date = schedule_date

    for row in items:
        item_code = row.get("item_code")
        if not item_code:
            continue
        stock_uom = frappe.db.get_value("Item", item_code, "stock_uom") or "Nos"
        mr.append("items", {
            "item_code": item_code,
            "qty": flt(row.get("qty")) or 1,
            "uom": stock_uom,
            "stock_uom": stock_uom,
            "conversion_factor": 1,
            "warehouse": row.get("warehouse") or warehouse,
            "schedule_date": schedule_date,
        })

    for row in fg_rows:
        if not row.get("operation"):
            continue
        mr.append("custom_finished_goods", {
            "item": row.get("item"),
            "operation": row.get("operation"),
            "expected_yield_": flt(row.get("expected_yield_", row.get("expected_yield"))),
            "finished_qty_grams": flt(row.get("finished_qty_grams")),
            "finished_qty_pounds": flt(row.get("finished_qty_pounds")),
            "source_warehouse": row.get("source_warehouse"),
            "wip_warehouse": row.get("wip_warehouse"),
            "target_warehouse": row.get("target_warehouse"),
        })

    mr.insert()

    if payload.get("submit"):
        mr.submit()

    frappe.db.commit()
    return {"name": mr.name, "docstatus": mr.docstatus}


@frappe.whitelist()
def create_work_orders(material_request):
    from cannabis_management.api.manufacturing import create_work_orders_from_mr

    wo_names = create_work_orders_from_mr(material_request) or []

    jc_names = []
    for wo_name in wo_names:
        jcs = _create_job_cards_for_wo(wo_name)
        jc_names.extend(jcs)

    return {
        "work_orders": wo_names,
        "job_cards": jc_names,
    }


def _create_job_cards_for_wo(work_order):
    wo = frappe.get_doc("Work Order", work_order)
    created = []

    for op_row in wo.operations:
        existing = frappe.db.exists("Job Card", {
            "work_order": wo.name,
            "operation": op_row.operation,
            "docstatus": ["!=", 2],
        })
        if existing:
            continue

        pending_qty = flt(wo.qty) - flt(op_row.completed_qty)
        if pending_qty <= 0:
            continue

        jc = frappe.new_doc("Job Card")
        jc.work_order = wo.name
        jc.production_item = wo.production_item
        jc.operation = op_row.operation
        jc.workstation = op_row.workstation
        jc.workstation_type = op_row.workstation_type or ""
        jc.for_quantity = pending_qty
        jc.wip_warehouse = wo.wip_warehouse
        jc.company = wo.company
        jc.bom_no = wo.bom_no
        jc.project = wo.project
        jc.batch = wo.project

        jc.flags.ignore_permissions = True
        jc.insert()
        created.append(jc.name)

    frappe.db.commit()
    return created


def _apply_posting_datetime(se, posting_datetime):
    if not posting_datetime:
        return
    stamp = get_datetime(posting_datetime)
    se.set_posting_time = 1
    se.posting_date = stamp.date()
    se.posting_time = stamp.strftime("%H:%M:%S")


def _hash_work_order(material_request):
    """The run's stage-1 (Hash Processing) Work Order."""
    for name in frappe.get_all(
        "Work Order",
        filters={"material_request": material_request, "docstatus": 1},
        pluck="name",
        order_by="creation asc",
    ):
        if frappe.db.exists("Job Card", {"work_order": name, "operation": "Hash Processing", "docstatus": ["!=", 2]}):
            return name
    return None


def _micron_rows(hash_wo):
    jcs = frappe.get_all(
        "Job Card",
        filters={"work_order": hash_wo, "operation": "Hash Processing", "status": "Completed", "docstatus": ["!=", 2]},
        pluck="name",
    )
    if not jcs:
        return []
    return frappe.get_all(
        "Micron Collection Detail",
        filters={"parenttype": "Job Card", "parent": ["in", jcs]},
        fields=["micron_size", "grams_collected"],
    )


def _subprime_qty(hash_wo):
    return flt(sum(flt(r.grams_collected) for r in _micron_rows(hash_wo) if r.micron_size in SUBPRIME_MICRONS), 3)


def _subprime_plan(wo):
    """For the Rosin stage of a Live Bubble run: {bubble item: Subprime grams}. None for every other Work Order.
    The quantity is written to the Work Order's required_qty, so the transfer moves it and the Manufacture entry
    consumes it (custom/stock_entry._pin_rm_qty_to_work_order pins raw material to required_qty)."""
    if not wo.material_request or not any(op.operation == "Rosin Pressing" for op in wo.operations):
        return None
    if frappe.db.get_value("Material Request", wo.material_request, "custom_routing") != LIVE_BUBBLE_ROUTING:
        return None
    hash_wo = _hash_work_order(wo.material_request)
    if not hash_wo or hash_wo == wo.name:
        return None
    produced = _produced_rows(hash_wo)
    if not produced or not _micron_rows(hash_wo):
        frappe.throw(_("Complete Hash Processing and enter Microns first."))
    subprime = _subprime_qty(hash_wo)
    bubble_items = {r.item_code for r in produced}
    plan = {d.item_code: subprime for d in wo.required_items if d.item_code in bubble_items}
    for d in wo.required_items:
        if d.item_code in plan and not flt(d.transferred_qty) and flt(d.required_qty) != subprime:
            d.db_set("required_qty", subprime, update_modified=False)
    _reset_press_qty(wo, subprime, bubble_items)
    return plan


def _press_yield(wo, input_items):
    """Expected rosin per gram of hash, from the press Work Order's own BOM (output qty / hash input qty)."""
    if not wo.bom_no:
        return 0.0
    bom = frappe.db.get_value("BOM", wo.bom_no, ["quantity"], as_dict=True)
    hash_in = flt(frappe.db.sql(
        "select sum(stock_qty) from `tabBOM Item` where parent = %s and item_code in %s",
        (wo.bom_no, tuple(input_items) or ("",)),
    )[0][0])
    return flt(bom.quantity) / hash_in if bom and hash_in else 0.0


def _reset_press_qty(wo, subprime, input_items):
    """The press only gets the Subprime, so its planned output is Subprime x expected yield, not full hash x yield."""
    if flt(wo.produced_qty) or frappe.db.exists(
        "Stock Entry", {"work_order": wo.name, "purpose": "Manufacture", "docstatus": 1}
    ):
        return
    target = flt(subprime * _press_yield(wo, input_items), 4)
    if target <= 0 or abs(flt(wo.qty) - target) < 0.0001:
        return
    old = flt(wo.qty)
    wo.db_set("qty", target, update_modified=False)
    for jc in frappe.get_all("Job Card", filters={"work_order": wo.name, "docstatus": 0}, pluck="name"):
        frappe.db.set_value("Job Card", jc, "for_quantity", target, update_modified=False)
    wo.add_comment("Info", f"Planned qty set from {old} to {target}: Subprime {subprime} g x expected yield.")


PRESS_OPERATION = "Rosin Pressing"


def press_rules(work_order):
    """For a Rosin Pressing Work Order: limit = grams of hash it got (rosin can never be more), microns = the sizes the
    press may record (Live Bubble presses only get the Subprime: 150u and 45u). None for every other Work Order."""
    if not work_order or not frappe.db.exists(
        "Work Order Operation", {"parent": work_order, "operation": PRESS_OPERATION}
    ):
        return None
    wo = frappe.db.get_value(
        "Work Order", work_order, ["material_request", "skip_transfer", "production_item"], as_dict=True
    )
    fg_uom = frappe.db.get_value("Item", wo.production_item, "stock_uom")
    limit = 0.0
    for d in frappe.get_all(
        "Work Order Item", filters={"parent": work_order},
        fields=["item_code", "required_qty", "transferred_qty"],
    ):
        if frappe.db.get_value("Item", d.item_code, "stock_uom") != fg_uom:
            continue
        limit += flt(d.required_qty) if wo.skip_transfer else flt(d.transferred_qty)
    routing = frappe.db.get_value("Material Request", wo.material_request, "custom_routing") if wo.material_request else None
    return frappe._dict(
        limit=flt(limit, 3) if limit > 0 else None,
        microns=list(SUBPRIME_MICRONS) if routing == LIVE_BUBBLE_ROUTING else None,
    )


def _check_press_microns(work_order, rows):
    rules = press_rules(work_order)
    if not rules:
        return
    if rules.microns:
        bad = sorted({r.get("micron_size") for r in rows if r.get("micron_size") not in rules.microns})
        if bad:
            frappe.throw(_("A Live Bubble press only takes {0}. Remove: {1}.").format(
                " and ".join(rules.microns), ", ".join(b or "(blank)" for b in bad)))
    total = flt(sum(flt(r.get("grams_collected")) for r in rows), 3)
    if rules.limit is not None and total > rules.limit + 0.0005:
        frappe.throw(_("Rosin total {0} g is more than the {1} g of hash transferred to {2}.").format(
            total, rules.limit, work_order))


@frappe.whitelist()
def get_transfer_preview(work_order):
    wo = frappe.get_doc("Work Order", work_order)
    subprime = _subprime_plan(wo) or {}

    existing_transfer = frappe.db.exists("Stock Entry", {
        "work_order": wo.name,
        "purpose": "Material Transfer for Manufacture",
        "docstatus": 1,
    })

    rows = []
    for d in wo.required_items:
        rows.append({
            "item_code": d.item_code,
            "item_name": d.item_name,
            "from_warehouse": d.source_warehouse or wo.source_warehouse,
            "to_warehouse": wo.wip_warehouse,
            "qty": flt(d.required_qty) - flt(d.transferred_qty),
            "uom": frappe.db.get_value("Item", d.item_code, "stock_uom") or "Nos",
            "transferred_qty": flt(d.transferred_qty),
            "required_qty": flt(d.required_qty),
            "label": SUBPRIME_LABEL if d.item_code in subprime else "",
        })

    return {
        "work_order": wo.name,
        "item_name": wo.item_name,
        "project": wo.project,
        "already_transferred": bool(existing_transfer),
        "rows": [r for r in rows if r["qty"] > 0],
    }


@frappe.whitelist()
def execute_transfer(work_order, posting_datetime=None):
    from erpnext.manufacturing.doctype.work_order.work_order import make_stock_entry

    wo = frappe.get_doc("Work Order", work_order)
    subprime = _subprime_plan(wo) or {}
    se = frappe.get_doc(make_stock_entry(work_order, "Material Transfer for Manufacture"))
    for d in se.items:
        if d.item_code in subprime:
            d.qty = subprime[d.item_code]
            d.transfer_qty = flt(d.qty) * flt(d.conversion_factor or 1)

    _apply_posting_datetime(se, posting_datetime)

    se.flags.ignore_permissions = True
    se.insert()
    se.submit()
    frappe.db.commit()

    return {"name": se.name, "docstatus": se.docstatus}


def _resolve_sub_operations(jc):
    if not jc.operation:
        return []
    op_sub_ops = frappe.get_all(
        "Sub Operation",
        filters={"parent": jc.operation},
        fields=["operation", "time_in_mins"],
        order_by="idx asc",
    )
    return [{"operation": s.operation, "time_in_mins": s.time_in_mins} for s in op_sub_ops]


def _job_card_full_detail(jc):
    if isinstance(jc, str):
        jc = frappe.get_doc("Job Card", jc)

    item_name = frappe.db.get_value("Item", jc.production_item, "item_name") or jc.production_item
    sub_operations = _resolve_sub_operations(jc)
    assigned = _get_assignments(jc)
    notes = _get_notes(jc)

    employee_names = {}
    for tl in jc.time_logs:
        if tl.employee and tl.employee not in employee_names:
            employee_names[tl.employee] = frappe.db.get_value("Employee", tl.employee, "employee_name") or tl.employee

    time_logs = []
    for tl in jc.time_logs:
        time_logs.append({
            "idx": tl.idx,
            "operation": tl.operation or "",
            "employee": tl.employee or "",
            "employee_name": employee_names.get(tl.employee, "") if tl.employee else "",
            "workstation": tl.get("custom_workstation") or "",
            "ended": 1 if tl.get("custom_ended") else 0,
            "from_time": str(tl.from_time) if tl.from_time else None,
            "to_time": str(tl.to_time) if tl.to_time else None,
            "time_in_mins": flt(tl.time_in_mins),
            "completed_qty": flt(tl.completed_qty),
            "cost": flt(tl.get("custom_sub_op_cost")),
        })

    active_timer = None
    for tl in reversed(time_logs):
        if tl["from_time"] and not tl["to_time"]:
            active_timer = tl
            break

    if sub_operations:
        by_op = {}
        for tl in time_logs:
            op = tl["operation"] or jc.operation
            agg = by_op.setdefault(op, {"mins": 0.0, "cost": 0.0, "qty": 0.0, "running": False, "ended": False, "last": None})
            agg["last"] = tl
            if tl["ended"]:
                agg["ended"] = True
            agg["mins"] += tl["time_in_mins"]
            agg["cost"] += tl["cost"]
            agg["qty"] += tl["completed_qty"]
            if tl["from_time"] and not tl["to_time"]:
                agg["running"] = True

        for so in sub_operations:
            agg = by_op.get(so["operation"], {})
            so["total_mins"] = flt(agg.get("mins"))
            so["total_cost"] = flt(agg.get("cost"))
            so["completed_qty"] = flt(agg.get("qty"))
            last = agg.get("last") or {}
            so["ended"] = bool(agg.get("ended")) and not agg.get("running")
            so["employee"] = last.get("employee") or ""
            so["employee_name"] = last.get("employee_name") or ""
            so["workstation"] = last.get("workstation") or ""
            so["default_workstation"] = _default_workstation(jc, so["operation"])
            so["assigned_employee"] = assigned.get(so["operation"], "")
            so["assigned_employee_name"] = _employee_name(so["assigned_employee"])
            so["note"] = notes.get(so["operation"], "")
            if agg.get("running"):
                so["status"] = "active"
            elif agg.get("mins"):
                so["status"] = "done"
            else:
                so["status"] = "pending"

    micron_rows = []
    for row in jc.get("custom_micron_collection_detail") or []:
        micron_rows.append({
            "item": row.item,
            "item_name": frappe.db.get_value("Item", row.item, "item_name") if row.item else "",
            "micron_size": row.micron_size,
            "grams_collected": flt(row.grams_collected),
            "quality_grade": row.quality_grade or "",
            "collected_by": row.collected_by or "",
            "collected_by_name": frappe.db.get_value("Employee", row.collected_by, "employee_name") if row.collected_by else "",
            "notes": row.notes or "",
        })

    return {
        "name": jc.name,
        "production_item": jc.production_item,
        "item_name": item_name,
        "operation": jc.operation,
        "workstation": jc.workstation,
        "status": jc.status,
        "for_quantity": flt(jc.for_quantity),
        "total_completed_qty": flt(jc.total_completed_qty),
        "total_time_in_mins": flt(jc.total_time_in_mins),
        "total_cost": flt(jc.get("custom_sub_op_total_cost")),
        "docstatus": jc.docstatus,
        "work_order": jc.work_order,
        "sub_operations": sub_operations,
        "active_timer": active_timer,
        "time_logs": time_logs,
        "micron_rows": micron_rows,
        "last_employee": next((tl["employee"] for tl in reversed(time_logs) if tl["employee"]), ""),
        "last_employee_name": next((tl["employee_name"] for tl in reversed(time_logs) if tl["employee"]), ""),
        "default_workstation": jc.workstation or _default_workstation(jc, jc.operation),
        "assigned_employee": assigned.get(jc.operation or "", ""),
        "assigned_employee_name": _employee_name(assigned.get(jc.operation or "", "")),
        "note": notes.get(jc.operation or "", ""),
        "is_micron_op": jc.operation in MICRON_OPERATIONS,
        "press_rules": press_rules(jc.work_order) if jc.operation == PRESS_OPERATION else None,
    }


def _default_workstation(jc, operation):
    ws = frappe.db.get_value("Operation", operation, "workstation") if operation else None
    return ws or jc.workstation or ""


def _get_assignments(jc):
    return _json_map(jc, "custom_assigned_employees")


def _get_notes(jc):
    return _json_map(jc, "custom_sub_op_notes")


def _json_map(jc, fieldname):
    raw = jc.get(fieldname)
    if not raw:
        return {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    return raw if isinstance(raw, dict) else {}


def _employee_name(employee):
    if not employee:
        return ""
    return frappe.db.get_value("Employee", employee, "employee_name") or employee


@frappe.whitelist()
def assign_employee(job_card, employee=None, operation=None):
    jc = frappe.get_doc("Job Card", job_card)
    if jc.docstatus != 0:
        frappe.throw(_("Job Card must be a Draft to assign an employee."))

    operation = operation or jc.operation
    sub_op_names = [s["operation"] for s in _resolve_sub_operations(jc)]
    if sub_op_names and operation not in sub_op_names:
        frappe.throw(_("Select a valid sub-operation: {0}").format(", ".join(sub_op_names)))

    if employee and not frappe.db.exists("Employee", {"name": employee, "status": "Active"}):
        frappe.throw(_("Employee {0} is not active.").format(employee))

    assigned = _get_assignments(jc)
    if employee:
        assigned[operation] = employee
    else:
        assigned.pop(operation, None)
    jc.db_set("custom_assigned_employees", json.dumps(assigned) if assigned else None, notify=True)

    return {"operation": operation, "employee": employee or "", "employee_name": _employee_name(employee)}

NOTE_MAX_LENGTH = 140


@frappe.whitelist()
def save_sub_op_note(job_card, note=None, operation=None):
    jc = frappe.get_doc("Job Card", job_card)

    sub_op_names = [s["operation"] for s in _resolve_sub_operations(jc)]
    if not sub_op_names:
        operation = jc.operation
    elif operation not in sub_op_names:
        frappe.throw(_("Select a valid sub-operation: {0}").format(", ".join(sub_op_names)))

    note = (note or "").strip()[:NOTE_MAX_LENGTH]
    notes = _get_notes(jc)
    if note:
        notes[operation] = note
    else:
        notes.pop(operation, None)
    jc.db_set("custom_sub_op_notes", json.dumps(notes) if notes else None, notify=True)

    return {"operation": operation, "note": note}


@frappe.whitelist()
def get_default_employee():
    return frappe.db.get_value("Employee", {"user_id": frappe.session.user, "status": "Active"}, "name") or ""


@frappe.whitelist()
def start_timer(job_card, operation=None, employee=None, from_time=None, workstation=None):
    jc = frappe.get_doc("Job Card", job_card)

    if jc.docstatus != 0:
        frappe.throw(_("Job Card must be a Draft to start a timer."))

    new_op = operation or jc.operation
    for tl in jc.time_logs:
        if tl.from_time and not tl.to_time and (tl.operation or jc.operation) == new_op:
            frappe.throw(_("{0} is already running. Pause it first.").format(new_op))

    sub_op_names = [s["operation"] for s in _resolve_sub_operations(jc)]
    if sub_op_names and operation not in sub_op_names:
        frappe.throw(_("Select a valid sub-operation to start: {0}").format(", ".join(sub_op_names)))

    if not employee:
        employee = frappe.db.get_value("Employee", {"user_id": frappe.session.user}, "name")

    jc.append("time_logs", {
        "from_time": get_datetime(from_time) if from_time else now_datetime(),
        "operation": operation or jc.operation,
        "employee": employee or None,
        "custom_workstation": workstation or _default_workstation(jc, operation or jc.operation),
    })

    if jc.status == "Open":
        jc.status = "Work In Progress"

    jc.flags.ignore_mandatory = True
    jc.save(ignore_permissions=True)
    frappe.db.commit()

    return {"status": "started", "job_card_status": jc.status}


@frappe.whitelist()
def pause_timer(job_card, to_time=None, operation=None):
    jc = frappe.get_doc("Job Card", job_card)

    paused = False
    for tl in jc.time_logs:
        if operation and (tl.operation or jc.operation) != operation:
            continue
        if tl.from_time and not tl.to_time:
            tl.to_time = get_datetime(to_time) if to_time else now_datetime()
            from_dt = get_datetime(tl.from_time)
            to_dt = get_datetime(tl.to_time)
            if to_dt < from_dt:
                frappe.throw(_("'To' must be after the time it was started."))
            tl.time_in_mins = flt((to_dt - from_dt).total_seconds() / 60, 2)
            paused = True
            break

    if not paused:
        frappe.throw(_("No active timer to pause."))

    jc.flags.ignore_mandatory = True
    jc.save(ignore_permissions=True)
    frappe.db.commit()

    return {"status": "paused"}


@frappe.whitelist()
def end_sub_operation(job_card, operation=None, to_time=None, completed_qty=None):
    jc = frappe.get_doc("Job Card", job_card)
    if jc.docstatus != 0:
        frappe.throw(_("Job Card must be a Draft to end an operation."))
    operation = operation or jc.operation

    rows = [tl for tl in jc.time_logs if (tl.operation or jc.operation) == operation]
    if not rows:
        frappe.throw(_("{0} has not been started yet.").format(operation))

    for tl in rows:
        if tl.from_time and not tl.to_time:
            tl.to_time = get_datetime(to_time) if to_time else now_datetime()
            from_dt = get_datetime(tl.from_time)
            to_dt = get_datetime(tl.to_time)
            if to_dt < from_dt:
                frappe.throw(_("'To' must be after the time it was started."))
            tl.time_in_mins = flt((to_dt - from_dt).total_seconds() / 60, 2)

    rows[-1].custom_ended = 1
    if completed_qty not in (None, ""):
        if flt(completed_qty) < 0:
            frappe.throw(_("Completed Qty cannot be negative."))
        rows[-1].completed_qty = flt(completed_qty)

    jc.flags.ignore_mandatory = True
    jc.save(ignore_permissions=True)
    frappe.db.commit()

    return {"status": "ended"}


@frappe.whitelist()
def update_time_log_row(job_card, idx, from_time, to_time, workstation=None):
    jc = frappe.get_doc("Job Card", job_card)
    idx = int(idx)

    row = next((tl for tl in jc.time_logs if tl.idx == idx), None)
    if not row:
        frappe.throw(_("Time log row not found."))
    if row.from_time and not row.to_time:
        frappe.throw(_("Pause the running timer before editing its time."))

    new_from = get_datetime(from_time)
    new_to = get_datetime(to_time)
    if new_to < new_from:
        frappe.throw(_("'To' must be after 'From'."))

    row.from_time = new_from
    row.to_time = new_to
    if workstation is not None:
        if workstation and not frappe.db.exists("Workstation", workstation):
            frappe.throw(_("Workstation {0} does not exist.").format(workstation))
        row.custom_workstation = workstation or None

    jc.flags.ignore_mandatory = True
    jc.save(ignore_permissions=True)
    frappe.db.commit()

    return {"status": "updated", "idx": idx}


@frappe.whitelist()
def complete_sub_operation(job_card, completed_qty=0, operation=None):
    jc = frappe.get_doc("Job Card", job_card)

    for tl in jc.time_logs:
        if tl.from_time and not tl.to_time:
            tl.to_time = now_datetime()
            from_dt = get_datetime(tl.from_time)
            to_dt = get_datetime(tl.to_time)
            tl.time_in_mins = flt((to_dt - from_dt).total_seconds() / 60, 2)
            if flt(completed_qty):
                tl.completed_qty = flt(completed_qty)
            break

    jc.flags.ignore_mandatory = True
    jc.save(ignore_permissions=True)
    frappe.db.commit()

    return {"status": "completed"}


@frappe.whitelist()
def save_micron_data(job_card, rows):
    if isinstance(rows, str):
        rows = json.loads(rows)

    jc = frappe.get_doc("Job Card", job_card)
    if jc.operation == PRESS_OPERATION:
        _check_press_microns(jc.work_order, rows)

    jc.set("custom_micron_collection_detail", [])

    for row in rows:
        jc.append("custom_micron_collection_detail", {
            "item": row.get("item"),
            "micron_size": row.get("micron_size"),
            "grams_collected": flt(row.get("grams_collected")),
            "quality_grade": row.get("quality_grade"),
            "collected_by": row.get("collected_by"),
            "notes": row.get("notes"),
        })

    jc.flags.ignore_mandatory = True
    jc.save(ignore_permissions=True)
    frappe.db.commit()

    return {"status": "saved", "row_count": len(rows)}


@frappe.whitelist()
def complete_job_card(job_card, completed_qty=None, posting_datetime=None):
    jc = frappe.get_doc("Job Card", job_card)

    if jc.docstatus != 0:
        frappe.throw(_("Job Card must be a Draft to complete."))

    finished_at = get_datetime(posting_datetime) if posting_datetime else now_datetime()
    for tl in jc.time_logs:
        if tl.from_time and not tl.to_time:
            tl.to_time = finished_at if finished_at > get_datetime(tl.from_time) else now_datetime()
            from_dt = get_datetime(tl.from_time)
            to_dt = get_datetime(tl.to_time)
            tl.time_in_mins = flt((to_dt - from_dt).total_seconds() / 60, 2)

    micron_rows = jc.get("custom_micron_collection_detail") or []
    if jc.operation in MICRON_OUTPUT_OPERATIONS:
        if not micron_rows:
            frappe.throw(_("Enter the Microns for {0} first.").format(jc.operation))
        if jc.operation == PRESS_OPERATION:
            _check_press_microns(jc.work_order, [r.as_dict() for r in micron_rows])
        completed_qty = sum(flt(r.grams_collected) for r in micron_rows)

    if completed_qty is not None and jc.time_logs:
        _set_output_qty(jc, flt(completed_qty))

    jc.status = "Completed"
    jc.flags.ignore_mandatory = True
    jc.save(ignore_permissions=True)
    jc.submit()
    frappe.db.commit()

    se_result = None
    if jc.work_order:
        se_result = _auto_create_manufacture_se(jc.work_order, posting_datetime)

    return {
        "status": "completed",
        "job_card": jc.name,
        "stock_entry": se_result,
    }


def _all_job_cards_done(wo):
    for op in wo.operations:
        open_jcs = frappe.db.count("Job Card", {
            "work_order": wo.name,
            "operation": op.operation,
            "status": ["not in", ["Completed", "Cancelled"]],
            "docstatus": ["!=", 2],
        })
        if open_jcs > 0:
            return False
    return True


def _completed_output_qty(wo):
    if not wo.operations:
        return flt(wo.qty)
    last_op = sorted(wo.operations, key=lambda op: op.idx)[-1].operation
    done = frappe.db.sql(
        """select sum(total_completed_qty) from `tabJob Card`
        where work_order = %s and operation = %s and docstatus = 1""",
        (wo.name, last_op),
    )[0][0]
    return flt(done) or flt(wo.qty)


def _make_manufacture_se(wo):
    from erpnext.manufacturing.doctype.work_order.work_order import make_stock_entry

    se = make_stock_entry(wo.name, "Manufacture", wo.qty)
    output = _completed_output_qty(wo)
    se["fg_completed_qty"] = output
    for d in se["items"]:
        if d.get("is_finished_item"):
            d["qty"] = output
            d["transfer_qty"] = output * flt(d.get("conversion_factor") or 1)
    return se


def _auto_create_manufacture_se(work_order, posting_datetime=None):
    wo = frappe.get_doc("Work Order", work_order)

    if not _all_job_cards_done(wo):
        return {"created": False, "reason": "Not all Job Cards are completed yet."}

    existing = frappe.db.exists("Stock Entry", {
        "work_order": wo.name,
        "purpose": "Manufacture",
        "docstatus": ["!=", 2],
    })
    if existing:
        return {"created": False, "reason": "Manufacture Stock Entry already exists.", "name": existing}

    try:
        se = frappe.get_doc(_make_manufacture_se(wo))
        _apply_posting_datetime(se, posting_datetime)
        se.flags.ignore_permissions = True
        se.insert()
        frappe.db.commit()
    except Exception as e:
        frappe.db.rollback()
        return {"created": False, "reason": str(e)}

    try:
        se.submit()
        _finish_stage(se)
        frappe.db.commit()
        return {"created": True, "submitted": True, "name": se.name, "docstatus": se.docstatus}
    except Exception as e:
        frappe.db.rollback()
        return {
            "created": True, "submitted": False, "name": se.name, "docstatus": 0,
            "reason": _("Stock Entry {0} was created as Draft but could not be auto-submitted: {1}").format(se.name, e),
        }


def _finish_stage(se):
    """The stage is done once its Manufacture entry is in: Job Cards submitted, Work Order Completed even when the
    output differs from the planned qty (planned qty is only a default)."""
    from cannabis_management.doc_hooks.stock_entry import carry_produced_qty_to_sibling_work_order
    from cannabis_management.overrides.mr_run_status import sync

    for name in frappe.get_all(
        "Job Card", filters={"work_order": se.work_order, "docstatus": 0, "status": "Completed"}, pluck="name"
    ):
        jc = frappe.get_doc("Job Card", name)
        jc.flags.ignore_permissions = jc.flags.ignore_mandatory = True
        jc.submit()
    frappe.db.set_value("Work Order", se.work_order, "status", "Completed")
    # The hooks ran on submit, before the status was Completed; run them again now.
    carry_produced_qty_to_sibling_work_order(se)
    sync(frappe.db.get_value("Work Order", se.work_order, "material_request"))


@frappe.whitelist()
def get_manufacture_se_preview(work_order):
    wo = frappe.get_doc("Work Order", work_order)

    existing = frappe.db.get_value(
        "Stock Entry",
        {"work_order": wo.name, "purpose": "Manufacture", "docstatus": ["!=", 2]},
        "name",
    )
    if existing:
        se = frappe.get_doc("Stock Entry", existing)
        return {
            "existing": True,
            "not_ready": False,
            "name": se.name,
            "docstatus": se.docstatus,
            "rows": [{
                "item_code": d.item_code,
                "item_name": d.item_name,
                "qty": flt(d.qty),
                "uom": d.uom,
                "warehouse": d.t_warehouse or d.s_warehouse,
            } for d in se.items],
        }

    if not _all_job_cards_done(wo):
        return {
            "existing": False, "not_ready": True, "name": None, "docstatus": 0, "rows": [],
            "reason": _("Not all Job Cards for {0} are completed yet — finish every operation first.").format(wo.name),
        }

    se = _make_manufacture_se(wo)
    return {
        "existing": False,
        "not_ready": False,
        "name": None,
        "docstatus": 0,
        "rows": [{
            "item_code": d.item_code,
            "item_name": d.item_name,
            "qty": flt(d.qty),
            "uom": d.uom,
            "warehouse": d.t_warehouse or d.s_warehouse,
        } for d in se["items"]],
    }


@frappe.whitelist()
def create_manufacture_se(work_order, posting_datetime=None):
    result = _auto_create_manufacture_se(work_order, posting_datetime)
    if not result.get("created") and result.get("name"):
        se = frappe.get_doc("Stock Entry", result["name"])
        if se.docstatus == 0:
            se.flags.ignore_permissions = True
            se.submit()
            _finish_stage(se)
            frappe.db.commit()
            return {"created": True, "submitted": True, "name": se.name, "docstatus": se.docstatus}
        return {
            "created": False, "submitted": True, "name": se.name, "docstatus": se.docstatus,
            "reason": _("Stock Entry {0} is already submitted.").format(se.name),
        }
    return result


@frappe.whitelist()
def get_item_stock(item_code, warehouse=None):
    if not item_code:
        return {"actual_qty": 0, "total_qty": 0, "stock_uom": None}
    total_qty = frappe.db.sql(
        "select coalesce(sum(actual_qty), 0) from `tabBin` where item_code = %s", item_code
    )[0][0]
    actual_qty = flt(frappe.db.get_value(
        "Bin", {"item_code": item_code, "warehouse": warehouse}, "actual_qty"
    )) if warehouse else flt(total_qty)
    return {
        "actual_qty": actual_qty,
        "total_qty": flt(total_qty),
        "stock_uom": frappe.db.get_value("Item", item_code, "stock_uom"),
    }


@frappe.whitelist()
def get_routing_operations(routing):
    if not routing:
        return []
    return frappe.get_all(
        "BOM Operation",
        filters={"parent": routing, "parenttype": "Routing"},
        fields=["operation", "workstation_type", "workstation", "time_in_mins",
                 "sequence_id"],
        order_by="idx asc",
    )


@frappe.whitelist()
def get_items_for_picker(txt=None, item_group=None):
    filters = {"disabled": 0}
    if item_group:
        filters["item_group"] = item_group

    or_filters = None
    if txt:
        or_filters = [
            ["item_name", "like", f"%{txt}%"],
            ["name", "like", f"%{txt}%"],
        ]

    return frappe.get_all(
        "Item",
        filters=filters,
        or_filters=or_filters,
        fields=["name", "item_name", "item_group", "stock_uom"],
        order_by="item_name asc",
        limit=20,
    )


@frappe.whitelist()
def submit_material_request(material_request):
    mr = frappe.get_doc("Material Request", material_request)
    if mr.docstatus != 0:
        frappe.throw(_("Only Draft Material Requests can be submitted."))
    mr.submit()
    frappe.db.commit()
    return {"name": mr.name, "docstatus": mr.docstatus}


def _attachments(mr_name):
    rows = frappe.get_all(
        ATTACHMENT_DOCTYPE,
        filters={"parenttype": "Material Request", "parent": mr_name, "parentfield": ATTACHMENTS_FIELD},
        fields=["name", "attachment", "uploaded_by", "uploaded_on"],
        order_by="idx asc",
    )
    for r in rows:
        r.uploaded_by_name = frappe.utils.get_fullname(r.uploaded_by) if r.uploaded_by else ""
    return rows


def _writable_run(material_request):
    mr = frappe.get_doc("Material Request", material_request)
    mr.check_permission("write")
    if mr.docstatus == 2:
        frappe.throw(_("Material Request {0} is cancelled.").format(mr.name))
    return mr


def _touch(mr):
    frappe.db.set_value(
        "Material Request", mr.name,
        {"modified": now_datetime(), "modified_by": frappe.session.user},
        update_modified=False,
    )
    mr.reload()
    mr.notify_update()


@frappe.whitelist()
def add_attachment(material_request, file_url):
    mr = _writable_run(material_request)
    if not file_url:
        frappe.throw(_("No file to attach."))
    last_idx = frappe.db.sql(
        "select max(idx) from `tabMaterial Request Attachment` where parenttype = 'Material Request' and parent = %s",
        mr.name,
    )[0][0]
    frappe.get_doc({
        "doctype": ATTACHMENT_DOCTYPE,
        "parenttype": "Material Request",
        "parent": mr.name,
        "parentfield": ATTACHMENTS_FIELD,
        "idx": (last_idx or 0) + 1,
        "attachment": file_url,
        "uploaded_by": frappe.session.user,
        "uploaded_on": now_datetime(),
    }).db_insert()
    _touch(mr)
    return _attachments(mr.name)


@frappe.whitelist()
def remove_attachment(material_request, row):
    mr = _writable_run(material_request)
    file_url = frappe.db.get_value(
        ATTACHMENT_DOCTYPE, {"name": row, "parenttype": "Material Request", "parent": mr.name}, "attachment"
    )
    if file_url is None:
        frappe.throw(_("That attachment is not on {0}.").format(mr.name))
    frappe.db.delete(ATTACHMENT_DOCTYPE, {"name": row})
    for idx, name in enumerate(r.name for r in _attachments(mr.name)):
        frappe.db.set_value(ATTACHMENT_DOCTYPE, name, "idx", idx + 1, update_modified=False)

    if file_url and not frappe.db.exists(ATTACHMENT_DOCTYPE, {"parent": mr.name, "attachment": file_url}):
        for file_name in frappe.get_all(
            "File",
            filters={"attached_to_doctype": "Material Request", "attached_to_name": mr.name, "file_url": file_url},
            pluck="name",
        ):
            frappe.delete_doc("File", file_name)
    _touch(mr)
    return _attachments(mr.name)


def install_custom_fields():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    create_custom_fields(
        {
            "Material Request": [
                {
                    "fieldname": ATTACHMENTS_FIELD,
                    "label": "Attachments",
                    "fieldtype": "Table",
                    "options": ATTACHMENT_DOCTYPE,
                    "insert_after": "custom_project",
                    "allow_on_submit": 1,
                    "no_copy": 1,
                    "description": "Also added to from the run's card on the Manufacturing Process page.",
                }
            ],
            "Item": [
                {
                    "fieldname": "brick_item",
                    "label": "Brick Item",
                    "fieldtype": "Link",
                    "options": "Item",
                    "insert_after": "item_group",
                    "description": "Brick SKU made from this item.",
                }
            ],
            "Conversion Entry": [
                {
                    "fieldname": "conversion_purpose",
                    "label": "Conversion Purpose",
                    "fieldtype": "Select",
                    "options": "\nTiering\nBrick",
                    "insert_after": "custom_work_order",
                    "read_only": 1,
                    "no_copy": 1,
                    "description": "Set by the Manufacturing Process page.",
                }
            ],
        },
        ignore_validate=True,
    )

TIERING_OPERATION = "Rosin Pressing"


def _tiering_source(work_order):
    wo = frappe.get_doc("Work Order", work_order)
    if wo.docstatus != 1:
        frappe.throw(_("Work Order {0} is not submitted.").format(work_order))
    if not frappe.db.exists("Job Card", {"work_order": wo.name, "operation": TIERING_OPERATION}):
        frappe.throw(_("Tiering Product is only for the {0} Work Order.").format(TIERING_OPERATION))
    return wo


def _produced_rows(work_order):
    """What the Work Order's submitted Manufacture entries put into stock, per item and warehouse."""
    rows = frappe.db.sql(
        """
        SELECT d.item_code, d.item_name, d.t_warehouse AS warehouse, SUM(d.qty) AS produced_qty
        FROM `tabStock Entry Detail` d
        JOIN `tabStock Entry` se ON se.name = d.parent
        WHERE se.work_order = %s AND se.purpose = 'Manufacture' AND se.docstatus = 1
          AND d.is_finished_item = 1 AND IFNULL(d.t_warehouse, '') != ''
        GROUP BY d.item_code, d.item_name, d.t_warehouse
        ORDER BY MIN(d.idx)
        """,
        work_order,
        as_dict=True,
    )
    for r in rows:
        r.produced_qty = flt(r.produced_qty)
    return rows


def _tiering_sources(wo):
    rows = _produced_rows(wo.name)
    if not rows:
        frappe.throw(_("Create Rosin first: {0} has no submitted Manufacture entry yet.").format(wo.name))
    for r in rows:
        r.produced_qty = flt(r.produced_qty)
        r.available_qty = flt(frappe.db.get_value(
            "Bin", {"item_code": r.item_code, "warehouse": r.warehouse}, "actual_qty"
        ))
        r.tier_qty = flt(min(r.produced_qty, r.available_qty), 3)
        r.stock_uom = frappe.db.get_value("Item", r.item_code, "stock_uom")
    return rows


@frappe.whitelist()
def make_tiering_conversion_entry(work_order):
    wo, ce = _new_tiering_entry(work_order)
    for src in _tiering_sources(wo):
        if src.tier_qty <= 0:
            continue
        ce.append("items", {
            "conversion_type": "1 to 1",
            "source_warehouse": src.warehouse,
            "target_warehouse": wo.fg_warehouse or src.warehouse,
            "raw_material_1": src.item_code,
            "qty_rm_1": src.tier_qty,
        })
    if not ce.items:
        frappe.throw(_("Nothing left to tier: what {0} produced is no longer in stock.").format(wo.name))
    return ce.as_dict()


def _new_tiering_entry(work_order):
    wo = _tiering_source(work_order)
    done = frappe.db.get_value(
        "Conversion Entry", {"custom_work_order": wo.name, "docstatus": 1, "conversion_purpose": ["!=", BRICK]}, "name"
    )
    if done:
        frappe.throw(_("{0} has already been tiered in {1}.").format(wo.name, done))
    return wo, _new_conversion_entry(wo, TIERING)


def _new_conversion_entry(wo, purpose):
    ce = frappe.new_doc("Conversion Entry")
    ce.company = wo.company
    ce.project = wo.project
    ce.posting_date = frappe.utils.nowdate()
    ce.custom_work_order = wo.name
    ce.conversion_purpose = purpose
    return ce


def _conversion_counts(conversion_type):
    try:
        rm, fg = (int(x) for x in (conversion_type or "").split(" to "))
    except ValueError:
        return 1, 1
    return max(1, min(rm, 7)), max(1, min(fg, 3))


@frappe.whitelist()
def create_tiering_conversion(work_order, items):
    _lock_work_order(work_order)
    wo, ce = _new_tiering_entry(work_order)
    return _submit_conversion(ce, items, {src.item_code: src for src in _tiering_sources(wo)})


def _submit_conversion(ce, items, own):
    """Fill ce from the dialog rows and submit it. own: {item_code: {tier_qty, produced_qty}}, what this run may use."""
    items = frappe.parse_json(items) if isinstance(items, str) else (items or [])
    fields = {
        df.fieldname for df in frappe.get_meta("Conversion Entry Item").fields
        if df.fieldtype not in ("Section Break", "Column Break", "Tab Break")
    }
    for row in items:
        values = {k: v for k, v in (row or {}).items() if k in fields}
        if not any(values.get(f) for f in ("raw_material_1", "finished_good_1")):
            continue
        rm_count, fg_count = _conversion_counts(values.get("conversion_type"))
        for n in range(rm_count + 1, 8):
            for f in ("raw_material_{0}", "qty_rm_{0}", "rm_{0}_tag"):
                values.pop(f.format(n), None)
        for n in range(fg_count + 1, 4):
            for f in ("finished_good_{0}", "qty_fg_{0}", "fg_{0}_tag", "fg_{0}_picture"):
                values.pop(f.format(n), None)
        ce.append("items", values)
    if not ce.items:
        frappe.throw(_("Add at least one row with a Raw Material and a Finished Good."))
    for row in ce.items:
        for n in range(1, 4):
            code = row.get("finished_good_{0}".format(n))
            if code and not row.get("fg_{0}_picture".format(n)):
                frappe.throw(_("Row {0}: add a picture of Finished Good {1} ({2}).").format(row.idx, n, code))

    used = {}
    for row in ce.items:
        for n in range(1, 8):
            code = row.get("raw_material_{0}".format(n))
            if code in own:
                used[code] = flt(used.get(code, 0) + flt(row.get("qty_rm_{0}".format(n))), 3)
    for code, qty in used.items():
        if qty > own[code].tier_qty:
            frappe.throw(
                _("{0}: {1} used, but this run has {2} of it left (it produced {3}).").format(
                    code, qty, own[code].tier_qty, own[code].produced_qty
                )
            )

    ce.flags.ignore_permissions = True
    ce.insert()
    ce.submit()
    _attach_tier_pictures(ce)
    return {
        "conversion_entry": ce.name,
        "stock_entries": frappe.get_all(
            "Stock Entry",
            filters={"custom_conversion_entry_reference": ce.name, "docstatus": 1},
            pluck="name",
            order_by="creation asc",
        ),
    }


def _prime_qty(hash_wo):
    """Live Bubble prime: every micron that does not go to the press (120u - 73u)."""
    return flt(sum(flt(r.grams_collected) for r in _micron_rows(hash_wo) if r.micron_size not in SUBPRIME_MICRONS), 3)


BRICK_GROUP = "Hash Bricks"
BRICK_SUFFIX = {LIVE_BUBBLE_ROUTING: "Live Hash Brick", CURED_BUBBLE_ROUTING: "Cured Hash Brick"}


def _strain(item_name):
    """'GMO - Bubble Hash' -> 'GMO' (the same '<Strain> - <product>' naming tiering uses for '<Strain> - T1')."""
    name = (item_name or "").strip()
    return name.rpartition(" - ")[0].strip() if " - " in name else name


def _find_brick_item(item_code, item_name, routing):
    """The strain's brick in Hash Bricks: '<Strain> - Live/Cured Hash Brick', else '<Strain> - Hash Brick', else any
    '<Strain> - ...Brick'. Falls back to the hash item's Brick Item field. None when nothing matches."""
    strain = _strain(item_name)
    if strain and not strain.upper().startswith("TEMPLATE"):
        rows = frappe.get_all(
            "Item",
            filters={"item_group": BRICK_GROUP, "disabled": 0, "has_variants": 0,
                     "item_name": ["like", f"{strain} - %brick%"]},
            fields=["name", "item_name"],
            order_by="creation asc",
        )
        want = [f"{strain} - {BRICK_SUFFIX.get(routing, '')}".lower(), f"{strain} - hash brick".lower()]
        for target in want:
            hit = next((r.name for r in rows if r.item_name.strip().lower() == target), None)
            if hit:
                return hit
        if rows:
            return rows[0].name
    return frappe.db.get_value("Item", item_code, "brick_item") or None


def _brick_state(hash_wo, routing):
    """Brick Up on a bubble run's Hash Processing Work Order, ready as soon as Bubble Hash is made.
    Grams to brick: Live = prime microns (120u - 73u) only; Cured = everything made. Less what is already bricked,
    capped by stock."""
    entries = frappe.get_all(
        "Conversion Entry",
        filters={"custom_work_order": hash_wo, "docstatus": 1, "conversion_purpose": BRICK},
        pluck="name",
        order_by="creation asc",
    )
    state = frappe._dict(ready=False, remaining=0.0, produced=0.0, entries=entries, brickable=0.0,
                         item_code=None, item_name=None, warehouse=None, brick_item=None)
    produced = _produced_rows(hash_wo)
    if not produced:
        return state
    # shortcut: one bubble item per run ("one item, all microns" in the spec); upgrade if microns get their own SKUs
    src = produced[0]
    state.update(item_code=src.item_code, item_name=src.item_name, warehouse=src.warehouse, produced=src.produced_qty,
                 ready=True, brick_item=_find_brick_item(src.item_code, src.item_name, routing))
    state.brickable = min(_prime_qty(hash_wo), src.produced_qty) if routing == LIVE_BUBBLE_ROUTING else src.produced_qty
    bricked = flt(frappe.db.sql(
        """select sum(qty_rm_1) from `tabConversion Entry Item`
        where parenttype = 'Conversion Entry' and parent in %s and raw_material_1 = %s""",
        (entries or [""], src.item_code),
    )[0][0])
    available = flt(frappe.db.get_value("Bin", {"item_code": src.item_code, "warehouse": src.warehouse}, "actual_qty"))
    state.remaining = flt(max(0.0, min(state.brickable - bricked, available)), 3)
    return state


def _brick_pending(routing, hash_wos):
    if routing not in BUBBLE_ROUTINGS:
        return False
    return any((st := _brick_state(w, routing)).ready and st.remaining > 0 for w in hash_wos)


def _brick_source(work_order):
    wo = frappe.get_doc("Work Order", work_order)
    routing = frappe.db.get_value("Material Request", wo.material_request, "custom_routing") if wo.material_request else None
    if wo.docstatus != 1 or routing not in BUBBLE_ROUTINGS or not any(op.operation == "Hash Processing" for op in wo.operations):
        frappe.throw(_("Brick Up is only for the Hash Processing stage of a Live or Cured Bubble run."))
    state = _brick_state(wo.name, routing)
    if not state.ready:
        frappe.throw(_("Create Bubble Hash first."))
    if state.remaining <= 0:
        frappe.throw(_("Nothing left to brick from {0}.").format(wo.name))
    return wo, state


@frappe.whitelist()
def make_brick_conversion_entry(work_order):
    """An unsaved 1-to-1 Conversion Entry from the bubble item to its Brick Item, for the Brick Up dialog."""
    wo, state = _brick_source(work_order)
    ce = _new_conversion_entry(wo, BRICK)
    ce.append("items", {
        "conversion_type": "1 to 1",
        "source_warehouse": state.warehouse,
        "target_warehouse": wo.fg_warehouse or state.warehouse,
        "raw_material_1": state.item_code,
        "qty_rm_1": state.remaining,
        "finished_good_1": state.brick_item,
        "qty_fg_1": state.remaining,
    })
    out = ce.as_dict()
    if not state.brick_item:
        routing = frappe.db.get_value("Material Request", wo.material_request, "custom_routing")
        out["brick_message"] = _("No brick item found for {0} in {1}. Pick the brick SKU (e.g. \"{2} - {3}\").").format(
            _strain(state.item_name) or state.item_code, BRICK_GROUP, _strain(state.item_name), BRICK_SUFFIX.get(routing, "Hash Brick"))
    return out


@frappe.whitelist()
def create_brick_conversion(work_order, items):
    _lock_work_order(work_order)
    wo, state = _brick_source(work_order)
    own = {state.item_code: frappe._dict(tier_qty=state.remaining, produced_qty=state.produced)}
    return _submit_conversion(_new_conversion_entry(wo, BRICK), items, own)


TIER_LABELS = {"Tier 1": "T1", "Tier 1 Plus": "T1+", "Tier 2": "T2", "Tier 3": "T3"}


def _attach_tier_pictures(ce):
    """The pictures are uploaded before the Conversion Entry exists; file them under it."""
    urls = {row.get("fg_{0}_picture".format(n)) for row in ce.items for n in range(1, 4)} - {None, ""}
    for url in urls:
        for name in frappe.get_all("File", filters={"file_url": url, "attached_to_name": ["is", "not set"]}, pluck="name"):
            frappe.db.set_value("File", name, {"attached_to_doctype": "Conversion Entry", "attached_to_name": ce.name})


def tiering_pictures(conversion_entries):
    """Every tier product of the given Conversion Entries, with its picture (blank before pictures were asked)."""
    if isinstance(conversion_entries, str):
        conversion_entries = [conversion_entries]
    if not conversion_entries:
        return []
    fields = ["parent", "idx"] + [f.format(n) for n in range(1, 4)
                                  for f in ("finished_good_{0}", "qty_fg_{0}", "fg_{0}_picture")]
    rows = frappe.get_all("Conversion Entry Item", fields=fields, order_by="parent, idx",
                          filters={"parenttype": "Conversion Entry", "parent": ["in", conversion_entries]})
    codes = {r.get("finished_good_{0}".format(n)) for r in rows for n in range(1, 4)} - {None, ""}
    info = {i.name: i for i in frappe.get_all("Item", filters={"name": ["in", list(codes) or [""]]},
                                              fields=["name", "item_name", "item_group", "stock_uom"])}
    out = []
    for r in rows:
        for n in range(1, 4):
            code = r.get("finished_good_{0}".format(n))
            if not code:
                continue
            i = info.get(code) or frappe._dict()
            out.append({
                "conversion_entry": r.parent,
                "item_code": code,
                "item_name": i.item_name or code,
                "item_group": i.item_group or "",
                "tier": TIER_LABELS.get(i.item_group, i.item_group or ""),
                "qty": flt(r.get("qty_fg_{0}".format(n)), 3),
                "uom": i.stock_uom or "",
                "picture": r.get("fg_{0}_picture".format(n)) or "",
            })
    return out


def _lock_work_order(work_order):
    """Serialise Tiering / Brick Up per Work Order: a second click or tab waits here, then sees the first entry."""
    frappe.db.sql("select name from `tabWork Order` where name = %s for update", work_order)


def guard_duplicate_conversion(doc, method=None):
    """before_submit of a Conversion Entry linked to a Work Order (page or desk): no second tiering of the same
    rosin, and no brick beyond the grams still left to brick."""
    if not doc.get("custom_work_order"):
        return
    _lock_work_order(doc.custom_work_order)
    if doc.get("conversion_purpose") == BRICK:
        routing = frappe.db.get_value(
            "Material Request", frappe.db.get_value("Work Order", doc.custom_work_order, "material_request"), "custom_routing")
        state = _brick_state(doc.custom_work_order, routing)
        used = flt(sum(flt(r.qty_rm_1) for r in doc.items if r.raw_material_1 == state.item_code), 3)
        if used > state.remaining + 0.0005:
            frappe.throw(_("{0} g of {1} already bricked or not left: only {2} g can still be bricked from {3}{4}.").format(
                used, state.item_code, state.remaining, doc.custom_work_order,
                _(" (bricked in {0})").format(", ".join(state.entries)) if state.entries else ""), title=_("Brick Up"))
        return
    if not frappe.db.exists("Work Order Operation", {"parent": doc.custom_work_order, "operation": TIERING_OPERATION}):
        return
    filters = {"custom_work_order": doc.custom_work_order, "docstatus": 1, "conversion_purpose": ["!=", BRICK]}
    if doc.name:
        filters["name"] = ["!=", doc.name]
    done = frappe.db.get_value("Conversion Entry", filters, "name")
    if done:
        frappe.throw(_("{0} has already been tiered in {1}.").format(doc.custom_work_order, done), title=_("Tiering"))


def submit_tiering_stock_entries(doc, method=None):
    if not doc.get("custom_work_order"):
        return
    drafts = frappe.get_all(
        "Stock Entry",
        filters={"custom_conversion_entry_reference": doc.name, "docstatus": 0},
        pluck="name",
        order_by="creation asc",
    )
    if len(drafts) != len(doc.items):
        frappe.throw(
            _("Only {0} of {1} Stock Entries could be created for {2}. Check the Error Log.").format(
                len(drafts), len(doc.items), doc.name
            )
        )
    for name in drafts:
        se = frappe.get_doc("Stock Entry", name)
        if doc.get("project"):  # tiering / brick output traceable to its batch (spec 2026-12-16)
            se.project = doc.project
            for d in se.items:
                d.project = doc.project
        se.flags.ignore_permissions = True
        se.submit()

FROZEN_TO_ROSIN_EXPECTED_YIELD = 3.0
PRODUCTION_LOG_OP_ORDER = ["Hash Processing", "Rosin Pressing"]
PRODUCTION_LOG_STAGE_LABELS = {"Hash Processing": "Bubble Hash", "Rosin Pressing": "Rosin"}


def run_production_log(material_request):
    run = get_run_detail(material_request)
    mr = run["material_request"]
    expected = {fg["item"]: fg["expected_yield_"] for fg in run["finished_goods"] if fg.get("item")}

    source = [{
        "item_code": d["item_code"],
        "item_name": d["item_name"],
        "item_group": frappe.db.get_value("Item", d["item_code"], "item_group") or "",
        "lbs": flt(d["qty"]),
        "grams": flt(d["qty"]) * LBS_TO_GRAM,
    } for d in run["items"]]
    input_grams = sum(s["grams"] for s in source)

    team, workstations, notes, stages, starts_all = {}, [], [], [], []
    for wo in sorted(run["work_orders"], key=_production_log_rank):
        jcs = wo["job_cards"]
        operation = jcs[0]["operation"] if jcs else ""
        steps = []
        for jc in jcs:
            sub_ops = jc["sub_operations"] or [{"operation": jc["operation"], "note": jc.get("note")}]
            for so in sub_ops:
                logs = [tl for tl in jc["time_logs"]
                        if not jc["sub_operations"] or (tl["operation"] or jc["operation"]) == so["operation"]]
                starts = [get_datetime(tl["from_time"]) for tl in logs if tl["from_time"]]
                ends = [get_datetime(tl["to_time"]) for tl in logs if tl["to_time"]]
                running = any(tl["from_time"] and not tl["to_time"] for tl in logs)
                people = list(dict.fromkeys(tl["employee_name"] for tl in logs if tl["employee_name"]))
                for tl in logs:
                    if tl["employee"]:
                        team.setdefault(tl["employee"], tl["employee_name"])
                    if tl["workstation"] and tl["workstation"] not in workstations:
                        workstations.append(tl["workstation"])
                starts_all += starts
                note = so.get("note") or ""
                if note:
                    notes.append({"where": f"{operation} · {so['operation']}", "note": note})
                steps.append({
                    "name": so["operation"],
                    "employees": ", ".join(people),
                    "initials": " ".join(_initials(p) for p in people),
                    "workstation": logs[-1]["workstation"] if logs else "",
                    "start": format_datetime(min(starts), "MM/dd HH:mm") if starts else "",
                    "end": "running" if running else (format_datetime(max(ends), "MM/dd HH:mm") if ends else ""),
                    "duration": _fmt_duration(sum(tl["time_in_mins"] for tl in logs)) if logs else "",
                    "note": note,
                })

        posted = ""
        if wo["manufacture_entry"]:
            se = frappe.db.get_value(
                "Stock Entry", wo["manufacture_entry"], ["posting_date", "posting_time"], as_dict=True)
            posted = format_datetime(get_datetime(f"{se.posting_date} {se.posting_time}"), "MM/dd/yy HH:mm")
        stage_people = list(dict.fromkeys(p for s in steps for p in s["employees"].split(", ") if p))
        stages.append({
            "operation": operation,
            "label": PRODUCTION_LOG_STAGE_LABELS.get(operation) or wo["item_name"],
            "item_code": wo["production_item"],
            "item_name": wo["item_name"],
            "item_group": frappe.db.get_value("Item", wo["production_item"], "item_group") or "",
            "workstation": jcs[0]["workstation"] if jcs else "",
            "planned": wo["qty"],
            "made": bool(wo["manufacture_entry"]),
            "produced": wo["produced_qty"] if wo["manufacture_entry"] else 0,
            "manufacture_entry": wo["manufacture_entry"] or "",
            "posted": posted,
            "expected_yield": expected.get(wo["production_item"]),
            "initials": " ".join(_initials(p) for p in stage_people),
            "microns": [m for jc in jcs for m in jc["micron_rows"]],
            "steps": steps,
        })

    hash_stage = next((s for s in stages if s["operation"] == "Hash Processing"), None)
    rosin_stage = next((s for s in stages if s["operation"] == "Rosin Pressing"), None)
    yields = []
    if hash_stage:
        yields.append(_yield_row("Bubble Hash from Fresh Frozen", hash_stage, input_grams, hash_stage["expected_yield"]))
    if hash_stage and rosin_stage:
        yields.append(_yield_row("Rosin from Bubble Hash", rosin_stage, hash_stage["produced"], rosin_stage["expected_yield"]))
    if rosin_stage:
        yields.append(_yield_row("Fresh Frozen to Rosin (overall)", rosin_stage, input_grams, FROZEN_TO_ROSIN_EXPECTED_YIELD))

    first = min(starts_all) if starts_all else None
    return {
        "name": mr["name"],
        "batch": mr["project_name"] or "",
        "routing": mr["routing"] or "",
        "company": mr["company"],
        "production_date": format_date(first or mr["transaction_date"], "MM/dd/yyyy"),
        "production_time": format_datetime(first, "hh:mm a") if first else "",
        "completed": rosin_stage["posted"] if rosin_stage else "",
        "rosin_done": bool(rosin_stage and rosin_stage["made"]),
        "manufactured_by": ", ".join(team.values()),
        "team": [{"name": n, "initials": _initials(n)} for n in team.values()],
        "workstations": workstations,
        "source": source,
        "input_grams": input_grams,
        "input_lbs": sum(s["lbs"] for s in source),
        "stages": stages,
        "yields": yields,
        "notes": notes,
    }


def _production_log_rank(wo):
    op = wo["job_cards"][0]["operation"] if wo["job_cards"] else ""
    return PRODUCTION_LOG_OP_ORDER.index(op) if op in PRODUCTION_LOG_OP_ORDER else len(PRODUCTION_LOG_OP_ORDER)


def _yield_row(label, stage, basis_grams, expected_pct):
    made = stage["made"] and flt(basis_grams) > 0
    return {
        "label": label,
        "expected": expected_pct,
        "grams": stage["produced"] if stage["made"] else None,
        "actual": flt(stage["produced"]) / flt(basis_grams) * 100 if made else None,
    }


def _initials(name):
    return "".join(w[0] for w in (name or "").split()).upper()


def _fmt_duration(mins):
    h, m = divmod(int(round(flt(mins))), 60)
    return f"{h}h {m:02d}m" if h else f"{m} min"
