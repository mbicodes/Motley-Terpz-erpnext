# Sales Operation Board Update Request #4 (4 Dec 2026): Vendors.
# 1. Every existing account and deal gets Party Type = Customer; every stage / status row and owner row Side = Customer.
# 2. The Vendor side gets its own lead statuses and purchase stages (section 2 of the request; Matt to confirm).
# Safe to run twice.

import frappe

from cannabis_management import sales_ops

VENDOR_STATUSES = [
	# status, probability, max days, colour, closed, active vendor
	("Prospect", 10, 21, "#6B7280", 0, 0),
	("Contacted", 30, 14, "#0EA5E9", 0, 0),
	("Qualified Vendor", 50, 14, "#9333EA", 0, 0),
	("Approved Vendor", 70, 0, "#CA8A04", 0, 0),
	("Active Vendor", 90, 0, "#16A34A", 0, 1),
	("Dormant Vendor", 100, 0, "#A16207", 0, 0),
	("Rejected", 0, 0, "#B91C1C", 1, 0),
]
VENDOR_STAGES = [
	# stage, probability, max days, colour, closed, won, notify managers
	("Sourcing", 10, 10, "#2563EB", 0, 0, 0),
	("Sample Requested", 30, 7, "#9333EA", 0, 0, 0),
	("Testing / QC", 50, 7, "#EA580C", 0, 0, 0),
	("Negotiation", 70, 5, "#CA8A04", 0, 0, 0),
	("PO Ready", 90, 3, "#16A34A", 0, 0, 1),
	("Closed Won", 100, 0, "#166534", 1, 1, 1),
	("Closed Lost", 0, 0, "#B91C1C", 1, 0, 0),
]


def execute():
	for dt in ("sales_pipeline_stage", "sales_pipeline_owner", "sales_pipeline_compliance_doc", "sales_pipeline_settings",
			"sales_pipeline_account", "sales_pipeline_deal"):
		frappe.reload_doc("cannabis_management", "doctype", dt)
	for table in (sales_ops.ACCOUNT, sales_ops.DEAL):
		frappe.db.sql("update `tab{0}` set party_type = 'Customer' where ifnull(party_type, '') = ''".format(table))
	frappe.db.sql("update `tabSales Pipeline Stage` set side = 'Customer' where ifnull(side, '') = ''")
	frappe.db.sql("update `tabSales Pipeline Owner` set side = 'Customer' where ifnull(side, '') = ''")
	frappe.clear_document_cache(sales_ops.SETTINGS, sales_ops.SETTINGS)
	doc = frappe.get_single(sales_ops.SETTINGS)
	if not doc.get("stages") or any(r.get("side") == "Vendor" for r in doc.stages):
		return
	n = max([r.sort_order or 0 for r in doc.stages] + [0])
	for name, prob, days, colour, closed, active in VENDOR_STATUSES:
		n += 10
		doc.append("stages", {"stage": name, "board": "Lead", "side": "Vendor", "sort_order": n, "probability": prob, "max_days": days,
			"colour": colour, "is_closed": closed, "is_won": 0, "notify_managers": 0, "is_active_customer": active})
	for name, prob, days, colour, closed, won, notify in VENDOR_STAGES:
		n += 10
		doc.append("stages", {"stage": name, "board": "Deal", "side": "Vendor", "sort_order": n, "probability": prob, "max_days": days,
			"colour": colour, "is_closed": closed, "is_won": won, "notify_managers": notify, "is_active_customer": 0})
	if not doc.get("vendor_type_options"):
		doc.vendor_type_options = "\n".join(sales_ops.DEFAULT_VENDOR_TYPES)
	doc.flags.ignore_permissions = True
	doc.save()
