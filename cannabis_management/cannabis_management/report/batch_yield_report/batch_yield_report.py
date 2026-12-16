import frappe
from frappe import _
from frappe.utils import escape_html, flt

from cannabis_management.api.batch_report import STAGE_LABELS, build_report


def execute(filters=None):
    filters = frappe._dict(filters or {})
    if not filters.project:
        return _columns(), []
    r = build_report(filters.project)
    data = [_row(x) for x in r.rows]
    if r.rows:
        total = _row(r.total)
        total.update(is_total=1, low=0, low_bubble=0, low_rosin=0, low_overall=0)
        data.append(total)
    return _columns(), data, _message(r), None, _summary(r)


def _row(x):
    return {
        "strain": x.strain, "ff_in": flt(x.ff_in, 1), "bubble_out": flt(x.bubble_out, 1),
        "prime": flt(x.prime, 1) if x.microns else None, "subprime": flt(x.subprime, 1) if x.microns else None,
        "ff_to_bubble": x.ff_to_bubble, "press_in": flt(x.press_in, 1), "rosin_out": flt(x.rosin_out, 1),
        "bubble_to_rosin": x.bubble_to_rosin, "ff_to_rosin": x.ff_to_rosin,
        "t1": flt(x.t1, 1), "t2": flt(x.t2, 1), "t3": flt(x.t3, 1), "work_orders": ", ".join(x.work_orders),
        "low": int(bool(x.low)), "low_bubble": int(bool(x.low_bubble)), "low_rosin": int(bool(x.low_rosin)),
        "low_overall": int(bool(x.low_overall)),
    }


def _columns():
    g = lambda f, l, w=110: {"fieldname": f, "label": _(l), "fieldtype": "Float", "precision": 1, "width": w}
    pc = lambda f, l: {"fieldname": f, "label": _(l), "fieldtype": "Percent", "width": 110}
    return [
        {"fieldname": "strain", "label": _("Strain"), "fieldtype": "Data", "width": 160},
        g("ff_in", "FF In (g)"), g("bubble_out", "Bubble Out (g)"), g("prime", "Prime (g)", 95),
        g("subprime", "Subprime (g)", 105), pc("ff_to_bubble", "FF → Bubble %"), g("press_in", "Bubble to Press (g)", 135),
        g("rosin_out", "Rosin Out (g)"), pc("bubble_to_rosin", "Bubble → Rosin %"), pc("ff_to_rosin", "FF → Rosin %"),
        g("t1", "Tier 1 (g)", 95), g("t2", "Tier 2 (g)", 95), g("t3", "Tier 3 (g)", 95),
        {"fieldname": "work_orders", "label": _("Work Orders"), "fieldtype": "Data", "width": 300},
    ]


def _summary(r):
    t = r.total
    pct = lambda v: flt(v, 2) if v is not None else 0
    ind = lambda low: "Red" if low else "Green"
    return [
        {"label": _("Dispatch Date"), "value": frappe.format(r.dispatch_date, {"fieldtype": "Date"}) or "–", "datatype": "Data"},
        {"label": _("Processing Type"), "value": r.processing_type or "–", "datatype": "Data"},
        {"label": _("Strains"), "value": r.strains, "datatype": "Int"},
        {"label": _("Work Orders"), "value": r.work_order_count, "datatype": "Int"},
        {"label": _("Total FF In (g)"), "value": flt(t.ff_in, 0), "datatype": "Float"},
        {"label": _("Total FF In (lbs)"), "value": flt(flt(t.ff_in) / 453.592, 2), "datatype": "Float"},
        {"label": _("Total Bubble Out (g)"), "value": flt(t.bubble_out, 0), "datatype": "Float"},
        {"label": _("Total Bubble to Press (g)"), "value": flt(t.press_in, 0), "datatype": "Float"},
        {"label": _("Total Rosin Out (g)"), "value": flt(t.rosin_out, 0), "datatype": "Float"},
        {"label": _("FF → Bubble % (exp {0})").format(r.expected_hash), "value": pct(t.ff_to_bubble), "datatype": "Percent", "indicator": ind(t.low_bubble)},
        {"label": _("Bubble → Rosin % (exp {0})").format(r.expected_rosin), "value": pct(t.bubble_to_rosin), "datatype": "Percent", "indicator": ind(t.low_rosin)},
        {"label": _("FF → Rosin % (exp {0})").format(flt(r.expected_overall, 3)), "value": pct(t.ff_to_rosin), "datatype": "Percent", "indicator": ind(t.low_overall)},
    ]


def _message(r):
    if not r.pending:
        return None
    lines = "".join(
        "<li><a href='/app/work-order/{0}'>{0}</a> – {1} · {2} · {3}</li>".format(
            w.name, escape_html(w.item_name or ""), STAGE_LABELS.get(w.stage, w.stage), w.status)
        for w in r.pending
    )
    return "<b>{0}</b><ul>{1}</ul>".format(_("Pending Work Orders – left out of the yields"), lines)
