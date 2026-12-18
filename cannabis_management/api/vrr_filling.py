"""Finish Good Packaging (/app/finish-good-packaging), Filling & Packaging tab: VRR / LLR vapes and rosin jars.

One filling run makes one SKU: oil (g) + hardware (+ packaging for Retail) -> units. It is posted in one step, after the
units are counted: BOM + Work Order + Job Card + one Manufacture entry straight from the source warehouses (no WIP
transfer). custom_fill_process and custom_fill_packaging on the Work Order mark it and feed the reports.

Oil used = the actual oil consumed, filler loss included, so stock stays right. Filling loss (oil left in the filler)
is only reported: oil used - units x fill size. All oil used goes into the unit cost.
"""
import json
import re
from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime, getdate, now_datetime

from cannabis_management.api.vrr_manufacturing import (
	COMPANY, RUN_ROLES, TARGET_WAREHOUSE, TIERS, VIEW_ROLES, _check, _install_one_routing, _packages, _parse_row, _pct,
	_people, _post_at, _set_source_tags, _stamp, _stock, _submit_bom, _submit_work_order,
)

VRR_OILS = ("VRR", "VRR Tier 1", "VRR Tier 2", "VRR Tier 3")
LLR_OILS = ("Liquid Live Resin", "LLR Tier 1", "LLR Tier 2", "LLR Tier 3")
ONE_GRAM = ("1G Vapes (Packaged)", "1g O2 Vapes", "510 Threads")
HALF_GRAM = ("0.5G Vapes (Packaged)", "0.5g O2 Vape")
JAR_GROUP = re.compile(r"^(\d+(?:\.\d+)?)\s*g\s+Jarred\s+Rosin$", re.I)  # a new jar size only needs its item group
# Item groups hardware / packaging may come from: Manufacturing Settings > Filling Hardware Groups (one per line),
# so a separate packaging group can be added later without a code change.
SETTINGS, HARDWARE_FIELD, DEFAULT_HARDWARE = "Manufacturing Settings", "custom_fill_hardware_groups", "Hardware Inventory"
LABELS = ("White Label", "Retail")

VAPE = {"kind": "Vapes", "operation": "Vape Filling", "workstation": "Vape Pen Filler"}
JAR = {"kind": "Jars", "operation": "Jar Filling", "workstation": "Packaging Bench"}
PROCESSES = {
	"VRR to 1g Vapes": frappe._dict(oil="VRR", oils=VRR_OILS, outputs=ONE_GRAM, size=1.0, **VAPE),
	"VRR to 0.5g Vapes": frappe._dict(oil="VRR", oils=VRR_OILS, outputs=HALF_GRAM, size=0.5, **VAPE),
	"LLR to 1g Vapes": frappe._dict(oil="LLR", oils=LLR_OILS, outputs=ONE_GRAM, size=1.0, **VAPE),
	"LLR to 0.5g Vapes": frappe._dict(oil="LLR", oils=LLR_OILS, outputs=HALF_GRAM, size=0.5, **VAPE),
	"Rosin to Jars": frappe._dict(oil="Rosin", oils=TIERS, outputs=None, size=None, **JAR),
}


def _hardware_groups():
	raw = frappe.db.get_single_value(SETTINGS, HARDWARE_FIELD) if frappe.get_meta(SETTINGS).has_field(HARDWARE_FIELD) else ""
	groups = [g.strip() for g in re.split(r"[\n,]+", raw or "") if g.strip()]
	return tuple(dict.fromkeys(groups)) or (DEFAULT_HARDWARE,)


def _jar_groups():
	return [g for g in frappe.get_all("Item Group", pluck="name", order_by="name") if JAR_GROUP.match(g)]


def _size(process, item_group):
	if process.size:
		return process.size
	m = JAR_GROUP.match(item_group or "")
	return flt(m.group(1)) if m else 0.0


def _strain(name):
	"""'GAS BERRY PUNCH - O2 Vapes', 'Cranberry Z_0.5g O2 Vape', 'Super Boof - VRR T1' -> 'gasberrypunch', ..."""
	name = re.sub(
		r"[\s_\-]+(\d*\.?\d+\s*g\b|0?\.5\s+o2|o2\b|02\s+vape|vapes?\b|vrr\b|llr\b|liquid live resin|t\d\b|tier\s*\d).*$",
		"", (name or "").strip(), flags=re.I)
	return re.sub(r"[^a-z0-9]", "", name.lower().replace("&", "and"))


# ------------------------------------------------------------------ dialog


@frappe.whitelist()
def get_filling_setup():
	_check(VIEW_ROLES)
	oils = _stock({*VRR_OILS, *LLR_OILS, *TIERS}, "Gram")
	for r in oils:
		r.strain = _strain(r.item_name)
	hardware = [r for r in _stock(_hardware_groups()) if r.stock_uom != "Gram"]
	jars = _jar_groups()
	# LBS is a weight, not a count; a few vape SKUs are kept in Gram but counted as units
	skus = frappe.get_all(
		"Item", filters={"item_group": ["in", [*ONE_GRAM, *HALF_GRAM, *jars]], "disabled": 0, "is_stock_item": 1,
			"stock_uom": ["!=", "LBS"]},
		fields=["name", "item_name", "item_group", "stock_uom"], order_by="item_name",
	)
	for s in skus:
		s.strain = _strain(s.item_name)
	return {
		"processes": [{
			"name": name, "kind": p.kind, "oil": p.oil, "oils": p.oils, "outputs": p.outputs or jars, "size": p.size,
		} for name, p in PROCESSES.items()],
		"jar_sizes": {g: _size(PROCESSES["Rosin to Jars"], g) for g in jars},
		"oils": oils, "hardware": hardware, "hardware_groups": _hardware_groups(), "skus": skus,
		"packages": _packages({*VRR_OILS, *LLR_OILS, *TIERS}), "labels": LABELS, **_people(), "now": _stamp(now_datetime()),
	}


# ------------------------------------------------------------------ post


@frappe.whitelist()
def post_filling(process, packaging, sku, units, oils, hardware, packing=None, start=None, end=None, operator=None, tag=None):
	"""oils / hardware / packing: [{item_code, warehouse, qty (total for the run), package}]. All or nothing."""
	_check(RUN_ROLES)
	p = PROCESSES.get(process)
	if not p:
		frappe.throw(_("Select a process."))
	if packaging not in LABELS:
		frappe.throw(_("Select White Label or Retail."))
	oils, hardware, packing = (
		[r for r in (json.loads(x) if isinstance(x, str) else x or []) if r.get("item_code")] for x in (oils, hardware, packing)
	)
	item = sku and frappe.db.get_value(
		"Item", sku, ["name", "item_name", "item_group", "stock_uom", "disabled", "is_stock_item"], as_dict=True)
	if not item or item.disabled or not item.is_stock_item or item.stock_uom == "LBS" or item.item_group not in (p.outputs or _jar_groups()):
		frappe.throw(_("Select the finished product."))
	units = flt(units, 3)
	if units <= 0 or units != cint(units):
		frappe.throw(_("Enter the units made."))
	if operator and not frappe.db.exists("Employee", operator):
		frappe.throw(_("Select an operator."))
	if not start:
		frappe.throw(_("Enter the start time."))
	start = get_datetime(start).replace(microsecond=0)
	end = (get_datetime(end) if end else now_datetime()).replace(microsecond=0)
	if end > now_datetime():
		frappe.throw(_("End time cannot be in the future."))
	if end <= start:
		frappe.throw(_("End time must be after the start time."))
	if not oils:
		frappe.throw(_("Add at least one {0} input.").format(p.oil))
	if not hardware:
		frappe.throw(_("Add the jar.") if p.kind == "Jars" else _("Add the hardware."))
	if packing and packaging != "Retail":
		frappe.throw(_("Packaging items are for Retail only."))

	wanted, used = defaultdict(float), set()
	inputs = [
		_parse_row(r, p.oils, _("Only {0} can be used.").format(", ".join(p.oils)), _("Enter the grams used."), None, wanted, used)
		for r in oils
	]
	if any(i.uom != "Gram" for i in inputs):
		frappe.throw(_("The oil item must be in Gram."))
	groups = _hardware_groups()
	wrong = _("Only {0} items can be used as hardware or packaging.").format(" / ".join(groups))
	for rows in (hardware, packing):
		for r in rows:
			i = _parse_row(r, groups, wrong, _("Enter the quantity used."), None, wanted, used)
			if i.uom == "Gram":
				frappe.throw(wrong)
			inputs.append(i)

	bom = _submit_bom(item, units, inputs, p.operation, p.workstation)
	wo = _submit_work_order(bom, inputs, {
		"skip_transfer": 1, "planned_start_date": start, "custom_fill_process": process, "custom_fill_packaging": packaging,
	})
	_job_card(wo, p.operation, start, end, operator or None, units)
	entry = _manufacture(wo.name, inputs, units, end, (tag or "").strip() or None)
	frappe.clear_messages()
	return {"work_order": wo.name, "stock_entry": entry}


def _job_card(wo, operation, start, end, operator, units):
	jc = frappe.get_doc("Job Card", {"work_order": wo.name, "operation": operation, "docstatus": 0})
	jc.set("time_logs", [])
	jc.append("time_logs", {"from_time": start, "to_time": end, "employee": operator, "completed_qty": units})
	jc.flags.ignore_permissions = True
	jc.save()
	jc.submit()


def _manufacture(work_order, inputs, units, end, tag):
	from erpnext.manufacturing.doctype.work_order.work_order import make_stock_entry

	se = frappe.get_doc(make_stock_entry(work_order, "Manufacture", units))
	rows = [d.as_dict(no_default_fields=True, no_child_table_fields=True) for d in se.items]
	template = {d.item_code: d for d in rows if not d.is_finished_item}
	finished = next(d for d in rows if d.is_finished_item)
	se.set("items", [])
	for i in inputs:
		se.append("items", {
			**template[i.item_code], "s_warehouse": i.warehouse, "t_warehouse": None, "qty": i.qty, "transfer_qty": i.qty,
			"conversion_factor": 1, "custom_source_package": i.package,
		})
	se.append("items", {**finished, "t_warehouse": TARGET_WAREHOUSE, "custom_target_package": tag})
	_post_at(se, end)
	se.insert()
	se.submit()
	if tag:
		_set_source_tags(tag, [se.name])
	return se.name


# ------------------------------------------------------------------ list and monthly report


def _runs(f):
	f = frappe._dict(json.loads(f) if isinstance(f, str) else f or {})
	where, values = [], {}
	for key, sql in (("from_date", "se.posting_date >= %(from_date)s"), ("to_date", "se.posting_date <= %(to_date)s")):
		if f.get(key):
			where.append(sql)
			values[key] = getdate(f[key])
	for key, column in (("process", "wo.custom_fill_process"), ("packaging", "wo.custom_fill_packaging")):
		if f.get(key):
			where.append(f"{column} = %({key})s")
			values[key] = f[key]
	rows = frappe.db.sql(
		f"""
		select wo.name as work_order, wo.custom_fill_process as process, wo.custom_fill_packaging as packaging,
			se.name as stock_entry, se.posting_date, timestamp(se.posting_date, se.posting_time) as at,
			d.item_code, i.item_name, i.item_group, i.stock_uom, d.transfer_qty, d.is_finished_item, d.amount,
			d.custom_source_package as package, d.custom_target_package as tag
		from `tabWork Order` wo
		join `tabStock Entry` se on se.work_order = wo.name and se.purpose = 'Manufacture' and se.docstatus = 1
		join `tabStock Entry Detail` d on d.parent = se.name
		left join tabItem i on i.name = d.item_code
		where wo.docstatus = 1 and wo.custom_fill_process is not null and wo.custom_fill_process != ''
			{"and " + " and ".join(where) if where else ""}
		order by se.posting_date desc, se.posting_time desc, se.name desc, d.idx
		""",
		values, as_dict=True,
	)
	if not rows:
		return []
	people = dict(frappe.db.sql(
		"""select jc.work_order, max(e.employee_name) from `tabJob Card` jc
		join `tabJob Card Time Log` t on t.parent = jc.name join tabEmployee e on e.name = t.employee
		where jc.docstatus = 1 and jc.work_order in %s group by jc.work_order""",
		(tuple({r.work_order for r in rows}),)))

	runs = {}
	for r in rows:
		p = PROCESSES.get(r.process) or frappe._dict(oil="", kind="")
		run = runs.setdefault(r.stock_entry, frappe._dict(
			work_order=r.work_order, stock_entry=r.stock_entry, process=r.process, packaging=r.packaging, oil_type=p.oil,
			kind=p.kind, date=str(r.posting_date), at=_stamp(r.at), operator_name=people.get(r.work_order), units=0.0,
			oil=0.0, oils=[], parts=[], size=0.0, value=0.0,
		))
		line = {"item_code": r.item_code, "item_name": r.item_name, "qty": flt(r.transfer_qty, 3), "package": r.package}
		if r.is_finished_item:
			run.update(sku=r.item_code, sku_name=r.item_name, tag=r.tag, size=_size(p, r.item_group), value=flt(r.amount, 2))
			run.units = flt(run.units + r.transfer_qty, 3)
		elif r.stock_uom == "Gram":  # oil is always in Gram, hardware and packaging never
			run.oils.append(line)
			run.oil = flt(run.oil + r.transfer_qty, 3)
		else:
			run.parts.append(line)
	for run in runs.values():
		run.loss = flt(run.oil - run.units * run.size, 3)
	return list(runs.values())


def _sum(rows):
	units, oil, loss = (flt(sum(r[k] for r in rows), 3) for k in ("units", "oil", "loss"))
	return {"units": units, "oil": oil, "loss": loss, "oil_per_unit": flt(oil / units, 4) if units else 0.0, "loss_pct": _pct(loss, oil)}


@frappe.whitelist()
def get_filling(filters=None):
	"""Filling & Packaging tab: the runs posted in the date range, newest first, with totals."""
	_check(VIEW_ROLES)
	runs = _runs(filters)
	return {
		"runs": runs, "can_run": bool(RUN_ROLES & set(frappe.get_roles())), "processes": list(PROCESSES), "labels": LABELS,
		"total": {"runs": len(runs), **_sum(runs), "vapes": sum(r.units for r in runs if r.kind == "Vapes"),
			"jars": sum(r.units for r in runs if r.kind == "Jars"),
			"white_label": sum(r.units for r in runs if r.packaging == "White Label")},
	}


@frappe.whitelist()
def get_monthly(filters=None):
	"""Units made per month by SKU type (size and kind, oil, white label / retail), newest month first."""
	_check(VIEW_ROLES)
	runs, months = _runs(filters), {}
	for r in runs:
		months.setdefault(r.date[:7], {}).setdefault((r.kind, -r.size, r.oil_type, r.packaging), []).append(r)
	out = []
	for month in sorted(months, reverse=True):
		groups = months[month]
		out.append({
			"month": month,
			"rows": [{
				"sku_type": f"{-size:g}g {kind}", "oil_type": oil, "packaging": packaging, "runs": len(rows), **_sum(rows),
			} for (kind, size, oil, packaging), rows in sorted(groups.items(), key=lambda g: [str(g[0][0]), g[0][1], str(g[0][2]), str(g[0][3])])],
			**_sum([r for rows in groups.values() for r in rows]), "runs": sum(len(rows) for rows in groups.values()),
		})
	return {"months": out, "total": {"runs": len(runs), **_sum(runs)}}


@frappe.whitelist()
def export_monthly(filters=None):
	_check(VIEW_ROLES)
	from frappe.desk.utils import provide_binary_file
	from frappe.utils.xlsxutils import make_xlsx

	data = get_monthly(filters)
	table = [[_(c) for c in (
		"Month", "SKU Type", "Oil", "White Label / Retail", "Runs", "Units Made", "Oil Used (g)", "Oil per Unit (g)",
		"Filling Loss (g)",
	)]]

	def numbers(t):
		return [t["runs"], t["units"], t["oil"], t["oil_per_unit"], t["loss"]]

	for m in data["months"]:
		for r in m["rows"]:
			table.append([m["month"], r["sku_type"], r["oil_type"], r["packaging"], *numbers(r)])
		table.append([_("{0} total").format(m["month"]), "", "", "", *numbers(m)])
	table.append([_("Grand total"), "", "", "", *numbers(data["total"])])
	provide_binary_file("Monthly Production", "xlsx", make_xlsx(table, "Monthly Production").getvalue())


# ------------------------------------------------------------------ install


def install():
	"""Called by vrr_manufacturing.install(). Idempotent."""
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	common = {"fieldtype": "Data", "read_only": 1, "no_copy": 1}
	fields = [
		{"fieldname": "custom_fill_process", "label": "Filling Process", "insert_after": "custom_oven_notes",
			"depends_on": "eval:doc.custom_fill_process", "search_index": 1, **common},
		{"fieldname": "custom_fill_packaging", "label": "White Label / Retail", "insert_after": "custom_fill_process",
			"depends_on": "eval:doc.custom_fill_packaging", **common},
	]
	missing = [f for f in fields if not frappe.db.exists("Custom Field", {"dt": "Work Order", "fieldname": f["fieldname"]})]
	if missing:
		create_custom_fields({"Work Order": missing}, ignore_validate=True)
	for p in (VAPE, JAR):
		if not frappe.db.exists("Workstation", p["workstation"]):
			continue
		if not frappe.db.exists("Operation", p["operation"]):
			frappe.get_doc({"doctype": "Operation", "name": p["operation"], "workstation": p["workstation"]}).insert(ignore_permissions=True)
		_install_one_routing(p["operation"], p["operation"], p["workstation"])
	if not frappe.db.exists("Custom Field", {"dt": SETTINGS, "fieldname": HARDWARE_FIELD}):
		create_custom_fields({SETTINGS: [
			{"fieldname": "custom_filling_section", "label": "VRR Filling & Packaging", "fieldtype": "Section Break",
				"insert_after": "custom_batch_report_recipients" if frappe.get_meta(SETTINGS).has_field("custom_batch_report_recipients")
				else "add_corrective_operation_cost_in_finished_good_valuation"},
			{"fieldname": HARDWARE_FIELD, "label": "Filling Hardware Groups", "fieldtype": "Small Text",
				"insert_after": "custom_filling_section",
				"description": "Item groups the Filling & Packaging tab takes hardware and packaging from, one per line."},
		]}, ignore_validate=True)
	if not (frappe.db.get_single_value(SETTINGS, HARDWARE_FIELD) or "").strip():
		frappe.db.set_single_value(SETTINGS, HARDWARE_FIELD, DEFAULT_HARDWARE)
