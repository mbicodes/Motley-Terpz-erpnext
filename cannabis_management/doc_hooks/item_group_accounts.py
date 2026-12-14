"""Item Group after_insert: create the group's own income / expense accounts and set them as its defaults.

Same pattern as the hand-made Dec 2026 groups (Hash Bricks, Live Bubble, Cured Bubble):
- Master Touch Manufacturing: "<Group> - Income - MTM" under Direct Income - MTM and
  "<Group> - Expense - MTM" under Cost of Goods Sold - MTM, both set on the group's MTM Item Default row.
- Motley Terpz: income 4110 - Sales - MT on the group's MT Item Default row (no expense account).
Only leaf groups (is_group = 0). Existing accounts are reused; fields the user already filled are never overwritten.
"""
import frappe
from frappe import _

RULES = [
	{"company": "Master Touch Manufacturing",
	 "income": {"suffix": "Income", "parent": "Direct Income - MTM"},
	 "expense": {"suffix": "Expense", "parent": "Cost of Goods Sold - MTM"}},
	{"company": "Motley Terpz", "income_account": "4110 - Sales - MT"},
]


def after_insert(doc, method=None):
	if doc.is_group:
		return
	try:
		made = ensure_accounts(doc.name)
	except Exception:
		frappe.log_error(frappe.get_traceback(), f"[item_group_accounts] {doc.name}")
		frappe.msgprint(_("Item Group saved, but its income / expense accounts could not be created. "
			"See Error Log."), indicator="orange")
		return
	if made:
		frappe.msgprint(_("Accounts set for Item Group {0}:<br>{1}").format(
			frappe.bold(doc.name), "<br>".join(made)), indicator="green", alert=True)


def _account(company, group, suffix, parent):
	abbr = frappe.get_cached_value("Company", company, "abbr")
	name = f"{group} - {suffix} - {abbr}"
	if frappe.db.exists("Account", name):
		return name, False
	if not frappe.db.get_value("Account", {"name": parent, "company": company, "is_group": 1}):
		frappe.throw(_("Parent account {0} not found for {1}").format(parent, company))
	acc = frappe.get_doc({"doctype": "Account", "account_name": f"{group} - {suffix}", "parent_account": parent,
		"company": company, "is_group": 0})
	acc.flags.ignore_permissions = True
	acc.insert()
	return acc.name, True


def ensure_accounts(group):
	"""Create / link the accounts for one Item Group. Returns lines describing what was set."""
	made = []
	for rule in RULES:
		company = rule["company"]
		if not frappe.db.exists("Company", company):
			continue
		row = frappe.db.get_value("Item Default", {"parenttype": "Item Group", "parent": group, "company": company},
			["name", "income_account", "expense_account"], as_dict=True)
		want = {}
		for key in ("income", "expense"):
			if rule.get(key) and not (row and row.get(f"{key}_account")):
				name, new = _account(company, group, rule[key]["suffix"], rule[key]["parent"])
				want[f"{key}_account"] = name
				if new:
					made.append(_("{0} created").format(name))
		if rule.get("income_account") and frappe.db.exists("Account", rule["income_account"]):
			want["income_account"] = rule["income_account"]
		if not want:
			continue
		if row:
			upd = {k: v for k, v in want.items() if not row.get(k)}
			if upd:
				frappe.db.set_value("Item Default", row.name, upd, update_modified=False)
		else:
			upd = want
			idx = (frappe.db.sql("select max(idx) from `tabItem Default` where parenttype='Item Group' and parent=%s",
				group)[0][0] or 0) + 1
			d = frappe.get_doc(dict({"doctype": "Item Default", "parenttype": "Item Group", "parent": group,
				"parentfield": "item_group_defaults", "company": company, "idx": idx}, **want))
			d.db_insert()
		for k, v in upd.items():
			made.append(_("{0} {1}: {2}").format(company, k.replace("_", " "), v))
	return made
