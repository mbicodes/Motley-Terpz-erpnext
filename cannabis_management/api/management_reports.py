"""Management Reports page (/app/management-reports): the MTM and TSBC P&L workbooks rebuilt on live ERP data.

The finance workbooks ("MTM_and_TSBC_ERP_Report_Spec") had Working tabs pasted from ERP exports. Here every figure is
read from the ERP on each open instead:
- P&L: the GL of the company (income = credit - debit, expense = debit - credit) by month, laid out row by row as the
  Excel P&L. An ERP account that the Excel layout does not list is still shown (flagged) under the group its parent
  account belongs to, so net profit always agrees to the ERP Profit and Loss;
- Amount Paid / Outstanding: submitted third-party Sales Invoices of the month (invoice total less outstanding);
- Notes, Dashboard, Analysis, Costing & Break-even, SP & Cost Analysis and the TSBC harvest P&L are built from those;
- Variable Cost figures are the workbook's typed inputs, kept in "Management Report Input" (one row per line, version
  log on every edit) and editable from the page; every report that uses them recalculates on the next load.
"""
import hashlib
import json
from collections import OrderedDict, defaultdict

import frappe
from frappe import _
from frappe.utils import add_months, cint, date_diff, flt, get_first_day, get_last_day, getdate, nowdate

VIEW_ROLES = {"System Manager", "Accounts Manager", "Accounts User"}
EDIT_ROLES = {"System Manager", "Accounts Manager"}
INPUT_DT = "Management Report Input"


def A(label, *accounts, spread=False):
	return {"label": label, "accounts": list(accounts), "spread": spread}


def M(name, label=None, **kw):
	return A(label or name, name + " - MTM", **kw)


def T(name, label=None):
	return A(label or name, name + " - TSBC")


# ----------------------------------------------------------------------------------------------------- layouts
MTM = {
	"key": "MTM", "company": "Master Touch Manufacturing", "title": "MASTER TOUCH MANUFACTURING",
	"default_from": "06", "ic_accounts": ["Intercompany Revenue - MTM", "Intercompany COGS - MTM"],
	"sections": [
		{"key": "rev", "title": "Revenue", "total": "Total Revenues", "groups": [
			{"key": "direct", "label": "Direct Income", "rows": [
				M("0.5g O2 Vape - Income", "0.5g O2 Vape"), M("1g Jarred Rosin - Income", "1g Jarred Rosin"),
				M("1g O2 Vapes - Income", "1g O2 Vapes"), M("BHO - Income", "BHO"), M("DISTALLATE - Income", "DISTALLATE"),
				M("Flower Bigs Sales"), M("Flower Smalls Sales"), M("Food Grade - Income", "Food Grade"),
				M("Fresh Frozen - BHO - Income", "Fresh Frozen - BHO"), M("Fresh Frozen - Income", "Fresh Frozen"),
				M("Fresh Frozen - SHO - Income", "Fresh Frozen - SHO"), M("Full Spec - Income", "Full Spec"),
				M("Gummies - Income", "Gummies"), M("LIQUID LIVE RESIN - Income", "LIQUID LIVE RESIN"),
				M("Primes - Income", "Primes"), M("Subprimes - Income", "Subprimes"), M("Tier 1 - Sales", "Tier 1"),
				M("Tier 2 - Sales", "Tier 2"), M("Tier 3 - Sales", "Tier 3"), M("VRR - Income", "VRR")]},
			{"key": "ic_rev", "label": "Inter-Company Revenue", "rows": [M("Intercompany Revenue", "InterCompany Revenue")]},
			{"key": "other_rev", "label": "Other", "rows": [M("Copacking - Income", "Copacking"),
				M("Hardware Inventory - Income", "Hardware Inventory")]},
		]},
		{"key": "cogs", "title": "Cost of Goods Sold", "total": "Cost of Goods Sold", "groups": [
			{"key": "cogs_prod", "label": "Cost of Goods Sold", "rows": [
				M("0.5g O2 Vape - Expense", "0.5g O2 Vape"), M("1g Jarred Rosin - Expense", "1g Jarred Rosin"),
				M("1g O2 Vapes - Expense", "1g O2 Vapes"), M("BHO - Expense", "BHO"), M("DISTALLATE - Expense", "DISTALLATE"),
				M("Flower Bigs Expense", "Flower Bigs"), M("Flower Smalls"), M("Food Grade - Expense", "Food Grade"),
				M("Fresh Frozen - BHO - Expense", "Fresh Frozen - BHO"), M("Fresh Frozen - Expense", "Fresh Frozen"),
				M("Fresh Frozen - SHO - Expense", "Fresh Frozen - SHO"), M("Full Spec - Expense", "Full Spec"),
				M("Gummies - Expense", "Gummies"), M("LIQUID LIVE RESIN - Expense", "LIQUID LIVE RESIN"),
				M("Primes - Expense", "Primes"), M("Subprimes - Expense", "Subprimes"), M("Tier 1 Expense", "Tier 1"),
				M("Tier 2 Expense", "Tier 2"), M("Tier 3 Expense", "Tier 3"), M("VRR - Expense", "VRR")]},
			{"key": "cogs_other", "label": "Others", "rows": [
				M("Supplier Return Settlement Charges", "Supplier Return Settlement"), M("VRR/Decarb Loss"),
				M("Intercompany COGS"), M("Lab Expenses - Expense", "Lab Expenses")]},
		]},
		{"key": "opex", "title": "Expenses", "total": "Total Operating Expenses", "groups": [
			{"key": "payroll", "label": "Admin - Staff payroll", "rows": [M(n) for n in (
				"Anthony Camberos", "Brian", "Cerutti, Dominic", "Charlie", "Contreras, Israel", "Douglas", "Elizabeth",
				"Hansen, Conor", "Jones, Joshua", "Josh", "Mageno, Leo", "McAfee, Kayley", "Nelson, Trevond",
				"Sherman, Alexander I", "Tori", "Victoria Sutliff", "Viola, Julien M", "Wolf", "Accounting / Finance Fees")]
				+ [M("Salaries & Wages", "Shared management Cost")]},
			{"key": "dep", "label": "Depreciation & Amortization Expense", "rows": [
				M("Amortization Expense - License and Dues")]},
			{"key": "indirect", "label": "Indirect Expenses", "rows": [
				M("Consumable - Expense"), M("Cleaning Exp"), M("Contractor", spread=True), M("Copacking - Expense"),
				M("Defective-product settlement"), M("Dues & Subscription - Expense"), M("Equipment Rental"),
				M("Farm Supplies - Expense"), M("Fees & Taxes"), M("Freight and Forwarding Charges"),
				M("General Liability Insurance"), M("Lab Labor"), M("Lab Rent"), M("Lab Setup"), M("Lab Supplies"),
				M("Lab Test Expense"), M("Marketing Expenses"), M("Meals and Entertainment-MTM", "Meals and Entertainment"),
				M("Miscellaneous Expenses"), M("Office Supplies"), M("Print and Stationery"), M("Repairs and maintenance"),
				M("Research & Development"), M("Round Off"), M("Telephone Expenses"), M("Training & Certification Expense"),
				M("Travel Expenses"), A("Utilities", "Utilities: Water & Power - MTM", "Utility Gas - MTM"),
				M("Waste Disposal"), M("Workers' Compensation", "Workers' Compensation - MTM")]},
		]},
		{"key": "other", "title": "Other Income / Expenses", "total": "Total Other Income / Expenses", "groups": [
			{"key": "oth_inc", "label": "Other Income", "rows": [M("Inventory Gain", "Inventory gain")]},
			{"key": "oth_exp", "label": "Other Expenses", "sign": -1, "rows": [M("Inventory Loss")]},
		]},
	],
	"ar": {"base": ["g:direct"], "pct_base": ["g:direct"], "paid": "Amount Paid", "out": "Amount Outstanding",
		"pct": "Receivables as %age of Sales"},
	"ratios": ["gp", "np", "opex"],
}

TSBC = {
	"key": "TSBC", "company": "TSBC Ranch", "title": "TSBC RANCH LLC.",
	"default_from": "01", "ic_accounts": ["Intercomapny Revenue - TSBC", "Intercompany COGS - TSBC"],
	"sections": [
		{"key": "rev", "title": "Revenue", "total": "Total Revenues", "groups": [
			{"key": "direct", "label": "Direct Income", "rows": [T("Intercomapny Revenue"), T("Sales Fresh Frozen")]},
		]},
		{"key": "cogs", "title": "Cost of Goods Sold", "total": "Cost of Goods Sold", "groups": [
			{"key": "stock", "label": "Stock Expenses", "rows": [T("Cost of Goods Sold"), T("Intercompany COGS")]},
			{"key": "dir_oh", "label": "Direct Overhead", "rows": [T("Equipment Rental")]},
			{"key": "frozen", "label": "Frozen Distribution", "rows": [T("Storage Rent"), T("Hemet Rent")]},
			{"key": "harvest", "label": "Harvest", "rows": [T("Cultivation Tax"), T("Consumables (Packaging & Supplies)")]},
			{"key": "prod_oh", "label": "Production Overheads", "rows": [T("Forklift Rent", "Forklift Rent - TSBC"),
				T("Lab Testing"), T("Portable Water Truck")]},
		]},
		{"key": "opex", "title": "Expenses", "total": "Total Operating Expenses", "groups": [
			{"key": "admin", "label": "Admin Expenses", "rows": [T(n) for n in (
				"Administrative Expenses", "Bank Charges", "Commission on Sales", "Dues & Subscriptions", "Insurance",
				"Marketing Expenses", "Miscellaneous Expenses", "Office Expense", "Planning and development",
				"Print and Stationery", "Repairs & Maintainance", "Telephone Expenses")]
				+ [A("Transport Service Rental Fee", "Transport Service Rental Fee - TSBC", "Freight and Forwarding Charges - TSBC"),
					T("Web Development Fee"), T("Workers Comp")]},
			{"key": "util", "label": "Utilities", "rows": [T("Internet"), T("Utilities Electric"),
				A("Utilities Gas", "Utilities Gas - TSBC", "Fuel & Gas - Farm - TSBC"), T("Utilities Water"), T("Utility Expenses")]},
			{"key": "contractor", "label": "Contractor", "rows": [T("Contractor", "Contractor Expense")]},
			{"key": "farm_admin", "label": "Farm Admin", "rows": [T("Licenses Local"), T("Licenses State")]},
			{"key": "dep", "label": "Depreciation & Amortization Expense", "rows": [T("Amortization Expense - License and Dues")]},
			{"key": "other", "label": "Other", "rows": [T("Interest Paid (Loan)"), T("Round Off"), T("Tax"), T("Waste Disposal")]},
			{"key": "payroll", "label": "Personnel & Payroll", "rows": [T(n, n + " - TSBC") for n in (
				"Gustavo", "Jasmine J", "Joseph E", "Manny", "Natalie", "Sean")]
				+ [T("Bonus and Appreciation pay"), T("Accounting / Finance Fees"), T("Salaries and Wages"), T("Payroll Taxes")]},
			{"key": "prof", "label": "Professional Fee", "rows": [T("Legal & Professional fees")]},
			{"key": "travel", "label": "Travel & Entertainment", "rows": [T("Meals & Entertainment"), T("Parking"), T("Travel Expenses")]},
		]},
		{"key": "other", "title": "Other Income / Expenses", "total": "Total Other Income / Expenses", "groups": [
			{"key": "oth_inc", "label": "Other Income", "rows": [T("Freight Income"), T("Inventory Gain")]},
			{"key": "oth_exp", "label": "Other Expense", "sign": -1, "rows": [T("Inventory Loss")]},
		]},
	],
	"ar": {"base": ["a:Sales Fresh Frozen - TSBC", "a:Freight Income - TSBC"], "pct_base": ["a:Sales Fresh Frozen - TSBC"],
		"paid": "Amount Paid", "out": "Amount Outstanding from Third Party Only", "pct": "Third-Party Receivables %age"},
	"ratios": ["gp", "np"],
}
CONFIGS = {"MTM": MTM, "TSBC": TSBC}


def _fallback(cfg, root, parent):
	"""Group for an ERP account the Excel layout does not list, from its parent account."""
	p = (parent or "").lower()
	if cfg["key"] == "MTM":
		if root == "Income":
			return "direct" if p.startswith("direct income") else "oth_inc" if p.startswith("indirect income") else "other_rev"
		for k, g in (("cost of goods sold", "cogs_prod"), ("stock expenses", "cogs_other"), ("admin - staff", "payroll"),
				("depreciation", "dep")):
			if p.startswith(k):
				return g
		return "indirect"
	if root == "Income":
		return "direct" if p.startswith("direct income") else "oth_inc"
	for k, g in (("stock expenses", "stock"), ("direct overhead", "dir_oh"), ("frozen distribution", "frozen"),
			("harvest", "harvest"), ("direct labor", "harvest"), ("direct materials", "harvest"), ("rent", "harvest"),
			("production overheads", "prod_oh"), ("utilities", "util"), ("general & administrative", "contractor"),
			("farm admin", "farm_admin"), ("depreciation", "dep"), ("other", "other"), ("personnel", "payroll"),
			("admin - staff", "payroll"), ("shared cost", "payroll"), ("professional", "prof"), ("travel", "travel")):
		if p.startswith(k):
			return g
	return "admin"


NOTES = {
	"MTM": {
		"summary": [("Revenue", "1(a)", ["s:rev"], 1), ("Cost of sales", "1(b)", ["s:cogs"], -1), "gp",
			("Other income", "1(c)", ["g:oth_inc"], 1), ("Administrative expenses - staff payroll", "2(a)", ["g:payroll"], -1),
			("Indirect expenses", "2(b)", ["g:indirect"], -1), ("Depreciation and amortisation", "2(c)", ["g:dep"], -1),
			("Other expenses", "2(d)", ["g:oth_exp"], -1)],
		"notes": [
			{"no": "1", "title": "REVENUE AND COST OF SALES", "parts": [
				{"sub": "(a) Revenue", "blocks": [("Direct income - product sales", ["g:direct", "g:ic_rev"]), ("Other revenue", ["g:other_rev"])]},
				{"sub": "(b) Cost of sales", "blocks": [("Product cost of sales", ["g:cogs_prod"]), ("Other cost of sales", ["g:cogs_other"])]},
				{"sub": "(c) Other income", "blocks": [(None, ["g:oth_inc"])]}]},
			{"no": "2", "title": "EXPENSES", "parts": [
				{"sub": "(a) Administrative expenses - staff payroll", "blocks": [(None, ["g:payroll"])],
					"foot": "'Shared management cost' links to 'Salaries & Wages - MTM' in the P&L."},
				{"sub": "(b) Indirect expenses", "blocks": [(None, ["g:indirect"])],
					"foot": "Utilities, consumables, lab supplies, lab labour, waste disposal, lab rent and set-up."},
				{"sub": "(c) Depreciation and amortisation", "blocks": [(None, ["g:dep"])]},
				{"sub": "(d) Other expenses", "blocks": [(None, ["g:oth_exp"])]}]},
		],
	},
	"TSBC": {
		"summary": [("Revenue", "1(a)", ["s:rev"], 1), ("Cost of sales", "1(b)", ["s:cogs"], -1), "gp",
			("Other income", "1(c)", ["g:oth_inc"], 1), ("Administrative expenses - staff payroll", "2(a)", ["g:payroll"], -1),
			("Indirect expenses", "2(b)", ["g:admin", "g:util", "g:contractor", "g:farm_admin", "g:other", "g:prof", "g:travel",
				"-a:Interest Paid (Loan) - TSBC"], -1),
			("Depreciation and amortisation", "2(c)", ["g:dep"], -1), ("Finance costs", "2(d)", ["a:Interest Paid (Loan) - TSBC"], -1),
			("Other expenses", "2(e)", ["g:oth_exp"], -1)],
		"notes": [
			{"no": "1", "title": "REVENUE AND COST OF SALES", "parts": [
				{"sub": "(a) Revenue", "blocks": [("Direct income", ["g:direct"])]},
				{"sub": "(b) Cost of sales", "blocks": [("Stock expenses", ["g:stock"]), ("Direct overhead", ["g:dir_oh"]),
					("Frozen distribution", ["g:frozen"]), ("Harvest", ["g:harvest"]), ("Production overheads", ["g:prod_oh"])]},
				{"sub": "(c) Other income", "blocks": [(None, ["g:oth_inc"])]}]},
			{"no": "2", "title": "EXPENSES", "parts": [
				{"sub": "(a) Administrative expenses - staff payroll", "blocks": [(None, ["g:payroll"])]},
				{"sub": "(b) Indirect expenses", "sort": True, "blocks": [(None, ["g:admin", "g:util", "g:contractor",
					"g:farm_admin", "g:other", "g:prof", "g:travel", "-a:Interest Paid (Loan) - TSBC"])]},
				{"sub": "(c) Depreciation and amortisation", "blocks": [(None, ["g:dep"])]},
				{"sub": "(d) Finance costs", "blocks": [(None, ["a:Interest Paid (Loan) - TSBC"])]},
				{"sub": "(e) Other expenses", "blocks": [(None, ["g:oth_exp"])]}]},
		],
	},
}

# MTM Costing & Break-even: product -> (unit, income account, Variable Cost SKU)
PRODUCTS = [
	("Tier 1", "g", "Tier 1 - Sales - MTM", "Tier 1"), ("Tier 2", "g", "Tier 2 - Sales - MTM", "Tier 2"),
	("Tier 3", "g", "Tier 3 - Sales - MTM", "Tier 3"), ("Primes", "g", "Primes - Income - MTM", "Primes"),
	("Subprimes", "g", "Subprimes - Income - MTM", "Subprimes"),
	("Liquid Live Resin", "g", "LIQUID LIVE RESIN - Income - MTM", "Liquid Live Resin"),
	("VRR", "g", "VRR - Income - MTM", "VRR"), ("Food Grade", "g", "Food Grade - Income - MTM", "Food Grade"),
	("Distillate", "g", "DISTALLATE - Income - MTM", "Distillate"), ("Full Spec", "g", "Full Spec - Income - MTM", "Full Spec"),
	("BHO", "g", "BHO - Income - MTM", "BHO"), ("0.5g O2 Vape", "unit", "0.5g O2 Vape - Income - MTM", "0.5g O2 Vape"),
	("1g O2 Vapes", "unit", "1g O2 Vapes - Income - MTM", "1g O2 Vapes"),
	("1g Jarred Rosin", "unit", "1g Jarred Rosin - Income - MTM", "1g Jarred Rosin"),
	("Gummies", "unit", "Gummies - Income - MTM", "Gummies"),
	("Fresh Frozen - SHO", "lb", "Fresh Frozen - SHO - Income - MTM", "Fresh Frozen - SHO"),
	("Fresh Frozen - BHO", "lb", "Fresh Frozen - BHO - Income - MTM", "Fresh Frozen - BHO"),
	("Fresh Frozen (Untested / TBD)", "lb", "Fresh Frozen - Income - MTM", "Fresh Frozen Untested"),
	("Flower Bigs", "lb", "Flower Bigs Sales - MTM", "Flower Bigs"), ("Flower Smalls", "lb", "Flower Smalls Sales - MTM", "Flower Smalls"),
]
UNIT_UOM = {"g": ("Gram", "Grams", "g"), "lb": ("LBS", "Lb", "lb", "Pound"), "unit": ("Nos", "Unit", "Each")}
# P&L rows (first account) charged to products as overhead instead of fixed cost (the workbook's "box")
MTM_OVERHEAD_BOX = ["Utilities: Water & Power - MTM", "Consumable - Expense - MTM", "Lab Supplies - MTM", "Lab Labor - MTM",
	"Waste Disposal - MTM", "Lab Test Expense - MTM", "Copacking - Expense - MTM"]
MTM_FACILITY = ["Lab Rent - MTM", "Lab Setup - MTM", "Contractor - MTM", "Repairs and maintenance - MTM", "g:dep",
	"Equipment Rental - MTM", "Cleaning Exp - MTM", "General Liability Insurance - MTM", "Workers' Compensation - MTM"]

# TSBC harvest P&L: cost heads from the Variable Cost inputs, and P&L accounts taken per harvest period
TSBC_HEAD_CLASS = OrderedDict([
	("Direct Material", ["Seed/ Clone - COGS - TSBC", "Cultivation Supplies / Nutrients - TSBC", "Pesticides and fertilizers",
		"Farm Supplies - TSBC"]),
	("Direct Labor", ["Farm Labor", "Ground Prep / Irrigation - TSBC", "Processing / Trimming - TSBC"]),
	("Frozen Harvest Cost", ["Consumable - COGS - TSBC", "Harvest Labor - TSBC", "Harvest Materials- TSBC", "Spraying - TSBC"]),
	("Other Costs", ["Farm Rent - TSBC", "Truck Rental"]),
])
TSBC_PERIOD_ACCOUNTS = OrderedDict([
	("Gas / Utilities (P&L, harvest period)", ["Utilities Electric - TSBC", "Utilities Gas - TSBC", "Fuel & Gas - Farm - TSBC",
		"Utilities Water - TSBC", "Utility Expenses - TSBC"]),
	("Waste (P&L, harvest period)", ["Waste Disposal - TSBC"]),
	("Harvest transport (P&L, harvest period)", ["Transport Service Rental Fee - TSBC", "Freight and Forwarding Charges - TSBC"]),
])
TSBC_FIXED_COGS = ["g:dir_oh", "g:frozen", "a:Cultivation Tax - TSBC", "g:prod_oh"]


# ----------------------------------------------------------------------------------------------------- helpers
def _check(edit=False):
	roles = set(frappe.get_roles())
	if not (EDIT_ROLES if edit else VIEW_ROLES) & roles:
		frappe.throw(_("Not permitted."), frappe.PermissionError)


def _f(**kw):
	f = frappe._dict(kw)
	f.report = (f.report or "MTM").upper()
	if f.report not in CONFIGS:
		frappe.throw(_("Unknown report {0}").format(f.report))
	f.exclude_ic = cint(f.exclude_ic)
	f.compare = cint(f.compare)
	for k in ("cost_center", "customer", "customer_group", "item_group"):
		f[k] = f.get(k) or None
	return f


def _months(from_month, to_month):
	start, end = get_first_day(getdate(from_month)), get_first_day(getdate(to_month))
	if start > end:
		start, end = end, start
	out, m = [], start
	while m <= end and len(out) < 36:
		out.append(frappe._dict(key=m.strftime("%Y-%m"), label=m.strftime("%b %Y"), start=str(m), end=str(get_last_day(m))))
		m = add_months(m, 1)
	return out


def _cc_cond(f, alias="g"):
	if not f.cost_center:
		return "", {}
	lft, rgt = frappe.db.get_value("Cost Center", f.cost_center, ["lft", "rgt"]) or (0, 0)
	return (f" and {alias}.cost_center in (select name from `tabCost Center` where lft >= %(cc_lft)s and rgt <= %(cc_rgt)s)",
		{"cc_lft": lft, "cc_rgt": rgt})


def _gl(company, start, end, f):
	cond, vals = _cc_cond(f)
	vals.update(company=company, start=start, end=end)
	rows = frappe.db.sql(f"""
		select g.account, date_format(g.posting_date, '%%Y-%%m') ym, a.root_type, a.parent_account,
			sum(g.debit - g.credit) dr
		from `tabGL Entry` g join `tabAccount` a on a.name = g.account
		where g.company = %(company)s and g.is_cancelled = 0 and g.posting_date between %(start)s and %(end)s
			and a.root_type in ('Income', 'Expense') and g.voucher_type != 'Period Closing Voucher' {cond}
		group by g.account, ym""", vals, as_dict=True)
	out = {}
	for r in rows:
		d = out.setdefault(r.account, {"root_type": r.root_type, "parent": r.parent_account, "m": defaultdict(float)})
		d["m"][r.ym] += -flt(r.dr) if r.root_type == "Income" else flt(r.dr)
	return out


def _gl_sum(company, accounts, start, end, f):
	if not accounts or getdate(start) > getdate(end):
		return 0.0
	cond, vals = _cc_cond(f)
	vals.update(company=company, start=start, end=end, accounts=tuple(accounts))
	return flt(frappe.db.sql(f"""select sum(g.debit - g.credit) from `tabGL Entry` g
		where g.company = %(company)s and g.is_cancelled = 0 and g.account in %(accounts)s
			and g.posting_date between %(start)s and %(end)s and g.voucher_type != 'Period Closing Voucher' {cond}""",
		vals)[0][0])


def _vec(n):
	return [0.0] * n


def _add(a, b, s=1):
	return [x + s * y for x, y in zip(a, b)]


# ----------------------------------------------------------------------------------------------------- P&L
def _pl(cfg, months, f):
	n = len(months)
	data = _gl(cfg["company"], months[0].start, months[-1].end, f)
	ic = set(cfg["ic_accounts"]) if f.exclude_ic else set()
	existing = set(frappe.get_all("Account", filters={"company": cfg["company"]}, pluck="name"))
	used, missing, groups, sections, extras = set(), [], {}, [], []

	def vals_of(accs, spread=False):
		v = [round(sum(data.get(a, {}).get("m", {}).get(m.key, 0.0) for a in accs), 2) for m in months]
		if spread and n:
			v = [round(sum(v) / n, 2)] * n
		return v

	for s in cfg["sections"]:
		sec = {"key": s["key"], "title": s["title"], "total_label": s["total"], "groups": []}
		for g in s["groups"]:
			sign = g.get("sign", 1)
			grp = {"key": g["key"], "label": g["label"], "sign": sign, "rows": []}
			for r in g["rows"]:
				accs = r["accounts"]
				used.update(accs)
				if ic & set(accs):
					continue
				missing.extend(a for a in accs if a not in existing)
				grp["rows"].append({"key": accs[0], "label": r["label"], "accounts": accs, "spread": r["spread"],
					"values": [sign * v for v in vals_of(accs, r["spread"])]})
			sec["groups"].append(grp)
			groups[g["key"]] = grp
		sections.append(sec)

	for acc, d in sorted(data.items()):
		if acc in used or acc in ic:
			continue
		v = vals_of([acc])
		if not any(abs(x) > 0.005 for x in v):
			continue
		grp = groups[_fallback(cfg, d["root_type"], d["parent"])]
		grp["rows"].append({"key": acc, "label": acc, "accounts": [acc], "extra": 1, "values": [grp["sign"] * x for x in v]})
		extras.append({"account": acc, "group": grp["label"], "ytd": round(sum(v), 2)})

	for sec in sections:
		sec["values"] = _vec(n)
		for grp in sec["groups"]:
			grp["values"] = _vec(n)
			for r in grp["rows"]:
				r["ytd"] = round(sum(r["values"]), 2)
				grp["values"] = _add(grp["values"], r["values"])
			grp["ytd"] = round(sum(grp["values"]), 2)
			sec["values"] = _add(sec["values"], grp["values"])
		sec["ytd"] = round(sum(sec["values"]), 2)
	by = {s["key"]: s["values"] for s in sections}
	gp = _add(by["rev"], by["cogs"], -1)
	np_ = _add(_add(gp, by["opex"], -1), by["other"])
	lines = {"gp": gp, "np": np_}

	# independent ERP profit (all P&L accounts, no layout) for the agreement check
	erp_np = round(sum((v if d["root_type"] == "Income" else -v) for a, d in data.items() if a not in ic for v in d["m"].values()), 2)
	return {"sections": sections, "groups": groups, "lines": lines, "extras": extras, "missing": sorted(set(missing)),
		"erp_np": erp_np, "n": n}


def _select(pl, tokens):
	rows, seen, drop = [], set(), {t[3:] for t in tokens if t.startswith("-a:")}
	for t in tokens:
		if t.startswith("-"):
			continue
		kind, key = t.split(":", 1)
		if kind == "g":
			cand = pl["groups"].get(key, {}).get("rows", [])
		elif kind == "s":
			cand = [r for s in pl["sections"] if s["key"] == key for g in s["groups"] for r in g["rows"]]
		else:
			cand = [r for g in pl["groups"].values() for r in g["rows"] if r["key"] == key]
		for r in cand:
			if r["key"] not in seen and r["key"] not in drop:
				seen.add(r["key"])
				rows.append(r)
	return rows


def _sign_of(pl, row):
	for g in pl["groups"].values():
		if row in g["rows"]:
			return g["sign"]
	return 1


def _natural(pl, tokens, n):
	"""Sum of rows as natural amounts (income / expense positive)."""
	v = _vec(n)
	for r in _select(pl, tokens):
		v = _add(v, r["values"], _sign_of(pl, r))
	return v


# ----------------------------------------------------------------------------------------------------- AR
def _si_cond(cfg, f, alias="si", third_party=False):
	c = [f"{alias}.company = %(company)s", f"{alias}.docstatus = 1"]
	v = {"company": cfg["company"]}
	if third_party or f.exclude_ic:
		c.append(f"ifnull({alias}.is_internal_customer, 0) = 0")
	if f.customer:
		c.append(f"{alias}.customer = %(customer)s")
		v["customer"] = f.customer
	if f.customer_group:
		c.append(f"{alias}.customer_group = %(customer_group)s")
		v["customer_group"] = f.customer_group
	if f.item_group:
		c.append(f"exists (select 1 from `tabSales Invoice Item` x where x.parent = {alias}.name and x.item_group = %(item_group)s)")
		v["item_group"] = f.item_group
	return " and ".join(c), v


def _ar(cfg, pl, months, f):
	cond, vals = _si_cond(cfg, f, third_party=True)
	vals.update(start=months[0].start, end=months[-1].end)
	rows = frappe.db.sql(f"""select date_format(si.posting_date, '%%Y-%%m') ym,
			sum(si.base_grand_total - si.outstanding_amount) paid
		from `tabSales Invoice` si where {cond} and si.is_return = 0 and si.posting_date between %(start)s and %(end)s
		group by ym""", vals, as_dict=True)
	by = {r.ym: flt(r.paid, 2) for r in rows}
	n = len(months)
	paid = [by.get(m.key, 0.0) for m in months]
	base = _natural(pl, cfg["ar"]["base"], n)
	pct_base = _natural(pl, cfg["ar"]["pct_base"], n)
	out = [round(b - p, 2) for b, p in zip(base, paid)]
	pct = [round(o / b, 4) if b else None for o, b in zip(out, pct_base)]
	ytd_pct = round(sum(out) / sum(pct_base), 4) if sum(pct_base) else None
	return {"paid": paid, "out": out, "pct": pct, "ytd_pct": ytd_pct, "labels": cfg["ar"]}


def _ar_check(cfg):
	co = cfg["company"]
	gl = flt(frappe.db.sql("""select sum(g.debit - g.credit) from `tabGL Entry` g join `tabAccount` a on a.name = g.account
		where g.company = %s and g.is_cancelled = 0 and a.account_type = 'Receivable'""", co)[0][0], 2)
	ple = flt(frappe.db.sql("""select sum(amount) from `tabPayment Ledger Entry` where company = %s and delinked = 0
		and account_type = 'Receivable'""", co)[0][0], 2)
	si = flt(frappe.db.sql("""select sum(outstanding_amount) from `tabSales Invoice` where company = %s and docstatus = 1""", co)[0][0], 2)
	return {"gl": gl, "ple": ple, "si": si, "diff": round(gl - ple, 2)}


# ----------------------------------------------------------------------------------------------------- notes
def _notes(cfg, pl, months):
	n, spec = len(months), NOTES[cfg["key"]]
	summary, totals = [], {}
	gp = None
	for item in spec["summary"]:
		if item == "gp":
			gp = _vec(n)
			for s in summary:
				gp = _add(gp, s["values"])
			summary.append({"label": "Gross profit / (loss)", "note": "", "values": gp, "kind": "sub"})
			continue
		label, note, tokens, sign = item
		v = [sign * x for x in _natural(pl, tokens, n)]
		summary.append({"label": label, "note": note, "values": v, "kind": "item"})
	np_ = gp
	for s in summary[3:]:
		np_ = _add(np_, s["values"])
	summary.append({"label": "Net profit / (loss) for the period", "note": "", "values": np_, "kind": "grand"})
	for s in summary:
		s["ytd"] = round(sum(s["values"]), 2)
	check = [round(a - b, 0) for a, b in zip(np_, pl["lines"]["np"])]

	notes = []
	for nt in spec["notes"]:
		parts = []
		for p in nt["parts"]:
			blocks, tot = [], _vec(n)
			for head, tokens in p["blocks"]:
				rows = []
				for r in _select(pl, tokens):
					v = [_sign_of(pl, r) * x for x in r["values"]]
					rows.append({"label": r["label"].replace(" - TSBC", "").replace(" - MTM", "") if not r.get("extra") else r["label"],
						"values": v, "ytd": round(sum(v), 2), "key": r["key"], "accounts": r["accounts"], "extra": r.get("extra")})
					tot = _add(tot, v)
				if p.get("sort"):
					rows.sort(key=lambda x: x["label"].lower())
				blocks.append({"head": head, "rows": rows})
			parts.append({"sub": p["sub"], "blocks": blocks, "total": tot, "ytd": round(sum(tot), 2), "foot": p.get("foot")})
		notes.append({"no": nt["no"], "title": nt["title"], "parts": parts})
	return {"summary": summary, "notes": notes, "check": check, "check_ytd": round(sum(check), 0)}


# ----------------------------------------------------------------------------------------------------- analysis
def _analysis(cfg, months, f):
	cond, vals = _si_cond(cfg, f)
	vals.update(start=months[0].start, end=months[-1].end, today=nowdate())
	rng = "si.posting_date between %(start)s and %(end)s"
	by_month = frappe.db.sql(f"""select date_format(si.posting_date, '%%Y-%%m') ym, count(*) invoices,
			sum(if(si.is_return = 0, si.base_net_total, 0)) sales, sum(if(si.is_return = 1, si.base_net_total, 0)) returns,
			sum(si.base_grand_total) billed, sum(if(si.is_return = 0, si.base_grand_total - si.outstanding_amount, 0)) paid,
			sum(si.outstanding_amount) outstanding
		from `tabSales Invoice` si where {cond} and {rng} group by ym order by ym""", vals, as_dict=True)
	customers = frappe.db.sql(f"""select si.customer, max(si.customer_name) customer_name, max(si.customer_group) customer_group,
			count(*) invoices, sum(si.base_net_total) net, sum(si.base_grand_total) billed,
			sum(if(si.is_return = 0, si.base_grand_total - si.outstanding_amount, 0)) paid, sum(si.outstanding_amount) outstanding,
			max(si.posting_date) last_date, max(ifnull(si.is_internal_customer, 0)) internal
		from `tabSales Invoice` si where {cond} and {rng} group by si.customer order by net desc limit 200""", vals, as_dict=True)
	ig_cond = " and sii.item_group = %(item_group)s" if f.item_group else ""
	item_groups = frappe.db.sql(f"""select sii.item_group, sii.stock_uom, sum(sii.stock_qty) qty, sum(sii.base_net_amount) amount,
			count(distinct si.name) invoices
		from `tabSales Invoice Item` sii join `tabSales Invoice` si on si.name = sii.parent
		where {cond} and {rng} {ig_cond} group by sii.item_group, sii.stock_uom order by amount desc""", vals, as_dict=True)
	for r in item_groups:
		r.rate = round(r.amount / r.qty, 4) if r.qty else None
	aging_rows = frappe.db.sql(f"""select si.customer, si.outstanding_amount o, datediff(%(today)s, si.due_date) d
		from `tabSales Invoice` si where {cond} and si.outstanding_amount != 0 and si.posting_date <= %(end)s""", vals, as_dict=True)
	buckets = ["Not due", "0-30", "31-60", "61-90", "90+"]
	aging = OrderedDict()
	for r in aging_rows:
		d = cint(r.d)
		b = buckets[0] if d <= 0 else buckets[1] if d <= 30 else buckets[2] if d <= 60 else buckets[3] if d <= 90 else buckets[4]
		a = aging.setdefault(r.customer, {"customer": r.customer, "total": 0.0, **{k: 0.0 for k in buckets}})
		a[b] += flt(r.o)
		a["total"] += flt(r.o)
	aging = sorted(aging.values(), key=lambda x: -x["total"])
	register = frappe.db.sql(f"""select si.name, si.posting_date, si.customer, si.status, si.due_date, si.return_against,
			si.base_net_total net, si.base_grand_total - si.base_net_total freight, si.base_grand_total total,
			if(si.is_return = 0, si.base_grand_total - si.outstanding_amount, 0) paid, si.outstanding_amount outstanding,
			if(si.outstanding_amount > 0, greatest(datediff(%(today)s, si.due_date), 0), 0) overdue, si.debit_to
		from `tabSales Invoice` si where {cond} and {rng} order by si.posting_date desc, si.name desc limit 500""", vals, as_dict=True)
	return {"by_month": by_month, "customers": customers, "item_groups": item_groups, "aging": aging,
		"aging_buckets": buckets, "register": register}


def _uom_kind(uom):
	u = (uom or "").strip().lower()
	return {"gram": "Gram", "grams": "Gram", "g": "Gram", "nos": "Nos", "unit": "Nos", "lbs": "LBS", "lb": "LBS",
		"pound": "LBS", "grain": "Grain"}.get(u, uom or "")


def _sales_analysis(cfg, months, f):
	"""The workbook's Analysis sheet from submitted Sales Invoice items (net amount, transaction qty and UOM):
	monthly sales with revenue / qty / avg price per UOM, product line (income account) tables, strains / items,
	product line x month, customer x month and customers by UOM."""
	cond, vals = _si_cond(cfg, f)
	vals.update(start=months[0].start, end=months[-1].end)
	rows = frappe.db.sql(f"""select date_format(si.posting_date, '%%Y-%%m') ym, sii.income_account acc, si.customer,
			max(si.customer_name) customer_name, coalesce(nullif(sii.item_name, ''), sii.item_code) item, sii.uom,
			sum(sii.qty) qty, sum(sii.base_net_amount) amt
		from `tabSales Invoice Item` sii join `tabSales Invoice` si on si.name = sii.parent
		where {cond} and si.posting_date between %(start)s and %(end)s
		group by ym, acc, si.customer, item, sii.uom""", vals, as_dict=True)
	inv = dict(frappe.db.sql(f"""select date_format(si.posting_date, '%%Y-%%m') ym, count(*) from `tabSales Invoice` si
		where {cond} and si.posting_date between %(start)s and %(end)s and si.is_return = 0 group by ym""", vals))
	keys = [m.key for m in months]
	idx = {k: i for i, k in enumerate(keys)}
	n = len(keys)
	kinds = ("Gram", "Nos", "LBS", "Grain")

	def blank_uom():
		return {k: {"amt": 0.0, "qty": 0.0} for k in kinds}

	mon = [{"revenue": 0.0, "uom": blank_uom()} for _ in keys]
	pl, cust, strain = OrderedDict(), OrderedDict(), defaultdict(float)
	tier_items = set()
	names = {}
	for r in rows:
		i = idx.get(r.ym)
		if i is None:
			continue
		amt, qty, k = flt(r.amt), flt(r.qty), _uom_kind(r.uom)
		mon[i]["revenue"] += amt
		if k in kinds:
			mon[i]["uom"][k]["amt"] += amt
			mon[i]["uom"][k]["qty"] += qty
		for key, store in ((r.acc or _("No income account"), pl), (r.customer, cust)):
			e = store.setdefault(key, {"months": [0.0] * n, "uom": blank_uom()})
			e["months"][i] += amt
			if k in kinds:
				e["uom"][k]["amt"] += amt
				e["uom"][k]["qty"] += qty
		strain[r.item] += amt
		if (r.acc or "").startswith(("Tier ", "DISTALLATE", "DISTILLATE")):
			tier_items.add(r.item)
		names[r.customer] = r.customer_name or r.customer

	total = round(sum(m["revenue"] for m in mon), 2)
	cum, prev, by_month = 0.0, None, []
	for i, m in enumerate(months):
		x = mon[i]
		cum += x["revenue"]
		u = {k: {"amt": round(v["amt"], 2), "qty": round(v["qty"], 3), "avg": v["amt"] / v["qty"] if v["qty"] else 0.0}
			for k, v in x["uom"].items()}
		invoices = cint(inv.get(m.key))
		by_month.append({"label": m.label, "revenue": round(x["revenue"], 2), "invoices": invoices,
			"avg_invoice": x["revenue"] / invoices if invoices else 0.0,
			"mom": (x["revenue"] / prev - 1) if prev else None, "cumulative": round(cum, 2), "uom": u})
		prev = x["revenue"]
	tot_uom = {k: {"amt": sum(b["uom"][k]["amt"] for b in by_month), "qty": sum(b["uom"][k]["qty"] for b in by_month)} for k in kinds}
	for v in tot_uom.values():
		v["avg"] = v["amt"] / v["qty"] if v["qty"] else 0.0
	invoices = sum(b["invoices"] for b in by_month)

	def table(store, label_of):
		out = []
		for key, e in store.items():
			rev = round(sum(e["months"]), 2)
			g = {"amt": e["uom"]["Gram"]["amt"] + e["uom"]["Grain"]["amt"], "qty": e["uom"]["Gram"]["qty"] + e["uom"]["Grain"]["qty"]}
			row = {"key": key, "label": label_of(key), "revenue": rev, "share": rev / total if total else 0.0,
				"months": [round(v, 2) for v in e["months"]]}
			for name, v in (("grams", g), ("nos", e["uom"]["Nos"]), ("lbs", e["uom"]["LBS"])):
				row[name] = {"amt": round(v["amt"], 2), "qty": round(v["qty"], 3), "avg": v["amt"] / v["qty"] if v["qty"] else 0.0}
			out.append(row)
		out.sort(key=lambda x: -x["revenue"])
		return out

	strains = sorted(({"label": k, "revenue": round(v, 2), "share": v / total if total else 0.0} for k, v in strain.items()
		if abs(v) > 0.005), key=lambda x: -x["revenue"])
	return {"by_month": by_month, "total": {"revenue": total, "invoices": invoices, "avg_invoice": total / invoices if invoices else 0.0,
			"uom": tot_uom, "customers": len(cust)},
		"product_lines": table(pl, lambda k: k), "customers": table(cust, lambda k: k), "strains": strains,
		# as the workbook: Top 15 leaves out Tier 1/2/3 hash, distillate and the generic "General Item"
		"top15": [x for x in strains if x["label"] not in tier_items and "general item" not in (x["label"] or "").lower()][:15]}


# ----------------------------------------------------------------------------------------------------- inputs
def _inputs(report):
	if not frappe.db.exists("DocType", INPUT_DT):
		return []
	return frappe.get_all(INPUT_DT, filters={"report": report}, order_by="section asc, sort_order asc, creation asc",
		fields=["name", "section", "sort_order", "label", "unit", "ref", "v1", "v2", "v3", "v4", "v5", "v6",
			"date_from", "date_to", "notes", "modified", "modified_by"])


def _rate_rows(pl, inputs):
	"""MTM section 2: processing cost rates from the P&L (YTD) + typed adjustment / volume."""
	ytd = {r["key"]: r["ytd"] for g in pl["groups"].values() for r in g["rows"]}
	out = []
	for r in [i for i in inputs if i.section == "process"]:
		p = ytd.get(r.ref, 0.0)
		used = p + flt(r.v1)
		out.append({"name": r.name, "label": r.label, "account": r.ref, "pl": p, "adjustment": flt(r.v1), "used": round(used, 2),
			"volume": flt(r.v2), "unit": r.unit, "rate": round(used / flt(r.v2), 6) if flt(r.v2) else 0.0, "notes": r.notes})
	return out


def _sku_rows(inputs, rates):
	r42 = rates[0]["rate"] if rates else 0.0
	r43 = rates[1]["rate"] if len(rates) > 1 else 0.0
	out = []
	for r in [i for i in inputs if i.section == "sku"]:
		lab, dec = flt(r.v3) * r42, flt(r.v4) * r43
		out.append({"name": r.name, "label": r.label, "unit": r.unit, "material": flt(r.v1), "hardware": flt(r.v2),
			"lb_ff": flt(r.v3), "g_refined": flt(r.v4), "lab": lab, "decarb": dec,
			"cost": flt(r.v1) + flt(r.v2) + lab + dec, "notes": r.notes})
	return out


def _chain_rows(inputs, rates):
	r42 = rates[0]["rate"] if rates else 0.0
	out, prev = [], None
	for r in [i for i in inputs if i.section == "chain"]:
		unit_cost = prev if (r.ref == "chain" and prev is not None) else flt(r.v2)
		inp = flt(r.v1) * unit_cost + flt(r.v3)
		direct = flt(r.v1) * r42 if r.ref == "lab" else flt(r.v4)
		total = inp + direct
		prev = total / flt(r.v5) if flt(r.v5) else 0.0
		out.append({"name": r.name, "label": r.label, "input": r.unit, "qty": flt(r.v1), "unit_cost": unit_cost,
			"extra": flt(r.v3), "input_cost": round(inp, 2), "direct": round(direct, 2), "total": round(total, 2),
			"output": flt(r.v5), "out_cost": round(prev, 4), "ref": r.ref, "notes": r.notes, "raw_cost": flt(r.v2)})
	return out


# ----------------------------------------------------------------------------------------------------- MTM costing
def _costing(cfg, pl, months, f, inputs):
	rates = _rate_rows(pl, inputs)
	skus = _sku_rows(inputs, rates)
	sku_cost = {s["label"]: s["cost"] for s in skus}
	rows_by_key = {r["key"]: r for g in pl["groups"].values() for r in g["rows"]}
	ytd = lambda k: rows_by_key.get(k, {}).get("ytd", 0.0)
	opex_rows = [r for g in ("payroll", "dep", "indirect") for r in pl["groups"][g]["rows"]]
	total_opex = round(sum(r["ytd"] for r in opex_rows), 2)

	acct, shared = ytd("Accounting / Finance Fees - MTM"), ytd("Salaries & Wages - MTM")
	payroll = [("Staff salaries & payroll", round(pl["groups"]["payroll"]["ytd"] - acct - shared, 2)),
		("Accounting / finance fees", acct), ("Shared management cost", shared)]
	facility, taken = [], set(MTM_OVERHEAD_BOX)
	for k in MTM_FACILITY:
		if k == "g:dep":
			facility.append(("Depreciation & amortization", pl["groups"]["dep"]["ytd"]))
			taken.update(r["key"] for r in pl["groups"]["dep"]["rows"])
		else:
			facility.append((rows_by_key.get(k, {}).get("label", k.replace(" - MTM", "")), ytd(k)))
			taken.add(k)
	other = [(r["label"], r["ytd"]) for r in pl["groups"]["indirect"]["rows"] if r["key"] not in taken
		and r["key"] not in ("Accounting / Finance Fees - MTM", "Salaries & Wages - MTM")]
	other.sort(key=lambda x: -abs(x[1]))
	box = [(rows_by_key.get(k, {}).get("label", k), ytd(k)) for k in MTM_OVERHEAD_BOX]
	fixed_total = round(sum(v for _l, v in payroll + facility + other), 2)
	box_total = round(sum(v for _l, v in box), 2)

	# quantities sold (submitted SIs, product's own UOM), with typed overrides
	cond, vals = _si_cond(cfg, f)
	vals.update(start=months[0].start, end=months[-1].end, accs=tuple(p[2] for p in PRODUCTS))
	qrows = frappe.db.sql(f"""select sii.income_account acc, sii.stock_uom uom, sum(sii.stock_qty) q
		from `tabSales Invoice Item` sii join `tabSales Invoice` si on si.name = sii.parent
		where {cond} and si.posting_date between %(start)s and %(end)s and sii.income_account in %(accs)s
		group by sii.income_account, sii.stock_uom""", vals, as_dict=True)
	qty, other_uom = defaultdict(float), defaultdict(list)
	unit_of = {p[2]: p[1] for p in PRODUCTS}
	for r in qrows:
		if r.uom in UNIT_UOM[unit_of[r.acc]]:
			qty[r.acc] += flt(r.q)
		else:
			other_uom[r.acc].append(f"{flt(r.q, 2):g} {r.uom}")
	override = {i.ref: i for i in inputs if i.section == "qty"}

	products = []
	for label, unit, acc, sku in PRODUCTS:
		ov = override.get(label)
		q = flt(ov.v1) if ov and cint(ov.v2) else round(qty.get(acc, 0.0), 3)
		products.append({"label": label, "unit": unit, "account": acc, "sku": sku, "qty": q, "erp_qty": round(qty.get(acc, 0.0), 3),
			"override": bool(ov and cint(ov.v2)), "override_name": ov.name if ov else None,
			"other_uom": ", ".join(other_uom.get(acc, [])), "revenue": ytd(acc), "material": sku_cost.get(sku, 0.0)})
	revenue = sum(p["revenue"] for p in products)
	oh_rate = box_total / revenue if revenue else 0.0
	fx_rate = fixed_total / revenue if revenue else 0.0
	for p in products:
		asp = p["revenue"] / p["qty"] if p["qty"] else 0.0
		p.update(asp=asp, overhead=asp * oh_rate)
		p["variable"] = p["material"] + p["overhead"]
		p["total_variable"] = p["qty"] * p["variable"]
		p["fixed"] = asp * fx_rate
		p["breakeven"] = p["variable"] + p["fixed"]
		p["profit"] = asp - p["breakeven"]
		p["margin"] = p["profit"] / asp if asp else 0.0
	material = sum(p["qty"] * p["material"] for p in products)
	absorbed = sum(p["qty"] * p["overhead"] for p in products)
	absorbed_fx = sum(p["qty"] * p["fixed"] for p in products)
	contribution = revenue - material - absorbed
	cm_pct = contribution / revenue if revenue else 0.0
	summary = {"revenue": revenue, "material": -material, "overheads": -absorbed, "contribution": contribution,
		"fixed": -fixed_total, "profit": contribution - fixed_total, "breakeven_revenue": fixed_total / cm_pct if cm_pct > 0 else 0.0}
	return {
		"fixed": {"payroll": payroll, "facility": facility, "other": other, "total": fixed_total},
		"box": box, "box_total": box_total, "oh_rate": oh_rate, "fx_rate": fx_rate, "products": products,
		"total_revenue": revenue, "total_variable": sum(p["total_variable"] for p in products),
		"checks": {
			"fixed_plus_box_vs_opex": round(fixed_total + box_total - total_opex, 2),
			"overheads_absorbed": round(absorbed - box_total, 2) if all(p["qty"] for p in products if p["revenue"]) else None,
			"fixed_absorbed": round(absorbed_fx - fixed_total, 2) if all(p["qty"] for p in products if p["revenue"]) else None,
		},
		"summary": summary, "rates": rates, "skus": skus, "chain": _chain_rows(inputs, rates),
	}


# ----------------------------------------------------------------------------------------------------- TSBC harvest
def _harvest(cfg, pl, months, f, inputs, ar):
	harvests = [i for i in inputs if i.section == "harvest"]
	heads = [i for i in inputs if i.section == "harvest_cost"]
	slot = {1: "v1", 2: "v2", 3: "v3", 4: "v4", 5: "v5", 6: "v6"}
	hv = []
	for h in harvests:
		col = slot.get(cint(h.ref) or 1, "v1")
		hv.append({"name": h.name, "label": h.label, "lbs": flt(h.v1), "from": str(h.date_from or ""), "to": str(h.date_to or ""),
			"period": h.notes or "", "col": col, "costs": OrderedDict(), "pnl": OrderedDict()})
	total_lbs = sum(h["lbs"] for h in hv)
	rng_start, rng_end = getdate(months[0].start), getdate(months[-1].end)

	# variable cost per harvest: typed heads, grouped as the workbook
	head_cls = {}
	for cls, names in TSBC_HEAD_CLASS.items():
		for nme in names:
			head_cls[nme] = cls
	var_lines = OrderedDict((c, []) for c in list(TSBC_HEAD_CLASS) + ["From the P&L (harvest periods)"])
	for r in heads:
		cls = head_cls.get(r.label, "Other Costs")
		var_lines[cls].append({"label": r.label, "name": r.name, "values": [flt(r.get(h["col"])) for h in hv], "typed": 1})
	period_used = {}
	for label, accs in TSBC_PERIOD_ACCOUNTS.items():
		vals = []
		for h in hv:
			s, e = max(getdate(h["from"] or rng_start), rng_start), min(getdate(h["to"] or rng_end), rng_end)
			vals.append(round(_gl_sum(cfg["company"], accs, str(s), str(e), f), 2) if h["from"] and h["to"] else 0.0)
		var_lines["From the P&L (harvest periods)"].append({"label": label, "values": vals, "accounts": accs})
		period_used[label] = (accs, sum(vals))

	# fixed costs: P&L of the range (overheads in COGS + all operating expenses), allocated by LBS harvested
	period_accounts = {a for accs in TSBC_PERIOD_ACCOUNTS.values() for a in accs}
	fixed = []
	for r in _select(pl, TSBC_FIXED_COGS) + [r for g in ("admin", "util", "contractor", "farm_admin", "dep", "other", "payroll",
			"prof", "travel") for r in pl["groups"][g]["rows"]]:
		accs = set(r["accounts"])
		if accs & period_accounts:
			continue
		fixed.append({"label": r["label"], "ytd": r["ytd"]})
	for label, (accs, used) in period_used.items():
		rows = [r for g in pl["groups"].values() for r in g["rows"] if set(r["accounts"]) & set(accs)]
		left = round(sum(r["ytd"] for r in rows) - used, 2)
		if abs(left) > 0.005:
			fixed.append({"label": label.replace("(P&L, harvest period)", "- outside harvest periods"), "ytd": left})
	share = [h["lbs"] / total_lbs if total_lbs else 0.0 for h in hv]
	for x in fixed:
		x["values"] = [round(x["ytd"] * s, 2) for s in share]
	fixed_total = round(sum(x["ytd"] for x in fixed), 2)

	collected = round(sum(ar["paid"]), 2)
	revenue = [round(collected * s, 2) for s in share]
	var_tot = [round(sum(l["values"][i] for c in var_lines.values() for l in c), 2) for i in range(len(hv))]
	fix_tot = [round(fixed_total * s, 2) for s in share]
	gross = [round(r - v, 2) for r, v in zip(revenue, var_tot)]
	net = [round(g - x, 2) for g, x in zip(gross, fix_tot)]

	# selling price per lb: fresh frozen invoiced in the range / LBS sold
	cond, vals = _si_cond(cfg, f)
	vals.update(start=months[0].start, end=months[-1].end)
	sold = frappe.db.sql(f"""select sum(sii.stock_qty) q, sum(sii.base_net_amount) amt
		from `tabSales Invoice Item` sii join `tabSales Invoice` si on si.name = sii.parent
		where {cond} and si.posting_date between %(start)s and %(end)s and sii.stock_uom = 'LBS'""", vals, as_dict=True)[0]
	asp = flt(sold.amt) / flt(sold.q) if flt(sold.q) else 0.0
	sp = []
	for i, h in enumerate(hv):
		lbs = h["lbs"]
		v_lb = var_tot[i] / lbs if lbs else 0.0
		f_lb = fix_tot[i] / lbs if lbs else 0.0
		sp.append({"label": h["label"], "period": h["period"], "lbs": lbs, "variable": var_tot[i], "variable_lb": v_lb,
			"fixed": fix_tot[i], "fixed_lb": f_lb, "cost_lb": v_lb + f_lb, "asp": asp, "margin_lb": asp - v_lb - f_lb,
			"margin_pct": (asp - v_lb - f_lb) / asp if asp else 0.0,
			"heads": [{"label": l["label"], "total": l["values"][i], "per_lb": l["values"][i] / lbs if lbs else 0.0}
				for c in var_lines.values() for l in c]})
	w_cost = sum(x["variable"] for x in sp) / total_lbs if total_lbs else 0.0
	return {"harvests": [{k: h[k] for k in ("name", "label", "lbs", "from", "to", "period", "col")} for h in hv],
		"var_lines": [{"cls": c, "lines": l} for c, l in var_lines.items() if l], "var_total": var_tot,
		"fixed": fixed, "fixed_total": fixed_total, "fixed_alloc": fix_tot, "share": share, "revenue": revenue,
		"collected": collected, "gross": gross, "net": net, "sp": sp, "asp": asp, "lbs_sold": flt(sold.q),
		"ff_revenue": flt(sold.amt), "weighted_variable_lb": w_cost, "total_lbs": total_lbs}


# ----------------------------------------------------------------------------------------------------- entry points
def _stamp():
	parts = [frappe.db.sql(f"select max(modified) from `tab{dt}`")[0][0] for dt in
		("GL Entry", "Sales Invoice", "Payment Ledger Entry", INPUT_DT) if frappe.db.exists("DocType", dt)]
	return "|".join(str(p) for p in parts)


def build(f):
	cfg = CONFIGS[f.report]
	months = _months(f.from_month, f.to_month)
	pl = _pl(cfg, months, f)
	ar = _ar(cfg, pl, months, f)
	inputs = _inputs(cfg["key"])
	out = {
		"report": cfg["key"], "company": cfg["company"], "title": cfg["title"], "months": months,
		"filters": {k: f.get(k) for k in ("exclude_ic", "cost_center", "customer", "customer_group", "item_group", "compare")},
		"ic_accounts": cfg["ic_accounts"],
		"pl": {"sections": pl["sections"], "lines": pl["lines"], "ratios": cfg["ratios"], "extras": pl["extras"]},
		"ar": ar, "notes": _notes(cfg, pl, months), "analysis": _analysis(cfg, months, f),
		"sales": _sales_analysis(cfg, months, f) if cfg["key"] == "MTM" else None,
		"checks": {"erp_np": pl["erp_np"], "np": round(sum(pl["lines"]["np"]), 2),
			"np_diff": round(sum(pl["lines"]["np"]) - pl["erp_np"], 2), "missing": pl["missing"], "extras": pl["extras"],
			"ar": _ar_check(cfg)},
		"can_edit": bool(EDIT_ROLES & set(frappe.get_roles())),
	}
	if f.compare:
		n = len(months)
		prev = _months(add_months(getdate(months[0].start), -n), add_months(getdate(months[0].start), -1))
		ppl = _pl(cfg, prev, f)
		pv = {r["key"]: r["ytd"] for g in ppl["groups"].values() for r in g["rows"]}
		pv.update({"g:" + k: g["ytd"] for k, g in ppl["groups"].items()})
		pv.update({"s:" + s["key"]: s["ytd"] for s in ppl["sections"]})
		pv.update({"l:" + k: round(sum(v), 2) for k, v in ppl["lines"].items()})
		out["prev"] = {"label": f"{prev[0].label} - {prev[-1].label}", "values": pv}
	if cfg["key"] == "MTM":
		out["costing"] = _costing(cfg, pl, months, f, inputs)
	else:
		out["harvest"] = _harvest(cfg, pl, months, f, inputs, ar)
		out["inputs"] = [dict(i) for i in inputs]
	return out


@frappe.whitelist()
def get_data(report="MTM", from_month=None, to_month=None, exclude_ic=0, cost_center=None, customer=None,
		customer_group=None, item_group=None, compare=0, nocache=0):
	_check()
	f = _f(report=report, from_month=from_month, to_month=to_month, exclude_ic=exclude_ic, cost_center=cost_center,
		customer=customer, customer_group=customer_group, item_group=item_group, compare=compare)
	if not f.from_month or not f.to_month:
		frappe.throw(_("From and To month are required."))
	key = "mgmt_reports:v3:" + hashlib.md5(json.dumps([f, _stamp()], sort_keys=True, default=str).encode()).hexdigest()
	if not cint(nocache):
		hit = frappe.cache().get_value(key)
		if hit:
			hit["cached"] = 1
			return hit
	out = build(f)
	out["built_at"] = frappe.utils.now()
	frappe.cache().set_value(key, out, expires_in_sec=6 * 3600)
	return out


# ----------------------------------------------------------------------------------------------------- input editing
EDITABLE = {"label", "unit", "ref", "v1", "v2", "v3", "v4", "v5", "v6", "date_from", "date_to", "notes", "sort_order"}


@frappe.whitelist()
def save_input(name, field, value):
	_check(edit=True)
	if field not in EDITABLE:
		frappe.throw(_("Field {0} cannot be edited here.").format(field))
	doc = frappe.get_doc(INPUT_DT, name)
	if field.startswith("v") or field == "sort_order":
		value = flt(value, 9)
	doc.set(field, value or (0 if field.startswith("v") else None))
	doc.save()
	return {"name": doc.name, "modified": str(doc.modified)}


@frappe.whitelist()
def save_qty_override(product, qty=None, use=0):
	"""MTM costing: typed quantity sold for a product (use=0 goes back to the ERP quantity)."""
	_check(edit=True)
	if product not in {p[0] for p in PRODUCTS}:
		frappe.throw(_("Unknown product {0}").format(product))
	name = frappe.db.get_value(INPUT_DT, {"report": "MTM", "section": "qty", "ref": product})
	doc = frappe.get_doc(INPUT_DT, name) if name else frappe.get_doc({"doctype": INPUT_DT, "report": "MTM", "section": "qty",
		"ref": product, "label": product})
	doc.v1, doc.v2 = flt(qty, 6), cint(use)
	doc.save()
	return doc.name


@frappe.whitelist()
def add_input(report, section, label):
	_check(edit=True)
	if section not in ("sku", "harvest_cost", "harvest", "chain", "process"):
		frappe.throw(_("Rows cannot be added to {0}.").format(section))
	last = frappe.db.sql(f"select max(sort_order) from `tab{INPUT_DT}` where report = %s and section = %s", (report, section))[0][0]
	doc = frappe.get_doc({"doctype": INPUT_DT, "report": report, "section": section, "label": label,
		"sort_order": cint(last) + 1})
	if section == "harvest":
		used = {cint(x) for x in frappe.get_all(INPUT_DT, filters={"report": report, "section": "harvest"}, pluck="ref")}
		free = [i for i in range(1, 7) if i not in used]
		if not free:
			frappe.throw(_("Up to 6 harvests can be tracked."))
		doc.ref = str(free[0])
	doc.insert()
	return doc.name


@frappe.whitelist()
def delete_input(name):
	_check(edit=True)
	frappe.delete_doc(INPUT_DT, name)
	return "ok"


@frappe.whitelist()
def get_audit(report="MTM", limit=200):
	_check()
	names = {d.name: d for d in frappe.get_all(INPUT_DT, filters={"report": report}, fields=["name", "label", "section"])}
	if not names:
		return []
	versions = frappe.get_all("Version", filters={"ref_doctype": INPUT_DT, "docname": ["in", list(names)]},
		fields=["docname", "data", "owner", "creation"], order_by="creation desc", limit=cint(limit))
	out = []
	for v in versions:
		try:
			changed = (json.loads(v.data) or {}).get("changed") or []
		except Exception:
			changed = []
		d = names.get(v.docname)
		for fld, old, new in changed:
			if fld in ("modified",):
				continue
			out.append({"when": str(v.creation), "user": v.owner, "row": d.label if d else v.docname,
				"section": d.section if d else "", "field": fld, "old": old, "new": new})
	return out


# ----------------------------------------------------------------------------------------------------- seed (workbook figures)
SEED = {
	"MTM": {
		"sku": [
			("Fresh Frozen - SHO", "lb", 20.8012, 0, 0, 0, "Bought from TSBC Ranch"),
			("Fresh Frozen - BHO", "lb", 19.699, 0, 0, 0, "Bought from TSBC Ranch"),
			("Fresh Frozen Untested", "lb", 19.4201, 0, 0, 0, "Bought from TSBC Ranch"),
			("Fresh Frozen - To Be Determined", "lb", 19.9789, 0, 0, 0, "Bought from TSBC Ranch"),
			("Bubble Hash", "g", 1.5474, 0, 0, 0, "Fresh frozen washed, about 13.8 g per lb"),
			("Raw Rosin", "g", 2.1085, 0, 0, 0, "Bubble hash pressed, 73% yield"),
			("Tier 1", "g", 3.0738, 0, 0, 2.5e-05, "In-house graded rosin + rosin straight from fresh frozen + 7,000 g bought (Leef) + Primes relabelled + Motley Terpz stock (15,351 g @ $3.83)"),
			("Tier 2", "g", 3.1918, 0, 0, 0, "In-house graded rosin + rosin straight from fresh frozen + Bloom + Motley Terpz stock (14,876 g @ $6.32)"),
			("Tier 3", "g", 4.5803, 0, 0, 0, "In-house graded rosin + Primes relabelled as Tier 3 + Motley Terpz stock (8,695 g @ $6.98)"),
			("Food Grade", "g", 2.8586, 0, 9e-06, 0.011892, "Bought from Motley Terpz ($2/g) + graded rosin + downgraded tiers + Motley Terpz stock (3,465 g)"),
			("Liquid Live Resin", "g", 1.8402, 0, 0.063246, 0, "Fresh frozen extracted by an outside lab (fee per lb, section 2) + bought from Motley Terpz"),
			("Primes", "g", 5.0191, 0, 0, 0, "Bought from Motley Terpz + Tier 1 relabelled + Motley Terpz stock (5,144 g @ $5.89)"),
			("Subprimes", "g", 5.5658, 0, 0, 0.000491, "Bought from Motley Terpz + Motley Terpz stock (4,411 g @ $7.58)"),
			("VRR", "g", 5.277, 0, 0.000481, 0.582451, "Primes, Subprimes and tier oil refined/decarbed (decarb loss, section 2) + Motley Terpz stock (7,898 g)"),
			("Distillate", "g", 0.7418, 0, 0, 0, "Bought (People's, Motley Terpz)"),
			("Full Spec", "g", 5.2261, 0, 0, 0, "Bought + blended from Primes/Subprimes"),
			("BHO", "g", 2.2739, 0, 0, 0, "Bought"),
			("0.5g O2 Vape", "unit", 3.3206, 3.8899, 9.1e-05, 0.111043, "Hardware + about 0.6 g oil (VRR, Subprimes, Primes)"),
			("1g O2 Vapes", "unit", 4.6438, 3.9483, 0.007399, 0.389812, "Hardware + about 1 g oil (VRR, live resin)"),
			("1g Jarred Rosin", "unit", 4.4849, 3.9483, 1.4e-05, 0.016805, "Jar + about 1 g oil (Primes, tiers)"),
			("Gummies", "unit", 0.0203, 0, 0, 0, "Food grade / distillate per gummy (confectionery is in the overheads)"),
			("Hardware Inventory", "unit", 0, 3.9483, 0, 0, "Bought (Sticker Plug LA, O2 Vapes, iKRUSHER)"),
			("LLR Tier 1", "g", 3.7561, 0, 0, 0, "Motley Terpz stock added by stock reconciliation"),
			("LLR Tier 2", "g", 2.6803, 0, 0, 0, "Motley Terpz stock added by stock reconciliation"),
			("LLR Tier 3", "g", 3.7855, 0, 0, 0, "Motley Terpz stock added by stock reconciliation"),
			("VRR Tier 1", "g", 5.2716, 0, 0, 0.092955, "Tier oil refined + Motley Terpz stock"),
			("VRR Tier 2", "g", 2.659, 0, 0, 0.008476, "Graded rosin + Motley Terpz stock"),
			("Trim", "lb", 25, 0, 0, 0, "Nothing bought or made in Jun - Nov; ERP stock value"),
			("Diamonds", "g", 1.9, 0, 0, 0, "Nothing bought or made in Jun - Nov; ERP stock value"),
			("Flower Bigs", "lb", 170, 0, 0, 0, "Nothing bought or made in Jun - Nov; ERP stock value"),
			("Flower Smalls", "lb", 150, 0, 0, 0, "Nothing bought or made in Jun - Nov; ERP stock value"),
		],
		"process": [
			("Lab Expenses - outside fresh frozen processing (P&L 'Others')", "lb fresh frozen extracted", "Lab Expenses - Expense - MTM",
				-58772, 7408.4, "Adjustment: the Buddies Brand invoice (ACC-PINV-2026-00694-1, $58,772)"),
			("VRR / Decarb Loss (P&L 'Others')", "g refined into VRR", "VRR/Decarb Loss - MTM", 0, 13668.5, ""),
		],
		"chain": [
			("Wash", "Fresh frozen (+ 2,037 g bubble hash bought for $11,711)", "", 11095.44, 20.2723, 11710.8, 0, 155215.39),
			("Press", "Bubble hash", "chain", 139011.39, 0, 0, 0, 101945.29),
			("Grade", "Raw rosin", "chain", 65043.29, 0, 0, 0, 64828.29),
			("Extraction", "Fresh frozen (outside lab)", "lab", 7408.4, 19.4172, 0, 0, 97293),
		],
	},
	"TSBC": {
		"harvest": [
			("Harvest 4", "1", 3942, "2026-04-01", "2026-05-31", "1st Apr - 31 May"),
			("Harvest 6", "2", 30246, "2026-06-01", "2026-06-30", "1st Jun - 30 Jun"),
			("Harvest 10", "3", 96068.68, "2026-07-01", "2026-11-20", "1st Jul - 20th Nov"),
		],
		"harvest_cost": [
			("Consumable - COGS - TSBC", 1157.42, 8880.58, 19899.85),
			("Cultivation Supplies / Nutrients - TSBC", 8913, 0, 0),
			("Farm Labor", 90540, 24417, 39726.7),
			("Farm Rent - TSBC", 14392.8, 17990.8, 46984.58),
			("Farm Supplies - TSBC", 7092, 14906, 6787.02),
			("Ground Prep / Irrigation - TSBC", 1893.29, 16384.98, 21134),
			("Harvest Labor - TSBC", 0, 205110, 467346.82),
			("Harvest Materials- TSBC", 1729.55, 13270.45, 42270.22),
			("Pesticides and fertilizers", 0, 0, 28052.69),
			("Processing / Trimming - TSBC", 0, 7720, 15440.7),
			("Seed/ Clone - COGS - TSBC", 0, 0, 0),
			("Spraying - TSBC", 1325, 0, 0),
			("Truck Rental", 0, 0, 3000),
		],
	},
}


def seed_inputs():
	"""Load the workbook's typed figures once (rows that already exist are left alone)."""
	made = 0

	def mk(**kw):
		nonlocal made
		if frappe.db.exists(INPUT_DT, {"report": kw["report"], "section": kw["section"], "label": kw["label"]}):
			return
		frappe.get_doc({"doctype": INPUT_DT, **kw}).insert(ignore_permissions=True)
		made += 1

	for i, (label, unit, mat, hw, lb, g, how) in enumerate(SEED["MTM"]["sku"], 1):
		mk(report="MTM", section="sku", sort_order=i, label=label, unit=unit, v1=mat, v2=hw, v3=lb, v4=g, notes=how)
	for i, (label, unit, acc, adj, vol, note) in enumerate(SEED["MTM"]["process"], 1):
		mk(report="MTM", section="process", sort_order=i, label=label, unit=unit, ref=acc, v1=adj, v2=vol, notes=note)
	for i, (label, inp, ref, q, c, extra, direct, out) in enumerate(SEED["MTM"]["chain"], 1):
		mk(report="MTM", section="chain", sort_order=i, label=label, unit=inp, ref=ref, v1=q, v2=c, v3=extra, v4=direct, v5=out)
	for i, (label, col, lbs, d1, d2, period) in enumerate(SEED["TSBC"]["harvest"], 1):
		mk(report="TSBC", section="harvest", sort_order=i, label=label, ref=col, v1=lbs, date_from=d1, date_to=d2, notes=period)
	for i, (label, a, b, c) in enumerate(SEED["TSBC"]["harvest_cost"], 1):
		mk(report="TSBC", section="harvest_cost", sort_order=i, label=label, v1=a, v2=b, v3=c)
	frappe.db.commit()
	return made


# ----------------------------------------------------------------------------------------------------- Excel export
@frappe.whitelist()
def export_xlsx(report="MTM", from_month=None, to_month=None, exclude_ic=0, cost_center=None, customer=None,
		customer_group=None, item_group=None, compare=0, notes_month=None):
	_check()
	from io import BytesIO

	from openpyxl import Workbook
	from openpyxl.styles import Font, PatternFill

	f = _f(report=report, from_month=from_month, to_month=to_month, exclude_ic=exclude_ic, cost_center=cost_center,
		customer=customer, customer_group=customer_group, item_group=item_group, compare=compare)
	d = build(f)
	months = d["months"]
	mi = next((i for i, m in enumerate(months) if m.label == notes_month), len(months) - 1)
	wb = Workbook()
	bold, head_fill = Font(bold=True), PatternFill("solid", fgColor="1F3A5F")
	white = Font(bold=True, color="FFFFFF")

	def sheet(title, first=False):
		ws = wb.active if first else wb.create_sheet()
		ws.title = title[:31]
		ws.column_dimensions["A"].width = 44
		return ws

	def put(ws, row, b=False, head=False):
		ws.append([None if v is None else (round(v, 4) if isinstance(v, float) else v) for v in row])
		if b or head:
			for c in ws[ws.max_row]:
				c.font = white if head else bold
				if head:
					c.fill = head_fill

	period = f"{months[0].label} - {months[-1].label}"
	ws = sheet(f"P&L {d['report']}", True)
	put(ws, [d["title"], "Income Statement", period], b=True)
	put(ws, ["", *[m.label for m in months], "YTD"], head=True)
	for s in d["pl"]["sections"]:
		put(ws, [s["title"]], b=True)
		for g in s["groups"]:
			put(ws, [g["label"], *g["values"], g["ytd"]], b=True)
			for r in g["rows"]:
				put(ws, ["   " + r["label"] + (" *" if r.get("extra") else ""), *r["values"], r["ytd"]])
		put(ws, [s["total_label"], *s["values"], s["ytd"]], b=True)
		if s["key"] == "cogs":
			put(ws, ["Gross Profit / (Loss)", *d["pl"]["lines"]["gp"], sum(d["pl"]["lines"]["gp"])], b=True)
	put(ws, ["Net Profit", *d["pl"]["lines"]["np"], sum(d["pl"]["lines"]["np"])], b=True)
	ar = d["ar"]
	put(ws, [])
	put(ws, [ar["labels"]["paid"], *ar["paid"], sum(ar["paid"])])
	put(ws, [ar["labels"]["out"], *ar["out"], sum(ar["out"])])
	put(ws, [ar["labels"]["pct"], *ar["pct"], ar["ytd_pct"]])
	put(ws, ["* ERP account not in the workbook layout"])

	ws = sheet(f"Notes {d['report']}")
	nt = d["notes"]
	put(ws, [d["title"], "Year to date", months[mi].label], head=True)
	for s in nt["summary"]:
		put(ws, [s["label"] + (f"  {s['note']}" if s["note"] else ""), s["ytd"], s["values"][mi]], b=s["kind"] != "item")
	put(ws, ["Check: net profit agrees to P&L", nt["check_ytd"], nt["check"][mi]])
	for x in nt["notes"]:
		put(ws, [])
		put(ws, [f"{x['no']}. {x['title']}", "Year to date", months[mi].label], head=True)
		for p in x["parts"]:
			put(ws, [p["sub"]], b=True)
			for b in p["blocks"]:
				if b["head"]:
					put(ws, ["  " + b["head"]], b=True)
				for r in b["rows"]:
					put(ws, ["    " + r["label"], r["ytd"], r["values"][mi]])
			put(ws, ["", p["ytd"], p["total"][mi]], b=True)

	an = d["analysis"]
	ws = sheet("Analysis")
	put(ws, ["Month", "Invoices", "Net sales", "Returns", "Billed", "Paid", "Outstanding"], head=True)
	for r in an["by_month"]:
		put(ws, [r.ym, r.invoices, r.sales, r.returns, r.billed, r.paid, r.outstanding])
	put(ws, [])
	put(ws, ["Customer", "Group", "Invoices", "Net sales", "Billed", "Paid", "Outstanding", "Last invoice"], head=True)
	for r in an["customers"]:
		put(ws, [r.customer_name or r.customer, r.customer_group, r.invoices, r.net, r.billed, r.paid, r.outstanding, str(r.last_date)])
	put(ws, [])
	put(ws, ["Item group", "UOM", "Qty", "Net amount", "Avg rate"], head=True)
	for r in an["item_groups"]:
		put(ws, [r.item_group, r.stock_uom, r.qty, r.amount, r.rate])
	put(ws, [])
	put(ws, ["Customer", *an["aging_buckets"], "Total"], head=True)
	for r in an["aging"]:
		put(ws, [r["customer"], *[r[b] for b in an["aging_buckets"]], r["total"]])
	ws = sheet("Sales Invoices")
	put(ws, ["Invoice", "Posting date", "Customer", "Status", "Due date", "Return against", "Net", "Taxes/Freight", "Total",
		"Paid", "Outstanding", "Days overdue", "Receivable account"], head=True)
	for r in an["register"]:
		put(ws, [r.name, str(r.posting_date), r.customer, r.status, str(r.due_date or ""), r.return_against, r.net, r.freight,
			r.total, r.paid, r.outstanding, r.overdue, r.debit_to])

	if d["report"] == "MTM":
		c = d["costing"]
		ws = sheet("Costing & Break-even")
		put(ws, ["1. Fixed costs (from P&L MTM)", "YTD ($)", "% of total"], head=True)
		for title, key in (("Payroll & management", "payroll"), ("Facility & set-up", "facility"), ("Other fixed expenses", "other")):
			put(ws, [title], b=True)
			for l, v in c["fixed"][key]:
				put(ws, ["   " + l, v, v / c["fixed"]["total"] if c["fixed"]["total"] else 0])
		put(ws, ["Total fixed costs", c["fixed"]["total"], 1], b=True)
		put(ws, ["Overheads absorbed into product cost", c["box_total"]], b=True)
		for l, v in c["box"]:
			put(ws, ["   " + l, v])
		put(ws, [])
		put(ws, ["Product", "Unit", "Qty sold", "Revenue", "Avg selling price", "Material & direct", "Overhead absorbed",
			"Variable cost", "Total variable", "Fixed cost / unit", "Break-even price", "Profit / unit", "Margin %"], head=True)
		for p in c["products"]:
			put(ws, [p["label"], p["unit"], p["qty"], p["revenue"], p["asp"], p["material"], p["overhead"], p["variable"],
				p["total_variable"], p["fixed"], p["breakeven"], p["profit"], p["margin"]])
		put(ws, [])
		for k, l in (("revenue", "Revenue"), ("material", "Less: material & direct costs"), ("overheads", "Less: overheads absorbed"),
				("contribution", "Contribution margin"), ("fixed", "Less: fixed costs"), ("profit", "Profit / (loss)"),
				("breakeven_revenue", "Break-even revenue")):
			put(ws, [l, c["summary"][k]], b=k in ("contribution", "profit"))
		ws = sheet("Variable Cost Report")
		put(ws, ["SKU", "Unit", "Material", "Hardware", "Outside lab", "Decarb loss", "Material & direct cost", "How it is made",
			"lb FF / unit", "g refined / unit"], head=True)
		for s in c["skus"]:
			put(ws, [s["label"], s["unit"], s["material"], s["hardware"], s["lab"], s["decarb"], s["cost"], s["notes"], s["lb_ff"], s["g_refined"]])
		put(ws, [])
		put(ws, ["Direct processing cost", "P&L YTD", "Adjustment", "Used", "Volume", "Unit", "Rate"], head=True)
		for r in c["rates"]:
			put(ws, [r["label"], r["pl"], r["adjustment"], r["used"], r["volume"], r["unit"], r["rate"]])
		put(ws, [])
		put(ws, ["Step", "Input", "Input qty", "Input cost / unit", "Input cost", "Direct cost", "Total cost", "Output qty", "Cost / output"], head=True)
		for r in c["chain"]:
			put(ws, [r["label"], r["input"], r["qty"], r["unit_cost"], r["input_cost"], r["direct"], r["total"], r["output"], r["out_cost"]])
	else:
		h = d["harvest"]
		hv = h["harvests"]
		ws = sheet("SP and Cost Analysis")
		put(ws, ["Harvest", "Period", "LBS harvested", "Variable cost", "Variable / lb", "Fixed allocated", "Fixed / lb",
			"Break-even S.P / lb", "Avg selling price / lb", "Margin / lb", "Margin %"], head=True)
		for s in h["sp"]:
			put(ws, [s["label"], s["period"], s["lbs"], s["variable"], s["variable_lb"], s["fixed"], s["fixed_lb"], s["cost_lb"],
				s["asp"], s["margin_lb"], s["margin_pct"]])
		tl = h["total_lbs"]
		av, af = (sum(h["var_total"]) / tl, h["fixed_total"] / tl) if tl else (0.0, 0.0)
		put(ws, [f"Average for {len(h['sp'])} harvests", "", tl, sum(h["var_total"]), av, h["fixed_total"], af, av + af,
			h["asp"], h["asp"] - av - af, (h["asp"] - av - af) / h["asp"] if h["asp"] else 0.0], b=True)
		ws = sheet("Harvest wise P&L")
		put(ws, ["", "YTD", *[x["label"] for x in hv]], head=True)
		put(ws, ["Revenue (collected, allocated by LBS)", h["collected"], *h["revenue"]], b=True)
		for c in h["var_lines"]:
			put(ws, [c["cls"]], b=True)
			for l in c["lines"]:
				put(ws, ["   " + l["label"], sum(l["values"]), *l["values"]])
		put(ws, ["Total variable cost", sum(h["var_total"]), *h["var_total"]], b=True)
		put(ws, ["Gross profit", sum(h["gross"]), *h["gross"]], b=True)
		put(ws, ["Fixed costs (allocated by LBS)"], b=True)
		for x in h["fixed"]:
			put(ws, ["   " + x["label"], x["ytd"], *x["values"]])
		put(ws, ["Total fixed costs", h["fixed_total"], *h["fixed_alloc"]], b=True)
		put(ws, ["Net profit", sum(h["net"]), *h["net"]], b=True)
		ws = sheet("Variable Cost")
		put(ws, ["Cost head", *[f"{x['label']} total" for x in hv]], head=True)
		for i in [x for x in d["inputs"] if x["section"] == "harvest_cost"]:
			put(ws, [i["label"], *[flt(i.get(x["col"])) for x in hv]])
		put(ws, ["LBS harvested", *[x["lbs"] for x in hv]], b=True)

	bio = BytesIO()
	wb.save(bio)
	frappe.response.filename = f"{d['report']} Management Reports {months[0].key} to {months[-1].key}.xlsx"
	frappe.response.filecontent = bio.getvalue()
	frappe.response.type = "binary"
