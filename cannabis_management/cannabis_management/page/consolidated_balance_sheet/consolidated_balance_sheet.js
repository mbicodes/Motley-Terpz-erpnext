frappe.pages['consolidated-balance-sheet'].on_page_load = function (wrapper) {
    var page = frappe.ui.make_app_page({ parent: wrapper, title: 'Consolidated Balance Sheet', single_column: true });
    wrapper.page = page;
    var API = 'cannabis_management.api.consolidated_balance_sheet.';
    var state = { tab: 'bs', data: null, seq: 0 };

    page.main.html(
        '<div class="cbs-root">' +
        '<div class="cbs-sub">MTM + Motley Terpz + TSBC, from the GL of all three companies. Inter-company balances are eliminated.</div>' +
        '<div class="cbs-filters"></div>' +
        '<div class="cbs-tabs">' +
        '<button data-tab="bs" class="active">Consolidated Balance Sheet</button>' +
        '<button data-tab="sofp">Statement of Financial Position</button>' +
        '<button data-tab="notes">Notes to the Accounts</button></div>' +
        '<div class="cbs-body"></div></div>');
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
        f[df.fieldname] = frappe.ui.form.make_control({ parent: $f, df: df, render_input: true });
        if (df.default != null) f[df.fieldname].set_value(df.default);
    }
    addFilter({ fieldname: 'from_month', label: 'From Month', fieldtype: 'Date', default: moment(lastMonth).startOf('year').format('YYYY-MM-DD'), change: load });
    addFilter({ fieldname: 'to_month', label: 'To Month', fieldtype: 'Date', default: lastMonth.format('YYYY-MM-DD'), change: load });
    addFilter({ fieldname: 'report_month', label: 'Statement Month', fieldtype: 'Select', options: [''], change: render });
    addFilter({ fieldname: 'eliminate', label: 'Eliminate Inter-Company', fieldtype: 'Check', default: 1, change: load });

    page.set_primary_action(__('Export to Excel'), function () {
        var a = args();
        a.report_month = f.report_month.get_value();
        window.open('/api/method/' + API + 'export_xlsx?' + $.param(a));
    }, 'download');
    page.add_inner_button(__('Print'), function () { window.print(); });
    page.add_inner_button(__('Refresh'), load);

    $root.on('click', '.cbs-tabs button', function () {
        state.tab = $(this).data('tab');
        $root.find('.cbs-tabs button').removeClass('active');
        $(this).addClass('active');
        render();
    });

    function args() {
        return { from_month: f.from_month.get_value(), to_month: f.to_month.get_value(), eliminate: f.eliminate.get_value() ? 1 : 0 };
    }

    function load() {
        var a = args();
        if (!a.from_month || !a.to_month) return;
        var seq = ++state.seq;
        $body.html('<div class="cbs-empty">Loading…</div>');
        frappe.call({ method: API + 'get_data', args: a }).then(function (r) {
            if (seq !== state.seq) return;
            state.data = r.message;
            var months = state.data.months, keep = f.report_month.get_value();
            var opts = months.map(function (m) { return m.label; }).reverse();
            f.report_month.df.options = opts;
            f.report_month.refresh();
            f.report_month.set_value(opts.indexOf(keep) >= 0 ? keep : opts[0]);
            render();
        }, function () { $body.html('<div class="cbs-empty">Could not load the balance sheet.</div>'); });
    }

    function monthIdx() {
        var d = state.data, lbl = f.report_month.get_value();
        for (var i = 0; i < d.months.length; i++) if (d.months[i].label === lbl) return i;
        return d.months.length - 1;
    }

    function render() {
        if (!state.data) return;
        if (state.tab === 'bs') return renderSheet();
        var i = monthIdx();
        // statement + notes come from the server's month pick when it matches, else rebuilt here from the sheet
        var rep = pick(i);
        if (state.tab === 'sofp') renderSofp(rep); else renderNotes(rep);
    }

    // ------------------------------------------------------------ tab 1: monthly sheet
    function renderSheet() {
        var d = state.data, t = d.totals, n = d.months.length;
        var head = '<tr><th class="lbl">Assets</th>' + d.months.map(function (m) { return '<th>' + esc(m.label) + '</th>'; }).join('') + '</tr>';
        var h = [];
        function row(label, vals, cls) {
            h.push('<tr class="' + (cls || '') + '"><td class="lbl">' + esc(label) + '</td>' +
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
                h.push('<tr class="head"><td class="lbl">Liabilities and Owner\'s Equity</td>' + d.months.map(function (m) { return '<td>' + esc(m.label) + '</td>'; }).join('') + '</tr>');
            }
            if (s.group === 'equity') { row('Total current liabilities', t.current_liabilities, 'total'); blank(); }
            row(s.title, s.total, 'group');
            s.rows.forEach(function (r) { row(r.label, r.values, 'item'); });
        });
        row('Total owner\'s equity', t.equity, 'total');
        row('Total Liabilities and Owner\'s Equity', t.total_le, 'grand');
        row('Balance check (Assets − Liabilities & Equity)', t.check, 'check');
        blank();
        h.push('<tr class="head"><td class="lbl">Financial Ratios</td>' + d.months.map(function (m) { return '<td>' + esc(m.label) + '</td>'; }).join('') + '</tr>');
        d.ratios.forEach(function (r) {
            var money = /Working Capital/.test(r[0]);
            h.push('<tr class="item"><td class="lbl">' + esc(r[0]) + '</td>' +
                r[1].map(function (v) { return '<td>' + (money ? num(v) : ratio(v)) + '</td>'; }).join('') + '</tr>');
        });
        h.push('</tbody></table>');
        var note = '';
        if (d.eliminate && d.residual.length) {
            note = '<details class="cbs-residual"><summary>Temporary Opening includes ' + d.residual.length +
                ' balances (inter-company not eliminated to zero, stock received not billed, third party stock, taxes), ' +
                esc(d.months[n - 1].label) + '</summary><table>' +
                d.residual.map(function (r) {
                    return '<tr><td>' + esc(r.account) + '</td><td>' + esc(r.company) + '</td><td class="num">' + num(r.value) + '</td></tr>';
                }).join('') + '<tr class="total"><td>Net in Temporary Opening</td><td></td><td class="num">' +
                num(d.residual.reduce(function (a, r) { return a + r.value; }, 0)) + '</td></tr></table></details>';
        }
        $body.html('<div class="cbs-card"><div class="cbs-title">MTM + MOTLEY TERPZ + TSBC CONSOLIDATED BALANCE SHEET</div>' +
            '<div class="cbs-scroll">' + h.join('') + '</div>' + note + '</div>');
    }

    // ------------------------------------------------------------ statement + notes for one month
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
        var nt = {};
        notes.forEach(function (x) { x.total = x.rows.reduce(function (a, r) { return a + (r[1] || 0); }, 0); nt[x.no] = x.total; });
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
        return { month: d.months[i], sofp: s, notes: notes };
    }

    function asAt(m) { return moment(m.end).format('MMMM D, YYYY').toUpperCase(); }

    function renderSofp(rep) {
        var s = rep.sofp, m = rep.month, h = [];
        function line(label, note, v, cls) {
            h.push('<tr class="' + (cls || '') + '"><td class="lbl">' + esc(label) + '</td><td class="note">' + (note || '') + '</td><td>' + (v == null ? '' : num(v)) + '</td></tr>');
        }
        function block(title, items, total) {
            line(title, '', null, 'group');
            items.forEach(function (r) { line(r[0], r[1], r[2], 'item'); });
            line('', '', total, 'sub');
        }
        h.push('<table class="cbs-table cbs-sofp"><thead><tr><th class="lbl"></th><th class="note">Note</th><th>' + esc(m.label) + '</th></tr>' +
            '<tr><th class="lbl"></th><th></th><th class="cur">USD</th></tr></thead><tbody>');
        line('ASSETS', '', null, 'head');
        block('Non-current assets', s.non_current, s.non_current_total);
        block('Current assets', s.current, s.current_total);
        line('Total assets', '', s.total_assets, 'grand');
        line('', '', null, 'gap');
        line('EQUITY AND LIABILITIES', '', null, 'head');
        block('Owner\'s equity', s.equity, s.equity_total);
        block('Current liabilities', s.liabilities, s.liabilities_total);
        line('Total equity and liabilities', '', s.total_le, 'grand');
        line('Balance check (Total assets − Total equity and liabilities)', '', s.check, 'check');
        h.push('</tbody></table>');
        $body.html('<div class="cbs-card cbs-narrow"><div class="cbs-title">MTM + MOTLEY TERPZ + TSBC (CONSOLIDATED)</div>' +
            '<div class="cbs-subtitle">CONSOLIDATED STATEMENT OF FINANCIAL POSITION AS AT ' + asAt(m) + '</div>' + h.join('') +
            '<div class="cbs-foot">The annexed notes 1 to 8 form an integral part of this statement.</div></div>');
    }

    function renderNotes(rep) {
        var m = rep.month, h = [];
        rep.notes.forEach(function (x) {
            h.push('<table class="cbs-table cbs-note"><thead><tr><th class="lbl">' + x.no + '. ' + esc(x.title.toUpperCase()) +
                '</th><th>' + esc(m.label) + '</th></tr></thead><tbody>');
            if (x.subtitle) h.push('<tr class="group"><td class="lbl">' + esc(x.subtitle) + '</td><td></td></tr>');
            if (!x.rows.length) h.push('<tr class="item"><td class="lbl muted">No balances</td><td>–</td></tr>');
            x.rows.forEach(function (r) { h.push('<tr class="item"><td class="lbl">' + esc(r[0]) + '</td><td>' + num(r[1]) + '</td></tr>'); });
            h.push('<tr class="sub"><td class="lbl"></td><td>' + num(x.total) + '</td></tr></tbody></table>');
        });
        $body.html('<div class="cbs-card cbs-narrow"><div class="cbs-title">MTM + MOTLEY TERPZ + TSBC (CONSOLIDATED)</div>' +
            '<div class="cbs-subtitle">NOTES TO THE CONSOLIDATED STATEMENT OF FINANCIAL POSITION AS AT ' + asAt(m) + '</div>' +
            '<div class="cbs-foot" style="margin:0 0 14px">Amounts in USD. Negative values are shown in brackets.</div>' + h.join('') + '</div>');
    }

    load();
};
