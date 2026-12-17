frappe.pages['consolidated-balance-sheet'].on_page_load = function (wrapper) {
    var page = frappe.ui.make_app_page({ parent: wrapper, title: 'Consolidated Balance Sheet', single_column: true });
    wrapper.page = page;
    var API = 'cannabis_management.api.consolidated_balance_sheet.';
    // open: per-head expand state set by the user; heads not in it follow "Show sub-categories" (Temporary stays shut)
    var state = { tab: 'sofp', data: null, seq: 0, open: {} };
    var WORK = [['bs', 'Consolidated Balance Sheet'], ['TSBC', 'TSBC Balance Sheet'], ['MTM', 'MTM Balance Sheet'], ['MT', 'Motley Balance Sheet']];

    page.main.html(
        '<div class="cbs-root">' +
        '<div class="cbs-sub">MTM + Motley Terpz + TSBC, live from the GL of each company. Inter-company balances are shown when ' +
        '"Include Inter-Company" is ticked; untick it to take them out — the difference that leaves is put in Temporary Accounts so assets still equal liabilities + capital.</div>' +
        '<div class="cbs-filters"></div><div class="cbs-status"></div><div class="cbs-tabs"></div><div class="cbs-body"></div></div>');
    var $root = page.main.find('.cbs-root'), $body = $root.find('.cbs-body');

    function esc(s) { return frappe.utils.escape_html(s == null ? '' : String(s)); }
    function num(n) {
        n = Number(n) || 0;
        if (Math.abs(n) < 0.5) return '–';
        var s = Math.round(Math.abs(n)).toLocaleString('en-US');
        return n < 0 ? '(' + s + ')' : s;
    }
    function ratio(n) { return n == null ? '–' : Number(n).toFixed(2); }

    // ------------------------------------------------------------ filters
    var today = frappe.datetime.str_to_obj(frappe.datetime.get_today());
    var lastMonth = moment(today).subtract(1, 'month').startOf('month');
    var f = {};
    function addFilter(df) {
        var $f = $('<div class="cbs-filter"></div>').appendTo($root.find('.cbs-filters'));
        if (df.fieldtype === 'Check') $f.addClass('cbs-check');
        f[df.fieldname] = frappe.ui.form.make_control({ parent: $f, df: df, render_input: true });
        if (df.default != null) f[df.fieldname].set_value(df.default);
    }
    var D_FROM = moment(lastMonth).startOf('year').format('YYYY-MM-DD'), D_TO = lastMonth.format('YYYY-MM-DD');
    addFilter({ fieldname: 'from_month', label: 'From Month', fieldtype: 'Date', default: D_FROM, change: function () { load(); } });
    addFilter({ fieldname: 'to_month', label: 'To Month', fieldtype: 'Date', default: D_TO, change: function () { load(); } });
    addFilter({ fieldname: 'view', label: 'Statement View', fieldtype: 'Select', options: ['Single Month', 'Whole Year'], default: 'Single Month',
        change: function () { f.report_month.$wrapper.toggle(f.view.get_value() !== 'Whole Year'); render(); } });
    addFilter({ fieldname: 'report_month', label: 'Statement Month', fieldtype: 'Select', options: [''], change: render });
    addFilter({ fieldname: 'include_ic', label: 'Include Inter-Company', fieldtype: 'Check', default: 0, change: function () { load(); } });
    addFilter({ fieldname: 'show_sub', label: 'Show sub-categories', fieldtype: 'Check', default: 1, change: function () { state.open = {}; render(); } });
    addFilter({ fieldname: 'working', label: 'Detail Financials', fieldtype: 'Check', default: 0 });
    addFilter({ fieldname: 'auto', label: 'Auto-refresh', fieldtype: 'Check', default: 1 });

    page.set_primary_action(__('Export to Excel'), function () {
        var a = args();
        a.report_month = f.report_month.get_value();
        a.whole_year = f.view.get_value() === 'Whole Year' ? 1 : 0;
        window.open('/api/method/' + API + 'export_xlsx?' + $.param(a));
    }, 'download');
    page.add_inner_button(__('Print / PDF'), function () { window.print(); });
    page.add_inner_button(__('Refresh'), function () { load(true); });
    page.add_inner_button(__('Expand all'), function () { setAll(true); });
    page.add_inner_button(__('Heads only'), function () { setAll(false); });

    function setAll(open) {
        state.open = {};
        ['ar', 'adv', 'bank', 'cash', 'inv', 'lic', 'prepay', 'fixed', 'temp', 'ap', 'loans', 'equity',
            'n1', 'n2', 'n3', 'n4', 'n5', 'n6', 'n7', 'n8'].forEach(function (g) { state.open[g] = open; });
        render();
    }

    // ------------------------------------------------------------ tabs
    function drawTabs() {
        var tabs = [['sofp', 'Statement of Financial Position'], ['notes', 'Notes to the Accounts']];
        if (f.working.get_value()) tabs = tabs.concat(WORK);
        if (!tabs.some(function (t) { return t[0] === state.tab; })) state.tab = 'sofp';
        $root.find('.cbs-tabs').html(tabs.map(function (t) {
            return '<button data-tab="' + t[0] + '" class="' + (t[0] === state.tab ? 'active' : '') + '">' + esc(t[1]) + '</button>';
        }).join(''));
    }
    $root.on('click', '.cbs-tabs button', function () {
        state.tab = $(this).data('tab');
        $root.find('.cbs-tabs button').removeClass('active');
        $(this).addClass('active');
        render();
    });
    drawTabs();
    function onDetail() {
        var on = !!f.working.get_value();
        f.working.$wrapper.closest('.cbs-filter').toggleClass('is-on', on);
        state.tab = on ? 'bs' : (WORK.some(function (t) { return t[0] === state.tab; }) ? 'sofp' : state.tab);
        drawTabs();
        render();
    }
    f.working.$input.on('change', function () { f.working.set_value(this.checked ? 1 : 0).then(onDetail); });

    // set_value is async: until it settles get_value() is empty, so fall back to the defaults
    function args() {
        return {
            from_month: f.from_month.get_value() || D_FROM, to_month: f.to_month.get_value() || D_TO,
            eliminate: f.include_ic.get_value() ? 0 : 1,
        };
    }

    function load(nocache) {
        var a = args();
        a.nocache = nocache === true ? 1 : 0;
        var seq = ++state.seq;
        if (!state.data) $body.html('<div class="cbs-empty">Loading…</div>');
        $root.addClass('cbs-loading');
        frappe.call({ method: API + 'get_data', args: a }).then(function (r) {
            if (seq !== state.seq) return;
            $root.removeClass('cbs-loading');
            state.data = r.message;
            var months = state.data.months, keep = f.report_month.get_value();
            var opts = months.map(function (m) { return m.label; }).reverse();
            f.report_month.df.options = opts;
            f.report_month.refresh();
            f.report_month.set_value(opts.indexOf(keep) >= 0 ? keep : opts[0]);
            $root.find('.cbs-status').html((state.data.eliminate ?
                '<span class="cbs-pill">Inter-company excluded · difference in Temporary Accounts</span>' :
                '<span class="cbs-pill inc">Inter-company included</span>') +
                ' <span class="muted">built ' + esc(frappe.datetime.prettyDate(state.data.built_at)) + '</span>');
            render();
        }, function () { $root.removeClass('cbs-loading'); $body.html('<div class="cbs-empty">Could not load the balance sheet.</div>'); });
    }

    function monthIdx() {
        var d = state.data, lbl = f.report_month.get_value();
        for (var i = 0; i < d.months.length; i++) if (d.months[i].label === lbl) return i;
        return d.months.length - 1;
    }

    function isOpen(g) {
        if (state.open[g] !== undefined) return state.open[g];
        return !!f.show_sub.get_value() && g !== 'temp' && g !== 'n2';
    }
    $root.on('click', '[data-g]', function () {
        var g = $(this).data('g');
        state.open[g] = !isOpen(g);
        render();
    });
    function caret(g) { return '<span class="cbs-caret">' + (isOpen(g) ? '▾' : '▸') + '</span>'; }

    function render() {
        if (!state.data) return;
        if (state.tab === 'sofp') return renderSofp(reps());
        if (state.tab === 'notes') return renderNotes(reps());
        if (state.tab === 'bs') return renderSheet(state.data, 'MTM + MOTLEY TERPZ + TSBC CONSOLIDATED BALANCE SHEET');
        var e = (state.data.entities || []).filter(function (x) { return x.key === state.tab; })[0];
        if (e) renderSheet(e, e.title + ' BALANCE SHEET');
    }

    // ------------------------------------------------------------ monthly sheet (consolidated or one company)
    function renderSheet(d, title) {
        var t = d.totals, months = state.data.months, n = months.length;
        var head = '<tr><th class="lbl">Assets</th>' + months.map(function (m) { return '<th>' + esc(m.label) + '</th>'; }).join('') + '</tr>';
        var h = [];
        function row(label, vals, cls, attr) {
            h.push('<tr class="' + (cls || '') + '"' + (attr || '') + '><td class="lbl">' + label + '</td>' +
                vals.map(function (v) { return '<td>' + num(v) + '</td>'; }).join('') + '</tr>');
        }
        function blank() { h.push('<tr class="gap"><td colspan="' + (n + 1) + '"></td></tr>'); }
        h.push('<table class="cbs-table"><thead>' + head + '</thead><tbody>');
        d.sections.forEach(function (s) {
            if (s.group === 'ap') {
                row('Total current assets', t.current_assets, 'total');
                row('Total fixed assets', t.fixed_assets, 'total');
                row('Total Assets', t.total_assets, 'grand');
                blank();
                h.push('<tr class="head"><td class="lbl">Liabilities and Owner\'s Equity</td>' + months.map(function (m) { return '<td>' + esc(m.label) + '</td>'; }).join('') + '</tr>');
            }
            if (s.group === 'equity') { row('Total current liabilities', t.current_liabilities, 'total'); blank(); }
            var g = s.group;
            row(caret(g) + esc(s.title) + ' <span class="cbs-count">' + s.rows.length + '</span>', s.total, 'group clickable', ' data-g="' + g + '"');
            if (isOpen(g)) s.rows.forEach(function (r) {
                row(esc(r.label), r.values, 'item' + (r.key === 'ic_diff' ? ' icd' : ''));
            });
        });
        row('Total owner\'s equity', t.equity, 'total');
        row('Total Liabilities and Owner\'s Equity', t.total_le, 'grand');
        row('Balance check (Assets − Liabilities & Equity)', t.check, 'check');
        blank();
        h.push('<tr class="head"><td class="lbl">Financial Ratios</td>' + months.map(function (m) { return '<td>' + esc(m.label) + '</td>'; }).join('') + '</tr>');
        d.ratios.forEach(function (r) {
            var money = /Working Capital/.test(r[0]);
            h.push('<tr class="item"><td class="lbl">' + esc(r[0]) + '</td>' +
                r[1].map(function (v) { return '<td>' + (money ? num(v) : ratio(v)) + '</td>'; }).join('') + '</tr>');
        });
        h.push('</tbody></table>');
        var note = '';
        if (d.residual && d.residual.length) {
            var ic = d.residual.filter(function (r) { return r.ic; }), other = d.residual.filter(function (r) { return !r.ic; });
            var list = function (rows, label) {
                return rows.length ? '<tr class="total"><td colspan="3">' + esc(label) + '</td></tr>' + rows.map(function (r) {
                    return '<tr><td>' + esc(r.account) + '</td><td>' + esc(r.company) + '</td><td class="num">' + num(r.value) + '</td></tr>';
                }).join('') + '<tr class="total"><td>Net</td><td></td><td class="num">' + num(rows.reduce(function (a, r) { return a + r.value; }, 0)) + '</td></tr>' : '';
            };
            note = '<details class="cbs-residual"><summary>What is in Inter-Company Elimination Difference, ' + esc(months[n - 1].label) + ' (' + d.residual.length +
                ' balances)</summary><table>' + list(ic, 'Inter-company balances taken out (the only adjustment; every other line is the actual ERP balance)') +
                list(other, 'Other') + '</table></details>';
        }
        $body.html('<div class="cbs-card"><div class="cbs-title">' + esc(title) + '</div>' +
            '<div class="cbs-subtitle">' + (state.data.eliminate ? 'Inter-company excluded' : 'Inter-company included') +
            ' · click a head to show or hide its sub-categories</div>' +
            '<div class="cbs-scroll">' + h.join('') + '</div>' + note + '</div>');
    }

    // ------------------------------------------------------------ statement + notes for one month (consolidated)
    function pick(i) {
        var d = state.data, by = {};
        d.sections.forEach(function (s) { by[s.group] = s.rows.map(function (r) { return [r.label, r.values[i]]; }); });
        var pl = 0;
        by.equity.forEach(function (r) { if (/Provisional/.test(r[0])) pl = r[1]; });
        var notes = [
            { no: 1, title: 'Property, plant and equipment', rows: by.fixed },
            { no: 2, title: 'Temporary and valuation accounts', rows: by.temp },
            { no: 3, title: 'Inventory', rows: by.inv },
            { no: 4, title: 'Trade and other receivables', rows: by.ar.concat(by.adv, by.prepay, by.lic.map(function (r) { return ['Licences and dues (prepaid)', r[1]]; })) },
            { no: 5, title: 'Cash in hand and at bank', rows: by.bank.concat(by.cash) },
            { no: 6, title: 'Owner\'s capital', rows: by.equity.filter(function (r) { return !/Provisional/.test(r[0]); }) },
            { no: 7, title: 'Borrowings', subtitle: '(a) Current', rows: by.loans },
            { no: 8, title: 'Trade and other payables', rows: by.ap },
        ];
        var nt = {}, nr = {};
        notes.forEach(function (x) { x.total = x.rows.reduce(function (a, r) { return a + (r[1] || 0); }, 0); nt[x.no] = x.total; nr[x.no] = x.rows; });
        var s = {
            non_current: [['Property, plant and equipment', 1, nt[1]], ['Temporary and valuation accounts', 2, nt[2]]],
            current: [['Inventory', 3, nt[3]], ['Trade and other receivables', 4, nt[4]], ['Cash in hand and at bank', 5, nt[5]]],
            equity: [['Owner\'s capital (net of drawings)', 6, nt[6]], ['Provisional profit / (loss)', null, pl]],
            liabilities: [['Borrowings', 7, nt[7]], ['Trade and other payables', 8, nt[8]]],
        };
        ['non_current', 'current', 'equity', 'liabilities'].forEach(function (k) {
            s[k + '_total'] = s[k].reduce(function (a, r) { return a + (r[2] || 0); }, 0);
        });
        s.total_assets = s.non_current_total + s.current_total;
        s.total_le = s.equity_total + s.liabilities_total;
        s.check = s.total_assets - s.total_le;
        return { month: d.months[i], sofp: s, notes: notes, note_rows: nr };
    }

    // Single Month: the chosen statement month; Whole Year: every month From..To as its own column
    function reps() {
        if (f.view.get_value() === 'Whole Year') return state.data.months.map(function (_m, i) { return pick(i); });
        return [pick(monthIdx())];
    }
    function periodLine(rs) {
        return rs.length > 1 ? 'FOR THE MONTHS ' + esc(rs[0].month.label.toUpperCase()) + ' TO ' + esc(rs[rs.length - 1].month.label.toUpperCase()) +
            ' (EACH AS AT MONTH END)' : 'AS AT ' + asAt(rs[0].month);
    }

    function asAt(m) { return moment(m.end).format('MMMM D, YYYY').toUpperCase(); }
    function icLine() { return state.data.eliminate ? 'INTER-COMPANY EXCLUDED' : 'INTER-COMPANY INCLUDED'; }

    function renderSofp(rs) {
        var h = [], n = rs.length, last = rs[n - 1];
        function cells(vals) { return vals.map(function (v) { return '<td>' + (v == null ? '' : num(v)) + '</td>'; }).join(''); }
        function line(label, note, vals, cls, attr) {
            h.push('<tr class="' + (cls || '') + '"' + (attr || '') + '><td class="lbl">' + label + '</td><td class="note">' + (note || '') + '</td>' + cells(vals) + '</tr>');
        }
        function col(fn) { return rs.map(fn); }
        function block(title, key) {
            line(esc(title), '', col(function () { return null; }), 'group');
            last.sofp[key].forEach(function (r, j) {
                var no = r[1], g = no ? 'n' + no : null, vals = col(function (x) { return x.sofp[key][j][2]; });
                var subs = [];
                if (g) last.note_rows[no].forEach(function (x, k) {
                    var sv = col(function (rp) { return (rp.note_rows[no][k] || [])[1]; });
                    if (sv.some(function (v) { return Math.abs(v || 0) >= 0.5; })) subs.push([x[0], sv]);
                });
                if (g && subs.length) {
                    line(caret(g) + esc(r[0]), no, vals, 'item clickable', ' data-g="' + g + '"');
                    if (isOpen(g)) subs.forEach(function (x) { line(esc(x[0]), '', x[1], 'subitem'); });
                } else line(esc(r[0]), no || '', vals, 'item');
            });
            line('', '', col(function (x) { return x.sofp[key + '_total']; }), 'sub');
        }
        var heads = rs.map(function (x) { return '<th>' + esc(x.month.label) + '</th>'; }).join('');
        h.push('<table class="cbs-table cbs-sofp"><thead><tr><th class="lbl"></th><th class="note">Note</th>' + heads + '</tr>' +
            '<tr><th class="lbl"></th><th></th>' + rs.map(function () { return '<th class="cur">USD</th>'; }).join('') + '</tr></thead><tbody>');
        var blank = col(function () { return null; });
        line('ASSETS', '', blank, 'head');
        block('Non-current assets', 'non_current');
        block('Current assets', 'current');
        line('Total assets', '', col(function (x) { return x.sofp.total_assets; }), 'grand');
        line('', '', blank, 'gap');
        line('EQUITY AND LIABILITIES', '', blank, 'head');
        block('Owner\'s equity', 'equity');
        block('Current liabilities', 'liabilities');
        line('Total equity and liabilities', '', col(function (x) { return x.sofp.total_le; }), 'grand');
        line('Balance check (Total assets − Total equity and liabilities)', '', col(function (x) { return x.sofp.check; }), 'check');
        h.push('</tbody></table>');
        $body.html('<div class="cbs-card' + (n > 1 ? '' : ' cbs-narrow') + '"><div class="cbs-title">MTM + MOTLEY TERPZ + TSBC (CONSOLIDATED)</div>' +
            '<div class="cbs-subtitle">CONSOLIDATED STATEMENT OF FINANCIAL POSITION ' + periodLine(rs) + ' · ' + icLine() + '</div>' +
            '<div class="cbs-scroll">' + h.join('') + '</div>' +
            '<div class="cbs-foot">Click a line to show or hide its sub-categories. The annexed notes 1 to 8 form an integral part of this statement.</div></div>');
    }

    function renderNotes(rs) {
        var h = [], n = rs.length, last = rs[n - 1];
        var heads = rs.map(function (x) { return '<th>' + esc(x.month.label) + '</th>'; }).join('');
        last.notes.forEach(function (x, j) {
            var g = 'n' + x.no;
            h.push('<table class="cbs-table cbs-note' + (n > 1 ? ' wide' : '') + '"><thead><tr class="clickable" data-g="' + g + '"><th class="lbl">' + caret(g) + x.no + '. ' + esc(x.title.toUpperCase()) +
                ' <span class="cbs-count">' + x.rows.length + '</span></th>' + heads + '</tr></thead><tbody>');
            if (isOpen(g)) {
                if (x.subtitle) h.push('<tr class="group"><td class="lbl">' + esc(x.subtitle) + '</td>' + rs.map(function () { return '<td></td>'; }).join('') + '</tr>');
                if (!x.rows.length) h.push('<tr class="item"><td class="lbl muted">No balances</td>' + rs.map(function () { return '<td>–</td>'; }).join('') + '</tr>');
                x.rows.forEach(function (r, k) {
                    h.push('<tr class="item"><td class="lbl">' + esc(r[0]) + '</td>' +
                        rs.map(function (rp) { return '<td>' + num((rp.notes[j].rows[k] || [])[1]) + '</td>'; }).join('') + '</tr>');
                });
            }
            h.push('<tr class="sub"><td class="lbl"></td>' + rs.map(function (rp) { return '<td>' + num(rp.notes[j].total) + '</td>'; }).join('') + '</tr></tbody></table>');
        });
        $body.html('<div class="cbs-card' + (n > 1 ? '' : ' cbs-narrow') + '"><div class="cbs-title">MTM + MOTLEY TERPZ + TSBC (CONSOLIDATED)</div>' +
            '<div class="cbs-subtitle">NOTES TO THE CONSOLIDATED STATEMENT OF FINANCIAL POSITION ' + periodLine(rs) + ' · ' + icLine() + '</div>' +
            '<div class="cbs-foot" style="margin:0 0 14px">Amounts in USD. Negative values are shown in brackets. Click a note heading to show or hide its lines.</div>' +
            '<div class="cbs-scroll">' + h.join('') + '</div></div>');
    }

    // ------------------------------------------------------------ real time: reload when anything that posts to the GL changes
    var DTS = ['Journal Entry', 'Payment Entry', 'Sales Invoice', 'Purchase Invoice', 'Stock Entry', 'Delivery Note', 'Purchase Receipt',
        'Stock Reconciliation', 'Account'];
    var timer = null;
    DTS.forEach(function (dt) { if (frappe.realtime && frappe.realtime.doctype_subscribe) frappe.realtime.doctype_subscribe(dt); });
    frappe.realtime.on('list_update', function (msg) {
        if (!msg || DTS.indexOf(msg.doctype) < 0 || !f.auto.get_value()) return;
        clearTimeout(timer);
        timer = setTimeout(function () { if ($(wrapper).is(':visible')) load(); }, 8000);
    });
    setInterval(function () { if (f.auto.get_value() && $(wrapper).is(':visible') && !document.hidden) load(); }, 5 * 60 * 1000);

    load();
};
