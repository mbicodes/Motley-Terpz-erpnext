# Copyright (c) 2026, alltechvirtual.com and contributors
"""Quick Purchase Order: one desk page where any desk user requests a purchase and follows it.

Each request is saved as a draft Purchase Order with approval status Pending. A System
Manager approves (the order is submitted) or rejects it with a reason on the same page.
Every method checks the session user itself; the company, accounts and cost center always
come from Quick PO Settings, and ignore_permissions is used only on the Supplier, Item,
Purchase Order and File of a request.
Spec: "Quick Purchase Order: development spec", M.Huzaifa, Dec 22 2026.
"""

import frappe
from frappe import _
from frappe.utils import (
	add_days, cint, cstr, escape_html, flt, fmt_money, get_fullname, get_url, getdate, now_datetime,
	nowdate,
)

APPROVER = "System Manager"
SETTINGS = "Quick PO Settings"
MAX_FILE_BYTES = 10 * 1024 * 1024
FILE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp", "heic", "heif", "pdf"}
MAX_LINES = 50
PAGE_SIZE = 20
MAX_NOTE = 500
STATUSES = ("Pending", "Approved", "Rejected")
_PATH = "cannabis_management.cannabis_management.page.quick_purchase_order.quick_purchase_order."
NOTIFY_NEW = _PATH + "notify_new"
NOTIFY_DECISION = _PATH + "notify_decision"
PAGE_URL = "/app/quick-purchase-order"


# ── shared helpers ───────────────────────────────────────────────────────────


def _check_user():
	"""Enabled desk (System) users only. Page roles alone do not protect a method."""
	user = frappe.session.user
	if user == "Guest" or frappe.get_cached_value("User", user, "user_type") != "System User" or not cint(
		frappe.get_cached_value("User", user, "enabled")
	):
		frappe.throw(_("You are not permitted to use this page."), frappe.PermissionError)


def _settings():
	_check_user()
	settings = frappe.get_cached_doc(SETTINGS)
	if not settings.company or not settings.cost_center or not settings.default_warehouse:
		frappe.throw(_("Quick PO is not set up. Contact finance."))
	return settings


def _is_approver():
	return APPROVER in frappe.get_roles()


def _group_tree(group):
	"""The item group and all its sub-groups."""
	bounds = frappe.db.get_value("Item Group", group, ["lft", "rgt"]) if group else None
	if not bounds:
		return set()
	return set(
		frappe.get_all(
			"Item Group", filters={"lft": [">=", bounds[0]], "rgt": ["<=", bounds[1]]}, pluck="name"
		)
	)


def _project_groups(settings):
	if not hasattr(frappe.local, "qpo_project_groups"):
		frappe.local.qpo_project_groups = _group_tree(settings.project_item_group)
	return frappe.local.qpo_project_groups


def _warehouses(settings):
	names = [r.warehouse for r in settings.warehouses]
	if settings.default_warehouse and settings.default_warehouse not in names:
		names.insert(0, settings.default_warehouse)
	return names


def _last_rates(company, item_codes, supplier=None):
	"""Latest submitted purchase order rate per item for the company."""
	if not item_codes:
		return {}
	cond = "and po.supplier = %(supplier)s" if supplier else ""
	rows = frappe.db.sql(
		f"""select poi.item_code, poi.rate
		from `tabPurchase Order Item` poi
		join `tabPurchase Order` po on po.name = poi.parent
		where po.docstatus = 1 and po.company = %(company)s and poi.item_code in %(items)s {cond}
		order by po.transaction_date desc, po.creation desc""",
		{"company": company, "items": tuple(item_codes), "supplier": supplier},
		as_dict=True,
	)
	out = {}
	for r in rows:
		out.setdefault(r.item_code, flt(r.rate))
	return out


def _like(txt):
	txt = cstr(txt).strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
	return f"%{txt}%"


def _scope(settings, alias="po"):
	"""SQL condition and values for the orders the viewer may see."""
	cond = f"{alias}.custom_quick_po = 1 and {alias}.company = %(company)s"
	values = {"company": settings.company, "user": frappe.session.user}
	if not _is_approver():
		cond += f" and {alias}.custom_quick_po_user = %(user)s"
	return cond, values


def _get_visible(name, settings):
	"""A Quick PO order the viewer may see, or a PermissionError."""
	po = frappe.db.get_value(
		"Purchase Order",
		{"name": cstr(name), "custom_quick_po": 1, "company": settings.company},
		["name", "custom_quick_po_user", "docstatus"],
		as_dict=True,
	)
	if not po or (po.custom_quick_po_user != frappe.session.user and not _is_approver()):
		frappe.throw(_("You cannot open this order."), frappe.PermissionError)
	return po


# ── read methods ─────────────────────────────────────────────────────────────


@frappe.whitelist()
def get_context():
	settings = _settings()
	company = settings.company
	suppliers = frappe.get_all(
		"Supplier",
		filters={"disabled": 0, "custom_hide_from_quick_po": 0},
		fields=[
			"name",
			"supplier_name",
			"custom_quick_po_often_used as often",
			"custom_quick_po_order_no_required as order_no_required",
		],
		order_by="name asc",
		limit_page_length=0,
	)
	projects = frappe.get_all(
		"Project",
		filters={"company": company, "status": "Open"},
		fields=["name", "project_name"],
		order_by="creation desc",
		limit_page_length=0,
	)
	payment_methods = frappe.get_all(
		"Mode of Payment", filters={"enabled": 1}, pluck="name", order_by="name asc"
	)
	cond, values = _scope(settings)
	pending = frappe.db.sql(
		f"""select count(*) from `tabPurchase Order` po
		where {cond} and po.docstatus = 0 and po.custom_approval_status = 'Pending'""",
		values,
	)[0][0]
	return {
		"company": company,
		"currency": frappe.get_cached_value("Company", company, "default_currency"),
		"suppliers": suppliers,
		"warehouses": _warehouses(settings),
		"default_warehouse": settings.default_warehouse,
		"payment_methods": payment_methods,
		"projects": projects,
		"today": nowdate(),
		"arriving_by": add_days(nowdate(), 3),
		"allow_new_supplier": cint(settings.allow_new_supplier),
		"shipping_ready": bool(settings.shipping_account),
		"sales_tax_ready": bool(settings.sales_tax_account),
		"can_approve": _is_approver(),
		"pending_count": cint(pending),
		"user": frappe.session.user,
	}


@frappe.whitelist()
def search_items(txt=None, supplier=None, start=0):
	"""20 enabled purchase items per call. Items bought from the supplier come first."""
	settings = _settings()
	txt = cstr(txt).strip()
	start = max(cint(start), 0)
	supplier = cstr(supplier).strip()
	values = {
		"company": settings.company,
		"supplier": supplier,
		"start": start,
		"size": PAGE_SIZE + 1,
	}
	cond = ""
	order = ""
	bought = (
		"""exists (select 1 from `tabPurchase Order Item` poi
			join `tabPurchase Order` po on po.name = poi.parent
			where poi.item_code = i.name and po.docstatus = 1 and po.company = %(company)s
				and po.supplier = %(supplier)s)"""
		if supplier
		else "(1 = 0)"
	)
	if txt:
		values.update(q=_like(txt), begin=_like(txt)[1:], exact=txt)
		cond = " and (i.name like %(q)s or i.item_name like %(q)s)"
		order = (
			"(lower(i.item_name) = lower(%(exact)s) or lower(i.name) = lower(%(exact)s)) desc, "
			f"{bought} desc, (i.item_name like %(begin)s) desc, "
		)
	else:
		order = f"{bought} desc, "
	rows = frappe.db.sql(
		f"""select i.name as item_code, i.item_name, i.item_group, i.stock_uom, i.is_stock_item,
			i.last_purchase_rate, {bought} as bought
		from `tabItem` i
		where i.disabled = 0 and i.is_purchase_item = 1 and i.has_variants = 0 {cond}
		order by {order} i.item_name asc, i.name asc
		limit %(start)s, %(size)s""",
		values,
		as_dict=True,
	)
	has_more = len(rows) > PAGE_SIZE
	rows = rows[:PAGE_SIZE]
	rates = _last_rates(settings.company, [r.item_code for r in rows])
	project_groups = _project_groups(settings)
	exact = False
	if txt:
		exact = bool(
			frappe.db.sql(
				"""select 1 from `tabItem` where lower(name) = lower(%(t)s)
				or lower(trim(item_name)) = lower(%(t)s) limit 1""",
				{"t": " ".join(txt.split())},
			)
		)
	items = []
	for r in rows:
		items.append(
			{
				"item_code": r.item_code,
				"item_name": r.item_name,
				"item_group": r.item_group,
				"stock_uom": r.stock_uom,
				"is_stock_item": cint(r.is_stock_item),
				"needs_project": r.item_group in project_groups,
				"bought": cint(r.bought),
				"last_rate": rates.get(r.item_code) or flt(r.last_purchase_rate),
			}
		)
	return {"items": items, "has_more": has_more, "exact": exact}


@frappe.whitelist()
def get_buy_again(supplier=None):
	settings = _settings()
	supplier = cstr(supplier).strip()
	if not supplier or not frappe.db.exists("Supplier", supplier):
		return []
	rows = frappe.db.sql(
		"""select poi.item_code, poi.item_name, poi.rate, poi.stock_uom, poi.item_group,
			poi.custom_quick_po_type
		from `tabPurchase Order Item` poi
		join `tabPurchase Order` po on po.name = poi.parent
		where po.docstatus = 1 and po.company = %(company)s and po.supplier = %(supplier)s
		order by po.transaction_date desc, po.creation desc, poi.idx asc
		limit 200""",
		{"company": settings.company, "supplier": supplier},
		as_dict=True,
	)
	out, seen = [], set()
	for r in rows:
		if r.item_code in seen:
			continue
		seen.add(r.item_code)
		line = _line_for_form(r, settings)
		if not line:
			continue
		out.append(line)
		if len(out) == 6:
			break
	return out


def _line_for_form(row, settings):
	"""A Purchase Order Item as a line of the form. None if the item can no longer be ordered."""
	item = frappe.db.get_value(
		"Item",
		row.item_code,
		["name", "item_name", "item_group", "stock_uom", "is_stock_item", "disabled",
			"is_purchase_item", "has_variants"],
		as_dict=True,
	)
	if not item or item.disabled or item.has_variants or not item.is_purchase_item:
		return None
	return {
		"item_code": item.name,
		"text": cstr(item.item_name),
		"item_group": item.item_group,
		"is_stock_item": cint(item.is_stock_item),
		"needs_project": item.item_group in _project_groups(settings),
		"type": cstr(row.get("custom_quick_po_type")),
		"rate": flt(row.rate, 3),
		"qty": flt(row.get("qty")) or 1,
		"uom": item.stock_uom,
	}


def _status_label(r):
	if r.docstatus == 0:
		return r.custom_approval_status or "Pending"
	if r.docstatus == 2:
		return "Cancelled"
	if r.status == "Closed":
		return "Closed"
	if flt(r.per_received) >= 100:
		return "Received"
	if flt(r.per_received) > 0:
		return "Partly received"
	return "On the way"


def _status_cond(status):
	if status == "Pending":
		return " and po.docstatus = 0 and po.custom_approval_status = 'Pending'"
	if status == "Approved":
		return " and po.docstatus in (1, 2)"
	if status == "Rejected":
		return " and po.docstatus = 0 and po.custom_approval_status = 'Rejected'"
	return " and (po.docstatus in (1, 2) or po.custom_approval_status in ('Pending', 'Rejected'))"


@frappe.whitelist()
def get_orders(search=None, status=None, start=0):
	settings = _settings()
	start = max(cint(start), 0)
	approver = _is_approver()
	cond, values = _scope(settings)
	values.update(start=start, size=PAGE_SIZE + 1)

	cards = {}
	for key in ("All", "Pending", "Approved", "Rejected"):
		count, total = frappe.db.sql(
			f"""select count(*), coalesce(sum(po.grand_total), 0) from `tabPurchase Order` po
			where {cond} {_status_cond(key)}""",
			values,
		)[0]
		cards[key] = {"count": cint(count), "total": flt(total)}

	where = cond + _status_cond(cstr(status) if status in STATUSES else "")
	if cstr(search).strip():
		values["q"] = _like(search)
		where += """ and (po.name like %(q)s or po.supplier like %(q)s or po.supplier_name like %(q)s
			or po.order_confirmation_no like %(q)s
			or exists (select 1 from `tabPurchase Order Item` i where i.parent = po.name
				and (i.item_name like %(q)s or i.item_code like %(q)s))"""
		if approver:
			where += """ or po.custom_quick_po_user like %(q)s
				or exists (select 1 from `tabUser` u where u.name = po.custom_quick_po_user
					and u.full_name like %(q)s)"""
		where += ")"
	rows = frappe.db.sql(
		f"""select po.name, po.supplier, po.supplier_name, po.transaction_date, po.schedule_date,
			po.order_confirmation_no, po.grand_total, po.currency, po.docstatus, po.status,
			po.per_received, po.custom_approval_status, po.custom_rejection_reason,
			po.custom_quick_po_user, po.modified
		from `tabPurchase Order` po
		where {where}
		order by po.creation desc
		limit %(start)s, %(size)s""",
		values,
		as_dict=True,
	)
	has_more = len(rows) > PAGE_SIZE
	rows = rows[:PAGE_SIZE]
	lines = {}
	if rows:
		for i in frappe.db.sql(
			"""select parent, item_name, qty, stock_uom from `tabPurchase Order Item`
			where parent in %(names)s order by idx""",
			{"names": tuple(r.name for r in rows)},
			as_dict=True,
		):
			lines.setdefault(i.parent, []).append({"text": i.item_name, "qty": flt(i.qty), "uom": i.stock_uom})
	needs_no = {}
	for r in rows:
		if r.supplier not in needs_no:
			needs_no[r.supplier] = cint(
				frappe.db.get_value("Supplier", r.supplier, "custom_quick_po_order_no_required")
			)
	standard = _standard_form_reasons(
		[r.name for r in rows if approver and _receivable(r)], settings
	)
	out = []
	for r in rows:
		mine = r.custom_quick_po_user == frappe.session.user
		approval = "Approved" if r.docstatus in (1, 2) else (r.custom_approval_status or "Pending")
		out.append(
			{
				"name": r.name,
				"supplier": r.supplier,
				"supplier_name": r.supplier_name,
				"date": r.transaction_date,
				"arriving_by": r.schedule_date,
				"order_no": r.order_confirmation_no,
				"grand_total": flt(r.grand_total),
				"currency": r.currency,
				"approval": approval,
				"status": _status_label(r),
				"reason": r.custom_rejection_reason if approval == "Rejected" else None,
				"requester": get_fullname(r.custom_quick_po_user) if r.custom_quick_po_user else "",
				"mine": mine,
				"can_decide": approver and r.docstatus == 0 and approval == "Pending",
				"can_add_no": bool(mine and r.docstatus == 1 and not r.order_confirmation_no
					and needs_no.get(r.supplier)),
				"can_receive": bool(approver and _receivable(r) and r.name not in standard),
				"receive_in_erp": bool(approver and _receivable(r) and r.name in standard),
				"modified": cstr(r.modified),
				"lines": lines.get(r.name, []),
			}
		)
	return {"orders": out, "has_more": has_more, "cards": cards}


@frappe.whitelist()
def get_order_details(name=None):
	settings = _settings()
	_get_visible(name, settings)
	po = frappe.get_doc("Purchase Order", cstr(name))
	approval = "Approved" if po.docstatus in (1, 2) else (po.custom_approval_status or "Pending")
	receipt = frappe.db.get_value(
		"File",
		{"attached_to_doctype": "Purchase Order", "attached_to_name": po.name, "is_folder": 0},
		"file_name",
		order_by="creation asc",
	)
	approver = _is_approver()
	receivable = approver and _receivable(po)
	standard = _standard_form_reasons([po.name], settings).get(po.name) if receivable else None
	receipts = frappe.db.sql(
		"""select distinct pr.name, pr.posting_date, pr.docstatus from `tabPurchase Receipt` pr
		join `tabPurchase Receipt Item` pri on pri.parent = pr.name
		where pri.purchase_order = %s and pr.docstatus < 2 order by pr.creation""",
		po.name,
		as_dict=True,
	)
	return {
		"name": po.name,
		"supplier": po.supplier,
		"supplier_name": po.supplier_name,
		"date": po.transaction_date,
		"arriving_by": po.schedule_date,
		"warehouse": po.set_warehouse,
		"project": po.project,
		"order_no": po.order_confirmation_no,
		"payment": po.custom_mode_of_payment,
		"note": po.custom_quick_po_note,
		"grand_total": flt(po.grand_total),
		"approval": approval,
		"status": _status_label(po),
		"requester": get_fullname(po.custom_quick_po_user) if po.custom_quick_po_user else "",
		"decided_by": get_fullname(po.custom_approval_by) if po.custom_approval_by else "",
		"decided_on": cstr(po.custom_approval_on or ""),
		"reason": po.custom_rejection_reason if approval == "Rejected" else None,
		"receipt": receipt,
		"modified": cstr(po.modified),
		"can_decide": approver and po.docstatus == 0 and approval == "Pending",
		"can_receive": bool(receivable and not standard),
		"receive_in_erp": standard,
		"receipts": [{"name": x.name, "date": x.posting_date, "draft": x.docstatus == 0} for x in receipts],
		"mine": po.custom_quick_po_user == frappe.session.user,
		"lines": [
			{
				"name": i.name,
				"received_qty": flt(i.received_qty),
				"open_qty": flt(flt(i.qty) - flt(i.received_qty), i.precision("qty")),
				"item_code": i.item_code,
				"text": i.item_name,
				"type": i.custom_quick_po_type,
				"qty": flt(i.qty),
				"uom": i.uom,
				"rate": flt(i.rate),
				"amount": flt(i.amount),
			}
			for i in po.items
		],
		"charges": [{"label": t.description, "amount": flt(t.tax_amount)} for t in po.taxes],
	}


@frappe.whitelist()
def get_receipt(name=None):
	"""Send the order's receipt file to the requester or an approver."""
	settings = _settings()
	_get_visible(name, settings)
	f = frappe.db.get_value(
		"File",
		{"attached_to_doctype": "Purchase Order", "attached_to_name": cstr(name), "is_folder": 0},
		"name",
		order_by="creation asc",
	)
	if not f:
		frappe.throw(_("This order has no receipt."))
	doc = frappe.get_doc("File", f)
	frappe.local.response.filename = doc.file_name
	frappe.local.response.filecontent = doc.get_content()
	frappe.local.response.type = "download"


@frappe.whitelist()
def get_order_again(name=None):
	settings = _settings()
	po = frappe.db.get_value(
		"Purchase Order",
		{
			"name": cstr(name),
			"custom_quick_po": 1,
			"custom_quick_po_user": frappe.session.user,
			"company": settings.company,
		},
		["name", "supplier", "custom_approval_status", "docstatus", "custom_quick_po_note"],
		as_dict=True,
	)
	if not po:
		frappe.throw(_("You can only reorder your own orders."), frappe.PermissionError)
	items = frappe.get_all(
		"Purchase Order Item",
		filters={"parent": po.name, "parenttype": "Purchase Order"},
		fields=["item_code", "item_name", "qty", "rate", "stock_uom", "item_group", "custom_quick_po_type"],
		order_by="idx asc",
	)
	usable = frappe.db.get_value(
		"Supplier", po.supplier, ["disabled", "custom_hide_from_quick_po"], as_dict=True
	)
	ok = usable and not usable.disabled and not usable.custom_hide_from_quick_po
	rejected = po.docstatus == 0 and po.custom_approval_status == "Rejected"
	lines = [x for x in (_line_for_form(i, settings) for i in items) if x]
	return {
		"supplier": po.supplier if ok else None,
		"lines": lines,
		"skipped": len(items) - len(lines),
		"note": cstr(po.custom_quick_po_note) if rejected else "",
	}


# ── receipts ─────────────────────────────────────────────────────────────────


def _standard_form_reasons(names, settings):
	"""For each order name, why it must be received in the standard form (or no key)."""
	out = {}
	if not names:
		return out
	names = tuple(names)
	groups = _project_groups(settings)
	for r in frappe.db.sql(
		"""select poi.parent, poi.item_group, i.has_batch_no from `tabPurchase Order Item` poi
		left join `tabItem` i on i.name = poi.item_code
		where poi.parent in %(n)s and poi.received_qty < poi.qty""",
		{"n": names},
		as_dict=True,
	):
		if r.item_group in groups:
			out.setdefault(r.parent, _("It has a fresh frozen line, which needs METRC and weight details."))
		elif cint(r.has_batch_no):
			out.setdefault(r.parent, _("It has an item with batch tracking, so a batch must be chosen."))
	for (parent,) in frappe.db.sql(
		"""select distinct pri.purchase_order from `tabPurchase Receipt Item` pri
		join `tabPurchase Receipt` pr on pr.name = pri.parent
		where pri.purchase_order in %(n)s and pr.docstatus = 0""",
		{"n": names},
	):
		out[parent] = _("A draft Purchase Receipt already exists. Submit or delete it first.")
	return out


def _receivable(r):
	"""Approved, open, and still has quantities to receive."""
	return (
		r.docstatus == 1
		and r.status not in ("Closed", "On Hold", "Completed")
		and flt(r.per_received) < 100
	)


@frappe.whitelist(methods=["POST"])
def create_receipt(name, lines):
	"""Create and submit a Purchase Receipt for an approved Quick PO order. System Manager only."""
	from erpnext.buying.doctype.purchase_order.purchase_order import set_missing_values
	from frappe.model.mapper import get_mapped_doc

	_check_user()
	frappe.only_for(APPROVER)
	settings = _settings()
	# The lock makes a second click wait. The open quantity check then stops it.
	po = frappe.get_doc("Purchase Order", cstr(name), for_update=True)
	if (
		not po.custom_quick_po
		or po.company != settings.company
		or po.docstatus != 1
		or po.status in ("Closed", "On Hold")
	):
		frappe.throw(_("This order cannot be received here."))
	if _standard_form_reasons([po.name], settings).get(po.name):
		frappe.throw(_("Receive this order in ERPNext."))

	wanted = {}
	for line in frappe.parse_json(lines) or []:
		wanted[cstr(line.get("name"))] = line
	for item in po.items:
		line = wanted.get(item.name)
		if not line:
			continue
		prec = item.precision("qty")
		open_qty = flt(item.qty - item.received_qty, prec)
		if flt(line.get("open_qty"), prec) != open_qty:
			frappe.throw(_("This order has changed. Refresh and review it again."))
		qty = flt(line.get("qty"), prec)
		if qty < 0 or qty > open_qty:
			frappe.throw(_("You cannot receive more than the open quantity."))

	# Same mapping as ERPNext's make_purchase_receipt. Approvers have no Purchase Order
	# permission on Live, so map without the user's own permission check.
	def fill_missing(source, target):
		# get_party_details and item lookups check the user's own permission unless this is set.
		target.flags.ignore_permissions = True
		set_missing_values(source, target)

	def update_item(obj, target, source_parent):
		target.qty = flt(obj.qty) - flt(obj.received_qty)
		target.stock_qty = target.qty * flt(obj.conversion_factor)

	pr = get_mapped_doc(
		"Purchase Order",
		po.name,
		{
			"Purchase Order": {
				"doctype": "Purchase Receipt",
				"field_map": {"supplier_warehouse": "supplier_warehouse"},
				"validation": {"docstatus": ["=", 1]},
			},
			"Purchase Order Item": {
				"doctype": "Purchase Receipt Item",
				"field_map": {
					"name": "purchase_order_item",
					"parent": "purchase_order",
					"bom": "bom",
					"material_request": "material_request",
					"material_request_item": "material_request_item",
				},
				"postprocess": update_item,
				"condition": lambda d: abs(d.received_qty) < abs(d.qty) and d.delivered_by_supplier != 1,
			},
			"Purchase Taxes and Charges": {"doctype": "Purchase Taxes and Charges", "reset_value": True},
		},
		None,
		fill_missing,
		ignore_permissions=True,
	)
	keep = []
	for row in pr.items:
		qty = flt((wanted.get(row.purchase_order_item) or {}).get("qty"), row.precision("qty"))
		if qty > 0:
			row.qty = row.received_qty = qty
			row.stock_qty = row.received_stock_qty = qty * flt(row.conversion_factor)
			keep.append(row)
	if not keep:
		frappe.throw(_("Enter a quantity to receive."))
	pr.set("items", keep)
	for i, row in enumerate(pr.items, 1):
		row.idx = i
	if flt(po.per_received) > 0:
		# Shipping and sales tax are already on the first receipt.
		pr.set("taxes", [])
	pr.posting_date = nowdate()
	pr.set_posting_time = 1
	pr.run_method("calculate_taxes_and_totals")
	pr.flags.ignore_permissions = True
	pr.insert()
	pr.submit()
	po.reload()
	return {"receipt": pr.name, "status": _status_label(po)}


# ── create_order ─────────────────────────────────────────────────────────────


@frappe.whitelist(methods=["POST"])
def create_order(payload):
	settings = _settings()
	data = frappe._dict(frappe.parse_json(payload) or {})
	user = frappe.session.user

	request_id = cstr(data.request_id).strip()[:140]
	if not request_id:
		frappe.throw(_("Reload the page and try again."))
	done = _done(request_id, user)
	if done:
		return done

	validate_header(data, settings)
	supplier = get_or_create_supplier(data, settings)

	# Two requests for one supplier wait here, so both cannot pass the checks below.
	frappe.db.get_value("Supplier", supplier, "name", for_update=True)
	done = _done(request_id, user, for_update=True)
	if done:
		return done

	order_no = cstr(data.order_no).strip()[:140]
	check_order_no(settings.company, supplier, order_no)

	po = frappe.new_doc("Purchase Order")
	po.update(
		{
			"company": settings.company,
			"currency": frappe.get_cached_value("Company", settings.company, "default_currency"),
			"supplier": supplier,
			"title": frappe.db.get_value("Supplier", supplier, "supplier_name") or supplier,
			"transaction_date": nowdate(),
			"schedule_date": getdate(data.arriving_by),
			"set_warehouse": data.warehouse,
			"project": data.project or None,
			"order_confirmation_no": order_no or None,
			"order_confirmation_date": nowdate() if order_no else None,
			"ignore_pricing_rule": 1,
			"apply_tds": 0,
			"cost_center": settings.cost_center,
			"custom_quick_po": 1,
			"custom_quick_po_user": user,
			"custom_quick_po_request_id": request_id,
			"custom_approval_status": "Pending",
			"custom_mode_of_payment": data.mode_of_payment or None,
			"custom_quick_po_note": cstr(data.note).strip()[:MAX_NOTE] or None,
		}
	)
	for line in data.lines:
		po.append("items", build_line(frappe._dict(line), data, settings))
	if not any(row.project for row in po.items):
		po.project = None
	add_charge(po, _("Shipping"), data.shipping, settings.shipping_account, settings,
		_("Shipping is not set up. Contact finance."))
	add_charge(po, _("Sales tax"), data.sales_tax, settings.sales_tax_account, settings,
		_("Sales tax is not set up. Contact finance."))

	po.set_missing_values()
	for row in po.items:
		if not row.expense_account:
			row.expense_account = settings.default_expense_account
	po.flags.quick_po_create = True
	try:
		po.insert(ignore_permissions=True)
	except frappe.DuplicateEntryError:
		done = _done(request_id, user, for_update=True)
		if done:
			return done
		raise

	if abs(flt(po.grand_total) - flt(data.expected_total)) > 0.01:
		frappe.throw(_("The total has changed. Review the order and try again."))

	attach_receipt(po, data.receipt_file, user)
	frappe.enqueue(NOTIFY_NEW, po=po.name, enqueue_after_commit=True)
	return {"name": po.name, "supplier": po.supplier, "supplier_name": po.supplier_name,
		"grand_total": po.grand_total}


def _done(request_id, user, for_update=False):
	return frappe.db.get_value(
		"Purchase Order",
		{"custom_quick_po_request_id": request_id, "custom_quick_po_user": user},
		["name", "supplier", "supplier_name", "grand_total"],
		as_dict=True,
		for_update=for_update,
	)


def validate_header(data, settings):
	lines = data.lines
	if not isinstance(lines, list) or not lines:
		frappe.throw(_("Add at least one item."))
	if len(lines) > MAX_LINES:
		frappe.throw(_("An order can have at most {0} items.").format(MAX_LINES))
	if any(not isinstance(l, dict) for l in lines):
		frappe.throw(_("Reload the page and try again."))

	if not data.arriving_by:
		frappe.throw(_("Enter the arrival date."))
	try:
		arriving = getdate(data.arriving_by)
	except Exception:
		frappe.throw(_("Enter the arrival date."))
	if arriving < getdate(nowdate()):
		frappe.throw(_("The arrival date cannot be before today."))

	data.warehouse = cstr(data.warehouse).strip() or settings.default_warehouse
	if data.warehouse not in _warehouses(settings):
		frappe.throw(_("Choose a warehouse from the list."))

	if data.mode_of_payment:
		if not frappe.db.get_value("Mode of Payment", data.mode_of_payment, "enabled"):
			frappe.throw(_("Choose a payment method from the list."))
	else:
		data.mode_of_payment = None

	data.project = cstr(data.project).strip() or None
	if data.project:
		project = frappe.db.get_value("Project", data.project, ["company", "status"], as_dict=True)
		if not project or project.company != settings.company or project.status != "Open":
			frappe.throw(_("Choose an open project from the list."))

	for field in ("shipping", "sales_tax"):
		value = flt(data.get(field), 2)
		if value < 0:
			frappe.throw(_("Shipping and sales tax cannot be negative."))
		data[field] = value

	if len(cstr(data.note)) > MAX_NOTE:
		frappe.throw(_("The note can have at most {0} characters.").format(MAX_NOTE))


def get_or_create_supplier(data, settings):
	name = cstr(data.supplier).strip()
	new_name = " ".join(cstr(data.new_supplier).split())
	typed = name or new_name
	if not typed:
		frappe.throw(_("Choose a supplier."))

	match = frappe.db.get_value(
		"Supplier", name, ["name", "disabled", "custom_hide_from_quick_po"], as_dict=True
	) if name else None
	if not match:
		# Same name in another case: use the existing supplier.
		match = frappe.db.sql(
			"""select name, disabled, custom_hide_from_quick_po from `tabSupplier`
			where lower(name) = lower(%(t)s) or lower(supplier_name) = lower(%(t)s)
			order by disabled asc, (lower(name) = lower(%(t)s)) desc limit 1""",
			{"t": typed},
			as_dict=True,
		)
		match = match[0] if match else None
	if match:
		if match.disabled or match.custom_hide_from_quick_po:
			frappe.throw(_("This supplier cannot be used here. Contact finance."))
		return match.name

	if not cint(settings.allow_new_supplier):
		frappe.throw(_("Choose a supplier from the list."))
	if len(typed) < 3:
		frappe.throw(_("Enter at least 3 characters for a new supplier."))
	if len(typed) > 140:
		frappe.throw(_("The supplier name is too long."))
	group = (
		settings.new_supplier_group
		or frappe.db.get_single_value("Buying Settings", "supplier_group")
		or "All Supplier Groups"
	)
	doc = frappe.get_doc(
		{
			"doctype": "Supplier",
			"supplier_name": typed,
			"supplier_type": "Company",
			"supplier_group": group,
		}
	)
	try:
		doc.insert(ignore_permissions=True)
	except frappe.DuplicateEntryError:
		frappe.throw(_("Reload the page and try again."))
	return doc.name


def check_order_no(company, supplier, order_no, exclude=None):
	if not order_no:
		return
	# A locking read also sees orders committed after this request started.
	existing = frappe.db.sql(
		"""select name from `tabPurchase Order`
		where company = %(company)s and supplier = %(supplier)s and order_confirmation_no = %(no)s
			and docstatus < 2 and ifnull(custom_approval_status, '') != 'Rejected'
			and name != %(exclude)s
		limit 1 for update""",
		{"company": company, "supplier": supplier, "no": order_no, "exclude": exclude or ""},
	)
	if existing:
		frappe.throw(_("This order number is already on {0}.").format(existing[0][0]))


def get_or_create_item(line, settings):
	fields = """name, item_name, description, stock_uom, item_group, disabled,
		is_purchase_item, has_variants"""
	code = cstr(line.item_code).strip()
	text = " ".join(cstr(line.text).split())
	if code:
		rows = frappe.db.sql(f"select {fields} from `tabItem` where name = %s", code, as_dict=True)
		if not rows:
			frappe.throw(_("Choose an item."))
	else:
		if len(text) < 3:
			frappe.throw(_("Enter at least 3 characters for a new item."))
		if len(text) > 140:
			frappe.throw(_("The item name is too long."))
		# Usable items first, then the oldest, so a repeated name always gives the same item.
		rows = frappe.db.sql(
			f"""select {fields} from `tabItem`
			where lower(name) = lower(%(t)s) or lower(trim(item_name)) = lower(%(t)s)
			order by (disabled = 0 and is_purchase_item = 1 and has_variants = 0) desc, creation asc
			limit 1""",
			{"t": text},
			as_dict=True,
		)
	if rows:
		item = rows[0]
		if item.disabled or item.has_variants or not item.is_purchase_item:
			frappe.throw(_("This item cannot be used here. Contact finance."))
		return item

	if not settings.new_item_group or not settings.new_item_uom:
		frappe.throw(_("New items are not set up. Contact finance."))
	doc = frappe.get_doc(
		{
			"doctype": "Item",
			"item_name": text,
			"description": text,
			"item_group": settings.new_item_group,
			"stock_uom": settings.new_item_uom,
			"is_stock_item": cint(settings.new_item_maintain_stock),
			"is_purchase_item": 1,
			"is_sales_item": 0,
			"include_item_in_manufacturing": 0,
			"custom_show_in_dashboard": 0,
			"custom_created_from_quick_po": 1,
		}
	)
	doc.insert(ignore_permissions=True)
	return doc


def build_line(line, data, settings):
	qty = flt(line.qty, 3)
	rate = flt(line.rate, 3)
	if qty <= 0:
		frappe.throw(_("Enter a quantity above 0."))
	if rate <= 0:
		frappe.throw(_("Enter a price above 0."))
	item = get_or_create_item(line, settings)
	row = frappe._dict(
		item_code=item.name,
		item_name=item.item_name,
		description=item.description or item.item_name,
		uom=item.stock_uom,
		stock_uom=item.stock_uom,
		qty=qty,
		rate=rate,
		schedule_date=getdate(data.arriving_by),
		warehouse=data.warehouse,
		cost_center=settings.cost_center,
		conversion_factor=1,
		custom_quick_po_type=cstr(line.type).strip()[:140] or None,
	)
	# The item's group decides the project rule; Type is information only.
	if item.item_group in _project_groups(settings):
		if not cstr(line.item_code).strip():
			frappe.throw(_("Choose an item."))
		if not data.project:
			frappe.throw(_("Choose a project."))
		row.project = data.project
	return row


def add_charge(po, label, amount, account, settings, setup_message):
	amount = flt(amount, 2)
	if amount <= 0:
		return
	if not account:
		frappe.throw(setup_message)
	po.append(
		"taxes",
		{
			"category": "Total",
			"add_deduct_tax": "Add",
			"charge_type": "Actual",
			"account_head": account,
			"description": label,
			"tax_amount": amount,
			"cost_center": settings.cost_center,
		},
	)


def attach_receipt(po, file_name, user):
	if not file_name:
		return
	f = frappe.db.get_value(
		"File",
		cstr(file_name),
		["name", "owner", "is_private", "attached_to_doctype", "attached_to_name", "file_size",
			"file_name", "file_url", "is_folder"],
		as_dict=True,
	)
	ext = cstr(f.file_name or f.file_url).rsplit(".", 1)[-1].lower() if f else ""
	if (
		not f
		or f.is_folder
		or f.owner != user
		or not cint(f.is_private)
		or f.attached_to_doctype
		or f.attached_to_name
		or flt(f.file_size) > MAX_FILE_BYTES
		or ext not in FILE_EXTENSIONS
	):
		frappe.throw(_("Upload an image or PDF up to 10 MB."))
	frappe.db.set_value(
		"File", f.name, {"attached_to_doctype": "Purchase Order", "attached_to_name": po.name},
		update_modified=False,
	)


# ── approval ─────────────────────────────────────────────────────────────────


@frappe.whitelist(methods=["POST"])
def decide_order(name, action, modified, reason=None):
	_check_user()
	frappe.only_for(APPROVER)
	settings = frappe.get_cached_doc(SETTINGS)
	reason = cstr(reason).strip()[:140]
	if action not in ("approve", "reject"):
		frappe.throw(_("Reload the page and try again."))
	if action == "reject" and not reason:
		frappe.throw(_("Enter a reason."))

	# The lock makes a second approver wait, then fail the check below.
	frappe.db.get_value("Purchase Order", cstr(name), "name", for_update=True)
	po = frappe.get_doc("Purchase Order", cstr(name))
	if not po.custom_quick_po or po.company != settings.company:
		frappe.throw(_("This order cannot be approved here."), frappe.PermissionError)
	if (
		po.docstatus != 0
		or po.custom_approval_status != "Pending"
		or cstr(po.modified) != cstr(modified)
	):
		frappe.throw(_("This order has changed. Refresh and review it again."))

	po.flags.quick_po_decision = True
	po.flags.ignore_permissions = True
	po.custom_approval_status = "Approved" if action == "approve" else "Rejected"
	po.custom_approval_by = frappe.session.user
	po.custom_approval_on = now_datetime()
	po.custom_rejection_reason = reason if action == "reject" else None
	if action == "approve":
		po.submit()
	else:
		po.save()
	frappe.enqueue(NOTIFY_DECISION, po=po.name, enqueue_after_commit=True)
	return {"name": po.name, "status": po.custom_approval_status}


@frappe.whitelist(methods=["POST"])
def set_order_number(name, order_no):
	settings = _settings()
	order_no = cstr(order_no).strip()[:140]
	if not order_no:
		frappe.throw(_("Enter the order number."))
	po = frappe.db.get_value(
		"Purchase Order",
		{"name": cstr(name), "custom_quick_po": 1, "company": settings.company},
		["name", "supplier", "docstatus", "custom_quick_po_user", "order_confirmation_no"],
		as_dict=True,
		for_update=True,
	)
	if not po or po.custom_quick_po_user != frappe.session.user:
		frappe.throw(_("Only the requester can add the order number."), frappe.PermissionError)
	if po.docstatus != 1:
		frappe.throw(_("Add the order number after the order is approved."))
	if po.order_confirmation_no:
		frappe.throw(_("This order already has an order number."))
	frappe.db.get_value("Supplier", po.supplier, "name", for_update=True)
	check_order_no(settings.company, po.supplier, order_no, exclude=po.name)
	frappe.db.set_value(
		"Purchase Order", po.name,
		{"order_confirmation_no": order_no, "order_confirmation_date": nowdate()},
	)
	return {"name": po.name, "order_no": order_no}


# Purchase Order doc_events (hooks.py): validate and before_submit
def quick_po_validate(doc, method=None):
	if doc.flags.quick_po_create or doc.flags.quick_po_decision:
		return
	if doc.is_new():
		# A copy made with Duplicate is a normal order. An amended order keeps its approval.
		if doc.custom_quick_po and not doc.amended_from:
			for field in (
				"custom_quick_po", "custom_quick_po_user", "custom_approval_status",
				"custom_approval_by", "custom_approval_on", "custom_rejection_reason",
			):
				doc.set(field, 0 if field == "custom_quick_po" else None)
		return
	before = doc.get_doc_before_save()
	if not before:
		return
	for field in ("custom_quick_po", "custom_quick_po_user", "custom_approval_status"):
		if cstr(before.get(field) or "") != cstr(doc.get(field) or ""):
			frappe.throw(_("Approval fields can only be changed on the Quick Purchase Order page."))


def quick_po_before_submit(doc, method=None):
	if doc.custom_quick_po and doc.custom_approval_status != "Approved":
		frappe.throw(_("This order must be approved on the Quick Purchase Order page."))


# ── notifications ────────────────────────────────────────────────────────────


def _recipients(users):
	out = []
	for u in users:
		if not u or u in ("Administrator", "Guest") or u in out:
			continue
		if cint(frappe.db.get_value("User", u, "enabled")):
			out.append(u)
	return out


def _send(users, subject, html, doc):
	users = _recipients(users)
	if not users:
		return
	frappe.sendmail(
		recipients=users, subject=subject, message=html,
		reference_doctype="Purchase Order", reference_name=doc.name,
	)
	for u in users:
		frappe.get_doc(
			{
				"doctype": "Notification Log",
				"for_user": u,
				"type": "Alert",
				"document_type": "Purchase Order",
				"document_name": doc.name,
				"subject": subject,
				"email_content": html,
				"link": PAGE_URL,
			}
		).insert(ignore_permissions=True)


def _summary(doc):
	total = fmt_money(doc.grand_total, currency=doc.currency)
	who = get_fullname(doc.custom_quick_po_user or doc.owner)
	lines = "".join(
		f"<li>{escape_html(cstr(flt(i.qty)))} x {escape_html(i.item_name)}</li>" for i in doc.items
	)
	link = f"<p><a href='{get_url(PAGE_URL)}'>{_('Open Quick Purchase Order')}</a></p>"
	return total, who, lines, link


def notify_new(po):
	settings = frappe.get_cached_doc(SETTINGS)
	doc = frappe.get_doc("Purchase Order", po)
	total, who, lines, link = _summary(doc)
	html = (
		f"<p>{escape_html(who)} asks to buy from {escape_html(doc.supplier_name)}, {total}. "
		f"Order {doc.name} is waiting for approval.</p><ul>{lines}</ul>"
		+ (f"<p>Note: {escape_html(doc.custom_quick_po_note)}</p>" if doc.custom_quick_po_note else "")
		+ link
	)
	_send(
		[r.user for r in settings.notify_users],
		_("Approve {0}: {1}, {2}, {3}").format(doc.name, who, doc.supplier_name, total),
		html, doc,
	)


def notify_decision(po):
	doc = frappe.get_doc("Purchase Order", po)
	total, who, lines, link = _summary(doc)
	by = get_fullname(doc.custom_approval_by)
	if doc.custom_approval_status == "Approved":
		subject = _("Approved: {0}, {1}, {2}").format(doc.name, doc.supplier_name, total)
		body = (
			f"<p>{escape_html(by)} approved {doc.name} for {escape_html(doc.supplier_name)}, "
			f"{total}. You can buy it now.</p>"
		)
	else:
		subject = _("Rejected: {0}, {1}, {2}").format(doc.name, doc.supplier_name, total)
		body = (
			f"<p>{escape_html(by)} rejected {doc.name} for {escape_html(doc.supplier_name)}, {total}.</p>"
			f"<p>Reason: {escape_html(doc.custom_rejection_reason)}</p>"
		)
	_send([doc.custom_quick_po_user], subject, body + f"<ul>{lines}</ul>" + link, doc)
