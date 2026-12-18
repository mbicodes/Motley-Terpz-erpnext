frappe.pages['management-reports'].on_page_load = function (wrapper) {
    var page = frappe.ui.make_app_page({ parent: wrapper, title: 'MTM & TSBC Management Reports', single_column: true });
    wrapper.page = page;
    var API = 'cannabis_management.api.management_reports.';
    // main tabs always shown; DETAIL tabs only with "Detail Financials" ticked
    var TABS = {
        MTM: [['notes', 'Notes'], ['dash', 'Dashboard'], ['costing', 'Costing & Break-even']],
        TSBC: [['notes', 'Notes'], ['dash', 'Dashboard'], ['sp', 'SP & Cost Analysis']],
    };
    var DETAIL = {
        MTM: [['pl', 'P&L MTM'], ['analysis', 'Analysis'], ['vc', 'Variable Cost']],
        TSBC: [['pl', 'P&L TSBC'], ['analysis', 'Analysis'], ['hpl', 'Harvest wise P&L'], ['vc', 'Variable Cost']],
    };
    // open: per-head expand state set by the user; heads not in it follow allOpen ("Expand all" / "Heads only")
    var state = { tab: 'notes', data: null, seq: 0, sub: 'month', open: {}, allOpen: true };

    page.main.html(
        '<div class="mr-root">' +
        '<div class="mr-sub">Live from the ERP: P&L from the General Ledger, Amount Paid from submitted Sales Invoices. ' +
        'Variable Cost figures are typed inputs (editable, every change logged).</div>' +
        '<div class="mr-filters"></div><div class="mr-status"></div><div class="mr-tabs"></div><div class="mr-body"></div></div>');
    var $root = page.main.find('.mr-root'), $body = $root.find('.mr-body');

    // ------------------------------------------------------------ formatting
    function esc(s) { return frappe.utils.escape_html(s == null ? '' : String(s)); }
    function num(n, dp) {
        if (n == null || n === '') return '–';
        n = Number(n) || 0;
        dp = dp || 0;
        if (Math.abs(n) < (dp ? Math.pow(10, -dp) / 2 : 0.5)) return '–';
        var s = Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: dp, maximumFractionDigits: dp });
        return n < 0 ? '(' + s + ')' : s;
    }
    function pct(n) { return n == null ? '–' : (Number(n) * 100).toFixed(1) + '%'; }
    function sum(a) { return (a || []).reduce(function (x, y) { return x + (Number(y) || 0); }, 0); }
    function zero(v) { return !(v || []).some(function (x) { return Math.abs(Number(x) || 0) > 0.005; }); }

    // ------------------------------------------------------------ head / sub-category collapse
    function isOpen(k) { return state.open[k] !== undefined ? state.open[k] : state.allOpen; }
    function caret(k) { return '<span class="mr-caret">' + (isOpen(k) ? '▾' : '▸') + '</span>'; }
    function setAll(open) { state.open = {}; state.allOpen = open; render(); }

    // ------------------------------------------------------------ filters
    var today = frappe.datetime.str_to_obj(frappe.datetime.get_today());
    var lastMonth = moment(today).subtract(1, 'month').startOf('month');
    var f = {};
    function addFilter(df) {
        var $f = $('<div class="mr-filter"></div>').appendTo($root.find('.mr-filters'));
        if (df.fieldtype === 'Check') $f.addClass('mr-check');
        f[df.fieldname] = frappe.ui.form.make_control({ parent: $f, df: df, render_input: true });
        if (df.default != null) f[df.fieldname].set_value(df.default);
        if (df.fieldtype === 'Check') {
            // blue when ticked
            var sync = function () { $f.toggleClass('is-on', !!f[df.fieldname].$input.prop('checked')); };
            f[df.fieldname].$input.on('change', sync);
            setTimeout(sync, 0);
        }
    }
    function checked(name) { return !!f[name].$input.prop('checked'); }
    function defFrom(rep) { return moment(lastMonth).month(rep === 'MTM' ? 5 : 0).format('YYYY-MM-DD'); }
    var hashRep = (frappe.get_route()[1] || '').toUpperCase();
    var rep0 = hashRep === 'TSBC' ? 'TSBC' : 'MTM';
    addFilter({ fieldname: 'report', label: 'Company', fieldtype: 'Select', options: ['MTM', 'TSBC'], default: rep0, change: function () {
        if (state.data && state.data.report === rep()) return;
        f.from_month.set_value(defFrom(rep()));
        f.cost_center.set_value('');
        state.tab = 'notes';
        drawTabs();
        load();
    } });
    addFilter({ fieldname: 'from_month', label: 'From Month', fieldtype: 'Date', default: defFrom(rep0), change: load });
    addFilter({ fieldname: 'to_month', label: 'To Month', fieldtype: 'Date', default: lastMonth.format('YYYY-MM-DD'), change: load });
    addFilter({ fieldname: 'notes_view', label: 'Notes View', fieldtype: 'Select', default: 'Year to date + month',
        options: ['Year to date + month', 'Per month', 'Year to date + per month'], change: function () { notesMonthVis(); render(); } });
    addFilter({ fieldname: 'notes_month', label: 'Notes Month', fieldtype: 'Select', options: [''], change: render });
    function notesView() { return f.notes_view.get_value() || 'Year to date + month'; }
    function notesMonthVis() { f.notes_month.$wrapper.closest('.mr-filter').toggle(notesView() === 'Year to date + month'); }
    addFilter({ fieldname: 'cost_center', label: 'Cost Center', fieldtype: 'Link', options: 'Cost Center', change: load,
        get_query: function () { return { filters: { company: company() } }; } });
    addFilter({ fieldname: 'customer', label: 'Customer', fieldtype: 'Link', options: 'Customer', change: load });
    addFilter({ fieldname: 'customer_group', label: 'Customer Group', fieldtype: 'Link', options: 'Customer Group', change: load });
    addFilter({ fieldname: 'item_group', label: 'Item Group', fieldtype: 'Link', options: 'Item Group', change: load });
    addFilter({ fieldname: 'exclude_ic', label: 'Exclude Inter-Company', fieldtype: 'Check', default: 0, change: load });
    addFilter({ fieldname: 'compare', label: 'Compare with previous period', fieldtype: 'Check', default: 0, change: load });
    addFilter({ fieldname: 'detail', label: 'Detail Financials', fieldtype: 'Check', default: 0 });
    addFilter({ fieldname: 'auto', label: 'Auto-refresh', fieldtype: 'Check', default: 1 });
    notesMonthVis();
    f.detail.$input.on('change', function () {
        if (!checked('detail') && DETAIL[rep()].some(function (x) { return x[0] === state.tab; })) state.tab = 'notes';
        drawTabs();
        render();
    });

    // set_value is async: until it settles get_value() is empty, so fall back to the defaults
    function rep() { return f.report.get_value() || rep0; }
    function company() { return rep() === 'TSBC' ? 'TSBC Ranch' : 'Master Touch Manufacturing'; }
    function args() {
        return {
            report: rep(), from_month: f.from_month.get_value() || defFrom(rep()),
            to_month: f.to_month.get_value() || lastMonth.format('YYYY-MM-DD'),
            exclude_ic: checked('exclude_ic') ? 1 : 0, compare: checked('compare') ? 1 : 0,
            cost_center: f.cost_center.get_value() || '', customer: f.customer.get_value() || '',
            customer_group: f.customer_group.get_value() || '', item_group: f.item_group.get_value() || '',
        };
    }

    page.set_primary_action(__('Export to Excel'), function () {
        var a = args();
        a.notes_month = f.notes_month.get_value();
        window.open('/api/method/' + API + 'export_xlsx?' + $.param(a));
    }, 'download');
    page.add_inner_button(__('Print / PDF'), function () { window.print(); });
    page.add_inner_button(__('Refresh'), function () { load(true); });
    page.add_inner_button(__('Expand all'), function () { setAll(true); });
    page.add_inner_button(__('Heads only'), function () { setAll(false); });
    page.add_inner_button(__('Change Log'), showAudit);
    page.add_inner_button(__('Accountant Checks'), showChecks);

    // ------------------------------------------------------------ tabs
    function drawTabs() {
        var t = TABS[rep()].concat(checked('detail') ? DETAIL[rep()] : []);
        if (!t.some(function (x) { return x[0] === state.tab; })) state.tab = 'notes';
        $root.find('.mr-tabs').html(t.map(function (x) {
            return '<button data-tab="' + x[0] + '" class="' + (x[0] === state.tab ? 'active' : '') + '">' + esc(x[1]) + '</button>';
        }).join(''));
    }
    $root.on('click', '.mr-tabs button', function () {
        state.tab = $(this).data('tab');
        $root.find('.mr-tabs button').removeClass('active');
        $(this).addClass('active');
        render();
    });
    drawTabs();

    // ------------------------------------------------------------ load
    function load(nocache) {
        var a = args();
        if (!a.from_month || !a.to_month) return;
        a.nocache = nocache === true ? 1 : 0;
        var seq = ++state.seq;
        if (!state.data) $body.html('<div class="mr-empty">Loading…</div>');
        $root.addClass('mr-loading');
        frappe.call({ method: API + 'get_data', args: a }).then(function (r) {
            if (seq !== state.seq) return;
            $root.removeClass('mr-loading');
            state.data = r.message;
            var opts = state.data.months.map(function (m) { return m.label; }).reverse(), keep = f.notes_month.get_value();
            f.notes_month.df.options = opts;
            f.notes_month.refresh();
            f.notes_month.set_value(opts.indexOf(keep) >= 0 ? keep : opts[0]);
            status();
            render();
        }, function () { $root.removeClass('mr-loading'); $body.html('<div class="mr-empty">Could not load the report.</div>'); });
    }

    function status() {
        var d = state.data, c = d.checks, bad = [];
        if (Math.abs(c.np_diff) > 1) bad.push('Net profit differs from ERP P&L by ' + num(c.np_diff));
        if (c.missing.length) bad.push(c.missing.length + ' layout account(s) missing in ERP');
        if (Math.abs(d.notes.check_ytd) > 0) bad.push('Notes do not agree to the P&L');
        var ok = '<span class="mr-ok">✓ Net profit agrees to ERP P&L</span>';
        var extra = c.extras.length ? ' · <a class="mr-link" data-act="checks">' + c.extras.length + ' ERP account(s) not in the Excel layout (shown with *)</a>' : '';
        $root.find('.mr-status').html(
            (bad.length ? '<span class="mr-bad">' + esc(bad.join(' · ')) + '</span>' : ok) + extra +
            ' · <span class="muted">' + esc(d.company) + ' · ' + (d.cached ? 'cached, ' : '') + 'built ' +
            esc(frappe.datetime.prettyDate(d.built_at)) + '</span>');
    }
    $root.on('click', '[data-act=checks]', showChecks);
    $root.on('click', 'tr[data-tog]', function (e) {
        if ($(e.target).closest('a, input').length) return;
        var k = $(this).attr('data-tog');
        state.open[k] = !isOpen(k);
        render();
    });

    function monthIdx() {
        var d = state.data, lbl = f.notes_month.get_value();
        for (var i = 0; i < d.months.length; i++) if (d.months[i].label === lbl) return i;
        return d.months.length - 1;
    }

    function render() {
        if (!state.data) return;
        if (state.data.report !== rep()) return;
        var mtm = !!state.data.sales;
        var fn = { pl: renderPL, notes: renderNotes, dash: mtm ? renderDashMtm : renderDash, analysis: mtm ? renderAnalysisMtm : function () { renderAnalysis(); }, costing: renderCosting,
            vc: state.data.report === 'MTM' ? renderVcMtm : renderVcTsbc, sp: renderSP, hpl: renderHPL }[state.tab];
        fn();
    }

    // ------------------------------------------------------------ drill-down
    var drill = {};
    function dkey(o) { var k = 'd' + Object.keys(drill).length; drill[k] = o; return k; }
    $root.on('click', '[data-drill]', function () {
        var o = drill[$(this).data('drill')], d = state.data;
        if (!o) return;
        var from = o.m != null ? d.months[o.m].start : d.months[0].start, to = o.m != null ? d.months[o.m].end : d.months[d.months.length - 1].end;
        if (o.accounts) {
            frappe.route_options = { company: d.company, from_date: from, to_date: to, account: o.accounts, group_by: 'Group by Voucher (Consolidated)' };
            if (f.cost_center.get_value()) frappe.route_options.cost_center = [f.cost_center.get_value()];
            frappe.set_route('query-report', 'General Ledger');
        } else if (o.si) {
            frappe.route_options = { company: d.company, docstatus: 1, posting_date: ['between', [from, to]] };
            if (o.customer) frappe.route_options.customer = o.customer;
            frappe.set_route('List', 'Sales Invoice');
        }
    });

    function card(title, sub, html, cls) {
        return '<div class="mr-card ' + (cls || '') + '"><div class="mr-title">' + esc(title) + '</div>' +
            (sub ? '<div class="mr-subtitle">' + esc(sub) + '</div>' : '') + html + '</div>';
    }
    function period() { var m = state.data.months; return m[0].label + ' - ' + m[m.length - 1].label; }

    // ------------------------------------------------------------ P&L
    function renderPL() {
        drill = {};
        var d = state.data, n = d.months.length, prev = d.prev, h = [];
        var cols = n + 2 + (prev ? 2 : 0);
        function pv(key, ytd) {
            if (!prev) return '';
            var p = prev.values[key];
            var ch = p ? (ytd - p) / Math.abs(p) : null;
            return '<td class="prev">' + num(p) + '</td><td class="prev">' + (ch == null ? '–' : pct(ch)) + '</td>';
        }
        function line(label, vals, cls, opts) {
            opts = opts || {};
            var ytd = opts.ytd != null ? opts.ytd : sum(vals);
            h.push('<tr class="' + (cls || '') + '"' + (opts.tog ? ' data-tog="' + opts.tog + '"' : '') + '><td class="lbl">' + label + '</td>' + vals.map(function (v, i) {
                return opts.acc ? '<td><a data-drill="' + dkey({ accounts: opts.acc, m: i }) + '">' + (opts.fmt || num)(v) + '</a></td>' :
                    opts.si ? '<td><a data-drill="' + dkey({ si: 1, m: i }) + '">' + (opts.fmt || num)(v) + '</a></td>' :
                    '<td>' + (opts.fmt || num)(v) + '</td>';
            }).join('') + '<td class="ytd">' + (opts.acc ? '<a data-drill="' + dkey({ accounts: opts.acc }) + '">' + num(ytd) + '</a>' :
                (opts.fmt || num)(ytd)) + '</td>' + (opts.pkey ? pv(opts.pkey, ytd) : (prev ? '<td></td><td></td>' : '')) + '</tr>');
        }
        function head(label) {
            h.push('<tr class="head"><td class="lbl">' + esc(label) + '</td>' + d.months.map(function (m) { return '<td>' + esc(m.label) + '</td>'; }).join('') +
                '<td>YTD</td>' + (prev ? '<td>' + esc(prev.label) + '</td><td>Change</td>' : '') + '</tr>');
        }
        function gap() { h.push('<tr class="gap"><td colspan="' + cols + '"></td></tr>'); }
        h.push('<table class="mr-table"><tbody>');
        var L = d.pl.lines;
        d.pl.sections.forEach(function (s) {
            // heads with no amount (and inter-company heads once excluded) are left out completely
            var groups = s.groups.map(function (g) {
                return { g: g, rows: g.rows.filter(function (r) { return !zero(r.values); }) };
            }).filter(function (x) { return x.rows.length || !zero(x.g.values); });
            if (groups.length || !zero(s.values)) {
                head(s.title);
                groups.forEach(function (x) {
                    var g = x.g, k = 'pl:' + g.key;
                    line(caret(k) + esc(g.label), g.values, 'group clickable', { pkey: 'g:' + g.key, tog: k });
                    if (!isOpen(k)) return;
                    x.rows.forEach(function (r) {
                        var lbl = esc(r.label) + (r.extra ? ' <span class="mr-flag" title="ERP account not in the Excel layout">*</span>' : '') +
                            (r.spread ? ' <span class="mr-flag" title="Spread evenly over the months, as in the workbook">÷</span>' : '');
                        line(lbl, r.values, 'item' + (r.extra ? ' extra' : ''), { acc: r.accounts, pkey: r.key });
                    });
                });
                line(esc(s.total_label), s.values, 'total', { pkey: 's:' + s.key });
                gap();
            }
            if (s.key === 'cogs') { line('Gross Profit / (Loss)', L.gp, 'grand', { pkey: 'l:gp' }); gap(); }
        });
        line('Net Profit', L.np, 'grand', { pkey: 'l:np' });
        gap();
        var by = {}; d.pl.sections.forEach(function (s) { by[s.key] = s; });
        var rev = by.rev.values;
        function ratio(a, b) { return a.map(function (v, i) { return b[i] ? v / b[i] : null; }); }
        line('Gross Profit Margin', ratio(L.gp, rev), 'ratio', { fmt: pct, ytd: sum(rev) ? sum(L.gp) / sum(rev) : null });
        line('Net Profit Margin', ratio(L.np, rev), 'ratio', { fmt: pct, ytd: sum(rev) ? sum(L.np) / sum(rev) : null });
        if (d.pl.ratios.indexOf('opex') >= 0)
            line('OpEx % of Revenue', ratio(by.opex.values, rev), 'ratio', { fmt: pct, ytd: sum(rev) ? by.opex.ytd / sum(rev) : null });
        gap();
        var ar = d.ar;
        line(esc(ar.labels.paid), ar.paid, 'item', { si: 1 });
        line(esc(ar.labels.out), ar.out, 'item');
        line(esc(ar.labels.pct), ar.pct, 'ratio', { fmt: pct, ytd: ar.ytd_pct });
        line('Check: net profit − ERP Profit for the year', d.months.map(function () { return 0; }), 'check',
            { ytd: d.checks.np_diff });
        h.push('</tbody></table>');
        $body.html(card(d.title, 'Income Statement · ' + period() + (d.filters.exclude_ic ? ' · inter-company excluded' : '') +
            (d.filters.cost_center ? ' · ' + d.filters.cost_center : ''),
            '<div class="mr-scroll">' + h.join('') + '</div><div class="mr-foot">Click any amount to open the General Ledger. Click a head to show or hide its accounts. ' +
            '* = ERP account not in the workbook layout, placed under its parent group so the total agrees to the ERP P&L. ' +
            '÷ = spread evenly over the months (as the workbook does for Contractor).</div>'));
    }

    // ------------------------------------------------------------ Notes
    function renderNotes() {
        var d = state.data, nt = d.notes, i = monthIdx(), view = notesView(), cols;
        // columns: YTD + one month (as the workbook), every month, or every month + YTD
        var perMonth = d.months.map(function (m, j) { return { h1: m.label, h2: 'Month', m: j }; });
        var ytdCol = { h1: period(), h2: 'Year to date', m: null };
        if (view === 'Per month') cols = perMonth;
        else if (view === 'Year to date + per month') cols = perMonth.concat([ytdCol]);
        else cols = [ytdCol, { h1: d.months[i].label, h2: 'Month', m: i }];
        var wide = cols.length > 2, nc = cols.length;
        function cv(vals, ytd, c) { return c.m == null ? ytd : vals[c.m]; }
        function cells(vals, ytd, fmt, accounts) {
            return cols.map(function (c) {
                var v = (fmt || num)(cv(vals, ytd, c));
                return '<td' + (c.m == null && wide ? ' class="ytd"' : '') + '>' +
                    (accounts ? '<a data-drill="' + dkey({ accounts: accounts, m: c.m }) + '">' + v + '</a>' : v) + '</td>';
            }).join('');
        }
        function blank() { return cols.map(function () { return '<td></td>'; }).join(''); }
        function heads(first, note) {
            return '<tr><th class="lbl">' + first + '</th>' + (note ? '<th class="note">Note</th>' : '') +
                cols.map(function (c) { return '<th>' + esc(c.h1) + '</th>'; }).join('') + '</tr>' +
                '<tr><th class="lbl"></th>' + (note ? '<th></th>' : '') + cols.map(function (c) { return '<th class="cur">' + esc(c.h2) + '</th>'; }).join('') + '</tr>';
        }
        var tcls = 'mr-table mr-notes' + (wide ? ' mr-notes-wide' : ''), ccls = wide ? '' : 'mr-narrow';
        function wrap(html) { return wide ? '<div class="mr-scroll">' + html + '</div>' : html; }

        var rev = nt.summary[0], gpl = nt.summary.filter(function (s) { return s.kind === 'sub'; })[0],
            npl = nt.summary[nt.summary.length - 1];
        var h = ['<table class="' + tcls + '"><thead>' + heads('', true) + '</thead><tbody>'];
        nt.summary.forEach(function (s) {
            if (s.kind === 'item' && zero(s.values)) return;
            h.push('<tr class="' + s.kind + '"><td class="lbl">' + esc(s.label) + '</td><td class="note">' + esc(s.note) + '</td>' + cells(s.values, s.ytd) + '</tr>');
        });
        function ratio(a, b) { return a.map(function (v, j) { return b[j] ? v / b[j] : 0; }); }
        h.push('<tr class="ratio"><td class="lbl">Gross profit margin</td><td></td>' +
            cells(ratio(gpl.values, rev.values), rev.ytd ? gpl.ytd / rev.ytd : 0, pct) + '</tr>');
        h.push('<tr class="ratio"><td class="lbl">Net profit margin</td><td></td>' +
            cells(ratio(npl.values, rev.values), rev.ytd ? npl.ytd / rev.ytd : 0, pct) + '</tr>');
        h.push('<tr class="check"><td class="lbl">Check: net profit agrees to P&L ' + esc(d.report) + ' tab</td><td></td>' +
            cells(nt.check, nt.check_ytd, function (v) { return String(v); }) + '</tr></tbody></table>');
        var parts = [card(d.title + ' (' + d.report + ')', 'Statement of profit or loss', wrap(h.join('')), ccls)];

        nt.notes.forEach(function (x) {
            var g = [];
            x.parts.forEach(function (p, pi) {
                var blocks = p.blocks.map(function (b) {
                    return { head: b.head, rows: b.rows.filter(function (r) { return !zero(r.values); }) };
                }).filter(function (b) { return b.rows.length; });
                if (!blocks.length && zero(p.total)) return;
                var k = 'n:' + x.no + ':' + pi, open = isOpen(k);
                g.push('<tr class="group clickable" data-tog="' + k + '"><td class="lbl">' + caret(k) + esc(p.sub) + '</td>' +
                    (open ? blank() : cells(p.total, p.ytd)) + '</tr>');
                if (!open) return;
                blocks.forEach(function (b) {
                    if (b.head) g.push('<tr class="subhead"><td class="lbl">' + esc(b.head) + '</td>' + blank() + '</tr>');
                    b.rows.forEach(function (r) {
                        g.push('<tr class="item"><td class="lbl">' + esc(r.label) + (r.extra ? ' <span class="mr-flag">*</span>' : '') +
                            '</td>' + cells(r.values, r.ytd, null, r.accounts) + '</tr>');
                    });
                });
                g.push('<tr class="sub"><td class="lbl"></td>' + cells(p.total, p.ytd) + '</tr>');
                if (p.foot) g.push('<tr class="foot"><td class="lbl" colspan="' + (nc + 1) + '">' + esc(p.foot) + '</td></tr>');
            });
            if (!g.length) return;
            parts.push(card(d.title + ' (' + d.report + ')', 'Notes to the accounts', wrap('<table class="' + tcls + '"><thead>' +
                heads(esc(x.no + '. ' + x.title)) + '</thead><tbody>' + g.join('') + '</tbody></table>'), ccls));
        });
        $body.html(parts.join('<div style="height:14px"></div>') +
            '<div class="mr-foot">Click a note heading to show or hide its accounts; Expand all / Heads only at the top. Heads with no amount are left out.</div>');
    }

    // ------------------------------------------------------------ Dashboard
    function renderDash() {
        var d = state.data, by = {}, L = d.pl.lines, labels = d.months.map(function (m) { return m.label; });
        d.pl.sections.forEach(function (s) { by[s.key] = s; });
        var rev = by.rev.ytd, gp = sum(L.gp), np = sum(L.np), paid = sum(d.ar.paid), out = sum(d.ar.out);
        var ic = d.pl.sections[0].groups.reduce(function (a, g) {
            return a + g.rows.filter(function (r) { return d.ic_accounts.indexOf(r.key) >= 0; }).reduce(function (x, r) { return x + r.ytd; }, 0);
        }, 0);
        function kpi(label, val, sub, cls) {
            return '<div class="mr-kpi ' + (cls || '') + '"><div class="k-l">' + esc(label) + '</div><div class="k-v">' + val + '</div>' +
                (sub ? '<div class="k-s">' + sub + '</div>' : '') + '</div>';
        }
        var k = [
            kpi('Revenue', '$' + num(rev), esc(period())),
            kpi('Gross profit', '$' + num(gp), 'margin ' + pct(rev ? gp / rev : 0), gp < 0 ? 'neg' : ''),
            kpi('Operating expenses', '$' + num(by.opex.ytd), pct(rev ? by.opex.ytd / rev : 0) + ' of revenue'),
            kpi('Net profit', '$' + num(np), 'margin ' + pct(rev ? np / rev : 0), np < 0 ? 'neg' : 'pos'),
            kpi('Collected (third party)', '$' + num(paid), 'on invoices of the period'),
            kpi('Outstanding', '$' + num(out), pct(d.ar.ytd_pct) + ' of sales', out > 0 ? 'warn' : ''),
        ];
        if (!d.filters.exclude_ic && Math.abs(ic) > 0.5) k.push(kpi('Inter-company revenue', '$' + num(ic), pct(rev ? ic / rev : 0) + ' of revenue'));
        var top = [];
        d.pl.sections.forEach(function (s) {
            if (s.key === 'rev' || s.key === 'other') return;
            s.groups.forEach(function (g) { g.rows.forEach(function (r) { top.push(r); }); });
        });
        top.sort(function (a, b) { return Math.abs(b.ytd) - Math.abs(a.ytd); });
        var revRows = [];
        by.rev.groups.forEach(function (g) { g.rows.forEach(function (r) { if (Math.abs(r.ytd) > 0.5) revRows.push(r); }); });
        revRows.sort(function (a, b) { return b.ytd - a.ytd; });
        $body.html('<div class="mr-kpis">' + k.join('') + '</div>' +
            '<div class="mr-grid">' +
            card('Revenue, cost of sales and net profit', 'by month', '<div class="mr-chart" id="mr-c1"></div>') +
            card('Margins', 'gross and net profit as % of revenue', '<div class="mr-chart" id="mr-c2"></div>') +
            card('Revenue mix', esc(period()), '<div class="mr-chart" id="mr-c3"></div>') +
            card('Collections', 'paid vs outstanding on the month\'s third-party invoices', '<div class="mr-chart" id="mr-c4"></div>') +
            '</div>' +
            card('Largest costs', esc(period()), '<table class="mr-table mr-small"><tbody>' + top.slice(0, 12).map(function (r) {
                return '<tr class="item"><td class="lbl">' + esc(r.label) + '</td><td><a data-drill="' + dkey({ accounts: r.accounts }) + '">' + num(r.ytd) +
                    '</a></td><td>' + pct(rev ? r.ytd / rev : 0) + '</td></tr>';
            }).join('') + '</tbody></table>', 'mr-narrow'));
        if (!frappe.Chart) return;
        var rr = function (a) { return a.map(function (x) { return Math.round(x); }); };
        new frappe.Chart('#mr-c1', { type: 'axis-mixed', height: 260, colors: ['#1f3a5f', '#94a3b8', '#16a34a'],
            data: { labels: labels, datasets: [{ name: 'Revenue', type: 'bar', values: rr(by.rev.values) },
                { name: 'Cost of sales', type: 'bar', values: rr(by.cogs.values) }, { name: 'Net profit', type: 'line', values: rr(L.np) }] },
            tooltipOptions: { formatTooltipY: function (v) { return '$' + num(v); } } });
        var r2 = function (a) { return a.map(function (v, i) { return by.rev.values[i] ? Math.round(v / by.rev.values[i] * 1000) / 10 : 0; }); };
        new frappe.Chart('#mr-c2', { type: 'line', height: 260, colors: ['#1f3a5f', '#16a34a'],
            data: { labels: labels, datasets: [{ name: 'Gross margin %', values: r2(L.gp) }, { name: 'Net margin %', values: r2(L.np) }] } });
        var mix = revRows.slice(0, 9), rest = revRows.slice(9).reduce(function (a, r) { return a + r.ytd; }, 0);
        if (rest > 0) mix = mix.concat([{ label: 'Other', ytd: rest }]);
        if (mix.length) new frappe.Chart('#mr-c3', { type: 'percentage', height: 200,
            data: { labels: mix.map(function (r) { return r.label; }), datasets: [{ values: mix.map(function (r) { return Math.round(r.ytd); }) }] } });
        new frappe.Chart('#mr-c4', { type: 'bar', height: 260, colors: ['#16a34a', '#f59e0b'], barOptions: { stacked: 1 },
            data: { labels: labels, datasets: [{ name: 'Paid', values: rr(d.ar.paid) }, { name: 'Outstanding', values: rr(d.ar.out.map(function (x) { return Math.max(x, 0); })) }] } });
    }

    // ------------------------------------------------------------ Analysis
    function renderAnalysis(override) {
        var d = state.data, a = d.analysis, subs = override || [['month', 'Sales & collection by month'], ['customer', 'By customer'],
            ['group', 'By item group'], ['aging', 'Receivables aging'], ['register', 'Sales Invoices']];
        if (!subs.some(function (x) { return x[0] === state.sub; })) state.sub = 'month';
        var h = ['<div class="mr-subtabs">' + subs.map(function (s) {
            return '<button data-sub="' + s[0] + '" class="' + (state.sub === s[0] ? 'active' : '') + '">' + esc(s[1]) + '</button>';
        }).join('') + '</div>'];
        var t = [];
        function tbl(head, rows, foot) {
            t.push('<table class="mr-table mr-list"><thead><tr>' + head.map(function (x, i) { return '<th' + (i ? '' : ' class="lbl"') + '>' + esc(x) + '</th>'; }).join('') +
                '</tr></thead><tbody>' + rows.join('') + (foot || '') + '</tbody></table>');
        }
        var excl = d.filters.exclude_ic ? 'inter-company customers excluded' : 'all customers';
        if (state.sub === 'month') {
            var tot = { invoices: 0, sales: 0, returns: 0, billed: 0, paid: 0, outstanding: 0 };
            tbl(['Month', 'Invoices', 'Net sales', 'Returns', 'Billed', 'Paid', 'Outstanding', 'Collected %'], a.by_month.map(function (r) {
                Object.keys(tot).forEach(function (k) { tot[k] += Number(r[k]) || 0; });
                var mm = moment(r.ym + '-01');
                return '<tr class="item"><td class="lbl">' + esc(mm.format('MMM YYYY')) + '</td><td>' + r.invoices + '</td><td>' + num(r.sales) + '</td><td>' +
                    num(r.returns) + '</td><td>' + num(r.billed) + '</td><td>' + num(r.paid) + '</td><td>' + num(r.outstanding) + '</td><td>' +
                    pct(r.billed ? r.paid / r.billed : 0) + '</td></tr>';
            }), '<tr class="total"><td class="lbl">Total</td><td>' + tot.invoices + '</td><td>' + num(tot.sales) + '</td><td>' + num(tot.returns) +
                '</td><td>' + num(tot.billed) + '</td><td>' + num(tot.paid) + '</td><td>' + num(tot.outstanding) + '</td><td>' +
                pct(tot.billed ? tot.paid / tot.billed : 0) + '</td></tr>');
        } else if (state.sub === 'customer') {
            var net = sum(a.customers.map(function (r) { return r.net; }));
            tbl(['Customer', 'Group', 'Invoices', 'Net sales', 'Share', 'Paid', 'Outstanding', 'Last invoice'], a.customers.map(function (r) {
                return '<tr class="item"><td class="lbl"><a data-drill="' + dkey({ si: 1, customer: r.customer }) + '">' + esc(r.customer_name || r.customer) +
                    '</a>' + (r.internal ? ' <span class="mr-flag">IC</span>' : '') + '</td><td class="txt">' + esc(r.customer_group) + '</td><td>' + r.invoices +
                    '</td><td>' + num(r.net) + '</td><td>' + pct(net ? r.net / net : 0) + '</td><td>' + num(r.paid) + '</td><td>' + num(r.outstanding) +
                    '</td><td class="txt">' + esc(frappe.datetime.str_to_user(r.last_date)) + '</td></tr>';
            }));
        } else if (state.sub === 'group') {
            tbl(['Item group', 'UOM', 'Qty', 'Net amount', 'Avg rate', 'Invoices'], a.item_groups.map(function (r) {
                return '<tr class="item"><td class="lbl">' + esc(r.item_group) + '</td><td class="txt">' + esc(r.stock_uom) + '</td><td>' + num(r.qty, 2) +
                    '</td><td>' + num(r.amount) + '</td><td>' + num(r.rate, 2) + '</td><td>' + r.invoices + '</td></tr>';
            }));
        } else if (state.sub === 'aging') {
            var b = a.aging_buckets, tt = {};
            tbl(['Customer'].concat(b).concat(['Total']), a.aging.map(function (r) {
                b.concat(['total']).forEach(function (k) { tt[k] = (tt[k] || 0) + r[k]; });
                return '<tr class="item"><td class="lbl"><a data-drill="' + dkey({ si: 1, customer: r.customer }) + '">' + esc(r.customer) + '</a></td>' +
                    b.map(function (k) { return '<td>' + num(r[k]) + '</td>'; }).join('') + '<td class="ytd">' + num(r.total) + '</td></tr>';
            }), '<tr class="total"><td class="lbl">Total</td>' + b.map(function (k) { return '<td>' + num(tt[k]) + '</td>'; }).join('') +
                '<td>' + num(tt.total) + '</td></tr>');
        } else {
            t.push('<input class="form-control mr-search" placeholder="Search invoice, customer, status…">');
            tbl(['Invoice', 'Date', 'Customer', 'Status', 'Due', 'Return against', 'Net', 'Tax / freight', 'Total', 'Paid', 'Outstanding', 'Days overdue'],
                a.register.map(function (r) {
                    return '<tr class="item" data-q="' + esc((r.name + ' ' + r.customer + ' ' + r.status).toLowerCase()) + '"><td class="lbl"><a href="/app/sales-invoice/' +
                        encodeURIComponent(r.name) + '">' + esc(r.name) + '</a></td><td class="txt">' + esc(frappe.datetime.str_to_user(r.posting_date)) +
                        '</td><td class="txt">' + esc(r.customer) + '</td><td class="txt">' + esc(r.status) + '</td><td class="txt">' +
                        esc(r.due_date ? frappe.datetime.str_to_user(r.due_date) : '') + '</td><td class="txt">' + esc(r.return_against || '') + '</td><td>' +
                        num(r.net, 2) + '</td><td>' + num(r.freight, 2) + '</td><td>' + num(r.total, 2) + '</td><td>' + num(r.paid, 2) + '</td><td>' +
                        num(r.outstanding, 2) + '</td><td>' + (r.overdue || '') + '</td></tr>';
                }));
            if (a.register.length >= 500) t.push('<div class="mr-foot">Latest 500 invoices shown; Export to Excel has the same list.</div>');
        }
        $body.html(card(d.title + ' – Analysis', period() + ' · submitted invoices only (drafts and cancelled excluded) · ' + excl +
            (d.filters.customer ? ' · ' + d.filters.customer : '') + (d.filters.customer_group ? ' · ' + d.filters.customer_group : '') +
            (d.filters.item_group ? ' · invoices with ' + d.filters.item_group : ''), h.join('') + '<div class="mr-scroll">' + t.join('') + '</div>'));
    }
    $root.on('click', '.mr-subtabs button', function () { state.sub = $(this).data('sub'); render(); });
    $root.on('input', '.mr-search', function () {
        var q = $(this).val().toLowerCase();
        $root.find('tr[data-q]').each(function () { $(this).toggle(!q || $(this).data('q').indexOf(q) >= 0); });
    });

    // ------------------------------------------------------------ SVG charts (bars + % line on a second axis, as the workbook)
    var PAL = ['#1f3a5f', '#94a3b8', '#16a34a', '#f59e0b', '#7c3aed', '#0891b2', '#dc2626', '#db2777', '#65a30d', '#475569'];
    function short(v, money) {
        var a = Math.abs(v), s = a >= 1e6 ? (a / 1e6).toFixed(1) + 'M' : a >= 1e3 ? (a / 1e3).toFixed(0) + 'K' : a.toFixed(a < 10 && a % 1 ? 2 : 0);
        return (v < 0 ? '-' : '') + (money === false ? '' : '$') + s;
    }
    function ticks(lo, hi) {
        if (hi === lo) hi = lo + 1;
        var step = Math.pow(10, Math.floor(Math.log10((hi - lo) / 4))), r = (hi - lo) / 4 / step;
        step *= r > 5 ? 10 : r > 2 ? 5 : r > 1 ? 2 : 1;
        var out = [], a = Math.floor(lo / step) * step;
        for (var v = a; v <= hi + step * 0.001; v += step) out.push(Math.round(v * 1e6) / 1e6);
        if (out[out.length - 1] < hi) out.push(out[out.length - 1] + step);
        return out;
    }
    function legend(items) {
        return '<div class="mr-legend">' + items.map(function (x) {
            return '<span><i style="background:' + x.color + (x.line ? ';height:3px;border-radius:2px' : '') + '"></i>' + esc(x.name) + '</span>';
        }).join('') + '</div>';
    }
    // o: {labels, series:[{name, values}], stacked, line:{name, values, pct, money}, money}
    function svgChart(o) {
        var W = 640, H = 270, pl = 58, pr = o.line ? 52 : 14, pt = 12, pb = 30, iw = W - pl - pr, ih = H - pt - pb;
        var n = o.labels.length, S = o.series, lo = 0, hi = 0;
        for (var i = 0; i < n; i++) {
            if (o.stacked) {
                var p = 0, q = 0;
                S.forEach(function (s) { var v = Number(s.values[i]) || 0; if (v > 0) p += v; else q += v; });
                hi = Math.max(hi, p); lo = Math.min(lo, q);
            } else S.forEach(function (s) { var v = Number(s.values[i]) || 0; hi = Math.max(hi, v); lo = Math.min(lo, v); });
        }
        var T = ticks(lo, hi), top = T[T.length - 1], bot = T[0];
        function y(v) { return pt + ih * (top - v) / ((top - bot) || 1); }
        var g = [], gw = iw / Math.max(n, 1), bw = o.stacked ? gw * 0.55 : gw * 0.7 / Math.max(S.length, 1);
        if (S.length) T.forEach(function (t) {
            g.push('<line x1="' + pl + '" x2="' + (W - pr) + '" y1="' + y(t) + '" y2="' + y(t) + '" class="' + (t === 0 ? 'z' : 'gl') + '"/>' +
                '<text x="' + (pl - 6) + '" y="' + (y(t) + 4) + '" text-anchor="end">' + short(t, o.money) + '</text>');
        });
        for (i = 0; i < n; i++) {
            var x0 = pl + gw * i, up = 0, dn = 0;
            S.forEach(function (s, k) {
                var v = Number(s.values[i]) || 0, col = (v < 0 && s.neg) || s.color || PAL[k % PAL.length], x, y1, y2;
                if (o.stacked) {
                    x = x0 + (gw - bw) / 2;
                    if (v >= 0) { y1 = y(up + v); y2 = y(up); up += v; } else { y1 = y(dn); y2 = y(dn + v); dn += v; }
                } else {
                    x = x0 + gw * 0.15 + bw * k;
                    y1 = y(Math.max(v, 0)); y2 = y(Math.min(v, 0));
                }
                g.push('<rect x="' + x.toFixed(1) + '" y="' + y1.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + Math.max(y2 - y1, 0).toFixed(1) +
                    '" fill="' + col + '" rx="2"><title>' + esc(s.name + ' · ' + o.labels[i] + ': ' + (o.money === false ? num(v) : '$' + num(v))) + '</title></rect>');
            });
            g.push('<text x="' + (x0 + gw / 2) + '" y="' + (H - 10) + '" text-anchor="middle">' + esc(o.labels[i]) + '</text>');
        }
        var items = S.map(function (s, k) { return { name: s.name, color: s.color || PAL[k % PAL.length] }; });
        if (o.line) {
            var L = o.line, vals = L.values.map(function (v) { return v == null ? null : Number(v); }), ok = vals.filter(function (v) { return v != null; });
            var T2 = ticks(Math.min(0, Math.min.apply(null, ok.concat([0]))), Math.max.apply(null, ok.concat([0]))), t2 = T2[T2.length - 1], b2 = T2[0];
            var y2f = function (v) { return pt + ih * (t2 - v) / ((t2 - b2) || 1); };
            var f2 = function (v) { return L.pct ? (v * 100).toFixed(0) + '%' : short(v, L.money); };
            T2.forEach(function (t) {
                g.push('<text x="' + (W - pr + 6) + '" y="' + (y2f(t) + 4) + '" class="r">' + f2(t) + '</text>');
                if (!S.length) g.push('<line x1="' + pl + '" x2="' + (W - pr) + '" y1="' + y2f(t) + '" y2="' + y2f(t) + '" class="' + (t === 0 ? 'z' : 'gl') + '"/>');
            });
            var pts = [];
            vals.forEach(function (v, k) { if (v != null) pts.push([pl + gw * k + gw / 2, y2f(v), v, k]); });
            var lc = L.color || '#e11d48';
            g.push('<polyline fill="none" stroke="' + lc + '" stroke-width="2.4" points="' + pts.map(function (p) { return p[0].toFixed(1) + ',' + p[1].toFixed(1); }).join(' ') + '"/>');
            pts.forEach(function (p) {
                g.push('<circle cx="' + p[0].toFixed(1) + '" cy="' + p[1].toFixed(1) + '" r="3.8" fill="' + lc + '" stroke="#fff" stroke-width="1.5"><title>' + esc(L.name + ' · ' + o.labels[p[3]] + ': ' +
                    (L.pct ? pct(p[2]) : (L.money === false ? num(p[2], 2) : '$' + num(p[2], 2)))) + '</title></circle>');
            });
            items.push({ name: L.name, color: lc, line: 1 });
        }
        return '<svg class="mr-svg" viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="xMidYMid meet">' + g.join('') + '</svg>' + legend(items);
    }
    // horizontal clustered bars: o: {labels, series:[{name, values}]}
    function svgHBar(o) {
        var n = o.labels.length, W = 640, rowH = 30, pt = 8, pb = 24, pl = 150, pr = 16, H = pt + pb + rowH * n, iw = W - pl - pr;
        var hi = 0;
        o.series.forEach(function (s) { s.values.forEach(function (v) { hi = Math.max(hi, Number(v) || 0); }); });
        var T = ticks(0, hi), top = T[T.length - 1], g = [];
        function x(v) { return pl + iw * v / (top || 1); }
        T.forEach(function (t) {
            g.push('<line y1="' + pt + '" y2="' + (H - pb) + '" x1="' + x(t) + '" x2="' + x(t) + '" class="gl"/><text x="' + x(t) + '" y="' + (H - 8) + '" text-anchor="middle">' + short(t) + '</text>');
        });
        var bh = rowH * 0.7 / o.series.length;
        o.labels.forEach(function (lbl, i) {
            var y0 = pt + rowH * i;
            g.push('<text x="' + (pl - 6) + '" y="' + (y0 + rowH / 2 + 4) + '" text-anchor="end">' + esc(lbl.length > 22 ? lbl.slice(0, 21) + '…' : lbl) + '</text>');
            o.series.forEach(function (s, k) {
                var v = Number(s.values[i]) || 0;
                g.push('<rect x="' + pl + '" y="' + (y0 + rowH * 0.15 + bh * k).toFixed(1) + '" width="' + Math.max(x(v) - pl, 0).toFixed(1) + '" height="' + bh.toFixed(1) +
                    '" fill="' + (s.color || PAL[k]) + '" rx="2"><title>' + esc(s.name + ' · ' + lbl + ': $' + num(v)) + '</title></rect>');
            });
        });
        return '<svg class="mr-svg" viewBox="0 0 ' + W + ' ' + H + '">' + g.join('') + '</svg>' +
            legend(o.series.map(function (s, k) { return { name: s.name, color: s.color || PAL[k] }; }));
    }
    function spark(vals, color) {
        var v = (vals || []).map(function (x) { return x == null || !isFinite(x) ? null : Number(x); }), ok = v.filter(function (x) { return x != null; });
        if (ok.length < 2) return '';
        var lo = Math.min.apply(null, ok), hi = Math.max.apply(null, ok), W = 110, H = 30, n = v.length;
        var pts = [];
        v.forEach(function (x, i) { if (x != null) pts.push([(i * (W - 4) / Math.max(n - 1, 1) + 2).toFixed(1), (H - 3 - (H - 6) * (hi === lo ? .5 : (x - lo) / (hi - lo))).toFixed(1)]); });
        var line = pts.map(function (p) { return p.join(','); }).join(' '), last = pts[pts.length - 1];
        return '<svg class="k-sp" viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="none"><polygon points="' + pts[0][0] + ',' + H + ' ' + line + ' ' + last[0] + ',' + H +
            '" fill="' + color + '" opacity=".10"/><polyline points="' + line + '" fill="none" stroke="' + color + '" stroke-width="1.8" vector-effect="non-scaling-stroke"/>' +
            '<circle cx="' + last[0] + '" cy="' + last[1] + '" r="2.4" fill="' + color + '"/></svg>';
    }
    function svgDonut(items) {
        items = items.slice().sort(function (a, b) { return b.value - a.value; });
        if (items.length > 8) {
            var rest = items.slice(7);
            items = items.slice(0, 7).concat([{ label: __('Others') + ' (' + rest.length + ')', value: sum(rest.map(function (x) { return x.value; })) }]);
        }
        var tot = sum(items.map(function (x) { return Math.max(x.value, 0); })), a = -Math.PI / 2, R = 92, r = 56, cx = 110, cy = 110, g = [];
        items.forEach(function (x, k) {
            var v = Math.max(x.value, 0);
            if (!tot || !v) return;
            var b = a + 2 * Math.PI * v / tot, large = b - a > Math.PI ? 1 : 0, col = PAL[k % PAL.length];
            if (b - a >= 2 * Math.PI - 1e-6) b = a + 2 * Math.PI - 1e-4;
            var P = function (ang, rad) { return (cx + rad * Math.cos(ang)).toFixed(2) + ' ' + (cy + rad * Math.sin(ang)).toFixed(2); };
            g.push('<path d="M ' + P(a, R) + ' A ' + R + ' ' + R + ' 0 ' + large + ' 1 ' + P(b, R) + ' L ' + P(b, r) + ' A ' + r + ' ' + r + ' 0 ' + large + ' 0 ' + P(a, r) +
                ' Z" fill="' + col + '"><title>' + esc(x.label + ': $' + num(v) + ' (' + pct(v / tot) + ')') + '</title></path>');
            a = b;
        });
        return '<div class="mr-donut"><svg viewBox="0 0 220 220">' + g.join('') + '<text x="110" y="106" text-anchor="middle" class="dt">' + short(tot) +
            '</text><text x="110" y="124" text-anchor="middle">' + __('total') + '</text></svg><div class="mr-donut-l">' + items.map(function (x, k) {
            return '<div><i style="background:' + PAL[k % PAL.length] + '"></i><span title="' + esc(x.label) + '">' + esc(String(x.label).replace(/ - (Income|Sales) - (MTM|TSBC)$| - (MTM|TSBC)$/, '')) +
                '</span><em>' + short(x.value) + '</em><b>' + pct(tot ? Math.max(x.value, 0) / tot : 0) + '</b></div>';
        }).join('') + '</div></div>';
    }

    // ------------------------------------------------------------ MTM Dashboard (as the workbook's DashBoard sheet)
    function renderDashMtm() {
        var d = state.data, S = d.sales, L = d.pl.lines, labels = d.months.map(function (m) { return m.label.split(' ')[0]; });
        if (!S) return renderDash();
        var sec = {}, grp = {};
        d.pl.sections.forEach(function (s) { sec[s.key] = s; s.groups.forEach(function (g) { grp[g.key] = g; }); });
        var rev = sec.rev, cogs = sec.cogs, opex = sec.opex, R = rev.ytd, gp = sum(L.gp), np = sum(L.np), T = S.total, U = T.uom;
        function ratio(a, b) { return a.map(function (v, i) { return b[i] ? v / b[i] : null; }); }
        var TONE = { rev: '#1f3a5f', cost: '#d97706', prof: '#16a34a', loss: '#dc2626', vol: '#0891b2', cust: '#7c3aed' };
        function kpi(label, val, cls, sub, series, tone) {
            var col = TONE[tone] || TONE.rev;
            return '<div class="mr-kpi mr-kpi2 ' + (cls || '') + '" style="--tone:' + col + '"><div class="k-l">' + esc(label) + '</div><div class="k-v">' + val + '</div>' +
                '<div class="k-f"><div class="k-s">' + (sub || '&nbsp;') + '</div>' + spark(series, col) + '</div></div>';
        }
        var nm = d.months.length || 1, BM = S.by_month;
        function col(f) { return BM.map(f); }
        function range(k) { var a = BM.map(function (b) { return b.uom[k].qty ? b.uom[k].avg : null; }).filter(function (x) { return x != null; });
            return a.length ? 'range $' + num(Math.min.apply(null, a), 2) + ' – $' + num(Math.max.apply(null, a), 2) : 'no sales'; }
        var k1 = [kpi('Total Revenue', '$' + num(R), '', 'avg $' + num(R / nm) + ' / month', rev.values, 'rev'),
            kpi('Cost of Goods Sold', '$' + num(cogs.ytd), '', pct(R ? cogs.ytd / R : 0) + ' of revenue', cogs.values, 'cost'),
            kpi('Gross Profits', '$' + num(gp), gp < 0 ? 'neg' : '', 'revenue less cost of goods', L.gp, gp < 0 ? 'loss' : 'prof'),
            kpi('Operating Expenses', '$' + num(opex.ytd), '', pct(R ? opex.ytd / R : 0) + ' of revenue', opex.values, 'cost'),
            kpi('Net Profit Margin', pct(R ? np / R : 0), np < 0 ? 'neg' : 'pos', 'net profit ÷ revenue', ratio(L.np, rev.values), np < 0 ? 'loss' : 'prof'),
            kpi('Gross Profit Margin', pct(R ? gp / R : 0), '', 'gross profit ÷ revenue', ratio(L.gp, rev.values), 'prof'),
            kpi('Net Profits', '$' + num(np), np < 0 ? 'neg' : 'pos', 'avg $' + num(np / nm) + ' / month', L.np, np < 0 ? 'loss' : 'prof'),
            kpi('Total Invoices', num(T.invoices), '', 'avg ' + num(T.invoices / nm, 1) + ' / month', col(function (b) { return b.invoices; }), 'cust')];
        var k2 = [kpi('Grams Sold', num(U.Gram.qty), '', '$' + num(U.Gram.amt) + ' revenue', col(function (b) { return b.uom.Gram.qty; }), 'vol'),
            kpi('Nos Sold', num(U.Nos.qty), '', '$' + num(U.Nos.amt) + ' revenue', col(function (b) { return b.uom.Nos.qty; }), 'vol'),
            kpi('LBS Sold', num(U.LBS.qty), '', '$' + num(U.LBS.amt) + ' revenue', col(function (b) { return b.uom.LBS.qty; }), 'vol'),
            kpi('Average Invoice Value', '$' + num(T.avg_invoice), '', 'revenue ÷ invoices', col(function (b) { return b.invoices ? b.avg_invoice : null; }), 'cust'),
            kpi('Active Customers', num(T.customers), '', 'bought in the period', null, 'cust'),
            kpi('Avg Price / Gram', '$' + num(U.Gram.avg, 2), '', range('Gram'), col(function (b) { return b.uom.Gram.qty ? b.uom.Gram.avg : null; }), 'vol'),
            kpi('Avg Price / Nos', '$' + num(U.Nos.avg, 2), '', range('Nos'), col(function (b) { return b.uom.Nos.qty ? b.uom.Nos.avg : null; }), 'vol'),
            kpi('Avg Price / LBS', '$' + num(U.LBS.avg, 2), '', range('LBS'), col(function (b) { return b.uom.LBS.qty ? b.uom.LBS.avg : null; }), 'vol')];
        var mix = S.product_lines.filter(function (p) { return p.revenue > 0.5; }).map(function (p) { return { label: p.label, value: p.revenue }; });
        function band(t) { return '<div class="mr-band">' + esc(t) + '</div>'; }
        function ch(title, html) { return '<div class="mr-card mr-ch"><div class="mr-title">' + esc(title) + '</div>' + html + '</div>'; }
        // top 8 product lines by revenue (direct income) and their cost of sales
        var direct = (grp.direct ? grp.direct.rows : []).slice().sort(function (a, b) { return b.ytd - a.ytd; }).filter(function (r) { return r.ytd > 0.5; }).slice(0, 8);
        var cogsBy = {};
        (grp.cogs_prod ? grp.cogs_prod.rows : sec.cogs.groups.reduce(function (a, g) { return a.concat(g.rows || []); }, [])).forEach(function (r) { cogsBy[r.label] = r; });
        // TSBC: each revenue head has its own cost head under another name
        var cogsOf = { 'Sales Fresh Frozen': 'Cost of Goods Sold', 'Intercomapny Revenue': 'Intercompany COGS', 'Intercompany Revenue': 'Intercompany COGS' };
        function cogsFor(l) { return cogsBy[l] || cogsBy[cogsOf[l]]; }
        // the unit most of the revenue is sold in (MTM: grams, TSBC: LBS)
        var main = ['Gram', 'LBS', 'Nos'].sort(function (a, b) { return U[b].amt - U[a].amt; })[0], mainName = { Gram: 'Grams', LBS: 'LBS', Nos: 'Nos' }[main];
        var opexSeries = opex.groups.filter(function (g) { return Math.abs(g.ytd || 0) > 0.5; }).map(function (g) { return { name: g.label, values: g.values }; });
        var gv = function (key) { return grp[key] ? grp[key].values : d.months.map(function () { return 0; }); };
        var invoiced = d.ar.paid.map(function (p, i) { return p + (d.ar.out[i] || 0); });
        var h = ['<div class="mr-dash-head"><div>' + esc(d.title) + ' PROFITABILITY DASHBOARD</div><span>' + esc(period().toUpperCase()) +
            (d.filters.exclude_ic ? ' · INTER-COMPANY EXCLUDED' : '') + '</span></div>',
            '<div class="mr-dash-top"><div><div class="mr-kpis8">' + k1.join('') + '</div><div class="mr-kpis8">' + k2.join('') + '</div></div>' +
            ch('Revenue by Product Line (share of total)', svgDonut(mix)) + '</div>',
            band('Profitability Trends'), '<div class="mr-grid">',
            ch('Revenue vs COGS & Gross Margin %', svgChart({ labels: labels, series: [{ name: 'Revenue', values: rev.values }, { name: 'Cost of Goods Sold', values: cogs.values }],
                line: { name: 'Gross Margin %', values: ratio(L.gp, rev.values), pct: 1 } })),
            ch('Net Profit & Net Margin %', svgChart({ labels: labels, series: [{ name: 'Net Profit', values: L.np, color: '#16a34a', neg: '#dc2626' }],
                line: { name: 'Net Margin %', values: ratio(L.np, rev.values), pct: 1 } })), '</div>',
            band('Cost Structure'), '<div class="mr-grid">',
            ch('Operating Expense Mix & OpEx % of Revenue', svgChart({ labels: labels, stacked: 1, series: opexSeries,
                line: { name: 'OpEx % of Revenue', values: ratio(opex.values, rev.values), pct: 1 } })),
            ch('Inventory Gains vs Losses', svgChart({ labels: labels, series: [{ name: 'Inventory gain', values: gv('oth_inc'), color: '#16a34a' },
                { name: 'Inventory loss', values: gv('oth_exp'), color: '#dc2626' }], line: { name: 'Net other income / (expense)', values: sec.other.values, color: '#1f3a5f' } })), '</div>',
            band('Product Mix & Profitability'), '<div class="mr-grid">',
            ch('Revenue Mix Shift: Top 8 Product Lines by Month', svgChart({ labels: labels, stacked: 1,
                series: direct.map(function (r) { return { name: r.label, values: r.values }; }) })),
            ch('Product Line Profitability: Revenue vs COGS (YTD)', svgHBar({ labels: direct.map(function (r) { return r.label; }),
                series: [{ name: 'Revenue', values: direct.map(function (r) { return r.ytd; }) },
                    { name: 'COGS', values: direct.map(function (r) { return cogsFor(r.label) ? cogsFor(r.label).ytd : 0; }) }] })), '</div>',
            band('Sales Volume & Pricing'), '<div class="mr-grid">',
            ch('Revenue by Unit of Measure', svgChart({ labels: labels, stacked: 1, series: [
                { name: 'Grams', values: S.by_month.map(function (b) { return b.uom.Gram.amt; }) },
                { name: 'Nos', values: S.by_month.map(function (b) { return b.uom.Nos.amt; }) },
                { name: 'LBS', values: S.by_month.map(function (b) { return b.uom.LBS.amt; }) }] })),
            ch(mainName + ' Sold vs Average Price per ' + (main === 'Gram' ? 'Gram' : main), svgChart({ labels: labels, money: false, series: [{ name: mainName + ' sold', values: S.by_month.map(function (b) { return b.uom[main].qty; }) }],
                line: { name: 'Avg $ / ' + main.toLowerCase(), values: S.by_month.map(function (b) { return b.uom[main].avg; }) } })), '</div>',
            band('Cash Collection & Receivables'), '<div class="mr-grid">',
            ch('Invoiced vs Collected vs Outstanding', svgChart({ labels: labels, series: [{ name: 'Invoiced', values: invoiced }, { name: 'Collected', values: d.ar.paid, color: '#16a34a' }],
                line: { name: 'Outstanding', values: d.ar.out } })),
            ch('Receivables as % of Monthly Sales', svgChart({ labels: labels, series: [], line: { name: 'Receivables % of sales', values: d.ar.pct, pct: 1, color: '#1f3a5f' } })),
            '</div>'];
        $body.html(h.join(''));
    }

    // ------------------------------------------------------------ MTM Analysis (as the workbook's Analysis sheet)
    function renderAnalysisMtm() {
        var d = state.data, S = d.sales;
        if (!S) return renderAnalysis();
        var subs = [['month', 'Analysis by month'], ['pl', 'Quantitative revenue by product line'], ['top', 'Top 15 strains / items'],
            ['plm', 'Net revenue by product line and month'], ['cm', 'Net revenue by customer and month'], ['cq', 'Quantitative revenue by customers'],
            ['strains', 'Strains / items by net revenue'], ['aging', 'Receivables aging'], ['register', 'Sales Invoices']];
        if (!subs.some(function (s) { return s[0] === state.sub; })) state.sub = 'month';
        if (state.sub === 'aging' || state.sub === 'register') return renderAnalysis(subs);
        var h = ['<div class="mr-subtabs">' + subs.map(function (s) {
            return '<button data-sub="' + s[0] + '" class="' + (state.sub === s[0] ? 'active' : '') + '">' + esc(s[1]) + '</button>';
        }).join('') + '</div>'], t = [];
        function th(cols) { return '<thead><tr>' + cols.map(function (x, i) { return '<th' + (i ? '' : ' class="lbl"') + '>' + esc(x) + '</th>'; }).join('') + '</tr></thead>'; }
        function td(v, dp) { return Math.abs(Number(v) || 0) < 0.005 ? '<td class="zero">–</td>' : '<td>' + num(v, dp) + '</td>'; }
        var smax = 1;
        function shareTd(v) { var w = Math.max(0, Math.min(100, (Number(v) || 0) / (smax || 1) * 100)); return '<td class="mr-share"><span style="width:' + w.toFixed(1) + '%"></span><b>' + pct(v) + '</b></td>'; }
        var M = d.months.map(function (m) { return m.label.split(' ')[0]; }), T = S.total;
        function uomCells(u) { return td(u.amt) + td(u.qty, 2) + td(u.avg, 2); }
        function qtyRow(r, cls) {
            return '<tr class="' + (cls || 'item') + '"><td class="lbl">' + esc(r.label) + '</td>' + td(r.revenue) + shareTd(r.share) +
                uomCells(r.grams) + uomCells(r.nos) + uomCells(r.lbs) + '</tr>';
        }
        function qtyTotal(rows, first) {
            var z = function (k, f) { return sum(rows.map(function (r) { return r[k][f]; })); };
            var o = { label: first, revenue: sum(rows.map(function (r) { return r.revenue; })), share: sum(rows.map(function (r) { return r.share; })) };
            ['grams', 'nos', 'lbs'].forEach(function (k) { var a = z(k, 'amt'), q = z(k, 'qty'); o[k] = { amt: a, qty: q, avg: q ? a / q : 0 }; });
            return qtyRow(o, 'total');
        }
        var QH = ['Net Revenue', 'Share', 'Net Revenue for Items Sold in Grams', 'Qty (Grams)', 'Avg $ / Gram', 'Net Revenue for Items Sold in Nos', 'Qty (Nos)',
            'Avg $ / Nos', 'Net Revenue for Items Sold in LBS', 'Qty (LBS)', 'Avg $ / LBS'];
        var srows = { pl: S.product_lines, cq: S.customers, top: S.top15 || S.strains.slice(0, 15), strains: S.strains }[state.sub] || [];
        smax = Math.max.apply(null, srows.map(function (r) { return r.share || 0; }).concat([0.0001]));
        if (state.sub === 'month') {
            var K = ['Gram', 'Nos', 'LBS', 'Grain'], N = { Gram: 'Grams', Nos: 'Nos', LBS: 'LBS', Grain: 'Grains' };
            var head = ['Month', 'Net Revenue', 'Invoices', 'Avg Invoice Value', 'MoM Growth', 'Cumulative Revenue'];
            K.forEach(function (k) { head.push('Net Revenue for Items Sold in ' + N[k], 'Qty Sold ' + N[k], 'Avg $ / ' + (k === 'Gram' ? 'Gram' : k === 'Grain' ? 'Grain' : k)); });
            t.push('<table class="mr-table mr-list">' + th(head) + '<tbody>' + S.by_month.map(function (b, i) {
                return '<tr class="item"><td class="lbl">' + esc(M[i]) + '</td>' + td(b.revenue) + td(b.invoices) + td(b.avg_invoice) + '<td>' + (b.mom == null ? '–' : pct(b.mom)) + '</td>' +
                    td(b.cumulative) + K.map(function (k) { return uomCells(b.uom[k]); }).join('') + '</tr>';
            }).join('') + '<tr class="total"><td class="lbl">Total</td>' + td(T.revenue) + td(T.invoices) + td(T.avg_invoice) + '<td></td>' + td(T.revenue) +
                K.map(function (k) { return uomCells(T.uom[k]); }).join('') + '</tr></tbody></table>');
            t.push('<div class="mr-foot"><b>Number of customers: ' + num(T.customers) + '</b> · Invoices = submitted sales invoices of the month (credit notes not counted). ' +
                'Net revenue = invoice item net amount (excl. freight), credit notes deducted.</div>');
        } else if (state.sub === 'pl') {
            t.push('<table class="mr-table mr-list">' + th(['Product Line'].concat(QH)) + '<tbody>' + S.product_lines.map(function (r) { return qtyRow(r); }).join('') +
                qtyTotal(S.product_lines, 'Total') + '</tbody></table>');
        } else if (state.sub === 'top') {
            t.push('<table class="mr-table mr-list mr-narrow">' + th(['Strain / Item', 'Net Revenue', 'Share']) + '<tbody>' + (S.top15 || S.strains.slice(0, 15)).map(function (r) {
                return '<tr class="item"><td class="lbl">' + esc(r.label) + '</td>' + td(r.revenue) + shareTd(r.share) + '</tr>';
            }).join('') + '</tbody></table>');
        } else if (state.sub === 'plm' || state.sub === 'cm') {
            var rows = state.sub === 'plm' ? S.product_lines : S.customers;
            var colT = M.map(function (x, i) { return sum(rows.map(function (r) { return r.months[i]; })); });
            t.push('<table class="mr-table mr-list">' + th([state.sub === 'plm' ? 'Product Line' : "Customer's Name"].concat(M).concat(['Total'])) + '<tbody>' +
                rows.map(function (r) {
                    return '<tr class="item"><td class="lbl">' + esc(r.label) + '</td>' + r.months.map(function (v) { return td(v); }).join('') + '<td class="ytd">' + num(r.revenue) + '</td></tr>';
                }).join('') + '<tr class="total"><td class="lbl">Total</td>' + colT.map(function (v) { return td(v); }).join('') + td(sum(colT)) + '</tr></tbody></table>');
        } else if (state.sub === 'cq') {
            t.push('<table class="mr-table mr-list">' + th(["Customer's Name"].concat(QH)) + '<tbody>' + S.customers.map(function (r) { return qtyRow(r); }).join('') +
                qtyTotal(S.customers, 'Total') + '</tbody></table>');
        } else {
            t.push('<input class="form-control mr-search" placeholder="Search strain / item…">');
            t.push('<table class="mr-table mr-list mr-narrow">' + th(['Strain / Item', 'Net Revenue', 'Share']) + '<tbody>' + S.strains.map(function (r) {
                return '<tr class="item" data-q="' + esc(r.label.toLowerCase()) + '"><td class="lbl">' + esc(r.label) + '</td>' + td(r.revenue) + shareTd(r.share) + '</tr>';
            }).join('') + '<tr class="total"><td class="lbl">Total</td>' + td(T.revenue) + '<td>' + pct(1) + '</td></tr></tbody></table>');
        }
        var excl = d.filters.exclude_ic ? 'inter-company customers excluded' : 'all customers';
        var chips = [['Net revenue', '$' + num(T.revenue)], ['Invoices', num(T.invoices)], ['Avg invoice', '$' + num(T.avg_invoice)], ['Customers', num(T.customers)],
            ['Product lines', num(S.product_lines.length)], ['Strains / items', num(S.strains.length)]];
        h.unshift('<div class="mr-chips">' + chips.map(function (c) { return '<div><span>' + esc(c[0]) + '</span><b>' + c[1] + '</b></div>'; }).join('') + '</div>');
        $body.html(card('Analysis Tables', period() + ' · submitted invoices only · ' + excl, h.join('') + '<div class="mr-scroll mr-an">' + t.join('') + '</div>'));
    }

    // ------------------------------------------------------------ editing helpers
    function canEdit() { return state.data && state.data.can_edit; }
    function inp(name, field, val, type, cls) {
        if (!canEdit()) return type === 'text' ? esc(val) : num(val, 4);
        return '<input class="mr-in ' + (cls || '') + '" data-name="' + esc(name) + '" data-field="' + field + '" type="' + (type || 'number') +
            '" step="any" value="' + esc(val == null ? '' : val) + '">';
    }
    $root.on('change', '.mr-in', function () {
        var $i = $(this);
        $i.addClass('saving');
        frappe.call({ method: API + 'save_input', args: { name: $i.data('name'), field: $i.data('field'), value: $i.val() } }).then(function () {
            frappe.show_alert({ message: __('Saved – reports recalculated'), indicator: 'green' }, 3);
            load(true);
        }, function () { $i.removeClass('saving').addClass('error'); });
    });
    $root.on('change', '.mr-qty', function () {
        var $i = $(this), v = $i.val();
        frappe.call({ method: API + 'save_qty_override', args: { product: $i.data('product'), qty: v, use: v === '' ? 0 : 1 } }).then(function () {
            frappe.show_alert({ message: __('Quantity saved'), indicator: 'green' }, 3);
            load(true);
        });
    });
    $root.on('click', '[data-add]', function () {
        var sec = $(this).data('add');
        frappe.prompt({ fieldname: 'label', label: __('Label'), fieldtype: 'Data', reqd: 1 }, function (v) {
            frappe.call({ method: API + 'add_input', args: { report: state.data.report, section: sec, label: v.label } }).then(function () { load(true); });
        }, __('Add row'));
    });
    $root.on('click', '[data-del]', function () {
        var name = $(this).data('del');
        frappe.confirm(__('Delete this row? Reports that use it will recalculate.'), function () {
            frappe.call({ method: API + 'delete_input', args: { name: name } }).then(function () { load(true); });
        });
    });
    function del(name) { return canEdit() ? '<a class="mr-del" data-del="' + esc(name) + '" title="Delete">×</a>' : ''; }
    function addBtn(sec, label) { return canEdit() ? '<button class="btn btn-xs btn-default mr-add" data-add="' + sec + '">+ ' + esc(label) + '</button>' : ''; }

    // ------------------------------------------------------------ MTM Costing & Break-even
    function renderCosting() {
        var d = state.data, c = d.costing, fx = c.fixed, h = [];
        function fxRows(title, rows) {
            h.push('<tr class="group"><td class="lbl">' + esc(title) + '</td><td></td><td></td></tr>');
            var t0 = sum(rows.map(function (r) { return r[1]; }));
            if (!rows.some(function (r) { return Math.abs(r[1]) >= 0.5; }) && Math.abs(t0) < 0.5) { h.pop(); return; }
            rows.forEach(function (r) {
                if (Math.abs(r[1]) < 0.5) return;
                h.push('<tr class="item"><td class="lbl">' + esc(r[0]) + '</td><td>' + num(r[1]) + '</td><td>' + pct(fx.total ? r[1] / fx.total : 0) + '</td></tr>');
            });
            var t = sum(rows.map(function (r) { return r[1]; }));
            h.push('<tr class="sub"><td class="lbl">Total ' + esc(title.toLowerCase()) + '</td><td>' + num(t) + '</td><td>' + pct(fx.total ? t / fx.total : 0) + '</td></tr>');
        }
        h.push('<table class="mr-table"><thead><tr><th class="lbl">2. Fixed costs (from P&L MTM)</th><th>YTD ($)</th><th>% of total</th></tr></thead><tbody>');
        fxRows('Payroll & management', fx.payroll);
        fxRows('Facility & set-up', fx.facility);
        fxRows('Other fixed expenses', fx.other);
        h.push('<tr class="grand"><td class="lbl">Total fixed costs</td><td>' + num(fx.total) + '</td><td>100%</td></tr>');
        h.push('<tr class="check"><td class="lbl">Check: fixed costs + overheads in the box − P&L total operating expenses</td><td>' +
            num(c.checks.fixed_plus_box_vs_opex, 2) + '</td><td></td></tr></tbody></table>');
        var box = '<table class="mr-table"><thead><tr><th class="lbl">Overheads absorbed into product cost – not in fixed costs</th><th>YTD ($)</th></tr></thead><tbody>' +
            c.box.filter(function (r) { return Math.abs(r[1]) >= 0.5; }).map(function (r) { return '<tr class="item"><td class="lbl">' + esc(r[0]) + '</td><td>' + num(r[1]) + '</td></tr>'; }).join('') +
            '<tr class="sub"><td class="lbl">Total overheads absorbed</td><td>' + num(c.box_total) + '</td></tr>' +
            '<tr class="item"><td class="lbl">Absorption rate = total ÷ revenue of the products below</td><td>' + pct(c.oh_rate) + '</td></tr></tbody></table>' +
            '<div class="mr-foot">These operating expenses are charged to every product in proportion to its average selling price and included in its variable cost, ' +
            'so they are left out of fixed costs. Outside lab processing and decarb loss (P&L "Others") are charged directly to live resin / VRR in the Variable Cost Report.</div>';
        var p = ['<table class="mr-table mr-list"><thead><tr><th class="lbl">Product</th><th>Unit</th><th>Qty sold</th><th>Revenue ($)</th><th>Avg selling price</th>' +
            '<th>Material & direct</th><th>Overhead absorbed</th><th>Variable cost</th><th>Total variable</th><th>Fixed cost / unit</th>' +
            '<th>Break-even price</th><th>Profit / unit</th><th>Margin %</th></tr></thead><tbody>'];
        c.products.forEach(function (r) {
            var q = canEdit() ? '<input class="mr-in mr-qty' + (r.override ? ' typed' : '') + '" data-product="' + esc(r.label) + '" type="number" step="any" ' +
                'placeholder="' + esc(r.erp_qty) + '" value="' + (r.override ? r.qty : '') + '" title="Blank = ERP quantity (' + r.erp_qty + ')">' : num(r.qty, 2);
            p.push('<tr class="item' + (r.margin < 0 ? ' loss' : '') + '"><td class="lbl">' + esc(r.label) +
                (r.other_uom ? ' <span class="mr-flag" title="Not counted (other UOM): ' + esc(r.other_uom) + '">uom</span>' : '') + '</td><td class="txt">' + r.unit +
                '</td><td>' + q + '</td><td><a data-drill="' + dkey({ accounts: [r.account] }) + '">' + num(r.revenue) + '</a></td><td>' + num(r.asp, 2) +
                '</td><td>' + num(r.material, 4) + '</td><td>' + num(r.overhead, 4) + '</td><td>' + num(r.variable, 4) + '</td><td>' + num(r.total_variable) +
                '</td><td>' + num(r.fixed, 4) + '</td><td><b>' + num(r.breakeven, 2) + '</b></td><td>' + num(r.profit, 2) + '</td><td>' + pct(r.margin) + '</td></tr>');
        });
        p.push('<tr class="total"><td class="lbl">Total</td><td></td><td></td><td>' + num(c.total_revenue) + '</td><td colspan="4"></td><td>' + num(c.total_variable) +
            '</td><td colspan="4"></td></tr>');
        p.push('<tr class="item"><td class="lbl">Fixed cost absorption rate (% of selling price)</td><td colspan="12" class="txt">' + pct(c.fx_rate) +
            ' — total fixed costs ÷ revenue of these products. Fixed cost per unit = average selling price × this rate.</td></tr>');
        p.push('<tr class="item"><td class="lbl">Overhead absorption rate (% of selling price)</td><td colspan="12" class="txt">' + pct(c.oh_rate) + '</td></tr>');
        p.push('<tr class="check"><td class="lbl">Check: overheads absorbed − overheads in the box</td><td colspan="12" class="txt">' +
            (c.checks.overheads_absorbed == null ? 'a product with revenue has no quantity' : num(c.checks.overheads_absorbed, 2)) + '</td></tr>');
        p.push('<tr class="check"><td class="lbl">Check: fixed costs absorbed − total fixed costs</td><td colspan="12" class="txt">' +
            (c.checks.fixed_absorbed == null ? 'a product with revenue has no quantity' : num(c.checks.fixed_absorbed, 2)) + '</td></tr></tbody></table>');
        var s = c.summary, rv = s.revenue || 1;
        var ps = '<table class="mr-table"><thead><tr><th class="lbl">3. Profit summary for the products above</th><th>YTD ($)</th><th>% of revenue</th></tr></thead><tbody>' +
            [['Revenue', s.revenue, 'item'], ['Less: material & direct costs', s.material, 'item'], ['Less: overheads absorbed (box)', s.overheads, 'item'],
                ['Contribution margin', s.contribution, 'sub'], ['Less: fixed costs', s.fixed, 'item'], ['Profit / (loss)', s.profit, 'grand']].map(function (r) {
                return '<tr class="' + r[2] + '"><td class="lbl">' + r[0] + '</td><td>' + num(r[1]) + '</td><td>' + pct(r[1] / rv) + '</td></tr>';
            }).join('') + '<tr class="item"><td class="lbl">Break-even revenue (fixed costs ÷ contribution margin %)</td><td>' + num(s.breakeven_revenue) +
            '</td><td></td></tr></tbody></table><div class="mr-foot">This differs from net profit on P&L MTM because material is at its Variable Cost Report rate, ' +
            'not at the ERP stock value. Liquid Live Resin includes LLR Tier 1/2/3; VRR includes VRR Tier 1/2. Not costed: Copacking and Hardware sold on its own. ' +
            'Qty sold = submitted Sales Invoice quantity in the product\'s unit (blank box = ERP quantity; type a figure to override).</div>';
        $body.html(card(d.title, 'Product Costing & Break-even Report | ' + period() + ' (YTD)',
            '<h5 class="mr-h">1. Cost per unit and break-even selling price by product</h5><div class="mr-scroll">' + p.join('') + '</div>' +
            '<div class="mr-two" style="margin-top:18px">' + '<div>' + h.join('') + '</div><div>' + box + '</div></div>' +
            '<div class="mr-narrow-in">' + ps + '</div>'));
    }

    // ------------------------------------------------------------ MTM Variable Cost
    function renderVcMtm() {
        var d = state.data, c = d.costing, h = [];
        h.push('<table class="mr-table mr-list"><thead><tr><th class="lbl">SKU</th><th>Unit</th><th>Material ($/unit)</th><th>Hardware ($/unit)</th>' +
            '<th>Outside lab ($/unit)</th><th>Decarb loss ($/unit)</th><th>MATERIAL & DIRECT COST ($/unit)</th><th class="lbl">How it is made</th>' +
            '<th>lb fresh frozen extracted / unit</th><th>g refined / unit</th><th></th></tr></thead><tbody>');
        c.skus.forEach(function (s) {
            h.push('<tr class="item"><td class="lbl">' + inp(s.name, 'label', s.label, 'text', 'w-lbl') + '</td><td>' + inp(s.name, 'unit', s.unit, 'text', 'w-unit') +
                '</td><td>' + inp(s.name, 'v1', s.material) + '</td><td>' + inp(s.name, 'v2', s.hardware) + '</td><td>' + num(s.lab, 4) + '</td><td>' +
                num(s.decarb, 4) + '</td><td><b>' + num(s.cost, 4) + '</b></td><td class="lbl">' + inp(s.name, 'notes', s.notes, 'text', 'w-note') +
                '</td><td>' + inp(s.name, 'v3', s.lb_ff) + '</td><td>' + inp(s.name, 'v4', s.g_refined) + '</td><td>' + del(s.name) + '</td></tr>');
        });
        h.push('</tbody></table>' + addBtn('sku', 'SKU'));
        var r = ['<table class="mr-table mr-list"><thead><tr><th class="lbl">Cost</th><th>P&L YTD ($)</th><th>Adjustment ($)</th><th>Used ($)</th>' +
            '<th>Volume (ERP)</th><th>Volume unit</th><th>Rate ($ per unit)</th></tr></thead><tbody>'];
        c.rates.forEach(function (x) {
            r.push('<tr class="item"><td class="lbl">' + esc(x.label) + '</td><td><a data-drill="' + dkey({ accounts: [x.account] }) + '">' + num(x.pl, 2) +
                '</a></td><td>' + inp(x.name, 'v1', x.adjustment) + '</td><td>' + num(x.used, 2) + '</td><td>' + inp(x.name, 'v2', x.volume) + '</td><td class="txt">' +
                esc(x.unit) + '</td><td><b>' + num(x.rate, 4) + '</b></td></tr>' + (x.notes ? '<tr class="foot"><td class="lbl" colspan="7">' + esc(x.notes) + '</td></tr>' : ''));
        });
        r.push('</tbody></table>');
        var ch = ['<table class="mr-table mr-list"><thead><tr><th class="lbl">Step</th><th class="lbl">Input</th><th>Input qty</th><th>Input cost ($/unit)</th>' +
            '<th>Extra purchase ($)</th><th>Input cost ($)</th><th>Direct cost ($)</th><th>Total cost ($)</th><th>Output qty</th><th>Cost / output</th></tr></thead><tbody>'];
        c.chain.forEach(function (x) {
            ch.push('<tr class="item"><td class="lbl">' + esc(x.label) + '</td><td class="lbl">' + inp(x.name, 'unit', x.input, 'text', 'w-note') + '</td><td>' +
                inp(x.name, 'v1', x.qty) + '</td><td>' + (x.ref === 'chain' ? num(x.unit_cost, 4) + ' <span class="mr-flag" title="cost per output of the step above">↑</span>' :
                    inp(x.name, 'v2', x.raw_cost)) + '</td><td>' + inp(x.name, 'v3', x.extra) + '</td><td>' + num(x.input_cost) + '</td><td>' +
                (x.ref === 'lab' ? num(x.direct) : inp(x.name, 'v4', x.direct)) + '</td><td>' + num(x.total) + '</td><td>' + inp(x.name, 'v5', x.output) +
                '</td><td><b>' + num(x.out_cost, 4) + '</b></td></tr>');
        });
        ch.push('</tbody></table><div class="mr-foot">In-house route only. The SKU costs in section 1 also blend stock bought in and Motley Terpz stock.</div>');
        $body.html(card(d.title, 'Variable Cost Report – material and direct cost per unit by SKU | ' + period() +
            (canEdit() ? ' · edit any white box; Costing & Break-even recalculates' : ' · read only'),
            '<h5 class="mr-h">1. Material and direct cost per unit</h5><div class="mr-scroll">' + h.join('') + '</div>' +
            '<h5 class="mr-h">2. Direct processing costs from the P&L (COGS section)</h5><div class="mr-scroll">' + r.join('') + '</div>' +
            '<h5 class="mr-h">3. Main chain (material only): fresh frozen → bubble hash → rosin → tiers</h5><div class="mr-scroll">' + ch.join('') + '</div>'));
    }

    // ------------------------------------------------------------ TSBC SP & Cost Analysis
    function renderSP() {
        var d = state.data, hv = d.harvest, h = [];
        h.push('<table class="mr-table mr-list"><thead><tr><th class="lbl">Harvest</th><th>Period</th><th>LBS harvested</th><th>Variable cost</th>' +
            '<th>Variable / lb</th><th>Fixed allocated</th><th>Fixed / lb</th><th>Break-even S.P / lb</th><th>Avg selling price / lb</th>' +
            '<th>Margin / lb</th><th>Margin %</th></tr></thead><tbody>');
        hv.sp.forEach(function (s) {
            h.push('<tr class="item' + (s.margin_lb < 0 ? ' loss' : '') + '"><td class="lbl">' + esc(s.label) + '</td><td class="txt">' + esc(s.period) + '</td><td>' +
                num(s.lbs, 2) + '</td><td>' + num(s.variable) + '</td><td>' + num(s.variable_lb, 4) + '</td><td>' + num(s.fixed) + '</td><td>' +
                num(s.fixed_lb, 4) + '</td><td><b>' + num(s.cost_lb, 4) + '</b></td><td>' + num(s.asp, 2) + '</td><td>' + num(s.margin_lb, 2) + '</td><td>' +
                pct(s.margin_pct) + '</td></tr>');
        });
        // average break-even as the workbook's "Average for N harvests" line:
        // total variable cost / total LBS + total fixed cost / total LBS
        var tl = hv.total_lbs, vt = sum(hv.var_total), avgV = tl ? vt / tl : 0, avgF = tl ? hv.fixed_total / tl : 0, avgBE = avgV + avgF;
        var avgM = hv.asp - avgBE;
        h.push('<tr class="grand"><td class="lbl">Average for ' + hv.sp.length + ' harvest' + (hv.sp.length === 1 ? '' : 's') + '</td><td></td><td>' +
            num(tl, 2) + '</td><td>' + num(vt) + '</td><td>' + num(avgV, 4) + '</td><td>' + num(hv.fixed_total) + '</td><td>' + num(avgF, 4) +
            '</td><td><b>' + num(avgBE, 4) + '</b></td><td>' + num(hv.asp, 2) + '</td><td>' + num(avgM, 2) + '</td><td>' +
            pct(hv.asp ? avgM / hv.asp : 0) + '</td></tr></tbody></table>');
        var kp = '<div class="mr-kpis">' +
            '<div class="mr-kpi"><div class="k-l">Average break-even price / lb</div><div class="k-v">$' + num(avgBE, 2) + '</div>' +
            '<div class="k-s">variable ' + num(avgV, 2) + ' + fixed ' + num(avgF, 2) + ' per lb</div></div>' +
            '<div class="mr-kpi"><div class="k-l">Average selling price / lb</div><div class="k-v">$' + num(hv.asp, 2) + '</div>' +
            '<div class="k-s">' + num(hv.lbs_sold, 0) + ' lbs sold</div></div>' +
            '<div class="mr-kpi ' + (avgM < 0 ? 'neg' : 'pos') + '"><div class="k-l">Margin / lb over break-even</div><div class="k-v">$' + num(avgM, 2) + '</div>' +
            '<div class="k-s">' + pct(hv.asp ? avgM / hv.asp : 0) + ' of selling price</div></div>' +
            '<div class="mr-kpi"><div class="k-l">LBS harvested</div><div class="k-v">' + num(tl, 0) + '</div><div class="k-s">' + hv.sp.length + ' harvests</div></div></div>';
        var heads = hv.sp.length ? hv.sp[0].heads.map(function (x) { return x.label; }) : [];
        var g = ['<table class="mr-table mr-list"><thead><tr><th class="lbl">Cost head</th>' + hv.sp.map(function (s) {
            return '<th>' + esc(s.label) + ' total</th><th>' + esc(s.label) + ' / lb</th>';
        }).join('') + '</tr></thead><tbody>'];
        heads.forEach(function (lbl, i) {
            g.push('<tr class="item"><td class="lbl">' + esc(lbl) + '</td>' + hv.sp.map(function (s) {
                return '<td>' + num(s.heads[i].total) + '</td><td>' + num(s.heads[i].per_lb, 4) + '</td>';
            }).join('') + '</tr>');
        });
        g.push('</tbody></table>');
        $body.html(kp + card('HARVEST SELLING PRICE AND COST ANALYSIS', 'TSBC · ' + period(),
            '<div class="mr-scroll">' + h.join('') + '</div>' +
            '<div class="mr-foot">Average break-even price = total variable cost ÷ total LBS harvested + total fixed cost ÷ total LBS harvested ' +
            '(the workbook\'s "Average for N harvests" line; fixed cost per lb is the same for every harvest).</div>' +
            '<div class="mr-foot">Average selling price per lb = fresh frozen invoiced in the period (' + num(hv.ff_revenue) + ') ÷ LBS sold (' + num(hv.lbs_sold, 2) +
            ') from submitted Sales Invoices' + (d.filters.exclude_ic ? ', inter-company excluded' : ', inter-company included') +
            '. Fixed costs = P&L ' + esc(period()) + ' overheads and operating expenses, allocated by LBS harvested.</div>' +
            '<h5 class="mr-h">Variable cost by head</h5><div class="mr-scroll">' + g.join('') + '</div>'));
    }

    // ------------------------------------------------------------ TSBC Profit & Loss (harvest)
    function renderHPL() {
        var d = state.data, hv = d.harvest, H = hv.harvests, h = [];
        function row(label, ytd, vals, cls) {
            h.push('<tr class="' + (cls || 'item') + '"><td class="lbl">' + label + '</td><td class="ytd">' + num(ytd) + '</td>' +
                vals.map(function (v) { return '<td>' + num(v) + '</td>'; }).join('') + '</tr>');
        }
        h.push('<table class="mr-table"><thead><tr><th class="lbl">YTD Profit and Loss (' + esc(period()) + ')</th><th>YTD</th>' +
            H.map(function (x) { return '<th>' + esc(x.label) + '<div class="cur">' + esc(x.period) + '</div></th>'; }).join('') + '</tr></thead><tbody>');
        h.push('<tr class="group"><td class="lbl">Revenue</td><td></td>' + H.map(function () { return '<td></td>'; }).join('') + '</tr>');
        row('TSBC Revenue (third-party collections, allocated by LBS)', hv.collected, hv.revenue);
        row('Total Revenues', hv.collected, hv.revenue, 'sub');
        h.push('<tr class="head"><td class="lbl">Variable Costs</td><td></td>' + H.map(function () { return '<td></td>'; }).join('') + '</tr>');
        hv.var_lines.forEach(function (c) {
            var lines = c.lines.filter(function (l) { return !zero(l.values); });
            if (!lines.length) return;
            var k = 'h:' + c.cls, tot = H.map(function (x, i) { return sum(lines.map(function (l) { return l.values[i]; })); });
            h.push('<tr class="group clickable" data-tog="' + esc(k) + '"><td class="lbl">' + caret(k) + esc(c.cls) + '</td>' +
                (isOpen(k) ? '<td></td>' + H.map(function () { return '<td></td>'; }).join('') :
                    '<td class="ytd">' + num(sum(tot)) + '</td>' + tot.map(function (v) { return '<td>' + num(v) + '</td>'; }).join('')) + '</tr>');
            if (!isOpen(k)) return;
            lines.forEach(function (l) { row(esc(l.label), sum(l.values), l.values); });
        });
        row('Total COGS (variable)', sum(hv.var_total), hv.var_total, 'sub');
        row('Gross Profit', sum(hv.gross), hv.gross, 'grand');
        h.push('<tr class="head clickable" data-tog="h:fixed"><td class="lbl">' + caret('h:fixed') + 'Fixed Costs (allocated by LBS harvested)</td><td></td>' + H.map(function (x, i) {
            return '<td>' + pct(hv.share[i]) + '</td>';
        }).join('') + '</tr>');
        if (isOpen('h:fixed')) hv.fixed.forEach(function (x) {
            if (Math.abs(x.ytd) < 0.5) return;
            row(esc(x.label), x.ytd, x.values);
        });
        row('Total Operating Expenses', hv.fixed_total, hv.fixed_alloc, 'sub');
        row('Net Profit', sum(hv.net), hv.net, 'grand');
        h.push('</tbody></table>');
        $body.html(card('HARVEST WISE P&L', 'YTD and by harvest', '<div class="mr-scroll">' + h.join('') + '</div>' +
            '<div class="mr-foot">Variable costs per harvest are the typed harvest figures (Variable Cost tab) plus utilities, waste and harvest transport ' +
            'from the P&L within each harvest\'s dates; what those accounts spent outside harvest periods stays in fixed costs, so nothing is lost or counted twice. ' +
            'Revenue = third-party collections of the period (as the workbook), shared by LBS harvested.</div>'));
    }

    // ------------------------------------------------------------ TSBC Variable Cost
    function renderVcTsbc() {
        var d = state.data, inputs = d.inputs, hv = inputs.filter(function (x) { return x.section === 'harvest'; }),
            heads = inputs.filter(function (x) { return x.section === 'harvest_cost'; }), h = [];
        function col(x) { return 'v' + (parseInt(x.ref, 10) || 1); }
        h.push('<table class="mr-table mr-list"><thead><tr><th class="lbl">Harvest</th><th>Period (label)</th><th>From</th><th>To</th><th>LBS harvested</th><th></th></tr></thead><tbody>');
        hv.forEach(function (x) {
            h.push('<tr class="item"><td class="lbl">' + inp(x.name, 'label', x.label, 'text', 'w-unit') + '</td><td>' + inp(x.name, 'notes', x.notes, 'text', 'w-unit') +
                '</td><td>' + inp(x.name, 'date_from', x.date_from, 'date') + '</td><td>' + inp(x.name, 'date_to', x.date_to, 'date') + '</td><td>' +
                inp(x.name, 'v1', x.v1) + '</td><td>' + del(x.name) + '</td></tr>');
        });
        h.push('</tbody></table>' + addBtn('harvest', 'Harvest'));
        var g = ['<table class="mr-table mr-list"><thead><tr><th class="lbl">Cost head</th>' + hv.map(function (x) {
            return '<th>' + esc(x.label) + ' total cost</th><th>LBS</th><th>Cost / LBS</th>';
        }).join('') + '<th></th></tr></thead><tbody>'];
        var tot = hv.map(function () { return 0; });
        heads.forEach(function (r) {
            g.push('<tr class="item"><td class="lbl">' + inp(r.name, 'label', r.label, 'text', 'w-lbl') + '</td>' + hv.map(function (x, i) {
                var v = Number(r[col(x)]) || 0;
                tot[i] += v;
                return '<td>' + inp(r.name, col(x), v) + '</td><td>' + num(x.v1, 2) + '</td><td>' + num(x.v1 ? v / x.v1 : 0, 4) + '</td>';
            }).join('') + '<td>' + del(r.name) + '</td></tr>');
        });
        g.push('<tr class="sub"><td class="lbl">Total Cost</td>' + hv.map(function (x, i) {
            return '<td>' + num(tot[i], 2) + '</td><td>' + num(x.v1, 2) + '</td><td><b>' + num(x.v1 ? tot[i] / x.v1 : 0, 4) + '</b></td>';
        }).join('') + '<td></td></tr>');
        var lbs = sum(hv.map(function (x) { return x.v1; })), all = sum(tot);
        g.push('<tr class="grand"><td class="lbl">All harvests – weighted cost / LBS</td><td colspan="' + (hv.length * 3) + '" class="txt">' +
            num(all) + ' ÷ ' + num(lbs, 2) + ' lbs = <b>' + num(lbs ? all / lbs : 0, 4) + '</b></td><td></td></tr></tbody></table>');
        $body.html(card('VARIABLE COST WORKING', 'Harvest cost inputs · ' + (canEdit() ? 'edit any white box; SP & Cost Analysis and Harvest wise P&L recalculate' : 'read only'),
            '<h5 class="mr-h">Harvests</h5><div class="mr-scroll">' + h.join('') + '</div><h5 class="mr-h">Cost by harvest</h5><div class="mr-scroll">' +
            g.join('') + '</div>' + addBtn('harvest_cost', 'Cost head')));
    }

    // ------------------------------------------------------------ dialogs
    function showAudit() {
        frappe.call({ method: API + 'get_audit', args: { report: rep() } }).then(function (r) {
            var rows = r.message || [];
            var html = rows.length ? '<table class="table table-sm mr-audit"><thead><tr><th>When</th><th>User</th><th>Row</th><th>Field</th><th>Old</th><th>New</th></tr></thead><tbody>' +
                rows.map(function (x) {
                    return '<tr><td>' + esc(frappe.datetime.str_to_user(x.when)) + '</td><td>' + esc(x.user) + '</td><td>' + esc(x.row) + ' <span class="text-muted">(' +
                        esc(x.section) + ')</span></td><td>' + esc(x.field) + '</td><td>' + esc(x.old) + '</td><td>' + esc(x.new) + '</td></tr>';
                }).join('') + '</tbody></table>' : '<p class="text-muted">No edits yet. The figures are as loaded from the workbook.</p>';
            var dlg = new frappe.ui.Dialog({ title: __('Variable Cost change log – {0}', [rep()]), size: 'extra-large',
                fields: [{ fieldtype: 'HTML', fieldname: 'h', options: html }] });
            dlg.show();
        });
    }
    function showChecks() {
        var d = state.data;
        if (!d) return;
        var c = d.checks, ar = c.ar, ok = function (b) { return b ? '<span class="mr-ok">✓</span>' : '<span class="mr-bad">✗</span>'; };
        var html = '<table class="table table-sm"><tbody>' +
            '<tr><td>' + ok(Math.abs(c.np_diff) <= 1) + ' Net profit (report) vs ERP Profit and Loss, ' + esc(period()) + '</td><td class="text-right">' + num(c.np, 2) +
            ' vs ' + num(c.erp_np, 2) + ' (diff ' + num(c.np_diff, 2) + ')</td></tr>' +
            '<tr><td>' + ok(Math.abs(d.notes.check_ytd) < 1) + ' Notes net profit agrees to the P&L</td><td class="text-right">' + num(d.notes.check_ytd) + '</td></tr>' +
            '<tr><td>' + ok(Math.abs(ar.diff) <= 1) + ' Receivables: GL receivable balance vs Payment Ledger (AR ledger), today</td><td class="text-right">' +
            num(ar.gl, 2) + ' vs ' + num(ar.ple, 2) + ' (diff ' + num(ar.diff, 2) + ')</td></tr>' +
            '<tr><td>&nbsp;&nbsp;&nbsp;Outstanding on submitted Sales Invoices (rest = advances / journal entries)</td><td class="text-right">' + num(ar.si, 2) + '</td></tr>' +
            (d.costing ? '<tr><td>' + ok(Math.abs(d.costing.checks.fixed_plus_box_vs_opex) <= 1) + ' Costing: fixed costs + overhead box = P&L operating expenses</td><td class="text-right">' +
                num(d.costing.checks.fixed_plus_box_vs_opex, 2) + '</td></tr>' : '') +
            '<tr><td>' + ok(!c.missing.length) + ' Accounts in the workbook layout that do not exist in the ERP</td><td class="text-right">' +
            (c.missing.length ? esc(c.missing.join(', ')) : 'none') + '</td></tr></tbody></table>';
        if (c.extras.length) {
            html += '<h6>ERP accounts with postings that the workbook layout does not list (shown with * under their parent group)</h6><table class="table table-sm"><tbody>' +
                c.extras.map(function (x) {
                    return '<tr><td>' + esc(x.account) + '</td><td>' + esc(x.group) + '</td><td class="text-right">' + num(x.ytd, 2) + '</td></tr>';
                }).join('') + '</tbody></table>';
        }
        new frappe.ui.Dialog({ title: __('Accountant checks – {0}', [d.company]), size: 'large', fields: [{ fieldtype: 'HTML', fieldname: 'h', options: html }] }).show();
    }

    // ------------------------------------------------------------ real time
    var timer = null;
    function soon() {
        if (!f.auto.get_value()) return;
        clearTimeout(timer);
        timer = setTimeout(function () { if ($(wrapper).is(':visible')) load(); }, 8000);
    }
    ['Sales Invoice', 'Payment Entry', 'Journal Entry', 'Purchase Invoice', 'Stock Entry'].forEach(function (dt) {
        if (frappe.realtime && frappe.realtime.doctype_subscribe) frappe.realtime.doctype_subscribe(dt);
    });
    frappe.realtime.on('list_update', function (msg) {
        if (msg && ['Sales Invoice', 'Payment Entry', 'Journal Entry', 'Purchase Invoice', 'Stock Entry', 'Management Report Input'].indexOf(msg.doctype) >= 0) soon();
    });
    setInterval(function () { if (f.auto.get_value() && $(wrapper).is(':visible') && !document.hidden) load(); }, 5 * 60 * 1000);

    load();
};
