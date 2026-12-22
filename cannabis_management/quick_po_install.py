# Copyright (c) 2026, alltechvirtual.com and contributors
"""Set up Quick Purchase Order: role, custom fields, the four fallback items,
Quick PO Settings and the supplier flags. Safe to run more than once: nothing that
already exists is changed, except the supplier flags it sets.

Run: frappe.get_attr("cannabis_management.quick_po_install.install")()
It does not give the role to anyone. Assign Quick PO User to Leo when finance agrees.
"""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

ROLE = "Quick PO User"
COMPANY = "Master Touch Manufacturing"
OFTEN_USED = ["Amazon", "ULINE", "Home Depot", "COSTCO", "GRAINGER", "O2 Vapes", "Sticker Plug LA"]
ORDER_NO_REQUIRED = ["Amazon", "ULINE", "GRAINGER"]
HIDDEN = ["Master Touch Manufacturing (MTM)", "Motley Terpz", "TSBC Ranch", "MTPZ"]
WAREHOUSES = ["Main Storage - MTM", "Cage Storage - MTM", "Freezer - MTM", "Freezer 2 - MTM",
	"Freezer 3 - MTM", "Freezer 4 - MTM"]
FF_GROUP = "Fresh Frozen Main"

# item name, item group
NEW_ITEMS = {
	"cons": ("Lab Consumables", "Lab Expenses"),
	"pack": ("Packaging Supplies", "Services"),
	"serv": ("Repair and Service", "Services"),
	"misc": ("General Supplies", "Services"),
}

CUSTOM_FIELDS = {
	"Purchase Order": [
		{"fieldname": "custom_quick_po", "fieldtype": "Check", "label": "Quick PO",
			"insert_after": "order_confirmation_date", "read_only": 1},
		{"fieldname": "custom_quick_po_user", "fieldtype": "Link", "options": "User",
			"label": "Quick PO User", "insert_after": "custom_quick_po", "read_only": 1,
			"depends_on": "custom_quick_po"},
		{"fieldname": "custom_mode_of_payment", "fieldtype": "Link", "options": "Mode of Payment",
			"label": "Paid By (Quick PO)", "insert_after": "custom_quick_po_user", "read_only": 1,
			"depends_on": "custom_quick_po", "description": "Record only. Posts nothing."},
		{"fieldname": "custom_quick_po_note", "fieldtype": "Small Text", "label": "Quick PO Note",
			"insert_after": "custom_mode_of_payment", "read_only": 1, "depends_on": "custom_quick_po"},
		{"fieldname": "custom_quick_po_request_id", "fieldtype": "Data", "label": "Quick PO Request ID",
			"insert_after": "custom_quick_po_note", "read_only": 1, "hidden": 1, "unique": 1,
			"no_copy": 1},
	],
	"Purchase Order Item": [
		{"fieldname": "custom_quick_po_type", "fieldtype": "Data", "label": "Quick PO Type",
			"insert_after": "item_name", "hidden": 1, "read_only": 1},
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
	items = ensure_items()
	ensure_settings(items)
	flag_suppliers()
	frappe.db.commit()
	print("Quick PO installed. Items:", items)


def ensure_role():
	if not frappe.db.exists("Role", ROLE):
		frappe.get_doc({"doctype": "Role", "role_name": ROLE, "desk_access": 1}).insert(
			ignore_permissions=True
		)


def ensure_items():
	out = {}
	for key, (item_name, group) in NEW_ITEMS.items():
		code = frappe.db.get_value(
			"Item", {"item_name": item_name, "is_stock_item": 0, "disabled": 0}, "name"
		)
		if not code:
			doc = frappe.get_doc(
				{
					"doctype": "Item",
					"item_name": item_name,
					"item_group": group,
					"stock_uom": "Nos",
					"is_stock_item": 0,
					"include_item_in_manufacturing": 0,
					"is_purchase_item": 1,
					"is_sales_item": 0,
					"description": f"{item_name}. Used by Quick Purchase Order for typed items.",
				}
			)
			doc.insert(ignore_permissions=True)
			code = doc.name
		out[key] = code
	return out


def ensure_settings(items):
	s = frappe.get_single("Quick PO Settings")
	if s.company:
		return  # already set up: finance owns it now
	s.company = COMPANY
	s.default_warehouse = "Main Storage - MTM"
	s.cost_center = "Main - MTM"
	s.shipping_account = "Freight and Forwarding Charges - MTM"
	s.sales_tax_account = None
	s.max_order_amount = 0
	s.allow_new_supplier = 1
	s.set("warehouses", [{"warehouse": w} for w in WAREHOUSES if frappe.db.exists("Warehouse", w)])
	s.set(
		"item_types",
		[
			{"type_key": "cons", "label": "Lab consumables", "fallback_item": items["cons"],
				"expense_account": "Consumable - Expense - MTM"},
			{"type_key": "equip", "label": "Lab equipment", "fallback_item": "STO-ITEM-2026-01709",
				"expense_account": "Electronic Equipments - MTM"},
			{"type_key": "pack", "label": "Packaging / hardware", "item_groups": "Hardware Inventory",
				"fallback_item": items["pack"]},
			{"type_key": "ff", "label": "Fresh frozen / material", "select_from_items": 1,
				"item_groups": FF_GROUP, "requires_project": 1},
			{"type_key": "serv", "label": "Repair / service", "fallback_item": items["serv"],
				"expense_account": "Repairs and maintenance - MTM"},
			{"type_key": "misc", "label": "Something else", "fallback_item": items["misc"]},
		],
	)
	s.flags.ignore_permissions = True
	s.save()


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


def add_dashboard_tile(user="leo@motleyterpz.com"):
	"""Pin the page on the user's My Dashboard (shown once the user has the role)."""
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
