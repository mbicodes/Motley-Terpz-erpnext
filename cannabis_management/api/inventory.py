"""
Public, cross-origin inventory feeds for the Shopify storefront "Inventory" pages.

GET /api/method/cannabis_management.api.inventory.get_<category>_stock
    category: solventless | distillate | hydrocarbon | fresh_frozen | edibles | packaged_goods

Response:
    {
      "category": "solventless",
      "title": "Solventless",
      "updated_at": "2026-12-02T10:00:00",
      "tiers": [
        {"name": "Tier 1 Rosin", "made_to_order": false, "notes": "...", "item_count": 29,
         "items": [{"item_code", "name", "lot", "badge", "category", "in_stock", "made_to_order",
                    "notes", "inventory_g", "available_g", "inventory_qty", "available_qty",
                    "uom", "image"}]}
      ]
    }

Tiers follow the business's category sheet (CATEGORIES below) and are always
returned, even when empty, so the storefront layout stays stable. An item shows
only when it is enabled, "Show in Dashboard" is ticked and "Hide from Client"
is not, and it has available stock (actual - reserved) in Main Storage - MTM
(Fresh Frozen: Hemet TSBC - TSBC).
Items with no available stock are never listed.
"""

import json
import re

import frappe
from frappe.utils import get_url, now_datetime, strip_html
from werkzeug.wrappers import Response

from cannabis_management.api.inventory_dashboard import RESERVED_SUBQUERY
from cannabis_management.api.live_menu import _clean_strain_name

CACHE_SECONDS = 60
WAREHOUSES = ("Main Storage - MTM",)  # default; a category may set its own "warehouses"

# Storefront category -> ordered tiers, per the business's category sheet.
#   groups:        Item Groups whose items feed the tier
#   match:         only items whose name contains one of these (case-insensitive)
#   made_to_order: label the tier/items as made to order (still needs stock to show)
# Items claimed by a tier with `match` are excluded from the other tiers in the
# same category (e.g. "LL Cold Cure - T1" shows under Coldcure, not Tier 1 Rosin).
CATEGORIES = {
    "solventless": {"title": "Solventless", "tiers": [
        {"name": "Coldcure", "groups": ["Tier 1 Plus", "Tier 1", "Tier 2", "Tier 3", "Food Grade"],
         "match": ["cold cure", "coldcure"]},
        {"name": "Tier 1+ Rosin", "groups": ["Tier 1 Plus"]},
        {"name": "Tier 1 Rosin", "groups": ["Tier 1"]},
        {"name": "Tier 2 Rosin", "groups": ["Tier 2"]},
        {"name": "Tier 3 Rosin", "groups": ["Tier 3"]},
        {"name": "Edible Grade (Food Grade)", "groups": ["Food Grade"]},
        {"name": "Vape Ready Rosin (VRR)", "groups": ["VRR"]},
        {"name": "Tier 1 VRR", "groups": ["VRR Tier 1"]},
        {"name": "Tier 2 VRR", "groups": ["VRR Tier 2"]},
        {"name": "Tier 3 VRR", "groups": ["VRR Tier 3"]},
    ]},
    "distillate": {"title": "Distillate", "tiers": [
        {"name": "Distillate", "groups": ["Distallate"]},
        {"name": "CAT 3", "groups": ["Distallate"], "match": ["cat 3"]},
        {"name": "CAT 4", "groups": ["Distallate"], "match": ["cat 4"]},
    ]},
    "hydrocarbon": {"title": "Hydrocarbon", "tiers": [
        {"name": "Liquid Live Resin", "groups": ["Liquid Live Resin"]},
        {"name": "Tier 1 LLR", "groups": ["LLR Tier 1"]},
        {"name": "Tier 2 LLR", "groups": ["LLR Tier 2"]},
        {"name": "Tier 3 LLR", "groups": ["LLR Tier 3"]},
    ]},
    # Fresh Frozen is stored at Hemet, not Main Storage, and its stock sits in the
    # SHO / BHO sub-groups (Untested and To Be Determined are not for sale yet).
    "fresh_frozen": {"title": "Fresh Frozen", "warehouses": ("Hemet TSBC - TSBC",), "tiers": [
        {"name": "Fresh Frozen", "groups": ["Fresh Frozen", "Fresh Frozen - SHO", "Fresh Frozen - BHO"]},
    ]},
    "edibles": {"title": "Edibles", "tiers": [
        {"name": "Gummies", "groups": ["Gummies"], "made_to_order": True},
    ]},
    "packaged_goods": {"title": "Packaged Goods", "tiers": [
        {"name": "Jarred Rosin", "groups": ["1g Jarred Rosin", "3g Jarred Rosin"], "made_to_order": True},
        {"name": "0.5g Carts", "groups": ["0.5g O2 Vape", "0.5G Vapes (Packaged)"], "made_to_order": True},
        {"name": "1g Carts", "groups": ["1g O2 Vapes", "1G Vapes (Packaged)"], "made_to_order": True},
    ]},
}

# Stock UOM -> grams. Count-based UOMs (Nos etc.) have no gram value.
TO_GRAMS = {"gram": 1.0, "grams": 1.0, "g": 1.0, "lbs": 453.592, "lb": 453.592, "pound": 453.592,
            "kg": 1000.0, "ounce": 28.3495, "oz": 28.3495, "grain": 0.0648}

# Optional item fields, used automatically once they exist on Item.
OPTIONAL_FIELDS = {"strain_type": "custom_strain_type", "badge": "custom_menu_badge"}


def _image_url(path):
    if not path:
        return None
    return path if path.startswith("http") else get_url(path)


def _description_note(item):
    desc = strip_html(item.description or "").strip()
    return "" if not desc or desc == (item.item_name or "").strip() else desc


_LOT_SUFFIX = re.compile(r"_(\d+)\s*(?:[-–].*)?$")


def _name_and_lot(item_name):
    """'Apple Scotti_10 - FF' -> ('Apple Scotti', '10'); names without a lot pass through."""
    m = _LOT_SUFFIX.search(item_name or "")
    if not m:
        return _clean_strain_name(item_name), None
    return _clean_strain_name(item_name[: m.start()]), m.group(1)


def _matches(item_name, needles):
    name = (item_name or "").lower()
    return any(n in name for n in needles)


def _build(category):
    cfg = CATEGORIES[category]
    all_groups = sorted({g for t in cfg["tiers"] for g in t["groups"]})

    group_meta = {
        g.name: g
        for g in frappe.get_all(
            "Item Group",
            filters={"name": ["in", all_groups]},
            fields=["name", "custom_dashboard_text as notes", "custom_min_quantity as min_qty"],
        )
    }

    item_cols = set(frappe.db.get_table_columns("Item"))
    extra = ", ".join(f"i.{col} AS {key}" for key, col in OPTIONAL_FIELDS.items() if col in item_cols)
    extra = (", " + extra) if extra else ""

    rows = frappe.db.sql(
        f"""
        SELECT i.item_code, i.item_name, i.item_group, i.description, i.image, i.stock_uom{extra},
               SUM(COALESCE(b.actual_qty, 0)) AS actual_qty,
               SUM(COALESCE(b.actual_qty, 0)) - SUM(COALESCE(sre.reserved_qty, 0)) AS available_qty
        FROM `tabItem` i
        LEFT JOIN `tabBin` b ON b.item_code = i.item_code AND b.warehouse IN %(warehouses)s
        LEFT JOIN ({RESERVED_SUBQUERY}) sre ON sre.item_code = b.item_code AND sre.warehouse = b.warehouse
        WHERE i.item_group IN %(groups)s
          AND i.disabled = 0 AND i.custom_show_in_dashboard = 1 AND i.custom_hide_from_client = 0
        GROUP BY i.item_code
        ORDER BY i.item_name
        """,
        {"warehouses": tuple(cfg.get("warehouses") or WAREHOUSES), "groups": tuple(all_groups)},
        as_dict=True,
    )

    # Items pulled into a name-matched tier are excluded from the other tiers.
    claimed = {
        r.item_code
        for t in cfg["tiers"] if t.get("match")
        for r in rows if r.item_group in t["groups"] and _matches(r.item_name, t["match"])
    }

    tiers = []
    for t in cfg["tiers"]:
        made_to_order = bool(t.get("made_to_order"))
        notes = next((group_meta[g].notes for g in t["groups"] if g in group_meta and group_meta[g].notes), "")
        items = []
        for r in rows:
            if r.item_group not in t["groups"]:
                continue
            if t.get("match"):
                if not _matches(r.item_name, t["match"]):
                    continue
            elif r.item_code in claimed:
                continue

            min_qty = float((group_meta.get(r.item_group) or {}).get("min_qty") or 0)
            available = max(float(r.available_qty or 0), 0.0)
            on_hand = max(float(r.actual_qty or 0), 0.0)
            in_stock = available > 0 and available >= min_qty
            if not in_stock:
                continue
            factor = TO_GRAMS.get((r.stock_uom or "").strip().lower())
            name, lot = _name_and_lot(r.item_name)
            items.append({
                "item_code": r.item_code,
                "name": name,
                "lot": lot,
                "badge": r.get("badge") or t["name"],
                "category": r.get("strain_type") or None,
                "in_stock": in_stock,
                "made_to_order": made_to_order,
                "notes": _description_note(r),
                "inventory_g": round(on_hand * factor, 1) if factor else None,
                "available_g": round(available * factor, 1) if factor else None,
                "inventory_qty": round(on_hand, 2),
                "available_qty": round(available, 2),
                "uom": r.stock_uom,
                "image": _image_url(r.image),
            })
        items.sort(key=lambda x: (not x["in_stock"], x["name"].lower()))
        tiers.append({
            "name": t["name"],
            "made_to_order": made_to_order,
            "notes": notes or "",
            "item_count": len(items),
            "items": items,
        })

    return {
        "category": category,
        "title": cfg["title"],
        "updated_at": now_datetime().isoformat(timespec="seconds"),
        "tiers": tiers,
    }


def _respond(category):
    key = f"public_inventory:{category}"
    payload = frappe.cache.get_value(key)
    if not payload:
        payload = json.dumps(_build(category), default=str)
        frappe.cache.set_value(key, payload, expires_in_sec=CACHE_SECONDS)
    return Response(
        payload,
        status=200,
        mimetype="application/json",
        headers={
            # Public, read-only data with no cookies/credentials -> any origin may read it.
            "Access-Control-Allow-Origin": "*",
            "Cache-Control": f"public, max-age={CACHE_SECONDS}",
        },
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_solventless_stock(**kwargs):
    return _respond("solventless")


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_distillate_stock(**kwargs):
    return _respond("distillate")


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_hydrocarbon_stock(**kwargs):
    return _respond("hydrocarbon")


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_fresh_frozen_stock(**kwargs):
    return _respond("fresh_frozen")


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_edibles_stock(**kwargs):
    return _respond("edibles")


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_packaged_goods_stock(**kwargs):
    return _respond("packaged_goods")
