"""Finish Good Packaging (/app/finish-good-packaging), Decarb tab: rosin -> Vape Ready Rosin or Food Grade oven runs.
Filling & Packaging (vapes and jars) is in vrr_filling.py.

One oven run holds one or more batches; one batch = one or more Tier 1/2/3 rosin inputs -> one VRR or Food Grade item.
Each batch is a standard BOM + Work Order + Job Card (operation Decarb) with two Stock Entries:
- Start Run: Material Transfer for Manufacture, rosin -> WIP (METRC source packages are consumed here).
- Complete Run: Manufacture. All rosin is consumed, the output row is the weighed output and the difference is the
  standard Process Loss, so the full rosin cost carries into the output.
Work Orders of one run share custom_oven_run_id. Start and Complete are all-or-nothing: they run in the request's one
transaction, so an error on any batch leaves nothing behind.
"""
import difflib
import json
import re
from collections import defaultdict

import frappe
from frappe import _
from frappe.model.naming import make_autoname
from frappe.utils import add_days, cint, flt, get_datetime, getdate, now_datetime, today

COMPANY = "Master Touch Manufacturing"
OPERATION = "Decarb"
DEFAULT_OVEN = "Vacuum Oven - Ai"
# output type -> item group (and routing, item code prefix)
OUTPUTS = {
	"VRR": frappe._dict(group="VRR", routing="Rosin to VRR", prefix="VRR"),
	"Food Grade": frappe._dict(group="Food Grade", routing="Rosin to Food Grade", prefix="FG"),
}
TIERS = ("Tier 1", "Tier 2", "Tier 3")
TARGET_WAREHOUSE = "Main Storage - MTM"
WIP_ACCOUNT_PARENT = "Work In Progress - MTM"
BOARD_DAYS = 30
MTFM = "Material Transfer for Manufacture"

VIEW_ROLES = {"Manufacturing User", "Manufacturing Manager", "Stock Manager", "System Manager"}
RUN_ROLES = {"Manufacturing User", "Manufacturing Manager", "System Manager"}


def _check(roles):
	if not roles & set(frappe.get_roles()):
		frappe.throw(_("You are not allowed to do this."), frappe.PermissionError)


def _wip_warehouse():
	return frappe.db.get_single_value("Manufacturing Settings", "default_wip_warehouse") or "Work In Progress - MTM"


def _stamp(value):
	return str(value)[:19] if value else None


# ------------------------------------------------------------------ lookups for the dialogs


@frappe.whitelist()
def get_setup():
	"""Everything the New Oven Run dialog picks from. Served here so users need no read access to each DocType."""
	_check(VIEW_ROLES)
	stock = _stock(TIERS)
	return {
		"stock": stock,
		"packages": _packages(TIERS),
		"output_items": {t: _output_items(t) for t in OUTPUTS},
		"suggestions": {t: _suggestions({r.item_code: r.item_name for r in stock}, t) for t in OUTPUTS},
		"ovens": _ovens(),
		"default_oven": DEFAULT_OVEN,
		**_people(),
		"now": _stamp(now_datetime()),
	}


def _stock(groups, uom=None):
	"""Free stock per (item, warehouse) of these item groups, largest first per item."""
	stock = frappe.db.sql(
		f"""
		select b.item_code, i.item_name, i.item_group, i.stock_uom, b.warehouse, b.actual_qty
		from tabBin b join tabItem i on i.name = b.item_code join tabWarehouse w on w.name = b.warehouse
		where i.item_group in %(groups)s and i.disabled = 0 and w.company = %(company)s and w.is_group = 0
			and w.name != %(wip)s and b.actual_qty > 0 {"and i.stock_uom = %(uom)s" if uom else ""}
		order by i.item_name, b.actual_qty desc
		""",
		{"groups": tuple(groups), "company": COMPANY, "wip": _wip_warehouse(), "uom": uom},
		as_dict=True,
	)
	reserved = _reserved({(r.item_code, r.warehouse) for r in stock}) if stock else {}
	for r in stock:
		r.available = flt(r.actual_qty - reserved.get((r.item_code, r.warehouse), 0), 3)
	return [r for r in stock if r.available > 0]


def _packages(groups):
	return frappe.db.sql(
		"""
		select p.name, p.item_code, p.quantity, p.warehouse
		from `tabMetrc Package` p join tabItem i on i.name = p.item_code
		where p.status = 'Active' and p.quantity > 0 and i.item_group in %s
		order by p.name
		""",
		(tuple(groups),),
		as_dict=True,
	)


def _people():
	return {
		"employees": frappe.get_all(
			"Employee", filters={"status": "Active"}, fields=["name", "employee_name"], order_by="employee_name"
		),
		"operator": frappe.db.get_value("Employee", {"user_id": frappe.session.user, "status": "Active"}, "name"),
	}


def _ovens():
	ovens = frappe.get_all("Workstation", filters={"name": ["like", "%oven%"]}, pluck="name", order_by="name")
	return ovens if DEFAULT_OVEN in ovens else [DEFAULT_OVEN, *ovens]


def _output_items(output_type):
	return frappe.get_all(
		"Item",
		filters={"item_group": OUTPUTS[output_type].group, "disabled": 0, "is_stock_item": 1},
		fields=["name", "item_name"],
		order_by="item_name",
	)


def _reserved(pairs):
	"""Qty held by open Stock Reservation Entries, per (item, warehouse)."""
	from erpnext.stock.doctype.stock_reservation_entry.stock_reservation_entry import (
		get_sre_reserved_qty_for_items_and_warehouses,
	)

	return get_sre_reserved_qty_for_items_and_warehouses(list({p[0] for p in pairs}))


def _strain(item_name):
	"""'GRAPE LYFE - T2' / 'Mclaren -VRR' / 'Mclaren - FOOD GRADE' -> 'grapelyfe' / 'mclaren' / 'mclaren'."""
	name = re.sub(r"\s*-?\s*\b(vrr(\s*t\d)?|food\s*grade|t\d|tier\s*\d)\s*$", "", (item_name or "").strip(), flags=re.I)
	return re.sub(r"[^a-z0-9]", "", name.lower().replace("&", "and"))


def _suggestions(rosins, output_type):
	"""{rosin item: output item}: same strain name first, then the one last made from that rosin, then a close spelling."""
	by_strain = defaultdict(list)
	for v in _output_items(output_type):
		key = _strain(v.item_name)
		if key:
			by_strain[key].append(v)
	for same in by_strain.values():  # duplicates of a strain: the one named "... - VRR" / "... - Food Grade" first
		same.sort(key=lambda v: output_type.lower() not in v.item_name.lower())
	live = {v.name for same in by_strain.values() for v in same}
	last = {}
	if rosins:
		for r in frappe.db.sql(
			"""
			select ci.raw_material_1 as rosin, ci.finished_good_1 as vrr
			from `tabConversion Entry Item` ci join `tabConversion Entry` c on c.name = ci.parent
			where c.docstatus = 1 and ci.conversion_type = '1 to 1' and ci.raw_material_1 in %s
			order by c.creation
			""",
			(tuple(rosins),),
			as_dict=True,
		):
			if r.vrr in live:
				last[r.rosin] = r.vrr
	out = {}
	for code, item_name in rosins.items():
		key = _strain(item_name)
		same = [v.name for v in by_strain.get(key, [])]
		hit = last.get(code) if not same or last.get(code) in same else same[0]
		if not hit and key:
			close = difflib.get_close_matches(key, by_strain, n=1, cutoff=0.88)
			hit = by_strain[close[0]][0].name if close else None
		if hit:
			out[code] = hit
	return out


@frappe.whitelist()
def search_tags(txt=None):
	_check(VIEW_ROLES)
	return frappe.get_all(
		"Metrc Tag",
		filters={"status": "Available", "name": ["like", f"%{(txt or '').strip()}%"]},
		pluck="name",
		order_by="name",
		limit=15,
	)


@frappe.whitelist()
def create_vrr_item(strain, output_type="VRR"):
	"""New VRR or Food Grade item: UOM Gram, Moving Average, next VRR-##### / FG-##### code; accounts and warehouses per
	company come from the newest item of the group."""
	_check(RUN_ROLES)
	if output_type not in OUTPUTS:
		frappe.throw(_("Select an output type."))
	group, prefix = OUTPUTS[output_type].group, OUTPUTS[output_type].prefix
	strain = re.sub(r"\s*-?\s*\b(vrr|food\s*grade)\s*$", "", (strain or "").strip(), flags=re.I).strip()
	if not _strain(strain):
		frappe.throw(_("Enter a strain name."))
	same = next((v for v in _output_items(output_type) if _strain(v.item_name) == _strain(strain)), None)
	if same:
		frappe.throw(_("{0} already exists ({1}).").format(same.item_name, same.name))

	last = frappe.db.sql(
		"select max(cast(substring(name, %s) as unsigned)) from tabItem where name regexp %s",
		(len(prefix) + 2, f"^{prefix}-[0-9]+$"),
	)
	number = cint(last[0][0]) + 1
	while frappe.db.exists("Item", f"{prefix}-{number:05d}"):
		number += 1

	item = frappe.new_doc("Item")
	item.update({
		"item_code": f"{prefix}-{number:05d}",
		"item_name": f"{strain} - {output_type}",
		"description": f"{strain} - {output_type}",
		"item_group": group,
		"stock_uom": "Gram",
		"valuation_method": "Moving Average",
		"is_stock_item": 1,
		"include_item_in_manufacturing": 1,
	})
	template = frappe.db.sql(
		"""select i.name from tabItem i join `tabItem Default` d on d.parent = i.name and d.company = %s
		where i.item_group = %s and i.stock_uom = 'Gram' and i.disabled = 0 order by i.creation desc limit 1""",
		(COMPANY, group),
	)
	if template:
		source = frappe.get_doc("Item", template[0][0])
		item.custom_show_in_dashboard = source.get("custom_show_in_dashboard")
		for d in source.item_defaults:
			row = d.as_dict(no_default_fields=True, no_child_table_fields=True)
			warehouse = TARGET_WAREHOUSE if d.company == COMPANY else d.default_warehouse
			# "" and not None: an empty warehouse would be filled with the site's default one, of another company
			item.append("item_defaults", {**row, "default_warehouse": warehouse or ""})
	item.flags.ignore_permissions = True
	item.insert()
	return {"name": item.name, "item_name": item.item_name}


# ------------------------------------------------------------------ start run


def _parse_batches(batches):
	batches = json.loads(batches) if isinstance(batches, str) else batches or []
	if not batches:
		frappe.throw(_("Add at least one rosin input."))

	out, wanted, used = [], defaultdict(float), set()
	for n, b in enumerate(batches, 1):
		title = _("Batch {0}").format(n)
		rows = [r for r in b.get("inputs") or [] if r.get("item_code")]
		if not rows:
			frappe.throw(_("Add at least one rosin input."), title=title)
		inputs = [
			_parse_row(r, TIERS, _("Only Tier 1, Tier 2 or Tier 3 rosin can be used."), _("Enter Qty In."), title, wanted, used)
			for r in rows
		]
		kind = b.get("output_type") or "VRR"
		if kind not in OUTPUTS:
			frappe.throw(_("Select an output type."), title=title)

		vrr = b.get("vrr_item")
		vrr = vrr and frappe.db.get_value("Item", vrr, ["name", "item_group", "stock_uom", "disabled"], as_dict=True)
		if not vrr or vrr.item_group != OUTPUTS[kind].group or vrr.disabled:
			frappe.throw(_("Select a VRR item.") if kind == "VRR" else _("Select a Food Grade item."), title=title)
		out.append(frappe._dict(vrr=vrr, routing=OUTPUTS[kind].routing, inputs=inputs, qty=flt(sum(i.qty for i in inputs), 3)))
	return out


def _parse_row(r, groups, wrong_group, no_qty, title, wanted, used):
	"""One input row of a batch or a filling run. wanted: qty per (item, warehouse) so far, used: METRC packages so far,
	both over the whole request."""
	item = frappe.db.get_value(
		"Item", r["item_code"], ["name", "item_name", "item_group", "stock_uom", "disabled"], as_dict=True)
	if not item or item.item_group not in groups or item.disabled:
		frappe.throw(wrong_group, title=title)
	warehouse, qty, package = r.get("warehouse"), flt(r.get("qty"), 3), (r.get("package") or "").strip() or None
	if not warehouse or frappe.db.get_value("Warehouse", warehouse, "company") != COMPANY:
		frappe.throw(_("Select a source warehouse."), title=title)
	if qty <= 0:
		frappe.throw(no_qty, title=title)
	if package:
		if package in used:
			frappe.throw(_("METRC package {0} is used twice.").format(package), title=title)
		used.add(package)
		where = frappe.db.get_value("Metrc Package", package, "warehouse")
		if where and where != warehouse:
			frappe.throw(_("METRC package {0} is in {1}.").format(package, where), title=title)
	wanted[(item.name, warehouse)] += qty
	if wanted[(item.name, warehouse)] > _available(item.name, warehouse) + 0.0005:
		frappe.throw(_("Qty exceeds available stock in the selected warehouse."), title=title)
	return frappe._dict(item_code=item.name, item_group=item.item_group, uom=item.stock_uom, warehouse=warehouse, qty=qty, package=package)


def _available(item_code, warehouse):
	actual = flt(frappe.db.get_value("Bin", {"item_code": item_code, "warehouse": warehouse}, "actual_qty"))
	return actual - _reserved({(item_code, warehouse)}).get((item_code, warehouse), 0)


@frappe.whitelist()
def start_run(batches, oven=None, start=None, operator=None, notes=None):
	_check(RUN_ROLES)
	oven = oven or DEFAULT_OVEN
	if oven not in _ovens():
		frappe.throw(_("Select an oven."))
	if operator and not frappe.db.exists("Employee", operator):
		frappe.throw(_("Select an operator."))
	start = get_datetime(start) if start else now_datetime()
	start = start.replace(microsecond=0)
	if start > now_datetime():
		frappe.throw(_("Start time cannot be in the future."))

	batches = _parse_batches(batches)
	run = frappe._dict(
		id=make_autoname("OVEN-.YYYY.-.#####"), oven=oven, start=start, operator=operator or None,
		notes=(notes or "").strip() or None,
	)
	work_orders = []
	for batch in batches:
		wo = _make_work_order(run, batch, _make_bom(run, batch))
		_start_job_card(wo, run)
		_transfer(wo, run, batch)
		work_orders.append(wo.name)
	frappe.clear_messages()  # "Job Card created" alerts of each batch
	return {"oven_run_id": run.id, "work_orders": work_orders}


def _by_item(inputs):
	"""BOM and Work Order hold one row per item; the same rosin from two warehouses or packages stays split only on the
	transfer."""
	rows = {}
	for i in inputs:
		row = rows.setdefault(i.item_code, frappe._dict(item_code=i.item_code, uom=i.uom, warehouse=i.warehouse, qty=0.0))
		row.qty = flt(row.qty + i.qty, 3)
	return list(rows.values())


def _make_bom(run, batch):
	return _submit_bom(batch.vrr, batch.qty, batch.inputs, batch.routing, run.oven)


def _submit_bom(output, qty, inputs, routing, workstation):
	bom = frappe.new_doc("BOM")
	bom.update({
		"item": output.name, "quantity": qty, "uom": output.stock_uom, "company": COMPANY,
		"is_active": 1, "is_default": 0, "with_operations": 1, "routing": routing,
		"rm_cost_as_per": "Valuation Rate", "set_rate_of_sub_assembly_item_based_on_bom": 0,
	})
	for i in _by_item(inputs):
		bom.append("items", {
			"item_code": i.item_code, "qty": i.qty, "uom": i.uom, "stock_uom": i.uom, "conversion_factor": 1,
			"source_warehouse": i.warehouse, "do_not_explode": 1, "include_item_in_manufacturing": 1,
		})
	for op in frappe.get_all(
		"BOM Operation", filters={"parent": routing, "parenttype": "Routing"},
		fields=["operation", "time_in_mins", "sequence_id"], order_by="idx",
	):
		bom.append("operations", {
			"operation": op.operation, "workstation": workstation, "time_in_mins": op.time_in_mins or 60,
			"sequence_id": op.sequence_id, "fixed_time": 1,
		})
	bom.flags.ignore_permissions = True
	bom.insert()
	bom.submit()
	return bom


def _make_work_order(run, batch, bom):
	return _submit_work_order(bom, batch.inputs, {
		"skip_transfer": 0, "planned_start_date": run.start,
		"custom_oven_run_id": run.id, "custom_oven_operator": run.operator, "custom_oven_notes": run.notes,
	})


def _submit_work_order(bom, inputs, values):
	wo = frappe.new_doc("Work Order")
	wo.update({
		"production_item": bom.item, "bom_no": bom.name, "qty": bom.quantity, "company": COMPANY,
		"use_multi_level_bom": 0, "transfer_material_against": "Work Order",
		"source_warehouse": inputs[0].warehouse, "wip_warehouse": _wip_warehouse(), "fg_warehouse": TARGET_WAREHOUSE,
		**values,
	})
	wo.get_items_and_operations_from_bom()
	sources = {i.item_code: i.warehouse for i in reversed(inputs)}
	for d in wo.required_items:
		d.source_warehouse = sources[d.item_code]
	wo.flags.ignore_permissions = True
	wo.insert()
	wo.submit()
	return wo


def _start_job_card(wo, run):
	"""Submitting the Work Order made its Decarb Job Card; start its clock at the oven start."""
	jc = frappe.get_doc("Job Card", {"work_order": wo.name, "operation": OPERATION, "docstatus": 0})
	jc.append("time_logs", {"from_time": run.start, "employee": run.operator, "completed_qty": 0})
	jc.flags.ignore_permissions = True
	jc.save()


def _post_at(se, when):
	se.set_posting_time = 1
	se.posting_date = when.date()
	se.posting_time = when.strftime("%H:%M:%S")
	se.flags.ignore_permissions = True


def _transfer(wo, run, batch):
	from erpnext.manufacturing.doctype.work_order.work_order import make_stock_entry

	se = frappe.get_doc(make_stock_entry(wo.name, MTFM))
	template = {d.item_code: d.as_dict(no_default_fields=True, no_child_table_fields=True) for d in se.items}
	se.set("items", [])
	for i in batch.inputs:
		se.append("items", {
			**template[i.item_code], "s_warehouse": i.warehouse, "t_warehouse": wo.wip_warehouse,
			"qty": i.qty, "transfer_qty": i.qty, "conversion_factor": 1, "custom_source_package": i.package,
		})
	_post_at(se, run.start)
	se.insert()
	se.submit()
	return se


# ------------------------------------------------------------------ complete run


@frappe.whitelist()
def complete_run(oven_run_id, outputs, end=None):
	"""outputs: [{work_order, vrr_out, tag}], one per batch still in the oven."""
	_check(RUN_ROLES)
	outputs = {o["work_order"]: o for o in (json.loads(outputs) if isinstance(outputs, str) else outputs or [])}
	# row locks: a second click waits here, then finds nothing left to complete
	open_wos = frappe.db.sql(
		"""select name from `tabWork Order` where custom_oven_run_id = %s and docstatus = 1
		and status not in ('Completed', 'Stopped', 'Closed') order by creation, name for update""",
		oven_run_id,
		pluck=True,
	)
	if not oven_run_id or not open_wos:
		frappe.throw(_("This oven run is already completed."))
	end = (get_datetime(end) if end else now_datetime()).replace(microsecond=0)
	if end > now_datetime():
		frappe.throw(_("End time cannot be in the future."))

	entries = []
	for name in open_wos:
		wo = frappe.get_doc("Work Order", name)
		kind = _output_type(frappe.db.get_value("BOM", wo.bom_no, "routing"))
		o = outputs.get(name) or {}
		out, title = flt(o.get("vrr_out"), 3), wo.item_name or wo.production_item
		if out <= 0:
			frappe.throw(_("Enter {0} output.").format(_(kind)), title=title)
		if out > flt(wo.qty) + 0.0005:
			frappe.throw(_("{0} output cannot exceed rosin input.").format(_(kind)), title=title)
		started = _started_at(name)
		if not started:
			frappe.throw(_("{0} has no material transfer. Start it first.").format(name), title=title)
		if end <= started:
			frappe.throw(_("End time must be after the start time."), title=title)
		_finish_job_card(wo, started, end, out)
		entries.append(_manufacture(name, end, out, (o.get("tag") or "").strip() or None))
	frappe.clear_messages()
	return {"oven_run_id": oven_run_id, "stock_entries": entries}


def _output_type(routing):
	return next((t for t, o in OUTPUTS.items() if o.routing == routing), "VRR")


def _started_at(work_order):
	at = frappe.db.sql(
		"""select min(timestamp(posting_date, posting_time)) from `tabStock Entry`
		where work_order = %s and docstatus = 1 and purpose = %s""",
		(work_order, MTFM),
	)[0][0]
	return get_datetime(at).replace(microsecond=0) if at else None


def _finish_job_card(wo, started, end, out):
	"""The Job Card carries the loss to the Work Order operation, and ERPNext copies it from there onto the Manufacture
	entry, so it has to be submitted first."""
	from erpnext.manufacturing.doctype.work_order.work_order import create_job_card

	filters = {"work_order": wo.name, "operation": OPERATION}
	name = frappe.db.get_value("Job Card", {**filters, "docstatus": 0})
	if name:
		jc = frappe.get_doc("Job Card", name)
	else:
		# the Manufacture entry of a finished run was cancelled to correct it: replace its submitted Job Card
		for old in frappe.get_all("Job Card", filters={**filters, "docstatus": 1}, pluck="name"):
			old = frappe.get_doc("Job Card", old)
			old.flags.ignore_permissions = True
			old.cancel()
		wo.reload()
		row = wo.operations[0]
		row.job_card_qty = wo.qty
		jc = create_job_card(wo, row)
	jc.set("time_logs", [])
	jc.append("time_logs", {
		"from_time": started, "to_time": end, "employee": wo.get("custom_oven_operator"), "completed_qty": out,
	})
	jc.for_quantity = wo.qty
	jc.flags.ignore_permissions = True
	jc.save()
	jc.submit()


def _manufacture(work_order, end, out, tag):
	from erpnext.manufacturing.doctype.work_order.work_order import make_stock_entry

	qty = flt(frappe.db.get_value("Work Order", work_order, "qty"))
	se = frappe.get_doc(make_stock_entry(work_order, "Manufacture", qty))
	loss = flt(qty - out, 3)
	se.fg_completed_qty = qty
	se.process_loss_qty = loss
	se.process_loss_percentage = loss / qty * 100
	for d in se.items:
		if d.is_finished_item:
			d.qty = d.transfer_qty = out
			d.custom_target_package = tag
	_post_at(se, end)
	se.insert()
	se.submit()
	if tag:
		_set_source_tags(tag, frappe.get_all(
			"Stock Entry", filters={"work_order": work_order, "purpose": MTFM, "docstatus": 1}, pluck="name"))
	return se.name


def _set_source_tags(tag, entries):
	"""The new METRC package remembers the packages it was made from."""
	sources = ", ".join(frappe.get_all(
		"Stock Entry Detail", filters={"parent": ["in", entries], "custom_source_package": ["is", "set"]},
		pluck="custom_source_package", order_by="idx",
	))
	if sources and len(sources) <= 140:
		frappe.db.set_value("Metrc Package", tag, "source_tags", sources)


# ------------------------------------------------------------------ board and report


def _batches(where, values):
	"""One dict per oven run Work Order (docstatus 1, oven run set) matching the extra condition."""
	wos = frappe.db.sql(
		f"""
		select wo.name, wo.custom_oven_run_id as run, wo.custom_oven_operator as operator, wo.custom_oven_notes as notes,
			wo.production_item, i.item_name, wo.qty, wo.status, wo.creation, bom.routing,
			(select o.workstation from `tabWork Order Operation` o where o.parent = wo.name order by o.idx limit 1) as oven,
			m.name as manufacture_entry, m.process_loss_qty, timestamp(m.posting_date, m.posting_time) as end
		from `tabWork Order` wo
		left join tabItem i on i.name = wo.production_item
		left join tabBOM bom on bom.name = wo.bom_no
		left join `tabStock Entry` m on m.work_order = wo.name and m.purpose = 'Manufacture' and m.docstatus = 1
		where wo.docstatus = 1 and wo.custom_oven_run_id is not null and wo.custom_oven_run_id != '' and {where}
		order by wo.custom_oven_run_id desc, wo.creation, wo.name
		""",
		values,
		as_dict=True,
	)
	if not wos:
		return []
	names = tuple(w.name for w in wos)

	moved = defaultdict(list)
	for r in frappe.db.sql(
		"""
		select se.work_order, se.name, se.purpose, timestamp(se.posting_date, se.posting_time) as at, d.item_code,
			i.item_name, i.item_group, d.s_warehouse, d.transfer_qty, d.is_finished_item, d.custom_source_package as package,
			d.custom_target_package as tag
		from `tabStock Entry` se join `tabStock Entry Detail` d on d.parent = se.name left join tabItem i on i.name = d.item_code
		where se.docstatus = 1 and se.work_order in %s and se.purpose in %s
		order by se.posting_date, se.posting_time, d.idx
		""",
		(names, (MTFM, "Manufacture")),
		as_dict=True,
	):
		moved[(r.work_order, r.purpose)].append(r)
	job_cards = dict(frappe.get_all(
		"Job Card", filters={"work_order": ["in", names], "docstatus": ["<", 2]}, fields=["work_order", "name"],
		order_by="creation", as_list=True,
	))
	people = dict(frappe.get_all(
		"Employee", filters={"name": ["in", list({w.operator for w in wos if w.operator}) or [""]]},
		fields=["name", "employee_name"], as_list=True,
	))

	out = []
	for w in wos:
		transfer, made = moved[(w.name, MTFM)], moved[(w.name, "Manufacture")]
		done = bool(made)
		if not transfer and not done:
			continue
		rosin = sum(flt(r.transfer_qty) for r in made if not r.is_finished_item and r.s_warehouse) if done else flt(w.qty)
		vrr = sum(flt(r.transfer_qty) for r in made if r.is_finished_item)
		loss = flt(w.process_loss_qty)
		out.append(frappe._dict(
			run=w.run, work_order=w.name, oven=w.oven, operator=w.operator, operator_name=people.get(w.operator) or w.operator,
			notes=w.notes, output_type=_output_type(w.routing), vrr_item=w.production_item, vrr_name=w.item_name, done=done, stopped=w.status in ("Stopped", "Closed"),
			start=_stamp(transfer[0].at if transfer else w.creation), end=_stamp(w.end),
			inputs=[{
				"item_code": r.item_code, "item_name": r.item_name, "tier": r.item_group, "warehouse": r.s_warehouse,
				"qty": flt(r.transfer_qty, 3), "package": r.package,
			} for r in transfer],
			tiers=sorted({r.item_group for r in transfer if r.item_group}),
			tag=next((r.tag for r in made if r.tag), None), job_card=job_cards.get(w.name),
			transfer_entries=list(dict.fromkeys(r.name for r in transfer)), manufacture_entry=w.manufacture_entry,
			rosin_in=flt(rosin, 3), vrr_out=flt(vrr, 3) if done else None, loss=flt(loss, 3) if done else None,
			loss_pct=_pct(loss, rosin) if done else None, yield_pct=_pct(vrr, rosin) if done else None,
		))
	return out


def _pct(part, whole):
	return flt(flt(part) / whole * 100, 4) if whole else 0.0


def _totals(rows):
	rosin, vrr, loss = (flt(sum(flt(r[k]) for r in rows), 3) for k in ("rosin_in", "vrr_out", "loss"))
	return {"rosin_in": rosin, "vrr_out": vrr, "loss": loss, "loss_pct": _pct(loss, rosin), "yield_pct": _pct(vrr, rosin)}


def _by_run(rows):
	runs = {}
	for r in rows:
		runs.setdefault(r.run, []).append(r)
	return runs


@frappe.whitelist()
def get_board():
	_check(VIEW_ROLES)
	since = add_days(today(), -BOARD_DAYS)
	rows = _batches(
		"""wo.custom_oven_run_id in (
			select r.custom_oven_run_id from `tabWork Order` r
			left join `tabStock Entry` s on s.work_order = r.name and s.purpose = 'Manufacture' and s.docstatus = 1
			where r.docstatus = 1 and r.custom_oven_run_id != ''
				and (s.posting_date >= %(since)s or (s.name is null and r.status not in ('Completed', 'Stopped', 'Closed'))))""",
		{"since": since},
	)
	in_oven, completed = [], []
	for run_id, batches in _by_run(rows).items():
		first = batches[0]
		waiting = [b for b in batches if not b.done and not b.stopped]
		run = {
			"id": run_id, "oven": first.oven, "operator_name": first.operator_name, "notes": first.notes,
			"start": min(b.start for b in batches), "end": None if waiting else max(b.end or b.start for b in batches),
			"batches": batches, **_totals(batches),
		}
		(in_oven if waiting else completed).append(run)
	completed.sort(key=lambda r: r["end"], reverse=True)
	return {
		"in_oven": in_oven, "completed": completed, "days": BOARD_DAYS, "now": _stamp(now_datetime()),
		"can_run": bool(RUN_ROLES & set(frappe.get_roles())),
	}


def _report_rows(f):
	f = frappe._dict(json.loads(f) if isinstance(f, str) else f or {})
	where, values = ["m.name is not null"], {}
	if f.from_date:
		where.append("m.posting_date >= %(from_date)s")
		values["from_date"] = getdate(f.from_date)
	if f.to_date:
		where.append("m.posting_date <= %(to_date)s")
		values["to_date"] = getdate(f.to_date)
	if f.run:
		where.append("wo.custom_oven_run_id like %(run)s")
		values["run"] = f"%{f.run.strip()}%"
	for key, column in (("operator", "wo.custom_oven_operator"), ("vrr_item", "wo.production_item")):
		if f.get(key):
			where.append(f"{column} = %({key})s")
			values[key] = f[key]
	rows = _batches(" and ".join(where), values)
	return [r for r in rows if (not f.output_type or r.output_type == f.output_type) and (not f.oven or r.oven == f.oven) and (not f.tier or f.tier in r.tiers)]


@frappe.whitelist()
def get_report(filters=None):
	"""Decarb Loss tab and the KPI header: completed batches grouped by oven run, newest first."""
	_check(VIEW_ROLES)
	rows = _report_rows(filters)
	runs = [{
		"id": run_id, "date": max(r.end for r in batches)[:10], "batches": batches, **_totals(batches),
	} for run_id, batches in _by_run(rows).items()]
	runs.sort(key=lambda r: (r["date"], r["id"]), reverse=True)
	by_type = {t: flt(sum(r.vrr_out for r in rows if r.output_type == t), 3) for t in OUTPUTS}
	return {"runs": runs, "total": {"runs": len(runs), "batches": len(rows), "by_type": by_type, **_totals(rows)}}


@frappe.whitelist()
def get_filter_options():
	"""Values that occur on oven runs, for the Decarb Loss filters."""
	_check(VIEW_ROLES)
	base = "from `tabWork Order` wo {0} where wo.docstatus = 1 and wo.custom_oven_run_id != ''"
	return {
		"ovens": frappe.db.sql("select distinct o.workstation " + base.format(
			"join `tabWork Order Operation` o on o.parent = wo.name") + " order by 1", pluck=True),
		"operators": frappe.db.sql("select distinct e.name, e.employee_name " + base.format(
			"join tabEmployee e on e.name = wo.custom_oven_operator") + " order by 2", as_dict=True),
		"vrr_items": frappe.db.sql("select distinct i.name, i.item_name " + base.format(
			"join tabItem i on i.name = wo.production_item") + " order by 2", as_dict=True),
		"tiers": TIERS, "output_types": list(OUTPUTS),
	}


@frappe.whitelist()
def export_report(filters=None):
	_check(VIEW_ROLES)
	from frappe.desk.utils import provide_binary_file
	from frappe.utils.xlsxutils import make_xlsx

	data = get_report(filters)
	table = [[_(c) for c in (
		"Oven Run ID", "Date", "Oven", "Operator", "Work Order", "Output Type", "Output Item", "Output Item Name", "Input Items", "Tiers",
		"Rosin In (g)", "Output (g)", "Decarb Loss (g)", "Loss %", "Yield %",
	)]]

	def numbers(t):
		return [t["rosin_in"], t["vrr_out"], t["loss"], flt(t["loss_pct"], 2), flt(t["yield_pct"], 2)]

	for run in data["runs"]:
		for b in run["batches"]:
			table.append([
				b.run, b.end[:10], b.oven, b.operator_name, b.work_order, b.output_type, b.vrr_item, b.vrr_name,
				", ".join(i["item_name"] or i["item_code"] for i in b.inputs), ", ".join(b.tiers), *numbers(b),
			])
		table.append([_("{0} total").format(run["id"]), run["date"], *[""] * 8, *numbers(run)])
	table.append([_("Grand total"), *[""] * 9, *numbers(data["total"])])
	provide_binary_file("Decarb Loss", "xlsx", make_xlsx(table, "Decarb Loss").getvalue())


# ------------------------------------------------------------------ install


def install():
	"""Idempotent: creates only what is missing (the Operation, Routing and Oven Run ID field exist on Live)."""
	if not frappe.db.exists("Company", COMPANY):
		return
	_install_fields()
	_install_routing()
	_install_wip_accounts()
	from cannabis_management.api.vrr_filling import install as install_filling

	install_filling()


def _install_fields():
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	common = {"read_only": 1, "no_copy": 1}
	fields = [
		{"fieldname": "custom_oven_run_id", "label": "Oven Run ID", "fieldtype": "Data", "insert_after": "bom_no",
			"in_standard_filter": 1, "search_index": 1, "depends_on": "eval:doc.custom_oven_run_id",
			"description": "Groups VRR batches decarbed in the same oven run.", **common},
		{"fieldname": "custom_oven_operator", "label": "Oven Operator", "fieldtype": "Link", "options": "Employee",
			"insert_after": "custom_oven_run_id", "depends_on": "eval:doc.custom_oven_operator", "in_standard_filter": 1, **common},
		{"fieldname": "custom_oven_notes", "label": "Oven Notes", "fieldtype": "Small Text",
			"insert_after": "custom_oven_operator", "depends_on": "eval:doc.custom_oven_notes", **common},
	]
	missing = [f for f in fields if not frappe.db.exists("Custom Field", {"dt": "Work Order", "fieldname": f["fieldname"]})]
	if missing:
		create_custom_fields({"Work Order": missing}, ignore_validate=True)


def _install_routing():
	if not frappe.db.exists("Workstation", DEFAULT_OVEN):
		return
	if not frappe.db.exists("Operation", OPERATION):
		frappe.get_doc({"doctype": "Operation", "name": OPERATION, "workstation": DEFAULT_OVEN}).insert(ignore_permissions=True)
	for o in OUTPUTS.values():
		_install_one_routing(o.routing, OPERATION, DEFAULT_OVEN)


def _install_one_routing(name, operation, workstation):
	if not frappe.db.exists("Routing", name):
		frappe.get_doc({
			"doctype": "Routing", "routing_name": name,
			"operations": [{"operation": operation, "workstation": workstation, "time_in_mins": 60, "sequence_id": 1}],
		}).insert(ignore_permissions=True)


def _install_wip_accounts():
	"""Rosin tiers never went through WIP before, so the WIP warehouse has no account for them and the item group
	mapping guard would block every Start Run. Same pattern as the other groups: '<Group> - WIP - MTM'."""
	name = _wip_warehouse()
	if not frappe.db.exists("Warehouse", name) or not frappe.db.exists("Account", WIP_ACCOUNT_PARENT):
		return
	warehouse = frappe.get_doc("Warehouse", name)
	mapped = {r.item_group for r in warehouse.custom_item_group_account_mapping}
	missing = [t for t in TIERS if t not in mapped and frappe.db.exists("Item Group", t)]
	for tier in missing:
		account = frappe.db.get_value("Account", {"account_name": f"{tier} - WIP", "company": COMPANY})
		if not account:
			doc = frappe.get_doc({
				"doctype": "Account", "account_name": f"{tier} - WIP", "parent_account": WIP_ACCOUNT_PARENT,
				"company": COMPANY, "is_group": 0,
			})
			doc.insert(ignore_permissions=True)
			account = doc.name
		warehouse.append("custom_item_group_account_mapping", {"item_group": tier, "account": account})
	if missing:
		warehouse.save(ignore_permissions=True)
