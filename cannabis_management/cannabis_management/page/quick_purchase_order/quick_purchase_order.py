# Copyright (c) 2026, alltechvirtual.com and contributors
"""Quick Purchase Order: one desk page where a buyer records what he bought.

The server builds and submits a standard Purchase Order. The user needs no Purchase or
Accounts role: every method checks the Quick PO User role itself, the company, accounts,
cost center and fallback items always come from Quick PO Settings, and ignore_permissions
is used only on the Supplier, Purchase Order and File this page creates.
Spec: "Quick Purchase Order: development spec", M.Huzaifa, Dec 22 2026.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, flt, fmt_money, getdate, nowdate

ROLES = ("Quick PO User", "System Manager")
SETTINGS = "Quick PO Settings"
MAX_FILE_BYTES = 10 * 1024 * 1024
FILE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp", "heic", "heif", "pdf"}
MAX_LINES = 50
PAGE_SIZE = 20
MAX_NOTE = 500


# ── shared helpers ───────────────────────────────────────────────────────────


def _settings():
	frappe.only_for(ROLES)
	settings = frappe.get_cached_doc(SETTINGS)
	if not settings.company or not settings.cost_center or not settings.default_warehouse:
		frappe.throw(_("Quick PO is not set up. Contact finance."))
	return settings


def _group_tree(groups):
	"""The given item groups and all their sub-groups."""
	out = set()
	for group in groups:
		bounds = frappe.db.get_value("Item Group", group, ["lft", "rgt"])
		if not bounds:
			continue
		out.update(
			frappe.get_all(
				"Item Group",
				filters={"lft": [">=", bounds[0]], "rgt": ["<=", bounds[1]]},
				pluck="name",
			)
		)
	return out


def _types(settings):
	"""type_key -> row dict with the expanded item group set."""
	types = {}
	for row in settings.item_types:
		groups = [g.strip() for g in cstr(row.item_groups).splitlines() if g.strip()]
		types[row.type_key] = frappe._dict(
			key=row.type_key,
			label=row.label,
			select_from_items=cint(row.select_from_items),
			groups=_group_tree(groups),
			fallback_item=row.fallback_item,
			expense_account=row.expense_account,
			requires_project=cint(row.requires_project),
		)
	return types


def _owner_type(types, item_group):
	"""The item type whose item groups hold this group (select-from-items types first)."""
	ordered = sorted(types.values(), key=lambda t: -t.select_from_items)
	return next((t for t in ordered if item_group in t.groups), None)


def _all_groups(types):
	out = set()
	for t in types.values():
		out |= t.groups
	return out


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


# ── read methods ─────────────────────────────────────────────────────────────


@frappe.whitelist()
def get_context():
	settings = _settings()
	company = settings.company
	types = _types(settings)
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
	order_count = frappe.db.count(
		"Purchase Order",
		{
			"custom_quick_po": 1,
			"custom_quick_po_user": frappe.session.user,
			"company": company,
			"docstatus": ["in", [1, 2]],
		},
	)
	return {
		"company": company,
		"currency": frappe.get_cached_value("Company", company, "default_currency"),
		"suppliers": suppliers,
		"item_types": [
			{
				"key": t.key,
				"label": t.label,
				"select_from_items": t.select_from_items,
				"requires_project": t.requires_project,
				"ready": bool(t.fallback_item or t.select_from_items),
			}
			for t in types.values()
		],
		"warehouses": _warehouses(settings),
		"default_warehouse": settings.default_warehouse,
		"payment_methods": payment_methods,
		"projects": projects,
		"today": nowdate(),
		"arriving_by": add_days(nowdate(), 3),
		"limit": flt(settings.max_order_amount),
		"allow_new_supplier": cint(settings.allow_new_supplier),
		"shipping_ready": bool(settings.shipping_account),
		"sales_tax_ready": bool(settings.sales_tax_account),
		"order_count": order_count,
		"item_groups": frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", order_by="name asc"),
		"uoms": frappe.get_all("UOM", filters={"enabled": 1}, pluck="name", order_by="name asc"),
		"new_item_defaults": _new_item_defaults(types),
	}


def _new_item_defaults(types):
	"""Item group and stock flag the Create item dialog starts with, per item type."""
	out = {}
	for t in types.values():
		group = None
		leaves = [g for g in t.groups if not frappe.get_cached_value("Item Group", g, "is_group")]
		if leaves:
			counts = dict(frappe.db.sql(
				"select item_group, count(*) from tabItem where item_group in %(g)s group by item_group",
				{"g": tuple(leaves)},
			))
			group = max(leaves, key=lambda g: counts.get(g, 0))
		elif t.fallback_item:
			group = frappe.get_cached_value("Item", t.fallback_item, "item_group")
		stock = 0
		if group:
			stock = cint(frappe.db.sql(
				"select coalesce(sum(is_stock_item) * 2 > count(*), 0) from tabItem where item_group = %s and disabled = 0",
				group,
			)[0][0])
		out[t.key] = {"item_group": group or "", "is_stock_item": stock}
	return out


@frappe.whitelist(methods=["POST"])
def create_item(payload):
	"""Create a purchasable item from the page's Create item dialog. Returns it like search_items."""
	settings = _settings()
	data = frappe._dict(frappe.parse_json(payload) or {})
	name = " ".join(cstr(data.item_name).split())
	if len(name) < 2 or len(name) > 140:
		frappe.throw(_("Enter an item name of 2 to 140 characters."))
	group = cstr(data.item_group).strip()
	if not group or frappe.db.get_value("Item Group", group, "is_group") != 0:
		frappe.throw(_("Choose an item group from the list."))
	uom = cstr(data.stock_uom).strip() or "Nos"
	if not frappe.db.get_value("UOM", uom, "enabled"):
		frappe.throw(_("Choose a unit from the list."))
	types = _types(settings)

	existing = frappe.db.sql(
		"""select name from `tabItem` where disabled = 0 and lower(item_name) = lower(%s)
		order by is_purchase_item desc limit 1""",
		name,
	)
	if existing:
		code = existing[0][0]
		if not frappe.db.get_value("Item", code, "is_purchase_item"):
			frappe.throw(_("{0} already exists but cannot be purchased. Contact finance.").format(name))
	else:
		doc = frappe.get_doc(
			{
				"doctype": "Item",
				"item_name": name,
				"item_group": group,
				"stock_uom": uom,
				"is_stock_item": 1 if cint(data.is_stock_item) else 0,
				"include_item_in_manufacturing": 0,
				"is_purchase_item": 1,
				"is_sales_item": 0,
				"description": cstr(data.description).strip()[:1000] or name,
			}
		)
		doc.insert(ignore_permissions=True)
		code = doc.name
	item = frappe.db.get_value(
		"Item", code, ["name as item_code", "item_name", "stock_uom", "is_stock_item", "item_group"], as_dict=True
	)
	owner = _owner_type(types, item.item_group)
	item.type_key = owner.key if owner else cstr(data.type_key)
	item.last_rate = _last_rates(settings.company, [code]).get(code, 0)
	item.created = not existing
	return item


@frappe.whitelist()
def search_items(txt=None, type_key=None):
	settings = _settings()
	types = _types(settings)
	txt = cstr(txt).strip()
	if len(txt) < 2:
		return []
	t = types.get(cstr(type_key))
	values = {"q": _like(txt), "start": _like(txt)[1:], "exact": txt}
	cond = ""
	if t and t.select_from_items:
		if not t.groups:
			return []
		cond += " and item_group in %(groups)s"
		values["groups"] = tuple(t.groups)
	fallbacks = [x.fallback_item for x in types.values() if x.fallback_item]
	if fallbacks:
		cond += " and name not in %(fallbacks)s"
		values["fallbacks"] = tuple(fallbacks)
	rows = frappe.db.sql(
		f"""select name as item_code, item_name, stock_uom, is_stock_item
		from `tabItem`
		where disabled = 0 and is_purchase_item = 1 and has_variants = 0
			and (name like %(q)s or item_name like %(q)s) {cond}
		order by (item_name = %(exact)s) desc, (item_name like %(start)s) desc, item_name asc
		limit 6""",
		values,
		as_dict=True,
	)
	rates = _last_rates(settings.company, [r.item_code for r in rows])
	for r in rows:
		owner = _owner_type(types, frappe.db.get_value("Item", r.item_code, "item_group"))
		r.type_key = owner.key if owner else cstr(type_key)
		r.last_rate = rates.get(r.item_code) or flt(
			frappe.db.get_value("Item", r.item_code, "last_purchase_rate")
		)
	return rows


@frappe.whitelist()
def get_buy_again(supplier=None):
	settings = _settings()
	supplier = cstr(supplier).strip()
	if not supplier or not frappe.db.exists("Supplier", supplier):
		return []
	types = _types(settings)
	fallbacks = {t.fallback_item: t.key for t in types.values() if t.fallback_item}
	allowed = _all_groups(types)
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
		line = _line_for_form(r, types, fallbacks, allowed)
		key = (line["item_code"] or "", line["text"].lower())
		if key in seen or not line["text"]:
			continue
		seen.add(key)
		out.append(line)
		if len(out) == 6:
			break
	return out


def _line_for_form(row, types, fallbacks, allowed):
	"""A Purchase Order Item as a line of the form: free text for fallback items."""
	type_key = row.custom_quick_po_type if row.custom_quick_po_type in types else None
	item_code = row.item_code
	owner = _owner_type(types, row.item_group)
	if owner and owner.select_from_items:
		type_key = owner.key
	if not type_key:
		type_key = fallbacks.get(row.item_code) or (owner.key if owner else None) or ("misc" if "misc" in types else None)
	return {
		"item_code": item_code,
		"is_stock_item": cint(frappe.get_cached_value("Item", item_code, "is_stock_item")) if item_code else 0,
		"text": cstr(row.item_name),
		"type_key": type_key or next(iter(types), None),
		"rate": flt(row.rate, 3),
		"qty": flt(row.get("qty")) or 1,
		"uom": row.stock_uom,
	}


@frappe.whitelist()
def my_orders(search=None, status=None, start=0):
	settings = _settings()
	start = max(cint(start), 0)
	cond = ""
	values = {
		"user": frappe.session.user,
		"company": settings.company,
		"start": start,
		"size": PAGE_SIZE + 1,
	}
	if cstr(search).strip():
		values["q"] = _like(search)
		cond += """ and (po.name like %(q)s or po.supplier like %(q)s or po.supplier_name like %(q)s
			or po.order_confirmation_no like %(q)s
			or exists (select 1 from `tabPurchase Order Item` i where i.parent = po.name
				and (i.item_name like %(q)s or i.item_code like %(q)s)))"""
	if status == "On the way":
		cond += " and po.docstatus = 1 and po.status != 'Closed' and po.per_received < 100"
	elif status == "Received":
		cond += " and po.docstatus = 1 and po.status != 'Closed' and po.per_received >= 100"
	rows = frappe.db.sql(
		f"""select po.name, po.supplier, po.supplier_name, po.transaction_date, po.schedule_date,
			po.order_confirmation_no, po.grand_total, po.currency, po.docstatus, po.status, po.per_received
		from `tabPurchase Order` po
		where po.custom_quick_po = 1 and po.custom_quick_po_user = %(user)s
			and po.company = %(company)s and po.docstatus in (1, 2) {cond}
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
			lines.setdefault(i.parent, []).append(
				{"text": i.item_name, "qty": flt(i.qty), "uom": i.stock_uom}
			)
	out = []
	for r in rows:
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
				"status": _status_label(r),
				"lines": lines.get(r.name, []),
			}
		)
	return {"orders": out, "has_more": has_more}


def _status_label(r):
	if r.docstatus == 2:
		return "Cancelled"
	if r.status == "Closed":
		return "Closed"
	if flt(r.per_received) >= 100:
		return "Received"
	if flt(r.per_received) > 0:
		return "Partly received"
	return "On the way"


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
		["name", "supplier"],
		as_dict=True,
	)
	if not po:
		frappe.throw(_("You can only reorder your own orders."), frappe.PermissionError)
	types = _types(settings)
	fallbacks = {t.fallback_item: t.key for t in types.values() if t.fallback_item}
	allowed = _all_groups(types)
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
	return {
		"supplier": po.supplier if ok else None,
		"lines": [_line_for_form(i, types, fallbacks, allowed) for i in items],
	}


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

	types = _types(settings)
	validate_header(data, settings, types)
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
			"custom_mode_of_payment": data.mode_of_payment or None,
			"custom_quick_po_note": cstr(data.note).strip()[:MAX_NOTE] or None,
		}
	)
	for line in data.lines:
		po.append("items", build_line(frappe._dict(line), data, settings, types))
	if not any(row.project for row in po.items):
		po.project = None
	add_charge(po, _("Shipping"), data.shipping, settings.shipping_account, settings,
		_("Shipping is not set up. Contact finance."))
	add_charge(po, _("Sales tax"), data.sales_tax, settings.sales_tax_account, settings,
		_("Sales tax is not set up. Contact finance."))

	try:
		po.insert(ignore_permissions=True)
	except frappe.DuplicateEntryError:
		done = _done(request_id, user, for_update=True)
		if done:
			return done
		raise

	if abs(flt(po.grand_total) - flt(data.expected_total)) > 0.01:
		frappe.throw(_("The total has changed. Review the order and try again."))
	limit = flt(settings.max_order_amount)
	if limit and flt(po.grand_total) > limit:
		frappe.throw(
			_("This order is above your limit of {0}. Contact finance.").format(
				fmt_money(limit, currency=po.currency)
			)
		)

	attach_receipt(po, data.receipt_file, user)
	po.submit()
	if settings.notify_users:
		frappe.enqueue(
			"cannabis_management.cannabis_management.page.quick_purchase_order.quick_purchase_order.notify",
			po=po.name,
			enqueue_after_commit=True,
		)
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


def validate_header(data, settings, types):
	lines = data.lines
	if not isinstance(lines, list) or not lines:
		frappe.throw(_("Add at least one item."))
	if len(lines) > MAX_LINES:
		frappe.throw(_("An order can have at most {0} items.").format(MAX_LINES))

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

	if any(not isinstance(l, dict) for l in lines):
		frappe.throw(_("Reload the page and try again."))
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

	note = cstr(data.note)
	if len(note) > MAX_NOTE:
		frappe.throw(_("The note can have at most {0} characters.").format(MAX_NOTE))


def get_or_create_supplier(data, settings):
	name = cstr(data.supplier).strip()
	new_name = cstr(data.new_supplier).strip()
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


def check_order_no(company, supplier, order_no):
	if not order_no:
		if cint(frappe.db.get_value("Supplier", supplier, "custom_quick_po_order_no_required")):
			frappe.throw(_("Enter the order number."))
		return
	# A locking read also sees orders committed after this request started.
	existing = frappe.db.get_value(
		"Purchase Order",
		{
			"company": company,
			"supplier": supplier,
			"order_confirmation_no": order_no,
			"docstatus": ["<", 2],
		},
		"name",
		for_update=True,
	)
	if existing:
		frappe.throw(_("This order number is already on {0}.").format(existing))


def build_line(line, data, settings, types):
	t = types.get(cstr(line.type_key))
	if not t:
		frappe.throw(_("This item type is not set up. Contact finance."))
	qty = flt(line.qty, 3)
	rate = flt(line.rate, 3)
	text = cstr(line.text).strip()
	if qty <= 0:
		frappe.throw(_("Enter a quantity above 0."))
	if rate <= 0:
		frappe.throw(_("Enter a price above 0."))

	row = frappe._dict(
		qty=qty,
		rate=rate,
		schedule_date=getdate(data.arriving_by),
		warehouse=data.warehouse,
		cost_center=settings.cost_center,
		conversion_factor=1,
		custom_quick_po_type=t.key,
	)
	item_code = cstr(line.item_code).strip()
	if item_code and item_code != t.fallback_item:
		item = frappe.db.get_value(
			"Item",
			item_code,
			["name", "item_name", "description", "stock_uom", "disabled", "is_purchase_item",
				"item_group", "has_variants"],
			as_dict=True,
		)
		if (
			not item
			or item.disabled
			or item.has_variants
			or not item.is_purchase_item
			or (t.select_from_items and item.item_group not in t.groups)
		):
			frappe.throw(_("Select an item from the list for {0}.").format(t.label))
		# The item's own type decides the project rule, so a fresh frozen item picked
		# under another type still needs a project.
		owner = _owner_type(types, item.item_group)
		if owner and owner.requires_project:
			t = owner
			row.custom_quick_po_type = owner.key
		row.update(
			item_code=item.name,
			item_name=item.item_name,
			description=item.description or item.item_name,
			uom=item.stock_uom,
			stock_uom=item.stock_uom,
		)
	else:
		if t.select_from_items:
			frappe.throw(_("Select an item from the list for {0}.").format(t.label))
		if not t.fallback_item:
			frappe.throw(_("This item type is not set up. Contact finance."))
		if not text:
			frappe.throw(_("Enter what you bought."))
		uom = frappe.db.get_value("Item", t.fallback_item, "stock_uom")
		row.update(
			item_code=t.fallback_item,
			item_name=text[:140],
			description=text,
			uom=uom,
			stock_uom=uom,
		)
		if t.expense_account:
			row.expense_account = t.expense_account
	if t.requires_project:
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


def notify(po):
	settings = frappe.get_cached_doc(SETTINGS)
	recipients = [r.user for r in settings.notify_users if r.user]
	if not recipients:
		return
	doc = frappe.get_doc("Purchase Order", po)
	total = fmt_money(doc.grand_total, currency=doc.currency)
	lines = "".join(
		f"<li>{frappe.utils.escape_html(cstr(i.qty))} x {frappe.utils.escape_html(i.item_name)}</li>"
		for i in doc.items
	)
	who = frappe.utils.get_fullname(doc.custom_quick_po_user or doc.owner)
	frappe.sendmail(
		recipients=recipients,
		subject=_("Quick PO {0}: {1}, {2}").format(doc.name, doc.supplier_name, total),
		message=(
			f"<p>{frappe.utils.escape_html(who)} submitted "
			f"<a href='{frappe.utils.get_url_to_form('Purchase Order', doc.name)}'>{doc.name}</a> "
			f"for {frappe.utils.escape_html(doc.supplier_name)}, {total}.</p><ul>{lines}</ul>"
			+ (f"<p>Order number: {frappe.utils.escape_html(doc.order_confirmation_no)}</p>" if doc.order_confirmation_no else "")
			+ (f"<p>Note: {frappe.utils.escape_html(doc.custom_quick_po_note)}</p>" if doc.custom_quick_po_note else "")
		),
		reference_doctype="Purchase Order",
		reference_name=doc.name,
	)
