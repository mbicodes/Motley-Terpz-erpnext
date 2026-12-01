# Sales Operation Board Update Request #3 (2 Dec 2026): Deal Products.
# 1. The deal's Requirements table becomes Deal Products (fieldname requirements -> deal_products); its rows move with it.
# 2. A deal without rows gets one row from its old single Product Line / Tier / Grams / Price fields, which stay
#    (hidden, read only) for one release.
# 3. Every row gets its Line Value and Stock Status. Deal Value and Weighted Value are not changed.
# Also adds Sales Pipeline Deal.crm_lead (Link to CRM Lead, unique). Safe to run twice.

import frappe
from frappe.utils import flt, now_datetime

DEAL = "Sales Pipeline Deal"
ROW = "Sales Pipeline Requirement"


def execute():
	frappe.reload_doc("cannabis_management", "doctype", "sales_pipeline_requirement")
	frappe.reload_doc("cannabis_management", "doctype", "sales_pipeline_deal")
	frappe.clear_cache(doctype=DEAL)
	frappe.db.sql(
		"update `tabSales Pipeline Requirement` set parentfield = 'deal_products' where parenttype = %s and parentfield = 'requirements'",
		DEAL,
	)

	from cannabis_management import sales_ops

	s = sales_ops.get_settings()
	stock = sales_ops.stock_map(s)
	have = set(frappe.db.sql_list(
		"select distinct parent from `tabSales Pipeline Requirement` where parenttype = %s and parentfield = 'deal_products'", DEAL))
	now = now_datetime()
	for d in frappe.get_all(DEAL, fields=["name", "product_line", "tier", "total_grams", "price_per_gram", "creation", "owner"]):
		if d.name in have or not (d.product_line or "").strip():
			continue
		row = frappe.get_doc({
			"doctype": ROW, "parent": d.name, "parenttype": DEAL, "parentfield": "deal_products", "idx": 1,
			"product_line": d.product_line.strip(), "tier": (d.tier or "").strip(),
			"total_grams": flt(d.total_grams), "price_per_gram": flt(d.price_per_gram),
			"owner": d.owner, "creation": d.creation, "modified": now, "modified_by": "Administrator",
		})
		row.db_insert()

	for r in frappe.get_all(ROW, filters={"parenttype": DEAL, "parentfield": "deal_products"},
			fields=["name", "product_line", "tier", "total_grams", "price_per_gram"]):
		amount = flt(r.total_grams) * flt(r.price_per_gram)
		stk = sales_ops.stock_for(stock, r.product_line, r.tier)
		status = ""
		if stk and flt(r.total_grams):
			short = max(0.0, flt(r.total_grams) - stk.grams)
			status = sales_ops.short_label(s, r.product_line, short) if short else "In stock"
		frappe.db.set_value(ROW, r.name, {"amount": amount, "stock_status": status}, update_modified=False)
