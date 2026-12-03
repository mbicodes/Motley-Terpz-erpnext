# Copyright (c) 2026, alltechvirtual.com and contributors
"""Photo Vault — every item's photo in one grid, with upload for the ones missing.

An uploaded photo is a **public** File attached to the Item, and its URL is
written to `Item.image`, so the same picture shows when the item is opened, in
item lists, on print formats and anywhere else ERPNext reads `image`.

The upload itself goes through Frappe's own `upload_file` endpoint (which checks
write permission on the Item); this module then makes sure the file is public
and points the Item at it.

Everything is read through `frappe.get_list`, so a user only sees the items
their roles allow, and only users with write access to Item can upload.
"""

import re
from mimetypes import guess_type

import frappe
from frappe import _
from frappe.utils import cint

MAX_PAGE = 120

# Only stock that sits in this warehouse (and any warehouses under it) is shown.
# Matched by name prefix, so the company suffix ("- MTM") can change.
WAREHOUSE_NAME = "Main Storage"

# The categories offered in the filter, in this order, grouped by section.
# A category matches an item whose Item Group is in `groups` (any group when the
# list is empty) and whose name matches `pattern` (when one is set). Categories
# that are not real Item Groups on this site (Tier 1 VRR, CAT 3, Coldcure...)
# are found through the item name inside their parent group.
def _tier(n):
	return rf"\b(tier|t)\s*-?\s*{n}\b(?!\s*(\+|plus))"


CATEGORIES = [
	("Solventless", [
		("Coldcure", [], r"cold\s*-?\s*cure"),
		("Tier 1+ Rosin", ["Tier 1 Plus"], None),
		("Tier 1 Rosin", ["Tier 1"], None),
		("Tier 2 Rosin", ["Tier 2"], None),
		("Tier 3 Rosin", ["Tier 3"], None),
		("Edible Grade (Food grade)", ["Food Grade"], None),
		("Vape Ready Rosin (VRR)", ["VRR"], None),
		("Tier 1 VRR", ["VRR"], _tier(1)),
		("Tier 2 VRR", ["VRR"], _tier(2)),
		("Tier 3 VRR", ["VRR"], _tier(3)),
	]),
	("Distillate", [
		("Distillate", ["Distallate", "Distillate"], None),
		("CAT 3", ["Distallate", "Distillate"], r"\bcat\s*-?\s*3\b"),
		("CAT 4", ["Distallate", "Distillate"], r"\bcat\s*-?\s*4\b"),
	]),
	("Hydrocarbon", [
		("Liquid Live Resin", ["Liquid Live Resin"], None),
		("Tier 1 LLR", ["Liquid Live Resin"], _tier(1)),
		("Tier 2 LLR", ["Liquid Live Resin"], _tier(2)),
		("Tier 3 LLR", ["Liquid Live Resin"], _tier(3)),
	]),
]

_COMPILED = [
	(section, label, set(groups), re.compile(pattern, re.I) if pattern else None)
	for section, entries in CATEGORIES
	for label, groups, pattern in entries
]


def _categories_of(item) -> set[str]:
	"""Labels (and their section names) this item belongs to."""
	found = set()
	name = f"{item.item_name or ''} {item.name}"
	for section, label, groups, pattern in _COMPILED:
		if groups and item.item_group not in groups:
			continue
		if pattern and not pattern.search(name):
			continue
		found.add(label)
		found.add(section)
	return found


def _warehouses() -> list[str]:
	names = set()
	# Configuration lookup, not data the user is browsing: users who may see
	# Items often cannot read Warehouse records, so permissions are skipped here.
	# Matched on the record name ("Main Storage - MTM") as well as the display
	# name: on this site the display name was changed while the name stayed.
	roots = frappe.get_all(
		"Warehouse",
		filters={"disabled": 0},
		or_filters=[["name", "like", f"{WAREHOUSE_NAME} - %"], ["name", "=", WAREHOUSE_NAME], ["warehouse_name", "=", WAREHOUSE_NAME]],
		fields=["lft", "rgt"],
		ignore_permissions=True,
	)
	for row in roots:
		names.update(
			frappe.get_all(
				"Warehouse",
				filters={"lft": [">=", row.lft], "rgt": ["<=", row.rgt]},
				pluck="name",
				ignore_permissions=True,
			)
		)
	return sorted(names)


def _stock() -> dict[str, float]:
	"""item_code -> quantity on hand in Main Storage, for items with stock."""
	warehouses = _warehouses()
	if not warehouses:
		return {}
	rows = frappe.db.sql(
		"""select item_code, sum(actual_qty) as qty from `tabBin`
		where warehouse in %(warehouses)s group by item_code having qty > 0""",
		{"warehouses": warehouses},
		as_dict=True,
	)
	return {row.item_code: row.qty for row in rows}


@frappe.whitelist()
def get_items(
	view: str = "all",
	search: str | None = None,
	category: str | None = None,
	start: int = 0,
	page_length: int = 60,
):
	"""One page of in-stock items plus the counts for the header and the filter.

	The set is small (items with stock in one warehouse), so it is filtered here
	rather than in SQL. Items are still read through `frappe.get_list`, so the
	user's own Item permissions apply.
	"""
	frappe.has_permission("Item", "read", throw=True)

	stock = _stock()
	rows = (
		frappe.get_list(
			"Item",
			filters=[["name", "in", list(stock)], ["disabled", "=", 0]],
			fields=["name", "item_name", "item_group", "image", "stock_uom"],
			order_by="item_name asc, name asc",
			limit_page_length=0,
		)
		if stock
		else []
	)

	term = (search or "").strip().lower()
	scoped = []
	for row in rows:
		cats = _categories_of(row)
		if not cats:
			continue  # not one of the vault's categories
		if term and term not in f"{row.name} {row.item_name or ''} {row.item_group or ''}".lower():
			continue
		row.qty = stock.get(row.name, 0)
		row.categories = cats
		scoped.append(row)

	# Filter options with their counts, before the category itself is applied.
	options = []
	for section, entries in CATEGORIES:
		options.append(
			{
				"section": section,
				"count": sum(1 for row in scoped if section in row.categories),
				"items": [
					{"label": label, "count": sum(1 for row in scoped if label in row.categories)}
					for label, _groups, _pattern in entries
				],
			}
		)

	if category:
		scoped = [row for row in scoped if category in row.categories]

	with_image = sum(1 for row in scoped if row.image)
	if view == "with":
		matched = [row for row in scoped if row.image]
	elif view == "missing":
		matched = [row for row in scoped if not row.image]
	else:
		matched = scoped

	start = cint(start)
	page = matched[start : start + min(cint(page_length) or 60, MAX_PAGE)]
	for row in page:
		row.pop("categories", None)

	return {
		"items": page,
		"total": len(scoped),
		"with_image": with_image,
		"missing": len(scoped) - with_image,
		"matched": len(matched),
		"categories": options,
		"warehouse": ", ".join(_warehouses()) or WAREHOUSE_NAME,
		"can_write": bool(frappe.has_permission("Item", "write")),
	}


@frappe.whitelist(methods=["POST"])
def set_item_image(item: str, file_url: str):
	"""Point `Item.image` at an uploaded file, making that file public first."""
	frappe.has_permission("Item", "write", doc=item, throw=True)

	name = frappe.db.get_value(
		"File",
		{"file_url": file_url, "attached_to_doctype": "Item", "attached_to_name": item},
		"name",
		order_by="creation desc",
	) or frappe.db.get_value("File", {"file_url": file_url}, "name", order_by="creation desc")
	if not name:
		frappe.throw(_("Uploaded file {0} was not found.").format(file_url))

	file_doc = frappe.get_doc("File", name)
	if not (guess_type(file_doc.file_name or file_doc.file_url)[0] or "").startswith("image/"):
		frappe.throw(_("{0} is not an image.").format(file_doc.file_name))

	changed = False
	if cint(file_doc.is_private):
		file_doc.is_private = 0
		changed = True
	if file_doc.attached_to_doctype != "Item" or file_doc.attached_to_name != item:
		file_doc.attached_to_doctype = "Item"
		file_doc.attached_to_name = item
		changed = True
	if file_doc.attached_to_field != "image":
		file_doc.attached_to_field = "image"
		changed = True
	if changed:
		try:
			file_doc.save(ignore_permissions=True)
		except FileExistsError:
			frappe.throw(
				_("A public file named {0} already exists. Rename the image and upload it again.").format(
					file_doc.file_name
				)
			)

	frappe.get_doc("Item", item).db_set("image", file_doc.file_url)
	return {"item": item, "image": file_doc.file_url}


@frappe.whitelist(methods=["POST"])
def remove_item_image(item: str):
	"""Clear `Item.image`. The file itself stays in the File manager."""
	frappe.has_permission("Item", "write", doc=item, throw=True)
	frappe.get_doc("Item", item).db_set("image", None)
	return {"item": item, "image": None}
