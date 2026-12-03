"""Frappe CRM side of Sales Operation Board Update #3.

- Send to Sales Board (CRM lead page and CRM list bulk action), Sent fields on CRM Lead
- Co-owners on CRM Lead (permissions live in crm.motley_terpz.permissions)
- Merge duplicate CRM leads into one new lead
- Duplicate hint on lead save
Setup (custom fields, side panel, CRM Form Scripts, My Leads view) runs after migrate.
"""

import json
import os

import frappe
from frappe import _
from frappe.utils import format_datetime, now_datetime

from cannabis_management import sales_ops

CRM = "CRM Lead"
DEAL = sales_ops.DEAL
CO_OWNER_DT = "Sales Pipeline Co Owner"
BOARD = "cannabis_management.cannabis_management.page.sales_operation_board.sales_operation_board"

# Merge dialog: the fields a user picks a value for (only those that exist on this site)
MERGE_FIELDS = ["first_name", "last_name", "organization", "email", "phone", "mobile_no", "status", "lead_owner",
	"source", "website", "custom_address", "custom_city", "custom_state"]
SENT_FIELDS = ("sent_to_sales_board", "sales_board_deal", "sent_on", "sent_by")


def _board():
	return frappe.get_module(BOARD)


def _installed():
	return bool(frappe.db.exists("DocType", CRM))


def _deal_url(deal):
	return "/app/sales-operation-board?deal={0}".format(deal)


# ---------- setup ----------

def install():
	"""after_migrate: CRM Lead custom fields, side panel section, CRM Form Scripts and the My Leads view."""
	if not _installed():
		return
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	create_custom_fields({CRM: [
		{"fieldname": "sales_board_section", "fieldtype": "Section Break", "label": "Sales Board", "collapsible": 1,
			"insert_after": "custom_special_flags" if frappe.get_meta(CRM).has_field("custom_special_flags") else None},
		{"fieldname": "co_owners", "fieldtype": "Table MultiSelect", "label": "Co-owners", "options": CO_OWNER_DT,
			"insert_after": "sales_board_section"},
		{"fieldname": "owners_index", "fieldtype": "Small Text", "label": "Owner or Co-owner", "read_only": 1,
			"hidden": 1, "no_copy": 1, "insert_after": "co_owners"},
		{"fieldname": "sent_to_sales_board", "fieldtype": "Check", "label": "Sent to Sales Board", "read_only": 1,
			"no_copy": 1, "in_standard_filter": 1, "in_list_view": 1, "insert_after": "owners_index"},
		{"fieldname": "sales_board_deal", "fieldtype": "Link", "label": "Sales Board Deal", "options": DEAL,
			"read_only": 1, "no_copy": 1, "insert_after": "sent_to_sales_board"},
		{"fieldname": "sent_on", "fieldtype": "Datetime", "label": "Sent On", "read_only": 1, "no_copy": 1,
			"insert_after": "sales_board_deal"},
		{"fieldname": "sent_by", "fieldtype": "Link", "label": "Sent By", "options": "User", "read_only": 1,
			"no_copy": 1, "insert_after": "sent_on"},
	]}, ignore_validate=True)
	frappe.clear_cache(doctype=CRM)

	_side_panel_section()
	_form_scripts()
	_my_leads_view()
	_list_column()
	_backfill()
	frappe.db.commit()


def _side_panel_section():
	name = frappe.db.exists("CRM Fields Layout", {"dt": CRM, "type": "Side Panel"})
	if not name:
		return
	doc = frappe.get_doc("CRM Fields Layout", name)
	layout = frappe.parse_json(doc.layout) or []
	if any(s.get("name") == "sales_board_section" for s in layout):
		return
	layout.append({"label": "Sales Board", "name": "sales_board_section", "opened": True, "columns": [{
		"name": "column_sales_board", "fields": ["co_owners", *SENT_FIELDS]}]})
	doc.layout = frappe.as_json(layout, indent=None)
	doc.save(ignore_permissions=True)


def _form_scripts():
	here = os.path.join(os.path.dirname(__file__), "crm_scripts")
	for title, view, fname in (("Sales Board - CRM Lead", "Form", "crm_lead_form.js"),
			("Sales Board - CRM Lead List", "List", "crm_lead_list.js")):
		with open(os.path.join(here, "common.js")) as c, open(os.path.join(here, fname)) as f:
			script = c.read() + "\n" + f.read()
		if frappe.db.exists("CRM Form Script", title):
			frappe.db.set_value("CRM Form Script", title, {"script": script, "enabled": 1, "dt": CRM, "view": view})
		else:
			doc = frappe.get_doc({"doctype": "CRM Form Script", "dt": CRM, "view": view, "enabled": 1, "script": script})
			doc.name = title
			doc.flags.name_set = True
			doc.insert(ignore_permissions=True, set_name=title)


LIST_COLUMN = {"label": "Sent to Sales Board", "type": "Check", "key": "sent_to_sales_board", "width": "9rem"}


def _list_column():
	"""The Sent column on every saved CRM Lead list view."""
	for v in frappe.get_all("CRM View Settings", filters={"dt": CRM, "type": "list"}, fields=["name", "columns", "rows"]):
		cols = frappe.parse_json(v.columns) if v.columns else None
		if not cols or any(c.get("key") == "sent_to_sales_board" for c in cols):
			continue
		cols.append(LIST_COLUMN)
		rows = frappe.parse_json(v.rows) if v.rows else []
		if rows and "sent_to_sales_board" not in rows:
			rows.append("sent_to_sales_board")
		frappe.db.set_value("CRM View Settings", v.name, {"columns": json.dumps(cols), "rows": json.dumps(rows)},
			update_modified=False)


def _my_leads_view():
	"""A public list view: leads where the user is Lead Owner or a co-owner."""
	if frappe.db.exists("CRM View Settings", {"dt": CRM, "label": "My Leads", "public": 1}):
		return
	frappe.get_doc({
		"doctype": "CRM View Settings", "label": "My Leads", "dt": CRM, "type": "list", "public": 1, "icon": "user",
		"filters": json.dumps({"owners_index": ["like", "%@me%"]}),
		"columns": json.dumps([
			{"label": "Name", "type": "Data", "key": "lead_name", "width": "12rem"},
			{"label": "Organization", "type": "Link", "key": "organization", "options": "CRM Organization", "width": "10rem"},
			{"label": "Status", "type": "Link", "options": "CRM Lead Status", "key": "status", "width": "8rem"},
			{"label": "Lead Owner", "type": "Link", "options": "User", "key": "lead_owner", "width": "10rem"},
			LIST_COLUMN,
			{"label": "Email", "type": "Data", "key": "email", "width": "12rem"},
			{"label": "Mobile No.", "type": "Data", "key": "mobile_no", "width": "11rem"},
		]),
		"rows": json.dumps(["name", "lead_name", "organization", "status", "lead_owner", "sent_to_sales_board",
			"email", "mobile_no", "modified", "_assign", "image", "first_name"]),
	}).insert(ignore_permissions=True)


def _backfill():
	"""owners_index for every lead, and the Sent fields for leads already on the board."""
	frappe.db.sql("""update `tabCRM Lead` l set owners_index = concat('|', ifnull(l.lead_owner, ''), '|',
		ifnull((select group_concat(c.user separator '|') from `tabSales Pipeline Co Owner` c
			where c.parent = l.name and c.parenttype = 'CRM Lead'), ''), '|')""")
	for d in frappe.get_all(DEAL, filters={"crm_lead": ("is", "set")}, fields=["name", "crm_lead", "creation", "owner"]):
		frappe.db.sql("""update `tabCRM Lead` set sent_to_sales_board = 1, sales_board_deal = %s,
			sent_on = ifnull(sent_on, %s), sent_by = ifnull(sent_by, %s)
			where name = %s and ifnull(sales_board_deal, '') = ''""", (d.name, d.creation, d.owner, d.crm_lead))


# ---------- doc events on CRM Lead ----------

def lead_validate(doc, method=None):
	if not doc.meta.has_field("co_owners"):
		return
	seen, keep = set(), []
	for r in doc.get("co_owners") or []:
		if r.user and r.user != doc.lead_owner and r.user not in seen:
			seen.add(r.user)
			keep.append(r)
	if len(keep) != len(doc.get("co_owners") or []):
		doc.set("co_owners", keep)
	doc.owners_index = "|" + "|".join([doc.lead_owner or ""] + [r.user for r in keep]) + "|"


def lead_on_update(doc, method=None):
	"""Adding or removing a co-owner adds an activity line and notifies the person added."""
	if not doc.meta.has_field("co_owners") or doc.flags.in_merge:
		return
	before = doc.get_doc_before_save()
	if not before:
		return
	prev = [r.user for r in (before.get("co_owners") or [])]
	now = [r.user for r in doc.get("co_owners") or []]
	me = frappe.utils.get_fullname(frappe.session.user)
	for u in now:
		if u not in prev:
			doc.add_comment("Comment", _("{0} added {1} as a co-owner").format(me, frappe.utils.get_fullname(u)))
			_notify(u, doc, _("{0} added you as a co-owner on lead {1}").format(me, doc.lead_name or doc.name))
	for u in prev:
		if u not in now:
			doc.add_comment("Comment", _("{0} removed {1} as a co-owner").format(me, frappe.utils.get_fullname(u)))


def _notify(user, doc, text):
	if not user or user == frappe.session.user:
		return
	frappe.get_doc({"doctype": "CRM Notification", "from_user": frappe.session.user, "to_user": user,
		"type": "Assignment", "message": text, "notification_text": text,
		"notification_type_doctype": CRM, "notification_type_doc": doc.name,
		"reference_doctype": CRM, "reference_name": doc.name}).insert(ignore_permissions=True)


# ---------- send to the board (CRM side) ----------

@frappe.whitelist(methods=["POST"])
def send_to_sales_board(names):
	"""Send to Sales Board from the CRM lead page or the CRM list (bulk). Same rules as Pull from CRM."""
	if isinstance(names, str):
		names = json.loads(names) if names.strip().startswith("[") else [names]
	out = _board().import_crm_leads(names)
	for c in out.get("created") or []:
		c["url"] = _deal_url(c["deal"])
	for c in out.get("skipped") or []:
		if c.get("deal"):
			c["url"] = _deal_url(c["deal"])
	return out


@frappe.whitelist()
def sales_board_status(name):
	"""The deal a CRM lead is on (else its lead card on the Leads board), for the Send / Open on Sales Board button."""
	frappe.has_permission(CRM, "read", name, throw=True)
	deal = frappe.db.get_value(DEAL, {"crm_lead": name}, "name")
	account = None if deal else frappe.db.get_value(sales_ops.ACCOUNT, {"crm_lead": name}, "name", order_by="creation asc")
	url = _deal_url(deal) if deal else ("/app/sales-operation-board?board=lead&account={0}".format(account) if account else None)
	return {"deal": deal, "account": account, "url": url}


# ---------- duplicate hint ----------

def _digits(v):
	return "".join(ch for ch in (v or "") if ch.isdigit())[-10:]


@frappe.whitelist()
def possible_duplicates(name):
	"""Other open CRM leads with the same email, phone or organization."""
	doc = frappe.get_doc(CRM, name)
	doc.check_permission("read")
	or_filters = []
	if (doc.email or "").strip():
		or_filters.append([CRM, "email", "=", doc.email.strip()])
	if (doc.organization or "").strip():
		or_filters.append([CRM, "organization", "=", doc.organization.strip()])
	phones = {p for p in (_digits(doc.mobile_no), _digits(doc.phone)) if len(p) >= 7}
	for p in phones:
		like = "%" + p[-7:] + "%"
		or_filters += [[CRM, "mobile_no", "like", like], [CRM, "phone", "like", like]]
	if not or_filters:
		return []
	rows = frappe.get_list(CRM, filters={"name": ("!=", name), "converted": 0}, or_filters=or_filters,
		fields=["name", "lead_name", "organization", "email", "mobile_no", "phone", "status", "lead_owner"], limit=10)
	out = []
	for r in rows:
		match = []
		if doc.email and (r.email or "").strip().lower() == doc.email.strip().lower():
			match.append(_("email"))
		if doc.organization and (r.organization or "").strip().lower() == doc.organization.strip().lower():
			match.append(_("organization"))
		if phones & {_digits(r.mobile_no), _digits(r.phone)}:
			match.append(_("phone"))
		if match:
			out.append(dict(r, title=r.organization or r.lead_name or r.name, matched=", ".join(match),
				owner_name=frappe.utils.get_fullname(r.lead_owner) if r.lead_owner else ""))
	return out


@frappe.whitelist()
def search_leads(txt, exclude=None):
	"""Merge with…: find other leads by name, organization, email or phone."""
	txt = " ".join((txt or "").split())
	if len(txt) < 2:
		return []
	like = "%{0}%".format(txt)
	return frappe.get_list(CRM, filters={"name": ("!=", exclude or "")},
		or_filters=[[CRM, f, "like", like] for f in ("name", "lead_name", "organization", "email", "mobile_no", "phone")],
		fields=["name", "lead_name", "organization", "email", "status"], order_by="modified desc", limit=10)


# ---------- merge ----------

def _owners(doc):
	return [u for u in [doc.lead_owner] + [r.user for r in doc.get("co_owners") or []] if u]


def _load(names):
	if isinstance(names, str):
		names = json.loads(names) if names.strip().startswith("[") else [names]
	names = [n for n in dict.fromkeys(names or []) if n]
	if len(names) < 2:
		frappe.throw(_("Select at least two leads to merge."))
	if len(names) > 10:
		frappe.throw(_("Merge at most 10 leads at a time."))
	docs = [frappe.get_doc(CRM, n) for n in names]
	for d in docs:
		d.check_permission("read")
	# pipeline manager and System Manager merge any; a Sales User only leads they own or co-own, all of them
	user = frappe.session.user
	if not (sales_ops.is_manager(user) or "System Manager" in frappe.get_roles(user)):
		not_mine = [d.name for d in docs if user not in _owners(d)]
		if not_mine:
			frappe.throw(_("You can merge only leads you own or co-own. Not yours: {0}").format(", ".join(not_mine)),
				frappe.PermissionError)
	# newest first: its values are the defaults
	return sorted(docs, key=lambda d: d.modified, reverse=True)


@frappe.whitelist()
def merge_preview(names):
	"""Columns and default choices for the merge dialog."""
	docs = _load(names)
	meta = frappe.get_meta(CRM)
	fields = []
	for f in MERGE_FIELDS:
		df = meta.get_field(f)
		if not df:
			continue
		values = [frappe.as_unicode(d.get(f) or "") for d in docs]
		default = next((i for i, v in enumerate(values) if v), 0)
		fields.append({"fieldname": f, "label": _(df.label), "values": values, "default": default})
	deals = [frappe.db.get_value(DEAL, {"crm_lead": d.name}, "name") for d in docs]
	return {
		"leads": [{"name": d.name, "title": d.organization or d.lead_name or d.name, "modified": str(d.modified)} for d in docs],
		"fields": fields,
		"deals": [x for x in deals if x],
	}


@frappe.whitelist(methods=["POST"])
def merge_leads(names, choices=None):
	"""Merge the leads into one new CRM Lead. choices = {fieldname: source lead name}.
	One request is one transaction: any error rolls back everything (nothing is created, moved or deleted)."""
	docs = _load(names)
	choices = frappe.parse_json(choices) if isinstance(choices, str) else (choices or {})
	by_name = {d.name: d for d in docs}
	newest = docs[0]
	meta = frappe.get_meta(CRM)

	new = frappe.copy_doc(newest)
	for df in meta.get_table_fields():
		new.set(df.fieldname, [])
	for f in SENT_FIELDS + ("converted",):
		if meta.has_field(f):
			new.set(f, 0 if f in ("sent_to_sales_board", "converted") else None)
	for f in MERGE_FIELDS:
		if not meta.has_field(f):
			continue
		src = by_name.get(choices.get(f)) or next((d for d in docs if d.get(f) not in (None, "")), newest)
		new.set(f, src.get(f))
	new.lead_name = None  # recomputed from first / last name
	co = []
	for d in docs:
		for u in _owners(d):
			if u != new.lead_owner and u not in co:
				co.append(u)
	if meta.has_field("co_owners"):
		new.set("co_owners", [{"user": u} for u in co])
	new.flags.in_merge = True
	new.flags.ignore_email_validation = True
	new.insert(ignore_permissions=True)

	old = [d.name for d in docs]
	warning = _repoint_board(old, new.name)

	# everything attached to the old leads moves: notes, tasks, call logs, emails, WhatsApp, files, comments,
	# versions, ToDos and any other Link / Dynamic Link to them. Raw updates keep each item's date and author.
	from frappe.model.rename_doc import (get_link_fields, rename_dynamic_links, rename_versions, update_attachments,
		update_link_field_values)

	link_fields = [f for f in get_link_fields(CRM) if f["parent"] != DEAL or f["fieldname"] != "crm_lead"]
	for n in old:
		update_link_field_values(link_fields, n, new.name, CRM)
		rename_dynamic_links(CRM, n, new.name)
		# attached_to_name / docname / document_name are Data fields, not Dynamic Links: without these the files
		# would be removed and the version history dropped when the old lead is deleted
		update_attachments(CRM, n, new.name)
		rename_versions(CRM, n, new.name)
		frappe.db.sql("""update `tabNotification Log` set document_name = %s
			where document_type = 'CRM Lead' and document_name = %s""", (new.name, n))
		frappe.db.sql("""update `tabCommunication Link` set link_name = %s
			where link_doctype = 'CRM Lead' and link_name = %s""", (new.name, n))
		# child rows of the old lead (status change log) belong to the new one
		for df in meta.get_table_fields():
			if df.fieldname == "co_owners":
				continue
			frappe.db.sql("update `tab{0}` set parent = %s where parent = %s and parenttype = 'CRM Lead'".format(df.options),
				(new.name, n))

	frappe.get_doc(CRM, new.name).add_comment("Comment", _("Merged from {0} by {1} on {2}").format(
		", ".join(old), frappe.utils.get_fullname(frappe.session.user), format_datetime(now_datetime(), "dd-MM-yyyy HH:mm")))

	# Deleted Documents keeps a copy, so a System Manager can restore a wrong merge
	for n in old:
		frappe.delete_doc(CRM, n, ignore_permissions=True, force=True)
	if frappe.flags.merge_fail_test:  # acceptance test: force an error after everything ran
		frappe.throw("Forced merge failure (test)")
	return {"name": new.name, "warning": warning}


def _repoint_board(old, new):
	"""A deal on the board follows its lead to the new one. With more than one, the deal of the newest lead keeps
	the link (a CRM lead can be on the board only once); the others lose it and are listed in a warning."""
	deals = [frappe.db.get_value(DEAL, {"crm_lead": n}, ["name", "account", "crm_lead"], as_dict=True) for n in old]
	deals = [d for d in deals if d]
	if not deals:
		return None
	keep = deals[0]
	for d in deals[1:]:
		frappe.db.set_value(DEAL, d.name, "crm_lead", None, update_modified=False)
		frappe.get_doc(DEAL, d.name).add_comment("Comment", _(
			"CRM lead {0} was merged into {1}; {1} stays linked to deal {2}.").format(d.crm_lead, new, keep.name))
	frappe.db.set_value(DEAL, keep.name, "crm_lead", new, update_modified=False)
	sent = frappe.db.get_value(CRM, keep.crm_lead, ["sent_on", "sent_by"], as_dict=True) or {}
	frappe.db.set_value(CRM, new, {"sent_to_sales_board": 1, "sales_board_deal": keep.name,
		"sent_on": sent.get("sent_on"), "sent_by": sent.get("sent_by")}, update_modified=False)
	if len(deals) > 1:
		return _("More than one merged lead was on the Sales Board: {0}. Merge or close these deals on the board.").format(
			", ".join("{0} ({1})".format(d.name, d.account) for d in deals))
	return None
