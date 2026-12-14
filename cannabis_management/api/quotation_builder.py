"""White-Label Quotation Builder (/app/quotation-builder).

Spec: "White-Label Quotation Builder — Developer Build Spec" (M.Huzaifa, 2026-12-15).
calculate() is the single source of truth for every price; the page has a JS mirror only for live preview.
Every page call goes through the whitelisted methods below, which check permission and status server-side.
"""
import json
import math

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, now_datetime, nowdate

SETTINGS = "Quotation Builder Settings"
BID = "Quotation Builder Bid"
MAX_LINES = 20
EDITABLE = ("Draft", "Rejected")
HEADER_INPUTS = ("customer", "contact_email", "transaction_date", "valid_till", "terms", "project_freight",
	"internal_notes")
LINE_INPUTS = ("material", "qty", "fill_grams", "hardware_cost", "packaging_cost", "hardware_entered",
	"packaging_entered", "extra_touches", "coa_cost", "loss_pct", "margin_pct", "other_cost")


# --------------------------------------------------------------------------------------------- engine

def ceil_cent(x):
	# round UP to 2 decimals; the epsilon stops 19.2000000001 becoming 19.21
	return math.ceil(round(x * 100, 6)) / 100


def get_settings():
	return frappe.get_single(SETTINGS)


def active_materials(s):
	return {m.material_name: m for m in (s.materials or []) if cint(m.active)}


def validate_line(l, mats):
	m = mats.get(l.material)
	if not m:
		return _("Select a material.")
	if flt(m.cost_per_gram) <= 0:
		return _("Material price missing in Settings.")
	if flt(l.qty) <= 0 or flt(l.qty) != cint(l.qty):
		return _("Enter whole units above 0.")
	if flt(l.fill_grams) <= 0:
		return _("Enter fill grams above 0.")
	# Excel rule: hardware and packaging must be entered explicitly, 0 included
	if not (cint(l.hardware_entered) or flt(l.hardware_cost)) or not (cint(l.packaging_entered) or flt(l.packaging_cost)):
		return _("Enter hardware and packaging (0 is allowed).")
	if flt(l.hardware_cost) < 0 or flt(l.packaging_cost) < 0:
		return _("Hardware and packaging cannot be negative.")
	if cint(l.extra_touches) < 0 or flt(l.coa_cost) < 0 or flt(l.other_cost) < 0:
		return _("Costs cannot be negative.")
	if not 0 <= flt(l.loss_pct) < 100:
		return _("Loss must be 0% to below 100%.")
	if not 0 <= flt(l.margin_pct) < 100:
		return _("Margin must be 0% to below 100%.")
	return "Ready"


CALC_FIELDS = ("gross_grams", "eligible_grams", "base_cost_per_gram", "discount_per_gram", "material_unit",
	"labor_unit", "coa_unit", "other_unit", "unit_cost", "unit_price", "line_total", "line_cost", "line_profit",
	"line_margin")


def calculate(doc, s):
	mats = active_materials(s)
	total_qty = sum(cint(l.qty) for l in doc.lines)
	freight_u = flt(doc.project_freight) / total_qty if total_qty else 0

	# pass 1: grams (needed for the pooled discount)
	for l in doc.lines:
		m = mats.get(l.material)
		loss = flt(l.loss_pct) / 100
		l.gross_grams = cint(l.qty) * flt(l.fill_grams) / (1 - loss) if 0 <= loss < 1 else 0
		l.eligible_grams = l.gross_grams * flt(m.eligible_fraction) if m else 0

	def pooled(l):
		if s.discount_scope == "Whole Quote":
			return sum(x.eligible_grams for x in doc.lines)
		if s.discount_scope == "Per Material":
			return sum(x.eligible_grams for x in doc.lines if x.material == l.material)
		return l.eligible_grams

	# pass 2: costs and price
	for i, l in enumerate(doc.lines, 1):
		l.idx = i
		l.sku_label = f"SKU {i}"
		l.line_status = validate_line(l, mats)
		if l.line_status != "Ready":
			for f in CALC_FIELDS:
				if f not in ("gross_grams", "eligible_grams"):
					l.set(f, 0)
			m = mats.get(l.material)
			if m:
				l.product_type, l.item = m.product_type, m.item
			continue
		m = mats[l.material]
		l.product_type, l.item = m.product_type, m.item
		base = flt(m.cost_per_gram)
		disc = 0
		if cint(s.discount_enabled):
			g, t = pooled(l), flt(s.discount_threshold_g)
			if (g >= t if s.discount_comparison == ">=" else g > t):
				disc = min(base, flt(m.eligible_fraction) * flt(s.discount_per_gram))
		qty = cint(l.qty)
		fill_cap = flt(s.bucket_fill_cap_cost if m.product_type == "Bucket" else s.vape_fill_cap_cost)
		l.base_cost_per_gram, l.discount_per_gram = base, disc
		l.material_unit = l.gross_grams * (base - disc) / qty
		l.labor_unit = fill_cap + (cint(s.min_touches) + cint(l.extra_touches)) * flt(s.labor_per_touch)
		l.coa_unit = flt(l.coa_cost) / qty
		l.other_unit = flt(s.overhead_per_unit) + freight_u
		l.unit_cost = (l.material_unit + flt(l.hardware_cost) + flt(l.packaging_cost)
			+ l.labor_unit + l.coa_unit + l.other_unit + flt(l.other_cost))
		l.unit_price = ceil_cent(l.unit_cost / (1 - flt(l.margin_pct) / 100))
		l.line_total = round(l.unit_price * qty, 2)
		l.line_cost = l.unit_cost * qty
		l.line_profit = l.line_total - l.line_cost
		l.line_margin = l.line_profit / l.line_total * 100 if l.line_total else 0

	ready = [l for l in doc.lines if l.line_status == "Ready"]
	doc.total_qty = total_qty
	doc.total_revenue = round(sum(flt(l.line_total) for l in ready), 2)
	doc.total_cost = sum(flt(l.line_cost) for l in ready)
	doc.total_profit = doc.total_revenue - doc.total_cost
	doc.margin_pct = doc.total_profit / doc.total_revenue * 100 if doc.total_revenue else 0
	doc.settings_snapshot = json.dumps(s.as_dict(), default=str)


# --------------------------------------------------------------------------------------------- helpers

def _roles(user=None):
	return set(frappe.get_roles(user or frappe.session.user))


def is_approver(s=None, user=None):
	user = user or frappe.session.user
	if user == "Administrator":
		return True
	s = s or get_settings()
	roles = _roles(user)
	return "System Manager" in roles or (s.approver_role or "Sales Manager") in roles


def _is_sysman(user=None):
	user = user or frappe.session.user
	return user == "Administrator" or "System Manager" in _roles(user)


def _not_allowed(status):
	frappe.throw(_("This action is not allowed in status {0}.").format(status))


def _load(name, for_update=False):
	if not name or not frappe.db.exists(BID, name):
		frappe.throw(_("Bid {0} not found.").format(name or ""))
	if for_update:
		frappe.db.get_value(BID, name, "status", for_update=True)
	doc = frappe.get_doc(BID, name)
	doc.check_permission("read")
	return doc


def _size(fill):
	return ("%g" % flt(fill)) + "g"


def _last_email(quotation):
	if not quotation:
		return None
	row = frappe.get_all("Communication", filters={"reference_doctype": "Quotation", "reference_name": quotation,
		"communication_type": "Communication", "sent_or_received": "Sent"},
		fields=["recipients", "creation", "communication_date"], order_by="creation desc", limit=1)
	return row[0] if row else None


def _target_margin(doc_or_lines):
	lines = doc_or_lines.lines if hasattr(doc_or_lines, "lines") else doc_or_lines
	rev = sum(flt(l.get("line_total")) for l in lines)
	if not rev:
		return 0
	return sum(flt(l.get("margin_pct")) * flt(l.get("line_total")) for l in lines) / rev


def _bid_dict(doc, s=None):
	s = s or get_settings()
	d = doc.as_dict(convert_dates_to_str=True)
	d.pop("settings_snapshot", None)
	user = frappe.session.user
	d["is_owner"] = doc.owner == user
	d["owner_name"] = frappe.utils.get_fullname(doc.owner)
	d["submitted_by_name"] = frappe.utils.get_fullname(doc.submitted_by) if doc.submitted_by else None
	d["approved_by_name"] = frappe.utils.get_fullname(doc.approved_by) if doc.approved_by else None
	d["can_write"] = bool(doc.has_permission("write"))
	d["target_margin"] = _target_margin(doc)
	if doc.quotation:
		q = frappe.db.get_value("Quotation", doc.quotation, ["status", "docstatus", "grand_total"], as_dict=True)
		d["quotation_info"] = q
		d["last_email"] = _last_email(doc.quotation)
	return d


def _new_line(s, material=None):
	mats = active_materials(s)
	m = mats.get(material) if material else None
	ptype = m.product_type if m else None
	return {
		"material": material or "", "qty": 0, "fill_grams": 1, "hardware_cost": 0, "packaging_cost": 0,
		"hardware_entered": 0, "packaging_entered": 0, "extra_touches": 0,
		"coa_cost": flt(s.default_coa_cost), "loss_pct": flt(s.default_loss),
		"margin_pct": flt(s.bucket_margin if ptype == "Bucket" else s.vape_margin) if ptype else flt(s.bucket_margin),
		"other_cost": 0,
	}


def _apply_inputs(doc, data):
	for f in HEADER_INPUTS:
		if f in data:
			doc.set(f, data.get(f))
	lines = data.get("lines") or []
	if len(lines) > MAX_LINES:
		frappe.throw(_("A bid can have at most {0} SKU lines.").format(MAX_LINES))
	doc.set("lines", [])
	for row in lines:
		doc.append("lines", {f: row.get(f) for f in LINE_INPUTS})
	if not doc.customer:
		frappe.throw(_("Select a customer."))


def _approver_users(s):
	role = s.approver_role or "Sales Manager"
	users = frappe.get_all("Has Role", filters={"parenttype": "User", "role": role}, pluck="parent", distinct=True)
	out = []
	for u in users:
		if u in ("Administrator", "Guest"):
			continue
		if frappe.db.get_value("User", u, "enabled"):
			out.append(u)
	return sorted(set(out))


def _notify_approvers(doc, s):
	users = _approver_users(s)
	subject = _("Quotation Builder {0} needs approval").format(doc.name)
	url = f"{frappe.utils.get_url()}/app/quotation-builder?bid={doc.name}"
	for u in users:
		try:
			frappe.get_doc({"doctype": "Notification Log", "for_user": u, "type": "Alert", "document_type": BID,
				"document_name": doc.name, "subject": subject, "from_user": frappe.session.user}).insert(ignore_permissions=True)
		except Exception:
			frappe.log_error(frappe.get_traceback(), "[quotation_builder] in-app notification failed")
	emails = [e for e in (frappe.db.get_value("User", u, "email") for u in users) if e]
	if emails:
		try:
			frappe.sendmail(recipients=emails, subject=subject, message=f"""
				<p>Bid <b>{doc.name}</b> for <b>{frappe.utils.escape_html(doc.customer_name or doc.customer)}</b>
				was submitted by <b>{frappe.utils.get_fullname(frappe.session.user)}</b>.</p>
				<p>Total: <b>{frappe.format(doc.total_revenue, {'fieldtype': 'Currency'})}</b> ·
				{doc.total_qty} units · margin {flt(doc.margin_pct, 1)}%</p>
				<p><a href="{url}">Open the bid to approve or reject</a></p>""")
		except Exception:
			frappe.log_error(frappe.get_traceback(), "[quotation_builder] approver email failed")


def _notify_owner(doc, text):
	try:
		frappe.get_doc({"doctype": "Notification Log", "for_user": doc.owner, "type": "Alert", "document_type": BID,
			"document_name": doc.name, "subject": text, "from_user": frappe.session.user}).insert(ignore_permissions=True)
	except Exception:
		frappe.log_error(frappe.get_traceback(), "[quotation_builder] owner notification failed")


def _recalc_save(doc, s):
	doc.flags.qb_allow_calc = True
	calculate(doc, s)
	doc.save(ignore_permissions=True)


# --------------------------------------------------------------------------------------------- API

@frappe.whitelist()
def get_bootstrap():
	s = get_settings()
	approver = is_approver(s)
	sd = s.as_dict(convert_dates_to_str=True)
	roles = _roles()
	return {
		"settings": sd,
		"roles": sorted(roles),
		"is_approver": approver,
		"is_sysman": _is_sysman(),
		"can_create": bool(frappe.has_permission(BID, "create")),
		"user": frappe.session.user,
		"currency": frappe.db.get_value("Company", s.company, "default_currency") if s.company else "USD",
	}


@frappe.whitelist()
def list_bids(status=None, customer=None, from_date=None, to_date=None, search=None, start=0, page_length=20):
	base = []
	if customer:
		base.append(["customer", "=", customer])
	if from_date:
		base.append(["transaction_date", ">=", from_date])
	if to_date:
		base.append(["transaction_date", "<=", to_date])
	or_filters = None
	if search:
		like = f"%{search.strip()}%"
		or_filters = [["name", "like", like], ["customer_name", "like", like], ["customer", "like", like]]

	counts = {"All": 0}
	for r in frappe.get_list(BID, filters=base, or_filters=or_filters, fields=["status", "count(name) as n"],
			group_by="status"):
		counts[r.status] = r.n
		counts["All"] += r.n

	filters = list(base) + ([["status", "=", status]] if status and status != "All" else [])
	rows = frappe.get_list(BID, filters=filters, or_filters=or_filters,
		fields=["name", "customer", "customer_name", "transaction_date", "total_qty", "total_revenue", "margin_pct",
			"status", "quotation", "owner", "modified"],
		order_by="creation desc", start=cint(start), page_length=cint(page_length) or 20)
	names = [r.name for r in rows]
	lines = {}
	if names:
		for l in frappe.get_all("Quotation Builder Line", filters={"parent": ["in", names], "parenttype": BID},
				fields=["parent", "margin_pct", "line_total"]):
			lines.setdefault(l.parent, []).append(l)
	for r in rows:
		r.skus = len(lines.get(r.name, []))
		r.target_margin = _target_margin(lines.get(r.name, []))
		r.owner_name = frappe.utils.get_fullname(r.owner)
	total = frappe.get_list(BID, filters=filters, or_filters=or_filters, fields=["count(name) as n"])[0].n

	month_start = getdate(nowdate()).replace(day=1)
	approved = frappe.get_list(BID, filters={"status": "Approved", "approved_on": [">=", month_start]},
		fields=["total_revenue", "total_profit"])
	rev = sum(flt(a.total_revenue) for a in approved)
	kpis = {
		"drafts": frappe.db.count(BID, {"status": "Draft"}) if frappe.has_permission(BID, "read") else 0,
		"pending": frappe.db.count(BID, {"status": "Pending Approval"}) if frappe.has_permission(BID, "read") else 0,
		"approved_count": len(approved),
		"approved_value": rev,
		"approved_margin": (sum(flt(a.total_profit) for a in approved) / rev * 100) if rev else 0,
	}
	return {"rows": rows, "counts": counts, "kpis": kpis, "total": total}


@frappe.whitelist()
def get_bid(name):
	return _bid_dict(_load(name))


@frappe.whitelist()
def customer_email(customer):
	if not customer:
		return None
	c = frappe.db.get_value("Customer", customer, ["customer_primary_contact", "email_id"], as_dict=True)
	if not c:
		return None
	if c.customer_primary_contact:
		e = frappe.db.get_value("Contact", c.customer_primary_contact, "email_id")
		if e:
			return e
	if c.email_id:
		return c.email_id
	rows = frappe.db.sql("""select c.email_id from `tabContact` c join `tabDynamic Link` dl on dl.parent = c.name
		and dl.parenttype = 'Contact' where dl.link_doctype = 'Customer' and dl.link_name = %s and ifnull(c.email_id, '') != ''
		order by c.is_primary_contact desc, c.modified desc limit 1""", customer)
	return rows[0][0] if rows else None


@frappe.whitelist()
def new_bid(customer=None):
	"""A Draft with defaults and no lines. Not inserted until the first Save (customer is required)."""
	if not frappe.has_permission(BID, "create"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	s = get_settings()
	today = nowdate()
	return {
		"name": None, "__islocal": 1, "status": "Draft", "customer": customer, "customer_name": None,
		"contact_email": customer_email(customer) if customer else None,
		"transaction_date": today, "valid_till": str(add_days(today, cint(s.validity_days) or 30)),
		"terms": s.default_terms, "project_freight": 0, "internal_notes": "", "lines": [],
		"is_owner": True, "can_write": True, "owner_name": frappe.utils.get_fullname(frappe.session.user),
	}


@frappe.whitelist()
def new_line(material=None):
	return _new_line(get_settings(), material)


@frappe.whitelist()
def save_bid(doc):
	data = frappe.parse_json(doc) if isinstance(doc, str) else doc
	name = data.get("name")
	if name and frappe.db.exists(BID, name):
		frappe.db.get_value(BID, name, "status", for_update=True)
		bid = frappe.get_doc(BID, name)
		if bid.status not in EDITABLE:
			_not_allowed(bid.status)
		bid.check_permission("write")
		_apply_inputs(bid, data)
		bid.save()
	else:
		if not frappe.has_permission(BID, "create"):
			frappe.throw(_("Not permitted"), frappe.PermissionError)
		bid = frappe.new_doc(BID)
		bid.status = "Draft"
		_apply_inputs(bid, data)
		bid.insert()
	return _bid_dict(bid)


@frappe.whitelist()
def submit_bid(name):
	bid = _load(name, for_update=True)
	if bid.status not in EDITABLE:
		_not_allowed(bid.status)
	roles = _roles()
	if not (bid.owner == frappe.session.user or roles & {"Sales User", "Sales Manager", "System Manager"}
			or frappe.session.user == "Administrator"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	s = get_settings()
	calculate(bid, s)
	if not bid.lines:
		frappe.throw(_("Add at least one SKU line."))
	bad = [l for l in bid.lines if l.line_status != "Ready"]
	if bad:
		frappe.throw(_("Fix {0} SKU line(s) first: {1}").format(len(bad),
			"; ".join(f"{l.sku_label}: {l.line_status}" for l in bad)))
	bid.status = "Pending Approval"
	bid.submitted_by = frappe.session.user
	bid.submitted_on = now_datetime()
	bid.rejection_reason = None
	_recalc_save(bid, s)
	_notify_approvers(bid, s)
	return _bid_dict(bid, s)


@frappe.whitelist()
def recall_bid(name):
	bid = _load(name, for_update=True)
	if bid.status != "Pending Approval":
		_not_allowed(bid.status)
	if bid.owner != frappe.session.user and not _is_sysman():
		frappe.throw(_("Only the bid owner can recall it."), frappe.PermissionError)
	bid.status = "Draft"
	bid.save(ignore_permissions=True)
	return _bid_dict(bid)


@frappe.whitelist()
def approve_bid(name):
	s = get_settings()
	if not is_approver(s):
		frappe.throw(_("You are not permitted to approve bids."), frappe.PermissionError)
	bid = _load(name, for_update=True)   # row lock: a second approver waits here, then sees Approved
	if bid.status != "Pending Approval":
		_not_allowed(bid.status)
	if bid.submitted_by == frappe.session.user and not _is_sysman():
		frappe.throw(_("You cannot approve a bid you submitted."), frappe.PermissionError)
	if bid.quotation:
		frappe.throw(_("This bid already has Quotation {0}.").format(bid.quotation))

	calculate(bid, s)
	if not bid.lines or any(l.line_status != "Ready" for l in bid.lines):
		frappe.throw(_("Every SKU line must be Ready before approval."))
	if not s.company:
		frappe.throw(_("Set the Company in Quotation Builder Settings."))

	q = _make_quotation(bid, s)
	if abs(flt(q.grand_total, 2) - flt(bid.total_revenue, 2)) > 0.005:
		frappe.throw(_("Quotation total does not match the bid. Contact the administrator."))

	bid.status = "Approved"
	bid.quotation = q.name
	bid.approved_by = frappe.session.user
	bid.approved_on = now_datetime()
	_recalc_save(bid, s)
	_notify_owner(bid, _("Bid {0} was approved — Quotation {1}").format(bid.name, q.name))
	return {"bid": _bid_dict(bid, s), "quotation": q.name}


def _make_quotation(bid, s):
	mats = active_materials(s)
	terms = "\n".join(t for t in [(bid.terms or "").strip(), (s.footer_note or "").strip()] if t)
	q = frappe.new_doc("Quotation")
	q.update({
		"company": s.company,
		"quotation_to": "Customer",
		"party_name": bid.customer,
		"transaction_date": bid.transaction_date,
		"valid_till": bid.valid_till,
		"currency": frappe.db.get_value("Company", s.company, "default_currency") or "USD",
		"selling_price_list": "Standard Selling",
		"ignore_pricing_rule": 1,
		"terms": terms,
		"contact_email": bid.contact_email,
		"quotation_builder": bid.name,
		"taxes_and_charges": "",
	})
	for l in bid.lines:
		m = mats[l.material]
		desc = m.customer_label or frappe.db.get_value("Item", l.item, "item_name") or l.item
		q.append("items", {
			"item_code": l.item, "item_name": desc, "description": desc, "qty": cint(l.qty),
			"uom": "Unit", "stock_uom": frappe.db.get_value("Item", l.item, "stock_uom") or "Unit",
			"conversion_factor": 1, "price_list_rate": l.unit_price, "rate": l.unit_price,
			"discount_percentage": 0, "discount_amount": 0, "qb_size": _size(l.fill_grams), "qb_line": l.name,
		})
	# The bid approval IS the price approval: pass the Quotation discount-approval gate (quotation_approval.py)
	# at whatever level it asks for, so COD / past-due customers do not block submit.
	from cannabis_management.overrides import quotation_approval as qa
	q.flags.ignore_permissions = True
	q.run_method("set_missing_values")
	q.run_method("calculate_taxes_and_totals")
	level = qa._required_level(q, 0.0) or ""
	q.custom_approval_status = "Approved"
	q.custom_approved_level = level
	q.custom_approved_discount = 0
	q.custom_approved_by = frappe.session.user
	q.custom_approved_on = now_datetime()
	# keep our rate even if set_missing_values pulled an Item Price
	for it, l in zip(q.items, bid.lines):
		it.price_list_rate = l.unit_price
		it.rate = l.unit_price
		it.discount_percentage = 0
		it.discount_amount = 0
		it.uom = "Unit"
		it.conversion_factor = 1
	q.insert(ignore_permissions=True)
	q.submit()
	return q


@frappe.whitelist()
def reject_bid(name, reason=None):
	s = get_settings()
	if not is_approver(s):
		frappe.throw(_("You are not permitted to reject bids."), frappe.PermissionError)
	if not reason or not str(reason).strip():
		frappe.throw(_("A rejection reason is required."))
	bid = _load(name, for_update=True)
	if bid.status != "Pending Approval":
		_not_allowed(bid.status)
	bid.status = "Rejected"
	bid.rejection_reason = str(reason).strip()
	bid.save(ignore_permissions=True)
	bid.add_comment("Comment", _("Rejected: {0}").format(frappe.utils.escape_html(bid.rejection_reason)))
	_notify_owner(bid, _("Bid {0} was rejected: {1}").format(bid.name, bid.rejection_reason))
	return _bid_dict(bid, s)


@frappe.whitelist()
def cancel_bid(name):
	s = get_settings()
	if not is_approver(s):
		frappe.throw(_("You are not permitted to cancel bids."), frappe.PermissionError)
	bid = _load(name, for_update=True)
	if bid.status != "Approved":
		_not_allowed(bid.status)
	if bid.quotation and frappe.db.get_value("Quotation", bid.quotation, "docstatus") == 1:
		so = frappe.db.get_value("Sales Order Item", {"prevdoc_docname": bid.quotation, "docstatus": ["<", 2]}, "parent")
		if so:
			frappe.msgprint(_("Quotation {0} is already on Sales Order {1}, so it was left as is.").format(bid.quotation, so))
		else:
			q = frappe.get_doc("Quotation", bid.quotation)
			q.flags.ignore_permissions = True
			q.cancel()
	bid.status = "Cancelled"
	bid.flags.qb_status_change = True
	bid.save(ignore_permissions=True)
	return _bid_dict(bid, s)


@frappe.whitelist()
def duplicate_bid(name):
	src = _load(name)
	if not frappe.has_permission(BID, "create"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	s = get_settings()
	today = nowdate()
	bid = frappe.new_doc(BID)
	bid.update({"customer": src.customer, "contact_email": src.contact_email, "transaction_date": today,
		"valid_till": add_days(today, cint(s.validity_days) or 30), "terms": src.terms,
		"project_freight": src.project_freight, "internal_notes": src.internal_notes, "status": "Draft"})
	for l in src.lines[:MAX_LINES]:
		bid.append("lines", {f: l.get(f) for f in LINE_INPUTS})
	bid.insert()
	bid.add_comment("Comment", _("Duplicated from {0}").format(src.name))
	return _bid_dict(bid, s)


@frappe.whitelist()
def delete_bid(name):
	bid = _load(name, for_update=True)
	if bid.status != "Draft":
		_not_allowed(bid.status)
	bid.check_permission("delete")
	frappe.delete_doc(BID, bid.name)
	return "ok"


@frappe.whitelist()
def preview_customer_view(name):
	bid = _load(name)
	s = get_settings()
	mats = active_materials(s)
	out = []
	for l in bid.lines:
		m = mats.get(l.material)
		out.append({"sku": l.sku_label, "description": (m.customer_label if m and m.customer_label else
			(frappe.db.get_value("Item", l.item, "item_name") if l.item else l.material)),
			"size": _size(l.fill_grams), "qty": cint(l.qty), "unit_price": flt(l.unit_price), "line_total": flt(l.line_total)})
	return out


@frappe.whitelist()
def save_settings(doc):
	s = get_settings()
	if not is_approver(s):
		frappe.throw(_("Only the approver role or System Manager can change Settings."), frappe.PermissionError)
	data = frappe.parse_json(doc) if isinstance(doc, str) else doc
	mats = data.get("materials") or []
	seen = set()
	for i, m in enumerate(mats, 1):
		nm = (m.get("material_name") or "").strip()
		if not nm:
			frappe.throw(_("Materials row {0}: enter a material name.").format(i))
		if nm.lower() in seen:
			frappe.throw(_("Material {0} is listed twice.").format(nm))
		seen.add(nm.lower())
		if not m.get("item"):
			frappe.throw(_("Material {0}: select the Quotation Item.").format(nm))
		if m.get("product_type") not in ("Bucket", "Vape"):
			frappe.throw(_("Material {0}: product type must be Bucket or Vape.").format(nm))
		if flt(m.get("cost_per_gram")) < 0:
			frappe.throw(_("Material {0}: cost / g cannot be negative.").format(nm))
		if not 0 <= flt(m.get("eligible_fraction")) <= 1:
			frappe.throw(_("Material {0}: eligible fraction must be 0 to 1.").format(nm))
		m["material_name"] = nm

	new_names = {m["material_name"] for m in mats}
	removed = {m.material_name for m in s.materials} - new_names
	if removed:
		used = frappe.db.sql("""select distinct l.material from `tabQuotation Builder Line` l join `tabQuotation Builder Bid` b
			on b.name = l.parent where b.status in ('Draft', 'Pending Approval', 'Rejected') and l.material in %s""",
			(tuple(removed),))
		if used:
			frappe.throw(_("Material is used in open bids. Mark it Inactive instead.") + f" ({', '.join(u[0] for u in used)})")

	skip = {"name", "doctype", "owner", "creation", "modified", "modified_by", "idx", "docstatus", "materials"}
	meta = frappe.get_meta(SETTINGS)
	for df in meta.fields:
		if df.fieldname in data and df.fieldname not in skip and df.fieldtype not in ("Section Break", "Column Break", "Table"):
			s.set(df.fieldname, data.get(df.fieldname))
	s.set("materials", [])
	fields = [df.fieldname for df in frappe.get_meta("Quotation Builder Material").fields]
	for m in mats:
		s.append("materials", {f: m.get(f) for f in fields})
	s.flags.ignore_permissions = True
	s.save()
	return s.as_dict(convert_dates_to_str=True)


# --------------------------------------------------------------------------------------------- install

def install():
	"""after_migrate: custom fields on Quotation / Quotation Item, the print format, Settings defaults."""
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
	if not frappe.db.exists("DocType", BID):
		return
	create_custom_fields({
		"Quotation": [
			{"fieldname": "quotation_builder", "fieldtype": "Link", "options": BID, "label": "Quotation Builder",
			 "read_only": 1, "print_hide": 1, "no_copy": 1, "insert_after": "order_type"},
		],
		"Quotation Item": [
			{"fieldname": "qb_size", "fieldtype": "Data", "label": "Size", "read_only": 1, "insert_after": "item_name"},
			{"fieldname": "qb_line", "fieldtype": "Data", "label": "Builder Line", "hidden": 1, "read_only": 1,
			 "no_copy": 1, "print_hide": 1, "insert_after": "qb_size"},
		],
	}, ignore_validate=True)
	install_print_format()
	s = get_settings()
	if not s.company:
		for df in frappe.get_meta(SETTINGS).fields:
			if df.default is not None and df.fieldtype not in ("Section Break", "Column Break", "Table"):
				s.set(df.fieldname, df.default)
		s.flags.ignore_permissions = True
		s.flags.ignore_mandatory = True
		s.save()
	frappe.db.commit()


PRINT_HTML = r"""
<style>
.wlq { font-family: -apple-system, "Helvetica Neue", Arial, sans-serif; color: #1d1d1f; font-size: 12px; }
.wlq .t1 { font-size: 22px; font-weight: 700; letter-spacing: .02em; margin: 6px 0 0; }
.wlq .t2 { font-size: 13px; font-style: italic; color: #555; margin-bottom: 16px; }
.wlq .info { width: 100%; border-collapse: collapse; margin-bottom: 18px; }
.wlq .info td { padding: 6px 8px; border: 1px solid #ddd; vertical-align: top; }
.wlq .info .k { color: #666; font-size: 11px; width: 14%; background: #fafafa; }
.wlq table.items { width: 100%; border-collapse: collapse; }
.wlq table.items th { background: #1d1d1f; color: #fff; font-weight: 600; padding: 7px 8px; text-align: left; font-size: 11px; }
.wlq table.items td { padding: 7px 8px; border-bottom: 1px solid #e5e5e5; }
.wlq .r { text-align: right; }
.wlq .total td { font-weight: 700; font-size: 14px; border-top: 2px solid #1d1d1f; border-bottom: 0; }
.wlq .terms { margin-top: 22px; }
.wlq .terms h4 { font-size: 12px; margin: 0 0 4px; }
.wlq .foot { margin-top: 36px; text-align: center; font-size: 10px; letter-spacing: .14em; font-style: italic; color: #777; }
</style>
<div class="wlq">
  <div class="t1">PROJECT QUOTE</div>
  <div class="t2">White-Label Manufacturing</div>
  <table class="info"><tr>
    <td class="k">Client</td><td>{{ doc.customer_name or doc.party_name }}</td>
    <td class="k">Quote No.</td><td>{{ doc.name }}</td>
  </tr><tr>
    <td class="k">Date</td><td>{{ frappe.utils.formatdate(doc.transaction_date) }}</td>
    <td class="k">Valid Till</td><td>{{ frappe.utils.formatdate(doc.valid_till) if doc.valid_till else "" }}</td>
  </tr></table>
  <table class="items">
    <thead><tr><th>SKU</th><th>Description</th><th>Size</th><th class="r">Qty</th><th class="r">Unit Price</th><th class="r">Line Total</th></tr></thead>
    <tbody>
    {% for it in doc.items %}
      <tr><td>SKU {{ loop.index }}</td><td>{{ it.description or it.item_name }}</td><td>{{ it.qb_size or "" }}</td>
      <td class="r">{{ "{:,}".format(it.qty|int) }}</td>
      <td class="r">{{ frappe.utils.fmt_money(it.rate, 2, doc.currency) }}</td>
      <td class="r">{{ frappe.utils.fmt_money(it.amount, 2, doc.currency) }}</td></tr>
    {% endfor %}
    <tr class="total"><td colspan="5" class="r">Total</td><td class="r">{{ frappe.utils.fmt_money(doc.grand_total, 2, doc.currency) }}</td></tr>
    </tbody>
  </table>
  {% if doc.terms %}<div class="terms"><h4>Terms</h4>{{ (doc.terms or "") | e | replace("\n", "<br>") }}</div>{% endif %}
  <div class="foot">MOTLEY TERPZ &bull; WHITE-LABEL PROJECTS</div>
</div>
"""


def install_print_format():
	name = "White Label Quote"
	pf = frappe.get_doc("Print Format", name) if frappe.db.exists("Print Format", name) else frappe.new_doc("Print Format")
	pf.update({"name": name, "doc_type": "Quotation", "module": "Cannabis Management", "standard": "No",
		"custom_format": 1, "print_format_type": "Jinja", "html": PRINT_HTML, "disabled": 0})
	if pf.is_new():
		pf.flags.ignore_permissions = True
		pf.insert()
	else:
		pf.save(ignore_permissions=True)


SEED = [
	("Cold Cure Tier 1", "Bucket", 8.00, 1, "Tier 1 cold cure buckets"),
	("Cold Cure Tier 2", "Bucket", 7.00, 1, "Tier 2 cold cure buckets"),
	("Cold Cure Tier 3", "Bucket", 6.00, 1, "Tier 3 cold cure buckets"),
	("LLR Tier 1", "Vape", 4.00, 0, "Tier 1 live liquid resin vapes"),
	("LLR Tier 2", "Vape", 3.50, 0, "Tier 2 live liquid resin vapes"),
	("Vape-Ready Rosin Tier 1", "Vape", 8.00, 1, "Tier 1 vape-ready rosin vapes"),
	("Vape-Ready Rosin Tier 2", "Vape", 7.00, 1, "Tier 2 vape-ready rosin vapes"),
	("Vape-Ready Rosin Tier 3", "Vape", 6.00, 1, "Tier 3 vape-ready rosin vapes"),
	("Distillate", "Vape", 0.80, 0, "Distillate vapes"),
]


def seed_materials():
	"""One-off: Item Group White Label + one non-stock Item per Excel Materials row, linked in Settings."""
	if not frappe.db.exists("Item Group", "White Label"):
		frappe.get_doc({"doctype": "Item Group", "item_group_name": "White Label", "parent_item_group": "All Item Groups",
			"is_group": 0}).insert(ignore_permissions=True)
	s = get_settings()
	have = {m.material_name for m in s.materials}
	for nm, ptype, cost, elig, label in SEED:
		if nm in have:
			continue
		item_name = f"White Label - {nm}"
		item = frappe.db.get_value("Item", {"item_name": item_name, "item_group": "White Label"}, "name")
		if not item:
			it = frappe.get_doc({"doctype": "Item", "item_name": item_name, "item_group": "White Label",
				"stock_uom": "Unit", "is_stock_item": 0, "include_item_in_manufacturing": 0, "is_sales_item": 1,
				"is_purchase_item": 0, "description": label})
			it.insert(ignore_permissions=True)
			item = it.name
		s.append("materials", {"material_name": nm, "product_type": ptype, "item": item, "customer_label": label,
			"cost_per_gram": cost, "eligible_fraction": elig, "active": 1})
	s.flags.ignore_permissions = True
	s.save()
	frappe.db.commit()
	return [(m.material_name, m.item) for m in s.materials]
