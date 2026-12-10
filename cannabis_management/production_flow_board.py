"""Production Flow Board (/app/production-flow-board).

M.Huzaifa's "Production Flow Board - Developer Spec" (2026-12-08, second version) for Master Touch Manufacturing.
Read-only: every number comes from submitted documents, so cards move on their own when Leo posts entries.

Columns come from the Stage Map on Production Flow Board Settings (Sequence, Column, Warehouses, Item Groups, Card
type), so a new warehouse needs no code change. Each column is the stock of its item groups in its warehouses:
- Batch stock: one card per Project (the batch). Quantities are Stock Balance filtered by that project on this site
  (the FIFO dimension ledger in overrides/stock_balance_dimensions.py), so every column total equals Stock Balance for
  its warehouses and item groups; stock without a batch tag shows as one "No batch tag" card.
- Tier stock: one card per item group (tier rosin loses its project after the Conversion repack).
- Wash job / Press job: one card per open Work Order (Not Started / In Process) that consumes the column's item
  groups, read with its Job Cards. Clocks: waiting from Work Order created (press: or hash posted for that batch and
  strain, whichever is later) to Material Transfer for Manufacture; open from that transfer to Manufacture; worked =
  Job Card Time Logs (a running log counts now - from_time). A press Work Order whose hash is not in stock yet is
  not shown; it only adds to the "planned" count on the batch card. Work Orders finished within the late-job days
  stay at the foot of their column, so the time logged on them can still be read.

The drawer of a batch card also shows the batch totals (get_batch_detail): FF received / sent to wash / sent to lab,
hash and rosin received, lab return and yields. How a stock ledger row is counted there (compute()):
- Project: SLE.project, else the project of the Conversion Entry the Stock Entry was made from. Lab conversions
  (Nature's Lab) are posted as Conversion Entry repacks that carry no project on the Stock Entry; their CE does.
- Item bucket: the item group, expanded to sub-groups, from Production Flow Board Settings (FF / hash / rosin).
- A "production voucher" is a Manufacture or Repack Stock Entry. Within one:
    FF it consumes        -> FF Sent to Wash (outside lab warehouses) or a lab conversion (inside one)
    hash it makes from FF -> Hash Received (Lab Return for a lab batch)
    hash it consumes while making rosin -> Hash Sent to Press
    rosin it makes from hash or FF      -> Rosin Received (Lab Return for a lab batch)
  So rosin re-grades (Raw Rosin -> Tier 1/2/3 "Tiering" entries, VRR -> Food Grade) make rosin from rosin and are
  never counted a second time, and Material Transfer pairs (Freezer -> WIP) never count as consumption.
- FF Received: Purchase Receipt / Purchase Invoice rows (returns are negative) and Material Receipt rows.
- FF Sent to Lab: FF received into, or moved into, a lab warehouse. Any such row makes the batch a Lab batch.
- FF Balance: the batch's FF exactly as Stock Balance filtered by that project shows it (FIFO dimension ledger).
"""
import io
import json
import re
from collections import defaultdict
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import cint, date_diff, flt, get_datetime, getdate, now_datetime, nowdate

LB_TO_G = 453.592
STAGES = ["Received", "In Wash / At Lab", "Hash Ready", "Pressing", "Completed"]
PAGE_ROLES = {"Manufacturing User", "Manufacturing Manager", "Stock Manager", "System Manager"}
IDLE_DAYS = 14

DEFAULTS = frappe._dict(
	company="Master Touch Manufacturing",
	ff_item_groups=["Fresh Frozen Main", "Frozen"],
	hash_item_groups=["Bubble Hash"],
	rosin_item_groups=["Rosin", "Tier 1", "Tier 2", "Tier 3"],
	lab_warehouses=["Natures Lab - MTM", "Leef Tolling - MTM"],
	ff_tolerance=0.5,
	hash_tolerance=5.0,
	late_job_days=3,
	stock_age_days=7,
)

CARD_TYPES = ("Batch stock", "Wash job", "Press job", "Tier stock")
_FF = ["Fresh Frozen Main", "Frozen"]
_TIERS = ["Tier 1", "Tier 2", "Tier 3", "VRR Tier 1", "VRR Tier 2", "VRR Tier 3"]
# (sequence, column, warehouses, item groups, card type): the spec's Stage Map. Tier rosin sits in Finished Goods as
# well as Main Storage on Live, so both are listed; the lab column carries the Lab batches (Nature's Lab, Leef).
DEFAULT_STAGES = [
	(1, "Fresh Frozen Untouched", ["Freezer - MTM", "Freezer 2 - MTM", "Freezer 3 - MTM", "Freezer 4 - MTM"], _FF, "Batch stock"),
	(2, "Fresh Frozen Washing", ["Work In Progress - MTM"], _FF, "Wash job"),
	(3, "Bubble Hash Ready", ["Finished Goods - MTM"], ["Bubble Hash"], "Batch stock"),
	(4, "Bubble Hash WIP (Pressing)", ["Work In Progress - MTM"], ["Bubble Hash"], "Press job"),
	(5, "Rosin Ready", ["Finished Goods - MTM"], ["Rosin"], "Batch stock"),
	(6, "Tier", ["Main Storage - MTM", "Finished Goods - MTM"], _TIERS, "Tier stock"),
	(7, "Fresh Frozen at Lab", ["Natures Lab - MTM", "Leef Tolling - MTM"], _FF, "Batch stock"),
]

RECEIPT_VTYPES = ("Purchase Receipt", "Purchase Invoice")
PROD_PURPOSES = ("Manufacture", "Repack")
MOVE_PURPOSES = ("Material Transfer", "Material Transfer for Manufacture", "Send to Subcontractor")
MTFM = "Material Transfer for Manufacture"


# ------------------------------------------------------------------ access, settings, helpers


def _check_access(roles=PAGE_ROLES):
	if frappe.session.user == "Administrator":
		return
	if not roles & set(frappe.get_roles()):
		frappe.throw(_("You do not have access to the Production Flow Board."), frappe.PermissionError)




def _expand_groups(names):
	out = set()
	for name in names:
		lr = frappe.db.get_value("Item Group", name, ["lft", "rgt"])
		if not lr:
			continue
		out.update(frappe.get_all("Item Group", filters={"lft": [">=", lr[0]], "rgt": ["<=", lr[1]]}, pluck="name"))
	return out



def _lines(text):
	return [x.strip() for x in re.split(r"[\n,]+", text or "") if x.strip()]


def get_settings():
	doc = None
	if frappe.db.exists("DocType", "Production Flow Board Settings"):
		doc = frappe.get_cached_doc("Production Flow Board Settings")

	def rows(field, key):
		vals = [r.get(key) for r in (doc.get(field) or [])] if doc else []
		return [v for v in vals if v] or list(DEFAULTS[field])

	def num(field):
		v = doc.get(field) if doc else None
		return DEFAULTS[field] if v in (None, "") or (field.endswith("_days") and not cint(v)) else v

	ff_names = rows("ff_item_groups", "item_group")
	hash_names = rows("hash_item_groups", "item_group")
	rosin_names = rows("rosin_item_groups", "item_group")
	ff = _expand_groups(ff_names)
	hash_ = _expand_groups(hash_names) - ff
	rosin = _expand_groups(rosin_names) - ff - hash_
	st = frappe._dict(
		company=(doc.company if doc and doc.company else DEFAULTS.company),
		ff=ff,
		hash=hash_,
		rosin=rosin,
		ff_names=ff_names,
		hash_names=hash_names,
		rosin_names=rosin_names,
		lab=set(rows("lab_warehouses", "warehouse")),
		ff_tol=flt(num("ff_tolerance")),
		hash_tol=flt(num("hash_tolerance")),
		late_days=cint(num("late_job_days")),
		age_days=cint(num("stock_age_days")),
	)
	st.stages = _stages(st, doc)
	return st


def _stages(st, doc):
	src = []
	for r in (doc.get("stage_map") or []) if doc else []:
		if r.column_name and r.card_type in CARD_TYPES:
			src.append((cint(r.sequence), r.column_name, _lines(r.warehouses), _lines(r.item_groups), r.card_type))
	if not src:
		src = DEFAULT_STAGES
	out = []
	for i, (seq, name, whs, groups, ctype) in enumerate(sorted(src, key=lambda x: x[0])):
		group_set = _expand_groups(groups)
		lbs = bool(group_set) and group_set <= st.ff
		out.append(
			frappe._dict(
				key="s%d" % i,
				seq=seq,
				name=name,
				type=ctype,
				warehouses=whs,
				groups=groups,
				group_set=group_set,
				unit="lbs" if lbs else "g",
				tol=st.ff_tol if lbs else st.hash_tol,
				lab=bool(whs) and set(whs) <= st.lab,
			)
		)
	return out


def _to_lbs(qty, uom):
	u = (uom or "").strip().lower()
	if u in ("gram", "grams", "g", "gm", "gms"):
		return flt(qty) / LB_TO_G
	if u in ("kg", "kgs", "kilogram", "kilograms"):
		return flt(qty) * 1000 / LB_TO_G
	return flt(qty)


def _to_g(qty, uom):
	u = (uom or "").strip().lower()
	if u in ("lbs", "lb", "pound", "pounds"):
		return flt(qty) * LB_TO_G
	if u in ("kg", "kgs", "kilogram", "kilograms"):
		return flt(qty) * 1000
	return flt(qty)


def strain_label(name):
	n = name or ""
	n = re.sub(r"\s*[-–]\s*(fresh frozen|ff|bubble hash|hash|rosin)\s*$", "", n, flags=re.I)
	n = re.sub(r"_(l|\d+)\s*$", "", n, flags=re.I)
	return n.strip() or name


def _pct(num, den):
	return round(num / den * 100, 2) if den and num else 0


# ------------------------------------------------------------------ the one ledger query


def _fetch(st, projects=None, vouchers=None):
	"""Bucketed Stock Ledger rows of the company that belong to a project, grouped per voucher, item, warehouse and
	direction. One query for the whole board."""
	groups = list(st.ff | st.hash | st.rosin)
	if not groups:
		return []
	has_ce = frappe.db.has_column("Stock Entry", "custom_conversion_entry_reference") and frappe.db.table_exists(
		"Conversion Entry"
	)
	if has_ce:
		ce_join = (
			"left join `tabConversion Entry` ce on ce.name = se.custom_conversion_entry_reference and ce.docstatus = 1"
		)
		proj = "coalesce(nullif(sle.project, ''), nullif(ce.project, ''))"
	else:
		ce_join = ""
		proj = "nullif(sle.project, '')"
	cond = ""
	values = {"company": st.company, "groups": groups}
	if projects:
		cond += f" and {proj} in %(projects)s"
		values["projects"] = list(projects)
	if vouchers:
		cond += " and sle.voucher_no in %(vouchers)s"
		values["vouchers"] = list(vouchers)
	return frappe.db.sql(
		f"""
		select {proj} as project, sle.voucher_type, sle.voucher_no,
			max(se.purpose) as purpose, max(se.work_order) as work_order,
			sle.item_code, max(i.item_name) as item_name, max(i.item_group) as item_group,
			max(i.stock_uom) as stock_uom, sle.warehouse,
			min(sle.posting_date) as posting_date, sum(sle.actual_qty) as qty
		from `tabStock Ledger Entry` sle
		join `tabItem` i on i.name = sle.item_code
		left join `tabStock Entry` se on sle.voucher_type = 'Stock Entry' and se.name = sle.voucher_no
		{ce_join}
		where sle.is_cancelled = 0 and sle.company = %(company)s and i.item_group in %(groups)s
			and sle.actual_qty != 0 and {proj} is not null {cond}
		group by 1, sle.voucher_type, sle.voucher_no, sle.item_code, sle.warehouse, sle.actual_qty > 0
		""",
		values,
		as_dict=True,
	)


def _ff_ledger(st, projects=None):
	"""{(project, item, warehouse): lbs} of Fresh Frozen, the same numbers Stock Balance shows with a project filter.
	Walks the company's whole FF ledger (tagged and untagged rows) through the site's FIFO dimension ledger. Returns
	None when that ledger is not installed, so callers fall back to the plain tag sums."""
	try:
		from cannabis_management.overrides.stock_balance_dimensions import _Ledger
	except Exception:
		return None
	if not st.ff:
		return {}
	rows = frappe.db.sql(
		"""
		select sle.company, sle.item_code, sle.warehouse, sle.voucher_type, sle.voucher_no, sle.voucher_detail_no,
			sle.batch_no, sle.serial_no, sle.qty_after_transaction, sle.actual_qty, sle.stock_value_difference,
			sle.project, i.stock_uom
		from `tabStock Ledger Entry` sle
		join `tabItem` i on i.name = sle.item_code
		where sle.is_cancelled = 0 and sle.company = %(company)s and i.item_group in %(groups)s
		order by sle.posting_datetime, sle.creation
		""",
		{"company": st.company, "groups": list(st.ff)},
		as_dict=True,
	)
	ledger = _Ledger(["project"])
	out = defaultdict(float)
	wanted = set(projects) if projects else None
	for e in rows:
		for dims, qty, _value in ledger.post(e):
			p = dims[0]
			if p and (wanted is None or p in wanted):
				out[(p, e.item_code, e.warehouse)] += _to_lbs(qty, e.stock_uom)
	return out


# ------------------------------------------------------------------ classification


def _bucket(st, group):
	if group in st.ff:
		return "ff"
	if group in st.hash:
		return "hash"
	if group in st.rosin:
		return "rosin"
	return None


def _prepare(rows, st):
	"""Adds bucket, unit quantity and lab flag to every row and returns per-voucher totals (all projects)."""
	vouchers = defaultdict(lambda: defaultdict(float))
	for r in rows:
		r.bucket = _bucket(st, r.item_group)
		r.q = _to_lbs(r.qty, r.stock_uom) if r.bucket == "ff" else _to_g(r.qty, r.stock_uom)
		r.lab = r.warehouse in st.lab
		r.prod = r.voucher_type == "Stock Entry" and r.purpose in PROD_PURPOSES
		v = vouchers[r.voucher_no]
		if r.q < 0:
			v[r.bucket + "_used"] -= r.q
			if r.bucket == "ff" and r.lab:
				v["lab_ff_used"] -= r.q
		else:
			v[r.bucket + "_made"] += r.q
	for r in rows:
		v = vouchers[r.voucher_no]
		r.kind = _kind(r, v)
		r.share = 1.0
		if r.kind in ("wash", "lab_use"):
			# a Repack that turns FF into other FF (SHO -> BHO re-grade) sends nothing; count only the net FF used
			used, made = v["ff_used"], v["ff_made"]
			r.share = max(0.0, used - made) / used if used else 0.0
	return vouchers


def _kind(r, v):
	q = r.q
	if r.bucket == "ff":
		if r.voucher_type in RECEIPT_VTYPES or (r.purpose == "Material Receipt" and q > 0):
			return "receipt"
		if r.prod and q < 0:
			return "lab_use" if r.lab else "wash"
		if r.lab and q > 0 and r.purpose in MOVE_PURPOSES:
			return "lab_in"
		if q < 0 and not r.purpose in MOVE_PURPOSES:
			return "ff_other"
		return "ff_move"
	if not r.prod:
		return "move"
	if r.bucket == "hash":
		if q > 0 and v["ff_used"] > 0:
			return "hash_made"
		if q < 0 and v["rosin_made"] > 0:
			return "hash_pressed"
		return "move"
	if r.bucket == "rosin" and q > 0:
		if v["hash_used"] > 0:
			return "rosin_from_hash"
		if v["ff_used"] > 0:
			return "rosin_from_ff"
	return "move"


def _new_acc(name):
	return frappe._dict(
		project=name,
		ff_received=0.0,
		ff_wash=0.0,
		ff_lab=0.0,
		ff_balance=0.0,
		ff_at_lab=0.0,
		ff_lab_used=0.0,
		ff_other=0.0,
		hash_made=0.0,
		hash_pressed=0.0,
		rosin_from_hash=0.0,
		rosin_from_ff=0.0,
		first_receipt=None,
		first_move=None,
		last_move=None,
		is_lab=False,
		wh=defaultdict(float),
		lab_wh=defaultdict(float),
		receipt_whs=set(),
		docs=set(),
	)


def _accumulate(rows):
	accs = {}
	for r in rows:
		a = accs.get(r.project)
		if a is None:
			a = accs[r.project] = _new_acc(r.project)
		d = getdate(r.posting_date)
		a.last_move = max(a.last_move, d) if a.last_move else d
		a.docs.add(r.voucher_no)
		k, q = r.kind, r.q
		if r.bucket == "ff":
			a.first_move = min(a.first_move, d) if a.first_move else d
			if r.lab:
				a.ff_at_lab += q
				a.lab_wh[r.warehouse] += q
			else:
				a.ff_balance += q
				a.wh[r.warehouse] += q
			if k == "receipt":
				a.ff_received += q
				if q > 0:
					a.first_receipt = min(a.first_receipt, d) if a.first_receipt else d
					a.receipt_whs.add(r.warehouse)
					if r.lab:
						a.ff_lab += q
						a.is_lab = True
			elif k == "lab_in":
				a.ff_lab += q
				a.is_lab = True
			elif k == "wash":
				a.ff_wash -= q * r.share
			elif k == "lab_use":
				a.ff_lab_used -= q * r.share
			elif k == "ff_other":
				a.ff_other -= q
		elif k == "hash_made":
			a.hash_made += q
		elif k == "hash_pressed":
			a.hash_pressed -= q
		elif k == "rosin_from_hash":
			a.rosin_from_hash += q
		elif k == "rosin_from_ff":
			a.rosin_from_ff += q
	return accs


def _apply_ledger(accs, ledger, st):
	"""Replace the tag-sum FF balance, at-lab and per-warehouse figures with the Stock Balance (FIFO) ones."""
	if ledger is None:
		return
	for a in accs.values():
		a.tag_balance, a.tag_at_lab = a.ff_balance, a.ff_at_lab
		a.ff_balance = a.ff_at_lab = 0.0
		a.wh, a.lab_wh = defaultdict(float), defaultdict(float)
		a.ff_items = defaultdict(lambda: defaultdict(float))
	for (p, item, wh), q in ledger.items():
		a = accs.get(p)
		if a is None or abs(q) < 1e-9:
			continue
		if wh in st.lab:
			a.ff_at_lab += q
			a.lab_wh[wh] += q
			a.ff_items[item]["at_lab"] += q
		else:
			a.ff_balance += q
			a.wh[wh] += q
			a.ff_items[item]["balance"] += q


def _finish(a, project, st, today):
	"""Card numbers, stage and warnings from an accumulator."""
	lab = a.is_lab
	hash_received = 0.0 if lab else a.hash_made
	rosin_received = 0.0 if lab else a.rosin_from_hash + a.rosin_from_ff
	lab_return = (a.hash_made - a.hash_pressed + a.rosin_from_hash + a.rosin_from_ff) if lab else 0.0
	hash_pressed = 0.0 if lab else a.hash_pressed
	hash_balance = hash_received - hash_pressed
	ff_sent = a.ff_wash + a.ff_lab
	status = project.get("status") or ""

	stage = None
	if lab:
		lab_posted = lab_return > 0 or a.ff_lab_used > st.ff_tol
		if status == "Completed" or (lab_posted and a.ff_at_lab <= st.ff_tol):
			stage = 4
		elif a.ff_lab > 0:
			stage = 1
		else:
			stage = 0
	else:
		if status == "Completed" or (
			a.ff_balance <= st.ff_tol and hash_balance <= st.hash_tol and rosin_received > 0
		):
			stage = 4
		elif hash_pressed > 0 and hash_balance > st.hash_tol:
			stage = 3
		elif a.ff_balance <= st.ff_tol and hash_received > 0 and hash_pressed <= 0:
			stage = 2
		elif ff_sent > 0 and a.ff_balance > st.ff_tol:
			stage = 1
		elif a.ff_received > 0 and ff_sent <= 0:
			stage = 0
		else:
			# washed out with no hash recorded yet, or pressed out with no rosin: keep it in the wash column
			stage = 1 if ff_sent > 0 else 0

	first = a.first_receipt or a.first_move
	done_on = a.last_move
	if status == "Completed" and project.get("modified"):
		done_on = max(done_on, getdate(project.modified)) if done_on else getdate(project.modified)

	holding = {w: q for w, q in a.wh.items() if q > st.ff_tol} if a.ff_balance > st.ff_tol else {}
	at_lab = {w: q for w, q in a.lab_wh.items() if q > st.ff_tol} if a.ff_at_lab > st.ff_tol else {}
	warnings = []
	if ff_sent > a.ff_received + st.ff_tol:
		warnings.append(_("Balance below 0"))
	if stage != 4 and a.last_move and date_diff(today, a.last_move) >= IDLE_DAYS:
		warnings.append(_("No movement {0} days").format(date_diff(today, a.last_move)))
	# FF that left the batch other than to wash or to the lab (sold, issued, re-graded without the batch tag, used
	# under another batch): received = in freezers + at lab + washed + converted at lab + other. Negative when this
	# batch's documents washed more than it held (another batch's stock was used under this tag).
	other_out = a.ff_received - a.ff_balance - a.ff_at_lab - a.ff_wash - a.ff_lab_used

	return frappe._dict(
		project=a.project,
		project_name=project.get("project_name") or a.project,
		project_status=status,
		type="Lab" if lab else "In-house",
		stage=stage,
		stage_name=STAGES[stage],
		stage_label=("At Lab" if lab else "In Wash") if stage == 1 else STAGES[stage],
		first_receipt=str(first) if first else None,
		last_move=str(a.last_move) if a.last_move else None,
		done_on=str(done_on) if done_on else None,
		days_open=date_diff(today, first) if first else 0,
		ff_received=round(a.ff_received, 3),
		ff_sent=round(ff_sent, 3),
		ff_wash=round(a.ff_wash, 3),
		ff_lab=round(a.ff_lab, 3),
		ff_balance=round(a.ff_balance, 3),
		ff_at_lab=round(a.ff_at_lab, 3),
		ff_other_out=round(other_out, 3) if abs(other_out) > st.ff_tol else 0,
		hash_received=round(hash_received, 1),
		hash_pressed=round(hash_pressed, 1),
		hash_balance=round(hash_balance, 1),
		rosin_received=round(rosin_received, 1),
		rosin_from_hash=round(0.0 if lab else a.rosin_from_hash, 1),
		lab_return=round(lab_return, 1),
		hash_yield=0 if lab else _pct(hash_received, a.ff_wash * LB_TO_G),
		rosin_yield=0 if lab else _pct(a.rosin_from_hash, hash_pressed),
		lab_yield=_pct(lab_return, a.ff_lab * LB_TO_G) if lab else 0,
		progress=round(min(100.0, ff_sent / a.ff_received * 100), 1) if a.ff_received > 0 else 0,
		freezers=[{"warehouse": w, "lbs": round(q, 2)} for w, q in sorted(holding.items(), key=lambda x: -x[1])],
		at_lab=[{"warehouse": w, "lbs": round(q, 2)} for w, q in sorted(at_lab.items(), key=lambda x: -x[1])],
		receipt_whs=sorted(a.receipt_whs),
		warnings=warnings,
	)


def _projects(names):
	if not names:
		return {}
	return {
		p.name: p
		for p in frappe.get_all(
			"Project",
			filters={"name": ["in", list(names)]},
			fields=["name", "project_name", "status", "modified", "company"],
		)
	}


def build_cards(st, projects=None):
	rows = _fetch(st, projects=projects)
	_prepare(rows, st)
	accs = _accumulate(rows)
	_apply_ledger(accs, _ff_ledger(st, projects), st)
	meta = _projects(accs.keys())
	today = getdate(nowdate())
	cards = []
	for name, a in accs.items():
		if name not in meta:
			continue
		if not a.first_move:
			# no Fresh Frozen ever moved under this project (rosin purchases, hash-only projects): not a batch
			continue
		cards.append(_finish(a, meta[name], st, today))
	return cards


# ------------------------------------------------------------------ board: stock by stage


def _stage_stock(st):
	"""One walk over the company's stock ledger for every item group on the Stage Map. Returns
	(totals {stage: qty}, cards {(stage, card key): acc}, items {(stage, project, item): acc}, item names).
	The walk covers all warehouses of those items so that stock moved between warehouses keeps its batch tag."""
	stages = st.stages
	groups = set().union(*(s.group_set for s in stages)) if stages else set()
	if not groups:
		return {}, {}, {}, {}
	rows = frappe.db.sql(
		"""
		select sle.company, sle.item_code, sle.warehouse, sle.voucher_type, sle.voucher_no, sle.voucher_detail_no,
			sle.batch_no, sle.serial_no, sle.qty_after_transaction, sle.actual_qty, sle.stock_value_difference,
			sle.project, sle.posting_datetime, i.stock_uom, i.item_group, i.item_name
		from `tabStock Ledger Entry` sle
		join `tabItem` i on i.name = sle.item_code
		where sle.is_cancelled = 0 and sle.company = %(company)s and i.item_group in %(groups)s
		order by sle.posting_datetime, sle.creation
		""",
		{"company": st.company, "groups": list(groups)},
		as_dict=True,
	)
	try:
		from cannabis_management.overrides.stock_balance_dimensions import _Ledger

		ledger = _Ledger(["project"])
		post = ledger.post
	except Exception:

		def post(e):
			return [((e.project or None,), flt(e.actual_qty), 0.0)]

	where = {}
	for s in stages:
		for w in s.warehouses:
			for g in s.group_set:
				where.setdefault((w, g), s)

	def acc():
		return frappe._dict(qty=0.0, since=None, by_item=defaultdict(float), by_wh=defaultdict(float))

	totals, cards, items, names = defaultdict(float), {}, {}, {}
	for e in rows:
		parts = post(e)
		s = where.get((e.warehouse, e.item_group))
		if not s:
			continue
		conv = _to_lbs if s.unit == "lbs" else _to_g
		names[e.item_code] = e.item_name
		for dims, qty, _value in parts:
			if abs(qty) < 1e-9:
				continue
			q = conv(qty, e.stock_uom)
			p = dims[0] or ""
			totals[s.key] += q
			ck = e.item_group if s.type == "Tier stock" else p
			for key, store in (((s.key, ck), cards), ((s.key, p, e.item_code), items)):
				a = store.get(key)
				if a is None:
					a = store[key] = acc()
				before = a.qty
				a.qty += q
				if before <= s.tol < a.qty:
					a.since = e.posting_datetime
				elif a.qty <= s.tol:
					a.since = None
				if store is cards:
					a.by_item[e.item_code] += q
					a.by_wh[e.warehouse] += q
	return totals, cards, items, names


def _mins(a, b):
	return max(0.0, (get_datetime(b) - get_datetime(a)).total_seconds() / 60.0) if a and b else 0.0


def _dt(v):
	return str(v)[:19] if v else None


# ------------------------------------------------------------------ board: wash and press jobs


def _jobs(st, items_stock, names, now):
	"""Open Work Orders (Not Started / In Process), plus those finished within the late-job days, of the company that
	use a Wash job or Press job column's item groups, with their Job Cards, time logs and clocks. Toll jobs for outside clients are left out (Toll Processing Board)."""
	job_stages = [s for s in st.stages if s.type in ("Wash job", "Press job")]
	if not job_stages:
		return [], {}
	wos = frappe.db.sql(
		"""
		select wo.name, wo.status, wo.production_item, wo.item_name, wo.project, wo.creation, wo.qty,
			wo.source_warehouse, wo.wip_warehouse
		from `tabWork Order` wo
		where wo.company = %(company)s and wo.docstatus = 1
			and (wo.status in ('Not Started', 'In Process')
				or (wo.status = 'Completed' and coalesce(wo.actual_end_date, wo.modified) >= %(done_since)s))
			and ifnull(wo.custom_toll_customer, '') = '' and ifnull(wo.custom_toll_job_type, '') != 'Third Party'
		""",
		{"company": st.company, "done_since": now - timedelta(days=st.late_days)},
		as_dict=True,
	)
	if not wos:
		return [], {}
	wo_names = [w.name for w in wos]
	req = defaultdict(list)
	for r in frappe.db.sql(
		"""
		select wi.parent, wi.item_code, i.item_name, i.item_group, i.stock_uom, wi.required_qty, wi.transferred_qty
		from `tabWork Order Item` wi join `tabItem` i on i.name = wi.item_code
		where wi.parenttype = 'Work Order' and wi.parent in %(wos)s
		order by wi.idx
		""",
		{"wos": wo_names},
		as_dict=True,
	):
		req[r.parent].append(r)

	moves = defaultdict(dict)
	for r in frappe.db.sql(
		"""
		select work_order, purpose, min(timestamp(posting_date, posting_time)) as at
		from `tabStock Entry`
		where docstatus = 1 and work_order in %(wos)s and purpose in ('Material Transfer for Manufacture', 'Manufacture')
		group by work_order, purpose
		""",
		{"wos": wo_names},
		as_dict=True,
	):
		moves[r.work_order][r.purpose] = r.at

	jcs = frappe.db.sql(
		"""
		select name, work_order, status, docstatus, operation, creation, total_time_in_mins, custom_assigned_employees
		from `tabJob Card`
		where work_order in %(wos)s and docstatus < 2
		order by creation
		""",
		{"wos": wo_names},
		as_dict=True,
	)
	jc_by_wo = defaultdict(list)
	for j in jcs:
		jc_by_wo[j.work_order].append(j)
	jc_names = [j.name for j in jcs]
	logs, pending = defaultdict(list), defaultdict(list)
	if jc_names:
		for l in frappe.db.sql(
			"""
			select name, parent, idx, employee, operation, from_time, to_time, time_in_mins, custom_ended
			from `tabJob Card Time Log`
			where parenttype = 'Job Card' and parent in %(jcs)s and from_time is not null
			order by from_time, idx
			""",
			{"jcs": jc_names},
			as_dict=True,
		):
			logs[l.parent].append(l)
		for o in frappe.db.sql(
			"""
			select parent, sub_operation, status from `tabJob Card Operation`
			where parenttype = 'Job Card' and parent in %(jcs)s and ifnull(status, '') != 'Complete'
			order by idx
			""",
			{"jcs": jc_names},
			as_dict=True,
		):
			pending[o.parent].append(o.sub_operation)

	projects = _projects({w.project for w in wos if w.project})
	hash_stage = {}  # press column -> the batch stock column its hash waits in
	for s in job_stages:
		if s.type == "Press job":
			hs = next((b for b in st.stages if b.type == "Batch stock" and not b.lab and b.group_set & s.group_set), None)
			hash_stage[s.key] = hs

	jobs = []
	for w in wos:
		stage, used = None, []
		for s in job_stages:
			used = [r for r in req.get(w.name, []) if r.item_group in s.group_set]
			if used:
				stage = s
				break
		if not stage:
			continue
		conv = _to_lbs if stage.unit == "lbs" else _to_g
		first = used[0]
		cards = jc_by_wo.get(w.name, [])
		wlogs, assigned = [], []
		for j in cards:
			for l in logs.get(j.name, []):
				running = not l.to_time and not cint(l.custom_ended)
				mins = _mins(l.from_time, now) if running else flt(l.time_in_mins) or _mins(l.from_time, l.to_time)
				wlogs.append(
					frappe._dict(
						employee=l.employee, op=l.operation or j.operation or "", start=_dt(l.from_time),
						end=_dt(l.to_time), mins=round(mins, 4), running=running, job_card=j.name,
					)
				)
			try:
				a = json.loads(j.custom_assigned_employees) if j.custom_assigned_employees else None
			except Exception:
				a = None
			if isinstance(a, dict):
				assigned.extend(v for v in a.values() if isinstance(v, str))
			elif isinstance(a, list):
				assigned.extend(v if isinstance(v, str) else (v or {}).get("employee") for v in a)
		moved = moves[w.name].get(MTFM)
		made = moves[w.name].get("Manufacture")
		done = w.status == "Completed"
		run = not done and (w.status == "In Process" or bool(moved))
		active = next((l for l in reversed(wlogs) if l.running), None)
		nxt = next((op for j in cards for op in pending.get(j.name, [])), None)
		jobs.append(
			frappe._dict(
				id=w.name,
				stage=stage.key,
				kind="press" if stage.type == "Press job" else "wash",
				work_order=w.name,
				wo_status=w.status,
				status="done" if done else "run" if run else "wait",
				project=w.project or "",
				project_name=(projects.get(w.project) or {}).get("project_name") or w.project or "",
				item_code=first.item_code,
				item_name=first.item_name,
				strain=strain_label(first.item_name),
				production_item=w.production_item,
				production_name=w.item_name,
				qty=round(sum(conv(r.required_qty, r.stock_uom) for r in used), 3),
				unit=stage.unit,
				created=_dt(w.creation),
				moved=_dt(moved),
				made=_dt(made),
				hash_ready=None,
				job_cards=[j.name for j in cards],
				logs=wlogs,
				employees=sorted({l.employee for l in wlogs if l.employee} | {e for e in assigned if e}),
				worked=round(sum(l.mins for l in wlogs), 4),
				current=active.op if active else None,
				next_op=None if active else nxt,
				planned_only=False,
			)
		)

	# press jobs wait for their hash: Not Started press Work Orders of one batch and hash item take the hash of that
	# batch in the Hash Ready column in creation order; one without hash left is only "planned" on the batch card.
	claimed = defaultdict(float)
	for j in sorted((j for j in jobs if j.kind == "press"), key=lambda j: j.created or ""):
		hs = hash_stage.get(j.stage)
		have = items_stock.get((hs.key, j.project, j.item_code)) if hs else None
		if j.status != "wait":
			continue
		key = (j.project, j.item_code)
		if have and have.qty - claimed[key] > (hs.tol if hs else 0):
			j.hash_ready = _dt(have.since)
		else:
			j.planned_only = True
		claimed[key] += j.qty

	for j in jobs:
		if j.status == "done":
			# how long it was open: moved to WIP -> Manufacture posted
			j.clock_from = j.moved or j.created
			j.age = round(_mins(j.clock_from, j.made or now), 1)
			j.late = False
			continue
		if j.status == "run":
			j.clock_from = j.moved or j.created
		elif j.kind == "press" and j.hash_ready:
			j.clock_from = max(j.created, j.hash_ready)
		else:
			j.clock_from = j.created
		j.age = round(_mins(j.clock_from, now), 1)
		j.late = j.age > st.late_days * 1440 and not j.planned_only
	return jobs, projects


# ------------------------------------------------------------------ board: who is working


def _employees(st, jobs, now):
	"""Each employee's running sub-operation and time logged today and this week (Monday start), from the Job Card
	Time Logs of the company, plus everyone on an open job."""
	today = getdate(now)
	week = today - timedelta(days=today.weekday())
	rows = frappe.db.sql(
		"""
		select tl.employee, tl.operation, tl.from_time, tl.to_time, tl.time_in_mins, tl.custom_ended, jc.work_order,
			jc.production_item
		from `tabJob Card Time Log` tl join `tabJob Card` jc on jc.name = tl.parent
		where tl.parenttype = 'Job Card' and jc.company = %(company)s and jc.docstatus < 2
			and tl.from_time >= %(week)s and ifnull(tl.employee, '') != ''
		""",
		{"company": st.company, "week": str(week)},
		as_dict=True,
	)
	by_wo = {j.work_order: j for j in jobs}
	emp = {}

	def get(e):
		if e not in emp:
			emp[e] = frappe._dict(id=e, today=0.0, week=0.0, now=None, now_wo=None, now_from=None)
		return emp[e]

	for r in rows:
		running = not r.to_time and not cint(r.custom_ended)
		mins = _mins(r.from_time, now) if running else flt(r.time_in_mins) or _mins(r.from_time, r.to_time)
		e = get(r.employee)
		e.week += mins
		if getdate(r.from_time) == today:
			e.today += mins
		if running and (not e.now_from or str(r.from_time) > e.now_from):
			j = by_wo.get(r.work_order)
			e.now = ((j.strain + " · ") if j else "") + (r.operation or "")
			e.now_wo = r.work_order
			e.now_from = str(r.from_time)
	for j in jobs:
		for l in j.logs:
			if l.running and l.employee:
				e = get(l.employee)
				if not e.now_from or l.start > e.now_from:
					e.now, e.now_wo, e.now_from = j.strain + " · " + l.op, j.work_order, l.start
		for x in j.employees:
			get(x)
	if emp:
		nm = dict(frappe.db.sql("select name, employee_name from tabEmployee where name in %(e)s", {"e": list(emp)}))
		for e in emp.values():
			e.name = nm.get(e.id) or e.id
			e.today, e.week = round(e.today, 2), round(e.week, 2)
	return sorted(emp.values(), key=lambda e: (not e.now, -e.week, e.name or ""))


@frappe.whitelist()
def get_board(filters=None):
	"""All cards of the board. Filters (batch, employee, search) are applied in the browser, so this takes none."""
	_check_access()
	st = get_settings()
	now = now_datetime()
	totals, stock, items_stock, names = _stage_stock(st)
	jobs, projects = _jobs(st, items_stock, names, now)

	# "planned" on a batch card: Not Started jobs of that batch, on the first non-lab batch column holding their input
	planned_on = {}
	for s in st.stages:
		if s.type in ("Wash job", "Press job"):
			b = next((x for x in st.stages if x.type == "Batch stock" and not x.lab and x.group_set & s.group_set), None)
			if b:
				planned_on[s.key] = b.key
	planned = defaultdict(list)
	for j in jobs:
		if j.status == "wait" and j.stage in planned_on:
			planned[(planned_on[j.stage], j.project)].append(j.work_order)

	smap = {s.key: s for s in st.stages}
	need = {ck for (sk, ck) in stock if smap[sk].type == "Batch stock" and ck}
	projects.update(_projects(need - set(projects)))
	cards = []
	for (sk, ck), a in stock.items():
		s = smap[sk]
		if s.type not in ("Batch stock", "Tier stock") or a.qty <= s.tol:
			continue
		strains = [
			{"item_code": code, "strain": strain_label(names.get(code) or code), "item_name": names.get(code) or code, "qty": round(q, 3)}
			for code, q in sorted(a.by_item.items(), key=lambda x: -x[1])
			if abs(q) > s.tol / 10
		]
		tier = s.type == "Tier stock"
		meta = projects.get(ck) or {}
		cards.append(
			{
				"id": sk + "|" + ck,
				"stage": sk,
				"kind": "tier" if tier else "batch",
				"project": "" if tier else ck,
				"title": ck if tier else (meta.get("project_name") or ck or _("No batch tag")),
				"project_status": meta.get("status") or "",
				"lab": s.lab,
				"qty": round(a.qty, 3),
				"since": _dt(a.since),
				"age": round(_mins(a.since, now), 1) if a.since else 0,
				"warehouses": [
					{"warehouse": w, "qty": round(q, 3)} for w, q in sorted(a.by_wh.items(), key=lambda x: -x[1]) if q > s.tol / 10
				],
				"strains": strains,
				"planned": planned.get((sk, ck), []) if not tier else [],
			}
		)
	cards.sort(key=lambda c: (c["project"] == "" and c["kind"] == "batch", -(c["age"] or 0)))

	stages = [
		{
			"key": s.key, "seq": s.seq, "name": s.name, "type": s.type, "unit": s.unit, "lab": s.lab,
			"warehouses": s.warehouses, "groups": s.groups, "total": round(totals.get(s.key, 0.0), 3),
			"input": planned_on.get(s.key),
		}
		for s in st.stages
	]
	plist = {}
	for c in cards:
		if c["project"]:
			plist[c["project"]] = c["title"]
	for j in jobs:
		if j.project:
			plist[j.project] = j.project_name
	counts = _note_counts([("Work Order", j.work_order) for j in jobs] + [_note_ref(c) for c in cards])
	for j in jobs:
		j["notes"] = counts.get(("Work Order", j.work_order), 0)
	for c in cards:
		c["notes"] = counts.get(_note_ref(c), 0)
	return {
		"stages": stages,
		"stock": cards,
		"jobs": jobs,
		"employees": _employees(st, jobs, now),
		"projects": [{"name": k, "title": v} for k, v in sorted(plist.items(), reverse=True)],
		"now": _dt(now),
		"late_days": st.late_days,
		"age_days": st.age_days,
		"company": st.company,
		"can_settings": frappe.session.user == "Administrator"
		or bool({"System Manager", "Manufacturing Manager"} & set(frappe.get_roles())),
	}


# ------------------------------------------------------------------ notes
# A card's notes are Comments on the document behind it, so they also show on that form's timeline:
# job card -> Work Order, batch card -> Project (the note follows the batch across columns), tier card -> Item Group.

NOTE_DOCTYPES = ("Work Order", "Project", "Item Group")
NOTE_MAX_LENGTH = 1000


def _note_ref(card):
	if card["kind"] == "tier":
		return ("Item Group", card["title"])
	return ("Project", card["project"]) if card["project"] else (None, None)


def _note_counts(refs):
	names = defaultdict(set)
	for dt, name in refs:
		if dt and name:
			names[dt].add(name)
	out = {}
	for dt, ns in names.items():
		for r in frappe.get_all(
			"Comment",
			filters={"comment_type": "Comment", "reference_doctype": dt, "reference_name": ["in", list(ns)]},
			fields=["reference_name", "count(name) as n"],
			group_by="reference_name",
		):
			out[(dt, r.reference_name)] = r.n
	return out


def _check_note_ref(doctype, name):
	_check_access()
	if doctype not in NOTE_DOCTYPES or not name or not frappe.db.exists(doctype, name):
		frappe.throw(_("This card has no document to keep notes on."))


@frappe.whitelist()
def get_notes(doctype, name):
	_check_note_ref(doctype, name)
	return frappe.get_all(
		"Comment",
		filters={"comment_type": "Comment", "reference_doctype": doctype, "reference_name": name},
		fields=["name", "content", "comment_email", "comment_by", "creation"],
		order_by="creation desc",
	)


@frappe.whitelist(methods=["POST"])
def add_note(doctype, name, note):
	_check_note_ref(doctype, name)
	note = (note or "").strip()
	if not note:
		frappe.throw(_("Write a note first."))
	if len(note) > NOTE_MAX_LENGTH:
		frappe.throw(_("Keep the note under {0} characters.").format(NOTE_MAX_LENGTH))
	# Plain text: escaped here, the Comment stores HTML.
	frappe.get_doc(doctype, name).add_comment(
		"Comment", frappe.utils.escape_html(note).replace("\n", "<br>"), comment_by=frappe.utils.get_fullname()
	)
	return get_notes(doctype, name)


# ------------------------------------------------------------------ drawer


def _batch_rows(st, project):
	"""The project's rows plus every other bucket row of the same vouchers, so voucher totals match the board."""
	own = _fetch(st, projects=[project])
	vouchers = {r.voucher_no for r in own}
	rows = _fetch(st, vouchers=vouchers) if vouchers else []
	_prepare(rows, st)
	return [r for r in rows if r.project == project], rows


def _alloc(weights, amount):
	total = sum(weights.values())
	if not total:
		return {}
	return {k: amount * w / total for k, w in weights.items()}


def batch_detail(project):
	st = get_settings()
	if not frappe.db.exists("Project", project):
		frappe.throw(_("Project {0} not found.").format(project))
	mine, _all = _batch_rows(st, project)
	accs = _accumulate(mine)
	ledger = _ff_ledger(st, [project])
	_apply_ledger(accs, ledger, st)
	meta = _projects([project])
	today = getdate(nowdate())
	acc = accs.get(project) or _new_acc(project)
	card = _finish(acc, meta[project], st, today)
	lab = card.type == "Lab"

	names = {r.item_code: r.item_name for r in mine}
	by_voucher = defaultdict(list)
	for r in mine:
		by_voucher[r.voucher_no].append(r)

	strains = defaultdict(lambda: defaultdict(float))
	hash_comp = defaultdict(lambda: defaultdict(float))  # hash item -> FF item -> g made from it
	for r in mine:
		if r.bucket != "ff":
			continue
		s = strains[r.item_code]
		if r.kind == "receipt":
			s["received"] += r.q
		elif r.kind == "wash":
			s["wash"] -= r.q * r.share
		if (r.kind == "receipt" and r.lab and r.q > 0) or r.kind == "lab_in":
			s["lab"] += r.q
		if ledger is None:
			if r.lab:
				s["at_lab"] += r.q
			else:
				s["balance"] += r.q
	if ledger is not None:
		for item, v in (acc.get("ff_items") or {}).items():
			strains[item]["balance"] += v["balance"]
			strains[item]["at_lab"] += v["at_lab"]
			if item not in names:
				names[item] = frappe.db.get_value("Item", item, "item_name") or item

	# outputs per voucher, spread over the FF (or hash) the voucher consumed for this project
	for vno, rs in by_voucher.items():
		ff_used = {}
		for r in rs:
			if r.bucket == "ff" and r.kind in ("wash", "lab_use"):
				ff_used[r.item_code] = ff_used.get(r.item_code, 0) - r.q * r.share
		hash_used = defaultdict(float)
		for r in rs:
			if r.kind == "hash_pressed":
				hash_used[r.item_code] -= r.q
		for r in rs:
			if r.kind == "hash_made" and ff_used:
				for ff, g in _alloc(ff_used, r.q).items():
					strains[ff]["hash"] += g
					hash_comp[r.item_code][ff] += g
			elif r.kind == "rosin_from_ff" and ff_used:
				for ff, g in _alloc(ff_used, r.q).items():
					strains[ff]["rosin"] += g
		rosin_made = sum(r.q for r in rs if r.kind == "rosin_from_hash")
		if rosin_made and hash_used:
			for h, g_used in hash_used.items():
				part = rosin_made * g_used / sum(hash_used.values())
				comp = hash_comp.get(h)
				if comp:
					for ff, w in _alloc(comp, 1.0).items():
						strains[ff]["pressed"] += g_used * w
						strains[ff]["rosin_h"] += part * w
						strains[ff]["rosin"] += part * w
				else:
					o = strains["__other__"]
					o["pressed"] += g_used
					o["rosin_h"] += part
					o["rosin"] += part
					names["__other__"] = _("Hash from other batches")

	strain_rows = []
	for code, s in strains.items():
		sent = s["wash"] + s["lab"]
		out_g = s["hash"] - s["pressed"] + s["rosin"] if lab else s["hash"]
		strain_rows.append(
			{
				"item_code": "" if code == "__other__" else code,
				"strain": names.get(code) if code == "__other__" else strain_label(names.get(code) or code),
				"item_name": names.get(code) or code,
				"received": round(s["received"], 2),
				"sent": round(sent, 2),
				"balance": round(s["balance"], 2),
				"at_lab": round(s["at_lab"], 2),
				"hash": round(out_g, 1),
				"hash_yield": _pct(out_g, (s["lab"] if lab else s["wash"]) * LB_TO_G),
				"rosin": round(0 if lab else s["rosin"], 1),
				"rosin_yield": 0 if lab else _pct(s["rosin_h"], s["pressed"]),
			}
		)
	strain_rows.sort(key=lambda x: (x["item_code"] == "", -x["received"], x["strain"] or ""))

	pr_vouchers = {r.voucher_no for r in mine if r.voucher_type == "Purchase Receipt"}
	pi_vouchers = {r.voucher_no for r in mine if r.voucher_type == "Purchase Invoice"}
	suppliers = {}
	for dt, names_ in (("Purchase Receipt", pr_vouchers), ("Purchase Invoice", pi_vouchers)):
		if names_:
			for d in frappe.get_all(dt, filters={"name": ["in", list(names_)]}, fields=["name", "supplier", "supplier_name", "is_return"]):
				suppliers[d.name] = d
	se_names = {r.voucher_no for r in mine if r.voucher_type == "Stock Entry"}
	ce_of = {}
	if se_names and frappe.db.has_column("Stock Entry", "custom_conversion_entry_reference"):
		for d in frappe.get_all(
			"Stock Entry", filters={"name": ["in", list(se_names)]}, fields=["name", "custom_conversion_entry_reference"]
		):
			if d.custom_conversion_entry_reference:
				ce_of[d.name] = d.custom_conversion_entry_reference

	def doc(r):
		return {"doctype": r.voucher_type, "name": r.voucher_no}

	received, sent, output = [], [], []
	for r in sorted(mine, key=lambda x: (str(x.posting_date), x.voucher_no, x.item_code)):
		strain = strain_label(r.item_name)
		if r.bucket == "ff":
			if r.kind == "receipt":
				sup = suppliers.get(r.voucher_no) or {}
				received.append(
					{
						"date": str(r.posting_date),
						"doc": doc(r),
						"supplier": sup.get("supplier_name") or sup.get("supplier") or (_("Material Receipt") if r.purpose else ""),
						"is_return": bool(sup.get("is_return")) or r.q < 0,
						"strain": strain,
						"item_code": r.item_code,
						"warehouse": r.warehouse,
						"lbs": round(r.q, 3),
					}
				)
				if r.lab and r.q > 0:
					sent.append(
						{
							"date": str(r.posting_date), "doc": doc(r), "type": _("Received at lab"), "work_order": "",
							"strain": strain, "item_code": r.item_code, "warehouse": r.warehouse, "lbs": round(r.q, 3),
						}
					)
			elif r.kind == "lab_in":
				sent.append(
					{
						"date": str(r.posting_date), "doc": doc(r), "type": _("Moved to lab"), "work_order": "",
						"strain": strain, "item_code": r.item_code, "warehouse": r.warehouse, "lbs": round(r.q, 3),
					}
				)
			elif r.kind == "wash" and r.share > 0:
				sent.append(
					{
						"date": str(r.posting_date), "doc": doc(r),
						"type": _("Wash") if r.purpose == "Manufacture" else _("Repack ({0})").format(ce_of.get(r.voucher_no) or _("wash")),
						"work_order": r.work_order or "", "strain": strain, "item_code": r.item_code,
						"warehouse": r.warehouse, "lbs": round(-r.q * r.share, 3),
					}
				)
			elif r.kind == "ff_other":
				sent.append(
					{
						"date": str(r.posting_date), "doc": doc(r), "type": _("Other ({0})").format(_(r.purpose or r.voucher_type)),
						"work_order": "", "strain": strain, "item_code": r.item_code, "warehouse": r.warehouse,
						"lbs": round(-r.q, 3), "other": 1,
					}
				)
			continue
		label = {
			"hash_made": _("Lab return") if lab else _("Hash received"),
			"hash_pressed": _("Hash sent to press"),
			"rosin_from_hash": _("Lab return") if lab else _("Rosin received"),
			"rosin_from_ff": _("Lab return") if lab else _("Rosin received"),
		}.get(r.kind)
		if not label:
			continue
		output.append(
			{
				"date": str(r.posting_date),
				"doc": doc(r),
				"conversion_entry": ce_of.get(r.voucher_no) or "",
				"kind": label,
				"pressed": r.kind == "hash_pressed",
				"item_code": r.item_code,
				"item_name": r.item_name,
				"item_group": r.item_group,
				"g": round(r.q, 1),
			}
		)

	return {
		"card": card,
		"strains": strain_rows,
		"received": received,
		"sent": sent,
		"output": output,
	}


@frappe.whitelist()
def get_batch_detail(project):
	_check_access()
	return batch_detail(project)


# ------------------------------------------------------------------ export


@frappe.whitelist()
def export_batch(project):
	_check_access()
	d = batch_detail(project)
	from openpyxl import Workbook
	from openpyxl.styles import Font

	c = d["card"]
	wb = Workbook()
	bold = Font(bold=True)
	lab = c["type"] == "Lab"

	def sheet(ws, head, rows):
		ws.append([f"{c['project']} · {c['project_name']} · {c['type']} · {c['stage_name']}"])
		ws["A1"].font = bold
		ws.append([])
		ws.append(head)
		for cell in ws[3]:
			cell.font = bold
		for row in rows:
			ws.append(row)
		for col in ws.columns:
			width = max(len(str(x.value or "")) for x in list(col)[2:] or [col[0]])
			ws.column_dimensions[col[0].column_letter].width = min(max(10, width + 2), 48)

	ws = wb.active
	ws.title = "Strains"
	sheet(
		ws,
		["Strain", "Item", "Received lbs", "Sent lbs", "Balance lbs", "Lab return g" if lab else "Hash g",
		 "Lab return % of FF" if lab else "Hash Yield %", "Rosin g", "Rosin Yield %"],
		[[s["strain"], s["item_code"], s["received"], s["sent"], s["balance"], s["hash"], s["hash_yield"],
		  s["rosin"], s["rosin_yield"]] for s in d["strains"]],
	)
	sheet(
		wb.create_sheet("Received"),
		["Date", "Document", "Supplier", "Strain", "Item", "Warehouse", "lbs"],
		[[r["date"], r["doc"]["name"], r["supplier"], r["strain"], r["item_code"], r["warehouse"], r["lbs"]] for r in d["received"]],
	)
	sheet(
		wb.create_sheet("Sent"),
		["Date", "Document", "Type", "Work Order", "Strain", "Item", "From warehouse", "lbs"],
		[[r["date"], r["doc"]["name"], r["type"], r["work_order"], r["strain"], r["item_code"], r["warehouse"], r["lbs"]] for r in d["sent"]],
	)
	sheet(
		wb.create_sheet("Output"),
		["Date", "Document", "Conversion Entry", "Kind", "Item", "Item name", "Item group", "g"],
		[[r["date"], r["doc"]["name"], r["conversion_entry"], r["kind"], r["item_code"], r["item_name"], r["item_group"], r["g"]] for r in d["output"]],
	)
	buf = io.BytesIO()
	wb.save(buf)
	safe = re.sub(r"[^A-Za-z0-9 _.-]+", "", f"{c['project']} {c['project_name']}").strip() or c["project"]
	frappe.response["filename"] = f"{safe} - Production Flow.xlsx"
	frappe.response["filecontent"] = buf.getvalue()
	frappe.response["type"] = "binary"



# ------------------------------------------------------------------ install


def install():
	"""Fill Production Flow Board Settings with the spec's buckets and Stage Map (after_migrate). Groups and warehouses
	that do not exist on the site are skipped; a part that already holds rows is never touched."""
	if not frappe.db.table_exists("Production Flow Board Item Group") or not frappe.db.exists(
		"DocType", "Production Flow Board Settings"
	):
		return
	s = frappe.get_single("Production Flow Board Settings")
	changed = False
	if not (s.ff_item_groups or s.hash_item_groups or s.rosin_item_groups or s.lab_warehouses):
		if not s.company and frappe.db.exists("Company", DEFAULTS.company):
			s.company = DEFAULTS.company
		for field in ("ff_item_groups", "hash_item_groups", "rosin_item_groups"):
			for g in DEFAULTS[field]:
				if frappe.db.exists("Item Group", g):
					s.append(field, {"item_group": g})
		for w in DEFAULTS.lab_warehouses:
			if frappe.db.exists("Warehouse", w):
				s.append("lab_warehouses", {"warehouse": w})
		changed = True
	for field in ("ff_tolerance", "hash_tolerance", "late_job_days", "stock_age_days"):
		if s.meta.has_field(field) and not s.get(field):
			s.set(field, DEFAULTS[field])
			changed = True
	if s.meta.has_field("stage_map") and not s.get("stage_map"):
		for seq, name, whs, groups, ctype in DEFAULT_STAGES:
			whs = [w for w in whs if frappe.db.exists("Warehouse", w)]
			groups = [g for g in groups if frappe.db.exists("Item Group", g)]
			if whs and groups:
				s.append(
					"stage_map",
					{"sequence": seq, "column_name": name, "warehouses": "\n".join(whs), "item_groups": "\n".join(groups), "card_type": ctype},
				)
		changed = True
	if changed:
		s.flags.ignore_permissions = True
		s.save()
