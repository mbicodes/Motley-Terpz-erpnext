"""Batch Report and Close Batch for the Manufacturing Process page (M.Huzaifa spec, 2026-12-16).

A batch is a Project. The report adds up, per strain, the FF that went into the batch's bubble Work Orders, the bubble
they made, what was pressed and the rosin it gave, and the tiering of that rosin. Close Batch moves the batch's
finished output from Finished Goods - MTM to Main Storage - MTM in one Material Transfer and emails the report.
"""

import re

import frappe
from frappe import _
from frappe.utils import cint, flt, format_date, format_datetime, get_url, now_datetime

from cannabis_management.api.manufacturing_process import SUBPRIME_MICRONS, _micron_rows, _strain

FG_WAREHOUSE = "Finished Goods - MTM"
MAIN_STORAGE = "Main Storage - MTM"
HASH_OP, PRESS_OP = "Hash Processing", "Rosin Pressing"
DONE = ("Completed", "Closed")
# Primes and bricks stay in Finished Goods for now (spec: to be confirmed later whether they should move too).
KEEP_IN_FG_GROUPS = ("Primes", "Hash Bricks")
BRICK = "Brick"
CLOSE_ROLES = ("System Manager", "Manufacturing Manager", "Stock Manager")
SETTINGS = "Manufacturing Settings"
RECIPIENTS_FIELD = "custom_batch_report_recipients"
DEFAULT_RECIPIENTS = "muhammad@motleyterpz.com\nmatt@motleyterpz.com\ndaniel@motleyterpz.com\nleo@motleyterpz.com"
GRAMS_PER = {"gram": 1.0, "grams": 1.0, "g": 1.0, "gm": 1.0, "lbs": 453.592, "lb": 453.592, "pound": 453.592,
             "kg": 1000.0, "kilogram": 1000.0}
TIER_RE = re.compile(r"^tier ([123])\b", re.I)


# ---------------------------------------------------------------- report data

@frappe.whitelist()
def batch_projects(open_only=0):
    """Projects that have Work Orders, newest first. Read without Project permission (washers use the page)."""
    rows = frappe.db.sql(
        """
        SELECT p.name, p.project_name, IFNULL(p.custom_batch_closed, 0) AS closed, COUNT(wo.name) AS work_orders
        FROM `tabProject` p JOIN `tabWork Order` wo ON wo.project = p.name AND wo.docstatus < 2
        GROUP BY p.name, p.project_name, p.custom_batch_closed
        ORDER BY p.creation DESC
        """,
        as_dict=True,
    )
    if cint(open_only):
        rows = [r for r in rows if not cint(r.closed)]
    return rows


def _grams(qty, uom):
    return flt(qty) * GRAMS_PER.get((uom or "").strip().lower(), 1.0)


def _tier(item_group):
    m = TIER_RE.match(item_group or "")
    return "t" + m.group(1) if m else None


def build_report(project):
    p = frappe.db.get_value(
        "Project", project,
        ["name", "project_name", "company", "custom_dispatch_date", "custom_processing_type",
         "custom_expected_hash_pct", "custom_expected_rosin_pct", "custom_batch_closed", "custom_batch_closed_on",
         "custom_batch_closed_by", "custom_batch_transfer"],
        as_dict=True,
    )
    if not p:
        frappe.throw(_("Batch {0} not found.").format(project))

    wos = frappe.get_all(
        "Work Order",
        filters={"project": project, "docstatus": ["<", 2]},
        fields=["name", "production_item", "item_name", "status", "docstatus", "produced_qty", "qty",
                "material_request"],
        order_by="creation asc",
    )
    names = [w.name for w in wos] or [""]
    ops = {}
    for r in frappe.get_all("Work Order Operation", filters={"parent": ["in", names]}, fields=["parent", "operation"]):
        ops.setdefault(r.parent, set()).add(r.operation)
    rm = {}
    for r in frappe.get_all("Work Order Item", filters={"parent": ["in", names]},
                            fields=["parent", "item_code", "consumed_qty", "transferred_qty"]):
        rm.setdefault(r.parent, []).append(r)
    uoms = dict(frappe.get_all("Item", filters={"name": ["in", list({r.item_code for v in rm.values() for r in v}) or [""]]},
                               fields=["name", "stock_uom"], as_list=True))

    def stage(wo):
        o = ops.get(wo.name, set())
        return "bubble" if HASH_OP in o else "rosin" if PRESS_OP in o else "other"

    def done(wo):
        return wo.docstatus == 1 and wo.status in DONE

    def consumed_grams(wo):
        return sum(_grams(r.consumed_qty or 0, uoms.get(r.item_code)) for r in rm.get(wo.name, []))

    # strain of a run = its bubble item's strain, so a rosin item named differently still lands on the same row
    mr_strain = {}
    for w in wos:
        if stage(w) == "bubble" and w.material_request:
            mr_strain.setdefault(w.material_request, _strain(w.item_name))

    rows, pending = {}, []
    # a run counts as pressed once its rosin Work Order made rosin (a Closed press with nothing made does not)
    pressed_mrs = {w.material_request for w in wos if stage(w) == "rosin" and done(w) and flt(w.produced_qty) > 0}

    def row_for(strain, own=None):
        key = (strain or "").strip().lower() or "-"
        own = (own or "").strip()
        if key in rows and own.lower() == key and rows[key].strain.isupper() and not own.isupper():
            rows[key].strain = own  # 'TRIANGLE GMO - Bubble Hash' vs 'Triangle GMO - Rosin': show the mixed case
        if key not in rows:
            rows[key] = frappe._dict(strain=(strain or "").strip() or "-", ff_in=0.0, ff_pressed=0.0, bubble_out=0.0,
                                     prime=0.0, subprime=0.0, press_in=0.0, rosin_out=0.0, t1=0.0, t2=0.0, t3=0.0,
                                     work_orders=[], microns=False)
        return rows[key]

    rosin_wos = []
    for w in wos:
        st = stage(w)
        if not done(w):
            pending.append(frappe._dict(name=w.name, item_name=w.item_name, stage=st,
                                        status="Draft" if w.docstatus == 0 else w.status))
            continue
        if st == "other":
            continue
        strain = mr_strain.get(w.material_request) or _strain(w.item_name)
        row = row_for(strain, _strain(w.item_name))
        row.work_orders.append(w.name)
        if st == "bubble":
            ff = consumed_grams(w)
            row.ff_in += ff
            if w.material_request in pressed_mrs:
                row.ff_pressed += ff
            row.bubble_out += flt(w.produced_qty)
            for m in _micron_rows(w.name):
                row.microns = True
                if m.micron_size in SUBPRIME_MICRONS:
                    row.subprime += flt(m.grams_collected)
                else:
                    row.prime += flt(m.grams_collected)
        else:
            row.press_in += consumed_grams(w)
            row.rosin_out += flt(w.produced_qty)
            rosin_wos.append((w.name, row))

    _add_tiers(rosin_wos)

    exp_hash = flt(p.custom_expected_hash_pct)
    exp_rosin = flt(p.custom_expected_rosin_pct)
    exp_overall = flt(exp_hash * exp_rosin / 100, 4) if exp_hash and exp_rosin else 0.0
    out_rows = sorted(rows.values(), key=lambda r: r.strain.lower())
    for r in out_rows:
        _yields(r, exp_hash, exp_rosin, exp_overall)

    total = frappe._dict(strain="Total", work_orders=[], microns=any(r.microns for r in out_rows))
    for f in ("ff_in", "ff_pressed", "bubble_out", "prime", "subprime", "press_in", "rosin_out", "t1", "t2", "t3"):
        total[f] = sum(r[f] for r in out_rows)
    _yields(total, exp_hash, exp_rosin, exp_overall)

    return frappe._dict(
        project=p.name,
        project_name=p.project_name or p.name,
        company=p.company,
        dispatch_date=p.custom_dispatch_date,
        processing_type=p.custom_processing_type or "",
        expected_hash=exp_hash,
        expected_rosin=exp_rosin,
        expected_overall=exp_overall,
        strains=len(out_rows),
        work_order_count=len(wos),
        rows=out_rows,
        total=total,
        pending=pending,
        closed=cint(p.custom_batch_closed),
        closed_on=p.custom_batch_closed_on,
        closed_by=p.custom_batch_closed_by,
        transfer=p.custom_batch_transfer,
        generated=now_datetime(),
    )


def _add_tiers(rosin_wos):
    """Tier 1 / 2 / 3 grams from the tiering Conversion Entries of each completed rosin Work Order."""
    if not rosin_wos:
        return
    by_wo = dict(rosin_wos)
    ces = frappe.get_all(
        "Conversion Entry",
        filters={"custom_work_order": ["in", list(by_wo)], "docstatus": 1},
        fields=["name", "custom_work_order", "conversion_purpose"],
    )
    ces = [c for c in ces if c.conversion_purpose != BRICK]
    if not ces:
        return
    ce_wo = {c.name: c.custom_work_order for c in ces}
    fields = ["parent"] + [f"finished_good_{n}" for n in (1, 2, 3)] + [f"qty_fg_{n}" for n in (1, 2, 3)]
    items = frappe.get_all("Conversion Entry Item", filters={"parenttype": "Conversion Entry", "parent": ["in", list(ce_wo)]},
                           fields=fields)
    codes = {i.get(f"finished_good_{n}") for i in items for n in (1, 2, 3)} - {None, ""}
    groups = dict(frappe.get_all("Item", filters={"name": ["in", list(codes) or [""]]}, fields=["name", "item_group"],
                                 as_list=True))
    for i in items:
        row = by_wo[ce_wo[i.parent]]
        for n in (1, 2, 3):
            code = i.get(f"finished_good_{n}")
            tier = _tier(groups.get(code)) if code else None
            if tier:
                row[tier] += flt(i.get(f"qty_fg_{n}"))


def _pct(num, den):
    return flt(num) / flt(den) * 100 if flt(den) > 0 and flt(num) > 0 else None


def _yields(r, exp_hash, exp_rosin, exp_overall):
    r.ff_to_bubble = _pct(r.bubble_out, r.ff_in)
    r.bubble_to_rosin = _pct(r.rosin_out, r.press_in)
    r.ff_to_rosin = _pct(r.rosin_out, r.ff_pressed)
    r.low_bubble = bool(exp_hash and r.ff_to_bubble is not None and r.ff_to_bubble < exp_hash)
    r.low_rosin = bool(exp_rosin and r.bubble_to_rosin is not None and r.bubble_to_rosin < exp_rosin)
    r.low_overall = bool(exp_overall and r.ff_to_rosin is not None and r.ff_to_rosin < exp_overall)
    r.low = r.low_bubble or r.low_rosin or r.low_overall


# ---------------------------------------------------------------- rendering

def _g(v, dec=1):
    return "{:,.{}f}".format(flt(v), dec) if flt(v) else "–"


def _p(v):
    return "{:.2f}%".format(v) if v is not None else "–"


REPORT_TEMPLATE = """
<div class="br-wrap{% if pdf %} br-pdf{% endif %}">
<style>
.br-wrap { font-family: Inter, -apple-system, "DejaVu Sans", Arial, sans-serif; color: #1f2328; font-size: 12px; }
.br-wrap h2 { font-size: 18px; margin: 0 0 2px; }
.br-wrap .br-sub { color: #6a737d; margin-bottom: 12px; }
.br-wrap table { border-collapse: collapse; width: 100%; }
.br-wrap table.br-head td { padding: 4px 10px 4px 0; vertical-align: top; border: 0; }
.br-wrap table.br-head .br-k { color: #6a737d; font-size: 11px; }
.br-wrap table.br-head .br-v { font-size: 15px; font-weight: 600; }
.br-wrap table.br-t { margin-top: 12px; }
.br-wrap table.br-t th { background: #f3f0f8; text-align: left; font-size: 11px; padding: 6px 6px; border: 1px solid #ddd; }
.br-wrap table.br-t td { padding: 5px 6px; border: 1px solid #e3e3e3; }
.br-wrap table.br-t th.n, .br-wrap table.br-t td.n { text-align: right; white-space: nowrap; }
.br-wrap tr.br-low td { background: #fdecec; }
.br-wrap td.br-bad { color: #c0262d; font-weight: 600; }
.br-wrap tr.br-total td { font-weight: 700; background: #f6f6f6; }
.br-wrap .br-wo a { color: #6f2dbd; text-decoration: none; white-space: nowrap; }
.br-wrap td.br-strain { white-space: nowrap; font-weight: 600; }
.br-wrap td.br-wo { min-width: 300px; font-size: 11px; }
.br-wrap .br-note { color: #6a737d; font-size: 11px; margin-top: 6px; }
.br-wrap h3 { font-size: 14px; margin: 16px 0 4px; }
.br-wrap.br-pdf { font-size: 10px; }
.br-wrap.br-pdf table.br-t td, .br-wrap.br-pdf table.br-t th { padding: 3px 4px; }
.br-wrap.br-pdf table.br-t th { font-size: 9px; }
.br-wrap table.br-wol td { font-size: 10px; }
.br-wrap .br-closed { display: inline-block; background: #e8f5e9; color: #1b5e20; padding: 2px 8px; border-radius: 6px; font-size: 11px; }
</style>
<h2>Batch Report – {{ r.project_name }}</h2>
<div class="br-sub">{{ r.project }}{% if r.company %} · {{ r.company }}{% endif %} · generated {{ generated }}
{% if r.closed %} · <span class="br-closed">Closed {{ closed_on }}{% if r.transfer %} · {{ r.transfer }}{% endif %}</span>{% endif %}</div>
<table class="br-head">
<tr>
 <td><div class="br-k">Dispatch Date</div><div class="br-v">{{ dispatch }}</div></td>
 <td><div class="br-k">Processing Type</div><div class="br-v">{{ r.processing_type or "–" }}</div></td>
 <td><div class="br-k">Strains</div><div class="br-v">{{ r.strains }}</div></td>
 <td><div class="br-k">Work Orders</div><div class="br-v">{{ r.work_order_count }}{% if r.pending %} ({{ r.pending|length }} pending){% endif %}</div></td>
</tr>
<tr>
 <td><div class="br-k">Total FF In</div><div class="br-v">{{ g(t.ff_in, 0) }} g / {{ lbs }} lbs</div></td>
 <td><div class="br-k">Total Bubble Out</div><div class="br-v">{{ g(t.bubble_out, 0) }} g</div></td>
 <td><div class="br-k">Total Bubble to Press</div><div class="br-v">{{ g(t.press_in, 0) }} g</div></td>
 <td><div class="br-k">Total Rosin Out</div><div class="br-v">{{ g(t.rosin_out, 0) }} g</div></td>
</tr>
<tr>
 <td><div class="br-k">FF → Bubble (expected {{ p(r.expected_hash or None) }})</div><div class="br-v{% if t.low_bubble %} br-bad{% endif %}">{{ p(t.ff_to_bubble) }}</div></td>
 <td><div class="br-k">Bubble → Rosin, of bubble pressed (expected {{ p(r.expected_rosin or None) }})</div><div class="br-v{% if t.low_rosin %} br-bad{% endif %}">{{ p(t.bubble_to_rosin) }}</div></td>
 <td><div class="br-k">FF → Rosin (expected {{ p(r.expected_overall or None) }})</div><div class="br-v{% if t.low_overall %} br-bad{% endif %}">{{ p(t.ff_to_rosin) }}</div></td>
 <td></td>
</tr>
</table>
<table class="br-t">
<thead><tr>
 <th>Strain</th><th class="n">FF In (g)</th><th class="n">Bubble Out (g)</th><th class="n">Prime (g)</th><th class="n">Subprime (g)</th>
 <th class="n">FF → Bubble</th><th class="n">Bubble to Press (g)</th><th class="n">Rosin Out (g)</th><th class="n">Bubble → Rosin</th>
 <th class="n">FF → Rosin</th><th class="n">Tier 1 (g)</th><th class="n">Tier 2 (g)</th><th class="n">Tier 3 (g)</th>{% if not pdf %}<th>Work Orders</th>{% endif %}
</tr></thead>
<tbody>
{% for row in r.rows %}
<tr{% if row.low %} class="br-low"{% endif %}>
 <td class="br-strain">{{ row.strain }}</td>
 <td class="n">{{ g(row.ff_in) }}</td><td class="n">{{ g(row.bubble_out) }}</td>
 <td class="n">{{ g(row.prime) if row.microns else "–" }}</td><td class="n">{{ g(row.subprime) if row.microns else "–" }}</td>
 <td class="n{% if row.low_bubble %} br-bad{% endif %}">{{ p(row.ff_to_bubble) }}</td>
 <td class="n">{{ g(row.press_in) }}</td><td class="n">{{ g(row.rosin_out) }}</td>
 <td class="n{% if row.low_rosin %} br-bad{% endif %}">{{ p(row.bubble_to_rosin) }}</td>
 <td class="n{% if row.low_overall %} br-bad{% endif %}">{{ p(row.ff_to_rosin) }}</td>
 <td class="n">{{ g(row.t1) }}</td><td class="n">{{ g(row.t2) }}</td><td class="n">{{ g(row.t3) }}</td>
 {% if not pdf %}<td class="br-wo">{% for w in row.work_orders %}<a href="{{ base }}/app/work-order/{{ w }}" target="_blank">{{ w }}</a>{% if not loop.last %}, {% endif %}{% endfor %}</td>{% endif %}
</tr>
{% else %}
<tr><td colspan="{{ 13 if pdf else 14 }}">No completed Work Orders yet.</td></tr>
{% endfor %}
{% if r.rows %}
<tr class="br-total">
 <td>Total</td><td class="n">{{ g(t.ff_in) }}</td><td class="n">{{ g(t.bubble_out) }}</td>
 <td class="n">{{ g(t.prime) if t.microns else "–" }}</td><td class="n">{{ g(t.subprime) if t.microns else "–" }}</td>
 <td class="n">{{ p(t.ff_to_bubble) }}</td><td class="n">{{ g(t.press_in) }}</td><td class="n">{{ g(t.rosin_out) }}</td>
 <td class="n">{{ p(t.bubble_to_rosin) }}</td><td class="n">{{ p(t.ff_to_rosin) }}</td>
 <td class="n">{{ g(t.t1) }}</td><td class="n">{{ g(t.t2) }}</td><td class="n">{{ g(t.t3) }}</td>{% if not pdf %}<td></td>{% endif %}
</tr>
{% endif %}
</tbody>
</table>
<div class="br-note">Rows in red are below the batch's expected yield. Runs of the same strain are added together.
FF → Rosin counts only the FF of runs that have been pressed. Prime / Subprime come from the Micron Collection entries on Hash Processing.</div>
{% if pdf and r.rows %}
<h3>Work Orders</h3>
<table class="br-t br-wol">
{% for row in r.rows %}<tr><td style="width:130px">{{ row.strain }}</td><td>{{ row.work_orders|join(", ") }}</td></tr>{% endfor %}
</table>
{% endif %}
{% if r.pending %}
<h3>Pending Work Orders ({{ r.pending|length }}) – left out of the yields</h3>
<table class="br-t">
<thead><tr><th>Work Order</th><th>Item</th><th>Stage</th><th>Status</th></tr></thead>
<tbody>
{% for w in r.pending %}
<tr><td class="br-wo"><a href="{{ base }}/app/work-order/{{ w.name }}" target="_blank">{{ w.name }}</a></td><td>{{ w.item_name }}</td>
<td>{{ stages.get(w.stage, w.stage) }}</td><td>{{ w.status }}</td></tr>
{% endfor %}
</tbody>
</table>
{% endif %}
</div>
"""

STAGE_LABELS = {"bubble": "Bubble", "rosin": "Rosin", "other": "Other"}


def render_report(r, pdf=False):
    return frappe.render_template(REPORT_TEMPLATE, {
        "pdf": pdf,
        "r": r,
        "t": r.total,
        "g": _g,
        "p": _p,
        "lbs": "{:,.2f}".format(flt(r.total.ff_in) / GRAMS_PER["lbs"]),
        "dispatch": format_date(r.dispatch_date) if r.dispatch_date else "–",
        "generated": format_datetime(r.generated, "MM/dd/yyyy HH:mm"),
        "closed_on": format_datetime(r.closed_on, "MM/dd/yyyy HH:mm") if r.closed_on else "",
        "base": get_url(),
        "stages": STAGE_LABELS,
    })


@frappe.whitelist()
def get_batch_report(project):
    r = build_report(project)
    return {"html": render_report(r), "project_name": r.project_name, "pending": len(r.pending),
            "closed": r.closed, "can_close": _can_close()}


def _pdf(r):
    from frappe.utils.pdf import get_pdf

    html = "<!DOCTYPE html><html><head><meta charset='utf-8'></head><body>{0}</body></html>".format(render_report(r, pdf=True))
    return get_pdf(html, {"orientation": "Landscape", "page-size": "Letter", "margin-top": "10mm",
                          "margin-bottom": "10mm", "margin-left": "8mm", "margin-right": "8mm", "dpi": "300"})


def _xlsx(r):
    from frappe.utils.xlsxutils import make_xlsx

    def n(v, dec=1):
        return flt(v, dec) if v is not None else None

    t = r.total
    data = [
        ["Batch Report", r.project_name, r.project],
        ["Dispatch Date", format_date(r.dispatch_date) if r.dispatch_date else "", "Processing Type", r.processing_type],
        ["Strains", r.strains, "Work Orders", r.work_order_count, "Pending", len(r.pending)],
        ["Total FF In (g)", n(t.ff_in), "Total FF In (lbs)", n(flt(t.ff_in) / GRAMS_PER["lbs"], 2),
         "Total Bubble Out (g)", n(t.bubble_out), "Total Bubble to Press (g)", n(t.press_in), "Total Rosin Out (g)", n(t.rosin_out)],
        ["FF → Bubble %", n(t.ff_to_bubble, 2), "Expected Hash %", r.expected_hash],
        ["Bubble → Rosin %", n(t.bubble_to_rosin, 2), "Expected Rosin %", r.expected_rosin],
        ["FF → Rosin %", n(t.ff_to_rosin, 2), "Expected FF → Rosin %", n(r.expected_overall, 3)],
        [],
        ["Strain", "FF In (g)", "Bubble Out (g)", "Prime (g)", "Subprime (g)", "FF → Bubble %", "Bubble to Press (g)",
         "Rosin Out (g)", "Bubble → Rosin %", "FF → Rosin %", "Tier 1 (g)", "Tier 2 (g)", "Tier 3 (g)",
         "Below expected", "Work Orders"],
    ]
    for row in r.rows + ([t] if r.rows else []):
        data.append([
            row.strain, n(row.ff_in), n(row.bubble_out), n(row.prime) if row.microns else None,
            n(row.subprime) if row.microns else None, n(row.ff_to_bubble, 2), n(row.press_in), n(row.rosin_out),
            n(row.bubble_to_rosin, 2), n(row.ff_to_rosin, 2), n(row.t1), n(row.t2), n(row.t3),
            "Yes" if row.low and row is not t else "", ", ".join(row.work_orders),
        ])
    if r.pending:
        data += [[], ["Pending Work Orders (left out of yields)"], ["Work Order", "Item", "Stage", "Status"]]
        data += [[w.name, w.item_name, STAGE_LABELS.get(w.stage, w.stage), w.status] for w in r.pending]
    return make_xlsx(data, "Batch Report").getvalue()


def _file_base(r):
    return "Batch Report - {0}".format(re.sub(r"[^\w .#-]+", "", r.project_name or r.project).strip())


@frappe.whitelist()
def download_batch_report(project, fmt="pdf"):
    r = build_report(project)
    if fmt == "xlsx":
        frappe.response.filename = _file_base(r) + ".xlsx"
        frappe.response.filecontent = _xlsx(r)
        frappe.response.type = "download"
    else:
        frappe.response.filename = _file_base(r) + ".pdf"
        frappe.response.filecontent = _pdf(r)
        frappe.response.type = "pdf"


# ---------------------------------------------------------------- email

def _recipients():
    raw = frappe.db.get_single_value(SETTINGS, RECIPIENTS_FIELD) if frappe.get_meta(SETTINGS).has_field(RECIPIENTS_FIELD) else ""
    emails = [e.strip() for e in re.split(r"[\s,;]+", raw or "") if e.strip()]
    if not emails:
        frappe.throw(_("Add batch report recipients in settings."))
    return list(dict.fromkeys(emails))


EMAIL_TEMPLATE = """
<p>Batch report for <b>{{ r.project_name }}</b> ({{ r.project }}).</p>
<table cellpadding="4" style="border-collapse:collapse">
<tr><td>Total FF In</td><td><b>{{ g(t.ff_in, 0) }} g</b> ({{ lbs }} lbs)</td></tr>
<tr><td>Total Bubble Out</td><td><b>{{ g(t.bubble_out, 0) }} g</b></td></tr>
<tr><td>Total Bubble to Press</td><td><b>{{ g(t.press_in, 0) }} g</b></td></tr>
<tr><td>Total Rosin Out</td><td><b>{{ g(t.rosin_out, 0) }} g</b></td></tr>
<tr><td>FF → Bubble</td><td><b>{{ p(t.ff_to_bubble) }}</b> (expected {{ p(r.expected_hash or None) }})</td></tr>
<tr><td>Bubble → Rosin</td><td><b>{{ p(t.bubble_to_rosin) }}</b> (expected {{ p(r.expected_rosin or None) }})</td></tr>
<tr><td>FF → Rosin</td><td><b>{{ p(t.ff_to_rosin) }}</b> (expected {{ p(r.expected_overall or None) }})</td></tr>
</table>
{% if transfer %}<p>Moved to {{ main_storage }} in Material Transfer <a href="{{ base }}/app/stock-entry/{{ transfer }}">{{ transfer }}</a>.</p>{% endif %}
{% if r.pending %}<p>{{ r.pending|length }} Work Order(s) still pending, left out of the yields.</p>{% endif %}
<p>The full report is attached as PDF and Excel.</p>
"""


def send_batch_email(project, transfer=None):
    recipients = _recipients()
    r = build_report(project)
    body = frappe.render_template(EMAIL_TEMPLATE, {
        "r": r, "t": r.total, "g": _g, "p": _p, "transfer": transfer, "main_storage": MAIN_STORAGE, "base": get_url(),
        "lbs": "{:,.2f}".format(flt(r.total.ff_in) / GRAMS_PER["lbs"]),
    })
    base = _file_base(r)
    frappe.sendmail(
        recipients=recipients,
        subject="Batch Report - {0}".format(r.project_name),
        message=body,
        attachments=[{"fname": base + ".pdf", "fcontent": _pdf(r)}, {"fname": base + ".xlsx", "fcontent": _xlsx(r)}],
        reference_doctype="Project",
        reference_name=project,
    )
    return recipients


@frappe.whitelist()
def email_batch_report(project):
    if not frappe.db.exists("Project", project):
        frappe.throw(_("Batch {0} not found.").format(project))
    return {"recipients": send_batch_email(project)}


# ---------------------------------------------------------------- close batch

def _can_close():
    return bool(set(frappe.get_roles()) & set(CLOSE_ROLES))


def _close_checks(project):
    if not _can_close():
        frappe.throw(_("Only a Manufacturing Manager or Stock Manager can close a batch."), frappe.PermissionError)
    if not frappe.db.exists("Project", project):
        frappe.throw(_("Batch {0} not found.").format(project))
    if cint(frappe.db.get_value("Project", project, "custom_batch_closed")):
        frappe.throw(_("This batch has already been closed."))
    open_wos = frappe.get_all(
        "Work Order",
        filters={"project": project, "docstatus": ["<", 2]},
        fields=["name", "item_name", "status", "docstatus"],
        order_by="creation asc",
    )
    open_wos = [w for w in open_wos if not (w.docstatus == 1 and w.status in DONE)]
    if open_wos:
        lines = "".join(
            "<li>{0} – {1} ({2})</li>".format(w.name, frappe.utils.escape_html(w.item_name or ""),
                                             "Draft" if w.docstatus == 0 else w.status)
            for w in open_wos
        )
        frappe.throw(_("Complete or close all Work Orders before closing the batch.") + "<ul>" + lines + "</ul>",
                     title=_("Close Batch"))
    _recipients()


def batch_stock(project):
    """What the batch still holds in Finished Goods - MTM, per item: the batch's own ledger there (entries of its Work
    Orders, of its tiering / brick Conversion Entries, and anything tagged with the Project), capped by the stock that
    is actually there so other batches' stock stays put. Primes and bricks are left out."""
    wos = frappe.get_all("Work Order", filters={"project": project, "docstatus": 1}, pluck="name")
    ces = frappe.get_all("Conversion Entry", filters={"docstatus": 1, "project": project}, pluck="name")
    if wos:
        ces += frappe.get_all("Conversion Entry", filters={"docstatus": 1, "custom_work_order": ["in", wos]}, pluck="name")
    vouchers = set()
    if wos:
        vouchers |= set(frappe.get_all("Stock Entry", filters={"docstatus": 1, "work_order": ["in", wos]}, pluck="name"))
    if ces:
        vouchers |= set(frappe.get_all("Stock Entry", filters={"docstatus": 1, "custom_conversion_entry_reference": ["in", list(set(ces))]},
                                       pluck="name"))
    rows = frappe.db.sql(
        """
        SELECT sle.item_code, SUM(sle.actual_qty) AS qty
        FROM `tabStock Ledger Entry` sle
        WHERE sle.warehouse = %(wh)s AND sle.is_cancelled = 0
          AND (sle.project = %(project)s OR (sle.voucher_type = 'Stock Entry' AND sle.voucher_no IN %(vouchers)s))
        GROUP BY sle.item_code
        """,
        {"wh": FG_WAREHOUSE, "project": project, "vouchers": tuple(vouchers) or ("",)},
        as_dict=True,
    )
    out = []
    for r in rows:
        net = flt(r.qty, 3)
        if net <= 0.0005:
            continue
        item = frappe.db.get_value("Item", r.item_code, ["item_name", "item_group", "stock_uom"], as_dict=True) or frappe._dict()
        if item.item_group in KEEP_IN_FG_GROUPS:
            continue
        in_fg = flt(frappe.db.get_value("Bin", {"item_code": r.item_code, "warehouse": FG_WAREHOUSE}, "actual_qty"), 3)
        qty = flt(min(net, in_fg), 3)
        if qty <= 0.0005:
            continue
        out.append(frappe._dict(
            item_code=r.item_code, item_name=item.item_name or r.item_code, item_group=item.item_group or "",
            uom=item.stock_uom or "", batch_qty=net, in_fg=in_fg, qty=qty, package=_package(r.item_code, project),
        ))
    out.sort(key=lambda x: (x.item_group, x.item_name))
    return out


def _package(item_code, project):
    """The active METRC package holding this item in Finished Goods (the batch's own first), if any."""
    if not frappe.db.exists("DocType", "Metrc Package"):
        return None
    rows = frappe.get_all(
        "Metrc Package",
        filters={"item_code": item_code, "warehouse": FG_WAREHOUSE, "status": "Active"},
        fields=["name", "project"],
        order_by="creation asc",
    )
    mine = [r.name for r in rows if r.project == project]
    return (mine or [r.name for r in rows] or [None])[0]


@frappe.whitelist()
def close_batch_preview(project):
    _close_checks(project)
    rows = batch_stock(project)
    if not rows:
        frappe.throw(_("No batch stock found in Finished Goods."))
    return {
        "project": project,
        "project_name": frappe.db.get_value("Project", project, "project_name") or project,
        "from_warehouse": FG_WAREHOUSE,
        "to_warehouse": MAIN_STORAGE,
        "recipients": _recipients(),
        "rows": rows,
    }


@frappe.whitelist(methods=["POST"])
def close_batch(project, rows):
    rows = frappe.parse_json(rows) if isinstance(rows, str) else (rows or [])
    frappe.db.sql("select name from `tabProject` where name = %s for update", project)
    _close_checks(project)
    available = {r.item_code: r for r in batch_stock(project)}
    if not available:
        frappe.throw(_("No batch stock found in Finished Goods."))

    picked = {}
    for row in rows:
        code, qty = (row or {}).get("item_code"), flt((row or {}).get("qty"), 3)
        if not code or qty <= 0:
            continue
        if code not in available:
            frappe.throw(_("{0} is not batch stock in Finished Goods.").format(code))
        picked[code] = flt(picked.get(code, 0) + qty, 3)
    if not picked:
        frappe.throw(_("Tick at least one item to move."))
    for code, qty in picked.items():
        if qty > available[code].qty + 0.0005:
            frappe.throw(_("Qty exceeds stock in Finished Goods.") + " {0}: {1} > {2}".format(code, qty, available[code].qty))

    company = frappe.db.get_value("Warehouse", FG_WAREHOUSE, "company")
    se = frappe.new_doc("Stock Entry")
    se.stock_entry_type = "Material Transfer"
    se.purpose = "Material Transfer"
    se.company = company
    se.project = project
    se.from_warehouse = FG_WAREHOUSE
    se.to_warehouse = MAIN_STORAGE
    se.remarks = "Close Batch {0}: batch output moved from {1} to {2}.".format(project, FG_WAREHOUSE, MAIN_STORAGE)
    for code, qty in picked.items():
        a = available[code]
        se.append("items", {
            "item_code": code, "qty": qty, "uom": a.uom, "stock_uom": a.uom, "conversion_factor": 1,
            "s_warehouse": FG_WAREHOUSE, "t_warehouse": MAIN_STORAGE, "project": project,
        })
    se.flags.ignore_permissions = True
    se.insert()
    se.submit()
    _carry_packages(se, available)

    frappe.db.set_value("Project", project, {
        "custom_batch_closed": 1,
        "custom_batch_closed_on": now_datetime(),
        "custom_batch_closed_by": frappe.session.user,
        "custom_batch_transfer": se.name,
    })
    frappe.db.commit()

    emailed, email_error = [], None
    try:
        emailed = send_batch_email(project, transfer=se.name)
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()
        email_error = _("The batch is closed and the stock moved, but the email could not be queued. Use Email on the Batch Report.")
        frappe.log_error(title="Close Batch email failed: {0}".format(project))
    return {"stock_entry": se.name, "emailed": emailed, "email_error": email_error}


def _carry_packages(se, available):
    """METRC: a move inside the licence keeps the package. Stamp both ledger rows with it and, when the whole
    package moved, point the package at Main Storage."""
    for d in se.items:
        pkg = available[d.item_code].package
        if not pkg:
            continue
        frappe.db.sql(
            """update `tabStock Ledger Entry` set custom_metrc_package = %s
            where voucher_type = 'Stock Entry' and voucher_no = %s and voucher_detail_no = %s and is_cancelled = 0""",
            (pkg, se.name, d.name),
        )
        if flt(frappe.db.get_value("Metrc Package", pkg, "quantity")) <= flt(d.transfer_qty) + 0.0005:
            frappe.db.set_value("Metrc Package", pkg, "warehouse", MAIN_STORAGE, update_modified=False)


# ---------------------------------------------------------------- install

def install():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    create_custom_fields({
        "Project": [
            {"fieldname": "custom_batch_close_section", "label": "Batch Close", "fieldtype": "Section Break",
             "insert_after": "custom_expected_rosin_pct", "collapsible": 1},
            {"fieldname": "custom_batch_closed", "label": "Batch Closed", "fieldtype": "Check", "read_only": 1,
             "no_copy": 1, "insert_after": "custom_batch_close_section",
             "description": "Set by Close Batch on the Manufacturing Process page."},
            {"fieldname": "custom_batch_closed_on", "label": "Batch Closed On", "fieldtype": "Datetime", "read_only": 1,
             "no_copy": 1, "insert_after": "custom_batch_closed"},
            {"fieldname": "custom_batch_close_cb", "fieldtype": "Column Break", "insert_after": "custom_batch_closed_on"},
            {"fieldname": "custom_batch_closed_by", "label": "Batch Closed By", "fieldtype": "Link", "options": "User",
             "read_only": 1, "no_copy": 1, "insert_after": "custom_batch_close_cb"},
            {"fieldname": "custom_batch_transfer", "label": "Batch Transfer", "fieldtype": "Link",
             "options": "Stock Entry", "read_only": 1, "no_copy": 1, "insert_after": "custom_batch_closed_by"},
        ],
        SETTINGS: [
            {"fieldname": "custom_batch_report_section", "label": "Batch Report", "fieldtype": "Section Break",
             "insert_after": "add_corrective_operation_cost_in_finished_good_valuation"},
            {"fieldname": RECIPIENTS_FIELD, "label": "Batch Report Recipients", "fieldtype": "Small Text",
             "insert_after": "custom_batch_report_section",
             "description": "Emails that get the Batch Report on Close Batch, one per line."},
        ],
    }, ignore_validate=True)
    if not (frappe.db.get_single_value(SETTINGS, RECIPIENTS_FIELD) or "").strip():
        frappe.db.set_single_value(SETTINGS, RECIPIENTS_FIELD, DEFAULT_RECIPIENTS)
