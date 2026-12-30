# Copyright (c) 2026, alltechvirtual.com and contributors
"""Set up Quick Purchase Order: the Quick PO Approver role, custom fields, the Quick PO Items
item group, Quick PO Settings, property setters and the supplier flags. Safe to run more than once.

Run: frappe.get_attr("cannabis_management.quick_po_install.install")()
"""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.custom.doctype.property_setter.property_setter import make_property_setter

COMPANY = "Master Touch Manufacturing"
OFTEN_USED = ["Amazon", "ULINE", "Home Depot", "COSTCO", "GRAINGER", "O2 Vapes", "Sticker Plug LA"]
ORDER_NO_REQUIRED = ["Amazon", "ULINE", "GRAINGER"]
HIDDEN = ["Master Touch Manufacturing (MTM)", "Motley Terpz", "TSBC Ranch", "MTPZ"]
WAREHOUSES = ["Main Storage - MTM", "Cage Storage - MTM", "Freezer - MTM", "Freezer 2 - MTM",
	"Freezer 3 - MTM", "Freezer 4 - MTM"]
NEW_ITEM_GROUP = "Quick PO Items"
# Other companies that can buy on the page, with their own warehouses and accounts
MORE_COMPANIES = [
	{"company": "TSBC Ranch", "default_warehouse": "Hemet TSBC - TSBC", "cost_center": "Main - TSBC",
		"shipping_account": "Freight and Forwarding Charges - TSBC",
		"default_expense_account": "Consumables (Packaging & Supplies) - TSBC",
		"warehouses": ["Hemet TSBC - TSBC", "Stores - TSBC Farm"]},
]
EXPENSE_ACCOUNT = "Consumable - Expense - MTM"
FF_GROUP = "Fresh Frozen Main"
APPROVER_ROLE = "Quick PO Approver"
OLD_SHARED_ITEMS = ["STO-ITEM-2026-02722", "STO-ITEM-2026-02723", "STO-ITEM-2026-02724",
	"STO-ITEM-2026-02725"]

CUSTOM_FIELDS = {
	"Purchase Order": [
		{"fieldname": "custom_quick_po", "fieldtype": "Check", "label": "Quick PO",
			"insert_after": "order_confirmation_date", "read_only": 1, "no_copy": 1},
		{"fieldname": "custom_quick_po_user", "fieldtype": "Link", "options": "User",
			"label": "Quick PO Requester", "insert_after": "custom_quick_po", "read_only": 1,
			"depends_on": "custom_quick_po", "no_copy": 1},
		{"fieldname": "custom_quick_po_requested_for", "fieldtype": "Table MultiSelect",
			"options": "Quick PO Requested For", "label": "Requested For",
			"insert_after": "custom_quick_po_user", "read_only": 1, "no_copy": 1,
			"depends_on": "custom_quick_po"},
		{"fieldname": "custom_approval_status", "fieldtype": "Select",
			"options": "\nPending\nApproved\nRejected", "label": "Approval Status",
			"insert_after": "custom_quick_po_requested_for", "read_only": 1, "no_copy": 1,
			"depends_on": "custom_quick_po", "in_list_view": 1, "in_standard_filter": 1},
		{"fieldname": "custom_approval_by", "fieldtype": "Link", "options": "User",
			"label": "Approval By", "insert_after": "custom_approval_status", "read_only": 1,
			"no_copy": 1, "depends_on": "custom_approval_by"},
		{"fieldname": "custom_approval_on", "fieldtype": "Datetime", "label": "Approval On",
			"insert_after": "custom_approval_by", "read_only": 1, "no_copy": 1,
			"depends_on": "custom_approval_on"},
		{"fieldname": "custom_rejection_reason", "fieldtype": "Small Text", "label": "Rejection Reason",
			"insert_after": "custom_approval_on", "read_only": 1, "no_copy": 1,
			"depends_on": "custom_rejection_reason"},
		{"fieldname": "custom_mode_of_payment", "fieldtype": "Link", "options": "Mode of Payment",
			# Sales Order has a field of the same name (COD / Terms); without no_copy it lands here
			"no_copy": 1,
			"label": "Paid By (Quick PO)", "insert_after": "custom_rejection_reason", "read_only": 1,
			"depends_on": "custom_quick_po", "description": "Record only. Posts nothing."},
		{"fieldname": "custom_quick_po_note", "fieldtype": "Small Text", "label": "Quick PO Note",
			"insert_after": "custom_mode_of_payment", "read_only": 1, "depends_on": "custom_quick_po"},
		{"fieldname": "custom_quick_po_request_id", "fieldtype": "Data", "label": "Quick PO Request ID",
			"insert_after": "custom_quick_po_note", "read_only": 1, "hidden": 1, "unique": 1,
			"no_copy": 1},
	],
	"Purchase Receipt": [
		{"fieldname": "custom_quick_po", "fieldtype": "Check", "label": "Quick PO",
			"insert_after": "return_against", "read_only": 1, "no_copy": 1},
		{"fieldname": "custom_quick_po_user", "fieldtype": "Link", "options": "User",
			"label": "Quick PO Receiver", "insert_after": "custom_quick_po", "read_only": 1,
			"depends_on": "custom_quick_po", "no_copy": 1},
		{"fieldname": "custom_quick_po_request_id", "fieldtype": "Data", "label": "Quick PO Request ID",
			"insert_after": "custom_quick_po_user", "read_only": 1, "hidden": 1, "unique": 1,
			"no_copy": 1},
		{"fieldname": "custom_approval_status", "fieldtype": "Select",
			"options": "\nPending\nApproved\nRejected", "label": "Approval Status",
			"insert_after": "custom_quick_po_request_id", "read_only": 1, "no_copy": 1,
			"depends_on": "custom_quick_po", "in_list_view": 1, "in_standard_filter": 1},
		{"fieldname": "custom_approval_by", "fieldtype": "Link", "options": "User",
			"label": "Approval By", "insert_after": "custom_approval_status", "read_only": 1,
			"no_copy": 1, "depends_on": "custom_approval_by"},
		{"fieldname": "custom_approval_on", "fieldtype": "Datetime", "label": "Approval On",
			"insert_after": "custom_approval_by", "read_only": 1, "no_copy": 1,
			"depends_on": "custom_approval_on"},
		{"fieldname": "custom_rejection_reason", "fieldtype": "Small Text", "label": "Rejection Reason",
			"insert_after": "custom_approval_on", "read_only": 1, "no_copy": 1,
			"depends_on": "custom_rejection_reason"},
	],
	"Purchase Order Item": [
		{"fieldname": "custom_quick_po_type", "fieldtype": "Data", "label": "Type",
			"insert_after": "item_name", "hidden": 0, "read_only": 1},
	],
	"Item": [
		{"fieldname": "custom_created_from_quick_po", "fieldtype": "Check",
			"label": "Created From Quick PO", "insert_after": "disabled", "read_only": 1,
			"no_copy": 1, "in_standard_filter": 1},
	],
	"Supplier": [
		{"fieldname": "custom_quick_po_often_used", "fieldtype": "Check",
			"label": "Often Used In Quick PO", "insert_after": "disabled"},
		{"fieldname": "custom_quick_po_order_no_required", "fieldtype": "Check",
			"label": "Quick PO Needs Order Number", "insert_after": "custom_quick_po_often_used"},
		{"fieldname": "custom_hide_from_quick_po", "fieldtype": "Check",
			"label": "Hide From Quick PO", "insert_after": "custom_quick_po_order_no_required"},
	],
}


def install():
	ensure_role()
	create_custom_fields(CUSTOM_FIELDS, update=True)
	for field in ("order_confirmation_no", "order_confirmation_date"):
		make_property_setter("Purchase Order", field, "allow_on_submit", 1, "Check",
			validate_fields_for_doctype=False)
	ensure_item_group()
	ensure_settings()
	ensure_companies()
	backfill_approval()
	disable_old_items()
	flag_suppliers()
	remove_notify_user_doctype()
	frappe.db.commit()
	print("Quick PO installed.")


def ensure_item_group():
	if frappe.db.exists("Item Group", NEW_ITEM_GROUP):
		return
	abbr = frappe.get_cached_value("Company", COMPANY, "abbr")
	auto_income = f"{NEW_ITEM_GROUP} - Income - {abbr}"
	existed = frappe.db.exists("Account", auto_income)
	doc = frappe.get_doc({
		"doctype": "Item Group",
		"item_group_name": NEW_ITEM_GROUP,
		"parent_item_group": "All Item Groups",
		"is_group": 0,
		"item_group_defaults": [{"company": COMPANY, "expense_account": EXPENSE_ACCOUNT,
			"default_warehouse": "Main Storage - MTM", "buying_cost_center": "Main - MTM"}],
	})
	doc.insert(ignore_permissions=True)
	# The Item Group hook adds an income account; purchase-only items do not need one.
	if not existed and frappe.db.exists("Account", auto_income):
		frappe.db.sql(
			"""update `tabItem Default` set income_account = null
			where parenttype = 'Item Group' and parent = %s and income_account = %s""",
			(NEW_ITEM_GROUP, auto_income),
		)
		frappe.delete_doc("Account", auto_income, ignore_permissions=True, force=True)


def ensure_settings():
	s = frappe.get_single("Quick PO Settings")
	if not s.company:
		s.company = COMPANY
		s.default_warehouse = "Main Storage - MTM"
		s.cost_center = "Main - MTM"
		s.shipping_account = "Freight and Forwarding Charges - MTM"
		s.sales_tax_account = None
		s.allow_new_supplier = 1
		s.set("warehouses", [{"warehouse": w} for w in WAREHOUSES if frappe.db.exists("Warehouse", w)])
	if not s.new_item_group:
		s.new_item_group = NEW_ITEM_GROUP
	if not s.new_item_uom:
		s.new_item_uom = "Nos"
	if not s.default_expense_account and frappe.db.exists("Account", EXPENSE_ACCOUNT):
		s.default_expense_account = EXPENSE_ACCOUNT
	if not s.project_item_group and frappe.db.exists("Item Group", FF_GROUP):
		s.project_item_group = FF_GROUP
	if not frappe.db.exists("Singles", {"doctype": "Quick PO Settings", "field": "send_email"}):
		s.send_email = 1
	s.flags.ignore_permissions = True
	s.save()


def ensure_companies():
	"""Add each company of MORE_COMPANIES once. A row that exists is left as finance set it."""
	s = frappe.get_single("Quick PO Settings")
	have = {r.company for r in s.companies} | {s.company}
	for c in MORE_COMPANIES:
		if c["company"] in have or not frappe.db.exists("Company", c["company"]):
			continue
		s.append("companies", {k: v for k, v in c.items() if k != "warehouses"})
		listed = {r.warehouse for r in s.warehouses}
		for w in c["warehouses"]:
			if w not in listed:
				s.append("warehouses", {"warehouse": w})
		s.flags.ignore_permissions = True
		s.save()
		# New items made on the page book to this account, as they do for the main company.
		group = frappe.get_doc("Item Group", s.new_item_group)
		if not any(d.company == c["company"] for d in group.item_group_defaults):
			group.append("item_group_defaults", {"company": c["company"],
				"expense_account": c["default_expense_account"],
				"default_warehouse": c["default_warehouse"], "buying_cost_center": c["cost_center"]})
			group.flags.ignore_permissions = True
			group.save()


def ensure_role():
	"""Approvers of orders and receipts. Administrator passes every role check anyway."""
	if not frappe.db.exists("Role", APPROVER_ROLE):
		frappe.get_doc({"doctype": "Role", "role_name": APPROVER_ROLE, "desk_access": 1}).insert(
			ignore_permissions=True
		)


def remove_notify_user_doctype():
	"""Approvers are the users with the role: the old notify list is gone."""
	frappe.db.delete("Singles", {"doctype": "Quick PO Settings", "field": "notify_users"})
	if frappe.db.exists("DocType", "Quick PO Notify User"):
		frappe.delete_doc("DocType", "Quick PO Notify User", ignore_permissions=True, force=True)


def backfill_approval():
	"""Orders made before approval existed were submitted at once: they count as approved."""
	frappe.db.sql(
		"""update `tabPurchase Order` set custom_approval_status = 'Approved'
		where custom_quick_po = 1 and docstatus in (1, 2) and ifnull(custom_approval_status, '') = ''"""
	)


def disable_old_items():
	"""The shared items of the first build: disable each one no order uses."""
	for code in OLD_SHARED_ITEMS:
		if not frappe.db.exists("Item", code):
			continue
		used = frappe.db.exists("Purchase Order Item", {"item_code": code})
		if not used:
			frappe.db.set_value("Item", code, "disabled", 1)


def flag_suppliers():
	for name in OFTEN_USED:
		if frappe.db.exists("Supplier", name):
			frappe.db.set_value("Supplier", name, "custom_quick_po_often_used", 1, update_modified=False)
	for name in ORDER_NO_REQUIRED:
		if frappe.db.exists("Supplier", name):
			frappe.db.set_value("Supplier", name, "custom_quick_po_order_no_required", 1,
				update_modified=False)
	for name in HIDDEN:
		if frappe.db.exists("Supplier", name):
			frappe.db.set_value("Supplier", name, "custom_hide_from_quick_po", 1, update_modified=False)


def remove_item_type_doctype():
	"""Run after the code no longer uses Quick PO Item Type."""
	if frappe.db.exists("DocType", "Quick PO Item Type"):
		frappe.db.delete("Singles", {"doctype": "Quick PO Settings", "field": ["in", ["max_order_amount"]]})
		frappe.delete_doc("DocType", "Quick PO Item Type", ignore_permissions=True, force=True)


def add_dashboard_tile(user="leo@motleyterpz.com"):
	"""Pin the page on the user's My Dashboard."""
	name = frappe.db.get_value("My Dashboard Setup", {"user": user}, "name")
	if not name:
		doc = frappe.get_doc({"doctype": "My Dashboard Setup", "user": user})
	else:
		doc = frappe.get_doc("My Dashboard Setup", name)
	if any(r.item_type == "Page" and r.link_name == "quick-purchase-order" for r in doc.items):
		return
	doc.append("items", {"item_type": "Page", "link_name": "quick-purchase-order",
		"label": "Quick Purchase Order"})
	doc.save(ignore_permissions=True)
