frappe.pages['sales-race'].on_page_load = function (wrapper) {
    var page = frappe.ui.make_app_page({
        parent: wrapper,
        title: 'Sales Race',
        single_column: true
    });
    wrapper.page = page;
    $(wrapper).find('.page-head').hide();
    page.main.html('<div class="sr-root"><div class="sr-filters"></div><div class="sr-body"></div></div>');
    var $root = page.main.find('.sr-body');
    var TAB_KEY = 'sales-race-tab';
    var state = { data: null, seq: 0, tab: localStorage.getItem(TAB_KEY) === 'cash' ? 'cash' : 'sales' };

    var COLORS = ['#f97316', '#2563eb', '#16a34a', '#7c3aed', '#db2777', '#0891b2', '#ca8a04', '#dc2626'];
    var LINE_COLORS = ['#f97316', '#10b981', '#8b5cf6', '#0ea5e9', '#ec4899', '#ca8a04', '#64748b', '#0891b2'];
    var UNASSIGNED = 'No rep assigned';

    function esc(s) { return frappe.utils.escape_html(s == null ? '' : String(s)); }
    function money(n) { return (Math.round(n) < 0 ? '-' : '') + '$' + Math.round(Math.abs(n)).toLocaleString('en-US'); }
    function pct(a, b) { return b > 0 ? Math.round(a / b * 100) : 0; }
    function initials(n) {
        var p = String(n).trim().split(/\s+/);
        return (p[0][0] + (p[1] ? p[1][0] : (p[0][1] || ''))).toUpperCase();
    }
    function color(i) { return COLORS[i % COLORS.length]; }
    function paceClass(done, pace) { return done >= pace ? 'sr-good' : 'sr-bad'; }
    function day(s) { return s ? moment(s).format('D MMM') : ''; }
    function plural(n, one, many) { return n + ' ' + (n === 1 ? one : (many || one + 's')); }
    function who(r) { return r.kind === 'other' ? r.sales_person + ' (not in the race)' : r.sales_person; }

    var filters = {};
    function addFilter(df) {
        var $f = $('<div class="sr-filter"></div>').appendTo(page.main.find('.sr-filters'));
        filters[df.fieldname] = frappe.ui.form.make_control({
            parent: $f, df: Object.assign({ change: load }, df), render_input: true
        });
    }
    var ALL = 'All Companies';
    addFilter({ fieldname: 'company', label: 'Company', fieldtype: 'Select', options: [ALL], default: ALL });
    filters.company.set_value(ALL);
    frappe.db.get_list('Company', { fields: ['name'], limit: 0, order_by: 'name asc' }).then(function (rows) {
        var current = filters.company.get_value() || ALL;
        filters.company.df.options = [ALL].concat(rows.map(function (r) { return r.name; }));
        filters.company.refresh();
        filters.company.set_value(current);
    });
    addFilter({ fieldname: 'basis', label: 'Basis', fieldtype: 'Select', options: 'Sales Invoice\nSales Order', default: 'Sales Invoice' });
    addFilter({ fieldname: 'from_date', label: 'From Date', fieldtype: 'Date', default: frappe.datetime.month_start() });
    addFilter({ fieldname: 'to_date', label: 'To Date', fieldtype: 'Date', default: frappe.datetime.month_end() });
    filters.from_date.set_value(frappe.datetime.month_start());
    filters.to_date.set_value(frappe.datetime.month_end());

    var lastArgs = null;
    function load() {
        if (!filters.company || !filters.basis || !filters.from_date || !filters.to_date) return;
        var args = {
            company: (filters.company.get_value() === ALL ? null : filters.company.get_value()) || null,
            basis: filters.basis.get_value() || 'Sales Invoice',
            from_date: filters.from_date.get_value(),
            to_date: filters.to_date.get_value()
        };
        if (!args.from_date || !args.to_date) return;
        if (JSON.stringify(args) === lastArgs) return;
        lastArgs = JSON.stringify(args);
        var seq = ++state.seq;
        $root.html('<div class="sr-loading">Loading…</div>');
        frappe.call({
            method: 'cannabis_management.cannabis_management.page.sales_race.sales_race.get_race',
            args: args,
            callback: function (r) {
                if (seq !== state.seq) return;
                state.data = r.message;
                render();
            },
            error: function () {
                if (seq !== state.seq) return;
                lastArgs = null;
                $root.html('<div class="sr-loading">Could not load the race. Change a filter to try again.</div>');
            }
        });
    }

    function render() {
        var d = state.data;
        $root.html(head(d) + (state.tab === 'cash' ? cashView(d) : salesView(d)));
    }

    function head(d) {
        var cash = state.tab === 'cash';
        return '<div class="sr-head"><div><div class="sr-kicker">MOTLEY TERPZ</div><h1>' + (cash ? '💵 Collection Race' : '🏁 Sales Race') + '</h1></div>' +
            '<div class="sr-month"><div class="sr-month-label">' + esc(frappe.datetime.str_to_user(d.from_date)) + ' – ' + esc(frappe.datetime.str_to_user(d.to_date)) + '</div>' +
            '<div class="sr-sub">' + (d.company ? esc(d.company) + ' · ' : '') + 'Day ' + d.day + ' of ' + d.days +
            (cash ? ' · payments received' : ' · from ' + esc(d.basis) + 's') + '</div></div></div>' +
            '<div class="sr-tabs" role="tablist">' +
            tab('sales', '🏁 Sales', money(d.sold), 'sold by the reps') +
            tab('cash', '💵 Collection', money(d.collection.total), 'cash collected') +
            '</div>';
    }
    function tab(key, label, val, sub) {
        var on = state.tab === key;
        return '<button type="button" class="sr-tab' + (on ? ' is-on' : '') + '" role="tab" aria-selected="' + on + '" data-tab="' + key + '">' +
            '<span class="sr-tab-label">' + label + '</span><span class="sr-tab-val">' + val + '</span><span class="sr-tab-sub">' + sub + '</span></button>';
    }

    function lane(r, colorOf, w, pacePos, pill, pillCls, line) {
        return '<div class="sr-lane" data-rep="' + esc(r.sales_person) + '" tabindex="0" role="button" title="Click to see ' + esc(r.sales_person) + '\'s clients and invoices">' +
            '<div class="sr-chip"><span class="sr-av" style="background:' + colorOf[r.sales_person] + '">' + esc(initials(r.sales_person)) + '</span>' +
            '<div><b>' + esc(r.sales_person) + '</b><small>' + line + '</small></div></div>' +
            '<div class="sr-road"><div class="sr-road-fill" style="width:' + w + '%;background:' + colorOf[r.sales_person] + '"></div>' +
            '<div class="sr-road-pace" style="left:' + pacePos + '%"></div>' +
            '<div class="sr-car" style="left:' + w + '%"><span class="sr-pill ' + pillCls + '">' + pill + '</span><span class="sr-emoji">' + esc(r.emoji) + '</span></div>' +
            '<div class="sr-flag">🏁</div></div></div>';
    }

    function outsideChips(list, amount, note) {
        list = list.filter(function (o) { return Math.round(amount(o)) !== 0 || (note && Math.round(note(o)) !== 0); });
        if (!list.length) return '';
        return '<div class="sr-outside"><span>Not in the race:</span>' + list.map(function (o) {
            return '<button type="button" class="sr-out-chip" data-rep="' + esc(o.sales_person) + '">' + esc(who(o)) + ' · <b>' + money(amount(o)) + '</b>' +
                (note ? ' <span class="sr-muted">of ' + money(note(o)) + ' due</span>' : '') + '</button>';
        }).join('') + '</div>';
    }

    function salesView(d) {
        var lines = d.lines, pace = d.pace * 100;
        var total = d.sold;
        var should = d.target_amount * d.pace;
        var diff = total - should;
        var colorOf = {};
        d.reps.forEach(function (r, i) { colorOf[r.sales_person] = color(i); });
        var leader = d.reps[0];

        var h = '<div class="sr-stats">' +
            stat('TEAM SO FAR', money(total), 'of ' + money(d.target_amount) + ' · ' + pct(total, d.target_amount) + '% there', '') +
            stat('SHOULD BE AT', money(should), "by today's pace", 'sr-blue') +
            stat('VS. PACE', (diff < 0 ? '−' : '+') + money(Math.abs(diff)), diff < 0 ? 'behind, time to push' : 'ahead of pace', diff < 0 ? 'sr-bad' : 'sr-good') +
            '</div>';
        h += '<div class="sr-bar"><div class="sr-bar-fill" style="width:' + Math.min(100, pct(total, d.target_amount)) + '%"></div>' +
            '<div class="sr-pace-tick" style="left:' + pace + '%"></div></div>';

        h += '<div class="sr-track-wrap"><div class="sr-legend"><span><i class="sr-dot sr-blue-bg"></i>Pace line: where you should be today</span>' +
            '<span>🏁 Finish line: your quota</span><span class="sr-hint">👆 Click a rep to see their clients and invoices</span></div>';
        d.reps.forEach(function (r) {
            var p = pct(r.sold, r.target_amount);
            h += lane(r, colorOf, Math.max(0, Math.min(100, p)), pace, p + '%', paceClass(p, pace), money(r.sold) + ' of ' + money(r.target_amount));
        });
        h += outsideChips(d.outside, function (o) { return o.sold; });
        h += '</div>';

        h += '<div class="sr-sec-head"><h2>Scorecards</h2><span>Each product line vs. that rep\'s quota</span></div><div class="sr-cards">';
        d.reps.forEach(function (r) {
            h += '<div class="sr-card" data-rep="' + esc(r.sales_person) + '" tabindex="0" role="button" style="border-top-color:' + colorOf[r.sales_person] + '"><div class="sr-card-head"><span class="sr-emoji">' + esc(r.emoji) +
                '</span><span class="sr-av sm" style="background:' + colorOf[r.sales_person] + '">' + esc(initials(r.sales_person)) + '</span><b>' + esc(r.sales_person) +
                '</b><span class="sr-muted">' + pct(r.sold, r.target_amount) + '%</span></div>';
            lines.forEach(function (l, li) {
                var x = r.lines[l.key], p = pct(x.sold, x.quota);
                h += '<div class="sr-line"><div class="sr-line-top"><span>' + esc(l.label) + '</span><span class="sr-line-val">' + money(x.sold) + ' / ' + money(x.quota) +
                    ' · <b class="' + paceClass(p, pace) + '">' + p + '%</b></span></div>' + prog(p, pace, LINE_COLORS[li % LINE_COLORS.length]) + '</div>';
            });
            h += '<div class="sr-card-foot">' + plural(r.docs.length, d.basis === 'Sales Order' ? 'order' : 'invoice') + ' · ' + plural(clientCount(r.docs), 'client') + ' <span>View →</span></div></div>';
        });
        h += '</div>';

        h += '<div class="sr-panel"><div class="sr-sec-head tight"><h2>Team by product</h2><span>Company plan: ' +
            lines.map(function (l) { return money(l.plan); }).join(' · ') + '</span></div><div class="sr-team">';
        lines.forEach(function (l, li) {
            var sold = d.team[l.key], p = pct(sold, l.plan), vs = sold - l.plan * d.pace;
            h += '<div><div class="sr-line-top"><b><i class="sr-dot" style="background:' + LINE_COLORS[li % LINE_COLORS.length] + '"></i>' + esc(l.label) + '</b><span class="sr-muted">' + p + '%</span></div>' +
                prog(p, pace, LINE_COLORS[li % LINE_COLORS.length]) + '<div class="sr-small">' + money(sold) + ' of ' + money(l.plan) + ' · <b class="' + (vs >= 0 ? 'sr-good' : 'sr-bad') + '">' +
                (vs >= 0 ? '+' : '−') + money(Math.abs(vs)) + ' vs pace</b></div></div>';
        });
        h += '</div></div>';

        h += '<div class="sr-panel flush"><table class="sr-table"><thead><tr><th>#</th><th>REP</th><th class="r">SO FAR</th><th class="r">QUOTA</th><th class="r">% DONE</th>' +
            '<th class="r">VS. PACE</th><th class="r">BEHIND #1</th><th class="r">LAST 7 DAYS</th><th class="r">LINES ON PACE</th><th class="r">CLIENTS</th></tr></thead><tbody>';
        d.reps.forEach(function (r, i) {
            var p = pct(r.sold, r.target_amount), vs = Math.round(p - pace);
            var ok = 0, n = 0;
            lines.forEach(function (l) { var x = r.lines[l.key]; if (x.quota > 0) { n++; if (pct(x.sold, x.quota) >= pace) ok++; } });
            h += '<tr data-rep="' + esc(r.sales_person) + '" tabindex="0"><td class="sr-rank">' + (i + 1) + '</td><td><b>' + esc(r.emoji) + ' ' + esc(r.sales_person) + '</b></td><td class="r">' + money(r.sold) +
                '</td><td class="r">' + money(r.target_amount) + '</td><td class="r">' + p + '%</td><td class="r"><span class="sr-tag ' + (vs >= 0 ? 'sr-good-bg' : 'sr-bad-bg') + '">' +
                (vs >= 0 ? '+' : '') + vs + ' pts</span></td><td class="r sr-muted">' + (i === 0 ? '—' : '−' + money(leader.sold - r.sold)) + '</td><td class="r">' + money(r.week) +
                '</td><td class="r"><span class="' + (n && ok === n ? 'sr-good' : ok ? '' : 'sr-bad') + '">' + ok + ' of ' + n + '</span></td>' +
                '<td class="r"><span class="sr-link">' + clientCount(r.docs) + ' →</span></td></tr>';
        });
        d.outside.forEach(function (o) {
            h += '<tr class="sr-out-row" data-rep="' + esc(o.sales_person) + '" tabindex="0"><td></td><td>' + esc(who(o)) + '</td><td class="r">' + money(o.sold) +
                '</td><td colspan="6" class="sr-muted">Not credited to a rep, so not in the race</td><td class="r"><span class="sr-link">' + clientCount(o.docs) + ' →</span></td></tr>';
        });
        h += '</tbody></table></div>';

        h += '<div class="sr-badges">';
        if (leader && leader.sold > 0) h += badge('🥇 Leader', leader.sales_person);
        lines.forEach(function (l) {
            var x = d.leaders[l.key];
            if (x) h += badge(esc(l.label) + ':', x.rep + ' · ' + money(x.amount));
        });
        if (d.biggest) h += badge('💰 Biggest deal:', d.biggest.rep + ' · ' + money(d.biggest.amount));
        if (d.hottest) h += badge('🔥 Hottest this week:', d.hottest.rep + ' · ' + money(d.hottest.amount));
        h += '</div>';
        return h;
    }

    function cashView(d) {
        var c = d.collection;
        var reps = c.by_rep.filter(function (r) { return r.kind === 'rep'; });
        var outside = c.by_rep.filter(function (r) { return r.kind !== 'rep'; });
        var colorOf = {};
        d.reps.forEach(function (r, i) { colorOf[r.sales_person] = color(i); });
        reps.forEach(function (r, i) { if (!colorOf[r.sales_person]) colorOf[r.sales_person] = color(d.reps.length + i); });
        var duePace = c.due > 0 ? c.due_to_date / c.due * 100 : 0;
        var gap = c.total - c.due_to_date;

        var h = '<div class="sr-stats four">' +
            stat('TEAM COLLECTED', money(c.total), plural(c.count, 'payment') + ' · ' + pct(c.total, c.due) + '% of what fell due', 'sr-good') +
            stat('DUE THIS PERIOD', money(c.due), money(c.due_to_date) + ' of it due by today', 'sr-blue') +
            stat('STILL OPEN', money(c.open), 'on invoices due this period', c.open > 0 ? 'sr-bad' : '') +
            stat('OVERDUE FROM EARLIER', money(c.older), 'due before ' + esc(day(d.from_date)) + ', still unpaid', c.older > 0 ? 'sr-bad' : '') +
            '</div>';
        h += '<div class="sr-bar"><div class="sr-bar-fill cash" style="width:' + Math.min(100, pct(c.total, c.due)) + '%"></div>' +
            '<div class="sr-pace-tick" style="left:' + duePace + '%"></div></div>';

        h += '<div class="sr-track-wrap"><div class="sr-legend"><span><i class="sr-dot sr-blue-bg"></i>Blue line: what had fallen due by today</span>' +
            '<span>🏁 Finish line: everything due this period</span><span class="sr-hint">👆 Click a rep to see their clients and invoices</span></div>';
        reps.forEach(function (r) {
            var p = pct(r.collected, r.due);
            var w = r.due > 0 ? Math.min(100, p) : (r.collected > 0 ? 100 : 0);
            var paceAt = r.due > 0 ? r.due_to_date / r.due * 100 : 0;
            var pill = r.due > 0 ? p + '%' : (r.collected > 0 ? money(r.collected) : '—');
            var line = money(r.collected) + ' of ' + money(r.due) + ' due';
            h += lane(r, colorOf, w, paceAt, pill, r.collected >= r.due_to_date - 0.5 ? 'sr-good' : 'sr-bad', line);
        });
        h += outsideChips(outside, function (o) { return o.collected; }, function (o) { return o.due; });
        h += '</div>';

        h += '<div class="sr-sec-head"><h2>Collection leaderboard</h2><span>Ranked by cash collected · click a row for the invoices</span></div>';
        h += '<div class="sr-panel flush"><table class="sr-table"><thead><tr><th>#</th><th>REP</th><th class="r">COLLECTED</th><th class="r">DUE THIS PERIOD</th><th class="r">% COLLECTED</th>' +
            '<th class="r">DUE BY TODAY</th><th class="r">STILL OPEN</th><th class="r">OVERDUE FROM EARLIER</th><th class="r">PAYMENTS</th><th class="r">CLIENTS</th></tr></thead><tbody>';
        var top = reps[0];
        reps.forEach(function (r, i) {
            var p = pct(r.collected, r.due);
            h += '<tr data-rep="' + esc(r.sales_person) + '" tabindex="0"><td class="sr-rank">' + (i + 1) + '</td><td><b>' + esc(r.emoji) + ' ' + esc(r.sales_person) + '</b></td>' +
                '<td class="r"><b class="sr-good">' + money(r.collected) + '</b></td><td class="r">' + money(r.due) + '</td>' +
                '<td class="r">' + (r.due > 0 ? '<span class="sr-tag ' + (r.collected >= r.due_to_date - 0.5 ? 'sr-good-bg' : 'sr-bad-bg') + '">' + p + '%</span>' : '<span class="sr-muted">—</span>') + '</td>' +
                '<td class="r">' + money(r.due_to_date) + '</td><td class="r ' + (Math.round(r.open) ? 'sr-bad' : 'sr-muted') + '">' + money(r.open) + '</td>' +
                '<td class="r ' + (Math.round(r.older) ? 'sr-bad' : 'sr-muted') + '">' + money(r.older) + '</td><td class="r">' + r.payments + '</td>' +
                '<td class="r"><span class="sr-link">' + clientCount(r.invoices) + ' →</span></td></tr>';
        });
        outside.forEach(function (o) {
            if (!Math.round(o.collected) && !Math.round(o.due) && !Math.round(o.open)) return;
            h += '<tr class="sr-out-row" data-rep="' + esc(o.sales_person) + '" tabindex="0"><td></td><td>' + esc(who(o)) + '</td><td class="r">' + money(o.collected) + '</td><td class="r">' + money(o.due) +
                '</td><td class="r">' + (o.due > 0 ? pct(o.collected, o.due) + '%' : '—') + '</td><td class="r">' + money(o.due_to_date) + '</td><td class="r">' + money(o.open) +
                '</td><td class="r">' + money(o.older) + '</td><td class="r">' + o.payments + '</td><td class="r"><span class="sr-link">' + clientCount(o.invoices) + ' →</span></td></tr>';
        });
        h += '</tbody><tfoot><tr><td></td><td>Total</td><td class="r">' + money(c.total) + '</td><td class="r">' + money(c.due) + '</td><td class="r">' + pct(c.total, c.due) + '%</td>' +
            '<td class="r">' + money(c.due_to_date) + '</td><td class="r">' + money(c.open) + '</td><td class="r">' + money(c.older) + '</td><td class="r">' + c.count + '</td><td></td></tr></tfoot></table></div>';

        h += '<div class="sr-badges">';
        if (top && top.collected > 0) h += badge('🥇 Top collector:', top.sales_person + ' · ' + money(top.collected));
        if (c.biggest) h += badge('💰 Biggest payment:', c.biggest.customer + ' · ' + money(c.biggest.amount));
        var cleared = reps.filter(function (r) { return r.due > 0 && r.collected >= r.due - 0.5; });
        if (cleared.length) h += badge('✅ Collected everything due:', cleared.map(function (r) { return r.sales_person; }).join(', '));
        if (c.due_to_date > 0) h += badge(gap >= 0 ? '📈 Ahead of what fell due:' : '⏰ Behind what fell due:', money(Math.abs(gap)));
        h += '</div>';

        h += '<div class="sr-sec-head"><h2>Payments received</h2><span>' + plural(c.count, 'payment') +
            ' · ' + money(c.total) + ' · Payment Entries allocated to Sales Invoices and Journal Entry receipts' + (Math.round(c.unallocated) ? ' · ' + money(c.unallocated) + ' not yet allocated' : '') + '</span></div>';
        h += '<div class="sr-panel flush sr-pay"><table class="sr-table"><thead><tr><th>DATE</th><th>PAYMENT</th><th>CUSTOMER</th>' +
            '<th>SALES PERSON</th><th>MODE</th><th>REF NO</th><th>AGAINST</th><th class="r">AMOUNT</th></tr></thead><tbody>';
        if (!c.rows.length) h += '<tr><td colspan="8" class="sr-muted">No collection in this period.</td></tr>';
        c.rows.forEach(function (x) {
            var against = x.against.map(function (a) {
                return '<a href="/app/' + frappe.router.slug(a.doctype) + '/' + encodeURIComponent(a.name) + '">' + esc(a.name) + '</a> <span class="sr-muted">' + money(a.amount) + '</span>';
            });
            if (x.unallocated) against.push('<span class="sr-muted">Unallocated ' + money(x.unallocated) + '</span>');
            h += '<tr><td>' + frappe.datetime.str_to_user(x.date) + '</td><td><a href="/app/' + frappe.router.slug(x.doctype || 'Payment Entry') + '/' + encodeURIComponent(x.name) + '">' + esc(x.name) + '</a>' +
                (d.company ? '' : '<br><span class="sr-muted">' + esc(x.company) + '</span>') + '</td><td>' + esc(x.customer) + '</td><td>' +
                x.reps.map(function (sp) { return '<span class="sr-link" data-rep="' + esc(sp) + '">' + esc(sp) + '</span>'; }).join(', ') +
                '</td><td>' + esc(x.mode || '') + '</td><td>' + esc(x.ref_no || '') + '</td><td>' + (against.join('<br>') || '—') +
                '</td><td class="r"><b>' + money(x.amount) + '</b>' +
                (Math.abs(x.received - x.amount) >= 0.5 ? '<br><span class="sr-muted">received ' + money(x.received) + '</span>' : '') + '</td></tr>';
        });
        h += '</tbody></table></div>';
        return h;
    }

    function clientCount(rows) {
        var seen = {};
        rows.forEach(function (x) { seen[x.customer || x.customer_name] = 1; });
        return Object.keys(seen).length;
    }

    function stat(label, val, sub, cls) {
        return '<div class="sr-stat"><div class="sr-stat-label">' + label + '</div><div class="sr-stat-val ' + cls + '">' + val + '</div><div class="sr-sub">' + sub + '</div></div>';
    }
    function prog(p, pace, c) {
        return '<div class="sr-prog"><div class="sr-prog-fill" style="width:' + Math.min(100, Math.max(0, p)) + '%;background:' + c + '"></div><div class="sr-prog-pace" style="left:' + pace + '%"></div></div>';
    }
    function badge(a, b) { return '<span class="sr-badge">' + a + ' <b>' + esc(b) + '</b></span>'; }

    function statusTag(s) {
        if (!s) return '';
        var cls = /^(Paid|Completed|Closed)$/.test(s) ? 'ok' : /Overdue/.test(s) ? 'bad' : /Return|Credit Note/.test(s) ? 'mute' : 'warn';
        return '<span class="srd-status ' + cls + '">' + esc(s) + '</span>';
    }

    function drill(name, view) {
        var d = state.data;
        var sales = d.reps.concat(d.outside).find(function (r) { return r.sales_person === name; });
        var cash = d.collection.by_rep.find(function (r) { return r.sales_person === name; });
        if (!sales && !cash) return;
        var so = d.basis === 'Sales Order';
        var docWord = so ? 'order' : 'invoice';
        var dv = { view: view === 'cash' && cash ? 'cash' : (sales ? 'sales' : 'cash'), q: '', open: {}, sub: {}, sort: { key: 'amount', dir: -1 } };
        var r0 = sales || cash;
        var dlg = new frappe.ui.Dialog({
            title: (r0.emoji ? r0.emoji + ' ' : '') + (r0.kind === 'other' ? name + ' (not in the race)' : name),
            size: 'extra-large',
            fields: [{ fieldtype: 'HTML', fieldname: 'body' }]
        });
        var $b = dlg.fields_dict.body.$wrapper;
        $b.html('<div class="srd">' +
            '<div class="srd-top"><div class="srd-seg">' +
            '<button type="button" data-view="sales"' + (sales ? '' : ' disabled') + '>🏁 Sales <b>' + money(sales ? sales.sold : 0) + '</b></button>' +
            '<button type="button" data-view="cash"' + (cash ? '' : ' disabled') + '>💵 Collection <b>' + money(cash ? cash.collected : 0) + '</b></button></div>' +
            '<input type="search" class="form-control srd-search" placeholder="Search client, ' + docWord + ' or item">' +
            '<button type="button" class="btn btn-default btn-sm srd-all">Expand all</button></div>' +
            '<div class="srd-summary"></div><div class="srd-wrap"></div></div>');

        function groupsOf(rows, kind) {
            var by = {}, out = [];
            rows.forEach(function (x) {
                var k = x.customer || x.customer_name || '—';
                var g = by[k];
                if (!g) {
                    g = by[k] = { key: k, id: x.customer, name: x.customer_name || x.customer || 'Unknown client', rows: [], amount: 0, due: 0, unpaid: 0, last: '', seen: {} };
                    out.push(g);
                }
                g.rows.push(x);
                g.amount += kind === 'cash' ? x.collected : x.amount;
                g.due += x.due || 0;
                if (!g.seen[x.name]) { g.seen[x.name] = 1; g.unpaid += x.unpaid || 0; }
                var dt = kind === 'cash' ? (x.payments.length ? x.payments[0].date : x.due_date) : x.date;
                if (dt > g.last) g.last = dt;
            });
            return out;
        }

        function matches(text) { return String(text || '').toLowerCase().indexOf(dv.q) !== -1; }
        function rowMatches(x) {
            if (matches(x.name)) return true;
            if (x.items && x.items.some(function (i) { return matches(i.item_name) || matches(i.item_code); })) return true;
            if (x.payments && x.payments.some(function (p) { return matches(p.name) || matches(p.ref_no); })) return true;
            return false;
        }

        function th(label, key, cls) {
            var on = dv.sort.key === key;
            return '<th class="' + (cls || '') + (key ? ' srd-sortable' : '') + (on ? ' is-sorted' : '') + '"' + (key ? ' data-sort="' + key + '"' : '') + '>' + label +
                (on ? (dv.sort.dir < 0 ? ' ↓' : ' ↑') : '') + '</th>';
        }

        function sortGroups(groups) {
            var k = dv.sort.key, dir = dv.sort.dir;
            groups.sort(function (a, b) {
                var x = k === 'name' ? a.name.toLowerCase() : k === 'count' ? a.rows.length : a[k];
                var y = k === 'name' ? b.name.toLowerCase() : k === 'count' ? b.rows.length : b[k];
                return (x < y ? -1 : x > y ? 1 : 0) * dir;
            });
            return groups;
        }

        function caret(open) { return '<span class="srd-caret' + (open ? ' is-open' : '') + '">▸</span>'; }
        function link(doctype, nm) { return '<a href="/app/' + frappe.router.slug(doctype) + '/' + encodeURIComponent(nm) + '">' + esc(nm) + '</a>'; }
        function shareNote(x) { return x.share && x.share < 0.9999 ? ' <span class="srd-share">' + Math.round(x.share * 100) + '% share</span>' : ''; }

        function salesTable() {
            var all = groupsOf(sales.docs, 'sales');
            var groups = sortGroups(all.map(function (g) {
                if (!dv.q || matches(g.name) || matches(g.id)) return g;
                var rows = g.rows.filter(rowMatches);
                return rows.length ? Object.assign({}, g, { rows: rows }) : null;
            }).filter(Boolean));
            var autoOpen = dv.q || all.length <= 3;
            var cols = so ? 5 : 6;
            var h = '<table class="srd-table"><thead><tr>' + th('Client / ' + docWord, 'name') + th(so ? 'Orders' : 'Invoices', 'count', 'r') + th('Date', 'last') +
                '<th>Status</th>' + th('Sales', 'amount', 'r') + (so ? '' : th('Unpaid now', 'unpaid', 'r')) + '</tr></thead><tbody>';
            if (!groups.length) h += '<tr><td colspan="' + cols + '" class="sr-muted srd-empty">' + (dv.q ? 'Nothing matches “' + esc(dv.q) + '”' : 'No ' + docWord + 's in this period') + '</td></tr>';
            groups.forEach(function (g) {
                var open = dv.open[g.key] !== undefined ? dv.open[g.key] : autoOpen;
                h += '<tr class="srd-g" data-g="' + esc(g.key) + '" tabindex="0"><td>' + caret(open) + '<b>' + esc(g.name) + '</b>' +
                    (g.id ? ' <a class="srd-cust" href="/app/customer/' + encodeURIComponent(g.id) + '" title="Open customer">↗</a>' : '') + '</td>' +
                    '<td class="r">' + g.rows.length + '</td><td class="sr-muted">last ' + esc(day(g.last)) + '</td><td></td>' +
                    '<td class="r"><b>' + money(g.amount) + '</b></td>' + (so ? '' : '<td class="r ' + (Math.round(g.unpaid) > 0 ? 'sr-bad' : 'sr-muted') + '">' + money(g.unpaid) + '</td>') + '</tr>';
                if (!open) return;
                g.rows.forEach(function (x) {
                    var subOpen = !!dv.sub[x.name];
                    h += '<tr class="srd-i" data-i="' + esc(x.name) + '" tabindex="0"><td>' + caret(subOpen) + link(d.basis, x.name) + shareNote(x) + '</td>' +
                        '<td class="r sr-muted">' + plural(x.items.length, 'item') + '</td><td>' + esc(day(x.date)) + '</td><td>' + statusTag(x.status) + '</td>' +
                        '<td class="r' + (x.amount < 0 ? ' sr-bad' : '') + '">' + money(x.amount) + '</td>' +
                        (so ? '' : '<td class="r ' + (Math.round(x.unpaid) > 0 ? 'sr-bad' : 'sr-muted') + '">' + money(x.unpaid) + '</td>') + '</tr>';
                    if (!subOpen) return;
                    h += '<tr class="srd-sub"><td colspan="' + cols + '"><table class="srd-mini"><thead><tr><th>Item</th><th>Product line</th><th class="r">Qty</th><th class="r">Amount</th></tr></thead><tbody>' +
                        x.items.map(function (i) {
                            return '<tr><td>' + esc(i.item_name) + (i.item_code && i.item_code !== i.item_name ? ' <span class="sr-muted">' + esc(i.item_code) + '</span>' : '') + '</td><td>' + esc(i.line) +
                                '</td><td class="r">' + (+i.qty.toFixed(2)).toLocaleString('en-US') + '</td><td class="r">' + money(i.amount) + '</td></tr>';
                        }).join('') + '</tbody></table>' +
                        (so ? '' : '<div class="srd-mini-foot">Invoice total with tax ' + money(x.grand_total) + (x.due_date ? ' · due ' + esc(day(x.due_date)) : '') + '</div>') + '</td></tr>';
                });
            });
            var tot = groups.reduce(function (a, g) { a.n += g.rows.length; a.amt += g.amount; a.unpaid += g.unpaid; return a; }, { n: 0, amt: 0, unpaid: 0 });
            h += '</tbody><tfoot><tr><td>Total · ' + plural(groups.length, 'client') + '</td><td class="r">' + tot.n + '</td><td></td><td></td><td class="r">' + money(tot.amt) + '</td>' +
                (so ? '' : '<td class="r">' + money(tot.unpaid) + '</td>') + '</tr></tfoot></table>';
            var summary = plural(all.length, 'client') + ' · ' + plural(sales.docs.length, docWord) + ' · <b>' + money(sales.sold) + '</b> net of tax, ' + esc(day(d.from_date)) + ' – ' + esc(day(d.to_date)) +
                (sales.kind === 'rep' && sales.target_amount ? ' · ' + pct(sales.sold, sales.target_amount) + '% of ' + money(sales.target_amount) + ' quota' : '') +
                '<span class="sr-muted"> · click a client to see their ' + docWord + 's, click a ' + docWord + ' to see what was on it</span>';
            return { table: h, summary: summary };
        }

        function cashTable() {
            var all = groupsOf(cash.invoices, 'cash');
            var groups = sortGroups(all.map(function (g) {
                if (!dv.q || matches(g.name) || matches(g.id)) return g;
                var rows = g.rows.filter(rowMatches);
                return rows.length ? Object.assign({}, g, { rows: rows }) : null;
            }).filter(Boolean));
            var autoOpen = dv.q || all.length <= 3;
            var h = '<table class="srd-table"><thead><tr>' + th('Client / invoice', 'name') + th('Invoices', 'count', 'r') + '<th>Invoice date</th><th>Due date</th>' +
                th('Due this period', 'due', 'r') + th('Collected', 'amount', 'r') + th('Unpaid now', 'unpaid', 'r') + '</tr></thead><tbody>';
            if (!groups.length) h += '<tr><td colspan="7" class="sr-muted srd-empty">' + (dv.q ? 'Nothing matches “' + esc(dv.q) + '”' : 'No invoices due or paid in this period') + '</td></tr>';
            groups.forEach(function (g) {
                var open = dv.open[g.key] !== undefined ? dv.open[g.key] : autoOpen;
                h += '<tr class="srd-g" data-g="' + esc(g.key) + '" tabindex="0"><td>' + caret(open) + '<b>' + esc(g.name) + '</b>' +
                    (g.id ? ' <a class="srd-cust" href="/app/customer/' + encodeURIComponent(g.id) + '" title="Open customer">↗</a>' : '') + '</td>' +
                    '<td class="r">' + g.rows.length + '</td><td></td><td></td><td class="r">' + money(g.due) + '</td><td class="r"><b class="sr-good">' + money(g.amount) + '</b></td>' +
                    '<td class="r ' + (Math.round(g.unpaid) > 0 ? 'sr-bad' : 'sr-muted') + '">' + money(g.unpaid) + '</td></tr>';
                if (!open) return;
                g.rows.forEach(function (x) {
                    var subOpen = !!dv.sub[x.name];
                    var paid = x.payments.length;
                    h += '<tr class="srd-i' + (paid ? '' : ' no-sub') + '" data-i="' + esc(x.name) + '" tabindex="0"><td>' + (paid ? caret(subOpen) : '<span class="srd-caret blank"></span>') + link(x.doctype || 'Sales Invoice', x.name) + shareNote(x) +
                        ' ' + statusTag(x.status) + '</td><td class="r sr-muted">' + (paid ? plural(paid, 'payment') : 'no payment') + '</td><td>' + esc(day(x.date)) + '</td>' +
                        '<td>' + (x.doctype === 'Journal Entry' ? '<span class="sr-muted">—</span>' : esc(day(x.due_date)) + (x.due ? '' : ' <span class="sr-muted">' + (x.due_date < d.from_date ? '(earlier)' : '(later)') + '</span>')) + '</td>' +
                        '<td class="r' + (x.due ? '' : ' sr-muted') + '">' + money(x.due) + '</td><td class="r' + (x.collected ? ' sr-good' : ' sr-muted') + '">' + money(x.collected) + '</td>' +
                        '<td class="r ' + (Math.round(x.unpaid) > 0 ? 'sr-bad' : 'sr-muted') + '">' + money(x.unpaid) + '</td></tr>';
                    if (!subOpen || !paid) return;
                    h += '<tr class="srd-sub"><td colspan="7"><table class="srd-mini"><thead><tr><th>Date</th><th>Payment</th><th>Mode</th><th>Ref no</th><th class="r">Amount</th></tr></thead><tbody>' +
                        x.payments.map(function (p) {
                            return '<tr><td>' + esc(day(p.date)) + '</td><td>' + link(p.doctype || 'Payment Entry', p.name) + '</td><td>' + esc(p.mode) + '</td><td>' + esc(p.ref_no) + '</td><td class="r">' + money(p.amount) + '</td></tr>';
                        }).join('') + '</tbody></table><div class="srd-mini-foot">Invoice total ' + money(x.grand_total) + '</div></td></tr>';
                });
            });
            var tot = groups.reduce(function (a, g) { a.n += g.rows.length; a.due += g.due; a.amt += g.amount; a.unpaid += g.unpaid; return a; }, { n: 0, due: 0, amt: 0, unpaid: 0 });
            h += '</tbody><tfoot><tr><td>Total · ' + plural(groups.length, 'client') + '</td><td class="r">' + tot.n + '</td><td></td><td></td><td class="r">' + money(tot.due) + '</td><td class="r">' + money(tot.amt) +
                '</td><td class="r">' + money(tot.unpaid) + '</td></tr></tfoot></table>';
            var summary = plural(all.length, 'client') + ' · <b class="sr-good">' + money(cash.collected) + '</b> collected of <b>' + money(cash.due) + '</b> due ' + esc(day(d.from_date)) + ' – ' + esc(day(d.to_date)) +
                (cash.due > 0 ? ' (' + pct(cash.collected, cash.due) + '%)' : '') +
                (Math.round(cash.older) ? ' · <span class="sr-bad">' + money(cash.older) + ' overdue from before ' + esc(day(d.from_date)) + '</span> across ' + plural(cash.older_invoices, 'invoice') + ' (listed here only if paid this period)' : '') +
                '<span class="sr-muted"> · click a client to see the invoices, click an invoice to see the payments</span>';
            return { table: h, summary: summary };
        }

        function paint() {
            var out = dv.view === 'cash' ? cashTable() : salesTable();
            $b.find('.srd-seg button').each(function () { $(this).toggleClass('is-on', this.dataset.view === dv.view); });
            $b.find('.srd-summary').html(out.summary);
            $b.find('.srd-wrap').html(out.table);
        }

        $b.on('click', '.srd-seg button', function () {
            if (this.disabled || this.dataset.view === dv.view) return;
            dv.view = this.dataset.view;
            dv.open = {}; dv.sub = {};
            dv.sort = { key: 'amount', dir: -1 };
            $b.find('.srd-all').text('Expand all');
            paint();
        });
        $b.on('input', '.srd-search', frappe.utils.debounce(function () {
            dv.q = String($b.find('.srd-search').val() || '').trim().toLowerCase();
            dv.open = {};
            paint();
        }, 150));
        $b.on('click', '.srd-all', function () {
            var src = dv.view === 'cash' ? cash.invoices : sales.docs;
            var anyClosed = $b.find('.srd-g .srd-caret:not(.is-open)').length > 0;
            dv.open = {};
            src.forEach(function (x) { dv.open[x.customer || x.customer_name || '—'] = anyClosed; });
            this.textContent = anyClosed ? 'Collapse all' : 'Expand all';
            paint();
        });
        $b.on('click', 'th[data-sort]', function () {
            var k = this.dataset.sort;
            dv.sort = dv.sort.key === k ? { key: k, dir: -dv.sort.dir } : { key: k, dir: k === 'name' ? 1 : -1 };
            paint();
        });
        $b.on('click', '.srd-g', function (e) {
            if ($(e.target).closest('a').length) return;
            var k = this.dataset.g;
            var open = $(this).find('.srd-caret').hasClass('is-open');
            dv.open[k] = !open;
            paint();
        });
        $b.on('click', '.srd-i', function (e) {
            if ($(e.target).closest('a').length || $(this).hasClass('no-sub')) return;
            dv.sub[this.dataset.i] = !dv.sub[this.dataset.i];
            paint();
        });
        $b.on('keydown', '.srd-g, .srd-i', function (e) {
            if (e.key !== 'Enter' && e.key !== ' ') return;
            e.preventDefault();
            $(this).trigger('click');
        });
        dlg.$wrapper.on('click', 'a[href^="/app/"]', function (e) {
            if (!e.ctrlKey && !e.metaKey && !e.shiftKey && e.button === 0) dlg.hide();
        });
        paint();
        dlg.show();
    }

    $root.on('click', '.sr-tab', function () {
        state.tab = this.dataset.tab;
        localStorage.setItem(TAB_KEY, state.tab);
        render();
    });
    $root.on('click', '[data-rep]', function (e) {
        if ($(e.target).closest('a').length) return;
        drill(this.dataset.rep, state.tab);
    });
    $root.on('keydown', '[data-rep]', function (e) {
        if (e.key !== 'Enter' && e.key !== ' ') return;
        e.preventDefault();
        drill(this.dataset.rep, state.tab);
    });

    load();
};
