frappe.pages['commission-dashboard'].on_page_load = function (wrapper) {
    var page = frappe.ui.make_app_page({ parent: wrapper, title: 'Commission Dashboard', single_column: true });
    wrapper.page = page;
    $(wrapper).find('.page-head').hide();
    var M = 'cannabis_management.cannabis_management.page.commission_dashboard.commission_dashboard.';
    var COLORS = ['#f97316', '#2563eb', '#16a34a', '#7c3aed', '#db2777', '#0891b2', '#ca8a04', '#dc2626'];
    var ALL = 'All Companies';
    var state = { data: null, seq: 0, tab: 'reps', open: {}, sel: {}, ledger: null };

    page.main.html(
        '<div class="cd-root">' +
        '<div class="cd-head"><div><div class="cd-kicker">MOTLEY TERPZ</div><h1>💸 Commission Dashboard</h1></div>' +
        '<div class="cd-actions"></div></div>' +
        '<div class="cd-filters"></div><div class="cd-body"></div></div>');
    var $root = page.main.find('.cd-root'), $body = $root.find('.cd-body'), $actions = $root.find('.cd-actions');

    function esc(s) { return frappe.utils.escape_html(s == null ? '' : String(s)); }
    function money(n) {
        n = Number(n) || 0;
        return (n < -0.004 ? '-' : '') + '$' + Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    }
    function money0(n) { n = Number(n) || 0; return (n < -0.5 ? '-' : '') + '$' + Math.round(Math.abs(n)).toLocaleString('en-US'); }
    function pct(n) { return (Math.round((Number(n) || 0) * 100) / 100) + '%'; }
    function day(s) { return s ? moment(s).format('D MMM YY') : ''; }
    function initials(n) { var p = String(n).trim().split(/\s+/); return (p[0][0] + (p[1] ? p[1][0] : (p[0][1] || ''))).toUpperCase(); }
    function link(dt, name) { return name ? '<a href="/app/' + frappe.router.slug(dt) + '/' + encodeURIComponent(name) + '" target="_blank">' + esc(name) + '</a>' : ''; }
    function chip(s, extra) { return '<span class="cd-chip ' + String(s).replace(/ /g, '-') + '">' + esc(s) + '</span>' + (extra || ''); }

    // ------------------------------------------------------------ filters
    var filters = {};
    function addFilter(df) {
        var $f = $('<div class="cd-filter"></div>').appendTo($root.find('.cd-filters'));
        filters[df.fieldname] = frappe.ui.form.make_control({ parent: $f, df: Object.assign({ change: load }, df), render_input: true });
        if (df.default) filters[df.fieldname].set_value(df.default);
    }
    addFilter({ fieldname: 'company', label: 'Company', fieldtype: 'Select', options: [ALL], default: ALL });
    addFilter({ fieldname: 'from_date', label: 'From', fieldtype: 'Date', default: frappe.datetime.month_start() });
    addFilter({ fieldname: 'to_date', label: 'To', fieldtype: 'Date', default: frappe.datetime.month_end() });
    addFilter({ fieldname: 'sales_person', label: 'Sales Person', fieldtype: 'Select', options: [''] });
    addFilter({ fieldname: 'status', label: 'Status', fieldtype: 'Select', options: ['', 'Earned', 'Accrued', 'Partly Paid', 'Paid', 'Cancelled'] });
    addFilter({ fieldname: 'payment_status', label: 'Customer Payment', fieldtype: 'Select', options: ['', 'Paid', 'Partly Paid', 'Unpaid', 'Overdue', 'Return'] });
    frappe.db.get_list('Company', { fields: ['name'], limit: 0, order_by: 'name asc' }).then(function (rows) {
        var cur = filters.company.get_value() || ALL;
        filters.company.df.options = [ALL].concat(rows.map(function (r) { return r.name; }));
        filters.company.refresh();
        filters.company.set_value(cur);
    });
    $actions.append('<button class="btn btn-default btn-sm cd-refresh">⟳ Refresh</button>' +
        '<button class="btn btn-default btn-sm cd-export">Export Excel</button>');

    function args() {
        var c = filters.company.get_value();
        return {
            company: c && c !== ALL ? c : null,
            from_date: filters.from_date.get_value(), to_date: filters.to_date.get_value(),
            sales_person: filters.sales_person.get_value() || null,
            status: filters.status.get_value() || null,
            payment_status: filters.payment_status.get_value() || null
        };
    }

    // Every filter change and Refresh reload, even when nothing changed.
    var loadTimer = null;
    function load() {
        clearTimeout(loadTimer);
        loadTimer = setTimeout(doLoad, 60);
    }
    function doLoad() {
        var a = args();
        if (!a.from_date || !a.to_date) return;
        var seq = ++state.seq;
        $body.html('<div class="cd-loading">Loading…</div>');
        frappe.call({ method: M + 'get_dashboard', args: { filters: a } }).then(function (r) {
            if (seq !== state.seq) return;
            state.data = r.message;
            state.sel = {};
            setupOnce(r.message);
            if (state.tab === 'ledger') return loadLedger(seq);
            render();
        }, function () {
            if (seq === state.seq) $body.html('<div class="cd-loading">Could not load. Press Refresh to try again.</div>');
        });
    }
    function loadLedger(seq) {
        return frappe.call({ method: M + 'get_ledger', args: { filters: args() } }).then(function (r) {
            if (seq !== state.seq) return;
            state.ledger = r.message;
            render();
        });
    }

    var setupDone = false;
    function setupOnce(d) {
        var cur = filters.sales_person.get_value();
        filters.sales_person.df.options = [''].concat(d.sales_persons);
        filters.sales_person.refresh();
        filters.sales_person.$input && filters.sales_person.$input.val(cur || '');
        if (setupDone) return;
        setupDone = true;
        if (d.can_write) {
            $actions.append('<button class="btn btn-default btn-sm cd-backfill">Refresh commission rows</button>' +
                '<a class="btn btn-default btn-sm" href="/app/commission-settings">Settings</a>');
        }
    }

    // ------------------------------------------------------------ render
    function render() {
        var d = state.data, k = d.kpi;
        var h = '<div class="cd-kpis">' +
            kpi('Earned', money(k.earned), 'commission on invoices in the period') +
            kpi('Not yet accrued', money(k.not_accrued), 'status Earned, no payable yet') +
            kpi('Payable (accrued, unpaid)', money(k.payable), 'outstanding') +
            kpi('Paid', money(k.paid), 'recorded payments') +
            kpi('No rate', k.no_rate, k.no_rate ? 'rows at $0, click to list' : 'every rep has a rate', k.no_rate ? 'cd-norate click' : '', k.no_rate ? '#dc2626' : '#16a34a') +
            '</div>';
        h += '<div class="cd-panel"><div class="cd-tabs">' +
            '<button class="cd-tab' + (state.tab === 'reps' ? ' is-on' : '') + '" data-tab="reps">Reps &amp; invoices</button>' +
            '<button class="cd-tab' + (state.tab === 'ledger' ? ' is-on' : '') + '" data-tab="ledger">Payables ledger</button></div>' +
            (state.tab === 'ledger' ? ledgerView() : repView(d)) + '</div>';
        if (d.own_only) h += '<div class="cd-note">You see only your own commission.</div>';
        $body.html(h);
    }
    function kpi(label, val, sub, cls, color) {
        return '<div class="cd-kpi ' + (cls || '') + '"' + (color ? ' style="border-top-color:' + color + '"' : '') + '><div class="cd-kpi-label">' + esc(label) + '</div>' +
            '<div class="cd-kpi-val">' + val + '</div><div class="cd-kpi-sub">' + esc(sub) + '</div></div>';
    }

    function rowsOf(sp) { return state.data.rows.filter(function (r) { return r.sales_person === sp; }); }

    function repView(d) {
        var w = d.can_write;
        var h = '<table class="cd-table"><thead><tr><th>Sales person</th><th>Employee</th><th class="r">Rate</th><th class="r">Invoices</th>' +
            '<th class="r">Net sales credited</th><th class="r">Earned</th><th class="r">Accrued</th><th class="r">Paid</th><th class="r">Outstanding</th>' +
            '<th class="r">Not yet accrued</th><th></th></tr></thead><tbody>';
        if (!d.reps.length) h += '<tr><td colspan="11" class="cd-empty">No commission rows for these filters.</td></tr>';
        var t = { inv: 0, net: 0, earned: 0, accrued: 0, paid: 0, out: 0, na: 0 };
        d.reps.forEach(function (r, i) {
            var open = !!state.open[r.sales_person];
            t.inv += r.invoices; t.net += r.net_sales; t.earned += r.earned; t.accrued += r.accrued; t.paid += r.paid; t.out += r.outstanding; t.na += r.not_accrued;
            h += '<tr class="cd-rep' + (open ? ' is-open' : '') + '" data-rep="' + esc(r.sales_person) + '">' +
                '<td><div class="cd-who"><span class="cd-caret">▸</span><span class="cd-av" style="background:' + COLORS[i % COLORS.length] + '">' + esc(initials(r.sales_person)) + '</span>' + esc(r.sales_person) + '</div></td>' +
                '<td>' + (r.employee ? esc(r.employee_name || r.employee) + ' <span class="cd-muted">' + esc(r.employee) + '</span>' : '<span class="cd-bad">not linked</span>') + '</td>' +
                '<td class="r">' + (r.rate ? pct(r.rate) : '<span class="cd-chip norate">No rate</span>') + '</td>' +
                '<td class="r">' + r.invoices + '</td><td class="r">' + money0(r.net_sales) + '</td>' +
                '<td class="r"><b>' + money(r.earned) + '</b></td><td class="r">' + money(r.accrued) + '</td><td class="r">' + money(r.paid) + '</td>' +
                '<td class="r">' + money(r.outstanding) + '</td><td class="r">' + money(r.not_accrued) + '</td>' +
                '<td class="cd-btns"><button class="btn btn-xs btn-default cd-view">View</button>' +
                (w ? '<button class="btn btn-xs btn-default cd-pay-rep"' + (Math.abs(r.not_accrued) < 0.005 ? ' disabled' : '') + '>Create Payable</button>' +
                    '<button class="btn btn-xs btn-default cd-paid-rep"' + (Math.abs(r.outstanding) < 0.005 ? ' disabled' : '') + '>Record Payment</button>' : '') +
                '<button class="btn btn-xs btn-default cd-stmt">Statement</button></td></tr>';
            if (open) h += drill(r.sales_person, w);
        });
        h += '</tbody>';
        if (d.reps.length) h += '<tfoot><tr><td colspan="3">Total</td><td class="r">' + t.inv + '</td><td class="r">' + money0(t.net) + '</td><td class="r">' + money(t.earned) +
            '</td><td class="r">' + money(t.accrued) + '</td><td class="r">' + money(t.paid) + '</td><td class="r">' + money(t.out) + '</td><td class="r">' + money(t.na) + '</td><td></td></tr></tfoot>';
        return h + '</table>';
    }

    function drill(sp, w) {
        var rows = rowsOf(sp);
        var h = '<tr class="cd-drill" data-rep="' + esc(sp) + '"><td colspan="11"><table class="cd-mini"><thead><tr>' +
            (w ? '<th><input type="checkbox" class="cd-all"></th>' : '') +
            '<th>Invoice</th><th>Date</th><th>Customer</th><th class="r">Net</th><th class="r">Share</th><th class="r">Rate</th><th class="r">Commission</th>' +
            '<th>Customer payment</th><th>Status</th><th>Payable JE</th><th class="r">Paid</th><th class="r">Outstanding</th></tr></thead><tbody>';
        rows.forEach(function (r) {
            var cls = (r.commission_amount < 0 || r.is_return ? 'neg' : '') + (r.status === 'Cancelled' ? ' cancelled' : '');
            h += '<tr class="' + cls + '" data-name="' + esc(r.name) + '">' +
                (w ? '<td class="cd-keep"><input type="checkbox" class="cd-sel" data-name="' + esc(r.name) + '"' + (state.sel[r.name] ? ' checked' : '') + '></td>' : '') +
                '<td class="cd-keep">' + link('Sales Invoice', r.sales_invoice) + (r.is_return ? ' <span class="cd-chip pay-Overdue">Credit note</span>' : '') + '</td>' +
                '<td>' + esc(day(r.posting_date)) + '</td><td>' + esc(r.customer_name || r.customer) + '</td>' +
                '<td class="r">' + money(r.net_amount) + '</td><td class="r">' + pct(r.share_percent) + '</td>' +
                '<td class="r">' + (r.no_rate ? '<span class="cd-chip norate">No rate</span>' : pct(r.commission_rate)) + '</td>' +
                '<td class="r"><b>' + money(r.commission_amount) + '</b></td>' +
                '<td class="cd-keep">' + chip(r.pay_status).replace('cd-chip ', 'cd-chip pay-') + '</td>' +
                '<td class="cd-keep">' + chip(r.status) + (r.reversal_journal_entry ? ' ' + link('Journal Entry', r.reversal_journal_entry) : '') + '</td>' +
                '<td class="cd-keep">' + link('Journal Entry', r.accrual_journal_entry) + '</td>' +
                '<td class="r">' + money(r.paid_amount) + paidTitle(r) + '</td><td class="r">' + money(r.outstanding_amount) + '</td></tr>';
        });
        h += '</tbody></table>';
        if (w) h += '<div class="cd-drill-foot">Selected: <b class="cd-sel-total">' + money(selTotal(sp)) + '</b> <span class="cd-muted cd-sel-count"></span>' +
            '<button class="btn btn-xs btn-primary cd-pay-sel">Create Payable for selected</button>' +
            '<button class="btn btn-xs btn-default cd-paid-sel">Record Payment for selected</button></div>';
        return h + '</td></tr>';
    }
    function paidTitle(r) {
        if (!r.payments || !r.payments.length) return '';
        return ' <span class="cd-muted" title="' + esc(r.payments.map(function (p) { return p.journal_entry + ' ' + p.posting_date + ' ' + money(p.amount); }).join('\n')) + '">ⓘ</span>';
    }
    function selRows(sp) { return rowsOf(sp).filter(function (r) { return state.sel[r.name]; }); }
    function selTotal(sp) { return selRows(sp).reduce(function (a, r) { return a + r.commission_amount; }, 0); }

    function ledgerView() {
        var L = state.ledger || [];
        var h = '<table class="cd-table"><thead><tr><th>Date</th><th>Type</th><th>Sales person</th><th>Company</th><th class="r">Amount</th><th>Invoices</th><th>Reference</th><th>Journal Entry</th></tr></thead><tbody>';
        if (!L.length) h += '<tr><td colspan="8" class="cd-empty">No commission Journal Entries in this period.</td></tr>';
        L.forEach(function (j) {
            var c = j.kind === 'Payment' ? 'Paid' : j.kind === 'Reversal' ? 'Cancelled' : 'Accrued';
            h += '<tr><td>' + esc(day(j.posting_date)) + '</td><td><span class="cd-chip ' + c + '">' + esc(j.kind) + '</span></td><td>' + esc(j.sales_person) + '</td>' +
                '<td>' + esc(j.company) + '</td><td class="r"><b>' + money(j.amount) + '</b></td>' +
                '<td>' + j.invoices.map(function (i) { return link('Sales Invoice', i); }).join(', ') + '</td>' +
                '<td>' + esc(j.reference) + '</td><td>' + link('Journal Entry', j.journal_entry) + '</td></tr>';
        });
        return h + '</tbody></table><div class="cd-note">Every commission Journal Entry (accruals, payments, reversals) posted in the period. Use the Sales Person filter to see one rep.</div>';
    }

    // ------------------------------------------------------------ events
    $root.on('click', '.cd-refresh', doLoad);
    $root.on('click', '.cd-export', function () {
        window.open('/api/method/' + M + 'export_dashboard?filters=' + encodeURIComponent(JSON.stringify(args())));
    });
    $root.on('click', '.cd-tab', function () {
        state.tab = this.dataset.tab;
        if (state.tab === 'ledger') { $body.find('.cd-panel').append('<div class="cd-loading">Loading…</div>'); loadLedger(state.seq); } else render();
    });
    $root.on('click', '.cd-rep', function (e) {
        if ($(e.target).closest('.cd-btns').length && !$(e.target).hasClass('cd-view')) return;
        var sp = this.dataset.rep;
        state.open[sp] = !state.open[sp];
        render();
    });
    $root.on('change', '.cd-sel', function () {
        state.sel[this.dataset.name] = this.checked;
        updateSel($(this).closest('.cd-drill').data('rep'));
    });
    $root.on('change', '.cd-all', function () {
        var on = this.checked, $d = $(this).closest('.cd-drill');
        $d.find('.cd-sel').each(function () { this.checked = on; state.sel[this.dataset.name] = on; });
        updateSel($d.data('rep'));
    });
    function updateSel(sp) {
        var $d = $body.find('.cd-drill').filter(function () { return this.dataset.rep === sp; });
        var n = selRows(sp).length;
        $d.find('.cd-sel-total').text(money(selTotal(sp)));
        $d.find('.cd-sel-count').text(n ? '(' + n + ' rows)' : '');
    }
    function repOf(el) { return $(el).closest('[data-rep]').attr('data-rep'); }
    $root.on('click', '.cd-pay-rep', function () { createPayable(rowsOf(repOf(this)).filter(function (r) { return r.status === 'Earned'; })); });
    $root.on('click', '.cd-pay-sel', function () { createPayable(selRows(repOf(this))); });
    $root.on('click', '.cd-paid-rep', function () { recordPayment(rowsOf(repOf(this)).filter(payable)); });
    $root.on('click', '.cd-paid-sel', function () { recordPayment(selRows(repOf(this))); });
    $root.on('click', '.cd-stmt', function () { statement(repOf(this)); });
    $root.on('click', '.cd-norate', noRateList);
    $root.on('click', '.cd-backfill', backfill);

    function payable(r) { return r.accrual_journal_entry && Math.abs(r.outstanding_amount) >= 0.005; }

    // ------------------------------------------------------------ Create Payable
    function createPayable(rows) {
        var already = rows.filter(function (r) { return r.status !== 'Earned'; });
        if (already.length) return frappe.msgprint('Already accrued: ' + already.map(function (r) { return r.name; }).join(', '));
        if (!rows.length) return frappe.msgprint('Select Earned rows first.');
        var zero = rows.filter(function (r) { return !r.commission_amount; });
        rows = rows.filter(function (r) { return r.commission_amount; });
        if (!rows.length) return frappe.msgprint('Every selected row is $0 (No rate). Set the rep\'s rate, then use “Refresh commission rows”.');
        var groups = {}, total = 0;
        rows.forEach(function (r) { var k = r.sales_person + ' · ' + r.company; (groups[k] = groups[k] || []).push(r); total += r.commission_amount; });
        var html = Object.keys(groups).map(function (k) {
            var g = groups[k], s = g.reduce(function (a, r) { return a + r.commission_amount; }, 0);
            return '<div class="cd-group"><b>' + esc(k) + '</b> — ' + g.length + ' invoice(s), ' + money(s) + (s <= 0 ? ' <span class="cd-bad">Net commission is negative. Adjust before accrual.</span>' : '') +
                '<div class="cd-muted">' + g.map(function (r) { return esc(r.sales_invoice) + ' ' + money(r.commission_amount); }).join(' · ') + '</div></div>';
        }).join('') + '<div class="cd-group">Total <b>' + money(total) + '</b>. One Journal Entry per rep per company: Dr Commission expense, Cr Commission Payable (party = the rep\'s Employee).</div>' +
            (zero.length ? '<div class="cd-muted">' + zero.length + ' row(s) at $0 (No rate) are left out.</div>' : '');
        var dlg = new frappe.ui.Dialog({
            title: 'Create Payable', size: 'large',
            fields: [
                { fieldtype: 'HTML', fieldname: 'summary', options: html },
                { fieldtype: 'Date', fieldname: 'posting_date', label: 'Posting Date', reqd: 1, default: frappe.datetime.get_today() },
                { fieldtype: 'Small Text', fieldname: 'note', label: 'Note (optional)' }
            ],
            primary_action_label: 'Create Payable',
            primary_action: function (v) {
                dlg.disable_primary_action();
                frappe.call({ method: M + 'create_payable', args: { entries: rows.map(function (r) { return r.name; }), posting_date: v.posting_date, note: v.note }, freeze: true })
                    .then(function (r) {
                        dlg.hide();
                        var m = r.message;
                        frappe.msgprint({ title: 'Payable created', indicator: 'green', message: m.journal_entries.map(function (j) {
                            return link('Journal Entry', j.journal_entry) + ' — ' + esc(j.sales_person) + ', ' + esc(j.company) + ', ' + money(j.total) + ' (' + j.rows + ' rows)';
                        }).join('<br>') });
                        doLoad();
                    }, function () { dlg.enable_primary_action(); });
            }
        });
        dlg.show();
    }

    // ------------------------------------------------------------ Record Payment
    function recordPayment(rows) {
        var notAcc = rows.filter(function (r) { return !r.accrual_journal_entry; });
        if (notAcc.length) return frappe.msgprint('Create the payable first for: ' + notAcc.map(function (r) { return r.sales_invoice; }).join(', '));
        rows = rows.filter(payable);
        if (!rows.length) return frappe.msgprint('Nothing outstanding on these rows.');
        var reps = {}; rows.forEach(function (r) { reps[r.sales_person] = 1; });
        if (Object.keys(reps).length > 1) return frappe.msgprint('Pick the rows of one rep.');
        var companies = [];
        rows.forEach(function (r) { if (companies.indexOf(r.company) < 0) companies.push(r.company); });
        function rowsFor(c) { return rows.filter(function (r) { return r.company === c; }); }
        function outFor(c) { return Math.round(rowsFor(c).reduce(function (a, r) { return a + r.outstanding_amount; }, 0) * 100) / 100; }
        function defAcc(c) { var s = (state.data.settings || []).filter(function (x) { return x.company === c; })[0]; return s ? s.default_payment_account : null; }
        var c0 = companies[0];
        var dlg = new frappe.ui.Dialog({
            title: 'Record Payment — ' + rows[0].sales_person,
            fields: [
                { fieldtype: 'Data', fieldname: 'rep', label: 'Sales Person', read_only: 1, default: rows[0].sales_person },
                { fieldtype: 'Select', fieldname: 'company', label: 'Company', options: companies, default: c0, reqd: 1,
                    change: function () { var c = dlg.get_value('company'); dlg.set_value('amount', outFor(c)); dlg.set_value('account', defAcc(c)); showInfo(); } },
                { fieldtype: 'Link', fieldname: 'account', label: 'Payment Account', options: 'Account', reqd: 1, default: defAcc(c0),
                    get_query: function () { return { filters: { company: dlg.get_value('company'), is_group: 0, account_type: ['in', ['Bank', 'Cash']] } }; } },
                { fieldtype: 'Link', fieldname: 'mode', label: 'Mode of Payment', options: 'Mode of Payment', default: 'Check' },
                { fieldtype: 'Column Break' },
                { fieldtype: 'Data', fieldname: 'ref_no', label: 'Reference No (check number)' },
                { fieldtype: 'Date', fieldname: 'ref_date', label: 'Reference Date' },
                { fieldtype: 'Date', fieldname: 'posting_date', label: 'Posting Date', reqd: 1, default: frappe.datetime.get_today() },
                { fieldtype: 'Currency', fieldname: 'amount', label: 'Amount', reqd: 1, default: outFor(c0) },
                { fieldtype: 'Section Break' },
                { fieldtype: 'HTML', fieldname: 'info' }
            ],
            primary_action_label: 'Record Payment',
            primary_action: function (v) {
                var out = outFor(v.company);
                if (v.amount > out + 0.005) return frappe.msgprint('Payment cannot exceed the outstanding ' + money(out) + '.');
                dlg.disable_primary_action();
                frappe.call({ method: M + 'record_payment', freeze: true, args: {
                    entries: rowsFor(v.company).map(function (r) { return r.name; }), amount: v.amount, account: v.account, mode: v.mode,
                    ref_no: v.ref_no, ref_date: v.ref_date, posting_date: v.posting_date } })
                    .then(function (r) {
                        dlg.hide();
                        frappe.msgprint({ title: 'Payment recorded', indicator: 'green', message: link('Journal Entry', r.message.journal_entry) + ' — ' + money(v.amount) });
                        doLoad();
                    }, function () { dlg.enable_primary_action(); });
            }
        });
        function showInfo() {
            var c = dlg.get_value('company');
            dlg.fields_dict.info.$wrapper.html('<div class="cd-muted">Outstanding ' + money(outFor(c)) + ' on ' + rowsFor(c).length + ' row(s). The amount is allocated oldest invoice first; credit notes are netted first. Partial payment is allowed.<br>' +
                rowsFor(c).map(function (r) { return esc(r.sales_invoice) + ' ' + money(r.outstanding_amount); }).join(' · ') + '</div>');
        }
        dlg.show();
        showInfo();
    }

    // ------------------------------------------------------------ No rate list, backfill
    function noRateList() {
        var rows = state.data.rows.filter(function (r) { return r.no_rate && r.status !== 'Cancelled'; });
        var reps = {};
        rows.forEach(function (r) { reps[r.sales_person] = (reps[r.sales_person] || 0) + 1; });
        frappe.msgprint({ title: 'Rows with no commission rate', wide: true, message:
            '<p>' + Object.keys(reps).map(function (k) { return '<b>' + esc(k) + '</b>: ' + reps[k]; }).join(' · ') + '</p>' +
            '<table class="cd-mini"><thead><tr><th>Invoice</th><th>Date</th><th>Customer</th><th>Rep</th><th class="r">Net</th><th class="r">Share</th></tr></thead><tbody>' +
            rows.map(function (r) { return '<tr><td>' + link('Sales Invoice', r.sales_invoice) + '</td><td>' + esc(day(r.posting_date)) + '</td><td>' + esc(r.customer_name || r.customer) +
                '</td><td>' + esc(r.sales_person) + '</td><td class="r">' + money(r.net_amount) + '</td><td class="r">' + pct(r.share_percent) + '</td></tr>'; }).join('') +
            '</tbody></table><p class="cd-muted" style="margin-top:8px">Set the rate on the Sales Person, then press “Refresh commission rows” to price these rows.</p>' });
    }
    function backfill() {
        var d = new frappe.ui.Dialog({
            title: 'Refresh commission rows',
            fields: [{ fieldtype: 'Date', fieldname: 'from_date', label: 'Submitted invoices from', reqd: 1, default: '2026-11-01' },
                { fieldtype: 'HTML', options: '<div class="cd-muted">Creates any missing commission rows. Earned rows that were saved with No rate take the rep\'s current rate. Accrued and paid rows are never changed.</div>' }],
            primary_action_label: 'Run',
            primary_action: function (v) {
                d.hide();
                frappe.call({ method: M + 'backfill', args: { from_date: v.from_date }, freeze: true, freeze_message: 'Building commission rows…' }).then(function (r) {
                    frappe.show_alert({ message: r.message.invoices + ' invoices checked, ' + r.message.rows_changed + ' rows added or updated', indicator: 'green' });
                    doLoad();
                });
            }
        });
        d.show();
    }

    // ------------------------------------------------------------ Statement
    function statement(sp) {
        var a = args();
        var sa = { sales_person: sp, from_date: a.from_date, to_date: a.to_date, company: a.company };
        frappe.call({ method: M + 'get_statement', args: sa }).then(function (r) {
            var s = r.message;
            var html = stmtHtml(s);
            var d = new frappe.ui.Dialog({ title: 'Commission statement — ' + sp, size: 'extra-large', fields: [{ fieldtype: 'HTML', fieldname: 'b', options: html }],
                primary_action_label: 'Print / PDF', primary_action: function () { printHtml('Commission statement ' + sp, html); },
                secondary_action_label: 'Excel', secondary_action: function () {
                    window.open('/api/method/' + M + 'export_statement?' + $.param(Object.fromEntries(Object.entries(sa).filter(function (e) { return e[1]; }))));
                } });
            d.show();
        });
    }
    function stmtHtml(s) {
        var h = '<div class="cd-stmt"><div><b>' + esc(s.sales_person) + '</b> ' + (s.employee ? esc(s.employee_name || '') + ' (' + esc(s.employee) + ')' : '<span class="cd-bad">no Employee linked: payable balances cannot be shown</span>') +
            ' · ' + esc(frappe.datetime.str_to_user(s.from_date)) + ' – ' + esc(frappe.datetime.str_to_user(s.to_date)) + (s.company ? ' · ' + esc(s.company) : '') + '</div>' +
            '<div class="cd-stmt-sum"><div>Opening payable<b>' + money(s.opening) + '</b></div><div>Earned<b>' + money(s.earned) + '</b></div>' +
            '<div>Accrued<b>' + money(s.accrued) + '</b></div><div>Paid<b>' + money(s.paid) + '</b></div><div>Closing payable<b>' + money(s.closing) + '</b></div></div>' +
            '<table class="cd-mini"><thead><tr><th>Invoice</th><th>Date</th><th>Customer</th><th class="r">Net</th><th class="r">Share</th><th class="r">Rate</th><th class="r">Commission</th><th>Status</th><th>Payable JE</th><th class="r">Paid</th><th class="r">Outstanding</th></tr></thead><tbody>' +
            s.rows.map(function (r) {
                return '<tr class="' + (r.commission_amount < 0 ? 'neg' : '') + '"><td>' + esc(r.sales_invoice) + '</td><td>' + esc(day(r.posting_date)) + '</td><td>' + esc(r.customer_name || r.customer) + '</td><td class="r">' + money(r.net_amount) +
                    '</td><td class="r">' + pct(r.share_percent) + '</td><td class="r">' + (r.no_rate ? 'No rate' : pct(r.commission_rate)) + '</td><td class="r">' + money(r.commission_amount) +
                    '</td><td>' + esc(r.status) + '</td><td>' + esc(r.accrual_journal_entry || '') + '</td><td class="r">' + money(r.paid_amount) + '</td><td class="r">' + money(r.outstanding_amount) + '</td></tr>';
            }).join('') + '</tbody></table>';
        if (s.journal.length) h += '<h5 style="margin-top:14px">Payable movements</h5><table class="cd-mini"><thead><tr><th>Date</th><th>Journal Entry</th><th>Type</th><th>Company</th><th class="r">Payable up</th><th class="r">Payable down</th></tr></thead><tbody>' +
            s.journal.map(function (g) { return '<tr><td>' + esc(day(g.posting_date)) + '</td><td>' + esc(g.voucher_no) + '</td><td>' + esc(g.kind) + '</td><td>' + esc(g.company) + '</td><td class="r">' + money(g.credit) + '</td><td class="r">' + money(g.debit) + '</td></tr>'; }).join('') +
            '</tbody></table>';
        return h + '</div>';
    }
    function printHtml(title, html) {
        var w = window.open('', '_blank');
        var css = 'body{font-family:Inter,Arial,sans-serif;font-size:12px;color:#1e293b;padding:24px}table{width:100%;border-collapse:collapse}th,td{border-bottom:1px solid #e2e8f0;padding:5px 6px;text-align:left}' +
            '.r{text-align:right}.neg td{color:#dc2626}.cd-stmt-sum{display:flex;gap:10px;margin:12px 0}.cd-stmt-sum div{flex:1;background:#f8fafc;border-radius:8px;padding:8px}.cd-stmt-sum b{display:block;font-size:16px}.cd-bad{color:#dc2626}';
        w.document.write('<html><head><title>' + esc(title) + '</title><style>' + css + '</style></head><body><h2>' + esc(title) + '</h2>' + html + '</body></html>');
        w.document.close();
        setTimeout(function () { w.print(); }, 300);
    }

    wrapper.cd_load = doLoad;
};

frappe.pages['commission-dashboard'].on_page_show = function (wrapper) {
    if (wrapper.cd_load) wrapper.cd_load();
};
