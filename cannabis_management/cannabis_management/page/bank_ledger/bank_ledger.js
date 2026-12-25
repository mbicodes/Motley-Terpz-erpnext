// Copyright (c) 2026, alltechvirtual.com and contributors
// Bank Tracking (route bank-ledger): hand-typed bank entries, one doctype per bank, in the Cash Tracking look.
(function () {
const M = 'cannabis_management.cannabis_management.page.bank_ledger.bank_ledger.';
const BG = '<div class="mg-bg" aria-hidden="true"><i></i></div>'; // the backdrop Cash Tracking has (motley_glass.css)
const TEXT = { date: r => day(r.date) + ' ' + r.date, name: r => r.name, bank: r => r.bank, user: r => r.user, type: r => r.type,
	notes: r => r.notes, business: r => r.business, sales_order: r => r.sales_order, status: r => r.status };

const STEP = 200; // table rows drawn at a time; the cards and the CSV always use every entry

const OPENING = 'Opening Balance', TRANSFER = 'Inter Bank Transaction';

const esc = v => frappe.utils.escape_html(v == null ? '' : String(v));
const cents = n => Math.round(n * 100) / 100;
const usd = v => (v < -0.004 ? '-$' : '$') + Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const day = s => s ? frappe.datetime.str_to_user(s) : '';
const link = (dt, no) => no ? `<a href="/app/${frappe.router.slug(dt)}/${encodeURIComponent(no)}">${esc(no)}</a>` : '';
// "250", ">100", "<=50"; a half typed filter such as ">" hides nothing
function amount_hit(v, q) {
	const m = q.replace(/[$,\s]/g, '').match(/^(>=|<=|>|<|=)?(-?\d*\.?\d+)$/);
	if (!m) return /^[<>=]*$/.test(q);
	const n = +m[2];
	return { '>': v > n, '<': v < n, '>=': v >= n, '<=': v <= n }[m[1]] ?? Math.abs(v - n) < 0.005;
}

frappe.pages['bank-ledger'].on_page_load = function (wrapper) {
	frappe.ui.make_app_page({ parent: wrapper, title: __('Bank Tracking'), single_column: true });
	$(wrapper).addClass('mg-glass-page');
	wrapper.bank_tracking = new BankTracking(wrapper);
};
frappe.pages['bank-ledger'].on_page_show = function (wrapper) {
	const b = wrapper.bank_tracking, o = frappe.route_options;
	if (o && 'bank' in o) { b.s.bank = o.bank || ''; frappe.route_options = null; }
	b.load();
};

class BankTracking {
	constructor(wrapper) {
		this.s = { bank: '', // '' is the Dashboard
			 user: '', d1: '', d2: '', f: {} };
		this.limit = STEP;
		this.$r = $(`<div class="bkl" data-mg-native><div class="bkl-in">${BG}<p class="bkl-none">${__('Loading…')}</p></div></div>`)
			.appendTo($(wrapper).find('.layout-main-section').empty());
		this.bind();
	}

	load() {
		return frappe.call(M + 'get_entries').then(r => {
			const first = !this.d;
			this.d = r.message;
			this.dt = Object.fromEntries(this.d.banks);
			if (first) this.shell();
			this.render();
		}, () => { if (!this.d) this.$r.find('.bkl-in').html(BG + `<p class="bkl-none">${__('Reload the page and try again.')}</p>`); });
	}

	shell() {
		const th = (l, w, n) => `<th scope="col" style="width:${w}%"${n ? ' class="n"' : ''}>${esc(l)}</th>`;
		const fl = (k, l, n) => `<th><input data-f="${k}" class="${n ? 'n' : ''}" aria-label="${esc(__('Filter {0}', [l]))}" placeholder="${n ? __('e.g. >100') : __('Filter')}" autocomplete="off"></th>`;
		const cols = [['date', __('Date'), 7], ['name', __('ID'), 10], ['bank', __('Bank'), 6], ['user', __('User'), 9], ['type', __('Type'), 10],
			['notes', __('Transaction Notes'), 15], ['business', __('Business'), 9], ['sales_order', __('Sales Order'), 9],
			['money_in', __('Money In'), 8, 1], ['money_out', __('Money Out'), 8, 1], ['status', __('Status'), 7]];
		this.$r.html(`<div class="bkl-in">${BG}
		<h1>${__('Bank Tracking')}</h1>
		<div class="bkl-head"><div class="bkl-sub" data-p="sub"></div><div class="bkl-acts">
			<span class="bkl-new" data-p="new"></span>
			${this.d.can_create ? `<button class="bkl-b pri" data-a="new" data-v="Inter Bank Transaction">+ ${__('Inter Bank Transaction')}</button>` : ''}
			<button class="bkl-b" data-a="csv">↧ ${__('Export CSV')}</button>
			<button class="bkl-b" data-a="refresh">↻ ${__('Refresh')}</button></div></div>
		<div class="bkl-bar">
			<div class="bkl-grp" role="group" aria-label="${__('Bank')}"><span class="lab">${__('Bank')}</span><span data-p="banks"></span></div>
			<label class="bkl-grp" data-list><span class="lab">${__('User')}</span><select data-k="user"></select></label>
			<label class="bkl-grp" data-list><span class="lab">${__('From')}</span><input type="date" data-k="d1"></label>
			<label class="bkl-grp" data-list><span class="lab">${__('To')}</span><input type="date" data-k="d2"></label>
		</div>
		<div class="bkl-cards" data-p="cards"></div>
		<div data-p="dash"></div>
		<div class="bkl-tbl" data-list><div class="bkl-scroll"><table><thead>
			<tr>${cols.map(c => th(c[1], c[2], c[3])).join('')}${th(__('Processed'), 6)}</tr>
			<tr class="fl">${cols.map(c => fl(c[0], c[1], c[3])).join('')}<th><select data-f="processed" aria-label="${__('Filter {0}', [__('Processed')])}">
				<option value="">${__('All')}</option><option value="1">${__('Yes')}</option><option value="0">${__('No')}</option></select></th></tr>
		</thead><tbody data-p="body"></tbody></table></div></div><div data-p="foot"></div></div>`);
	}
	$p(k) { return this.$r.find(`[data-p="${k}"]`); }

	render() {
		const s = this.s, users = [...new Map(this.d.rows.map(r => [r.entered_by, r.user]))].sort((a, b) => a[1].localeCompare(b[1]));
		if (s.user && !users.some(u => u[0] === s.user)) s.user = '';
		this.$r.find('[data-k="user"]').html([['', __('All Users')]].concat(users)
			.map(([v, l]) => `<option value="${esc(v)}"${v === s.user ? ' selected' : ''}>${esc(l)}</option>`).join(''));
		this.$p('banks').html([['', __('Dashboard')]].concat(this.d.banks.map(b => [b[0], b[0]]))
			.map(([v, l]) => `<button class="bkl-pill" data-a="bank" data-v="${v}" aria-pressed="${v === s.bank}">${esc(l)}</button>`).join(''));
		this.$p('new').html(!this.d.can_create ? '' : this.d.banks.filter(b => !s.bank || b[0] === s.bank)
			.map(([b, dt]) => `<button class="bkl-b pri" data-a="new" data-v="${esc(dt)}">+ ${__('Bank {0}', [b])}</button>`).join(''));
		this.$p('sub').text(s.bank ? __('Bank {0} entries', [s.bank]) : __('Summary of all banks'));
		this.$r.find('[data-list]').toggle(!!s.bank);
		if (s.bank) { this.$p('dash').empty(); this.r_rows(); } else this.r_dash();
	}

	cards(list) {
		this.$p('cards').html(list.map(([c, l, x]) => `<div class="bkl-card ${c}"><div class="l">${esc(l)}</div><div class="v">${esc(x)}</div></div>`).join(''));
	}

	// opening + in - out = balance. Transfers between the own banks are kept apart: they only move money, in total they are zero
	r_dash() {
		const blank = () => ({ open: 0, in: 0, out: 0, tin: 0, tout: 0, n: 0, last: '' });
		const banks = Object.fromEntries(this.d.banks.map(b => [b[0], blank()])), months = {}, types = {}, all = blank();
		const bal = x => cents(x.open + x.in - x.out + x.tin - x.tout);
		for (const r of this.d.rows) {
			const m = months[r.date.slice(0, 7)] ??= blank(), tr = r.type === TRANSFER, op = r.type === OPENING;
			for (const x of [banks[r.bank], m, all]) {
				x[op ? 'open' : tr ? 'tin' : 'in'] += op ? r.money_in - r.money_out : r.money_in;
				if (!op) x[tr ? 'tout' : 'out'] += r.money_out;
				x.n++;
				if (r.date > x.last) x.last = r.date;
			}
			if (!tr && !op) { const t = types[r.type] ??= blank(); t.in += r.money_in; t.out += r.money_out; t.n++; }
		}
		const total = bal(all);
		this.cards([[total < 0 ? 'net neg' : 'net', __('Total Balance'), usd(total)], ['count', __('Opening Balance'), usd(cents(all.open))],
			['in', __('Money In'), usd(cents(all.in))], ['out', __('Money Out'), usd(cents(all.out))]]);
		const line = (l, v) => `<div><dt>${esc(l)}</dt><dd>${usd(cents(v))}</dd></div>`;
		const table = (title, cols, rows) => `<section><h2>${esc(title)}</h2><div class="bkl-tbl"><div class="bkl-scroll"><table class="sm"><thead><tr>${
			cols.map((c, i) => `<th scope="col"${i ? ' class="n"' : ''}>${esc(c)}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table></div></div></section>`;
		const td = (v, c = '') => `<td class="n ${c}">${v}</td>`, sign = v => td(usd(v), v < 0 ? 'neg' : '');
		let run = 0;
		const by_month = Object.keys(months).sort().map(k => {
			const m = months[k], net = cents(m.in - m.out);
			run = cents(run + bal(m));
			return `<tr><td class="nw">${esc(moment(k + '-01').format('MMM YYYY'))}</td>${td(usd(cents(m.in)), 'pos')}${td(usd(cents(m.out)), 'neg')}${sign(net)}${sign(run)}</tr>`;
		}).reverse();
		const by_type = Object.entries(types).sort((a, b) => b[1].in + b[1].out - a[1].in - a[1].out)
			.map(([k, t]) => `<tr><td>${esc(__(k))}</td>${td(t.in ? usd(cents(t.in)) : '', 'pos')}${td(t.out ? usd(cents(t.out)) : '', 'neg')}${td(t.n)}</tr>`);
		this.$p('dash').html(`<div class="bkl-banks">${this.d.banks.map(([b]) => {
			const x = banks[b], v = bal(x);
			return `<button class="bkl-bank" data-a="bank" data-v="${b}"><span class="top"><i class="tg b${b}">${b}</i><span>${__('{0} entries', [x.n])}</span></span>
				<span class="v${v < 0 ? ' neg' : ''}">${usd(v)}</span><dl>${line(__('Opening Balance'), x.open)}${line(__('Money In'), x.in)}${line(__('Money Out'), x.out)}${
				line(__('Transfers In'), x.tin)}${line(__('Transfers Out'), x.tout)}</dl><span class="last">${x.last ? __('Last entry {0}', [day(x.last)]) : __('No entries yet')}</span></button>`;
		}).join('')}</div>${this.d.rows.length ? `<div class="bkl-two">${table(__('By month'), [__('Month'), __('Money In'), __('Money Out'), __('Net'), __('Balance')], by_month)}
			${table(__('By transaction type'), [__('Type'), __('Money In'), __('Money Out'), __('Entries')], by_type)}</div>
			<p class="bkl-note">${__('Money In and Money Out do not include opening balances or transfers between these banks.')}</p>` : ''}`);
		this.$p('body').empty();
		this.$p('foot').empty();
	}

	shown() {
		if (!this.s.bank) return this.d.rows; // Export CSV on the Dashboard: every entry
		const s = this.s, f = Object.entries(s.f).map(([k, q]) => [k, q.trim().toLowerCase()]).filter(x => x[1]);
		return this.d.rows.filter(r => r.bank === s.bank && (!s.user || r.entered_by === s.user) && (!s.d1 || r.date >= s.d1) && (!s.d2 || r.date <= s.d2)
			&& f.every(([k, q]) => k === 'processed' ? !!r.processed === (q === '1')
				: TEXT[k] ? String(TEXT[k](r) || '').toLowerCase().includes(q) : amount_hit(r[k], q)));
	}

	r_rows() {
		const list = this.shown(), sum = k => cents(list.reduce((t, r) => t + r[k], 0));
		const i = sum('money_in'), o = sum('money_out'), net = cents(i - o);
		this.cards([['in', __('Money In'), usd(i)], ['out', __('Money Out'), usd(o)], [net < 0 ? 'net neg' : 'net', __('Net'), usd(net)], ['count', __('Entries'), list.length]]);
		this.$p('body').html(this.rows_html(list.slice(0, this.limit)));
		this.r_foot(list);
	}

	rows_html(list) {
		return list.map(r => `<tr><td class="nw">${esc(day(r.date))}</td><td class="id nw">${link(this.dt[r.bank], r.name)}</td><td><i class="tg b${r.bank}">${r.bank}</i></td>
			<td>${esc(r.user)}</td><td>${esc(__(r.type))}</td><td><span class="nt" title="${esc(r.notes)}">${esc(r.notes)}</span></td><td>${esc(r.business)}</td><td class="id">${link('Sales Order', r.sales_order)}</td>
			<td class="n pos">${r.money_in ? usd(r.money_in) : ''}</td><td class="n neg">${r.money_out ? usd(r.money_out) : ''}</td><td><i class="tg ok">${esc(__(r.status))}</i></td>
			<td class="c"><input type="checkbox" data-pr="${esc(r.name)}" aria-label="${esc(__('Processed {0}', [r.name]))}" title="${esc(r.processed ? `${r.processed_by || ''} ${day(r.processed_on)}` : '')}"${r.processed ? ' checked' : ''}${this.d.can_process ? '' : ' disabled'}></td></tr>`).join('');
	}

	r_foot(list) {
		const n = Math.min(this.limit, list.length);
		this.$p('foot').html(!list.length ? `<p class="bkl-none">${__('No bank entries for the selected filters.')}</p>`
			: n === list.length ? '' : `<div class="bkl-more"><span>${__('Showing {0} of {1} entries', [n, list.length])}</span>
				<button class="bkl-b" data-a="more">${__('Show more')}</button></div>`);
	}

	more() {
		const list = this.shown();
		this.$p('body').append(this.rows_html(list.slice(this.limit, this.limit + STEP)));
		this.limit += STEP;
		this.r_foot(list);
	}

	// "change" also fires when the user leaves a box already handled by "input"; redrawing then would lose the click
	filter(o, k, v) {
		if ((o[k] || '') === v) return;
		o[k] = v;
		this.limit = STEP;
		this.r_rows();
	}

	csv() {
		const list = this.shown();
		if (!list.length) return frappe.msgprint(__('There are no rows to export.'));
		const data = [['Date', 'ID', 'Bank', 'User', 'Transaction Type', 'Transaction Notes', 'Business', 'Sales Order', 'Money In', 'Money Out', 'Status', 'Processed', 'Processed By', 'Processed On']];
		for (const r of list) data.push([day(r.date), r.name, r.bank, r.user, r.type, r.notes || '', r.business, r.sales_order || '', r.money_in, r.money_out, r.status,
			r.processed ? 'Yes' : 'No', r.processed_by || '', day(r.processed_on)]);
		frappe.tools.downloadify(data, null, `Bank Tracking - ${this.s.bank || 'All'} - ${frappe.datetime.get_today()}`);
	}

	bind() {
		this.$r.on('click', '[data-a]', e => {
			const { a, v } = e.currentTarget.dataset;
			if (a === 'bank') { this.s.bank = v; this.limit = STEP; this.render(); }
			if (a === 'more') this.more();
			if (a === 'new') frappe.new_doc(v);
			if (a === 'csv') this.csv();
			if (a === 'refresh') this.load();
		}).on('input change', '[data-k]', e => this.filter(this.s, e.target.dataset.k, e.target.value))
			.on('input change', '[data-f]', e => this.filter(this.s.f, e.target.dataset.f, e.target.value))
			.on('change', '[data-pr]', e => {
				const r = this.d.rows.find(x => x.name === e.target.dataset.pr), on = e.target.checked ? 1 : 0;
				e.target.disabled = true;
				frappe.call({ method: M + 'set_processed', type: 'POST', args: { bank: r.bank, name: r.name, processed: on } })
					.then(x => Object.assign(r, x.message)).always(() => this.r_rows());
			});
	}
}
})();
