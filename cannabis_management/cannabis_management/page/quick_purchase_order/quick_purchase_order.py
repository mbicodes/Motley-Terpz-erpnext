# Copyright (c) 2026, alltechvirtual.com and contributors
"""Quick Purchase Order: one desk page where any desk user requests a purchase and follows it.

Each request is saved as a draft Purchase Order with approval status Pending. A user with the
role Quick PO Approver approves (the order is submitted) or rejects it with a reason on the same
page. The creator then records what arrived as a draft Purchase Receipt, which is approved
(submitted) or rejected the same way.
Every method checks the session user itself. The buyer picks one of the companies in Quick PO
Settings; its warehouses, accounts and cost center always come from there, and ignore_permissions is used only on the Supplier, Item,
Purchase Order, Purchase Receipt and File of a request.
Spec: "Quick Purchase Order: development spec", M.Huzaifa, Dec 22 2026.
"""

import frappe
from frappe import _
from frappe.utils import (
	add_days, cint, cstr, escape_html, flt, fmt_money, get_datetime, get_fullname, get_url, getdate,
	now_datetime, nowdate, nowtime,
)

APPROVER = "Quick PO Approver"
SETTINGS = "Quick PO Settings"
SAFE = "Safe Cash Tracking"
MAX_FILE_BYTES = 10 * 1024 * 1024
FILE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp", "heic", "heif", "pdf"}
MAX_LINES = 50
PAGE_SIZE = 20
MAX_NOTE = 500
MAX_REQUESTED_FOR = 20
STATUSES = ("Pending", "Approved", "Rejected")
_PATH = "cannabis_management.cannabis_management.page.quick_purchase_order.quick_purchase_order."
NOTIFY_NEW = _PATH + "notify_new"
NOTIFY_DECISION = _PATH + "notify_decision"
NOTIFY_RECEIPT_NEW = _PATH + "notify_receipt_new"
NOTIFY_RECEIPT_DECISION = _PATH + "notify_receipt_decision"
WAITING = "Receipt waiting for approval"
RECEIPT_FIELDS = (
	"custom_quick_po", "custom_quick_po_user", "custom_quick_po_request_id", "custom_approval_status",
	"custom_approval_by", "custom_approval_on", "custom_rejection_reason",
)
PAGE_URL = "/app/quick-purchase-order"


# ── shared helpers ───────────────────────────────────────────────────────────


def _check_user():
	"""Enabled desk (System) users only. Page roles alone do not protect a method."""
	user = frappe.session.user
	if user == "Guest" or frappe.get_cached_value("User", user, "user_type") != "System User" or not cint(
		frappe.get_cached_value("User", user, "enabled")
	):
		frappe.throw(_("You are not permitted to use this page."), frappe.PermissionError)


def _companies():
	"""Companies that can buy here: the main one first, then the More Companies table."""
	settings = frappe.get_cached_doc(SETTINGS)
	out = [settings.company] if settings.company else []
	for row in settings.get("companies") or []:
		if row.company and row.company not in out:
			out.append(row.company)
	return out


def _settings(company=None):
	"""Settings as one company sees them. No company means the main one."""
	_check_user()
	doc = frappe.get_cached_doc(SETTINGS)
	company = cstr(company).strip() or doc.company
	if company and company not in _companies():
		frappe.throw(_("Choose a company from the list."))
	source = doc
	if company != doc.company:
		source = next(r for r in doc.companies if r.company == company)
	settings = frappe._dict(
		{
			key: doc.get(key)
			for key in ("new_item_group", "new_item_uom", "new_item_maintain_stock", "project_item_group",
				"allow_new_supplier", "new_supplier_group")
		}
	)
	for key in ("company", "default_warehouse", "cost_center", "shipping_account", "sales_tax_account",
			"default_expense_account"):
		settings[key] = source.get(key)
	if not settings.company or not settings.cost_center or not settings.default_warehouse:
		frappe.throw(_("Quick PO is not set up. Contact finance."))
	# One warehouse list for all companies: each company gets its own.
	settings.warehouses = [
		r.warehouse for r in doc.warehouses
		if frappe.get_cached_value("Warehouse", r.warehouse, "company") == company
	]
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
	names = list(settings.warehouses)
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


def _requested_for(names):
	"""Users each order was requested for, in the order they were picked."""
	out = {}
	if names:
		for parent, user in frappe.db.sql(
			"""select parent, user from `tabQuick PO Requested For`
			where parenttype = 'Purchase Order' and parent in %(names)s order by parent, idx""",
			{"names": tuple(names)},
		):
			out.setdefault(parent, []).append(user)
	return out


def _is_requested_for(orders):
	"""True if one of these orders was requested for the session user."""
	orders = [o for o in orders if o]
	return bool(orders) and bool(
		frappe.db.exists(
			"Quick PO Requested For",
			{"parenttype": "Purchase Order", "parent": ["in", orders], "user": frappe.session.user},
		)
	)


# Who sees an order: its creator, the users it was requested for, and approvers. Nobody else.
# _get_visible checks one order by the same rule, and the receipt versions follow the order.
def _scope(settings, alias="po"):
	"""SQL condition and values for the orders the viewer may see."""
	cond = f"{alias}.custom_quick_po = 1 and {alias}.company in %(companies)s"
	values = {"companies": tuple(_companies()), "user": frappe.session.user}
	if not _is_approver():
		cond += f""" and ({alias}.custom_quick_po_user = %(user)s or exists (
			select 1 from `tabQuick PO Requested For` rf where rf.parenttype = 'Purchase Order'
				and rf.parent = {alias}.name and rf.user = %(user)s))"""
	return cond, values


def _get_visible(name, settings):
	"""A Quick PO order the viewer may see, or a PermissionError."""
	po = frappe.db.get_value(
		"Purchase Order",
		{"name": cstr(name), "custom_quick_po": 1, "company": ["in", _companies()]},
		["name", "custom_quick_po_user", "docstatus"],
		as_dict=True,
	)
	if not po or not (
		po.custom_quick_po_user == frappe.session.user or _is_approver() or _is_requested_for([po.name])
	):
		frappe.throw(_("You cannot open this order."), frappe.PermissionError)
	return po


# ── Safe Cash Tracking ───────────────────────────────────────────────────────


def _can_use_safe():
	"""Same rule as the Safe form: create permission and a person allowed for the Safe."""
	from cannabis_management.cash_management.permissions import can_use_safe

	return bool(can_use_safe() and frappe.has_permission(SAFE, "create"))


def _safe_entries(orders):
	"""{order: its Safe entry}, cancelled entries left out."""
	if not orders:
		return {}
	rows = frappe.get_all(
		SAFE,
		filters={"purchase_order": ["in", orders], "docstatus": ["<", 2]},
		fields=["name", "purchase_order"],
		order_by="creation desc",
		limit_page_length=0,
	)
	return {r.purchase_order: r.name for r in rows}


@frappe.whitelist(methods=["POST"])
def create_safe_entry(name):
	"""Draft Safe Cash Tracking entry filled from an approved order, or the entry it already has."""
	settings = _settings()
	# the lock makes a double click wait, so one order never gets two entries
	frappe.db.get_value("Purchase Order", cstr(name), "name", for_update=True)
	_get_visible(name, settings)
	if not _can_use_safe():
		frappe.throw(_("You are not allowed to file Safe entries."), frappe.PermissionError)
	po = frappe.get_doc("Purchase Order", cstr(name))
	if po.docstatus != 1:
		frappe.throw(_("Only an approved order can have a Safe entry."))
	existing = frappe.db.get_value(
		SAFE, {"purchase_order": po.name, "docstatus": ["<", 2]}, "name", for_update=True
	)
	if existing:
		return {
			"name": existing,
			"existing": True,
			"can_open": bool(frappe.has_permission(SAFE, "read", doc=frappe.get_doc(SAFE, existing))),
		}
	person = frappe.db.get_value(
		"Cash Tracker Person", {"user": frappe.session.user, "is_active": 1, "allow_for_safe": 1}, "name"
	)
	if not person:
		frappe.throw(_("You need an active Cash Tracker Person with Allow For Safe ticked."))
	notes = [
		_("{0} from {1}").format(po.name, po.supplier_name or po.supplier),
		", ".join(f"{fmt_qty(i.qty)} x {i.item_name}" for i in po.items),
	]
	if po.order_confirmation_no:
		notes.append(_("Order no. {0}").format(po.order_confirmation_no))
	if po.custom_quick_po_note:
		notes.append(po.custom_quick_po_note)
	entry = frappe.get_doc(
		{
			"doctype": SAFE,
			"cash_tracker_person": person,
			"transaction_date": nowdate(),
			"transaction_type": "Other",
			"money_out": flt(po.grand_total),
			"purchase_order": po.name,
			"business": po.company,
			"receipt": frappe.db.get_value(
				"File",
				{"attached_to_doctype": "Purchase Order", "attached_to_name": po.name, "is_folder": 0},
				"file_url",
				order_by="creation asc",
			),
			"transaction_notes": "\n".join(notes),
		}
	).insert()
	return {"name": entry.name, "existing": False, "can_open": True}


# ── read methods ─────────────────────────────────────────────────────────────


def _users():
	"""People an order can be requested for: enabled desk users."""
	return frappe.get_all(
		"User",
		filters={"enabled": 1, "user_type": "System User", "name": ["not in", ["Administrator", "Guest"]]},
		fields=["name", "full_name"],
		order_by="full_name asc, name asc",
		limit_page_length=0,
	)


def _company_context(company):
	"""What the form needs to know about one company."""
	settings = _settings(company)
	return {
		"company": company,
		"warehouses": _warehouses(settings),
		"default_warehouse": settings.default_warehouse,
		"projects": frappe.get_all(
			"Project",
			filters={"company": company, "status": "Open"},
			fields=["name", "project_name"],
			order_by="creation desc",
			limit_page_length=0,
		),
		"shipping_ready": bool(settings.shipping_account),
		"sales_tax_ready": bool(settings.sales_tax_account),
	}


@frappe.whitelist()
def get_context():
	settings = _settings()
	company = settings.company
	companies = [_company_context(c) for c in _companies()]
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
	payment_methods = frappe.get_all(
		"Mode of Payment", filters={"enabled": 1}, pluck="name", order_by="name asc"
	)
	cond, values = _scope(settings)
	pending = frappe.db.sql(
		f"""select count(*) from `tabPurchase Order` po
		where {cond} and po.docstatus = 0 and po.custom_approval_status = 'Pending'""",
		values,
	)[0][0]
	rcond, rvalues = _receipt_scope(settings)
	pending_receipts = frappe.db.sql(
		f"""select count(*) from `tabPurchase Receipt` pr
		where {rcond} and pr.docstatus = 0 and pr.custom_approval_status = 'Pending'""",
		rvalues,
	)[0][0]
	return {
		"users": _users(),
		"company": company,
		"currency": frappe.get_cached_value("Company", company, "default_currency"),
		"companies": companies,
		"suppliers": suppliers,
		"payment_methods": payment_methods,
		"today": nowdate(),
		"arriving_by": add_days(nowdate(), 3),
		"allow_new_supplier": cint(settings.allow_new_supplier),
		"can_approve": _is_approver(),
		"pending_count": cint(pending),
		"pending_receipts": cint(pending_receipts),
		"user": frappe.session.user,
		"user_name": get_fullname(frappe.session.user),
	}


@frappe.whitelist()
def search_items(txt=None, supplier=None, start=0, company=None):
	"""20 enabled purchase items per call. Items bought from the supplier come first."""
	settings = _settings(company)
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
def get_buy_again(supplier=None, company=None):
	settings = _settings(company)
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


def _status_label(r, waiting=False):
	if r.docstatus == 0:
		return r.custom_approval_status or "Pending"
	if r.docstatus == 2:
		return "Cancelled"
	if r.status == "Closed":
		return "Closed"
	if waiting:
		return WAITING
	if flt(r.per_received) >= 100:
		return "Received"
	if flt(r.per_received) > 0:
		return "Partly received"
	return "On the way"


def _status_cond(status):
	if status == "Pending":
		return " and po.docstatus = 0 and po.custom_approval_status = 'Pending'"
	if status == "Approved":
		return " and po.docstatus = 1"
	if status == "Rejected":
		return " and po.docstatus = 0 and po.custom_approval_status = 'Rejected'"
	# Cancelled orders are never listed or counted.
	return " and (po.docstatus = 1 or po.docstatus = 0 and po.custom_approval_status in ('Pending', 'Rejected'))"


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
		where += """ and (po.name like %(q)s or po.company like %(q)s or po.supplier like %(q)s or po.supplier_name like %(q)s
			or po.order_confirmation_no like %(q)s
			or exists (select 1 from `tabPurchase Order Item` i where i.parent = po.name
				and (i.item_name like %(q)s or i.item_code like %(q)s))"""
		if approver:
			where += """ or po.custom_quick_po_user like %(q)s
				or exists (select 1 from `tabUser` u where u.name = po.custom_quick_po_user
					and u.full_name like %(q)s)"""
		where += ")"
	rows = frappe.db.sql(
		f"""select po.name, po.company, po.supplier, po.supplier_name, po.transaction_date, po.schedule_date,
			po.order_confirmation_no, po.grand_total, po.currency, po.docstatus, po.status,
			po.per_received, po.custom_approval_status, po.custom_rejection_reason,
			po.custom_quick_po_user, po.custom_approval_by, po.modified, po.per_billed, po.amended_from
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
	for_users = _requested_for([r.name for r in rows])
	needs_no = {}
	for r in rows:
		if r.supplier not in needs_no:
			needs_no[r.supplier] = cint(
				frappe.db.get_value("Supplier", r.supplier, "custom_quick_po_order_no_required")
			)
	user = frappe.session.user
	receivable = [r.name for r in rows if _receivable(r) and (approver or r.custom_quick_po_user == user)]
	standard = _standard_form_reasons(receivable, settings)
	open_qty = _open_qty_by_order(receivable)
	waiting = _waiting_orders([r.name for r in rows if r.docstatus == 1])
	can_read = frappe.has_permission("Purchase Order", "read")
	can_safe = _can_use_safe()
	safe = _safe_entries([r.name for r in rows if r.docstatus == 1]) if can_safe else {}
	out = []
	for r in rows:
		mine = r.custom_quick_po_user == user
		can_open = r.name in receivable and open_qty.get(r.name, 0) > 0
		approval = "Approved" if r.docstatus in (1, 2) else (r.custom_approval_status or "Pending")
		out.append(
			{
				"name": r.name,
				"company": r.company,
				"supplier": r.supplier,
				"supplier_name": r.supplier_name,
				"date": r.transaction_date,
				"arriving_by": r.schedule_date,
				"order_no": r.order_confirmation_no,
				"grand_total": flt(r.grand_total),
				"currency": r.currency,
				"approval": approval,
				"status": _status_label(r, r.name in waiting),
				"reason": r.custom_rejection_reason if approval == "Rejected" else None,
				"decided_by": get_fullname(r.custom_approval_by) if r.custom_approval_by else "",
				"requester": get_fullname(r.custom_quick_po_user) if r.custom_quick_po_user else "",
				"requested_for": [get_fullname(u) for u in for_users.get(r.name, [])],
				"mine": mine,
				"can_decide": approver and r.docstatus == 0 and approval == "Pending",
				"can_add_no": bool(mine and r.docstatus == 1 and not r.order_confirmation_no
					and needs_no.get(r.supplier)),
				"can_receive": bool(mine and can_open and r.name not in standard),
				"receive_in_erp": bool(can_open and r.name in standard),
				"erp_link": bool(approver and can_open and r.name in standard),
				"can_edit": mine and _editable(r),
				# The number links to ERPNext only for users who may open the order there.
				"can_open": bool(can_read and frappe.has_permission("Purchase Order", "read", doc=r.name)),
				"replaces": r.amended_from,
				"can_safe": can_safe and r.docstatus == 1,
				"safe_entry": safe.get(r.name),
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
	mine = po.custom_quick_po_user == frappe.session.user
	receivable = _receivable(po) and (approver or mine)
	pending = _pending_receipt_qty([po.name])
	open_by_line = {
		i.name: flt(flt(i.qty) - flt(i.received_qty) - pending.get(i.name, 0), i.precision("qty"))
		for i in po.items
	}
	can_open = receivable and any(q > 0 for q in open_by_line.values())
	standard = _standard_form_reasons([po.name], settings).get(po.name) if can_open else None
	receipts = _receipts_of_orders([po.name]).get(po.name, [])
	waiting = any(x["status"] == "Pending" for x in receipts)
	return {
		"name": po.name,
		"company": po.company,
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
		"status": _status_label(po, waiting),
		"requester": get_fullname(po.custom_quick_po_user) if po.custom_quick_po_user else "",
		"requested_for": [get_fullname(u) for u in _requested_for([po.name]).get(po.name, [])],
		"decided_by": get_fullname(po.custom_approval_by) if po.custom_approval_by else "",
		"decided_on": cstr(po.custom_approval_on or ""),
		"reason": po.custom_rejection_reason if approval == "Rejected" else None,
		"receipt": receipt,
		"modified": cstr(po.modified),
		"can_decide": approver and po.docstatus == 0 and approval == "Pending",
		"can_receive": bool(mine and can_open and not standard),
		"receive_in_erp": standard,
		"erp_link": bool(approver and standard),
		"receipts": receipts,
		"mine": mine,
		"replaces": po.amended_from,
		"lines": [
			{
				"name": i.name,
				"received_qty": flt(i.received_qty),
				"pending_qty": pending.get(i.name, 0),
				"open_qty": max(open_by_line[i.name], 0),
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
			"company": ["in", _companies()],
		},
		["name", "company", "supplier", "custom_approval_status", "docstatus", "custom_quick_po_note"],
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
		"company": po.company,
		"supplier": po.supplier if ok else None,
		"lines": lines,
		"skipped": len(items) - len(lines),
		"note": cstr(po.custom_quick_po_note) if rejected else "",
		"requested_for": [
			u for u in _requested_for([po.name]).get(po.name, []) if u in {x.name for x in _users()}
		],
	}


# ── receipts ─────────────────────────────────────────────────────────────────


def _standard_form_reasons(names, settings):
	"""For each order name, why an approver must receive it in the standard form (or no key)."""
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
	# A draft made in the standard form, outside this page.
	for (parent,) in frappe.db.sql(
		"""select distinct pri.purchase_order from `tabPurchase Receipt Item` pri
		join `tabPurchase Receipt` pr on pr.name = pri.parent
		where pri.purchase_order in %(n)s and pr.docstatus = 0 and ifnull(pr.custom_quick_po, 0) = 0""",
		{"n": names},
	):
		out[parent] = _("A draft Purchase Receipt made in ERPNext exists.")
	return out


def _receivable(r):
	"""Approved, open, and still has quantities to receive."""
	return (
		r.docstatus == 1
		and r.status not in ("Closed", "On Hold", "Completed")
		and flt(r.per_received) < 100
	)


def _pending_receipt_qty(orders):
	"""Quantity per Purchase Order Item in draft receipts that wait for approval."""
	if not orders:
		return {}
	return {
		r[0]: flt(r[1])
		for r in frappe.db.sql(
			"""select pri.purchase_order_item, sum(pri.qty) from `tabPurchase Receipt Item` pri
			join `tabPurchase Receipt` pr on pr.name = pri.parent
			where pri.purchase_order in %(n)s and pr.docstatus = 0 and pr.custom_quick_po = 1
				and pr.custom_approval_status = 'Pending'
			group by pri.purchase_order_item""",
			{"n": tuple(orders)},
		)
	}


def _open_qty_by_order(orders):
	"""Total quantity still open per order: ordered - received - waiting for approval."""
	if not orders:
		return {}
	pending = _pending_receipt_qty(orders)
	out = {}
	for r in frappe.db.sql(
		"""select name, parent, qty, received_qty from `tabPurchase Order Item`
		where parent in %(n)s and delivered_by_supplier != 1""",
		{"n": tuple(orders)},
		as_dict=True,
	):
		left = flt(r.qty) - flt(r.received_qty) - pending.get(r.name, 0)
		out[r.parent] = out.get(r.parent, 0) + max(left, 0)
	return out


def _waiting_orders(orders):
	"""Orders that have a receipt waiting for approval."""
	if not orders:
		return set()
	return {
		r[0]
		for r in frappe.db.sql(
			"""select distinct pri.purchase_order from `tabPurchase Receipt Item` pri
			join `tabPurchase Receipt` pr on pr.name = pri.parent
			where pri.purchase_order in %(n)s and pr.docstatus = 0 and pr.custom_quick_po = 1
				and pr.custom_approval_status = 'Pending'""",
			{"n": tuple(orders)},
		)
	}


def _receipt_status(r):
	if r.docstatus == 2:
		return "Cancelled"
	if r.docstatus == 1:
		return "Approved" if cint(r.custom_quick_po) else "Submitted"
	if cint(r.custom_quick_po):
		return r.custom_approval_status or "Pending"
	return "Draft"


def _receipts_of_orders(orders):
	"""Every receipt of each order, oldest first, with its status."""
	out = {}
	if not orders:
		return out
	user, approver = frappe.session.user, _is_approver()
	for_me = {o for o, users in _requested_for(orders).items() if user in users}
	for r in frappe.db.sql(
		"""select distinct pri.purchase_order, pr.name, pr.posting_date, pr.docstatus, pr.creation,
			pr.custom_quick_po, pr.custom_approval_status, pr.custom_quick_po_user, pr.is_return
		from `tabPurchase Receipt` pr
		join `tabPurchase Receipt Item` pri on pri.parent = pr.name
		where pri.purchase_order in %(n)s
		order by pr.creation""",
		{"n": tuple(orders)},
		as_dict=True,
	):
		quick = cint(r.custom_quick_po)
		out.setdefault(r.purchase_order, []).append(
			{
				"name": r.name,
				"date": r.posting_date,
				"status": _receipt_status(r),
				"is_return": cint(r.is_return),
				"draft": r.docstatus == 0,
				# Open it on this page, or (approvers only) in ERPNext.
				"on_page": bool(
					quick and (approver or r.custom_quick_po_user == user or r.purchase_order in for_me)
				),
				"erp_link": approver,
			}
		)
	return out


def _charges_already_on_receipt(po_name):
	"""Shipping and sales tax go on the first receipt only: one that is submitted or waits."""
	return bool(
		frappe.db.sql(
			"""select 1 from `tabPurchase Receipt` pr
			where pr.is_return = 0
				and (pr.docstatus = 1 or (pr.docstatus = 0 and pr.custom_quick_po = 1
					and pr.custom_approval_status = 'Pending'))
				and exists (select 1 from `tabPurchase Receipt Item` pri
					where pri.parent = pr.name and pri.purchase_order = %(po)s)
				and exists (select 1 from `tabPurchase Taxes and Charges` t
					where t.parenttype = 'Purchase Receipt' and t.parent = pr.name)
			limit 1""",
			{"po": po_name},
		)
	)


def _receipt_done(request_id, user, for_update=False):
	return frappe.db.get_value(
		"Purchase Receipt",
		{"custom_quick_po_request_id": request_id, "custom_quick_po_user": user},
		["name", "custom_approval_status", "docstatus"],
		as_dict=True,
		for_update=for_update,
	)


def _done_receipt(r):
	return {"receipt": r.name, "status": "Approved" if r.docstatus == 1 else (r.custom_approval_status or "Pending")}


@frappe.whitelist(methods=["POST"])
def create_receipt(name, lines, request_id=None):
	"""The order creator records what arrived. Saves a draft Purchase Receipt that waits for approval."""
	from erpnext.buying.doctype.purchase_order.purchase_order import set_missing_values
	from frappe.model.mapper import get_mapped_doc

	settings = _settings()
	user = frappe.session.user
	request_id = cstr(request_id).strip()[:140]
	if not request_id:
		frappe.throw(_("Reload the page and try again."))
	done = _receipt_done(request_id, user)
	if done:
		return _done_receipt(done)

	# The lock makes a second click wait. The request id and open quantity checks then stop it.
	po = frappe.db.get_value(
		"Purchase Order", cstr(name),
		["name", "custom_quick_po", "custom_quick_po_user"], as_dict=True, for_update=True,
	)
	if not po or not cint(po.custom_quick_po) or po.custom_quick_po_user != user:
		frappe.throw(_("Only the person who made this order can receive it here."), frappe.PermissionError)
	done = _receipt_done(request_id, user, for_update=True)
	if done:
		return _done_receipt(done)
	po = frappe.get_doc("Purchase Order", po.name)
	if po.company not in _companies() or po.docstatus != 1 or po.status in ("Closed", "On Hold"):
		frappe.throw(_("This order cannot be received here."))
	if _standard_form_reasons([po.name], settings).get(po.name):
		frappe.throw(_("An approver receives this order in ERPNext."))

	pending = _pending_receipt_qty([po.name])
	wanted = {}
	for line in frappe.parse_json(lines) or []:
		if isinstance(line, dict):
			wanted[cstr(line.get("name"))] = line
	for item in po.items:
		line = wanted.get(item.name)
		if not line:
			continue
		prec = item.precision("qty")
		open_qty = max(flt(item.qty - item.received_qty - pending.get(item.name, 0), prec), 0)
		if flt(line.get("open_qty"), prec) != open_qty:
			frappe.throw(_("This order has changed. Refresh and review it again."))
		qty = flt(line.get("qty"), prec)
		if qty < 0 or qty > open_qty:
			frappe.throw(_("You cannot receive more than the open quantity."))

	# Same mapping as ERPNext's make_purchase_receipt. Requesters have no Purchase Order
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
	if _charges_already_on_receipt(po.name):
		pr.set("taxes", [])
	pr.posting_date = nowdate()
	pr.update(
		{
			"custom_quick_po": 1,
			"custom_quick_po_user": user,
			"custom_quick_po_request_id": request_id,
			"custom_approval_status": "Pending",
			"custom_approval_by": None,
			"custom_approval_on": None,
			"custom_rejection_reason": None,
		}
	)
	pr.run_method("calculate_taxes_and_totals")
	pr.flags.quick_po_create = True
	pr.flags.ignore_permissions = True
	try:
		pr.insert()
	except frappe.DuplicateEntryError:
		done = _receipt_done(request_id, user, for_update=True)
		if done:
			return _done_receipt(done)
		raise
	frappe.enqueue(NOTIFY_RECEIPT_NEW, pr=pr.name, actor=user, enqueue_after_commit=True)
	return {"receipt": pr.name, "status": "Pending"}


def _receipt_scope(settings, alias="pr"):
	"""SQL condition and values for the receipts the viewer may see."""
	cond = f"{alias}.custom_quick_po = 1 and {alias}.company in %(companies)s"
	values = {"companies": tuple(_companies()), "user": frappe.session.user}
	if not _is_approver():
		cond += f""" and ({alias}.custom_quick_po_user = %(user)s or exists (
			select 1 from `tabPurchase Receipt Item` rfi
			join `tabQuick PO Requested For` rf on rf.parent = rfi.purchase_order
				and rf.parenttype = 'Purchase Order'
			where rfi.parent = {alias}.name and rf.user = %(user)s))"""
	return cond, values


def _receipt_status_cond(status):
	if status == "Pending":
		return " and pr.docstatus = 0 and pr.custom_approval_status = 'Pending'"
	if status == "Approved":
		return " and pr.docstatus in (1, 2)"
	if status == "Rejected":
		return " and pr.docstatus = 0 and pr.custom_approval_status = 'Rejected'"
	return " and (pr.docstatus in (1, 2) or pr.custom_approval_status in ('Pending', 'Rejected'))"


@frappe.whitelist()
def get_receipts(search=None, status=None, start=0):
	settings = _settings()
	start = max(cint(start), 0)
	approver = _is_approver()
	user = frappe.session.user
	cond, values = _receipt_scope(settings)
	values.update(start=start, size=PAGE_SIZE + 1)

	cards = {}
	for key in ("All", "Pending", "Approved", "Rejected"):
		count, total = frappe.db.sql(
			f"""select count(*), coalesce(sum(pr.grand_total), 0) from `tabPurchase Receipt` pr
			where {cond} {_receipt_status_cond(key)}""",
			values,
		)[0]
		cards[key] = {"count": cint(count), "total": flt(total)}

	where = cond + _receipt_status_cond(cstr(status) if status in STATUSES else "")
	if cstr(search).strip():
		values["q"] = _like(search)
		where += """ and (pr.name like %(q)s or pr.company like %(q)s or pr.supplier like %(q)s or pr.supplier_name like %(q)s
			or exists (select 1 from `tabPurchase Receipt Item` i where i.parent = pr.name
				and (i.item_name like %(q)s or i.item_code like %(q)s or i.purchase_order like %(q)s))"""
		if approver:
			where += """ or pr.custom_quick_po_user like %(q)s
				or exists (select 1 from `tabUser` u where u.name = pr.custom_quick_po_user
					and u.full_name like %(q)s)"""
		where += ")"
	rows = frappe.db.sql(
		f"""select pr.name, pr.company, pr.supplier, pr.supplier_name, pr.posting_date, pr.grand_total, pr.currency,
			pr.docstatus, pr.custom_quick_po, pr.custom_approval_status, pr.custom_rejection_reason,
			pr.custom_quick_po_user, pr.custom_approval_by, pr.modified
		from `tabPurchase Receipt` pr
		where {where}
		order by pr.creation desc
		limit %(start)s, %(size)s""",
		values,
		as_dict=True,
	)
	has_more = len(rows) > PAGE_SIZE
	rows = rows[:PAGE_SIZE]
	lines, orders = {}, {}
	if rows:
		for i in frappe.db.sql(
			"""select i.parent, i.item_name, i.qty, i.uom, i.purchase_order, poi.qty as ordered_qty
			from `tabPurchase Receipt Item` i
			left join `tabPurchase Order Item` poi on poi.name = i.purchase_order_item
			where i.parent in %(names)s order by i.idx""",
			{"names": tuple(r.name for r in rows)},
			as_dict=True,
		):
			lines.setdefault(i.parent, []).append(
				{"text": i.item_name, "qty": flt(i.qty), "uom": i.uom, "ordered_qty": flt(i.ordered_qty)}
			)
			if i.purchase_order and i.purchase_order not in orders.setdefault(i.parent, []):
				orders[i.parent].append(i.purchase_order)
	out = []
	for r in rows:
		status = _receipt_status(r)
		out.append(
			{
				"name": r.name,
				"company": r.company,
				"supplier": r.supplier,
				"supplier_name": r.supplier_name,
				"date": r.posting_date,
				"grand_total": flt(r.grand_total),
				"currency": r.currency,
				"status": status,
				"approval": "Approved" if r.docstatus in (1, 2) else status,
				"reason": r.custom_rejection_reason if status == "Rejected" else None,
				"decided_by": get_fullname(r.custom_approval_by) if r.custom_approval_by else "",
				"requester": get_fullname(r.custom_quick_po_user) if r.custom_quick_po_user else "",
				"mine": r.custom_quick_po_user == user,
				"can_decide": approver and r.docstatus == 0 and status == "Pending",
				"modified": cstr(r.modified),
				"orders": orders.get(r.name, []),
				"lines": lines.get(r.name, []),
			}
		)
	return {"receipts": out, "has_more": has_more, "cards": cards}


def _get_visible_receipt(name, settings):
	pr = frappe.db.get_value(
		"Purchase Receipt",
		{"name": cstr(name), "custom_quick_po": 1, "company": ["in", _companies()]},
		["name", "custom_quick_po_user"],
		as_dict=True,
	)
	if not pr or not (
		pr.custom_quick_po_user == frappe.session.user
		or _is_approver()
		or _is_requested_for(
			frappe.get_all("Purchase Receipt Item", {"parent": pr.name}, pluck="purchase_order", distinct=True)
		)
	):
		frappe.throw(_("You cannot open this receipt."), frappe.PermissionError)
	return pr


@frappe.whitelist()
def get_receipt_details(name=None):
	settings = _settings()
	_get_visible_receipt(name, settings)
	pr = frappe.get_doc("Purchase Receipt", cstr(name))
	status = _receipt_status(pr)
	ordered = {}
	po_items = [i.purchase_order_item for i in pr.items if i.purchase_order_item]
	if po_items:
		ordered = {
			r.name: r
			for r in frappe.get_all(
				"Purchase Order Item",
				filters={"name": ["in", po_items]},
				fields=["name", "qty", "received_qty"],
			)
		}
	orders = []
	for i in pr.items:
		if i.purchase_order and i.purchase_order not in orders:
			orders.append(i.purchase_order)
	return {
		"name": pr.name,
		"company": pr.company,
		"supplier": pr.supplier,
		"supplier_name": pr.supplier_name,
		"date": pr.posting_date,
		"grand_total": flt(pr.grand_total),
		"status": status,
		"approval": "Approved" if pr.docstatus in (1, 2) else status,
		"requester": get_fullname(pr.custom_quick_po_user) if pr.custom_quick_po_user else "",
		"decided_by": get_fullname(pr.custom_approval_by) if pr.custom_approval_by else "",
		"decided_on": cstr(pr.custom_approval_on or ""),
		"reason": pr.custom_rejection_reason if status == "Rejected" else None,
		"orders": orders,
		"warehouse": pr.set_warehouse or (pr.items[0].warehouse if pr.items else None),
		"modified": cstr(pr.modified),
		"mine": pr.custom_quick_po_user == frappe.session.user,
		"can_decide": _is_approver() and pr.docstatus == 0 and status == "Pending",
		"erp_link": _is_approver(),
		"lines": [
			{
				"text": i.item_name,
				"item_code": i.item_code,
				"qty": flt(i.qty),
				"ordered_qty": flt((ordered.get(i.purchase_order_item) or {}).get("qty")),
				"received_qty": flt((ordered.get(i.purchase_order_item) or {}).get("received_qty")),
				"uom": i.uom,
				"rate": flt(i.rate),
				"amount": flt(i.amount),
				"order": i.purchase_order,
				"warehouse": i.warehouse,
			}
			for i in pr.items
		],
		"charges": [{"label": t.description, "amount": flt(t.tax_amount)} for t in pr.taxes],
	}


@frappe.whitelist(methods=["POST"])
def decide_receipt(name, action, modified, reason=None):
	_check_user()
	frappe.only_for(APPROVER)
	reason = cstr(reason).strip()[:140]
	if action not in ("approve", "reject"):
		frappe.throw(_("Reload the page and try again."))
	if action == "reject" and not reason:
		frappe.throw(_("Enter a reason."))

	# The lock makes a second approver wait, then fail the check below.
	frappe.db.get_value("Purchase Receipt", cstr(name), "name", for_update=True)
	if not frappe.db.exists("Purchase Receipt", cstr(name)):
		frappe.throw(_("This receipt cannot be approved here."), frappe.PermissionError)
	pr = frappe.get_doc("Purchase Receipt", cstr(name))
	if not cint(pr.custom_quick_po) or pr.company not in _companies():
		frappe.throw(_("This receipt cannot be approved here."), frappe.PermissionError)
	if (
		pr.docstatus != 0
		or pr.custom_approval_status != "Pending"
		or cstr(pr.modified) != cstr(modified)
	):
		frappe.throw(_("This receipt has changed. Refresh and review it again."))

	pr.flags.quick_po_decision = True
	pr.flags.ignore_permissions = True
	pr.custom_approval_status = "Approved" if action == "approve" else "Rejected"
	pr.custom_approval_by = frappe.session.user
	pr.custom_approval_on = now_datetime()
	pr.custom_rejection_reason = reason if action == "reject" else None
	if action == "approve":
		pr.posting_date = nowdate()
		pr.posting_time = nowtime()
		pr.set_posting_time = 1
		pr.submit()
	else:
		pr.save()
	frappe.enqueue(NOTIFY_RECEIPT_DECISION, pr=pr.name, actor=frappe.session.user, enqueue_after_commit=True)
	return {"name": pr.name, "status": pr.custom_approval_status}


# Purchase Receipt doc_events (hooks.py): validate and before_submit
def quick_po_receipt_validate(doc, method=None):
	if doc.flags.quick_po_create or doc.flags.quick_po_decision:
		return
	if doc.is_new():
		# Copies, amendments and returns are not approved: they need their own approval.
		for field in RECEIPT_FIELDS:
			doc.set(field, 0 if field == "custom_quick_po" else None)
		return
	before = doc.get_doc_before_save()
	if not before:
		return
	for field in RECEIPT_FIELDS:
		old, new = before.get(field), doc.get(field)
		if field == "custom_approval_on":
			old = get_datetime(old) if old else None
			new = get_datetime(new) if new else None
		elif field == "custom_quick_po":
			old, new = cint(old), cint(new)
		else:
			old, new = cstr(old or ""), cstr(new or "")
		if old != new:
			frappe.throw(_("Approval fields can only be changed on the Quick Purchase Order page."))


def quick_po_receipt_before_submit(doc, method=None):
	if cint(doc.custom_quick_po):
		if doc.custom_approval_status != "Approved":
			frappe.throw(_("This receipt must be approved on the Quick Purchase Order page."))
		return
	orders = {d.purchase_order for d in doc.items if d.purchase_order}
	if (
		orders
		and APPROVER not in frappe.get_roles()
		and frappe.db.exists("Purchase Order", {"name": ["in", list(orders)], "custom_quick_po": 1})
	):
		frappe.throw(_("Only an approver can submit a receipt for a Quick PO order."))


# ── create_order ─────────────────────────────────────────────────────────────


@frappe.whitelist(methods=["POST"])
def create_order(payload):
	data = frappe._dict(frappe.parse_json(payload) or {})
	settings = _settings(data.company)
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

	po = build_order(data, settings, supplier, order_no, user, request_id)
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
	frappe.enqueue(NOTIFY_NEW, po=po.name, actor=user, enqueue_after_commit=True)
	return {"name": po.name, "company": po.company, "supplier": po.supplier, "supplier_name": po.supplier_name,
		"grand_total": po.grand_total}


def build_order(data, settings, supplier, order_no, user, request_id):
	"""A new unsaved Purchase Order, waiting for approval, from the checked form."""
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
	for u in data.requested_for:
		po.append("custom_quick_po_requested_for", {"user": u})
	for line in data.lines:
		po.append("items", build_line(frappe._dict(line), data, settings))
	if not any(row.project for row in po.items):
		po.project = None
	add_charge(po, _("Shipping"), data.shipping, settings.shipping_account, settings,
		_("Shipping is not set up. Contact finance."))
	add_charge(po, _("Sales tax"), data.sales_tax, settings.sales_tax_account, settings,
		_("Sales tax is not set up. Contact finance."))

	# get_party_details checks the user's own Supplier permission unless this is set.
	po.flags.ignore_permissions = True
	po.set_missing_values()
	for row in po.items:
		if not row.expense_account:
			row.expense_account = settings.default_expense_account
	return po


def _done(request_id, user, for_update=False):
	return frappe.db.get_value(
		"Purchase Order",
		{"custom_quick_po_request_id": request_id, "custom_quick_po_user": user},
		["name", "company", "supplier", "supplier_name", "grand_total"],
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

	people = data.requested_for or []
	if not isinstance(people, list) or len(people) > MAX_REQUESTED_FOR:
		frappe.throw(_("Choose at most {0} users.").format(MAX_REQUESTED_FOR))
	data.requested_for = list(dict.fromkeys(cstr(u).strip() for u in people if cstr(u).strip()))
	if data.requested_for and set(data.requested_for) - {u.name for u in _users()}:
		frappe.throw(_("Choose users from the list."))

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


# ── edit an order ────────────────────────────────────────────────────────────
# Only the creator edits. Every edit waits for approval again: a draft is changed in place, an
# approved order is cancelled and replaced by its amended version, because ERPNext does not allow
# changing the lines of a submitted order this way.

# Set by the form, so an empty value clears the old one.
FORM_FIELDS = {
	"company", "currency", "supplier", "title", "schedule_date", "set_warehouse", "project",
	"order_confirmation_no", "order_confirmation_date", "cost_center", "custom_quick_po_request_id",
	"custom_approval_status", "custom_approval_by", "custom_approval_on", "custom_rejection_reason",
	"custom_mode_of_payment", "custom_quick_po_note", "custom_quick_po_requested_for", "items", "taxes",
	"payment_schedule",
}
KEEP_FIELDS = {"naming_series", "amended_from", "transaction_date", "status"}


def _editable(r):
	"""Waiting, rejected, or approved with nothing received or billed yet."""
	if r.docstatus == 0:
		return r.custom_approval_status in ("Pending", "Rejected")
	return (
		r.docstatus == 1
		and r.status not in ("Closed", "On Hold", "Completed")
		and not flt(r.per_received)
		and not flt(r.per_billed)
	)


def _charge_values(po, settings):
	"""Shipping and sales tax of the order as the form shows them. None if it has any other charge."""
	out = {"shipping": 0, "sales_tax": 0}
	labels = {_("Shipping"): ("shipping", settings.shipping_account),
		_("Sales tax"): ("sales_tax", settings.sales_tax_account)}
	for t in po.taxes:
		key, account = labels.get(t.description, (None, None))
		if not key or t.account_head != account or t.charge_type != "Actual" or out[key]:
			return None
		out[key] = flt(t.tax_amount, 2)
	return out


def _check_editable(po, settings, lock=False):
	"""Stop if the order cannot be edited here, and say why."""
	if not po.custom_quick_po or po.custom_quick_po_user != frappe.session.user or po.company not in _companies():
		frappe.throw(_("Only the person who made this order can edit it."), frappe.PermissionError)
	if not _editable(po):
		frappe.throw(_("This order can no longer be edited."))
	if po.docstatus == 1:
		tail = " limit 1" + (" for update" if lock else "")
		linked = (
			("Purchase Receipt", """select pr.name from `tabPurchase Receipt Item` i
				join `tabPurchase Receipt` pr on pr.name = i.parent
				where i.purchase_order = %s and pr.docstatus < 2
					and not (pr.docstatus = 0 and ifnull(pr.custom_approval_status, '') = 'Rejected')"""),
			("Purchase Invoice", """select parent from `tabPurchase Invoice Item`
				where purchase_order = %s and docstatus < 2"""),
			("Payment Entry", """select parent from `tabPayment Entry Reference`
				where reference_doctype = 'Purchase Order' and reference_name = %s and docstatus < 2"""),
			(SAFE, f"select name from `tab{SAFE}` where purchase_order = %s and docstatus < 2"),
		)
		for doctype, query in linked:
			found = frappe.db.sql(query + tail, po.name)
			if found:
				frappe.throw(
					_("This order cannot be edited because {0} {1} was made from it.").format(_(doctype), found[0][0])
				)
		if flt(po.advance_paid):
			frappe.throw(_("This order cannot be edited because it has a payment."))
	# Details the form cannot show would be lost on saving.
	if (
		_charge_values(po, settings) is None
		or flt(po.discount_amount)
		or po.currency != frappe.get_cached_value("Company", po.company, "default_currency")
		or any(
			flt(i.conversion_factor) != 1 or i.material_request or i.sales_order or i.supplier_quotation
			for i in po.items
		)
	):
		frappe.throw(_("This order was changed in ERPNext, so it must be edited there. Contact finance."))


@frappe.whitelist()
def get_order_for_edit(name=None):
	"""The order as values of the form."""
	_settings()
	_get_visible(name, None)
	po = frappe.get_doc("Purchase Order", cstr(name))
	settings = _settings(po.company)
	_check_editable(po, settings)
	supplier = frappe.db.get_value(
		"Supplier", po.supplier, ["disabled", "custom_hide_from_quick_po"], as_dict=True
	)
	lines = [x for x in (_line_for_form(i, settings) for i in po.items) if x]
	project = po.project or next((i.project for i in po.items if i.project), None)
	if project and frappe.db.get_value("Project", project, "status") != "Open":
		project = None
	users = {x.name for x in _users()}
	return {
		"name": po.name,
		"modified": cstr(po.modified),
		"approval": "Approved" if po.docstatus == 1 else po.custom_approval_status,
		"company": po.company,
		"supplier": po.supplier if not supplier.disabled and not supplier.custom_hide_from_quick_po else None,
		"requested_for": [u for u in _requested_for([po.name]).get(po.name, []) if u in users],
		"order_no": cstr(po.order_confirmation_no),
		"arriving_by": cstr(po.schedule_date),
		"warehouse": po.set_warehouse if po.set_warehouse in _warehouses(settings) else "",
		"project": project or "",
		"payment": po.custom_mode_of_payment
			if po.custom_mode_of_payment
			and frappe.db.get_value("Mode of Payment", po.custom_mode_of_payment, "enabled") else "",
		"note": cstr(po.custom_quick_po_note),
		"receipt": _receipt_file(po.name, "file_name"),
		"lines": lines,
		"skipped": len(po.items) - len(lines),
		**_charge_values(po, settings),
	}


def _receipt_file(po_name, field="name"):
	return frappe.db.get_value(
		"File",
		{"attached_to_doctype": "Purchase Order", "attached_to_name": po_name, "is_folder": 0},
		field,
		order_by="creation asc",
	)


@frappe.whitelist(methods=["POST"])
def update_order(name, modified, payload):
	"""Save an edited order. It waits for approval again."""
	data = frappe._dict(frappe.parse_json(payload) or {})
	settings = _settings(data.company)
	user = frappe.session.user
	request_id = cstr(data.request_id).strip()[:140]
	if not request_id:
		frappe.throw(_("Reload the page and try again."))
	done = _done(request_id, user)
	if done:
		return done

	# The lock makes an approval, a receipt or a second click wait.
	latest = frappe.db.get_value("Purchase Order", cstr(name), "modified", for_update=True)
	done = _done(request_id, user, for_update=True)
	if done:
		return done
	if not latest:
		frappe.throw(_("You cannot open this order."), frappe.PermissionError)
	old = frappe.get_doc("Purchase Order", cstr(name))
	_check_editable(old, _settings(old.company), lock=True)
	if cstr(latest) != cstr(modified) or cstr(old.modified) != cstr(modified):
		frappe.throw(_("This order has changed. Refresh and review it again."))

	validate_header(data, settings)
	supplier = get_or_create_supplier(data, settings)
	frappe.db.get_value("Supplier", supplier, "name", for_update=True)
	order_no = cstr(data.order_no).strip()[:140]
	check_order_no(settings.company, supplier, order_no, exclude=old.name)

	new = build_order(data, settings, supplier, order_no, user, request_id)
	if order_no and order_no == old.order_confirmation_no:
		new.order_confirmation_date = old.order_confirmation_date
	was_approved = old.docstatus == 1
	old_total = flt(old.grand_total)
	if was_approved:
		old.flags.ignore_permissions = True
		old.cancel()
		new.amended_from = old.name
		po = new
		po.flags.quick_po_create = True
		po.insert(ignore_permissions=True)
	else:
		po = old
		same_party = po.supplier == new.supplier and po.company == new.company
		for df in po.meta.fields:
			field = df.fieldname
			if field in KEEP_FIELDS or df.fieldtype in frappe.model.no_value_fields and field not in FORM_FIELDS:
				continue
			value = new.get(field)
			if field in FORM_FIELDS or value or not same_party:
				if df.fieldtype in frappe.model.table_fields:
					value = [frappe._dict(row.as_dict(no_default_fields=True)) for row in value or []]
				po.set(field, value)
		po.flags.quick_po_create = True
		po.flags.ignore_permissions = True
		po.save()

	if abs(flt(po.grand_total) - flt(data.expected_total)) > 0.01:
		frappe.throw(_("The total has changed. Review the order and try again."))

	if data.receipt_file:
		# A new file replaces the one shown; a cancelled order keeps its own.
		before = _receipt_file(po.name)
		attach_receipt(po, data.receipt_file, user)
		if before and before != data.receipt_file:
			frappe.delete_doc("File", before, ignore_permissions=True)
	frappe.enqueue(
		NOTIFY_NEW, po=po.name, actor=user, edited=1, old_total=old_total, enqueue_after_commit=True
	)
	return {"name": po.name, "company": po.company, "supplier": po.supplier, "supplier_name": po.supplier_name,
		"grand_total": po.grand_total, "edited": 1}


# ── approval ─────────────────────────────────────────────────────────────────


@frappe.whitelist(methods=["POST"])
def decide_order(name, action, modified, reason=None):
	_check_user()
	frappe.only_for(APPROVER)
	reason = cstr(reason).strip()[:140]
	if action not in ("approve", "reject"):
		frappe.throw(_("Reload the page and try again."))
	if action == "reject" and not reason:
		frappe.throw(_("Enter a reason."))

	# The lock makes a second approver wait, then fail the check below.
	frappe.db.get_value("Purchase Order", cstr(name), "name", for_update=True)
	po = frappe.get_doc("Purchase Order", cstr(name))
	if not po.custom_quick_po or po.company not in _companies():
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
	frappe.enqueue(NOTIFY_DECISION, po=po.name, actor=frappe.session.user, enqueue_after_commit=True)
	return {"name": po.name, "status": po.custom_approval_status}


@frappe.whitelist()
def find_order_no(supplier=None, order_no=None, exclude=None, company=None):
	"""The order that already has this supplier order number, for the warning shown while typing.
	check_order_no() is the real check when the number is saved."""
	if exclude and not company:  # adding a number to an existing order: that order's company counts
		company = frappe.db.get_value("Purchase Order", cstr(exclude), "company")
	settings = _settings(company)
	order_no = cstr(order_no).strip()[:140]
	if not order_no or not supplier:
		return None
	found = frappe.db.sql(
		"""select name from `tabPurchase Order`
		where company = %(company)s and supplier = %(supplier)s and order_confirmation_no = %(no)s
			and docstatus < 2 and ifnull(custom_approval_status, '') != 'Rejected'
			and name != %(exclude)s
		limit 1""",
		{"company": settings.company, "supplier": cstr(supplier), "no": order_no, "exclude": cstr(exclude)},
	)
	return found[0][0] if found else None


@frappe.whitelist(methods=["POST"])
def set_order_number(name, order_no):
	_settings()
	order_no = cstr(order_no).strip()[:140]
	if not order_no:
		frappe.throw(_("Enter the order number."))
	po = frappe.db.get_value(
		"Purchase Order",
		{"name": cstr(name), "custom_quick_po": 1, "company": ["in", _companies()]},
		["name", "company", "supplier", "docstatus", "custom_quick_po_user", "order_confirmation_no"],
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
	check_order_no(po.company, po.supplier, order_no, exclude=po.name)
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
		# Amend copies the unique request ID, which would stop the save.
		if doc.amended_from:
			doc.custom_quick_po_request_id = None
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
# Sent from a background job after the commit. A failure is logged and undoes nothing.


def _approvers():
	"""Enabled desk users with the approver role. Administrator is never notified."""
	return frappe.db.sql_list(
		"""select distinct u.name from `tabUser` u
		join `tabHas Role` hr on hr.parent = u.name and hr.parenttype = 'User'
		where hr.role = %s and u.enabled = 1 and u.user_type = 'System User'
			and u.name not in ('Administrator', 'Guest')
		order by u.name""",
		APPROVER,
	)


def _recipients(users, actor=None):
	out = []
	for u in users:
		# Nobody is told about their own request or decision.
		if not u or u in ("Administrator", "Guest") or u == actor or u in out:
			continue
		if cint(frappe.db.get_value("User", u, "enabled")):
			out.append(u)
	return out


def _send_email_on():
	"""Send Email in Quick PO Settings. On until it has been saved off."""
	row = frappe.db.sql(
		"select value from `tabSingles` where doctype = %s and field = 'send_email'", SETTINGS
	)
	return not row or bool(cint(row[0][0]))


def _button(url, label):
	return (
		f"<p style='margin:18px 0'><a href='{url}' style='display:inline-block;padding:10px 18px;"
		"border-radius:20px;background:#4d129e;color:#fff;text-decoration:none;font-weight:600'>"
		f"{escape_html(label)}</a></p>"
	)


def _send(users, subject, html, doctype, name, link, actor=None):
	users = _recipients(users, actor)
	if not users:
		return
	if _send_email_on():
		frappe.sendmail(
			recipients=users, subject=subject, message=html,
			reference_doctype=doctype, reference_name=name,
		)
	for u in users:
		frappe.get_doc(
			{
				"doctype": "Notification Log",
				"for_user": u,
				"from_user": actor if actor and actor != "Administrator" else None,
				"type": "Alert",
				"document_type": doctype,
				"document_name": name,
				"subject": subject,
				"email_content": html,
				"link": link,
			}
		).insert(ignore_permissions=True)


def _safely(fn, *args):
	try:
		fn(*args)
	except Exception:
		frappe.log_error(title="Quick PO notification failed")


def _summary(doc, who_field="custom_quick_po_user"):
	total = fmt_money(doc.grand_total, currency=doc.currency)
	who = get_fullname(doc.get(who_field) or doc.owner)
	lines = "".join(
		f"<li>{escape_html(fmt_qty(i.qty))} {escape_html(i.uom or '')} x {escape_html(i.item_name)}</li>"
		for i in doc.items
	)
	return total, who, lines


def fmt_qty(qty):
	return "{:g}".format(flt(qty, 3))


def _order_link(name):
	return f"{PAGE_URL}?order={name}"


def _receipt_link(name):
	return f"{PAGE_URL}?receipt={name}"


def notify_new(po, actor=None, edited=0, old_total=0):
	_safely(_notify_new, po, actor, edited, old_total)


def _notify_new(po, actor, edited=0, old_total=0):
	doc = frappe.get_doc("Purchase Order", po)
	total, who, lines = _summary(doc)
	link = _order_link(doc.name)
	if edited:
		was = fmt_money(old_total, currency=doc.currency)
		change = f"<p>This order was edited and needs approval again. The total was {was}, it is now {total}."
		if doc.amended_from:
			change += f" It replaces {escape_html(doc.amended_from)}, which is cancelled."
		change += "</p>"
	else:
		change = ""
	html = change + (
		f"<p>{escape_html(who)} asks to buy from {escape_html(doc.supplier_name)} for {escape_html(doc.company)}, {total}. "
		f"Order {escape_html(doc.name)} is waiting for approval.</p><ul>{lines}</ul>"
		+ (f"<p>Order number: {escape_html(doc.order_confirmation_no)}</p>" if doc.order_confirmation_no else "")
		+ (f"<p>Note: {escape_html(doc.custom_quick_po_note)}</p>" if doc.custom_quick_po_note else "")
		+ _button(get_url(link), _("Open order {0}").format(doc.name))
	)
	_send(
		_approvers(),
		(_("Approve edited order {0}: {1}, {2}, {3}") if edited else _("Approve {0}: {1}, {2}, {3}")).format(doc.name, who, doc.supplier_name, total),
		html, "Purchase Order", doc.name, link, actor or doc.custom_quick_po_user,
	)


def notify_decision(po, actor=None):
	_safely(_notify_decision, po, actor)


def _notify_decision(po, actor):
	doc = frappe.get_doc("Purchase Order", po)
	total, who, lines = _summary(doc)
	by = get_fullname(doc.custom_approval_by)
	link = _order_link(doc.name)
	if doc.custom_approval_status == "Approved":
		subject = _("Approved: {0}, {1}, {2}").format(doc.name, doc.supplier_name, total)
		body = (
			f"<p>{escape_html(by)} approved {escape_html(doc.name)} for {escape_html(doc.supplier_name)}, "
			f"{total}. You can buy it now.</p>"
		)
	else:
		subject = _("Rejected: {0}, {1}, {2}").format(doc.name, doc.supplier_name, total)
		body = (
			f"<p>{escape_html(by)} rejected {escape_html(doc.name)} for "
			f"{escape_html(doc.supplier_name)}, {total}.</p>"
			f"<p>Reason: {escape_html(doc.custom_rejection_reason)}</p>"
		)
	body += f"<ul>{lines}</ul>" + _button(get_url(link), _("Open order {0}").format(doc.name))
	_send([doc.custom_quick_po_user], subject, body, "Purchase Order", doc.name, link,
		actor or doc.custom_approval_by)


def _orders_text(doc):
	orders = []
	for i in doc.items:
		if i.purchase_order and i.purchase_order not in orders:
			orders.append(i.purchase_order)
	return ", ".join(orders)


def notify_receipt_new(pr, actor=None):
	_safely(_notify_receipt_new, pr, actor)


def _notify_receipt_new(pr, actor):
	doc = frappe.get_doc("Purchase Receipt", pr)
	total, who, lines = _summary(doc)
	link = _receipt_link(doc.name)
	html = (
		f"<p>{escape_html(who)} received goods from {escape_html(doc.supplier_name)}, {total}, "
		f"for order {escape_html(_orders_text(doc))}. Receipt {escape_html(doc.name)} is waiting "
		f"for approval.</p><ul>{lines}</ul>"
		+ _button(get_url(link), _("Open receipt {0}").format(doc.name))
	)
	_send(
		_approvers(),
		_("Approve receipt {0}: {1}, {2}, {3}").format(doc.name, who, doc.supplier_name, total),
		html, "Purchase Receipt", doc.name, link, actor or doc.custom_quick_po_user,
	)


def notify_receipt_decision(pr, actor=None):
	_safely(_notify_receipt_decision, pr, actor)


def _notify_receipt_decision(pr, actor):
	doc = frappe.get_doc("Purchase Receipt", pr)
	total, who, lines = _summary(doc)
	by = get_fullname(doc.custom_approval_by)
	link = _receipt_link(doc.name)
	orders = escape_html(_orders_text(doc))
	if doc.custom_approval_status == "Approved":
		subject = _("Receipt approved: {0}, {1}, {2}").format(doc.name, doc.supplier_name, total)
		body = (
			f"<p>{escape_html(by)} approved receipt {escape_html(doc.name)} for order {orders}, "
			f"{escape_html(doc.supplier_name)}, {total}. It is now recorded in ERPNext.</p>"
		)
	else:
		subject = _("Receipt rejected: {0}, {1}, {2}").format(doc.name, doc.supplier_name, total)
		body = (
			f"<p>{escape_html(by)} rejected receipt {escape_html(doc.name)} for order {orders}, "
			f"{escape_html(doc.supplier_name)}, {total}. Its quantities are open again.</p>"
			f"<p>Reason: {escape_html(doc.custom_rejection_reason)}</p>"
		)
	body += f"<ul>{lines}</ul>" + _button(get_url(link), _("Open receipt {0}").format(doc.name))
	_send([doc.custom_quick_po_user], subject, body, "Purchase Receipt", doc.name, link,
		actor or doc.custom_approval_by)
