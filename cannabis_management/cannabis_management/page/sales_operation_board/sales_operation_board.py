# Sales Operation Board (/app/sales-operation-board): API for the page (Board, By Owner, Calendar, List).
# All rules (probability, weighted value, stage log, attention flags, stock) live in Python; the page only renders.

import json

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, nowdate

from cannabis_management import sales_ops

DT = sales_ops.DEAL
ACC = sales_ops.ACCOUNT

FIELDS = [
	"name", "account", "pipeline_account", "stage", "deal_owner", "priority", "contact_name", "phone", "email",
	"location_address", "license_number", "customer", "lead", "crm_lead", "next_step_due", "sample_date",
	"expected_close", "delivery_pickup", "stage_changed_on", "product_line", "tier", "form",
	"total_grams", "price_per_gram", "value_override", "deal_value", "probability", "weighted_value",
	"timeline", "status_detail", "samples", "copack", "hardware", "size_per_strain", "strain_profiles",
	"buyer_notes", "deal_notes", "next_steps", "fulfillment_notes", "ops_notes", "payment_terms",
	"lead_source", "lost_reason", "creation", "modified", "modified_by",
	"party_type", "supplier", "request_for_quotation", "purchase_order",
]

# Fields the page may change directly (drag and drop, inline edit, panel selectors, requirement prompts).
BUYER_FIELDS = {"account", "contact_name", "phone", "email", "location_address", "license_number", "customer", "lead", "pipeline_account", "supplier"}
PRODUCT_FIELDS = {"product_line", "tier", "total_grams", "price_per_gram", "deal_products", "value_override"}
NOTE_FIELDS = {"buyer_notes", "deal_notes", "next_steps", "fulfillment_notes", "ops_notes"}
# deal details filled in from the List view
DETAIL_FIELDS = {"timeline", "status_detail", "copack", "hardware", "payment_terms", "lead_source", "form", "size_per_strain", "strain_profiles"}
# Owners may change these only on their own deals (pipeline managers on any deal).
OWN_ONLY = BUYER_FIELDS | PRODUCT_FIELDS | NOTE_FIELDS | DETAIL_FIELDS
EDITABLE = {
	"stage", "deal_owner", "co_owners", "priority", "next_step_due", "sample_date", "expected_close",
	"delivery_pickup", "lost_reason", "samples",
} | OWN_ONLY
# New Deal dialog
CREATE_FIELDS = {
	"account", "pipeline_account", "customer", "stage", "deal_owner", "co_owners", "priority", "next_step_due",
	"product_line", "tier", "total_grams", "price_per_gram", "value_override", "deal_products", "party_type", "supplier",
}
REQ_FIELDS = ("product_line", "tier", "total_grams", "price_per_gram", "details")

# Accounts (Leads board)
ACC_FIELDS = [
	"name", "account_name", "lead_status", "account_owner", "next_step_due", "lead_source", "status_changed_on",
	"customer", "lead", "crm_lead", "contact_name", "phone", "email", "location_address", "license_number",
	"weekly_volume", "monthly_demand", "monthly_potential", "relationship_notes", "creation", "modified", "modified_by",
	"party_type", "supplier", "vendor_type",
]
ACC_EDITABLE = {
	"account_name", "lead_status", "account_owner", "co_owners", "next_step_due", "lead_source", "customer", "lead",
	"contact_name", "phone", "email", "location_address", "license_number", "relationship_notes", "volume",
	"supplier", "vendor_type",
}
ACC_CREATE = (ACC_EDITABLE - {"lead"}) | {"party_type"}
VOL_FIELDS = ("product_line", "tier", "activity", "weekly_volume", "wants_qty", "wants_per", "uom", "price", "notes")
VOL_NUM = ("weekly_volume", "wants_qty", "price")
VOL_LABELS = {
	"product_line": "Product line", "tier": "Tier", "activity": "They", "weekly_volume": "Volume / week", "wants_qty": "Wants",
	"wants_per": "Per", "uom": "Unit", "price": "Price", "notes": "Notes",
}
DATE_FIELDS = {"next_step_due", "sample_date", "expected_close", "delivery_pickup"}
FLOAT_FIELDS = {"total_grams", "price_per_gram", "value_override"}

# Activity tab: which Version changes become a line, and their labels.
DATE_LABELS = {
	"next_step_due": "Next follow-up", "sample_date": "Sample date",
	"expected_close": "Expected close", "delivery_pickup": "Delivery / pickup",
}
VALUE_LABELS = {"total_grams": "Total grams", "price_per_gram": "Price per gram", "value_override": "Manual deal value"}
REQ_LABELS = {"product_line": "Product line", "tier": "Tier", "total_grams": "Grams", "price_per_gram": "Price per gram", "details": "Details"}
# Version rows of the Deal Products table ("requirements" before 2 Dec 2026)
PRODUCT_TABLES = ("deal_products", "requirements")

# Export column order = Pipeline sheet of Matt's workbook. One row per deal: its Deal Products joined
# ("Cold Cure T2; VRR T1"), total grams over all rows, average price per gram.
EXPORT_COLUMNS = [
	("Account", "account"), ("Stage", "stage"), ("Owner", "owner_name"), ("Product Lines", "products_text"),
	("Form", "form"), ("Total Grams", "total_grams"), ("Price per Gram", "price_per_gram"),
	("Value Override", "value_override"), ("Deal Value", "deal_value"), ("Timeline", "timeline"),
	("Status Detail", "status_detail"), ("Samples", "samples"), ("Copack", "copack"), ("Hardware", "hardware"),
	("Size per Strain", "size_per_strain"), ("Strain Profiles", "strain_profiles"),
	("Buyer Notes / Requests", "buyer_notes"), ("Deal Notes", "deal_notes"), ("Next Steps to Close", "next_steps"),
	("Last Updated", "modified"), ("Lost Reason", "lost_reason"), ("Priority", "priority"),
	("Contact Name", "contact_name"), ("Phone", "phone"), ("Email", "email"),
	("Location / Address", "location_address"), ("License #", "license_number"), ("Customer", "customer"),
	("Win Probability %", "probability"), ("Weighted Value", "weighted_value"), ("Next Follow-up", "next_step_due"),
	("Sample Date", "sample_date"), ("Expected Close", "expected_close"), ("Delivery / Pickup", "delivery_pickup"),
	("Fulfillment Notes", "fulfillment_notes"), ("Ops Notes", "ops_notes"), ("Payment Terms", "payment_terms"),
	("Lead Source", "lead_source"), ("CRM Lead", "crm_lead"), ("ID", "name"),
]


def _line_tiers(s):
	"""{"VRR": ["T1", "T2", ...]} — the tiers mapped to each product line in Settings."""
	out = {name: [] for name in s.product_line_names}
	for r in s.product_lines:
		if r.tier and r.tier not in out[r.product_line]:
			out[r.product_line].append(r.tier)
	return out


def _settings_payload(s):
	return {
		"stages": s.stages,
		"first_stage": s.first_stage,
		"lead_statuses": s.lead_statuses,
		"first_status": s.first_status,
		"owners": [o for o in s.owners if o.active],
		"all_owners": s.owners,
		"product_lines": s.product_line_names,
		"line_tiers": _line_tiers(s),
		"line_units": s.line_units,
		"line_groups": s.line_groups,
		"lists": s.lists,
		"side": s.side,
		"hide_closed_after_days": s.hide_closed_after_days,
		# CC pre-filled in the deal Email button (Settings "CC on Pipeline Emails", minus No Email owners)
		"email_cc": sales_ops.email_cc_for(None, s),
	}


def _buyer_titles(deals):
	"""Readable names for linked Customers and Leads (the Lead ID alone means nothing to the team)."""
	leads = list({d.lead for d in deals if d.get("lead")})
	customers = list({d.customer for d in deals if d.get("customer")})
	lead_t = {}
	if leads:
		for r in frappe.get_all("Lead", filters={"name": ("in", leads)}, fields=["name", "company_name", "lead_name"]):
			lead_t[r.name] = r.company_name or r.lead_name or r.name
	cust_t = {}
	if customers:
		for r in frappe.get_all("Customer", filters={"name": ("in", customers)}, fields=["name", "customer_name"]):
			cust_t[r.name] = r.customer_name or r.name
	emails = sales_ops.customer_emails(customers)
	for d in deals:
		d.lead_title = lead_t.get(d.get("lead"), d.get("lead")) if d.get("lead") else None
		d.customer_title = cust_t.get(d.get("customer"), d.get("customer")) if d.get("customer") else None
		# the Email button writes to the deal's email, else the Customer's
		d.customer_email = emails.get(d.get("customer")) if d.get("customer") else None


def _products(deals):
	"""Deal Products rows of each deal (d.deal_products), in order."""
	names = [d.name for d in deals]
	by = {}
	if names:
		for r in frappe.get_all(
			sales_ops.REQUIREMENT, filters={"parenttype": DT, "parentfield": "deal_products", "parent": ("in", names)},
			fields=["name", "parent", "product_line", "tier", "total_grams", "price_per_gram", "amount", "stock_status", "details"],
			order_by="idx asc",
		):
			by.setdefault(r.parent, []).append(r)
	for d in deals:
		d.deal_products = by.get(d.name, [])


def products_text(rows):
	"""'Cold Cure T2; VRR T1' for the export."""
	return "; ".join(" ".join(x for x in (r.get("product_line"), r.get("tier")) if x) for r in rows if r.get("product_line"))


def _set_products(doc, rows):
	"""Deal Products rows from the page. Rows keep their name so Activity shows what really changed."""
	if isinstance(rows, str):
		rows = json.loads(rows or "[]")
	existing = {r.name: r for r in doc.get("deal_products") or []}
	keep = []
	for i, row in enumerate(rows or [], start=1):
		row = row or {}
		vals = {}
		for f in REQ_FIELDS:
			v = row.get(f)
			if f in ("total_grams", "price_per_gram"):
				v = flt(v)
				if v < 0:
					frappe.throw(_("Product {0}: grams and price cannot be negative.").format(i))
			else:
				v = (v or "").strip() if isinstance(v, str) else (v or "")
			vals[f] = v
		if not (vals["product_line"] or vals["total_grams"] or vals["price_per_gram"]):
			continue
		r = existing.get(row.get("name")) if row.get("name") else None
		if r:
			r.update(vals)
		else:
			r = doc.append("deal_products", vals)
		keep.append(r)
	doc.set("deal_products", keep)
	for i, r in enumerate(keep, start=1):
		r.idx = i
	if not keep:
		# every line removed: the deal has no product
		doc.product_line = doc.tier = None
		doc.total_grams = doc.price_per_gram = 0


def _co_owners(deals, dt=DT):
	names = [d.name for d in deals]
	by = {}
	if names:
		for r in frappe.get_all(
			sales_ops.CO_OWNER, filters={"parenttype": dt, "parent": ("in", names)},
			fields=["parent", "user"], order_by="idx asc",
		):
			by.setdefault(r.parent, []).append(r.user)
	for d in deals:
		d.co_owners = by.get(d.name, [])


def _check_own(doc, values):
	"""Buyer, product and note fields: owners edit only their own deals; pipeline managers edit any deal."""
	if not (set(values) & OWN_ONLY):
		return
	user = frappe.session.user
	if sales_ops.is_manager(user):
		return
	saved_owner = frappe.db.get_value(DT, doc.name, "deal_owner") or ""
	if saved_owner == user or values.get("deal_owner") == user or sales_ops.is_co_owner(doc.name, user):
		return
	frappe.throw(_("You can edit the buyer, product and notes only on deals you own or co-own."), frappe.PermissionError)


def _set_co_owners(doc, users):
	"""Keep existing rows (so Activity shows only real additions and removals), add the new people."""
	if isinstance(users, str):
		users = json.loads(users) if users.strip().startswith("[") else [u.strip() for u in users.split(",")]
	wanted = []
	for u in users or []:
		u = (u.get("user") if isinstance(u, dict) else u) or ""
		u = u.strip()
		if u and u not in wanted:
			wanted.append(u)
	doc.set("co_owners", [r for r in (doc.get("co_owners") or []) if r.user in wanted])
	have = {r.user for r in doc.co_owners}
	for u in wanted:
		if u not in have:
			doc.append("co_owners", {"user": u})


def _check_product(values, doc):
	if not ({"product_line", "tier"} & set(values)):
		return
	s = sales_ops.get_settings()
	line = values.get("product_line", doc.product_line) or None
	tier = values.get("tier", doc.tier) or None
	if "product_line" in values and line and line not in s.product_line_names:
		frappe.throw(_("{0} is not a Product Line in Sales Pipeline Settings.").format(line))
	if tier and (not line or tier not in _line_tiers(s).get(line, [])):
		frappe.throw(_("Tier {0} is not mapped to {1} in Sales Pipeline Settings.").format(tier, line or _("an empty Product Line")))


@frappe.whitelist()
def get_form_settings(side=None):
	frappe.has_permission(DT, "read", throw=True)
	s = sales_ops.get_settings(side)
	return {"stages": s.stages, "first_stage": s.first_stage, "lead_statuses": s.lead_statuses}


def _side_for(side):
	"""The side asked for if the user may see it, else the other one they may see."""
	side = sales_ops.side_of(side)
	if sales_ops.can_see_side(side):
		return side
	other = "Customer" if side == "Vendor" else "Vendor"
	if sales_ops.can_see_side(other):
		return other
	frappe.throw(_("You do not have access to the Sales Operation Board."), frappe.PermissionError)


@frappe.whitelist()
def get_board(side=None):
	frappe.has_permission(DT, "read", throw=True)
	side = _side_for(side)
	vendor = side == "Vendor"
	s = sales_ops.get_settings(side)
	if not s.stages:
		frappe.throw(_("Set up stages in Sales Pipeline Settings first.") if not vendor else
			_("Set up the Vendor stages and statuses in Sales Pipeline Settings (Side = Vendor) first."))
	today = getdate(nowdate())
	stock = sales_ops.stock_map(s)
	deals = frappe.get_list(DT, fields=FIELDS, filters={"party_type": side}, order_by="creation asc", limit_page_length=0)
	_products(deals)
	sales_ops.set_deal_touches(deals)
	for d in deals:
		sales_ops.enrich(d, s, today, stock)
		if vendor:
			for r in d.deal_products or []:
				r.stock_status = sales_ops.stock_label(s, r.product_line, sales_ops.stock_for(stock, r.product_line, r.tier)) \
					if sales_ops.stock_for(stock, r.product_line, r.tier) else ""
	_buyer_titles(deals)
	_co_owners(deals)
	accounts = _accounts(s, today, deals, side)
	user = frappe.session.user
	return {
		"side": side,
		"can_customer": sales_ops.can_see_side("Customer"),
		"can_vendor": sales_ops.can_see_side("Vendor"),
		"vendor": _vendor_extras(accounts, today) if vendor else None,
		"today": str(today),
		"user": user,
		"private_notes": user in PRIVATE_NOTE_AUTHORS,
		"is_manager": sales_ops.is_manager(user),
		"is_owner": any(o.user == user and o.active for o in s.owners),
		"settings": _settings_payload(s),
		"deals": deals,
		"accounts": accounts,
		"can_write": bool(frappe.has_permission(DT, "write")),
		"can_write_account": bool(frappe.has_permission(ACC, "write")),
		"can_create_account": bool(frappe.has_permission(ACC, "create")),
		"can_create": bool(frappe.has_permission(DT, "create")),
		"can_quote": bool(frappe.has_permission("Quotation", "create")),
		"can_create_customer": bool(frappe.has_permission("Customer", "create")),
		"can_create_lead": bool(frappe.has_permission("Lead", "create")),
		"can_settings": sales_ops.is_manager(user) and bool(frappe.has_permission(sales_ops.SETTINGS, "write")),
		# sellable grams per "Product Line|Tier", for the stock check while typing in the New Deal dialog
		"stock": {k: v.grams for k, v in stock.items()},
		# Vendors side stock badge: on hand and the reorder level ("Low" below it)
		"stock_on_hand": {k: {"on_hand": v.on_hand, "reorder_level": v.reorder_level} for k, v in stock.items()} if vendor else None,
		# Frappe CRM holds customers only
		"can_import_crm": not vendor and bool(frappe.has_permission(DT, "create")) and _crm_installed(),
		"can_import_crm_lead": not vendor and bool(frappe.has_permission(ACC, "create")) and _crm_installed(),
		"can_create_supplier": bool(frappe.has_permission("Supplier", "create")),
		"can_rfq": bool(frappe.has_permission("Request for Quotation", "create")),
		"can_po": bool(frappe.has_permission("Purchase Order", "create")),
		# Merge on the Leads board: pipeline managers merge any accounts, relationship managers their own
		"can_merge_accounts": bool(frappe.has_permission(ACC, "create")) and (sales_ops.is_manager(user) or bool(frappe.has_permission(ACC, "delete"))),
		"can_merge_deals": bool(frappe.has_permission(DT, "create")) and (sales_ops.is_manager(user) or bool(frappe.has_permission(DT, "delete"))),
		# Delete on the board: pipeline managers any record, others only their own (checked again per record)
		"can_delete_deal": sales_ops.is_manager(user) or bool(frappe.has_permission(DT, "delete")),
		"can_delete_account": sales_ops.is_manager(user) or bool(frappe.has_permission(ACC, "delete")),
	}


def _clean(values):
	out = {}
	for key, value in values.items():
		if isinstance(value, str):
			value = value.strip()
		if value in ("", None):
			value = None
		elif key in DATE_FIELDS:
			value = str(getdate(value))
		elif key in FLOAT_FIELDS:
			value = flt(value)
			if value < 0:
				frappe.throw(_("{0} cannot be negative.").format(VALUE_LABELS.get(key, key)))
		out[key] = value
	return out


@frappe.whitelist()
def update_deal(name, values):
	"""Apply a small change from the page; the deal's validate() enforces every rule."""
	if isinstance(values, str):
		values = json.loads(values)
	if "requirements" in values:
		# a page loaded before Deal Products still sends the old key
		values["deal_products"] = values.pop("requirements")
	bad = set(values) - EDITABLE
	if bad:
		frappe.throw(_("These fields cannot be changed from the board: {0}").format(", ".join(sorted(bad))))
	doc = frappe.get_doc(DT, name)
	doc.check_permission("write")
	co = values.pop("co_owners", None) if "co_owners" in values else False
	reqs = values.pop("deal_products", None) if "deal_products" in values else False
	values = _clean(values)
	if "account" in values and not values["account"]:
		frappe.throw(_("The deal name cannot be empty."))
	_check_own(doc, dict(values, **({"deal_products": 1} if reqs is not False else {})))
	_check_product(values, doc)
	private = _divert_notes(values, doc)
	if values.get("pipeline_account"):
		frappe.has_permission(ACC, "read", doc=values["pipeline_account"], throw=True)
	for key, value in values.items():
		doc.set(key, value)
	if co is not False:
		_set_co_owners(doc, co)
	if reqs is not False:
		_set_products(doc, reqs)
	doc.save()
	_post_private(DT, doc.name, private)
	# names of the saved Deal Products rows, in order, so the page can keep editing them
	names = [r.name for r in doc.get("deal_products") or []]
	return {"name": doc.name, "deal_products": names, "requirements": names}


BULK_FIELDS = {DT: {"stage", "deal_owner", "next_step_due", "lost_reason"}, ACC: {"lead_status", "account_owner", "next_step_due"}}


@frappe.whitelist(methods=["POST"])
def bulk_update(names, values, doctype=None):
	"""List view: the same follow-up date, owner or stage on several deals (or leads) at once. Each record is saved on
	its own with every usual rule; the ones that cannot take the change are listed back with the reason."""
	from frappe.utils import strip_html

	if isinstance(names, str):
		names = json.loads(names)
	if isinstance(values, str):
		values = json.loads(values)
	dt = _dt(doctype)
	values = {k: v for k, v in (values or {}).items() if v not in (None, "")}
	bad = set(values) - BULK_FIELDS[dt]
	if bad:
		frappe.throw(_("These fields cannot be changed for several records at once: {0}").format(", ".join(sorted(bad))))
	if not values:
		frappe.throw(_("Choose what to change first."))
	names = list(dict.fromkeys(n for n in names or [] if n))
	if len(names) > 500:
		frappe.throw(_("Change at most 500 records at once."))
	title = "account" if dt == DT else "account_name"
	done, failed = [], []
	for name in names:
		frappe.db.savepoint("sob_bulk")
		try:
			if dt == DT:
				update_deal(name, dict(values))
			else:
				update_account(name, dict(values))
			done.append(name)
		except Exception as e:
			frappe.db.rollback(save_point="sob_bulk")
			msg = strip_html(str(e)) or _("Could not be changed")
			failed.append({"name": name, "account": frappe.db.get_value(dt, name, title) or name, "error": msg})
		# one summary instead of a pop-up per record
		frappe.local.message_log = []
	return {"done": done, "failed": failed}


def _norm(text):
	"""Account names compared case- and space-insensitively."""
	return " ".join((text or "").lower().split())


def _account_name_for(values):
	"""The Account a new deal will get: typed name, else the chosen account's, else the Buyer's name."""
	if (values.get("account") or "").strip():
		return values["account"].strip()
	if values.get("pipeline_account"):
		return frappe.db.get_value(ACC, values["pipeline_account"], "account_name") or ""
	if values.get("customer"):
		return frappe.db.get_value("Customer", values["customer"], "customer_name") or values["customer"]
	if values.get("supplier"):
		return frappe.db.get_value("Supplier", values["supplier"], "supplier_name") or values["supplier"]
	return ""


def open_deal_for(account, side=None):
	"""An open deal with the same Account (case- and space-insensitive), any owner, on the same side of the board."""
	key = _norm(account)
	if not key:
		return None
	s = sales_ops.get_settings(side)
	open_stages = [x.name for x in s.stages if x.board == "Deal" and not x.is_closed]
	if not open_stages:
		return None
	rows = frappe.get_all(DT, filters={"stage": ("in", open_stages), "party_type": s.side}, fields=["name", "account", "stage", "deal_owner"],
		order_by="creation asc", limit_page_length=0)
	hit = next((r for r in rows if _norm(r.account) == key), None)
	if not hit:
		return None
	return _deal_hit(hit, s)


def _deal_hit(r, s):
	return {
		"name": r.name, "account": r.account, "stage": r.stage,
		"owner_name": sales_ops.owner_label(s, r.deal_owner) if r.deal_owner else _("Unassigned"),
		"can_open": bool(frappe.has_permission(DT, "read", doc=r.name)),
	}


@frappe.whitelist()
def create_deal(values):
	"""New Deal dialog. A Buyer (Customer) is optional; the deal fills Account and contact details from it.
	Returns the new deal's name, or {"duplicate": {...}} when an open deal with the same Account exists
	(the dialog then offers Open existing / Create anyway, which sends allow_duplicate)."""
	if isinstance(values, str):
		values = json.loads(values)
	frappe.has_permission(DT, "create", throw=True)
	if "requirements" in values:
		values["deal_products"] = values.pop("requirements")
	allow_duplicate = cint(values.pop("allow_duplicate", 0))
	bad = set(values) - CREATE_FIELDS
	if bad:
		frappe.throw(_("These fields cannot be set from the New Deal dialog: {0}").format(", ".join(sorted(bad))))
	co = values.pop("co_owners", None)
	reqs = values.pop("deal_products", None)
	values = _clean(values)
	values["party_type"] = side = sales_ops.side_of(values.get("party_type"))
	if not sales_ops.can_see_side(side):
		frappe.throw(_("You do not have access to the {0} side of the board.").format(_(side)), frappe.PermissionError)
	if side == "Vendor":
		values.pop("customer", None)
	else:
		values.pop("supplier", None)
	if not values.get("account") and not values.get("customer") and not values.get("supplier") and not values.get("pipeline_account"):
		frappe.throw(_("Please choose the account, or enter a new account name."))
	rows = reqs if reqs is not None else [{"product_line": values.get("product_line")}]
	if isinstance(rows, str):
		rows = json.loads(rows or "[]")
	if not any((r or {}).get("product_line") for r in rows or []):
		# product line views and the pipeline totals per line count only deals that have one
		frappe.throw(_("Please choose a Product Line for this deal."))
	if values.get("pipeline_account"):
		frappe.has_permission(ACC, "read", doc=values["pipeline_account"], throw=True)
	if values.get("customer"):
		frappe.has_permission("Customer", "read", doc=values["customer"], throw=True)
	if values.get("supplier"):
		frappe.has_permission("Supplier", "read", doc=values["supplier"], throw=True)
	if not allow_duplicate:
		dup = open_deal_for(_account_name_for(values), side)
		if dup:
			return {"duplicate": dup}
	doc = frappe.new_doc(DT)
	_check_product(values, doc)
	if reqs is None and values.get("product_line"):
		# the old single product fields become the first Deal Products row
		reqs = [{f: values.get(f) for f in REQ_FIELDS}]
	for key, value in values.items():
		if value is not None and key not in ("product_line", "tier", "total_grams", "price_per_gram"):
			doc.set(key, value)
	if co:
		_set_co_owners(doc, co)
	if reqs:
		_set_products(doc, reqs)
	doc.insert()
	return doc.name


# ---------- buyer ----------


@frappe.whitelist()
def search_buyers(txt=None):
	"""Customers and Leads for the Buyer tab search, with the user's own permissions applied."""
	frappe.has_permission(DT, "read", throw=True)
	txt = (txt or "").strip()
	like = "%{0}%".format(txt)
	out = []
	if frappe.has_permission("Customer", "read"):
		rows = frappe.get_list(
			"Customer",
			filters={"disabled": 0},
			or_filters={"name": ("like", like), "customer_name": ("like", like)} if txt else None,
			fields=["name", "customer_name"],
			order_by="modified desc",
			limit_page_length=8,
		)
		out += [{"type": "Customer", "name": r.name, "title": r.customer_name or r.name} for r in rows]
	if frappe.has_permission("Lead", "read"):
		rows = frappe.get_list(
			"Lead",
			or_filters={"name": ("like", like), "company_name": ("like", like), "lead_name": ("like", like)} if txt else None,
			fields=["name", "company_name", "lead_name", "status"],
			order_by="modified desc",
			limit_page_length=8,
		)
		out += [
			{"type": "Lead", "name": r.name, "title": r.company_name or r.lead_name or r.name, "status": r.status}
			for r in rows
		]
	return out


def _dt(doctype):
	"""The page works on deals and on accounts; nothing else."""
	if doctype in (None, "", DT):
		return DT
	if doctype == ACC:
		return ACC
	frappe.throw(_("The Sales Operation Board only works on deals and accounts."))


@frappe.whitelist()
def create_buyer(name, buyer_type, buyer_name, contact_name=None, phone=None, email=None, extra=None, doctype=None):
	"""Create a Customer or Lead from the deal (or account) drawer and link it in one transaction."""
	dt = _dt(doctype)
	if isinstance(extra, str):
		extra = json.loads(extra or "{}")
	extra = {k: v for k, v in (extra or {}).items() if k in {"deal_owner", "next_step_due", "lost_reason"}} if dt == DT else {}
	doc = frappe.get_doc(dt, name)
	doc.check_permission("write")
	extra = _clean(extra)
	if dt == DT:
		_check_own(doc, dict(extra, customer=1))
	buyer_name = (buyer_name or "").strip()
	contact_name, phone, email = ((x or "").strip() for x in (contact_name, phone, email))
	if not buyer_name:
		frappe.throw(_("Please enter the Buyer Name."))
	if email:
		frappe.utils.validate_email_address(email, throw=True)
	if buyer_type == "Customer":
		frappe.has_permission("Customer", "create", throw=True)
		party = frappe.new_doc("Customer")
		party.customer_name = buyer_name
		party.customer_type = "Company"
		party.email_id = email or None
		party.mobile_no = phone or None
		if contact_name:
			first, _sep, last = contact_name.partition(" ")
			party.first_name, party.last_name = first, last or None
		# create permission checked above; this also lets ERPNext add the primary Contact for the user
		party.flags.ignore_permissions = True
		party.insert()
		doc.customer = party.name
		title = party.customer_name
	elif buyer_type == "Lead":
		frappe.has_permission("Lead", "create", throw=True)
		party = frappe.new_doc("Lead")
		party.company_name = buyer_name
		if contact_name:
			party.first_name = contact_name
		party.email_id = email or None
		party.mobile_no = phone or None
		party.lead_owner = extra.get("deal_owner") or doc.get("deal_owner") or doc.get("account_owner") or frappe.session.user
		party.insert()
		doc.lead = party.name
		doc.customer = None
		title = party.company_name
	else:
		frappe.throw(_("Choose Customer or Lead as the buyer type."))
	for key, value in (("contact_name", contact_name), ("phone", phone), ("email", email)):
		if value:
			doc.set(key, value)
	for key, value in extra.items():
		doc.set(key, value)
	doc.save()
	return {"name": doc.name, "type": buyer_type, "buyer": party.name, "title": title}


# ---------- notes (Comments on the deal) ----------


def _note_text(html):
	"""Comment HTML -> plain text for the edit box."""
	import html as html_lib
	import re

	text = re.sub(r"(?i)<br\s*/?>", "\n", html or "")
	text = re.sub(r"(?i)</(p|div|li)>", "\n", text)
	text = frappe.utils.strip_html_tags(text)
	return re.sub(r"\n{3,}", "\n\n", html_lib.unescape(text)).strip()


def _note_html(text):
	return frappe.utils.escape_html(text).replace("\n", "<br>")


# notes these authors write are private: only the author and Administrator see them, until the author makes one
# public (Comment.published = 1). User request 2026-12-17: Matt. Applies on the board and on the desk forms.
PRIVATE_NOTE_AUTHORS = {"matt@motleyterpz.com"}


def note_visible(owner, user=None, published=0):
	user = user or frappe.session.user
	return owner not in PRIVATE_NOTE_AUTHORS or cint(published) or user in (owner, "Administrator")


def _filter_docinfo():
	"""Drop private notes from the form timeline of a deal / account (docinfo built by frappe)."""
	info = frappe.response.get("docinfo")
	if info and info.get("doctype") in (DT, ACC) and info.get("comments"):
		info["comments"] = [c for c in info["comments"] if note_visible(c.get("owner"), published=c.get("published"))]


@frappe.whitelist()
def getdoc(doctype, name):
	from frappe.desk.form import load

	out = load.getdoc(doctype, name)
	_filter_docinfo()
	return out


@frappe.whitelist()
def get_docinfo(doc=None, doctype=None, name=None):
	from frappe.desk.form import load

	out = load.get_docinfo(doc, doctype, name)
	_filter_docinfo()
	return out


@frappe.whitelist()
def set_note_public(comment, public):
	"""Author (or Administrator) makes a private note public, or private again."""
	c = frappe.get_doc("Comment", comment)
	if c.reference_doctype not in (DT, ACC) or c.comment_type != "Comment":
		frappe.throw(_("This is not a note on a Sales Pipeline deal or account."))
	if frappe.session.user not in (c.owner, "Administrator"):
		frappe.throw(_("Only the author can change who sees this note."), frappe.PermissionError)
	c.db_set("published", 1 if cint(public) else 0, update_modified=False)
	return _notes(c.reference_name, c.reference_doctype)


# note text a private author types into the shared note boxes becomes a private note instead
PRIVATE_NOTE_FIELDS = {
	"buyer_notes": "Buyer Notes / Requests", "deal_notes": "Deal Notes", "next_steps": "Next Steps to Close",
	"fulfillment_notes": "Fulfillment Notes", "ops_notes": "Ops Notes", "relationship_notes": "Relationship Notes",
}


def _private_author():
	return frappe.session.user in PRIVATE_NOTE_AUTHORS


def _divert_notes(values, doc=None):
	"""Pop note-box text a private author typed; return [(label, text)] to post as private notes after saving.
	When he only added to the existing text, just the added part is posted. Clearing a box still clears it."""
	if not _private_author():
		return []
	out = []
	for f, label in PRIVATE_NOTE_FIELDS.items():
		v = values.get(f)
		if f not in values or not (isinstance(v, str) and v.strip()):
			continue
		new, old = v.strip(), ((doc.get(f) if doc else "") or "").strip()
		values.pop(f)
		if new == old:
			continue
		added = new[len(old):].strip() if old and new.startswith(old) else new
		if added:
			out.append((label, added))
	return out


def form_divert_notes(doc, method=None):
	"""validate of Deal / Account (desk form, imports, anything not via the board): note-box text a private
	author typed goes back to what it was and is posted as a private note in on_update."""
	if not _private_author():
		return
	before = doc.get_doc_before_save()
	items = []
	for f, label in PRIVATE_NOTE_FIELDS.items():
		if not doc.meta.has_field(f):
			continue
		new, old = (doc.get(f) or "").strip(), ((before.get(f) if before else "") or "").strip()
		if not new or new == old:
			continue
		doc.set(f, before.get(f) if before else None)
		items.append((label, new[len(old):].strip() if old and new.startswith(old) else new))
	if doc.meta.has_field("volume"):
		old_rows = {r.name: (r.notes or "").strip() for r in (before.get("volume") if before else None) or []}
		for r in doc.get("volume") or []:
			new, old = (r.notes or "").strip(), old_rows.get(r.name, "")
			if new and new != old:
				items.append((_("Requirement {0}").format(" · ".join(x for x in (r.product_line, r.tier) if x) or r.idx), new))
				r.notes = old or None
	doc.flags.sob_private_notes = [x for x in items if x[1]]


def form_post_notes(doc, method=None):
	items = doc.flags.pop("sob_private_notes", None) if doc.flags.get("sob_private_notes") else None
	_post_private(doc.doctype, doc.name, items)


def _post_private(dt, name, items):
	if not items:
		return
	doc = frappe.get_doc(dt, name)
	for label, text in items:
		doc.add_comment("Comment", _note_html(f"{_(label)}: {text}"))


def _notes(name, dt=DT):
	user = frappe.session.user
	manager = sales_ops.is_manager(user)
	rows = frappe.get_all(
		"Comment",
		filters={"reference_doctype": dt, "reference_name": name, "comment_type": "Comment"},
		fields=["name", "content", "owner", "creation", "modified", "published"],
		order_by="creation desc",
		limit_page_length=500,
	)
	rows = [c for c in rows if note_visible(c.owner, user, c.published)]
	return [
		{
			"name": c.name,
			"content": c.content,
			"text": _note_text(c.content),
			"by": frappe.utils.get_fullname(c.owner),
			"on": str(c.creation),
			"edited": str(c.modified) if (c.modified and c.creation and (c.modified - c.creation).total_seconds() > 2) else None,
			"can_edit": c.owner == user,
			"can_delete": c.owner == user or manager,
			# private-capable author: show Private badge + Make public / Make private
			"private": c.owner in PRIVATE_NOTE_AUTHORS and not cint(c.published),
			"can_publish": c.owner in PRIVATE_NOTE_AUTHORS and user in (c.owner, "Administrator"),
		}
		for c in rows
	]


def _own_comment(comment, action):
	c = frappe.get_doc("Comment", comment)
	if c.reference_doctype not in (DT, ACC) or c.comment_type != "Comment":
		frappe.throw(_("This is not a note on a Sales Pipeline deal or account."))
	frappe.get_doc(c.reference_doctype, c.reference_name).check_permission("read")
	user = frappe.session.user
	if not note_visible(c.owner, user, c.published):
		frappe.throw(_("This note is private."), frappe.PermissionError)
	allowed = c.owner == user or (action == "delete" and sales_ops.is_manager(user))
	if not allowed:
		frappe.throw(
			_("Only the author can edit this note.") if action == "edit"
			else _("Only the author or a pipeline manager can delete this note."),
			frappe.PermissionError,
		)
	return c


@frappe.whitelist()
def add_note(name, note, doctype=None):
	dt = _dt(doctype)
	doc = frappe.get_doc(dt, name)
	doc.check_permission("read")
	note = (note or "").strip()
	if not note:
		frappe.throw(_("Please type a note first."))
	doc.add_comment("Comment", _note_html(note))
	return _notes(name, dt)


@frappe.whitelist()
def edit_note(comment, note):
	note = (note or "").strip()
	if not note:
		frappe.throw(_("A note cannot be empty. Use Delete to remove it."))
	c = _own_comment(comment, "edit")
	c.content = _note_html(note)
	c.save(ignore_permissions=True)
	return _notes(c.reference_name, c.reference_doctype)


@frappe.whitelist()
def delete_note(comment):
	c = _own_comment(comment, "delete")
	name, dt = c.reference_name, c.reference_doctype
	c.delete(ignore_permissions=True)
	return _notes(name, dt)


# ---------- activity (system events: Version + stage log, never Comments) ----------


def _who(user):
	return frappe.utils.get_fullname(user) if user else _("System")


def _party_title(doctype, name):
	if not name:
		return None
	if doctype == "Lead":
		r = frappe.db.get_value("Lead", name, ["company_name", "lead_name"], as_dict=True)
		return (r and (r.company_name or r.lead_name)) or name
	return frappe.db.get_value("Customer", name, "customer_name") or name


def _req_label(r):
	"""Requirement in the unit the team uses for its line: lb for fresh frozen, g for extracts."""
	r = frappe._dict(r or {})
	lb = sales_ops.line_unit(sales_ops.get_settings(), r.product_line) == "lb"
	per = sales_ops.UNIT_GRAMS["lb"] if lb else 1.0
	parts = [" · ".join(x for x in (r.product_line, r.tier) if x) or _("No product line")]
	if flt(r.total_grams):
		parts.append("{0} {1}".format(frappe.utils.fmt_money(flt(r.total_grams) / per, precision=1 if lb else 0), "lb" if lb else "g"))
	if flt(r.price_per_gram):
		parts.append("@ {0}/{1}".format(frappe.utils.fmt_money(flt(r.price_per_gram) * per, precision=2, currency="USD"), "lb" if lb else "g"))
	return " ".join(parts)


def _req_lines(data):
	"""Requirement rows added / removed / changed in one Version."""
	out = []
	for row in data.get("added") or []:
		if isinstance(row, (list, tuple)) and len(row) == 2 and row[0] in PRODUCT_TABLES and isinstance(row[1], dict):
			out.append(("product", _("Product added: {0}").format(_req_label(row[1]))))
	for row in data.get("removed") or []:
		if isinstance(row, (list, tuple)) and len(row) == 2 and row[0] in PRODUCT_TABLES and isinstance(row[1], dict):
			out.append(("product", _("Product removed: {0}").format(_req_label(row[1]))))
	for row in data.get("row_changed") or []:
		if isinstance(row, (list, tuple)) and len(row) == 4 and row[0] in PRODUCT_TABLES:
			diffs = [
				"{0} {1} → {2}".format(_(REQ_LABELS[c[0]]), c[1] or "—", c[2] or "—")
				for c in row[3] or []
				if isinstance(c, (list, tuple)) and len(c) == 3 and c[0] in REQ_LABELS
			]
			if diffs:
				out.append(("product", _("Product {0} changed: {1}").format(cint(row[1]) + 1, "; ".join(diffs))))
	return out


def _version_lines(changed, s, lead_now=None, has_req=False):
	"""One Version's field changes -> Activity lines (kind, text without the 'by').
	lead_now = the Lead linked right after this change (used when only the Customer is cleared).
	has_req = this version changed requirement lines (they get their own lines; skip the summary fields)."""
	ch = {row[0]: (row[1], row[2]) for row in changed if isinstance(row, (list, tuple)) and len(row) == 3}
	if has_req:
		for f in ("product_line", "tier", "total_grams", "price_per_gram"):
			ch.pop(f, None)
	out = []
	blank = lambda v: v in (None, "", 0, "0", "0.0")  # noqa: E731
	if "account" in ch and ch["account"][0] and ch["account"][1]:
		out.append(("buyer", _("Renamed from {0} to {1}").format(ch["account"][0], ch["account"][1])))
	if "deal_owner" in ch:
		old, new = ch["deal_owner"]
		out.append(("owner", _("Owner changed from {0} to {1}").format(
			sales_ops.owner_label(s, old) if old else _("Unassigned"),
			sales_ops.owner_label(s, new) if new else _("Unassigned"))))
	if "customer" in ch or "lead" in ch:
		cust = ch.get("customer", (None, None))[1]
		lead = ch.get("lead", (None, None))[1]
		if cust:
			out.append(("buyer", _("Buyer set to {0} (Customer)").format(_party_title("Customer", cust))))
		elif lead:
			out.append(("buyer", _("Buyer set to {0} (Lead)").format(_party_title("Lead", lead))))
		elif "customer" in ch and "lead" not in ch and lead_now:
			out.append(("buyer", _("Buyer set to {0} (Lead)").format(_party_title("Lead", lead_now))))
		else:
			out.append(("buyer", _("Buyer removed")))
	if "product_line" in ch:
		old, new = ch["product_line"]
		if "tier" in ch:
			old = " · ".join(x for x in (old, ch["tier"][0]) if x)
			new = " · ".join(x for x in (new, ch["tier"][1]) if x)
		out.append(("product", _("Product line changed from {0} to {1}").format(old or _("not set"), new or _("not set"))))
	elif "tier" in ch:
		old, new = ch["tier"]
		out.append(("product", _("Tier changed from {0} to {1}").format(old or _("not set"), new or _("not set"))))
	details = [
		"{0}: {1} → {2}".format(_(label), "—" if blank(ch[f][0]) else ch[f][0], "—" if blank(ch[f][1]) else ch[f][1])
		for f, label in VALUE_LABELS.items()
		if f in ch
	]
	if "deal_value" in ch:
		old, new = ch["deal_value"]
		line = _("Deal value changed from {0} to {1}").format("—" if blank(old) else old, "—" if blank(new) else new)
		out.append(("value", line + (" ({0})".format("; ".join(details)) if details else "")))
	elif details:
		out.append(("value", "; ".join(details)))
	if "pipeline_account" in ch and ch["pipeline_account"][0] and ch["pipeline_account"][1]:
		new = ch["pipeline_account"][1]
		out.append(("buyer", _("Moved to the account {0}").format(frappe.db.get_value(ACC, new, "account_name") or new)))
	if "lost_reason" in ch and (ch["lost_reason"][1] or "").strip():
		out.append(("lost", _("Lost reason: {0}").format(ch["lost_reason"][1].strip())))
	for f, label in DATE_LABELS.items():
		if f not in ch:
			continue
		old, new = ch[f]
		if not old:
			text = _("{0} set to {1}").format(_(label), new)
		elif not new:
			text = _("{0} cleared (was {1})").format(_(label), old)
		else:
			text = _("{0} moved from {1} to {2}").format(_(label), old, new)
		out.append(("date", text))
	return out


def _short_recipients(recipients):
	addrs = [x.strip() for x in (recipients or "").replace(";", ",").split(",") if x.strip()]
	if not addrs:
		return _("no recipient")
	return ", ".join(addrs[:3]) + (_(" and {0} more").format(len(addrs) - 3) if len(addrs) > 3 else "")


def _activity(doc):
	s = sales_ops.get_settings()
	won, lost = sales_ops.won_stage(s), sales_ops.lost_stage(s)
	items = []
	for r in doc.get("stage_log") or []:
		by = _who(r.changed_by)
		if not r.from_stage:
			kind, text = "created", _("Deal created in {0} by {1}").format(r.to_stage, by)
		elif won and r.to_stage == won.name:
			kind, text = "won", _("Marked won (moved from {0}) by {1}").format(r.from_stage, by)
		elif lost and r.to_stage == lost.name:
			kind, text = "lost", _("Marked lost (moved from {0}) by {1}").format(r.from_stage, by)
		else:
			kind, text = "stage", _("Stage changed from {0} to {1} by {2}").format(r.from_stage, r.to_stage, by)
		days = flt(r.days_in_previous, 1)
		detail = (_("{0} days in the previous stage").format("{0:g}".format(days)) if days >= 1 else _("less than a day in the previous stage")) if r.from_stage else ""
		items.append({"kind": kind, "text": text, "detail": detail, "on": str(r.changed_on)})
	if not any(i["kind"] == "created" for i in items):
		items.append({"kind": "created", "text": _("Deal created by {0}").format(_who(doc.owner)), "detail": "", "on": str(doc.creation)})
	versions = frappe.get_all(
		"Version",
		filters={"ref_doctype": DT, "docname": doc.name},
		fields=["data", "owner", "creation"],
		order_by="creation desc",
		limit_page_length=500,
	)
	parsed = []
	co_now = {r.user for r in doc.get("co_owners") or []}
	for v in versions:  # newest first
		try:
			data = json.loads(v.data or "{}")
			v.req_lines = _req_lines(data)
			parsed.append((v, data.get("changed") or []))
		except (ValueError, AttributeError):
			continue
		by = _who(v.owner)
		for key, verb in (("added", _("{0} added as a co-owner by {1}")), ("removed", _("{0} removed as a co-owner by {1}"))):
			for row in data.get(key) or []:
				if isinstance(row, (list, tuple)) and len(row) == 2 and row[0] == "co_owners" and isinstance(row[1], dict):
					who = row[1].get("user")
					items.append({"kind": "owner", "text": verb.format(sales_ops.owner_label(s, who), by), "detail": "", "on": str(v.creation)})
					# walk back to the co-owners the deal was created with
					if key == "added":
						co_now.discard(who)
					else:
						co_now.add(who)
	# co-owners set when the deal was created (no Version is written on insert)
	for who in sorted(co_now):
		items.insert(0, {"kind": "owner", "text": _("{0} added as a co-owner by {1}").format(sales_ops.owner_label(s, who), _who(doc.owner)),
			"detail": "", "on": str(doc.creation)})
	for c in frappe.get_all(
		"Communication",
		filters={"reference_doctype": DT, "reference_name": doc.name, "communication_type": "Communication",
			"communication_medium": "Email"},
		fields=["sent_or_received", "recipients", "sender", "sender_full_name", "owner", "subject", "communication_date", "creation"],
		order_by="creation desc", limit_page_length=200,
	):
		if c.sent_or_received == "Sent":
			text = _("Email sent to {0} by {1}").format(_short_recipients(c.recipients), _who(c.owner))
			kind = "email"
		else:
			text = _("Email received from {0}").format(c.sender_full_name or c.sender or _("unknown sender"))
			kind = "email_in"
		items.append({"kind": kind, "text": text, "detail": c.subject or "", "on": str(c.communication_date or c.creation)})
	# which Lead was linked after each version: walk back from the current value
	lead_now = doc.lead
	for v, changed in parsed:  # newest first
		v.lead_after = lead_now
		for row in changed:
			if isinstance(row, (list, tuple)) and len(row) == 3 and row[0] == "lead":
				lead_now = row[1]
	for v, changed in parsed:
		by = _who(v.owner)
		for kind, text in v.req_lines + _version_lines(changed, s, v.lead_after, bool(v.req_lines)):
			items.append({"kind": kind, "text": _("{0} by {1}").format(text, by), "detail": "", "on": str(v.creation)})
	items.sort(key=lambda x: x["on"], reverse=True)
	return items


@frappe.whitelist()
def get_activity(name):
	doc = frappe.get_doc(DT, name)
	doc.check_permission("read")
	return _activity(doc)


@frappe.whitelist()
def get_feed(name, doctype=None):
	"""Drawer Notes + Activity in one call (a deal or an account)."""
	dt = _dt(doctype)
	doc = frappe.get_doc(dt, name)
	doc.check_permission("read")
	return {"notes": _notes(name, dt), "activity": _activity(doc) if dt == DT else _account_activity(doc)}


GRAMS_PER = {"Gram": 1.0, "LBS": 453.59237}


def _history_customer(doc):
	"""The deal's Customer, or the Customer that was created from its Lead."""
	if doc.customer:
		return doc.customer
	if doc.lead:
		return frappe.db.get_value("Customer", {"lead_name": doc.lead}, "name")
	return None


@frappe.whitelist()
def get_buyer_history(name, doctype=None):
	"""Drawer Purchases tab: every submitted Sales Invoice of the deal's (or account's) buyer, newest first, with its items.
	Anyone who can open the record sees its buyer's history; invoice links show only to users who can read invoices."""
	doc = frappe.get_doc(_dt(doctype), name)
	doc.check_permission("read")
	if doc.get("party_type") == "Vendor":
		return _supply_history(doc)
	customer = _history_customer(doc)
	out = {
		"name": name, "customer": customer, "customer_title": None, "via_lead": bool(customer and not doc.customer),
		"can_open": bool(frappe.has_permission("Sales Invoice", "read")), "invoices": [], "by_line": [], "totals": {},
		"orders": [], "can_open_order": bool(frappe.has_permission("Sales Order", "read")),
	}
	if not customer:
		return out
	out["customer_title"] = frappe.db.get_value("Customer", customer, "customer_name") or customer
	out["orders"] = _open_orders(customer)
	if out["orders"]:
		# an order entered but not invoiced yet still counts as buying
		out["totals"] = {"last": max(o["date"] for o in out["orders"]), "open_orders": len(out["orders"]),
			"open_order_value": sum(o["amount"] for o in out["orders"])}
	invoices = frappe.get_all(
		"Sales Invoice",
		filters={"customer": customer, "docstatus": 1},
		fields=["name", "posting_date", "due_date", "company", "base_grand_total", "outstanding_amount", "status", "is_return"],
		order_by="posting_date desc, creation desc",
		limit_page_length=0,
	)
	if not invoices:
		return out
	items = frappe.get_all(
		"Sales Invoice Item",
		filters={"parenttype": "Sales Invoice", "parent": ("in", [i.name for i in invoices])},
		fields=["parent", "item_code", "item_name", "item_group", "qty", "uom", "stock_qty", "stock_uom", "rate", "base_net_amount"],
		order_by="idx asc",
		limit_page_length=0,
	)
	s = sales_ops.get_settings()
	line_of = {}
	for r in s.product_lines:
		for g in r.item_groups:
			line_of.setdefault(g, r.product_line)
	by_inv, by_line = {}, {}
	for it in items:
		by_inv.setdefault(it.parent, []).append({
			"item_name": it.item_name or it.item_code, "qty": flt(it.qty), "uom": it.uom,
			"rate": flt(it.rate), "amount": flt(it.base_net_amount),
		})
		label = line_of.get(it.item_group) or it.item_group or _("Other")
		row = by_line.setdefault(label, {"label": label, "grams": 0.0, "units": 0.0, "amount": 0.0})
		per = GRAMS_PER.get(it.stock_uom)
		if per:
			row["grams"] += flt(it.stock_qty) * per
		else:
			row["units"] += flt(it.stock_qty)
		row["amount"] += flt(it.base_net_amount)
	sales = [i for i in invoices if not i.is_return]
	out["invoices"] = [{
		"name": i.name, "date": str(i.posting_date), "due": str(i.due_date) if i.due_date else None, "company": i.company,
		"amount": flt(i.base_grand_total), "outstanding": flt(i.outstanding_amount), "status": i.status,
		"is_return": cint(i.is_return), "items": by_inv.get(i.name, []),
	} for i in invoices]
	out["by_line"] = sorted(by_line.values(), key=lambda r: -r["amount"])
	last_sale = str(sales[0].posting_date) if sales else None
	last_order = out["totals"].get("last")
	out["totals"] = {
		"open_orders": len(out["orders"]),
		"open_order_value": sum(o["amount"] for o in out["orders"]),
		"billed": sum(flt(i.base_grand_total) for i in invoices),
		"outstanding": sum(flt(i.outstanding_amount) for i in invoices),
		"count": len(sales),
		"returns": len(invoices) - len(sales),
		"first": str(sales[-1].posting_date) if sales else None,
		"last": max(x for x in (last_sale, last_order) if x) if (last_sale or last_order) else None,
		"companies": len({i.company for i in invoices}),
	}
	return out


def _open_orders(customer):
	"""Submitted Sales Orders of the customer that are not fully delivered or billed yet, newest first."""
	rows = frappe.get_all(
		"Sales Order",
		filters={"customer": customer, "docstatus": 1, "status": ("in", sales_ops.OPEN_ORDER_STATUSES)},
		fields=["name", "transaction_date", "delivery_date", "company", "base_grand_total", "status", "per_billed", "per_delivered"],
		order_by="transaction_date desc, creation desc",
		limit_page_length=0,
	)
	items = {}
	if rows:
		for it in frappe.get_all(
			"Sales Order Item", filters={"parenttype": "Sales Order", "parent": ("in", [r.name for r in rows])},
			fields=["parent", "item_code", "item_name", "qty", "uom", "rate", "base_net_amount"], order_by="idx asc",
			limit_page_length=0,
		):
			items.setdefault(it.parent, []).append({
				"item_name": it.item_name or it.item_code, "qty": flt(it.qty), "uom": it.uom,
				"rate": flt(it.rate), "amount": flt(it.base_net_amount),
			})
	return [{
		"name": r.name, "date": str(r.transaction_date), "due": str(r.delivery_date) if r.delivery_date else None,
		"company": r.company, "amount": flt(r.base_grand_total), "outstanding": 0, "status": r.status, "is_return": 0,
		"per_billed": flt(r.per_billed), "per_delivered": flt(r.per_delivered), "items": items.get(r.name, []),
	} for r in rows]


def _supply_history(doc):
	"""Vendor tab: the Supplier's submitted Purchase Invoices and Purchase Receipts, newest first, with their items."""
	supplier = doc.get("supplier")
	out = {
		"name": doc.name, "vendor": True, "supplier": supplier, "supplier_title": None, "customer": None,
		"can_open": bool(frappe.has_permission("Purchase Invoice", "read")),
		"can_open_receipt": bool(frappe.has_permission("Purchase Receipt", "read")),
		"invoices": [], "receipts": [], "by_line": [], "totals": {},
	}
	if not supplier:
		return out
	out["supplier_title"] = frappe.db.get_value("Supplier", supplier, "supplier_name") or supplier
	# the drawer's history renderer reads customer / customer_title as "the party"
	out["customer"], out["customer_title"] = supplier, out["supplier_title"]
	s = sales_ops.get_settings("Vendor")
	line_of = {}
	for r in s.product_lines:
		for g in r.item_groups:
			line_of.setdefault(g, r.product_line)
	by_line = {}

	def load(dt, item_dt, extra):
		docs = frappe.get_all(dt, filters={"supplier": supplier, "docstatus": 1},
			fields=["name", "posting_date", "company", "base_grand_total", "status", "is_return"] + extra,
			order_by="posting_date desc, creation desc", limit_page_length=0)
		if not docs:
			return []
		items = frappe.get_all(item_dt, filters={"parenttype": dt, "parent": ("in", [d.name for d in docs])},
			fields=["parent", "item_code", "item_name", "item_group", "qty", "uom", "stock_qty", "stock_uom", "rate", "base_net_amount"],
			order_by="idx asc", limit_page_length=0)
		by_doc = {}
		for it in items:
			by_doc.setdefault(it.parent, []).append({"item_name": it.item_name or it.item_code, "qty": flt(it.qty), "uom": it.uom,
				"rate": flt(it.rate), "amount": flt(it.base_net_amount)})
			if dt == "Purchase Invoice":
				label = line_of.get(it.item_group) or it.item_group or _("Other")
				row = by_line.setdefault(label, {"label": label, "grams": 0.0, "units": 0.0, "amount": 0.0})
				per = GRAMS_PER.get(it.stock_uom)
				if per:
					row["grams"] += flt(it.stock_qty) * per
				else:
					row["units"] += flt(it.stock_qty)
				row["amount"] += flt(it.base_net_amount)
		return [{
			"name": d.name, "date": str(d.posting_date), "company": d.company, "amount": flt(d.base_grand_total),
			"outstanding": flt(d.get("outstanding_amount")), "status": d.status, "is_return": cint(d.is_return),
			"due": str(d.due_date) if d.get("due_date") else None, "items": by_doc.get(d.name, []),
		} for d in docs]

	out["invoices"] = load("Purchase Invoice", "Purchase Invoice Item", ["due_date", "outstanding_amount"])
	out["receipts"] = load("Purchase Receipt", "Purchase Receipt Item", [])
	buys = [i for i in out["invoices"] if not i["is_return"]]
	out["by_line"] = sorted(by_line.values(), key=lambda r: -r["amount"])
	out["totals"] = {
		"billed": sum(i["amount"] for i in out["invoices"]),
		"outstanding": sum(i["outstanding"] for i in out["invoices"]),
		"count": len(buys),
		"returns": len(out["invoices"]) - len(buys),
		"receipts": len(out["receipts"]),
		"first": buys[-1]["date"] if buys else None,
		"last": buys[0]["date"] if buys else None,
		"companies": len({i["company"] for i in out["invoices"]}),
	}
	return out


def _vendor_deal(name):
	doc = frappe.get_doc(DT, name)
	doc.check_permission("write")
	if doc.party_type != "Vendor":
		frappe.throw(_("{0} is not a purchase deal.").format(name))
	return doc


def _purchase_lines(doc, s):
	"""(item, qty, rate) per supply row: item from Product Line + Tier (Settings Quotation Item), lb lines in lb."""
	rows, missing = [], []
	for line in sales_ops.deal_lines(frappe._dict(doc.as_dict())):
		row = sales_ops.product_row(s, line.product_line, line.tier)
		label = " ".join(x for x in (line.product_line, line.tier) if x)
		if not (row and row.quotation_item):
			missing.append(label)
			continue
		if not flt(line.total_grams):
			continue
		per = sales_ops.UNIT_GRAMS["lb"] if sales_ops.line_unit(s, line.product_line) == "lb" else 1.0
		rows.append(frappe._dict(item_code=row.quotation_item, qty=flt(line.total_grams) / per, rate=flt(line.price_per_gram) * per,
			warehouse=_warehouse(s, row)))
	if missing:
		frappe.throw(_("Set an item (Quotation Item) for {0} in Sales Pipeline Settings > Product Lines first.").format(", ".join(missing)))
	if not rows:
		frappe.throw(_("Add the supply rows (product line, quantity and price) to this deal first."))
	return rows


def _warehouse(s, row):
	"""Where the goods arrive: the product line's first warehouse in Settings, else Stock Settings' default warehouse,
	else the item's default warehouse for the company."""
	company = _company(s)
	for wh in row.warehouses or []:
		if frappe.db.get_value("Warehouse", wh, "company") == company:
			return wh
	wh = frappe.db.get_single_value("Stock Settings", "default_warehouse")
	if wh and frappe.db.get_value("Warehouse", wh, "company") == company:
		return wh
	return frappe.db.get_value("Item Default", {"parent": row.quotation_item, "company": company}, "default_warehouse") or \
		frappe.db.get_value("Warehouse", {"company": company, "is_group": 0, "disabled": 0}, "name", order_by="creation asc")


def _company(s):
	return s.stock_company or frappe.defaults.get_user_default("Company") or frappe.db.get_single_value("Global Defaults", "default_company")


@frappe.whitelist(methods=["POST"])
def create_supplier(name):
	"""Vendor card without a Supplier: make one from the card (name, contact, email, phone, address, vendor type as
	Supplier Group) and link it to the card and its purchase deals."""
	acc = frappe.get_doc(ACC, name)
	acc.check_permission("write")
	if acc.party_type != "Vendor":
		frappe.throw(_("{0} is not a vendor.").format(acc.account_name))
	if acc.supplier:
		return acc.supplier
	frappe.has_permission("Supplier", "create", throw=True)
	group = acc.vendor_type if acc.vendor_type and frappe.db.exists("Supplier Group", acc.vendor_type) else None
	if acc.vendor_type and not group and frappe.has_permission("Supplier Group", "create"):
		parent = frappe.db.get_value("Supplier Group", {"is_group": 1, "parent_supplier_group": ("in", ["", None])}, "name")
		g = frappe.get_doc({"doctype": "Supplier Group", "supplier_group_name": acc.vendor_type, "parent_supplier_group": parent})
		g.insert()
		group = g.name
	sup = frappe.new_doc("Supplier")
	sup.supplier_name = acc.account_name
	sup.supplier_type = "Company"
	if group:
		sup.supplier_group = group
	sup.insert()
	if acc.contact_name or acc.email or acc.phone:
		first, _sp, last = (acc.contact_name or acc.account_name).partition(" ")
		c = frappe.get_doc({"doctype": "Contact", "first_name": first, "last_name": last or None,
			"links": [{"link_doctype": "Supplier", "link_name": sup.name}]})
		if acc.email:
			c.append("email_ids", {"email_id": acc.email, "is_primary": 1})
		if acc.phone:
			c.append("phone_nos", {"phone": acc.phone, "is_primary_mobile_no": 1})
		c.insert(ignore_permissions=True)
		frappe.db.set_value("Supplier", sup.name, "supplier_primary_contact", c.name)
	if (acc.location_address or "").strip():
		lines = [x.strip() for x in acc.location_address.splitlines() if x.strip()]
		a = frappe.get_doc({"doctype": "Address", "address_title": acc.account_name, "address_type": "Billing",
			"address_line1": lines[0][:140], "address_line2": ", ".join(lines[1:])[:140] or None, "city": "-",
			"links": [{"link_doctype": "Supplier", "link_name": sup.name}]})
		a.insert(ignore_permissions=True)
		frappe.db.set_value("Supplier", sup.name, "supplier_primary_address", a.name)
	acc.supplier = sup.name
	acc.save()
	return sup.name


@frappe.whitelist(methods=["POST"])
def request_quotation(name):
	"""Draft Request for Quotation for the deal's supply rows and Supplier; linked to the deal."""
	doc = _vendor_deal(name)
	frappe.has_permission("Request for Quotation", "create", throw=True)
	if not doc.supplier:
		frappe.throw(_("Link a Supplier first (Create Supplier on the vendor card)."))
	s = sales_ops.get_settings("Vendor")
	rfq = frappe.new_doc("Request for Quotation")
	rfq.company = _company(s)
	rfq.transaction_date = nowdate()
	rfq.message_for_supplier = _("Please send your quotation for the items below.")
	rfq.append("suppliers", {"supplier": doc.supplier})
	for r in _purchase_lines(doc, s):
		uom = frappe.db.get_value("Item", r.item_code, "stock_uom")
		rfq.append("items", {"item_code": r.item_code, "qty": r.qty, "schedule_date": nowdate(), "uom": uom,
			"stock_uom": uom, "conversion_factor": 1, "warehouse": r.warehouse})
	rfq.flags.ignore_mandatory = True
	rfq.insert()
	doc.db_set("request_for_quotation", rfq.name)
	doc.add_comment("Info", _("Request for Quotation {0} created").format(rfq.name))
	sales_ops.publish_board_update(doc.name)
	return rfq.name


@frappe.whitelist(methods=["POST"])
def create_purchase_order(name):
	"""Draft Purchase Order from a PO Ready deal (item from product line + tier mapping, qty, rate); linked to the deal."""
	doc = _vendor_deal(name)
	frappe.has_permission("Purchase Order", "create", throw=True)
	if doc.purchase_order and frappe.db.exists("Purchase Order", {"name": doc.purchase_order, "docstatus": ("<", 2)}):
		return doc.purchase_order
	if not doc.supplier:
		frappe.throw(_("Link a Supplier first (Create Supplier on the vendor card)."))
	s = sales_ops.get_settings("Vendor")
	st = sales_ops.stage_info(s, doc.stage)
	# PO Ready = the last open purchase stage in Settings
	ready = next((x for x in reversed(s.stages) if not x.is_closed), None)
	if ready and st and not st.is_closed and st.sort_order < ready.sort_order:
		frappe.throw(_("Move the deal to {0} before creating the Purchase Order.").format(ready.name))
	po = frappe.new_doc("Purchase Order")
	po.supplier = doc.supplier
	po.company = _company(s)
	po.transaction_date = nowdate()
	po.schedule_date = doc.expected_close or doc.delivery_pickup or nowdate()
	for r in _purchase_lines(doc, s):
		po.append("items", {"item_code": r.item_code, "qty": r.qty, "rate": r.rate, "schedule_date": po.schedule_date,
			"warehouse": r.warehouse})
	po.run_method("set_missing_values")
	po.insert()
	doc.db_set("purchase_order", po.name)
	doc.add_comment("Info", _("Purchase Order {0} created").format(po.name))
	sales_ops.publish_board_update(doc.name)
	return po.name


@frappe.whitelist()
def make_quotation(name):
	"""Unsaved Quotation for the deal's Customer: item from Product Line + Tier, qty = grams, rate = price per gram."""
	doc = frappe.get_doc(DT, name)
	doc.check_permission("read")
	frappe.has_permission("Quotation", "create", throw=True)
	if doc.party_type == "Vendor":
		frappe.throw(_("A purchase deal uses Request Quotation and Create Purchase Order instead."))
	if not doc.customer:
		frappe.throw(_("Link a Customer to this deal before creating a Quotation."))
	s = sales_ops.get_settings()
	q = frappe.new_doc("Quotation")
	q.quotation_to = "Customer"
	q.party_name = doc.customer
	missing = []
	rates = []
	lines = sales_ops.deal_lines(frappe._dict(doc.as_dict()))
	for line in lines:
		row = sales_ops.product_row(s, line.product_line, line.tier)
		if row and row.quotation_item:
			if flt(line.total_grams):
				# lb lines (fresh frozen) are quoted in lb, the rest in grams
				per = sales_ops.UNIT_GRAMS["lb"] if sales_ops.line_unit(s, line.product_line) == "lb" else 1.0
				q.append("items", {"item_code": row.quotation_item, "qty": flt(line.total_grams) / per, "rate": flt(line.price_per_gram) * per})
				rates.append(flt(line.price_per_gram) * per)
		else:
			missing.append(" ".join(x for x in (line.product_line, line.tier) if x))
	message = None
	if missing or not lines:
		message = _("No Quotation Item is set for {0} in Sales Pipeline Settings. Add the item on the Quotation.").format(
			", ".join(missing) or _("this deal"))
	q.run_method("set_missing_values")
	for it, rate in zip(q.get("items") or [], rates):
		it.rate = rate
	q.run_method("calculate_taxes_and_totals")
	out = q.as_dict(convert_dates_to_str=True)
	out["__islocal"] = 1
	for it in out.get("items") or []:
		it["__islocal"] = 1
		it["parent"] = None
		it["name"] = None
	return {"doc": out, "message": message}


@frappe.whitelist()
def export_xlsx(names):
	from frappe.utils.xlsxutils import make_xlsx

	if isinstance(names, str):
		names = json.loads(names)
	frappe.has_permission(DT, "read", throw=True)
	s = sales_ops.get_settings()
	rows = frappe.get_list(DT, fields=FIELDS, filters={"name": ("in", names or [""])}, limit_page_length=0)
	_products(rows)
	order = {n: i for i, n in enumerate(names or [])}
	rows.sort(key=lambda r: order.get(r.name, 0))
	data = [[c[0] for c in EXPORT_COLUMNS]]
	for r in rows:
		st = sales_ops.stage_info(s, r.stage)
		r.probability = st.probability if st else 0
		r.weighted_value = flt(r.deal_value) * flt(r.probability) / 100.0
		r.owner_name = sales_ops.owner_label(s, r.deal_owner) if r.deal_owner else ""
		lines = sales_ops.deal_lines(r)
		r.products_text = products_text(lines)
		r.total_grams = sum(flt(x.total_grams) for x in lines)
		line = []
		for _label, key in EXPORT_COLUMNS:
			v = r.get(key)
			if key == "modified" and v:
				v = frappe.utils.format_datetime(v)
			elif key in DATE_FIELDS and v:
				v = getdate(v)
			line.append("" if v is None else v)
		data.append(line)
	xlsx = make_xlsx(data, "Pipeline")
	frappe.response["filename"] = "Sales_Pipeline_{0}.xlsx".format(nowdate())
	frappe.response["filecontent"] = xlsx.getvalue()
	frappe.response["type"] = "binary"


# ---------- accounts (Leads board) ----------


def _volumes(accounts):
	names = [a.name for a in accounts]
	by = {}
	if names:
		for r in frappe.get_all(
			sales_ops.VOLUME, filters={"parenttype": ACC, "parent": ("in", names)},
			fields=["name", "parent"] + list(VOL_FIELDS) + ["price_unit", "price_per_gram", "weekly_grams", "monthly_grams", "monthly_value"],
			order_by="idx asc",
		):
			by.setdefault(r.parent, []).append(r)
	for a in accounts:
		a.volume = by.get(a.name, [])


def _accounts(s, today, deals, side="Customer"):
	"""Accounts the user may see, with lead status, volume rows, totals of their deals and attention flags."""
	if not frappe.has_permission(ACC, "read"):
		return []
	rows = frappe.get_list(ACC, fields=ACC_FIELDS, filters={"party_type": side}, order_by="creation asc", limit_page_length=0)
	_volumes(rows)
	_co_owners(rows, ACC)
	stats = sales_ops.deal_stats(deals)
	_account_touches(rows, deals)
	if side == "Customer":
		_last_orders(rows)
	for a in rows:
		sales_ops.enrich_account(a, s, today, stats)
	_buyer_titles(rows)
	if side == "Vendor":
		_vendor_accounts(rows, today)
	return rows


def _account_touches(rows, deals):
	"""a.last_touch: newest note, call or email on the account or on any of its deals."""
	touches = sales_ops.last_touches({ACC: [a.name for a in rows]})
	by_acc = {}
	for d in deals:
		if d.get("pipeline_account") and d.get("last_touch"):
			t = by_acc.get(d.pipeline_account)
			by_acc[d.pipeline_account] = max(t, d.last_touch) if t else d.last_touch
	for a in rows:
		t = [x for x in (touches.get((ACC, a.name)), by_acc.get(a.name)) if x]
		a.last_touch = max(t) if t else None


def _last_orders(rows):
	"""a.last_order: date of the customer's latest invoice or open sales order (Recurring Customer cards)."""
	last = sales_ops.last_orders([a.customer for a in rows if a.get("customer")])
	for a in rows:
		a.last_order = str(last[a.customer]) if a.get("customer") and last.get(a.customer) else None


DOC_EXPIRY_DAYS = 30


def _vendor_accounts(rows, today):
	"""Compliance docs (a red Doc expiring flag within 30 days, counted in Needs attention) and the last purchase date."""
	names = [a.name for a in rows]
	docs = {}
	if names:
		for r in frappe.get_all("Sales Pipeline Compliance Doc", filters={"parenttype": ACC, "parent": ("in", names)},
				fields=["name", "parent", "document_type", "file", "expiry_date", "notes"], order_by="idx asc"):
			docs.setdefault(r.parent, []).append(r)
	suppliers = list({a.supplier for a in rows if a.supplier})
	last = {}
	if suppliers:
		for r in frappe.db.sql("""select supplier, max(posting_date) d from `tabPurchase Invoice`
				where docstatus = 1 and supplier in %(s)s group by supplier""", {"s": tuple(suppliers)}, as_dict=True):
			last[r.supplier] = r.d
		for r in frappe.db.sql("""select supplier, max(posting_date) d from `tabPurchase Receipt`
				where docstatus = 1 and supplier in %(s)s group by supplier""", {"s": tuple(suppliers)}, as_dict=True):
			if not last.get(r.supplier) or r.d > last[r.supplier]:
				last[r.supplier] = r.d
	for a in rows:
		a.compliance_docs = docs.get(a.name, [])
		expiring = [d for d in a.compliance_docs if d.expiry_date and (getdate(d.expiry_date) - today).days <= DOC_EXPIRY_DAYS]
		a.doc_expiring = [{"document_type": d.document_type, "expiry_date": str(d.expiry_date)} for d in expiring]
		a.last_purchase = str(last[a.supplier]) if a.supplier and last.get(a.supplier) else None
		if expiring:
			first = min(getdate(d.expiry_date) for d in expiring)
			label = _("Doc expired") if first < today else _("Doc expiring")
			a.flags = (a.flags or []) + [{"key": "doc_expiring", "label": label, "kind": "action"}]
			a.attention = True


def _vendor_extras(accounts, today):
	"""Vendors side KPI: spend this month = submitted Purchase Invoices of this month (net of returns)."""
	start = today.replace(day=1)
	spend = frappe.db.sql("""select ifnull(sum(base_grand_total), 0) from `tabPurchase Invoice`
		where docstatus = 1 and posting_date between %s and %s""", (start, today))[0][0] \
		if frappe.has_permission("Purchase Invoice", "read") else None
	return {"spend_month": flt(spend) if spend is not None else None, "month_start": str(start)}


def _set_volume(doc, rows):
	"""Volume rows from the page. Rows keep their name so Activity shows what really changed."""
	if isinstance(rows, str):
		rows = json.loads(rows or "[]")
	existing = {r.name: r for r in doc.get("volume") or []}
	keep, private = [], []
	for i, row in enumerate(rows or [], start=1):
		row = row or {}
		vals = {}
		for f in VOL_FIELDS:
			v = row.get(f)
			if f in VOL_NUM:
				v = flt(v)
				if v < 0:
					frappe.throw(_("Volume row {0}: amounts cannot be negative.").format(i))
			else:
				v = (v or "").strip() if isinstance(v, str) else (v or "")
			vals[f] = v
		if not (vals["product_line"] or vals["weekly_volume"] or vals["wants_qty"]):
			continue
		r = existing.get(row.get("name")) if row.get("name") else None
		old_note = ((r.notes if r else "") or "").strip()
		if _private_author() and vals["notes"] and vals["notes"] != old_note:
			# the row keeps its old note; what he typed becomes a private note
			private.append((_("Requirement {0}").format(" · ".join(x for x in (vals["product_line"], vals["tier"]) if x) or i),
				vals["notes"]))
			vals["notes"] = old_note
		if r:
			r.update(vals)
		else:
			r = doc.append("volume", vals)
		keep.append(r)
	doc.set("volume", keep)
	for i, r in enumerate(keep, start=1):
		r.idx = i
	return private


@frappe.whitelist()
def update_account(name, values):
	"""Apply a change from the Leads board; the account's validate() enforces every rule."""
	if isinstance(values, str):
		values = json.loads(values)
	bad = set(values) - ACC_EDITABLE
	if bad:
		frappe.throw(_("These fields cannot be changed from the board: {0}").format(", ".join(sorted(bad))))
	doc = frappe.get_doc(ACC, name)
	doc.check_permission("write")
	vol = values.pop("volume", None) if "volume" in values else False
	co = values.pop("co_owners", None) if "co_owners" in values else False
	private = _divert_notes(values, doc)
	for key, value in values.items():
		if isinstance(value, str):
			value = value.strip()
		if value in ("", None):
			value = None
		elif key == "next_step_due":
			value = str(getdate(value))
		if key in ("account_name", "lead_status", "account_owner") and not value:
			frappe.throw(_("{0} cannot be empty.").format(_(frappe.get_meta(ACC).get_label(key))))
		doc.set(key, value)
	if vol is not False:
		private += _set_volume(doc, vol)
	if co is not False:
		_set_co_owners(doc, co)
	doc.save()
	_post_private(ACC, doc.name, private)
	return {"name": doc.name, "volume": [r.name for r in doc.get("volume") or []]}


# ---------- possible duplicate accounts ----------

_DUP_STOP = {"llc", "inc", "co", "corp", "corporation", "ltd", "company", "the", "distro", "distribution", "dba", "and"}


def _dup_name(name):
	"""'Perfect Union, LLC (Distro)' -> 'perfectunion': lower case, no brackets, no company suffixes, letters and digits."""
	import re

	n = re.sub(r"\(.*?\)", " ", (name or "").lower()).replace("&", " and ")
	words = [w for w in re.split(r"[^a-z0-9]+", n) if w and w not in _DUP_STOP]
	return "".join(words)


def _dup_phone(phone):
	digits = "".join(ch for ch in (phone or "") if ch.isdigit())
	return digits[-10:] if len(digits) >= 7 else ""


def _dup_reason(a, b):
	"""Why two accounts look like the same buyer, or None."""
	from difflib import SequenceMatcher

	if a.get("customer") and a.get("customer") == b.get("customer"):
		return _("same customer")
	ea, eb = (a.get("email") or "").strip().lower(), (b.get("email") or "").strip().lower()
	if ea and ea == eb:
		return _("same email")
	pa, pb = _dup_phone(a.get("phone")), _dup_phone(b.get("phone"))
	if pa and pa == pb:
		return _("same phone")
	na, nb = a.get("_n"), b.get("_n")
	if not (na and nb):
		return None
	if na == nb:
		return _("same name")
	if min(len(na), len(nb)) >= 5 and (na.startswith(nb) or nb.startswith(na)):
		return _("similar name")
	if min(len(na), len(nb)) >= 4:
		m = SequenceMatcher(None, na, nb)
		if m.real_quick_ratio() >= 0.85 and m.quick_ratio() >= 0.85 and m.ratio() >= 0.85:
			return _("similar name")
	return None


DUP_FIELDS = ["name", "account_name", "lead_status", "account_owner", "customer", "email", "phone", "contact_name", "creation"]


def _dup_row(r, s, readable=None):
	return {
		"name": r.name, "account": r.account_name, "lead_status": r.lead_status, "contact_name": r.contact_name,
		"email": r.email, "phone": r.phone, "customer": r.customer,
		"owner_name": sales_ops.owner_label(s, r.account_owner) if r.account_owner else _("Unassigned"),
		"can_open": readable is None or r.name in readable,
	}


@frappe.whitelist()
def possible_duplicates(values, side=None):
	"""New Lead dialog: existing accounts that look like the one being created (same customer, email or phone, or a
	similar name). Accounts of other owners are listed too, so the same buyer is not added twice."""
	if isinstance(values, str):
		values = json.loads(values)
	frappe.has_permission(ACC, "create", throw=True)
	side = sales_ops.side_of(side or values.get("party_type"))
	s = sales_ops.get_settings(side)
	cand = frappe._dict({k: values.get(k) for k in ("customer", "email", "phone")})
	name = values.get("account_name") or (frappe.db.get_value("Customer", values["customer"], "customer_name") if values.get("customer") else "")
	cand._n = _dup_name(name)
	rows = frappe.get_all(ACC, filters={"party_type": side}, fields=DUP_FIELDS, order_by="creation asc", limit_page_length=0)
	readable = set(frappe.get_list(ACC, filters={"party_type": side}, pluck="name", limit_page_length=0))
	out = []
	for r in rows:
		r._n = _dup_name(r.account_name)
		why = _dup_reason(cand, r)
		if why:
			out.append(dict(_dup_row(r, s, readable), reason=why))
	return out[:20]


@frappe.whitelist()
def duplicate_groups(side=None):
	"""Leads board > Duplicates: groups of accounts (that the user can see) which look like the same buyer."""
	frappe.has_permission(ACC, "read", throw=True)
	side = sales_ops.side_of(side)
	s = sales_ops.get_settings(side)
	rows = frappe.get_list(ACC, filters={"party_type": side}, fields=DUP_FIELDS, order_by="creation asc", limit_page_length=0)
	for r in rows:
		r._n = _dup_name(r.account_name)
	parent = list(range(len(rows)))

	def find(i):
		while parent[i] != i:
			parent[i] = parent[parent[i]]
			i = parent[i]
		return i

	reasons = {}
	for i in range(len(rows)):
		for j in range(i + 1, len(rows)):
			why = _dup_reason(rows[i], rows[j])
			if why:
				ri, rj = find(i), find(j)
				if ri != rj:
					parent[rj] = ri
				reasons.setdefault(i, set()).add(why)
				reasons.setdefault(j, set()).add(why)
	groups = {}
	for i in range(len(rows)):
		if i in reasons:
			groups.setdefault(find(i), []).append(i)
	out = []
	for members in groups.values():
		if len(members) < 2:
			continue
		out.append({
			"reason": ", ".join(sorted({w for i in members for w in reasons.get(i, ())})),
			"accounts": [_dup_row(rows[i], s) for i in members],
		})
	out.sort(key=lambda g: g["accounts"][0]["account"].lower())
	return out


@frappe.whitelist()
def create_account(values):
	"""New Lead dialog on the Leads board."""
	if isinstance(values, str):
		values = json.loads(values)
	frappe.has_permission(ACC, "create", throw=True)
	bad = set(values) - ACC_CREATE
	if bad:
		frappe.throw(_("These fields cannot be set from the New Lead dialog: {0}").format(", ".join(sorted(bad))))
	vol = values.pop("volume", None)
	co = values.pop("co_owners", None)
	values = {k: (v.strip() if isinstance(v, str) else v) for k, v in values.items()}
	values = {k: v for k, v in values.items() if v not in ("", None)}
	values["party_type"] = side = sales_ops.side_of(values.get("party_type"))
	if not sales_ops.can_see_side(side):
		frappe.throw(_("You do not have access to the {0} side of the board.").format(_(side)), frappe.PermissionError)
	if side == "Vendor":
		values.pop("customer", None)
		if not values.get("account_name") and not values.get("supplier"):
			frappe.throw(_("Please enter the vendor name or choose a Supplier."))
		if values.get("supplier"):
			frappe.has_permission("Supplier", "read", doc=values["supplier"], throw=True)
			hit = sales_ops.find_account(side="Vendor", supplier=values["supplier"])
			if hit:
				frappe.throw(_("{0} already has a vendor card on the board: {1}").format(
					values["supplier"], frappe.db.get_value(ACC, hit, "account_name")))
			if not values.get("account_name"):
				values["account_name"] = frappe.db.get_value("Supplier", values["supplier"], "supplier_name") or values["supplier"]
	else:
		values.pop("supplier", None)
		values.pop("vendor_type", None)
	if not values.get("account_name") and not values.get("customer"):
		frappe.throw(_("Please enter the account name or choose a Customer."))
	if values.get("customer"):
		frappe.has_permission("Customer", "read", doc=values["customer"], throw=True)
		hit = sales_ops.find_account(values["customer"])
		if hit:
			frappe.throw(_("{0} already has an account on the Leads board: {1}").format(
				values["customer"], frappe.db.get_value(ACC, hit, "account_name")))
	doc = frappe.new_doc(ACC)
	private = _divert_notes(values)
	for key, value in values.items():
		doc.set(key, str(getdate(value)) if key == "next_step_due" else value)
	if vol:
		private += _set_volume(doc, vol)
	if co:
		_set_co_owners(doc, co)
	doc.insert()
	_post_private(ACC, doc.name, private)
	return doc.name


def _vol_label(r):
	r = frappe._dict(r or {})
	head = " · ".join(x for x in (r.product_line, r.tier) if x) or _("No product line")
	unit = r.uom or "g"
	parts = []
	if flt(r.weekly_volume):
		parts.append(_("{0} {1} {2}/week").format(
			_("produces") if r.activity == "Produce" else _("procures"), "{0:g}".format(flt(r.weekly_volume)), unit))
	if flt(r.wants_qty):
		parts.append(_("wants {0} {1}/{2}").format("{0:g}".format(flt(r.wants_qty)), unit, _("week") if r.wants_per == "Week" else _("month")))
	return head + (": " + ", ".join(parts) if parts else "")


def _vol_lines(data):
	out = []
	for key, verb in (("added", _("Volume added: {0}")), ("removed", _("Volume removed: {0}"))):
		for row in data.get(key) or []:
			if isinstance(row, (list, tuple)) and len(row) == 2 and row[0] == "volume" and isinstance(row[1], dict):
				out.append(("product", verb.format(_vol_label(row[1]))))
	for row in data.get("row_changed") or []:
		if isinstance(row, (list, tuple)) and len(row) == 4 and row[0] == "volume":
			diffs = [
				"{0} {1} → {2}".format(_(VOL_LABELS[c[0]]), c[1] if c[1] not in (None, "") else "—", c[2] if c[2] not in (None, "") else "—")
				for c in row[3] or []
				if isinstance(c, (list, tuple)) and len(c) == 3 and c[0] in VOL_LABELS
			]
			if diffs:
				out.append(("product", _("Volume row {0} changed: {1}").format(cint(row[1]) + 1, "; ".join(diffs))))
	return out


def _account_activity(doc):
	"""Lead status, owner, follow-up, buyer and volume changes, emails, and the account's deals opening and closing."""
	s = sales_ops.get_settings()
	items = [{"kind": "created", "text": _("Account created by {0}").format(_who(doc.owner)), "detail": "", "on": str(doc.creation)}]
	for v in frappe.get_all("Version", filters={"ref_doctype": ACC, "docname": doc.name}, fields=["data", "owner", "creation"],
			order_by="creation desc", limit_page_length=500):
		try:
			data = json.loads(v.data or "{}")
		except ValueError:
			continue
		by = _who(v.owner)
		ch = {row[0]: (row[1], row[2]) for row in data.get("changed") or [] if isinstance(row, (list, tuple)) and len(row) == 3}
		lines = []
		if "lead_status" in ch:
			lines.append(("stage", _("Lead status changed from {0} to {1}").format(ch["lead_status"][0] or _("not set"), ch["lead_status"][1])))
		if "account_owner" in ch:
			old, new = ch["account_owner"]
			lines.append(("owner", _("Relationship manager changed from {0} to {1}").format(
				sales_ops.owner_label(s, old) if old else _("Unassigned"), sales_ops.owner_label(s, new) if new else _("Unassigned"))))
		if "account_name" in ch:
			lines.append(("buyer", _("Renamed from {0} to {1}").format(ch["account_name"][0], ch["account_name"][1])))
		if "customer" in ch and ch["customer"][1]:
			lines.append(("buyer", _("Customer set to {0}").format(_party_title("Customer", ch["customer"][1]))))
		elif "lead" in ch and ch["lead"][1]:
			lines.append(("buyer", _("Lead set to {0}").format(_party_title("Lead", ch["lead"][1]))))
		if "next_step_due" in ch:
			old, new = ch["next_step_due"]
			lines.append(("date", _("Next follow-up set to {0}").format(new) if new else _("Next follow-up cleared (was {0})").format(old)))
		lines += _vol_lines(data)
		for key, verb in (("added", _("{0} added as a co-owner")), ("removed", _("{0} removed as a co-owner"))):
			for row in data.get(key) or []:
				if isinstance(row, (list, tuple)) and len(row) == 2 and row[0] == "co_owners" and isinstance(row[1], dict):
					lines.append(("owner", verb.format(sales_ops.owner_label(s, row[1].get("user")))))
		for kind, text in lines:
			items.append({"kind": kind, "text": _("{0} by {1}").format(text, by), "detail": "", "on": str(v.creation)})
	for c in frappe.get_all(
		"Communication",
		filters={"reference_doctype": ACC, "reference_name": doc.name, "communication_type": "Communication", "communication_medium": "Email"},
		fields=["sent_or_received", "recipients", "sender", "sender_full_name", "owner", "subject", "communication_date", "creation"],
		order_by="creation desc", limit_page_length=200,
	):
		sent = c.sent_or_received == "Sent"
		items.append({
			"kind": "email" if sent else "email_in",
			"text": _("Email sent to {0} by {1}").format(_short_recipients(c.recipients), _who(c.owner)) if sent
			else _("Email received from {0}").format(c.sender_full_name or c.sender or _("unknown sender")),
			"detail": c.subject or "", "on": str(c.communication_date or c.creation),
		})
	# the deals on this account the user can see: opened, won, lost
	deals = frappe.get_list(DT, filters={"pipeline_account": doc.name}, fields=["name", "product_line", "tier", "lost_reason"], limit_page_length=0)
	if deals:
		won, lost = sales_ops.won_stage(s), sales_ops.lost_stage(s)
		label = {d.name: (" · ".join(x for x in (d.product_line, d.tier) if x) + " ") if d.product_line else "" for d in deals}
		reason = {d.name: d.lost_reason for d in deals}
		for r in frappe.get_all("Sales Pipeline Stage Log", filters={"parenttype": DT, "parent": ("in", list(label))},
				fields=["parent", "from_stage", "to_stage", "changed_by", "changed_on"], limit_page_length=0):
			if not r.from_stage:
				kind, text = "created", _("New deal: {0}{1} by {2}").format(label[r.parent], r.parent, _who(r.changed_by))
			elif won and r.to_stage == won.name:
				kind, text = "won", _("Deal won: {0}{1}").format(label[r.parent], r.parent)
			elif lost and r.to_stage == lost.name:
				kind, text = "lost", _("Deal lost: {0}{1}").format(label[r.parent], r.parent)
			else:
				continue
			items.append({"kind": kind, "text": text, "detail": (reason.get(r.parent) or "") if kind == "lost" else "", "on": str(r.changed_on)})
	items.sort(key=lambda x: x["on"], reverse=True)
	return items


ACC_EXPORT = [
	("Account", "account_name"), ("Lead Status", "lead_status"), ("Relationship Manager", "owner_name"),
	("Volume / Week (g)", "weekly_volume"), ("Wants / Month (g)", "monthly_demand"), ("Potential / Month", "monthly_potential"),
	("Weighted / Month", "weighted_potential"), ("Open Deals", "open_deals"), ("Open Deal Value", "open_value"),
	("Next Follow-up", "next_step_due"), ("Customer", "customer"), ("Lead", "lead"), ("Contact Name", "contact_name"),
	("Phone", "phone"), ("Email", "email"), ("Location / Address", "location_address"), ("License #", "license_number"),
	("Lead Source", "lead_source"), ("Relationship Notes", "relationship_notes"), ("Last Updated", "modified"), ("ID", "name"),
]
VOL_EXPORT = [
	("Account", "account_name"), ("Lead Status", "lead_status"), ("Product Line", "product_line"), ("Tier", "tier"),
	("They", "activity"), ("Volume / Week", "weekly_volume"), ("Wants From Us", "wants_qty"), ("Per", "wants_per"), ("Unit", "uom"),
	("Price", "price"), ("Price per", "price_unit"), ("Volume / Week (g)", "weekly_grams"), ("Wants / Month (g)", "monthly_grams"),
	("Potential / Month", "monthly_value"), ("Notes", "notes"),
]


@frappe.whitelist()
def export_accounts_xlsx(names):
	"""Leads board export: one sheet of accounts and one of their volume rows."""
	from openpyxl import Workbook
	from io import BytesIO

	if isinstance(names, str):
		names = json.loads(names)
	frappe.has_permission(ACC, "read", throw=True)
	s = sales_ops.get_settings()
	today = getdate(nowdate())
	rows = frappe.get_list(ACC, fields=ACC_FIELDS, filters={"name": ("in", names or [""])}, limit_page_length=0)
	_volumes(rows)
	deals = frappe.get_list(DT, fields=["name", "pipeline_account", "stage", "deal_value"], filters={"pipeline_account": ("in", names or [""])},
		limit_page_length=0)
	for d in deals:
		st = sales_ops.stage_info(s, d.stage) or frappe._dict(is_closed=0, is_won=0, probability=0)
		d.is_closed, d.is_won = st.is_closed, st.is_closed and st.is_won
		d.weighted_value = flt(d.deal_value) * flt(st.probability) / 100.0
	stats = sales_ops.deal_stats(deals)
	order = {n: i for i, n in enumerate(names or [])}
	rows.sort(key=lambda r: order.get(r.name, 0))
	wb = Workbook()
	ws = wb.active
	ws.title = "Accounts"
	ws.append([c[0] for c in ACC_EXPORT])
	vs = wb.create_sheet("Volume")
	vs.append([c[0] for c in VOL_EXPORT])
	for r in rows:
		sales_ops.enrich_account(r, s, today, stats)
		r.owner_name = sales_ops.owner_label(s, r.account_owner) if r.account_owner else ""
		ws.append(["" if r.get(k) is None else (getdate(r[k]) if k == "next_step_due" and r[k] else
			(frappe.utils.format_datetime(r[k]) if k == "modified" else r[k])) for _l, k in ACC_EXPORT])
		for v in r.volume:
			v.account_name, v.lead_status = r.account_name, r.lead_status
			vs.append(["" if v.get(k) is None else v[k] for _l, k in VOL_EXPORT])
	out = BytesIO()
	wb.save(out)
	frappe.response["filename"] = "Sales_Accounts_{0}.xlsx".format(nowdate())
	frappe.response["filecontent"] = out.getvalue()
	frappe.response["type"] = "binary"


# ---------- account search (New Deal) and Frappe CRM leads ----------

CRM = "CRM Lead"
CRM_FIELDS = ["name", "organization", "lead_name", "first_name", "last_name", "email", "mobile_no", "phone",
	"lead_owner", "status", "source", "creation"]
# more CRM Lead fields a pull copies, when this site has them
CRM_EXTRA_FIELDS = ["website", "custom_address", "custom_city", "custom_state", "custom_license_name", "custom_license_number",
	"custom_license_type", "custom_notes", "custom_next_followup_date", "custom_erp_customer", "custom_payment_terms",
	"custom_credit_terms", "custom_account_owner", "custom_pipeline"]
# CRM Lead Source -> the board's Lead Source list, when the names differ
CRM_SOURCE_ALIASES = {
	"reference": "Referral", "referral": "Referral", "network": "Referral", "supplier reference": "Referral",
	"customer's vendor": "Referral", "existing customer": "Existing client", "website": "Inbound", "facebook": "Inbound",
	"email": "Inbound", "advertisement": "Inbound", "walk in": "Inbound", "campaign": "Inbound", "mass mailing": "Inbound",
	"cold calling": "Outbound", "exhibition": "Event",
}
# CRM status -> the lead status of the account (the first one that is set up in Settings); anything else: the first status
CRM_STATUS_MAP = {
	"qualified": ("Qualified Lead",), "sample/qc": ("Hot Lead", "Qualified Lead"), "active": ("Active Customer", "Recurring Customer"),
	"converted": ("Active Customer", "Recurring Customer"), "inactive": ("Dormant Customer",), "lost": ("Lost Customer",),
	"junk": ("Lost Customer",),
}
# comments the board and the CRM bridge write on a CRM lead; not copied back as notes
CRM_OWN_COMMENTS = ("Sent to Sales Operation Board", "Sent to the Leads board", "Merged from ")


def _crm_installed():
	return bool(frappe.db.exists("DocType", CRM))


def _crm_title(r):
	return (r.organization or "").strip() or _crm_person(r) or r.name


def _crm_person(r):
	name = " ".join(x.strip() for x in (r.first_name or "", r.last_name or "") if x and x.strip())
	return name or (r.lead_name or "").strip()


def _crm_fields():
	meta = frappe.get_meta(CRM)
	return CRM_FIELDS + [f for f in CRM_EXTRA_FIELDS if meta.has_field(f)]


def _crm_on_board(names, board="deal"):
	"""{crm lead: deal} for the CRM leads already on the Deals board; board="lead": {crm lead: account} on the Leads
	board (an account pulled from it, or the account of its deal)."""
	if not names:
		return {}
	deals = frappe.get_all(DT, filters={"crm_lead": ("in", list(names))}, fields=["name", "crm_lead", "pipeline_account"])
	if board != "lead":
		return {r.crm_lead: r.name for r in deals}
	out = {r.crm_lead: r.pipeline_account for r in deals if r.pipeline_account}
	for r in frappe.get_all(ACC, filters={"crm_lead": ("in", list(names))}, fields=["name", "crm_lead"], order_by="creation asc"):
		out.setdefault(r.crm_lead, r.name)
	return out


def _crm_co_owners(names):
	"""{crm lead: [co-owner users]}."""
	if not names or not frappe.get_meta(CRM).has_field("co_owners"):
		return {}
	out = {}
	for r in frappe.get_all("Sales Pipeline Co Owner", filters={"parenttype": CRM, "parent": ("in", list(names))},
			fields=["parent", "user"], order_by="idx asc"):
		out.setdefault(r.parent, []).append(r.user)
	return out


def _can_import(lead_owner, user=None, co_owners=None):
	"""Pipeline managers send or pull any CRM lead; everyone else only the leads they own or co-own in CRM."""
	user = user or frappe.session.user
	return sales_ops.is_manager(user) or (lead_owner or "") == user or user in (co_owners or [])


@frappe.whitelist()
def search_accounts(txt=None, board=None, side=None):
	"""New Deal > Account (New Lead > Account with board="lead"), from the second character: deals on this board
	(board="lead": lead accounts), CRM leads and Customers, up to 5 each."""
	lead = board == "lead"
	frappe.has_permission(ACC if lead else DT, "read", throw=True)
	side = sales_ops.side_of(side)
	if not sales_ops.can_see_side(side):
		frappe.throw(_("You do not have access to the {0} side of the board.").format(_(side)), frappe.PermissionError)
	vendor = side == "Vendor"
	txt = " ".join((txt or "").split())
	if len(txt) < 2:
		return {"deals": [], "accounts": [], "crm_leads": [], "customers": [], "suppliers": []}
	like = "%{0}%".format(txt.replace("%", "").replace("_", "\\_"))
	s = sales_ops.get_settings(side)
	out_deals, out_accs = [], []
	if lead:
		# every owner's accounts, so nobody adds a second lead for an account another rep already has
		accs = frappe.get_all(ACC, filters={"account_name": ("like", like), "party_type": side}, fields=["name", "account_name", "lead_status", "account_owner"],
			order_by="modified desc", limit_page_length=50)
		accs.sort(key=lambda r: not _norm(r.account_name).startswith(_norm(txt)))
		out_accs = [{
			"name": r.name, "account": r.account_name, "status": r.lead_status,
			"owner_name": sales_ops.owner_label(s, r.account_owner) if r.account_owner else _("Unassigned"),
			"can_open": bool(frappe.has_permission(ACC, "read", doc=r.name)),
		} for r in accs[:5]]
	else:
		closed = {x.name for x in s.stages if x.is_closed}
		# every owner's deals, so nobody starts a second deal for an account another rep already works
		deals = frappe.get_all(DT, filters={"account": ("like", like), "party_type": side}, fields=["name", "account", "stage", "deal_owner", "modified"],
			order_by="modified desc", limit_page_length=50)
		deals.sort(key=lambda r: (r.stage in closed, not _norm(r.account).startswith(_norm(txt))))
		out_deals = [dict(_deal_hit(r, s), is_closed=r.stage in closed) for r in deals[:5]]
	if vendor:
		# Vendors side: vendor accounts / purchase deals and Suppliers, never customers or CRM leads
		out_sup = []
		if frappe.has_permission("Supplier", "read"):
			for r in frappe.get_list("Supplier", filters={"disabled": 0},
					or_filters={"name": ("like", like), "supplier_name": ("like", like)},
					fields=["name", "supplier_name", "supplier_group"], order_by="modified desc", limit_page_length=5):
				out_sup.append({"name": r.name, "title": r.supplier_name or r.name, "group": r.supplier_group,
					"on_board": sales_ops.find_account(side="Vendor", supplier=r.name)})
		return {"deals": out_deals, "accounts": out_accs, "crm_leads": [], "customers": [], "suppliers": out_sup}
	out_leads = []
	if _crm_installed():
		leads = frappe.get_all(CRM, or_filters={"organization": ("like", like), "lead_name": ("like", like),
			"first_name": ("like", like), "last_name": ("like", like)}, fields=CRM_FIELDS, order_by="modified desc", limit_page_length=5)
		on_board = _crm_on_board([r.name for r in leads], "lead" if lead else "deal")
		co = _crm_co_owners([r.name for r in leads])
		for r in leads:
			out_leads.append({
				"name": r.name, "title": _crm_title(r), "person": _crm_person(r) if (r.organization or "").strip() else "",
				"status": r.status, "owner_name": frappe.utils.get_fullname(r.lead_owner) if r.lead_owner else _("No lead owner"),
				"on_board": on_board.get(r.name), "can_import": _can_import(r.lead_owner, co_owners=co.get(r.name)),
			})
	out_cust = []
	if frappe.has_permission("Customer", "read"):
		for r in frappe.get_list("Customer", filters={"disabled": 0},
				or_filters={"name": ("like", like), "customer_name": ("like", like)},
				fields=["name", "customer_name", "customer_group"], order_by="modified desc", limit_page_length=5):
			out_cust.append({"name": r.name, "title": r.customer_name or r.name, "group": r.customer_group})
	return {"deals": out_deals, "accounts": out_accs, "crm_leads": out_leads, "customers": out_cust, "suppliers": []}


@frappe.whitelist()
def get_crm_leads(lead_owner=None, status=None, from_date=None, to_date=None, txt=None, start=0, board=None):
	"""Import from CRM picker (Deals board: deals; board="lead": lead cards). Non-managers see only the CRM leads they
	own or co-own."""
	board = "lead" if board == "lead" else "deal"
	frappe.has_permission(ACC if board == "lead" else DT, "create", throw=True)
	if not _crm_installed():
		frappe.throw(_("Frappe CRM is not installed on this site."))
	user = frappe.session.user
	manager = sales_ops.is_manager(user)
	filters = []
	if not manager:
		co_owned = frappe.get_all("Sales Pipeline Co Owner", filters={"parenttype": CRM, "user": user}, pluck="parent") \
			if frappe.get_meta(CRM).has_field("co_owners") else []
		mine = frappe.get_all(CRM, filters={"lead_owner": user}, pluck="name")
		filters.append([CRM, "name", "in", list(set(mine + co_owned)) or [""]])
	elif lead_owner:
		filters.append([CRM, "lead_owner", "=", lead_owner] if lead_owner != "__none" else [CRM, "lead_owner", "is", "not set"])
	if status:
		filters.append([CRM, "status", "=", status])
	if from_date:
		filters.append([CRM, "creation", ">=", str(getdate(from_date))])
	if to_date:
		filters.append([CRM, "creation", "<", str(frappe.utils.add_days(getdate(to_date), 1))])
	or_filters = None
	txt = " ".join((txt or "").split())
	if txt:
		like = "%{0}%".format(txt)
		or_filters = [[CRM, f, "like", like] for f in ("name", "organization", "lead_name", "first_name", "last_name", "email")]
	start = cint(start)
	page = 100
	rows = frappe.get_all(CRM, filters=filters, or_filters=or_filters, fields=CRM_FIELDS, order_by="creation desc",
		limit_start=start, limit_page_length=page + 1)
	more = len(rows) > page
	rows = rows[:page]
	on_board = _crm_on_board([r.name for r in rows], board)
	leads = [{
		"name": r.name, "title": _crm_title(r), "person": _crm_person(r), "email": r.email, "phone": r.mobile_no or r.phone,
		"status": r.status, "lead_owner": r.lead_owner, "owner_name": frappe.utils.get_fullname(r.lead_owner) if r.lead_owner else "",
		"created": str(getdate(r.creation)), "on_board": on_board.get(r.name),
	} for r in rows]
	out = {"leads": leads, "more": more, "start": start, "manager": manager}
	if not start:
		out["statuses"] = frappe.get_all("CRM Lead Status", pluck="name", order_by="position asc" if frappe.get_meta("CRM Lead Status").has_field("position") else "name asc")
		if manager:
			owners = frappe.db.sql("select lead_owner, count(*) n from `tabCRM Lead` where ifnull(lead_owner, '') != '' group by lead_owner order by n desc")
			out["owners"] = [{"user": o[0], "name": frappe.utils.get_fullname(o[0]), "count": o[1]} for o in owners]
	return out


def _lead_source(s, source):
	if not source:
		return None
	lists = s.lists.get("lead_source") or []
	key = source.strip().lower()
	hit = next((x for x in lists if x.lower() == key), None)
	if hit:
		return hit
	alias = CRM_SOURCE_ALIASES.get(key)
	return alias if alias in lists else None


def _crm_address(r):
	return ", ".join(p for p in ((r.get(f) or "").strip() for f in ("custom_address", "custom_city", "custom_state")) if p) or None


def _crm_license(r):
	n = flt(r.get("custom_license_number"))  # a Float on CRM Lead
	return ("{0:.0f}".format(n) if n == int(n) else str(n)) if n else None


def _crm_status(s, crm_status):
	for name in CRM_STATUS_MAP.get((crm_status or "").strip().lower(), ()):
		if sales_ops.status_info(s, name):
			return name
	return None


def _crm_owner(r, active):
	"""The CRM Lead Owner (else its Account Owner) when they are an active owner on the board."""
	return next((u for u in (r.lead_owner, r.get("custom_account_owner")) if u and u in active), None)


def _crm_summary(r):
	"""The CRM details the board has no field for, as text lines (plus the CRM notes field)."""
	lines = []
	for label, value in ((_("From CRM"), r.name), (_("CRM status"), r.status), (_("License name"), r.get("custom_license_name")),
			(_("License type"), r.get("custom_license_type")), (_("Website"), r.get("website")),
			(_("Pipeline"), r.get("custom_pipeline")), (_("Payment terms"), r.get("custom_payment_terms") or r.get("custom_credit_terms"))):
		if value:
			lines.append("{0}: {1}".format(label, value))
	if (r.get("custom_notes") or "").strip():
		lines.append(r.custom_notes.strip())
	return "\n".join(lines)


def _account_values_from_crm(r, s, active):
	"""Account fields of a CRM lead (the Leads board card)."""
	owner = _crm_owner(r, active)
	if not owner:
		# a relationship manager is required: the pipeline manager pulling it (they reassign it on the board)
		user = frappe.session.user
		owner = user if user in active else (sales_ops.manager_users(s) or [None])[0]
	cust = r.get("custom_erp_customer")
	if cust and not frappe.db.exists("Customer", cust):
		cust = None
	follow = r.get("custom_next_followup_date")
	values = {
		"account_name": _crm_title(r), "account_owner": owner, "contact_name": _crm_person(r),
		"phone": r.mobile_no or r.phone, "email": r.email, "location_address": _crm_address(r),
		"license_number": _crm_license(r), "lead_source": _lead_source(s, r.source),
		"next_step_due": str(getdate(follow)) if follow else None, "customer": cust,
	}
	return {k: v for k, v in values.items() if v}


def _copy_crm_notes(lead, dt, name):
	"""The CRM lead's notes and comments become notes on the board, with their author and date."""
	rows = []
	if frappe.db.exists("DocType", "FCRM Note"):
		for n in frappe.get_all("FCRM Note", filters={"reference_doctype": CRM, "reference_docname": lead},
				fields=["title", "content", "owner", "creation"], order_by="creation asc"):
			text = _note_text(n.content)
			title = (n.title or "").strip()
			rows.append(((title + "\n" + text).strip() if title and title not in text else text, n.owner, n.creation))
	for c in frappe.get_all("Comment", filters={"reference_doctype": CRM, "reference_name": lead, "comment_type": "Comment"},
			fields=["content", "owner", "creation"], order_by="creation asc"):
		text = _note_text(c.content)
		if text.startswith(CRM_OWN_COMMENTS) or " as a co-owner" in text:
			continue
		rows.append((text, c.owner, c.creation))
	for text, owner, creation in rows:
		if not text.strip():
			continue
		cm = frappe.get_doc({"doctype": "Comment", "comment_type": "Comment", "reference_doctype": dt, "reference_name": name,
			"content": _note_html(_("CRM note") + ": " + text), "comment_email": owner, "comment_by": frappe.utils.get_fullname(owner)})
		cm.insert(ignore_permissions=True)
		frappe.db.set_value("Comment", cm.name, {"owner": owner, "creation": creation, "modified": creation}, update_modified=False)
	return len(rows)


def _copy_crm_files(lead, dt, name):
	"""Files attached to the CRM lead are attached here too (same file, no copy on disk)."""
	for f in frappe.get_all("File", filters={"attached_to_doctype": CRM, "attached_to_name": lead, "is_folder": 0},
			fields=["file_name", "file_url", "is_private"]):
		if frappe.db.exists("File", {"attached_to_doctype": dt, "attached_to_name": name, "file_url": f.file_url}):
			continue
		frappe.db.savepoint("crm_file")
		try:
			frappe.get_doc({"doctype": "File", "file_name": f.file_name, "file_url": f.file_url, "is_private": f.is_private,
				"attached_to_doctype": dt, "attached_to_name": name}).insert(ignore_permissions=True)
		except Exception:
			# a file missing on disk must not stop the pull
			frappe.db.rollback(save_point="crm_file")


def _account_from_crm(r, s, co_users):
	"""Pull from CRM on the Leads board: the CRM lead becomes a lead card (account). When an account with the same
	name (or Customer) is already on the board, the CRM lead joins it and fills only its empty fields.
	Returns (account name, created)."""
	active = {o.user for o in s.owners if o.active}
	values = _account_values_from_crm(r, s, active)
	co = [u for u in dict.fromkeys(co_users or []) if u in active and u != values.get("account_owner")]
	hit = frappe.db.get_value(ACC, {"crm_lead": r.name}, "name") or sales_ops.find_account(values.get("customer"), None, values["account_name"])
	if hit:
		doc = frappe.get_doc(ACC, hit)
		first_link = not doc.crm_lead
		for k, v in values.items():
			if k not in ("account_name", "account_owner") and not doc.get(k):
				doc.set(k, v)
		if first_link:
			doc.crm_lead = r.name
		# the CRM owner and co-owners share the account
		have = set(doc.co_owner_list()) | {doc.account_owner}
		for u in [values.get("account_owner")] + co:
			if u and u in active and u not in have:
				doc.append("co_owners", {"user": u})
				have.add(u)
		doc.flags.ignore_permissions = True
		doc.save()
		if first_link:
			_copy_crm_notes(r.name, ACC, doc.name)
			_copy_crm_files(r.name, ACC, doc.name)
		mark_crm_sent(r.name, account=doc.name)
		return doc.name, False
	values.update({"crm_lead": r.name, "co_owners": co, "relationship_notes": _crm_summary(r)})
	doc = sales_ops.make_account(values, status=_crm_status(s, r.status))
	_copy_crm_notes(r.name, ACC, doc.name)
	_copy_crm_files(r.name, ACC, doc.name)
	mark_crm_sent(r.name, account=doc.name)
	return doc.name, True


def _deal_from_crm(r, s, co_users=None):
	"""Create the deal for one CRM lead (field mapping of Update Request #3). Returns the deal name."""
	active = {o.user for o in s.owners if o.active}
	values = _account_values_from_crm(r, s, active)
	account = values["account_name"]
	doc = frappe.new_doc(DT)
	doc.account = account
	for f in ("contact_name", "phone", "email", "location_address", "license_number", "lead_source", "next_step_due", "customer"):
		if values.get(f):
			doc.set(f, values[f])
	# Lead Owner when they are an active owner in Settings, else Unassigned (a pipeline manager assigns it on the board)
	doc.deal_owner = _crm_owner(r, active) or ""
	doc.stage = s.first_stage
	doc.deal_notes = _crm_summary(r) or _("From CRM {0}").format(r.name)
	doc.crm_lead = r.name
	# CRM co-owners who are active owners on the board carry over
	co = [u for u in dict.fromkeys(co_users or []) if u in active and u != doc.deal_owner]
	for u in co:
		doc.append("co_owners", {"user": u})
	# the account on the Leads board: the one pulled from this CRM lead, else one with the same name, else a new one
	# (its lead status follows the CRM status)
	acc = frappe.db.get_value(ACC, {"crm_lead": r.name}, "name") or sales_ops.find_account(values.get("customer"), None, account)
	if acc:
		if not frappe.db.get_value(ACC, acc, "crm_lead"):
			frappe.db.set_value(ACC, acc, "crm_lead", r.name, update_modified=False)
	else:
		acc_values = dict(values, crm_lead=r.name, relationship_notes=_crm_summary(r),
			co_owners=[u for u in co if u != values.get("account_owner")])
		acc = sales_ops.make_account(acc_values, status=_crm_status(s, r.status)).name
	doc.pipeline_account = acc
	if not doc.deal_owner:
		# Owner is mandatory on the form; an Unassigned import asks for an owner on its first change on the board
		doc.flags.allow_unassigned = True
		doc.flags.ignore_mandatory = True
	doc.insert()
	_copy_crm_notes(r.name, DT, doc.name)
	_copy_crm_files(r.name, DT, doc.name)
	mark_crm_sent(r.name, deal=doc.name)
	return doc.name


def mark_crm_sent(lead, deal=None, account=None):
	"""The Sales Board fields and the comment on the CRM lead; same for Send (CRM) and Pull (board)."""
	if frappe.get_meta(CRM).has_field("sent_to_sales_board"):
		values = {"sent_to_sales_board": 1, "sent_on": frappe.utils.now_datetime(), "sent_by": frappe.session.user}
		if deal:
			values["sales_board_deal"] = deal
		frappe.db.set_value(CRM, lead, values, update_modified=False)
	frappe.get_doc(CRM, lead).add_comment("Comment", _("Sent to Sales Operation Board as {0}").format(deal) if deal
		else _("Sent to the Leads board of the Sales Operation Board as {0}").format(account))


def clear_crm_sent(lead):
	"""A deleted deal frees its CRM lead so it can be sent again."""
	if lead and _crm_installed() and frappe.get_meta(CRM).has_field("sent_to_sales_board") and frappe.db.exists(CRM, lead):
		frappe.db.set_value(CRM, lead, {"sent_to_sales_board": 0, "sales_board_deal": None, "sent_on": None,
			"sent_by": None}, update_modified=False)


@frappe.whitelist()
def import_crm_leads(names, board=None):
	"""Pull from CRM (board) and Send to Sales Board (CRM): one deal per CRM lead (board="lead": one lead card per CRM
	lead). One-way copy at the time of sending; a lead already on that board is skipped. A lead that fails is listed
	as not pulled; the others still come over."""
	if isinstance(names, str):
		names = json.loads(names) if names.strip().startswith("[") else [names]
	board = "lead" if board == "lead" else "deal"
	frappe.has_permission(ACC if board == "lead" else DT, "create", throw=True)
	if not _crm_installed():
		frappe.throw(_("Frappe CRM is not installed on this site."))
	names = [n for n in dict.fromkeys(names or []) if n]
	if not names:
		frappe.throw(_("Please tick at least one CRM lead."))
	if len(names) > 200:
		frappe.throw(_("Please send at most 200 CRM leads at a time."))
	s = sales_ops.get_settings()
	leads = {r.name: r for r in frappe.get_all(CRM, filters={"name": ("in", names)}, fields=_crm_fields())}
	on_board = _crm_on_board(names, board)
	co = _crm_co_owners(names)
	created, skipped = [], []
	for n in names:
		r = leads.get(n)
		if not r:
			skipped.append({"lead": n, "reason": _("not found")})
			continue
		if on_board.get(n):
			skipped.append({"lead": n, "deal": on_board[n], "reason": _("already on the board")})
			continue
		if not _can_import(r.lead_owner, co_owners=co.get(n)):
			skipped.append({"lead": n, "reason": _("owned by {0} in CRM").format(frappe.utils.get_fullname(r.lead_owner) if r.lead_owner else _("nobody"))})
			continue
		log = len(frappe.local.message_log or [])
		frappe.db.savepoint("crm_pull")
		try:
			if board == "lead":
				acc, new = _account_from_crm(r, s, co.get(n))
				created.append({"lead": n, "account": acc, "title": _crm_title(r), "linked": not new})
			else:
				created.append({"lead": n, "deal": _deal_from_crm(r, s, co.get(n)), "account": _crm_title(r)})
		except Exception as e:
			frappe.db.rollback(save_point="crm_pull")
			del frappe.local.message_log[log:]
			skipped.append({"lead": n, "reason": frappe.utils.strip_html(str(e)) or e.__class__.__name__})
	return {"created": created, "skipped": skipped}


# ---------- merge leads (accounts on the Leads board) ----------

ACC_MERGE_FIELDS = ["account_name", "lead_status", "account_owner", "next_step_due", "lead_source", "customer", "lead",
	"crm_lead", "contact_name", "phone", "email", "location_address", "license_number"]
# vendor cards merge these instead of customer / lead / crm_lead
ACC_MERGE_VENDOR = ["account_name", "lead_status", "account_owner", "next_step_due", "lead_source", "supplier", "vendor_type",
	"contact_name", "phone", "email", "location_address", "license_number"]


def _acc_merge_fields(docs):
	return ACC_MERGE_VENDOR if docs and docs[0].party_type == "Vendor" else ACC_MERGE_FIELDS


def _merge_load(names):
	if isinstance(names, str):
		names = json.loads(names) if names.strip().startswith("[") else [names]
	names = [n for n in dict.fromkeys(names or []) if n]
	if len(names) < 2:
		frappe.throw(_("Select at least two leads to merge."))
	if len(names) > 20:
		frappe.throw(_("Merge at most 20 leads at a time."))
	frappe.has_permission(ACC, "create", throw=True)
	manager = sales_ops.is_manager()
	docs = [frappe.get_doc(ACC, n) for n in names]
	for d in docs:
		d.check_permission("read")
	if len({sales_ops.side_of(d.party_type) for d in docs}) > 1:
		frappe.throw(_("A customer and a vendor cannot be merged."))
	# pipeline managers merge any leads; others only leads they are the relationship manager of (they may delete them)
	if not manager:
		not_mine = [d.account_name for d in docs if not frappe.has_permission(ACC, "delete", doc=d)]
		if not_mine:
			frappe.throw(_("You can merge only leads you are the relationship manager of. Not yours: {0}").format(", ".join(not_mine)),
				frappe.PermissionError)
	# newest first: its values are the defaults
	return sorted(docs, key=lambda d: d.modified, reverse=True)


def _merge_defaults(docs, s):
	out = {f: next((d.name for d in docs if d.get(f)), docs[0].name) for f in _acc_merge_fields(docs)}
	# the most advanced lead status
	out["lead_status"] = max(docs, key=lambda d: flt((sales_ops.status_info(s, d.lead_status) or {}).get("probability"))).name
	return out


def _merge_shown(s, f, v):
	if not v:
		return ""
	if f == "account_owner":
		return sales_ops.owner_label(s, v)
	if f in ("customer", "lead", "supplier"):
		return _party_title({"customer": "Customer", "lead": "Lead", "supplier": "Supplier"}[f], v)
	if f == "next_step_due":
		return frappe.utils.formatdate(v)
	return frappe.as_unicode(v)


def _merge_people(docs):
	out = []
	for d in docs:
		for u in [d.account_owner] + d.co_owner_list():
			if u and u not in out:
				out.append(u)
	return out


@frappe.whitelist()
def merge_accounts_preview(names):
	"""What the Merge dialog shows: each field's values (to pick one) and what moves to the new lead."""
	docs = _merge_load(names)
	s = sales_ops.get_settings(docs[0].party_type)
	defaults = _merge_defaults(docs, s)
	meta = frappe.get_meta(ACC)
	order = [d.name for d in docs]
	fields = []
	for f in _acc_merge_fields(docs):
		raw = [d.get(f) for d in docs]
		fields.append({
			"fieldname": f, "label": _(meta.get_label(f)), "values": [_merge_shown(s, f, v) for v in raw],
			"default": order.index(defaults[f]), "differ": len({frappe.as_unicode(v) for v in raw if v}) > 1,
		})
	deals = frappe.get_all(DT, filters={"pipeline_account": ("in", order)}, fields=["pipeline_account"])
	notes = frappe.get_all("Comment", filters={"reference_doctype": ACC, "reference_name": ("in", order), "comment_type": "Comment"},
		fields=["reference_name", "owner", "published"])
	notes = [r for r in notes if note_visible(r.owner, published=r.published)]
	count = lambda rows, key, n: sum(1 for r in rows if r.get(key) == n)  # noqa: E731
	return {
		"accounts": [{
			"name": d.name, "title": d.account_name, "status": d.lead_status, "owner_name": sales_ops.owner_label(s, d.account_owner),
			"deals": count(deals, "pipeline_account", d.name), "notes": count(notes, "reference_name", d.name),
			"volume": len(d.get("volume") or []), "modified": str(d.modified),
		} for d in docs],
		"fields": fields,
		"people": [{"user": u, "name": sales_ops.owner_label(s, u)} for u in _merge_people(docs)],
		"relationship_notes": sum(1 for d in docs if (d.relationship_notes or "").strip()),
	}


@frappe.whitelist(methods=["POST"])
def merge_accounts(names, choices=None):
	"""Merge leads of the Leads board into one NEW lead; the selected leads are deleted (Deleted Documents keeps a
	copy). Deals, notes, emails, files, activity, volume rows, relationship notes, owners and co-owners all move to
	the new lead. choices = {fieldname: source account}. One request is one transaction: any error undoes all of it."""
	from frappe.model.rename_doc import (get_link_fields, rename_dynamic_links, rename_versions, update_attachments,
		update_link_field_values)

	docs = _merge_load(names)
	s = sales_ops.get_settings(docs[0].party_type)
	choices = frappe.parse_json(choices) if isinstance(choices, str) else (choices or {})
	by_name = {d.name: d for d in docs}
	defaults = _merge_defaults(docs, s)
	active = {o.user for o in s.owners if o.active}
	merge_fields = _acc_merge_fields(docs)
	src = {f: by_name.get(choices.get(f)) or by_name[defaults[f]] for f in merge_fields}

	new = frappe.new_doc(ACC)
	new.party_type = s.side
	for f in merge_fields:
		new.set(f, src[f].get(f))
	# every compliance doc (vendor cards) moves to the new card
	for d in docs:
		for r in d.get("compliance_docs") or []:
			new.append("compliance_docs", {f: r.get(f) for f in ("document_type", "file", "expiry_date", "notes")})
	if not new.account_owner:
		new.account_owner = next((d.account_owner for d in docs if d.account_owner), frappe.session.user)
	notes = []
	for d in docs:
		t = (d.relationship_notes or "").strip()
		if t and t not in notes:
			notes.append(t)
	new.relationship_notes = "\n\n".join(notes) or None
	# every volume row; a row recorded the same way on two leads counts once
	seen = set()
	for d in docs:
		for r in d.get("volume") or []:
			key = tuple(frappe.as_unicode(r.get(f) or "") for f in VOL_FIELDS)
			if key not in seen:
				seen.add(key)
				new.append("volume", {f: r.get(f) for f in VOL_FIELDS + ("price_unit",)})
	# everyone who owned or co-owned one of them shares the new lead
	for u in _merge_people(docs):
		if u != new.account_owner and u in active:
			new.append("co_owners", {"user": u})
	new.flags.in_merge = True
	new.insert(ignore_permissions=True)
	# days in status keep counting from the lead the status came from
	if src["lead_status"].status_changed_on:
		frappe.db.set_value(ACC, new.name, "status_changed_on", src["lead_status"].status_changed_on, update_modified=False)

	link_fields = get_link_fields(ACC)
	for d in docs:
		n = d.name
		# deals that carried the old lead's name take the new name
		frappe.db.sql("update `tab{0}` set account = %s where pipeline_account = %s and account = %s".format(DT),
			(new.account_name, n, d.account_name))
		# deals (Lead / Account), notes, emails, ToDos, files, versions and alerts follow the lead
		update_link_field_values(link_fields, n, new.name, ACC)
		rename_dynamic_links(ACC, n, new.name)
		update_attachments(ACC, n, new.name)
		rename_versions(ACC, n, new.name)
		frappe.db.sql("update `tabNotification Log` set document_name = %s where document_type = %s and document_name = %s",
			(new.name, ACC, n))
		frappe.db.sql("update `tabCommunication Link` set link_name = %s where link_doctype = %s and link_name = %s",
			(new.name, ACC, n))
	if new.customer:
		# a Customer on the new lead reaches its deals that have none yet
		frappe.db.sql("update `tab{0}` set customer = %s where pipeline_account = %s and ifnull(customer, '') = ''".format(DT),
			(new.customer, new.name))
	frappe.get_doc(ACC, new.name).add_comment("Comment", _note_html(_("Merged from {0} by {1}").format(
		", ".join("{0} ({1})".format(d.account_name, d.name) for d in docs), frappe.utils.get_fullname(frappe.session.user))))

	for d in docs:
		frappe.delete_doc(ACC, d.name, ignore_permissions=True, force=True, flags=frappe._dict(in_merge=True))
	if frappe.flags.merge_fail_test:  # acceptance test: force an error after everything ran
		frappe.throw("Forced merge failure (test)")

	# a CRM lead can be linked to one lead card only: the others are listed so they can be merged in CRM too
	loose = [c for c in dict.fromkeys(d.crm_lead for d in docs if d.crm_lead and d.crm_lead != new.crm_lead)
		if not frappe.db.exists(DT, {"crm_lead": c})]
	warning = _("These CRM leads are no longer linked to a lead on the board: {0}. Merge them in CRM too.").format(", ".join(loose)) \
		if loose else None
	sales_ops.publish_board_update(new.name)
	return {"name": new.name, "warning": warning}


# ---------- merge deals (Deals board) ----------

DEAL_MERGE_FIELDS = ["account", "pipeline_account", "stage", "deal_owner", "priority", "customer", "lead", "crm_lead",
	"contact_name", "phone", "email", "location_address", "license_number", "next_step_due", "sample_date", "expected_close",
	"delivery_pickup", "timeline", "status_detail", "samples", "copack", "hardware", "form", "size_per_strain",
	"strain_profiles", "payment_terms", "lead_source", "value_override", "lost_reason"]
# text a merged deal keeps from every deal, one after the other
DEAL_JOIN_FIELDS = ["buyer_notes", "deal_notes", "next_steps", "fulfillment_notes", "ops_notes"]


def _merge_load_deals(names):
	if isinstance(names, str):
		names = json.loads(names) if names.strip().startswith("[") else [names]
	names = [n for n in dict.fromkeys(names or []) if n]
	if len(names) < 2:
		frappe.throw(_("Select at least two deals to merge."))
	if len(names) > 20:
		frappe.throw(_("Merge at most 20 deals at a time."))
	frappe.has_permission(DT, "create", throw=True)
	docs = [frappe.get_doc(DT, n) for n in names]
	for d in docs:
		d.check_permission("read")
	if len({sales_ops.side_of(d.party_type) for d in docs}) > 1:
		frappe.throw(_("A sales deal and a purchase deal cannot be merged."))
	# pipeline managers merge any deals; others only deals they own (they may delete them)
	if not sales_ops.is_manager():
		not_mine = ["{0} ({1})".format(d.account, d.name) for d in docs if not frappe.has_permission(DT, "delete", doc=d)]
		if not_mine:
			frappe.throw(_("You can merge only deals you own. Not yours: {0}").format(", ".join(not_mine)), frappe.PermissionError)
	return sorted(docs, key=lambda d: d.modified, reverse=True)


def _merge_deal_defaults(docs, s):
	out = {f: next((d.name for d in docs if d.get(f)), docs[0].name) for f in DEAL_MERGE_FIELDS}
	# the furthest stage
	out["stage"] = max(docs, key=lambda d: flt((sales_ops.stage_info(s, d.stage) or {}).get("probability"))).name
	return out


def _merge_deal_shown(s, f, v):
	if v in (None, "", 0, 0.0):
		return ""
	if f == "deal_owner":
		return sales_ops.owner_label(s, v)
	if f == "pipeline_account":
		return frappe.db.get_value(ACC, v, "account_name") or v
	if f in ("customer", "lead", "supplier"):
		return _party_title({"customer": "Customer", "lead": "Lead", "supplier": "Supplier"}[f], v)
	if f in DATE_FIELDS:
		return frappe.utils.formatdate(v)
	if f == "value_override":
		return frappe.utils.fmt_money(v, currency="USD")
	return frappe.as_unicode(v)


def _deal_people(docs):
	out = []
	for d in docs:
		for u in [d.deal_owner] + d.co_owner_list():
			if u and u not in out:
				out.append(u)
	return out


@frappe.whitelist()
def merge_deals_preview(names):
	"""What the Merge dialog shows on the Deals board: each field's values (to pick one) and what moves."""
	docs = _merge_load_deals(names)
	s = sales_ops.get_settings(docs[0].party_type)
	defaults = _merge_deal_defaults(docs, s)
	meta = frappe.get_meta(DT)
	order = [d.name for d in docs]
	fields = []
	for f in DEAL_MERGE_FIELDS:
		raw = [d.get(f) for d in docs]
		shown = [_merge_deal_shown(s, f, v) for v in raw]
		fields.append({"fieldname": f, "label": _(meta.get_label(f)), "values": shown, "default": order.index(defaults[f]),
			"differ": len({v for v in shown if v}) > 1})
	notes = frappe.get_all("Comment", filters={"reference_doctype": DT, "reference_name": ("in", order), "comment_type": "Comment"},
		fields=["reference_name", "owner", "published"])
	notes = [r for r in notes if note_visible(r.owner, published=r.published)]
	return {
		"accounts": [{
			"name": d.name, "title": d.account, "status": d.stage, "owner_name": sales_ops.owner_label(s, d.deal_owner) if d.deal_owner else _("Unassigned"),
			"value": flt(d.deal_value), "products": products_text(d.get("deal_products") or []),
			"notes": sum(1 for r in notes if r.reference_name == d.name), "deals": 0, "modified": str(d.modified),
		} for d in docs],
		"fields": fields,
		"people": [{"user": u, "name": sales_ops.owner_label(s, u)} for u in _deal_people(docs)],
	}


@frappe.whitelist(methods=["POST"])
def merge_deals(names, choices=None):
	"""Merge deals into one NEW deal; the selected deals are deleted (Deleted Documents keeps a copy). Products, notes,
	emails, files, activity, stage history, owners and co-owners all move to the new deal. choices = {fieldname: deal}.
	One request is one transaction: any error undoes all of it."""
	from frappe.model.rename_doc import (get_link_fields, rename_dynamic_links, rename_versions, update_attachments,
		update_link_field_values)

	docs = _merge_load_deals(names)
	s = sales_ops.get_settings(docs[0].party_type)
	choices = frappe.parse_json(choices) if isinstance(choices, str) else (choices or {})
	by_name = {d.name: d for d in docs}
	defaults = _merge_deal_defaults(docs, s)
	active = {o.user for o in s.owners if o.active}
	src = {f: by_name.get(choices.get(f)) or by_name[defaults[f]] for f in DEAL_MERGE_FIELDS}
	old = [d.name for d in docs]
	crm_all = [c for c in dict.fromkeys(d.crm_lead for d in docs if d.crm_lead)]

	new = frappe.new_doc(DT)
	new.party_type = s.side
	for f in DEAL_MERGE_FIELDS:
		new.set(f, src[f].get(f))
	for f in ("supplier", "request_for_quotation", "purchase_order"):
		new.set(f, next((d.get(f) for d in docs if d.get(f)), None))
	if not new.deal_owner:
		new.deal_owner = next((d.deal_owner for d in docs if d.deal_owner), None)
	for f in DEAL_JOIN_FIELDS:
		parts = []
		for d in docs:
			t = (d.get(f) or "").strip()
			if t and t not in parts:
				parts.append(t)
		new.set(f, "\n\n".join(parts) or None)
	# every product row; a row entered the same way on two deals counts once
	rows, seen = [], set()
	for d in docs:
		for r in d.get("deal_products") or []:
			key = tuple(frappe.as_unicode(r.get(f) or "") for f in REQ_FIELDS)
			if key not in seen:
				seen.add(key)
				rows.append({f: r.get(f) for f in REQ_FIELDS})
	if rows:
		_set_products(new, rows)
	# everyone who owned or co-owned one of them shares the new deal
	for u in _deal_people(docs):
		if u != new.deal_owner and u in active:
			new.append("co_owners", {"user": u})
	# a CRM lead may be on the board once: the old deals let go of theirs before the new deal takes one
	for n in old:
		frappe.db.set_value(DT, n, "crm_lead", None, update_modified=False)
	new.flags.in_merge = True
	if not new.deal_owner:
		# only Unassigned deals (CRM imports): the merged one stays Unassigned for a pipeline manager to assign
		new.flags.allow_unassigned = True
		new.flags.ignore_mandatory = True
	new.insert(ignore_permissions=True)
	if src["stage"].stage_changed_on:
		frappe.db.set_value(DT, new.name, "stage_changed_on", src["stage"].stage_changed_on, update_modified=False)

	link_fields = get_link_fields(DT)
	for n in old:
		# stage history of the old deals stays readable on the new one
		frappe.db.sql("update `tabSales Pipeline Stage Log` set parent = %s where parent = %s and parenttype = %s", (new.name, n, DT))
		# notes, emails, ToDos, files, versions, alerts and any other link follow the deal
		update_link_field_values(link_fields, n, new.name, DT)
		rename_dynamic_links(DT, n, new.name)
		update_attachments(DT, n, new.name)
		rename_versions(DT, n, new.name)
		frappe.db.sql("update `tabNotification Log` set document_name = %s where document_type = %s and document_name = %s",
			(new.name, DT, n))
		frappe.db.sql("update `tabCommunication Link` set link_name = %s where link_doctype = %s and link_name = %s",
			(new.name, DT, n))
	for i, name in enumerate(frappe.get_all("Sales Pipeline Stage Log", filters={"parent": new.name, "parenttype": DT},
			order_by="changed_on asc, creation asc", pluck="name"), start=1):
		frappe.db.set_value("Sales Pipeline Stage Log", name, "idx", i, update_modified=False)
	frappe.get_doc(DT, new.name).add_comment("Comment", _note_html(_("Merged from {0} by {1}").format(
		", ".join("{0} ({1})".format(d.account, d.name) for d in docs), frappe.utils.get_fullname(frappe.session.user))))

	for n in old:
		frappe.delete_doc(DT, n, ignore_permissions=True, force=True, flags=frappe._dict(in_merge=True))
	if frappe.flags.merge_fail_test:  # acceptance test: force an error after everything ran
		frappe.throw("Forced merge failure (test)")

	# CRM: the kept CRM lead opens the new deal; the others are no longer on the Deals board
	loose = [c for c in crm_all if c != new.crm_lead]
	if _crm_installed() and frappe.get_meta(CRM).has_field("sales_board_deal"):
		if new.crm_lead:
			frappe.db.set_value(CRM, new.crm_lead, "sales_board_deal", new.name, update_modified=False)
		for c in loose:
			if frappe.db.exists(ACC, {"crm_lead": c}):
				frappe.db.set_value(CRM, c, "sales_board_deal", None, update_modified=False)
			else:
				clear_crm_sent(c)
	warning = _("These CRM leads are no longer linked to a deal: {0}. Merge them in CRM too, or pull them again.").format(
		", ".join(loose)) if loose else None
	sales_ops.publish_board_update(new.name)
	return {"name": new.name, "warning": warning}


# ---------- delete (both boards) ----------


def _can_delete(dt, doc):
	return sales_ops.is_manager() or bool(frappe.has_permission(dt, "delete", doc=doc))


@frappe.whitelist(methods=["POST"])
def delete_record(name, doctype=None, with_deals=0):
	"""Delete a deal, or a lead (account) of the Leads board. A lead that still has deals is deleted only together
	with them (with_deals=1). Deleted Documents keeps a copy of everything, so a System Manager can restore it."""
	dt = _dt(doctype)
	doc = frappe.get_doc(dt, name)
	doc.check_permission("read")
	if not _can_delete(dt, doc):
		frappe.throw(_("Only the deal owner or a pipeline manager can delete this deal.") if dt == DT
			else _("Only the relationship manager or a pipeline manager can delete this lead."), frappe.PermissionError)
	deleted = []
	if dt == ACC:
		# every deal on the lead, also those this user cannot see
		deals = frappe.get_all(DT, filters={"pipeline_account": name}, fields=["name", "account"], order_by="creation asc")
		if deals and not cint(with_deals):
			frappe.throw(_("{0} has {1} deal(s): {2}. Delete them too, or move them to another lead first.").format(
				doc.account_name, len(deals), ", ".join(d.name for d in deals)))
		not_mine = [d.name for d in deals if not _can_delete(DT, frappe.get_doc(DT, d.name))]
		if not_mine:
			frappe.throw(_("You cannot delete these deals of {0}: {1}. Only their owner or a pipeline manager can.").format(
				doc.account_name, ", ".join(not_mine)), frappe.PermissionError)
		for d in deals:
			frappe.delete_doc(DT, d.name, ignore_permissions=True)
			deleted.append(d.name)
	frappe.delete_doc(dt, name, ignore_permissions=True)
	deleted.append(name)
	return {"deleted": deleted}
