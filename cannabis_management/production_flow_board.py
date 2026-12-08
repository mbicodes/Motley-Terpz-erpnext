"""Production Flow Board (/app/production-flow-board).

Every Master Touch Manufacturing batch (Project) is one card that walks
Received -> In Wash / At Lab -> Hash Ready -> Pressing -> Completed, built from M.Huzaifa's
"Production Flow Board - Developer Spec" (2026-12-08). The board is read-only: every number comes from submitted
Stock Ledger Entries (is_cancelled = 0), so returns and cancellations show up on the next refresh. The only write is
Close Batch (Project status -> Completed).

How a stock ledger row is counted (compute()):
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
- FF Balance / FF at lab / freezers: the batch's FF exactly as Stock Balance filtered by that project shows it on this
  site (the FIFO dimension ledger in overrides/stock_balance_dimensions.py: untagged outflows such as re-grade repacks
  drain the oldest stock, and no batch goes below zero in a warehouse). Where documents and ledger disagree (stock
  re-graded without the batch tag, or another batch's stock washed under this one) the card shows the gap.
"""
import io
import re
from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import add_days, cint, date_diff, flt, getdate, nowdate

LB_TO_G = 453.592
STAGES = ["Received", "In Wash / At Lab", "Hash Ready", "Pressing", "Completed"]
PAGE_ROLES = {"Manufacturing User", "Manufacturing Manager", "Stock Manager", "System Manager"}
CLOSE_ROLES = {"Manufacturing Manager", "System Manager"}
IDLE_DAYS = 14
RECENT_DONE_DAYS = 14
DEFAULT_WINDOW_DAYS = 90

DEFAULTS = frappe._dict(
	company="Master Touch Manufacturing",
	ff_item_groups=["Fresh Frozen Main", "Frozen"],
	hash_item_groups=["Bubble Hash"],
	rosin_item_groups=["Rosin", "Tier 1", "Tier 2", "Tier 3"],
	lab_warehouses=["Natures Lab - MTM", "Leef Tolling - MTM"],
	ff_tolerance=0.5,
	hash_tolerance=5.0,
)

RECEIPT_VTYPES = ("Purchase Receipt", "Purchase Invoice")
PROD_PURPOSES = ("Manufacture", "Repack")
MOVE_PURPOSES = ("Material Transfer", "Material Transfer for Manufacture", "Send to Subcontractor")


# ------------------------------------------------------------------ access, settings, helpers


def _check_access(roles=PAGE_ROLES):
	if frappe.session.user == "Administrator":
		return
	if not roles & set(frappe.get_roles()):
		frappe.throw(_("You do not have access to the Production Flow Board."), frappe.PermissionError)


def can_close():
	return frappe.session.user == "Administrator" or bool(CLOSE_ROLES & set(frappe.get_roles()))


def _expand_groups(names):
	out = set()
	for name in names:
		lr = frappe.db.get_value("Item Group", name, ["lft", "rgt"])
		if not lr:
			continue
		out.update(frappe.get_all("Item Group", filters={"lft": [">=", lr[0]], "rgt": ["<=", lr[1]]}, pluck="name"))
	return out


def get_settings():
	doc = None
	if frappe.db.exists("DocType", "Production Flow Board Settings"):
		doc = frappe.get_cached_doc("Production Flow Board Settings")

	def rows(field, key):
		vals = [r.get(key) for r in (doc.get(field) or [])] if doc else []
		return [v for v in vals if v] or list(DEFAULTS[field])

	ff_names = rows("ff_item_groups", "item_group")
	hash_names = rows("hash_item_groups", "item_group")
	rosin_names = rows("rosin_item_groups", "item_group")
	ff = _expand_groups(ff_names)
	hash_ = _expand_groups(hash_names) - ff
	rosin = _expand_groups(rosin_names) - ff - hash_
	ff_tol = doc.ff_tolerance if doc and doc.ff_tolerance is not None else DEFAULTS.ff_tolerance
	hash_tol = doc.hash_tolerance if doc and doc.hash_tolerance is not None else DEFAULTS.hash_tolerance
	return frappe._dict(
		company=(doc.company if doc and doc.company else DEFAULTS.company),
		ff=ff,
		hash=hash_,
		rosin=rosin,
		ff_names=ff_names,
		hash_names=hash_names,
		rosin_names=rosin_names,
		lab=set(rows("lab_warehouses", "warehouse")),
		ff_tol=flt(ff_tol),
		hash_tol=flt(hash_tol),
	)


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


# ------------------------------------------------------------------ board


def _filters(filters):
	if isinstance(filters, str):
		filters = frappe.parse_json(filters) or {}
	f = frappe._dict(filters or {})
	today = getdate(nowdate())
	f.from_date = getdate(f.from_date) if f.get("from_date") else add_days(today, -DEFAULT_WINDOW_DAYS)
	f.to_date = getdate(f.to_date) if f.get("to_date") else None
	f.batch_type = f.get("batch_type") or ""
	f.freezer = f.get("freezer") or ""
	f.search = (f.get("search") or "").strip().lower()
	f.show_completed = cint(f.get("show_completed"))
	return f


@frappe.whitelist()
def get_board(filters=None):
	_check_access()
	st = get_settings()
	f = _filters(filters)
	today = getdate(nowdate())
	cards = build_cards(st)

	def in_window(c):
		d = getdate(c.first_receipt) if c.first_receipt else None
		if not d:
			return False
		if f.from_date and d < f.from_date:
			return False
		if f.to_date and d > f.to_date:
			return False
		return True

	cards = [c for c in cards if in_window(c)]
	freezers = sorted({w for c in cards for w in c.receipt_whs} | {x["warehouse"] for c in cards for x in c.freezers + c.at_lab})

	def keep(c):
		if f.batch_type and c.type != f.batch_type:
			return False
		if f.freezer and f.freezer not in set(c.receipt_whs) | {x["warehouse"] for x in c.freezers + c.at_lab}:
			return False
		if f.search and f.search not in (c.project + " " + (c.project_name or "")).lower():
			return False
		if c.stage == 4 and not f.show_completed:
			return bool(c.done_on) and date_diff(today, c.done_on) <= RECENT_DONE_DAYS
		return True

	cards = [c for c in cards if keep(c)]
	cards.sort(key=lambda c: (c.first_receipt or "", c.project), reverse=True)

	inhouse = [c for c in cards if c.type == "In-house"]
	wash = sum(c.ff_wash for c in inhouse)
	pressed = sum(c.hash_pressed for c in inhouse)
	kpis = frappe._dict(
		ff_received=round(sum(c.ff_received for c in cards), 2),
		ff_sent=round(sum(c.ff_sent for c in cards), 2),
		ff_wash=round(sum(c.ff_wash for c in cards), 2),
		ff_lab=round(sum(c.ff_lab for c in cards), 2),
		ff_balance=round(sum(c.ff_balance for c in cards), 2),
		hash_received=round(sum(c.hash_received for c in inhouse), 1),
		hash_yield=_pct(sum(c.hash_received for c in inhouse), wash * LB_TO_G),
		rosin_received=round(sum(c.rosin_received for c in inhouse), 1),
		rosin_yield=_pct(sum(c.rosin_from_hash for c in inhouse), pressed),
		lab_return=round(sum(c.lab_return for c in cards), 1),
		lab_cards=sum(1 for c in cards if c.type == "Lab"),
	)
	columns = []
	for i, name in enumerate(STAGES):
		cs = [c for c in cards if c.stage == i]
		columns.append({"stage": i, "name": name, "count": len(cs), "lbs": round(sum(c.ff_received for c in cs), 1)})
	return {
		"cards": cards,
		"kpis": kpis,
		"columns": columns,
		"freezers": freezers,
		"filters": {"from_date": str(f.from_date) if f.from_date else None, "to_date": str(f.to_date) if f.to_date else None},
		"settings": {"ff_tol": st.ff_tol, "hash_tol": st.hash_tol, "company": st.company, "lab": sorted(st.lab)},
		"can_close": can_close(),
		"today": str(today),
		"idle_days": IDLE_DAYS,
		"recent_days": RECENT_DONE_DAYS,
	}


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
		"can_close": can_close() and card.stage == 4 and card.project_status != "Completed",
	}


@frappe.whitelist()
def get_batch_detail(project):
	_check_access()
	return batch_detail(project)


# ------------------------------------------------------------------ actions


@frappe.whitelist(methods=["POST"])
def close_batch(project):
	_check_access(CLOSE_ROLES)
	d = batch_detail(project)
	if d["card"]["stage"] != 4:
		frappe.throw(_("{0} is not in Completed yet.").format(project))
	doc = frappe.get_doc("Project", project)
	if doc.status != "Completed":
		doc.status = "Completed"
		doc.flags.ignore_permissions = True
		doc.save()
		doc.add_comment("Comment", _("Batch closed from the Production Flow Board."))
	return {"ok": True, "status": doc.status}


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
	"""Fill Production Flow Board Settings with the spec's buckets the first time (after_migrate). Groups and
	warehouses that do not exist on the site are skipped; nothing is touched once the settings hold any row."""
	if not frappe.db.table_exists("Production Flow Board Item Group") or not frappe.db.exists(
		"DocType", "Production Flow Board Settings"
	):
		return
	s = frappe.get_single("Production Flow Board Settings")
	if s.ff_item_groups or s.hash_item_groups or s.rosin_item_groups or s.lab_warehouses:
		return
	if not s.company and frappe.db.exists("Company", DEFAULTS.company):
		s.company = DEFAULTS.company
	for field in ("ff_item_groups", "hash_item_groups", "rosin_item_groups"):
		for g in DEFAULTS[field]:
			if frappe.db.exists("Item Group", g):
				s.append(field, {"item_group": g})
	for w in DEFAULTS.lab_warehouses:
		if frappe.db.exists("Warehouse", w):
			s.append("lab_warehouses", {"warehouse": w})
	if not s.ff_tolerance:
		s.ff_tolerance = DEFAULTS.ff_tolerance
	if not s.hash_tolerance:
		s.hash_tolerance = DEFAULTS.hash_tolerance
	s.flags.ignore_permissions = True
	s.save()
