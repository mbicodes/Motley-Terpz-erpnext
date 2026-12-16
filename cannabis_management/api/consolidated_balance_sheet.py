"""Consolidated Balance Sheet page (/app/consolidated-balance-sheet): MTM + Motley Terpz + TSBC.

Rebuilds the finance team's "Balance Sheet All Companies" workbook from the GL instead of three exported working tabs:
- each consolidated line is the same account summed over the three companies (debit balance at each month end);
- petty cash is netted per person: a positive net is "Petty Cash - <person>" (asset), a negative one
  "Employee Payable - <person>" (liability), as the workbook shows Jamie / Natalie / Leo;
- inter-company receivables / payables are eliminated; what does not cancel, and the stock liability / tax accounts the
  workbook nets into it, lands in Temporary Opening (the workbook's balancing line), so the sheet still balances;
- Provisional Profit / Loss is the P&L of all three companies to the month end.
"""
import re
from collections import OrderedDict, defaultdict

import frappe
from frappe import _
from frappe.utils import add_months, cint, flt, get_first_day, get_last_day, getdate, nowdate

COMPANIES = ("TSBC Ranch", "Motley Terpz", "Master Touch Manufacturing")
VIEW_ROLES = {"System Manager", "Accounts Manager", "Accounts User"}

# (row key, label) in the workbook's order; dynamic rows (banks, petty cash, IC, extras) are added after these
ORDER = {
	"ar": [("debtors", "Debtors"), ("accrued", "Accrued Income")],
	"adv": [("adv_agent", "Advance to Real Estate Agent"), ("rent_deposit", "Rent Deposit")],
	"bank": [],
	"cash": [("cash", "Cash"), ("crypto", "Matt's Crypto Account")],
	"inv": [("inventory", "Inventory"), ("wip", "Work In Progress")],
	"lic": [("licenses", "Licenses and Dues")],
	"prepay": [("prepay_ins", "Prepayment - Insurance")],
	"fixed": [("fa_elec", "Electronic Equipments"), ("fa_lab", "Lab Equipment"), ("fa_mach", "Machinery & Equipment"),
		("fa_setup", "Lab Set-Up"), ("fa_office", "Office Equipments")],
	"temp": [("exp_clearing", "Expense Clearing Account"), ("big_oil", "Big Oil Expense Include in Valuation"),
		("bloom", "Bloom Expenses Included In Valuation"), ("copack", "Co-Packing"),
		("leef", "Leef Expense Included in Valuation"), ("consumable", "Consumable Expense Included in valuation"),
		("electricity", "Electricity Expense Included in Valuation"), ("rent_incl", "Rent Expense Included in valuation"),
		("nature_lab", "Nature Lab Expenses Included In Valuation"), ("stock_adj", "Stock Adjustment"),
		("temp_opening", "Temporary Opening")],
	"ap": [("creditors", "Creditors"), ("emp_nikki", "Employee Payable - Nikki"), ("payroll", "Payroll Payable")],
	"loans": [],
	"equity": [("owner_equity", "Owner's Equity"), ("drawings", "Owner's Drawings"), ("pl", "Provisional Profit / Loss (Credit)")],
}
GROUPS = OrderedDict([
	("ar", ("asset", "current", "Accounts Receivable")),
	("adv", ("asset", "current", "Advances and Prepayments")),
	("bank", ("asset", "current", "Bank Accounts")),
	("cash", ("asset", "current", "Cash In Hand")),
	("inv", ("asset", "current", "Inventory")),
	("lic", ("asset", "current", "Licenses and Dues")),
	("prepay", ("asset", "current", "Prepayment")),
	("fixed", ("asset", "fixed", "Fixed Assets")),
	("temp", ("asset", "fixed", "Temporary Accounts")),
	("ap", ("liability", "current", "Accounts Payable")),
	("loans", ("liability", "current", "Loans (Liabilities)")),
	("equity", ("equity", "equity", "Total Equity (Credit)")),
])
TEMP_KEYS = [
	("expense clearing", "exp_clearing"), ("big oil", "big_oil"), ("bloom", "bloom"), ("co-packing", "copack"),
	("leef", "leef"), ("consumable expense", "consumable"), ("electricity expense", "electricity"),
	("rent expense included", "rent_incl"), ("nature lab", "nature_lab"), ("stock adjustment", "stock_adj"),
	("temporary opening", "temp_opening"),
]
FIXED_KEYS = [("electronic", "fa_elec"), ("lab equipment", "fa_lab"), ("machiner", "fa_mach"), ("lab set", "fa_setup"),
	("office", "fa_office")]


def _check():
	if not VIEW_ROLES & set(frappe.get_roles()):
		frappe.throw(_("Not permitted."), frappe.PermissionError)


def _clean(name):
	return re.sub(r"^\d+\s*-\s*", "", (name or "").strip())


def _is_ic(n):
	return n.startswith("ic ") or "inter-company" in n or "inter company" in n


PERSON = re.compile(r"(?:company |personal )?petty ca(?:s)?h[\s\-]*", re.I)


def _person(name):
	rest = PERSON.sub("", name).strip(" -")
	rest = rest.split(" - ")[0].strip()
	key = rest.lower()
	key = {"nikkie": "nikki"}.get(key, key)
	return key, key.title()


def _classify(a):
	"""-> (kind, key, label). kind: row (fixed group row), dyn (dynamic row in a group), petty, ic, residual, pl, skip."""
	n = _clean(a.account_name).lower()
	label = _clean(a.account_name)
	if a.root_type in ("Income", "Expense"):
		return "pl", "pl", None
	if a.root_type == "Asset":
		if _is_ic(n):
			return "ic", "ar", label
		if a.account_type == "Receivable" or n.startswith("debtors"):
			return "row", "debtors", None
		if "accrued income" in n or n == "other receivables":
			return "row", "accrued", None
		if "advance to real estate" in n:
			return "row", "adv_agent", None
		if "rent deposit" in n:
			return "row", "rent_deposit", None
		if a.account_type == "Bank" or n.startswith("bank"):
			num = re.sub(r"^bank\s*-?\s*", "", n).strip()
			return "dyn", ("bank", "bank_" + num), "Bank - " + num
		if n == "cash":
			return "row", "cash", None
		if "crypto" in n:
			return "row", "crypto", None
		if "petty ca" in n:
			return "petty", _person(label), None
		if "licen" in n:
			return "row", "licenses", None
		if "prepayment" in n:
			return "row", "prepay_ins", None
		for word, key in TEMP_KEYS:
			if word in n:
				return "row", key, None
		parent = (a.parent_account or "").lower()
		if a.account_type == "Fixed Asset" or parent.startswith("fixed assets"):
			for word, key in FIXED_KEYS:
				if word in n:
					return "row", key, None
			return "dyn", ("fixed", "fa_" + n), label
		if "wip" in n or "work in progress" in n or "work in progress" in parent:
			return "row", "wip", None
		if a.account_type in ("Stock", "Capital Work in Progress") or any(
				w in parent for w in ("inventory", "stock assets")):
			return "row", "inventory", None
		return "residual", None, label
	if a.root_type == "Liability":
		if _is_ic(n):
			return "ic", "ap", label
		if "employee payable" in n and "nikki" in n:
			return "row", "emp_nikki", None
		if "employee payable" in n:
			return "petty", _person(label.replace("Employee Payable", "Petty Cash")), None
		if "payroll payable" in n:
			return "row", "payroll", None
		if "rent payable" in n:
			return "dyn", ("ap", "rent_payable"), "Rent Payable"
		if a.account_type == "Payable" or "creditor" in n or "trade payable" in n:
			return "row", "creditors", None
		if "loan" in n or "loan" in (a.parent_account or "").lower():
			return "dyn", ("loans", "loan_" + n), "Loan (Funding FC Capital Holding)" if "funding fc" in n else label
		return "residual", None, label  # stock received but not billed, third party stock, duties and taxes
	if a.root_type == "Equity":
		if "drawing" in n or "withdrawal" in n:
			return "row", "drawings", None
		return "row", "owner_equity", None
	return "skip", None, None


def _months(from_month, to_month):
	start, end = getdate(get_first_day(from_month)), getdate(get_first_day(to_month))
	if end < start:
		frappe.throw(_("To Month must be after From Month."))
	out = []
	while start <= end and len(out) < 36:
		out.append(start)
		start = getdate(add_months(start, 1))
	return out


def build(from_month=None, to_month=None, eliminate=1, companies=COMPANIES):
	today = getdate(nowdate())
	to_month = getdate(to_month or add_months(get_first_day(today), -1))
	from_month = getdate(from_month or to_month.replace(month=1))
	months = _months(from_month, to_month)
	keys = [m.strftime("%Y-%m") for m in months]
	eliminate = cint(eliminate)
	companies = tuple(companies)

	accounts = {a.name: a for a in frappe.get_all(
		"Account", filters={"company": ["in", companies], "is_group": 0},
		fields=["name", "account_name", "root_type", "account_type", "parent_account", "company"])}
	rows = frappe.db.sql(
		"""select account, date_format(posting_date, '%%Y-%%m') as ym, sum(debit - credit) as amt
		from `tabGL Entry` where is_cancelled = 0 and company in %(cos)s and posting_date <= %(end)s
		group by account, ym""",
		{"cos": companies, "end": get_last_day(months[-1])}, as_dict=True)
	movement = defaultdict(dict)
	for r in rows:
		movement[r.account][r.ym] = flt(r.amt)

	# debit balance per account at each month end
	bal = {}
	for acc, by_month in movement.items():
		if acc not in accounts:
			continue
		run, out = sum(v for ym, v in by_month.items() if ym < keys[0]), []
		for k in keys:
			run += by_month.get(k, 0.0)
			out.append(run)
		bal[acc] = out

	zero = lambda: [0.0] * len(keys)
	lines = defaultdict(zero)  # row key -> debit balances
	labels, dyn_rows, petty, ic_rows, residual = {}, defaultdict(OrderedDict), defaultdict(zero), {}, defaultdict(zero)
	ic_resid = {}
	person_label = {}

	def add(key, values):
		line = lines[key]
		for i, v in enumerate(values):
			line[i] += v

	for acc, values in bal.items():
		a = accounts[acc]
		kind, key, label = _classify(a)
		if kind == "pl":
			add("pl", values)
		elif kind == "row":
			add(key, values)
		elif kind == "dyn":
			group, rkey = key
			dyn_rows[group][rkey] = label
			add(rkey, values)
		elif kind == "petty":
			pkey, plabel = key
			person_label.setdefault(pkey, plabel)
			for i, v in enumerate(values):
				petty[pkey][i] += v
		elif kind == "ic":
			if eliminate:
				# excluded: the IC balance leaves its line; what does not cancel goes to Temporary Accounts
				add("ic_diff", values)
				ic_resid[acc] = values
			else:
				rkey = "ic_" + acc
				ic_rows[rkey] = (key, "{0} ({1})".format(label, frappe.get_cached_value("Company", a.company, "abbr")))
				add(rkey, values)
		elif kind == "residual":
			for i, v in enumerate(values):
				residual[acc][i] += v

	for acc, values in residual.items():
		add("temp_opening", values)
	if eliminate:
		dyn_rows["temp"]["ic_diff"] = "Inter-Company Elimination Difference"

	# petty cash per person: positive net = asset, negative = employee payable
	for pkey, values in sorted(petty.items()):
		pos, neg = [max(v, 0.0) for v in values], [min(v, 0.0) for v in values]
		if any(abs(v) > 0.005 for v in pos):
			rkey = "petty_" + pkey
			dyn_rows["cash"][rkey] = "Petty Cash - " + person_label[pkey]
			add(rkey, pos)
		if any(abs(v) > 0.005 for v in neg):
			rkey = "emp_nikki" if pkey == "nikki" else "emp_" + pkey
			if rkey != "emp_nikki":
				dyn_rows["ap"][rkey] = "Employee Payable - " + person_label[pkey]
			add(rkey, neg)

	for rkey, (group, label) in ic_rows.items():
		dyn_rows[group][rkey] = label

	# sections
	sections, totals = [], {}
	for group, (side, part, title) in GROUPS.items():
		sign = 1 if side == "asset" else -1
		items = [(k, l) for k, l in ORDER[group]] + list(dyn_rows[group].items())
		out_rows = []
		for k, l in items:
			vals = [sign * v for v in lines.get(k, zero())]
			if k not in dict(ORDER[group]) and not any(abs(v) > 0.005 for v in vals):
				continue
			out_rows.append({"key": k, "label": l, "values": [flt(v, 2) for v in vals]})
		total = [flt(sum(r["values"][i] for r in out_rows), 2) for i in range(len(keys))]
		sections.append({"group": group, "side": side, "part": part, "title": title, "rows": out_rows, "total": total})
		totals[group] = total

	def tot(groups):
		return [flt(sum(totals[g][i] for g in groups), 2) for i in range(len(keys))]

	t = {
		"current_assets": tot([g for g, v in GROUPS.items() if v[0] == "asset" and v[1] == "current"]),
		"fixed_assets": tot([g for g, v in GROUPS.items() if v[0] == "asset" and v[1] == "fixed"]),
		"current_liabilities": tot(["ap", "loans"]),
		"equity": tot(["equity"]),
	}
	n = len(keys)
	t["total_assets"] = [flt(t["current_assets"][i] + t["fixed_assets"][i], 2) for i in range(n)]
	t["total_le"] = [flt(t["current_liabilities"][i] + t["equity"][i], 2) for i in range(n)]
	t["check"] = [flt(t["total_assets"][i] - t["total_le"][i], 2) for i in range(n)]
	div = lambda a, b: flt(a / b, 2) if b else None
	ratios = [
		("Debt Ratio (Total Liabilities / Total Assets)", [div(t["current_liabilities"][i], t["total_assets"][i]) for i in range(n)]),
		("Current Ratio (Current Assets / Current Liabilities)", [div(t["current_assets"][i], t["current_liabilities"][i]) for i in range(n)]),
		("Working Capital (Current Assets - Current Liabilities)", [flt(t["current_assets"][i] - t["current_liabilities"][i], 0) for i in range(n)]),
		("Assets-to-Equity Ratio (Total Assets / Owner's Equity)", [div(t["total_assets"][i], t["equity"][i]) for i in range(n)]),
		("Debt-to-Equity Ratio (Total Liabilities / Owner's Equity)", [div(t["current_liabilities"][i], t["equity"][i]) for i in range(n)]),
	]
	residual_list = sorted(
		({"account": acc, "company": accounts[acc].company, "value": flt(v[-1], 2), "ic": int(acc in ic_resid)} for acc, v in list(residual.items()) + list(ic_resid.items())
			if abs(v[-1]) > 0.005),
		key=lambda r: -abs(r["value"]))
	return {
		"companies": companies, "eliminate": eliminate,
		"ic_accounts": sorted(ic_resid), "ic_diff": [flt(v, 2) for v in lines.get("ic_diff", zero())],
		"months": [{"key": k, "label": m.strftime("%b-%y"), "end": str(get_last_day(m))} for k, m in zip(keys, months)],
		"sections": sections, "totals": t, "ratios": ratios, "residual": residual_list,
	}


def _pick(data, idx):
	"""SOFP and Notes for one month (index into data['months'])."""
	rows = {r["key"]: (r["label"], r["values"][idx]) for s in data["sections"] for r in s["rows"]}
	by_group = {s["group"]: [(r["label"], r["values"][idx]) for r in s["rows"]] for s in data["sections"]}
	t = {k: v[idx] for k, v in data["totals"].items()}
	val = lambda k: rows.get(k, ("", 0.0))[1]
	notes = [
		{"no": 1, "title": "Property, plant and equipment", "rows": by_group["fixed"]},
		{"no": 2, "title": "Temporary and valuation accounts", "rows": by_group["temp"]},
		{"no": 3, "title": "Inventory", "rows": by_group["inv"]},
		{"no": 4, "title": "Trade and other receivables", "rows":
			by_group["ar"] + by_group["adv"] + by_group["prepay"] + [("Licences and dues (prepaid)", v) for _l, v in by_group["lic"]]},
		{"no": 5, "title": "Cash in hand and at bank", "rows": by_group["bank"] + by_group["cash"]},
		{"no": 6, "title": "Owner's capital", "rows": [(l, v) for l, v in by_group["equity"] if l != "Provisional Profit / Loss (Credit)"]},
		{"no": 7, "title": "Borrowings", "subtitle": "(a) Current", "rows": by_group["loans"]},
		{"no": 8, "title": "Trade and other payables", "rows": by_group["ap"]},
	]
	for nte in notes:
		nte["total"] = flt(sum(v for _l, v in nte["rows"]), 2)
	nt = {nte["no"]: nte["total"] for nte in notes}
	sofp = {
		"non_current": [("Property, plant and equipment", 1, nt[1]), ("Temporary and valuation accounts", 2, nt[2])],
		"non_current_total": flt(nt[1] + nt[2], 2),
		"current": [("Inventory", 3, nt[3]), ("Trade and other receivables", 4, nt[4]), ("Cash in hand and at bank", 5, nt[5])],
		"current_total": flt(nt[3] + nt[4] + nt[5], 2),
		"equity": [("Owner's capital (net of drawings)", 6, nt[6]), ("Provisional profit / (loss)", None, val("pl"))],
		"equity_total": t["equity"],
		"liabilities": [("Borrowings", 7, nt[7]), ("Trade and other payables", 8, nt[8])],
		"liabilities_total": flt(nt[7] + nt[8], 2),
	}
	sofp["total_assets"] = flt(sofp["non_current_total"] + sofp["current_total"], 2)
	sofp["total_le"] = flt(sofp["equity_total"] + sofp["liabilities_total"], 2)
	sofp["check"] = flt(sofp["total_assets"] - sofp["total_le"], 2)
	sofp["check_sheet"] = flt(sofp["total_assets"] - t["total_assets"], 2)
	return {"month": data["months"][idx], "sofp": sofp, "notes": notes}


ENTITIES = [("TSBC", "TSBC Ranch", "TSBC RANCH"), ("MTM", "Master Touch Manufacturing", "MASTER TOUCH MANUFACTURING"),
	("MT", "Motley Terpz", "MOTLEY TERPZ")]


def _stamp():
	return "|".join(str(frappe.db.sql(f"select max(modified) from `tab{dt}`")[0][0])
		for dt in ("GL Entry", "Account", "Company"))


@frappe.whitelist()
def get_data(from_month=None, to_month=None, eliminate=1, report_month=None, nocache=0):
	"""Consolidated sheet + statement / notes, and the balance sheet of each company (same layout, same IC switch)."""
	_check()
	import hashlib, json
	key = "cbs:" + hashlib.md5(json.dumps([str(from_month), str(to_month), cint(eliminate), str(report_month), _stamp()]).encode()).hexdigest()
	if not cint(nocache):
		hit = frappe.cache().get_value(key)
		if hit:
			return hit
	data = build(from_month, to_month, eliminate)
	keys = [m["key"] for m in data["months"]]
	want = (report_month or keys[-1])[:7]
	data["report"] = _pick(data, keys.index(want) if want in keys else len(keys) - 1)
	data["entities"] = []
	for abbr, company, title in ENTITIES:
		e = build(from_month, to_month, eliminate, companies=(company,))
		data["entities"].append({"key": abbr, "company": company, "title": title, "sections": e["sections"],
			"totals": e["totals"], "ratios": e["ratios"], "residual": e["residual"], "ic_diff": e["ic_diff"]})
	data["built_at"] = frappe.utils.now()
	frappe.cache().set_value(key, data, expires_in_sec=6 * 3600)
	return data


def _write_bs(wb, title, sheet_name, d, heads):
	from openpyxl.styles import Font
	bold = Font(bold=True)
	ws = wb.create_sheet(sheet_name[:31])

	def line(values, b=False):
		ws.append(values)
		if b:
			for c in ws[ws.max_row]:
				c.font = bold

	line([title], True)
	line(["Assets"] + heads, True)
	t = d["totals"]
	for s in d["sections"]:
		if s["group"] == "ap":
			line(["Total current assets"] + t["current_assets"], True)
			line(["Total fixed assets"] + t["fixed_assets"], True)
			line(["Total Assets"] + t["total_assets"], True)
			line([])
			line(["Liabilities and Owner's Equity"] + heads, True)
		if s["group"] == "equity":
			line(["Total current liabilities"] + t["current_liabilities"], True)
		line([s["title"]] + s["total"], True)
		for r in s["rows"]:
			line(["    " + r["label"]] + r["values"])
	line(["Total owner's equity"] + t["equity"], True)
	line(["Total Liabilities and Owner's Equity"] + t["total_le"], True)
	line(["Balance check (Assets - Liabilities & Equity)"] + t["check"])
	line([])
	line(["Financial Ratios"] + heads, True)
	for label, vals in d["ratios"]:
		line([label] + vals)
	ws.column_dimensions["A"].width = 52


@frappe.whitelist()
def export_xlsx(from_month=None, to_month=None, eliminate=1, report_month=None):
	_check()
	from io import BytesIO

	from openpyxl import Workbook
	from openpyxl.styles import Font

	d = get_data(from_month, to_month, eliminate, report_month)
	wb = Workbook()
	bold = Font(bold=True)
	heads = [m["label"] for m in d["months"]]
	ic = "inter-company included" if not cint(eliminate) else "inter-company excluded (difference in Temporary Accounts)"

	def line(sheet, values, b=False):
		sheet.append(values)
		if b:
			for c in sheet[sheet.max_row]:
				c.font = bold

	r = d["report"]
	s2 = wb.active
	s2.title = "Statement of Fin Position"
	line(s2, ["MTM + MOTLEY TERPZ + TSBC (CONSOLIDATED) - " + ic], True)
	line(s2, ["CONSOLIDATED STATEMENT OF FINANCIAL POSITION AS AT " + r["month"]["end"]], True)
	line(s2, ["", "Note", r["month"]["label"]], True)
	sf = r["sofp"]
	for title, items, total in (("Non-current assets", sf["non_current"], sf["non_current_total"]),
			("Current assets", sf["current"], sf["current_total"])):
		line(s2, [title], True)
		for label, no, v in items:
			line(s2, [label, no, v])
		line(s2, ["", "", total], True)
	line(s2, ["Total assets", "", sf["total_assets"]], True)
	for title, items, total in (("Owner's equity", sf["equity"], sf["equity_total"]),
			("Current liabilities", sf["liabilities"], sf["liabilities_total"])):
		line(s2, [title], True)
		for label, no, v in items:
			line(s2, [label, no, v])
		line(s2, ["", "", total], True)
	line(s2, ["Total equity and liabilities", "", sf["total_le"]], True)
	line(s2, ["Balance check (Total assets - Total equity and liabilities)", "", sf["check"]])
	s2.column_dimensions["A"].width = 52

	s3 = wb.create_sheet("Notes")
	line(s3, ["NOTES TO THE CONSOLIDATED STATEMENT OF FINANCIAL POSITION AS AT " + r["month"]["end"]], True)
	for nte in r["notes"]:
		line(s3, [])
		line(s3, ["{0}. {1}".format(nte["no"], nte["title"].upper()), r["month"]["label"]], True)
		if nte.get("subtitle"):
			line(s3, [nte["subtitle"]], True)
		for label, v in nte["rows"]:
			line(s3, ["    " + label, v])
		line(s3, ["", nte["total"]], True)
	s3.column_dimensions["A"].width = 52

	_write_bs(wb, "MTM + Motley Terpz + TSBC Consolidated Balance Sheet - " + ic, "Consolidated Balance Sheet", d, heads)
	for e in d["entities"]:
		_write_bs(wb, e["title"] + " BALANCE SHEET - " + ic, e["key"] + " Balance Sheet", e, heads)

	buf = BytesIO()
	wb.save(buf)
	frappe.response.filename = "Consolidated Balance Sheet {0}.xlsx".format(r["month"]["label"])
	frappe.response.filecontent = buf.getvalue()
	frappe.response.type = "download"
