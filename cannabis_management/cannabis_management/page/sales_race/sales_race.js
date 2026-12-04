frappe.pages['sales-race'].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __('Sales Race'), single_column: true });
	wrapper.page = page;
	page.main.html('<div class="sr mg-clear"><div class="sr-filters"></div><div class="sr-body"><div class="sr-empty">Loading</div></div></div>');

	const $sr = page.main.find('.sr');
	const $body = $sr.find('.sr-body');
	const $tip = $('<div class="sr-tip" role="tooltip"></div>').appendTo(document.body);
	const state = { data: null, seq: 0, rep: null, fly: [] };
	const ALL = 'All Companies';
	const METHOD = 'cannabis_management.cannabis_management.page.sales_race.sales_race.get_race';
	const CHECK = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>';
	const ALERT = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M12 8v4M12 16h.01"/></svg>';

	const esc = s => frappe.utils.escape_html(s == null ? '' : String(s));
	const round = n => Math.round(n || 0);
	const money = n => (round(n) < 0 ? '−' : '') + '$' + Math.abs(round(n)).toLocaleString('en-US');
	const signed = n => (round(n) > 0 ? '+' : round(n) < 0 ? '−' : '') + '$' + Math.abs(round(n)).toLocaleString('en-US');
	const pct = (a, b) => { if (!(b > 0)) return '—'; const n = Math.round(a / b * 100); return (n < 0 ? '−' : '') + Math.abs(n) + '%'; };
	const compact = n => (n >= 1e6 ? '$' + +(n / 1e6).toFixed(1) + 'M' : n >= 1e3 ? '$' + +(n / 1e3).toFixed(1) + 'K' : '$' + n);
	const cell = (n, cls) => (round(n) === 0 ? '<td class="num sr-zero ' + (cls || '') + '">—</td>' : '<td class="num ' + (cls || '') + '">' + money(n) + '</td>');
	const sign_cls = n => (round(n) > 0 ? 'sr-pos' : round(n) < 0 ? 'sr-neg' : '');
	const day_fmt = s => moment(s).format('D MMM');
	const doc_word = d => (d.basis === 'Sales Order' ? 'orders' : 'invoices');
	const doc_route = d => '/app/' + frappe.router.slug(d.basis) + '/';

	function range(d) {
		const a = moment(d.from_date), b = moment(d.to_date);
		if (a.year() !== b.year()) return a.format('D MMM YYYY') + ' – ' + b.format('D MMM YYYY');
		if (a.month() === b.month()) return a.format('D') + '–' + b.format('D MMM YYYY');
		return a.format('D MMM') + ' – ' + b.format('D MMM YYYY');
	}
	function period_title(d) {
		const a = moment(d.from_date), b = moment(d.to_date);
		if (a.date() === 1 && b.isSame(a.clone().endOf('month'), 'day')) return a.format('MMMM YYYY');
		return range(d);
	}

	const filters = {};
	let last_args = null;
	function add_filter(df) {
		const $f = $('<div class="sr-filter"></div>').appendTo($sr.find('.sr-filters'));
		filters[df.fieldname] = frappe.ui.form.make_control({
			parent: $f, df: Object.assign({ change: () => load() }, df), render_input: true
		});
	}
	add_filter({ fieldname: 'company', label: 'Company', fieldtype: 'Select', options: [ALL], default: ALL });
	filters.company.set_value(ALL);
	frappe.db.get_list('Company', { fields: ['name'], limit: 0, order_by: 'name asc' }).then(rows => {
		const current = filters.company.get_value() || ALL;
		filters.company.df.options = [ALL].concat(rows.map(r => r.name));
		filters.company.refresh();
		filters.company.set_value(current);
	});
	add_filter({ fieldname: 'basis', label: 'Basis', fieldtype: 'Select', options: 'Sales Invoice\nSales Order', default: 'Sales Invoice' });
	add_filter({ fieldname: 'from_date', label: 'From Date', fieldtype: 'Date', default: frappe.datetime.month_start() });
	add_filter({ fieldname: 'to_date', label: 'To Date', fieldtype: 'Date', default: frappe.datetime.month_end() });
	filters.from_date.set_value(frappe.datetime.month_start());
	filters.to_date.set_value(frappe.datetime.month_end());
	$('<button type="button" class="btn btn-default btn-sm sr-refresh">Refresh</button>')
		.appendTo($sr.find('.sr-filters')).on('click', () => load(true));

	function load(force) {
		if (!filters.company || !filters.basis || !filters.from_date || !filters.to_date) return;
		const company = filters.company.get_value();
		const args = {
			company: company && company !== ALL ? company : null,
			basis: filters.basis.get_value() || 'Sales Invoice',
			from_date: filters.from_date.get_value(),
			to_date: filters.to_date.get_value()
		};
		if (!args.from_date || !args.to_date) return;
		const key = JSON.stringify(args);
		if (!force && key === last_args) return;
		last_args = key;
		const seq = ++state.seq;
		$sr.addClass('is-loading');
		frappe.call({
			method: METHOD,
			args,
			callback: r => {
				if (seq !== state.seq) return;
				$sr.removeClass('is-loading');
				state.data = r.message;
				state.rep = null;
				render();
			},
			error: () => {
				if (seq !== state.seq) return;
				$sr.removeClass('is-loading');
				last_args = null;
				if (!state.data) $body.html('<div class="sr-empty">Could not load the race. Press Refresh to try again</div>');
			}
		});
	}

	function render() {
		const d = state.data;
		$body.html(head(d) + kpis(d) + standings(d) + sales_table(d) + cash_table(d) + mix_table(d) + payments(d) + method(d));
	}

	function head(d) {
		const closed = frappe.datetime.get_today() > d.to_date;
		const when = d.day === 0 ? 'Not started' : closed ? 'Closed, ' + d.days + ' days' : 'Day ' + d.day + ' of ' + d.days;
		const basis = d.basis === 'Sales Order' ? 'Sales Orders' : 'Sales Invoices, net of returns';
		const meta = [when, basis, d.company || 'All companies', 'Updated ' + d.generated_at];
		return '<div class="sr-head"><h2 class="sr-title">' + esc(period_title(d)) + '</h2><div class="sr-meta">' +
			meta.map(esc).join('<span class="sr-sep">·</span>') + '</div></div>';
	}

	function kpi(label, value, sub, cls) {
		return '<div class="sr-kpi"><div class="sr-kpi-label">' + label + '</div><div class="sr-kpi-value ' + (cls || '') + '">' +
			value + '</div><div class="sr-kpi-sub">' + sub + '</div></div>';
	}

	function kpis(d) {
		const p = d.payments, to_date = d.target_amount * d.pace, gap = d.sold - to_date;
		const sales_sub = d.target_amount > 0 ? pct(d.sold, d.target_amount) + ' of ' + money(d.target_amount) + ' target'
			: d.book_docs + ' ' + doc_word(d);
		const pace_sub = d.day === 0 ? 'Period has not started' : 'Target to ' + day_fmt(d.as_of) + ' is ' + money(to_date);
		const before = moment(d.from_date).format('D MMM');
		return '<div class="sr-panel sr-kpis">' +
			kpi('Sales', money(d.sold), sales_sub) +
			kpi('Against target to date', d.target_amount > 0 ? signed(gap) : '—', pace_sub, d.target_amount > 0 ? sign_cls(gap) : '') +
			kpi('Collected', money(p.total), p.count + ' payment' + (p.count === 1 ? '' : 's') + ' received') +
			kpi('Collected of what fell due', pct(p.collected_due, p.due), money(p.collected_due) + ' of ' + money(p.due) + ' due in the period') +
			kpi('Overdue', money(p.overdue), 'As of ' + day_fmt(d.as_of) + ', ' + money(p.older) + ' of it due before ' + before) +
			'</div>';
	}

	function nice(max) {
		if (max <= 0) return { max: 1, step: 1 };
		const raw = max / 4, mag = Math.pow(10, Math.floor(Math.log10(raw))), n = raw / mag;
		const step = (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * mag;
		return { max: Math.ceil(max / step) * step, step };
	}

	function standings(d) {
		const cash = {};
		d.payments.by_rep.forEach(c => { cash[c.sales_person] = c; });
		const rows = d.reps.concat(d.outside).map(r => ({ name: r.sales_person, kind: r.kind, sold: r.sold, target: r.target_amount, c: cash[r.sales_person] }));
		const seen = new Set(rows.map(r => r.name));
		d.payments.by_rep.forEach(c => { if (!seen.has(c.sales_person)) rows.push({ name: c.sales_person, kind: c.kind, sold: 0, target: 0, c }); });
		const ordered = rows.filter(r => r.kind === 'rep')
			.concat(rows.filter(r => r.kind === 'other'), rows.filter(r => r.kind === 'unassigned'));
		state.fly = ordered;
		const top = Math.max(0, ...ordered.map(r => Math.max(r.sold, r.c ? r.c.collected : 0)));
		let h = '<div class="sr-panel"><div class="sr-panel-head"><h3>Standings</h3><span class="sr-meta">Sales and cash collected per rep on one scale. Click a rep to see the ' + doc_word(d) + ' behind the number</span></div>';
		if (top <= 0) return h + '<div class="sr-empty">No sales or collections in this period</div></div>';
		const s = nice(top), w = v => Math.max(0, v) / s.max * 100;
		const ticks = [];
		for (let v = 0; v <= s.max + 1e-6; v += s.step) ticks.push(v);
		h += '<div class="sr-fly"><div class="sr-fly-head"><div class="l"><i class="sr-swatch is-sales"></i>Sales</div><div></div>' +
			'<div class="r"><i class="sr-swatch is-cash"></i>Collected</div></div><div class="sr-fly-body"><div class="sr-fly-grid" aria-hidden="true">' +
			'<div class="sr-fly-track is-l">' + ticks.map(v => '<i class="' + (v ? '' : 'is-base') + '" style="right:' + w(v) + '%"></i>').join('') + '</div><div></div>' +
			'<div class="sr-fly-track is-r">' + ticks.map(v => '<i class="' + (v ? '' : 'is-base') + '" style="left:' + w(v) + '%"></i>').join('') + '</div></div>';
		ordered.forEach((r, i) => {
			const coll = r.c ? r.c.collected : 0;
			const sub = r.kind === 'unassigned' ? 'Not credited to a rep' : r.kind === 'other' ? 'Not in the race'
				: r.target > 0 ? pct(r.sold, r.target) + ' of target' : 'No target set';
			const first_out = r.kind !== 'rep' && (i === 0 || ordered[i - 1].kind === 'rep');
			h += '<div class="sr-fly-row' + (r.kind !== 'rep' ? ' is-outside' : '') + (first_out ? ' is-first-outside' : '') + '" data-fly="' + i + '"' +
				(r.kind !== 'other' || r.sold ? ' data-drill="' + esc(r.name) + '" tabindex="0" role="button"' : '') +
				' aria-label="' + esc(r.name + ': sales ' + money(r.sold) + ', collected ' + money(coll)) + '">' +
				'<div class="sr-fly-track is-l"><span class="sr-fly-bar" style="width:' + w(r.sold) + '%"></span>' +
				'<span class="sr-fly-val ' + (round(r.sold) < 0 ? 'sr-neg' : '') + '" style="right:calc(' + w(r.sold) + '% + 8px)">' + money(r.sold) + '</span></div>' +
				'<div class="sr-fly-name"><span>' + esc(r.name) + '</span><small>' + sub + '</small></div>' +
				'<div class="sr-fly-track is-r"><span class="sr-fly-bar" style="width:' + w(coll) + '%"></span>' +
				'<span class="sr-fly-val" style="left:calc(' + w(coll) + '% + 8px)">' + money(coll) + '</span></div></div>';
		});
		h += '</div><div class="sr-fly-axis" aria-hidden="true"><div class="sr-fly-track is-l">' +
			ticks.map(v => '<span style="right:' + w(v) + '%">' + compact(v) + '</span>').join('') + '</div><div></div><div class="sr-fly-track is-r">' +
			ticks.map(v => '<span style="left:' + w(v) + '%">' + compact(v) + '</span>').join('') + '</div></div></div></div>';
		return h;
	}

	function tie(ok, text) {
		return '<div class="sr-tie' + (ok ? '' : ' is-off') + '">' + (ok ? CHECK : ALERT) + '<span>' + text + '</span></div>';
	}

	function outside_label(o) {
		return o.kind === 'unassigned' ? 'no rep assigned' : o.sales_person + ' (not in the race)';
	}

	function sales_table(d) {
		const word = doc_word(d);
		let h = '<div class="sr-panel"><div class="sr-panel-head"><h3>Sales race</h3><span class="sr-meta">Ranked by sales. Target to date is the period target × day ' +
			d.day + ' of ' + d.days + '</span></div><div class="sr-scroll"><table class="sr-table"><thead><tr>' +
			'<th class="c-rank">#</th><th>Rep</th><th class="num t-sales">Sales</th><th class="num">Target</th><th class="num">% of target</th>' +
			'<th class="num">Against target to date</th><th class="num">Last 7 days</th><th class="num">' + word.charAt(0).toUpperCase() + word.slice(1) + '</th></tr></thead><tbody>';
		d.reps.forEach((r, i) => {
			const gap = r.sold - r.target_amount * d.pace;
			h += '<tr data-drill="' + esc(r.sales_person) + '" tabindex="0"><td class="c-rank">' + (i + 1) + '</td><td>' + esc(r.sales_person) + '</td>' +
				cell(r.sold, 't-sales') + cell(r.target_amount) +
				'<td class="num">' + pct(r.sold, r.target_amount) + '</td>' +
				(r.target_amount > 0 ? '<td class="num ' + sign_cls(gap) + '">' + signed(gap) + '</td>' : '<td class="num sr-zero">—</td>') +
				cell(r.week) + '<td class="num">' + (r.docs.length || '<span class="sr-zero">—</span>') + '</td></tr>';
		});
		d.outside.forEach(o => {
			h += '<tr class="is-outside" data-drill="' + esc(o.sales_person) + '" tabindex="0"><td class="c-rank"></td><td>' +
				esc(o.kind === 'unassigned' ? 'No rep assigned' : o.sales_person + ' (not in the race)') + '</td>' +
				cell(o.sold, 't-sales') + '<td class="num sr-zero">—</td><td class="num sr-zero">—</td><td class="num sr-zero">—</td>' +
				cell(o.week) + '<td class="num">' + (o.docs.length || '—') + '</td></tr>';
		});
		const gap = d.sold - d.target_amount * d.pace;
		const week = d.reps.concat(d.outside).reduce((a, r) => a + r.week, 0);
		h += '</tbody><tfoot><tr><td class="c-rank"></td><td>Total</td><td class="num t-sales">' + money(d.sold) + '</td><td class="num">' + money(d.target_amount) +
			'</td><td class="num">' + pct(d.sold, d.target_amount) + '</td><td class="num ' + sign_cls(gap) + '">' + (d.target_amount > 0 ? signed(gap) : '—') +
			'</td><td class="num">' + money(week) + '</td><td class="num">' + d.book_docs + '</td></tr></tfoot></table></div>';
		const parts = ['reps ' + money(d.sold_reps)].concat(d.outside.map(o => outside_label(o) + ' ' + money(o.sold)));
		const ok = Math.abs(d.sold - d.book_total) < 1;
		const what = d.book_docs + ' ' + (d.basis === 'Sales Order' ? 'Sales Orders' : 'Sales Invoices') + ' to outside customers, ' + range(d);
		const sum = parts.length > 1 ? esc(parts.join(' + ')) + ' = ' + money(d.sold) : 'the reps add up to ' + money(d.sold);
		h += ok ? tie(true, 'Ties out: ' + sum + ', the net total of ' + esc(what))
			: tie(false, 'Does not tie: reps and unassigned add up to ' + money(d.sold) + ' but the ' + esc(what) + ' total ' + money(d.book_total));
		return h + '</div>';
	}

	function cash_table(d) {
		const p = d.payments;
		let h = '<div class="sr-panel"><div class="sr-panel-head"><h3>Collections race</h3><span class="sr-meta">Ranked by cash collected. Click a rep to see their payments below</span></div>' +
			'<div class="sr-scroll"><table class="sr-table"><thead><tr><th class="c-rank">#</th><th>Rep</th><th class="num t-cash">Collected</th>' +
			'<th class="num t-sales">Due in period</th><th class="num">% of due collected</th><th class="num t-open">Still open from period</th>' +
			'<th class="num t-open">Overdue from earlier</th><th class="num">Payments</th></tr></thead><tbody>';
		let rank = 0;
		p.by_rep.forEach(r => {
			const rep = r.kind === 'rep';
			const label = r.kind === 'unassigned' ? 'No rep assigned' : rep ? r.sales_person : r.sales_person + ' (not in the race)';
			h += '<tr class="' + (rep ? '' : 'is-outside') + '" data-cash="' + esc(r.sales_person) + '" tabindex="0"><td class="c-rank">' + (rep ? ++rank : '') + '</td><td>' + esc(label) + '</td>' +
				cell(r.collected, 't-cash') + cell(r.due, 't-sales') + '<td class="num">' + pct(r.collected_due, r.due) + '</td>' +
				cell(r.open, 't-open') + cell(r.older, 't-open') + '<td class="num">' + (r.payments || '<span class="sr-zero">—</span>') + '</td></tr>';
		});
		h += '</tbody><tfoot><tr><td class="c-rank"></td><td>Total</td><td class="num t-cash">' + money(p.total) + '</td><td class="num t-sales">' + money(p.due) +
			'</td><td class="num">' + pct(p.collected_due, p.due) + '</td><td class="num t-open">' + money(p.open) + '</td><td class="num t-open">' + money(p.older) +
			'</td><td class="num">' + p.count + '</td></tr></tfoot></table></div>';
		const reps = p.by_rep.filter(r => r.kind === 'rep').reduce((a, r) => a + r.collected, 0);
		const parts = ['reps ' + money(reps)].concat(p.by_rep.filter(r => r.kind !== 'rep' && round(r.collected)).map(r => outside_label(r) + ' ' + money(r.collected)));
		const sum = p.by_rep.reduce((a, r) => a + r.collected, 0);
		const ok = Math.abs(sum - p.total) < 1;
		const added = parts.length > 1 ? esc(parts.join(' + ')) + ' = ' + money(sum) : 'the reps add up to ' + money(sum);
		let text = (ok ? 'Ties out: ' : 'Does not tie: ') + added + (ok ? ', the part of ' : ' against ' + money(p.total) + ' in ') +
			p.count + ' Payment Entr' + (p.count === 1 ? 'y' : 'ies') + ' received ' + esc(range(d)) + ' that is allocated to Sales Invoices';
		if (round(p.unallocated)) text += '. ' + money(p.unallocated) + ' received but not yet allocated to an invoice is not counted';
		return h + tie(ok, text) + '</div>';
	}

	function mix_table(d) {
		const used = d.lines.filter(l => round(d.team[l.key]) !== 0);
		const unused = d.lines.filter(l => round(d.team[l.key]) === 0);
		const planned = d.lines.some(l => l.plan > 0);
		let h = '<div class="sr-panel"><div class="sr-panel-head"><h3>Sales by product line</h3><span class="sr-meta">' +
			(unused.length ? 'No sales this period in ' + esc(unused.map(l => l.label).join(', ')) : 'Every product line sold this period') + '</span></div>';
		if (!used.length) return h + '<div class="sr-empty">No sales in this period</div></div>';
		h += '<div class="sr-scroll"><table class="sr-table"><thead><tr><th>Rep</th>' + used.map(l => '<th class="num">' + esc(l.label) + '</th>').join('') +
			'<th class="num t-sales">Total</th></tr></thead><tbody>';
		d.reps.concat(d.outside).forEach(r => {
			const name = r.kind === 'rep' ? r.sales_person : r.kind === 'unassigned' ? 'No rep assigned' : r.sales_person + ' (not in the race)';
			h += '<tr class="' + (r.kind === 'rep' ? '' : 'is-outside') + '"><td>' + esc(name) + '</td>' + used.map(l => cell(r.lines[l.key].sold)).join('') + cell(r.sold, 't-sales') + '</tr>';
		});
		h += '</tbody><tfoot>';
		if (planned) {
			h += '<tr class="is-plan"><td>Plan</td>' + used.map(l => cell(l.plan)).join('') + cell(used.reduce((a, l) => a + l.plan, 0), 't-sales') + '</tr>';
		}
		h += '<tr><td>Total</td>' + used.map(l => '<td class="num">' + money(d.team[l.key]) + '</td>').join('') + '<td class="num t-sales">' + money(d.sold) + '</td></tr>';
		return h + '</tfoot></table></div></div>';
	}

	function payments(d) {
		const p = d.payments, rep = state.rep;
		const rows = rep ? p.rows.filter(x => x.split[rep] !== undefined) : p.rows;
		const share = x => (rep ? x.split[rep] : x.amount);
		const total = rows.reduce((a, x) => a + share(x), 0);
		let h = '<div class="sr-panel sr-payments"><div class="sr-panel-head"><h3>Payments received</h3><span class="sr-meta">' +
			(rep ? 'Showing ' + esc(rep === 'No rep assigned' ? 'payments with no rep' : rep + "'s share") + ', ' + rows.length + ' payment' + (rows.length === 1 ? '' : 's') + ', ' + money(total) +
				' <button type="button" class="sr-link sr-clear-rep">Show all</button>'
				: p.count + ' payment' + (p.count === 1 ? '' : 's') + ', ' + money(p.total) + ' allocated to Sales Invoices') + '</span></div>' +
			'<div class="sr-scroll"><table class="sr-table sr-pay"><thead><tr><th>Date</th><th>Payment</th><th>Customer</th><th>Rep</th><th>Mode</th><th>Ref no</th>' +
			'<th>Against</th><th class="num t-cash">' + (rep ? 'Share' : 'Amount') + '</th></tr></thead><tbody>';
		if (!rows.length) h += '<tr><td colspan="8" class="sr-zero">No payments in this period</td></tr>';
		rows.forEach(x => {
			const against = x.against.map(a => '<span class="sr-nowrap"><a href="/app/' + frappe.router.slug(a.doctype) + '/' + encodeURIComponent(a.name) + '">' + esc(a.name) +
				'</a> <span class="sr-zero">' + money(a.amount) + '</span></span>');
			if (round(x.unallocated)) against.push('<span class="sr-zero">Unallocated ' + money(x.unallocated) + '</span>');
			const amt = share(x);
			h += '<tr><td class="num-date">' + esc(day_fmt(x.date)) + '</td><td><a href="/app/payment-entry/' + encodeURIComponent(x.name) + '">' + esc(x.name) + '</a>' +
				(d.company ? '' : '<div class="sr-sub">' + esc(x.company) + '</div>') + '</td><td>' + esc(x.customer) + '</td><td>' + esc(x.reps.join(', ')) +
				'</td><td>' + esc(x.mode || '') + '</td><td>' + esc(x.ref_no || '') + '</td><td>' + (against.join('<br>') || '—') + '</td><td class="num t-cash">' + money(amt) +
				(rep && Math.abs(amt - x.amount) >= 0.5 ? '<div class="sr-sub">of ' + money(x.amount) + '</div>' : '') +
				(!rep && Math.abs(x.received - x.amount) >= 0.5 ? '<div class="sr-sub">received ' + money(x.received) + '</div>' : '') + '</td></tr>';
		});
		h += '</tbody>';
		if (rows.length) h += '<tfoot><tr><td colspan="7">Total</td><td class="num t-cash">' + money(total) + '</td></tr></tfoot>';
		return h + '</table></div></div>';
	}

	function method(d) {
		const so = d.basis === 'Sales Order';
		const items = [
			['Sales', so ? 'Submitted Sales Orders dated in the period, net amount before tax.'
				: 'Submitted Sales Invoices dated in the period, net amount before tax. Credit notes count as negative sales on the day they are posted.'],
			['Left out', 'Sales to and payments from our own companies: ' + esc(d.excluded_customers.join(', ')) + '.'],
			['Who gets credit', 'The Sales Team on the document. If it has none, the customer\'s Sales Team. If neither has one, the sale shows as No rep assigned. Shared sales are split by the allocation %.'],
			['Target', 'Each rep\'s Sales Person target, spread over the year by its Monthly Distribution and prorated by day for part months. Target to date is the target × day ' + d.day + ' of ' + d.days + '.'],
			['Collected', 'Submitted Payment Entries received in the period, the part allocated to Sales Invoices, credited to the rep of each invoice. Unallocated payments are listed but not counted.'],
			['Due in period', 'Invoices with a due date inside the period: what was still owed on them when the period started, or the full amount for invoices raised during it, less credit notes. % of due collected is the cash received against these invoices divided by that amount. Anything not collected or still open was cleared by credit notes or journal entries.'],
			['Still open and overdue', 'What is owed on those invoices at the period end, from the payment ledger. Overdue from earlier is the same for invoices due before the period started. The Overdue figure at the top is everything due by ' + day_fmt(d.as_of) + ' and still unpaid.']
		];
		return '<div class="sr-panel"><div class="sr-panel-head"><h3>How these numbers are built</h3></div><dl class="sr-method">' +
			items.map(i => '<dt>' + i[0] + '</dt><dd>' + i[1] + '</dd>').join('') + '</dl></div>';
	}

	function drill(name) {
		const d = state.data;
		const r = d.reps.concat(d.outside).find(x => x.sales_person === name);
		if (!r) return;
		const word = doc_word(d), route = doc_route(d);
		const total = r.docs.reduce((a, x) => a + x.amount, 0);
		let h = '<div class="sr-scope"><p class="sr-dlg-meta">' + r.docs.length + ' ' + word + ', ' + esc(range(d)) + '. Shared ' + word + ' show this rep\'s share</p>' +
			'<div class="sr-scroll"><table class="sr-table"><thead><tr><th>Date</th><th>' + esc(d.basis) + '</th><th>Customer</th><th class="num t-sales">Amount</th></tr></thead><tbody>';
		if (!r.docs.length) h += '<tr><td colspan="4" class="sr-zero">No ' + word + ' in this period</td></tr>';
		r.docs.forEach(x => {
			h += '<tr><td>' + esc(day_fmt(x.date)) + '</td><td><a href="' + route + encodeURIComponent(x.name) + '">' + esc(x.name) + '</a></td><td>' +
				esc(x.customer) + '</td><td class="num t-sales ' + (round(x.amount) < 0 ? 'sr-neg' : '') + '">' + money(x.amount) + '</td></tr>';
		});
		h += '</tbody><tfoot><tr><td colspan="3">Total</td><td class="num t-sales">' + money(total) + '</td></tr></tfoot></table></div></div>';
		const dlg = new frappe.ui.Dialog({
			title: (r.kind === 'unassigned' ? 'No rep assigned' : name) + ' · ' + money(r.sold) + ' in sales',
			size: 'large',
			fields: [{ fieldtype: 'HTML', fieldname: 'body' }]
		});
		dlg.fields_dict.body.$wrapper.html(h);
		dlg.$wrapper.on('click', 'a[href^="/app/"]', () => dlg.hide());
		dlg.show();
	}

	function tip_html(r) {
		const c = r.c || { collected: 0, due: 0, collected_due: 0 };
		const sales_note = r.kind === 'rep' && r.target > 0 ? pct(r.sold, r.target) + ' of ' + money(r.target) : '';
		const cash_note = c.due > 0 ? pct(c.collected_due, c.due) + ' of ' + money(c.due) + ' due' : '';
		return '<b>' + esc(r.name) + '</b>' +
			'<div class="sr-tip-row"><span><i class="is-sales"></i>Sales</span><span>' + money(r.sold) + '</span></div>' +
			(sales_note ? '<div class="sr-tip-row m"><span>Target</span><span>' + sales_note + '</span></div>' : '') +
			'<div class="sr-tip-row"><span><i class="is-cash"></i>Collected</span><span>' + money(c.collected) + '</span></div>' +
			(cash_note ? '<div class="sr-tip-row m"><span>Due in period</span><span>' + cash_note + '</span></div>' : '');
	}
	function place_tip(e) {
		const w = $tip.outerWidth(), h = $tip.outerHeight();
		let x = e.clientX + 16, y = e.clientY + 16;
		if (x + w > window.innerWidth - 8) x = e.clientX - w - 16;
		if (y + h > window.innerHeight - 8) y = e.clientY - h - 16;
		$tip.css({ left: x, top: y });
	}
	const hide_tip = () => $tip.removeClass('is-on');

	$body.on('mouseenter', '.sr-fly-row', function (e) {
		const r = state.fly[+this.dataset.fly];
		if (!r) return;
		$tip.html(tip_html(r)).addClass('is-on');
		place_tip(e);
	});
	$body.on('mousemove', '.sr-fly-row', place_tip);
	$body.on('mouseleave', '.sr-fly-row', hide_tip);

	$body.on('click', '[data-drill]', function () { hide_tip(); drill(this.dataset.drill); });
	$body.on('click', '[data-cash]', function () {
		state.rep = this.dataset.cash;
		$body.find('.sr-payments').replaceWith(payments(state.data));
		const el = $body.find('.sr-payments').get(0);
		if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
	});
	$body.on('click', '.sr-clear-rep', () => {
		state.rep = null;
		$body.find('.sr-payments').replaceWith(payments(state.data));
	});
	$body.on('keydown', '[data-drill], [data-cash]', function (e) {
		if (e.key !== 'Enter' && e.key !== ' ') return;
		e.preventDefault();
		$(this).trigger('click');
	});
	$(wrapper).on('hide', hide_tip);

	load();
};
