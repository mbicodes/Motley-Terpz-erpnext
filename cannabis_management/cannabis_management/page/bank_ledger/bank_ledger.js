// Copyright (c) 2026, alltechvirtual.com and contributors
// Bank Ledger: balances, transfers and pending payments, after the approved "Bank Ledger" design.
// The server (bank_ledger.py) checks every rule again and posts standard ERPNext documents.
(function () {
const M = 'cannabis_management.cannabis_management.page.bank_ledger.bank_ledger.';
const SHORT = { 'Master Touch Manufacturing': 'Master Touch Mfg' };
const TAB = { 'TSBC Ranch': 'TSBC', 'Motley Terpz': 'Motley' };
const ROUTES = [['7008', '1115'], ['7008', '0521'], ['7008', '6502'], ['6502', '0521']];
const ROWS = 14, PEND = 7;

const esc = v => frappe.utils.escape_html(v == null ? '' : String(v));
const cents = n => Math.round(n * 100) / 100;
const num = s => cents(parseFloat(String(s).replace(/[$,\s]/g, '')) || 0);
const usd = v => (v < -0.004 ? '-$' : '$') + Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const co = c => SHORT[c] || c;
const MON = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ');
const uuid = () => (window.crypto && crypto.randomUUID) ? crypto.randomUUID()
	: 'b' + Date.now().toString(36) + Math.random().toString(36).slice(2, 12);
const opts = (list, val) => list.map(([v, l]) => `<option value="${esc(v)}"${v === val ? ' selected' : ''}>${esc(l)}</option>`).join('');

frappe.pages['bank-ledger'].on_page_load = function (wrapper) {
	frappe.ui.make_app_page({ parent: wrapper, title: __('Bank Ledger'), single_column: true });
	$(wrapper).addClass('mg-glass-page');
	wrapper.bank_ledger = new BankLedger(wrapper);
};
frappe.pages['bank-ledger'].on_page_show = function (wrapper) {
	const b = wrapper.bank_ledger;
	if (b && b.d) b.load();
};

class BankLedger {
	constructor(wrapper) {
		this.s = { co: '', bank: '', from: '7008', to: '1115', amt: '', book: '', date: '', note: '', q: '', type: '', period: 'month',
			limit: ROWS, tab: 'pay', pq: '', plimit: PEND, open: '', payBank: '', payAmt: '', busy: false };
		this.$m = $(wrapper).find('.layout-main-section');
		this.$m.html(`<div class="bkl" data-mg-native><div class="bkl-in"><p class="bkl-mut">${__('Loading…')}</p></div></div>`);
		this.$r = this.$m.find('.bkl');
		this.bind();
		this.load();
	}

	load() {
		return frappe.call(M + 'get_data').then(r => {
			const first = !this.d;
			this.d = r.message;
			this.nums = [...new Set(this.d.banks.map(b => b.bank))];
			this.bank_cos = [...new Set(this.d.banks.map(b => b.company))]
				.sort((a, b) => (b === this.d.bank_owner) - (a === this.d.bank_owner) || a.localeCompare(b));
			if (first) {
				const s = this.s;
				s.date = this.d.today;
				s.book = this.bank_cos[0] || '';
				s.payBank = this.nums[0] || '';
				if (!this.nums.includes(s.from)) s.from = this.nums[0] || '';
				if (!this.nums.includes(s.to)) s.to = this.nums[1] || '';
				this.shell();
			}
			this.render();
		}, () => { if (!this.d) this.$r.find('.bkl-in').html(`<p class="bkl-mut">${__('Reload the page and try again.')}</p>`); });
	}

	// ── figures ────────────────────────────────────────────────────────────
	has(bank, company) { return this.d.banks.some(b => b.bank === bank && b.company === company); }
	bal(bank, company) {
		return cents(this.d.banks.reduce((t, b) => t + ((!bank || b.bank === bank) && (!company || b.company === company) ? b.balance : 0), 0));
	}
	since() {
		const t = this.d.today, d = new Date(t + 'T12:00:00');
		if (this.s.period === 'month') return t.slice(0, 8) + '01';
		if (this.s.period === '30') { d.setDate(d.getDate() - 30); return d.toISOString().slice(0, 10); }
		if (this.s.period === 'quarter') return t.slice(0, 5) + String(Math.floor(d.getMonth() / 3) * 3 + 1).padStart(2, '0') + '-01';
		return t.slice(0, 5) + '01-01';
	}
	day(s) {
		if (!s) return '';
		const p = s.split('-');
		return +p[2] + ' ' + MON[p[1] - 1] + (p[0] === this.d.today.slice(0, 4) ? '' : ' ' + p[0]);
	}
	late(s) { return Math.round((new Date(this.d.today) - new Date(s)) / 864e5); }
	ledger() {
		const s = this.s, since = this.since(), q = s.q.trim().toLowerCase(), per = [];
		let run = this.bal(s.bank, s.co);
		for (const r of this.d.rows) {
			if (s.co && r.company !== s.co || s.bank && r.bank !== s.bank) continue;
			if (r.date < since) break;
			per.push([r, run]);
			run = cents(run - r.in + r.out);
		}
		const hit = per.filter(([r]) => (!s.type || r.type === s.type) && (!q || [r.no, r.detail, r.note].join(' ').toLowerCase().includes(q)));
		return { hit, opening: run, since };
	}
	// companies without a bank of their own sit with the bank owner
	in_co(c) { const s = this.s; return !s.co || c === s.co || (s.co === this.d.bank_owner && !this.bank_cos.includes(c)); }
	pending(tab) { return this.d[tab].filter(r => this.in_co(r.company) && (tab !== 'draft' || !this.s.bank || r.bank === this.s.bank)); }
	open_row() { return this.pending(this.s.tab).find(r => r.no === this.s.open); }

	// ── markup ─────────────────────────────────────────────────────────────
	shell() {
		const s = this.s, banks = this.nums.map(b => [b, 'Blue Sky ' + b]);
		const sel = (k, list, label) => `<select class="bkl-f" data-k="${k}"${label ? ` aria-label="${label}"` : ''}>${opts(list, s[k])}</select>`;
		this.$r.html(`<div class="bkl-in">
		<header class="bkl-head"><div><h1>${__('Bank Ledger')}</h1><p>${__('All banks, transfers and pending payments in one place')}</p></div>
			<div class="bkl-row"><div class="bkl-seg" role="group" aria-label="${__('Company')}" data-p="cos"></div>
			<button class="bkl-b" data-a="refresh">${__('Refresh')}</button><button class="bkl-b" data-a="csv">${__('Export CSV')}</button></div></header>
		<div class="bkl-cards" data-p="cards"></div>
		<section class="bkl-card bkl-tr" aria-label="${__('Transfer between banks')}">
			<div class="bkl-row"><h2>${__('Transfer between banks')}</h2><span class="bkl-row" data-p="routes"></span></div>
			<div class="bkl-form">
				<label>${__('From')}${sel('from', banks)}</label>
				<button class="bkl-b bkl-swap" data-a="swap" aria-label="${__('Swap banks')}"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 8h15M15 4l4 4-4 4M20 16H5M9 12l-4 4 4 4"/></svg></button>
				<label>${__('To')}${sel('to', banks)}</label>
				<label>${__('Amount (USD)')}<input class="bkl-f" data-k="amt" inputmode="decimal" placeholder="0.00" autocomplete="off"></label>
				<label>${__('Company')}${sel('book', this.bank_cos.map(c => [c, co(c)]))}</label>
				<label>${__('Date')}<input class="bkl-f" type="date" data-k="date" value="${esc(s.date)}"></label>
				<label class="w2">${__('Note (optional)')}<input class="bkl-f" data-k="note" maxlength="500" autocomplete="off"></label>
				<button class="bkl-b pri" data-a="transfer"></button>
			</div><div class="bkl-hint" role="status" data-p="hint"></div>
		</section>
		<div class="bkl-two">
		<section class="bkl-card flush bkl-led" aria-label="${__('Ledger')}">
			<div class="bkl-top"><div data-p="ltitle"></div><div class="bkl-row">
				<input class="bkl-f" data-k="q" style="width:210px" placeholder="${__('Search name, voucher, note')}" aria-label="${__('Search ledger')}">
				${sel('type', [['', __('All types')], ['Transfer', __('Transfer')], ['Received', __('Received')], ['Paid', __('Paid')], ['Journal', __('Journal')]], __('Type')).replace('<select', '<select style="width:130px"')}
				${sel('period', [['month', __('This month')], ['30', __('Last 30 days')], ['quarter', __('This quarter')], ['year', __('This year')]], __('Period')).replace('<select', '<select style="width:150px"')}
			</div></div>
			<div data-p="ledger"></div>
		</section>
		<section class="bkl-card flush bkl-pend" aria-label="${__('Pending payments')}">
			<div class="bkl-ptop"><h2>${__('Pending payments')}</h2><div class="bkl-seg three" role="group" aria-label="${__('Pending type')}" data-p="tabs"></div>
			<div class="bkl-ptot" data-p="ptot"></div>
			<input class="bkl-f" data-k="pq" placeholder="${__('Search name or invoice')}" aria-label="${__('Search pending payments')}"></div>
			<div data-p="pend"></div>
		</section></div></div><div data-p="toast"></div>`);
	}

	$p(k) { return this.$r.find(`[data-p="${k}"]`); }
	seg(list, cur, act) {
		return list.map(([v, l]) => `<button data-a="${act}" data-v="${esc(v)}" aria-pressed="${v === cur}">${esc(l)}</button>`).join('');
	}

	render() { this.r_top(); this.r_transfer(); this.r_ledger(); this.r_pending(); }

	r_top() {
		const s = this.s;
		this.$p('cos').html(this.seg([['', __('All companies')]].concat(this.bank_cos.map(c => [c, TAB[c] || c])), s.co, 'co'));
		const banks = this.nums.filter(b => !s.co || this.has(b, s.co));
		const card = (bank, name, last) => {
			const v = this.bal(bank, s.co);
			const split = this.bank_cos.filter(c => (!s.co || c === s.co) && (bank ? this.has(bank, c) : true));
			return `<button class="bkl-bank" data-a="bank" data-v="${bank}" aria-pressed="${s.bank === bank}"><span class="l1"><span>${esc(name)}</span><small>${esc(last)}</small></span>
				<strong class="${v < 0 ? 'neg' : ''}">${usd(v)}</strong><span class="sp">${split.map(c => `<span><span>${esc(co(c))}</span><span>${usd(this.bal(bank, c))}</span></span>`).join('')}</span></button>`;
		};
		this.$p('cards').html(card('', __('All banks'), banks.length === 1 ? __('1 bank') : __('{0} banks', [banks.length]))
			+ banks.map(b => {
				const last = this.d.banks.filter(x => x.bank === b && (!s.co || x.company === s.co)).map(x => x.last).sort().pop();
				return card(b, 'Blue Sky ' + b, last ? __('Last {0}', [this.day(last)]) : __('No entries'));
			}).join(''));
	}

	r_transfer() {
		const s = this.s, amt = num(s.amt), same = s.from === s.to, ok = this.has(s.from, s.book) && this.has(s.to, s.book);
		this.$p('routes').html(ROUTES.filter(r => r.every(b => this.nums.includes(b))).map(([a, b]) =>
			`<button class="bkl-pill" data-a="route" data-v="${a}|${b}" aria-pressed="${s.from === a && s.to === b}">${a} → ${b}</button>`).join(''));
		['from', 'to', 'book'].forEach(k => this.$r.find(`[data-k="${k}"]`).val(s[k]));
		let hint = __('Pick a route, type the amount and press Transfer.'), bad = false;
		if (!this.d.can_transfer) { hint = __('You can view the banks but not post transfers.'); bad = true; }
		else if (same) { hint = __('From and To must be different banks.'); bad = true; }
		else if (!ok) { hint = __('{0} does not have both of these bank accounts. Choose another company.', [co(s.book)]); bad = true; }
		else if (amt > 0) {
			// the balance of the company that owns the money, not of the whole bank
			const f = this.bal(s.from, s.book), t = this.bal(s.to, s.book);
			hint = `${co(s.book)}:  ${__('Bank')} ${s.from}  ${usd(f)} → ${usd(cents(f - amt))}     ${__('Bank')} ${s.to}  ${usd(t)} → ${usd(cents(t + amt))}`;
			if (f - amt < 0) { hint = __('Bank {0} will be overdrawn.', [s.from]) + ' ' + hint; bad = true; }
		}
		this.$p('hint').text(hint).toggleClass('neg', bad);
		this.$r.find('[data-a="transfer"]').text(amt > 0 ? __('Transfer') + ' ' + usd(amt) : __('Transfer'))
			.prop('disabled', s.busy || same || !ok || !(amt > 0) || !s.date || !this.d.can_transfer);
	}

	r_ledger() {
		const s = this.s, { hit, opening, since } = this.ledger();
		const all = s.bank || s.type === 'Transfer', tot = all ? hit : hit.filter(([r]) => r.type !== 'Transfer');
		const sum = k => usd(cents(tot.reduce((a, [r]) => a + r[k], 0)));
		this.$p('ltitle').html(`<h2>${esc(s.bank ? 'Blue Sky ' + s.bank : __('All banks'))} ${__('ledger')}</h2><p>${__('In')} <b class="pos">${sum('in')}</b> &nbsp; ${__('Out')} <b class="neg">${sum('out')}</b> &nbsp; ${hit.length === 1 ? __('1 entry') : __('{0} entries', [hit.length])}${all ? '' : ' · ' + __('totals exclude transfers')}</p>`);
		const rows = hit.slice(0, s.limit).map(([r, b]) => `<tr><td class="nw">${this.day(r.date)}</td><td class="nw"><b>${esc(r.bank)}</b><small>${esc(co(r.company))}</small></td>
			<td><span>${esc(r.type === 'Transfer' ? (r.in ? __('From') : __('To')) + ' ' + r.detail : r.detail)}</span><small><a href="/app/${r.dt === 'Payment Entry' ? 'payment-entry' : frappe.router.slug(r.dt)}/${encodeURIComponent(r.no)}">${esc(r.no)}</a>${r.note ? ' · ' + esc(r.note) : ''}</small></td>
			<td><i class="tg ${r.type}">${__(r.type)}</i></td><td class="n pos">${r.in ? usd(r.in) : ''}</td><td class="n neg">${r.out ? usd(r.out) : ''}</td><td class="n${b < 0 ? ' neg' : ''}">${usd(b)}</td></tr>`).join('');
		const more = hit.length - s.limit;
		this.$p('ledger').html(`<div class="bkl-scroll"><table><thead><tr><th scope="col">${__('Date')}</th><th scope="col">${__('Bank')}</th><th scope="col">${__('Details')}</th><th scope="col">${__('Type')}</th><th scope="col" class="n">${__('Money in')}</th><th scope="col" class="n">${__('Money out')}</th><th scope="col" class="n">${__('Balance')}</th></tr></thead><tbody>${rows}</tbody></table></div>
			${rows ? '' : `<p class="bkl-none">${__('No entries match these filters. Choose a longer period or another bank.')}</p>`}
			<div class="bkl-foot"><span>${__('Opening balance on')} ${this.day(since)}: <b>${usd(opening)}</b></span>${more > 0 ? `<button class="bkl-b" data-a="more">${__('Show {0} more', [Math.min(50, more)])}</button>` : ''}</div>`);
	}

	r_pending() {
		const s = this.s, list = this.pending(s.tab), q = s.pq.trim().toLowerCase(), draft = s.tab === 'draft';
		const found = list.filter(r => !q || (r.no + ' ' + r.who).toLowerCase().includes(q));
		this.$p('tabs').html(this.seg([['pay', __('To pay')], ['get', __('To receive')], ['draft', __('Drafts')]].map(([k, l]) => [k, `${l} (${this.pending(k).length})`]), s.tab, 'tab'));
		this.$p('ptot').html(`<strong>${usd(cents(found.reduce((a, r) => a + r.amount, 0)))}</strong><span>${draft ? __('Not posted yet') : __('{0} overdue', [found.filter(r => this.late(r.due) > 0).length])}</span>`);
		const more = found.length - s.plimit;
		this.$p('pend').html((found.slice(0, s.plimit).map(r => this.pend_row(r, draft)).join('') || `<p class="bkl-none">${__('Nothing pending here.')}</p>`)
			+ (more > 0 ? `<div class="bkl-pmore"><button class="bkl-b" data-a="pmore">${__('Show {0} more', [Math.min(25, more)])}</button></div>` : ''));
		if (s.open) this.r_pay();
	}

	pend_row(r, draft) {
		const s = this.s, open = s.open === r.no, n = this.late(r.due);
		const dt = draft ? 'payment-entry' : s.tab === 'get' ? 'sales-invoice' : 'purchase-invoice';
		const due = draft ? __('Draft since {0}', [this.day(r.due)]) + (r.flag ? ' · ' + r.flag : '')
			: n > 0 ? (n === 1 ? __('1 day overdue') : __('{0} days overdue', [n])) : __('Due {0}', [this.day(r.due)]);
		const act = open ? __('Close') : s.tab === 'get' ? __('Receive') : draft ? __('Post') : __('Pay');
		return `<div class="bkl-item${open ? ' open' : ''}"><div class="ln"><div class="wh"><b>${esc(r.who)}</b><small><a href="/app/${dt}/${encodeURIComponent(r.no)}">${esc(r.no)}</a> · ${esc(co(r.company))}${draft ? ' · ' + __('Bank') + ' ' + esc(r.bank) : ''}</small><small class="due ${draft ? 'warn' : n > 0 ? 'neg' : ''}">${esc(due)}</small></div>
			<strong>${usd(r.amount)}</strong><button class="bkl-b act" data-a="open" data-v="${esc(r.no)}" aria-expanded="${open}">${act}</button></div>
			${open ? `<div class="bkl-form pay">${draft ? '' : `<label>${s.tab === 'get' ? __('Receive into') : __('Pay from')}<select class="bkl-f" data-k="payBank">${opts(this.nums.map(b => [b, 'Blue Sky ' + b]), s.payBank)}</select></label>
			<label>${__('Amount')}<input class="bkl-f" data-k="payAmt" inputmode="decimal" autocomplete="off" value="${esc(s.payAmt)}"></label>`}<button class="bkl-b pri" data-a="pay"></button><div class="bkl-hint" data-p="phint"></div></div>` : ''}</div>`;
	}

	r_pay() {
		const s = this.s, r = this.open_row();
		if (!r) return;
		const draft = s.tab === 'draft', inward = draft ? r.inward : s.tab === 'get';
		const bank = draft ? r.bank : s.payBank, amt = draft ? r.amount : num(s.payAmt);
		const own = this.has(bank, r.company), payer = own ? r.company : this.d.bank_owner;
		const after = cents(this.bal(bank, payer) + (inward ? amt : -amt));
		let hint = '', stop = false, bad = false;
		if (draft && r.blocked) { hint = r.blocked; stop = true; }
		else if (!(own ? (this.d.can_pay) : this.d.can_transfer)) { hint = __('You do not have permission to post this.'); stop = true; }
		else if (!own && !(this.has(bank, payer) && this.d.ic.includes(r.company))) { hint = __('{0} cannot use bank {1}. Choose another bank.', [co(r.company), bank]); stop = true; }
		else if (amt > r.amount) { hint = __('Amount is more than the pending {0}.', [usd(r.amount)]); stop = true; }
		else {
			hint = __('{0}, bank {1} after this: {2}.', [co(payer), bank, usd(after)]);
			if (!inward && after < 0) { hint = __('Bank will be overdrawn.') + ' ' + hint; bad = true; }
			if (!own) hint += ' ' + __('The money moves through {0}, so an intercompany entry is posted in both companies.', [payer]);
			if (draft) hint += ' ' + __('The draft is posted with its own date, {0}.', [this.day(r.due)]);
		}
		this.$p('phint').text(hint).toggleClass('neg', stop || bad);
		this.$r.find('[data-a="pay"]').text((draft ? __('Post') : inward ? __('Receive') : __('Pay')) + ' ' + usd(amt)).prop('disabled', s.busy || stop || !(amt > 0));
	}

	toast(msg, token) {
		clearTimeout(this.tt);
		this.token = token;
		this.$p('toast').html(msg ? `<div class="bkl-toast" role="status"><span>${esc(msg)}</span>${token ? `<button data-a="undo">${__('Undo')}</button>` : ''}<button class="x" data-a="tclose" aria-label="${__('Close message')}">×</button></div>` : '');
		if (msg) this.tt = setTimeout(() => this.toast(''), 60000);
	}

	// ── actions ────────────────────────────────────────────────────────────
	bind() {
		const s = this.s;
		this.$r.on('input change', '[data-k]', e => {
			const k = e.currentTarget.dataset.k, v = e.currentTarget.value;
			if (s[k] === v) return;
			s[k] = v;
			if (['q', 'type', 'period'].includes(k)) { s.limit = ROWS; this.r_ledger(); }
			else if (k === 'pq') { s.plimit = PEND; this.r_pending(); }
			else if (k === 'payBank' || k === 'payAmt') this.r_pay();
			else { this.req = null; this.r_transfer(); }
		});
		this.$r.on('click', '[data-a]', e => {
			const el = e.currentTarget, f = 'on_' + el.dataset.a;
			if (this[f]) this[f](el.dataset.v);
		});
	}
	on_refresh() { this.load(); }
	on_co(v) {
		Object.assign(this.s, { co: v, bank: this.s.bank && v && !this.has(this.s.bank, v) ? '' : this.s.bank, book: v || this.bank_cos[0], limit: ROWS, plimit: PEND, open: '' });
		this.render();
	}
	on_bank(v) { Object.assign(this.s, { bank: v, limit: ROWS, open: '' }); if (v) this.s.payBank = v; this.render(); }
	on_route(v) { [this.s.from, this.s.to] = v.split('|'); this.r_transfer(); }
	on_swap() { [this.s.from, this.s.to] = [this.s.to, this.s.from]; this.r_transfer(); }
	on_more() { this.s.limit += 50; this.r_ledger(); }
	on_pmore() { this.s.plimit += 25; this.r_pending(); }
	on_tab(v) { Object.assign(this.s, { tab: v, open: '', plimit: PEND }); this.r_pending(); }
	on_open(v) {
		const s = this.s;
		s.open = s.open === v ? '' : v;
		const r = this.open_row();
		if (r) {
			s.payAmt = r.amount.toFixed(2);
			// start on a bank this company can really use
			if (s.tab !== 'draft' && !this.has(s.payBank, r.company) && !this.d.ic.includes(r.company))
				s.payBank = (this.d.banks.find(b => b.company === r.company) || {}).bank || s.payBank;
		}
		this.r_pending();
	}
	on_tclose() { this.toast(''); }

	send(method, args, msg, done) {
		const s = this.s;
		if (s.busy) return;
		s.busy = true;
		this.r_transfer(); this.r_pay();
		const free = () => { s.busy = false; if (this.d) { this.r_transfer(); this.r_pay(); } };
		frappe.call({ method: M + method, args, type: 'POST' }).then(r => {
			if (done) done();
			s.busy = false;
			this.toast(msg, (r.message || {}).undo);
			return this.load();
		}, free);
	}
	on_transfer() {
		const s = this.s, amt = num(s.amt);
		const args = { from_bank: s.from, to_bank: s.to, company: s.book, amount: amt, date: s.date, note: s.note, request_id: uuid() };
		this.send('transfer', args, __('{0} moved from {1} to {2}', [usd(amt), s.from, s.to]), () => {
			s.amt = s.note = '';
			this.$r.find('[data-k="amt"],[data-k="note"]').val('');
		});
	}
	on_pay() {
		const s = this.s, r = this.open_row();
		if (!r) return;
		const close = () => { s.open = ''; };
		if (s.tab === 'draft') return this.send('post_draft', { name: r.no }, __('{0} posted', [r.no]), close);
		const amt = num(s.payAmt), inward = s.tab === 'get';
		this.send('pay_invoice', { doctype: inward ? 'Sales Invoice' : 'Purchase Invoice', name: r.no, bank: s.payBank, amount: amt, request_id: uuid() },
			inward ? __('{0} received from {1}', [usd(amt), r.who]) : __('{0} paid to {1}', [usd(amt), r.who]), close);
	}
	on_undo() {
		const token = this.token;
		this.toast('');
		this.send('undo', { token }, __('Entry cancelled'));
	}
	on_csv() {
		// a leading = + - @ in a text cell would run as a formula in Excel
		const cell = x => '"' + (typeof x === 'number' ? x : String(x || '').replace(/^[=+\-@]/, "'$&")).toString().replace(/"/g, '""') + '"';
		const rows = [['Date', 'Bank', 'Company', 'Voucher', 'Type', 'Details', 'Note', 'Money In', 'Money Out', 'Balance']]
			.concat(this.ledger().hit.map(([r, b]) => [r.date, r.bank, r.company, r.no, r.type, r.detail, r.note, r.in, r.out, b]));
		const a = document.createElement('a');
		a.href = URL.createObjectURL(new Blob(['\ufeff' + rows.map(l => l.map(cell).join(',')).join('\n')], { type: 'text/csv' }));
		a.download = `bank-ledger-${this.s.bank || 'all'}-${this.d.today}.csv`;
		a.click();
		setTimeout(() => URL.revokeObjectURL(a.href), 1000);
	}
}
})();
