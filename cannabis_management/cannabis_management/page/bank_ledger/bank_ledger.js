// Copyright (c) 2026, alltechvirtual.com and contributors
// Bank Tracking (route bank-ledger): every bank entry, transfers and pending invoices, in the Cash Tracking look.
// The server (bank_ledger.py) checks every rule again and posts standard ERPNext documents.
(function () {
const M = 'cannabis_management.cannabis_management.page.bank_ledger.bank_ledger.';
const ROWS = 30, MORE = 50;
const BG = '<div class="mg-bg" aria-hidden="true"><i></i></div>'; // the backdrop Cash Tracking has (motley_glass.css)
const LEDGER_F = ['date', 'no', 'bank', 'user', 'type', 'notes', 'company', 'in', 'out'];

const esc = v => frappe.utils.escape_html(v == null ? '' : String(v));
const cents = n => Math.round(n * 100) / 100;
const num = s => cents(parseFloat(String(s).replace(/[$,\s]/g, '')) || 0);
const usd = v => (v < -0.004 ? '-$' : '$') + Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const day = s => s ? s.slice(5) + '-' + s.slice(0, 4) : '';
const uuid = () => (window.crypto && crypto.randomUUID) ? crypto.randomUUID()
	: 'b' + Date.now().toString(36) + Math.random().toString(36).slice(2, 12);
const opts = (list, val) => list.map(([v, l]) => `<option value="${esc(v)}"${v === val ? ' selected' : ''}>${esc(l)}</option>`).join('');
const link = (dt, no) => `<a href="/app/${frappe.router.slug(dt)}/${encodeURIComponent(no)}">${esc(no)}</a>`;
// "250", ">100", "<=50"; a half typed filter such as ">" hides nothing
function amount_hit(v, q) {
	const m = q.replace(/[$,\s]/g, '').match(/^(>=|<=|>|<|=)?(-?\d*\.?\d+)$/);
	if (!m) return /^[<>=]*$/.test(q.trim());
	const n = +m[2];
	return { '>': v > n, '<': v < n, '>=': v >= n, '<=': v <= n }[m[1]] ?? Math.abs(v - n) < 0.005;
}

frappe.pages['bank-ledger'].on_page_load = function (wrapper) {
	frappe.ui.make_app_page({ parent: wrapper, title: __('Bank Tracking'), single_column: true });
	$(wrapper).addClass('mg-glass-page');
	wrapper.bank_tracking = new BankTracking(wrapper);
};
frappe.pages['bank-ledger'].on_page_show = function (wrapper) {
	const b = wrapper.bank_tracking;
	if (b && b.d && !b.s.dlg) b.load();
};

class BankTracking {
	constructor(wrapper) {
		// view: '' = bank entries, else pay / get / draft. dlg: '' | 'move' | an invoice or draft number
		this.s = { view: '', bank: '', co: '', d1: '', d2: '', f: {}, limit: ROWS, dlg: '', from: '7008', to: '1115',
			amt: '', date: '', book: '', note: '', payBank: '', busy: false };
		this.$m = $(wrapper).find('.layout-main-section');
		this.$m.html(`<div class="bkl" data-mg-native><div class="bkl-in">${BG}<p class="bkl-none">${__('Loading…')}</p></div></div>`);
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
			if (!this.d.draft.length && this.s.view === 'draft') this.s.view = '';
			if (first) this.shell();
			this.render();
		}, () => { if (!this.d) this.$r.find('.bkl-in').html(BG + `<p class="bkl-none">${__('Reload the page and try again.')}</p>`); });
	}

	// ── figures ────────────────────────────────────────────────────────────
	has(bank, company) { return this.d.banks.some(b => b.bank === bank && b.company === company); }
	bal(bank, company) {
		return cents(this.d.banks.reduce((t, b) => t + ((!bank || b.bank === bank) && (!company || b.company === company) ? b.balance : 0), 0));
	}
	late(s) { return Math.round((new Date(this.d.today) - new Date(s)) / 864e5); }
	hit(v, k) { const q = (this.s.f[k] || '').trim().toLowerCase(); return !q || String(v).toLowerCase().includes(q); }
	amt_hit(v, k) { const q = (this.s.f[k] || '').trim(); return !q || amount_hit(v, q); }
	in_dates(d) { return (!this.s.d1 || d >= this.s.d1) && (!this.s.d2 || d <= this.s.d2); }
	notes(r) {
		const who = r.type === 'Bank Transfer' ? (r.in ? __('From') : __('To')) + ' ' + r.detail : r.detail;
		return [who, r.note].filter(Boolean).join(' · ');
	}
	// the balance runs over every entry of the chosen bank and business; the filters only hide rows
	ledger() {
		const s = this.s, out = [];
		let run = this.bal(s.bank, s.co);
		for (const r of this.d.rows) {
			if (s.co && r.company !== s.co || s.bank && r.bank !== s.bank) continue;
			const notes = this.notes(r);
			if (this.in_dates(r.date) && this.hit(day(r.date), 'date') && this.hit(r.no, 'no') && this.hit(r.bank, 'bank') && this.hit(r.user, 'user')
				&& this.hit(r.type, 'type') && this.hit(notes, 'notes') && this.hit(r.company, 'company') && this.amt_hit(r.in, 'in') && this.amt_hit(r.out, 'out'))
				out.push({ r, notes, bal: run });
			run = cents(run - r.in + r.out);
		}
		return out;
	}
	// companies without a bank of their own are settled by the bank owner, so they show under it
	in_co(c) { const s = this.s; return !s.co || c === s.co || (s.co === this.d.bank_owner && !this.bank_cos.includes(c)); }
	pending() {
		return this.d[this.s.view].filter(r => this.in_co(r.company) && this.in_dates(r.due) && this.hit(r.no, 'inv') && this.hit(r.who, 'who')
			&& this.hit(r.company, 'company') && this.amt_hit(r.amount, 'amt'));
	}
	// banks an invoice of this company can use: its own, and the bank owner's through intercompany accounts
	pay_banks(company) {
		return this.nums.map(b => ({ b, own: this.has(b, company) }))
			.filter(x => x.own || (this.d.ic.includes(company) && this.has(x.b, this.d.bank_owner)))
			.sort((a, b) => b.own - a.own)
			.map(({ b, own }) => ({ bank: b, own, payer: own ? company : this.d.bank_owner }));
	}
	move_banks(company) { return this.nums.filter(b => this.has(b, company)); }

	// ── markup ─────────────────────────────────────────────────────────────
	shell() {
		this.$r.html(`<div class="bkl-in">${BG}
		<h1>${__('Bank Tracking')}</h1>
		<div class="bkl-head"><div class="bkl-sub" data-p="sub"></div><div class="bkl-acts">
			<button class="bkl-b pri" data-a="move">+ ${__('Bank Transfer')}</button>
			<button class="bkl-b" data-a="csv">↧ ${__('Export CSV')}</button>
			<button class="bkl-b" data-a="refresh">↻ ${__('Refresh')}</button></div></div>
		<div class="bkl-bar">
			<div class="bkl-grp" role="group" aria-label="${__('Bank')}"><span class="lab">${__('Bank')}</span><span data-p="banks"></span></div>
			<label class="bkl-grp"><span class="lab">${__('Business')}</span><select data-k="co">${opts([['', __('All Companies')]].concat(this.bank_cos.map(c => [c, c])), '')}</select></label>
			<label class="bkl-grp"><span class="lab">${__('From')}</span><input type="date" data-k="d1"></label>
			<label class="bkl-grp"><span class="lab">${__('To')}</span><input type="date" data-k="d2"></label>
			<div class="bkl-grp" role="group" aria-label="${__('Pending')}"><span class="lab">${__('Pending')}</span><span data-p="pends"></span></div>
		</div>
		<div class="bkl-cards" data-p="cards"></div>
		<div class="bkl-tbl"><div class="bkl-scroll"><table><thead data-p="head"></thead><tbody data-p="body"></tbody></table></div></div>
		<div data-p="foot"></div></div><div data-p="dlg"></div><div data-p="toast"></div>`);
		if (!this.d.can_transfer) this.$r.find('[data-a="move"]').prop('disabled', true).attr('title', __('You do not have permission to post transfers.'));
	}
	$p(k) { return this.$r.find(`[data-p="${k}"]`); }
	pills(list, cur, act) {
		return list.map(([v, l]) => `<button class="bkl-pill" data-a="${act}" data-v="${esc(v)}" aria-pressed="${v === cur}">${esc(l)}</button>`).join('');
	}
	cell(k, label, money) {
		return `<th><input data-f="${k}" class="${money ? 'n' : ''}" aria-label="${esc(__('Filter {0}', [label]))}" placeholder="${money ? __('e.g. >100') : __('Filter')}" value="${esc(this.s.f[k] || '')}" autocomplete="off"></th>`;
	}

	render() { this.r_top(); this.r_head(); this.r_rows(); if (this.s.dlg) this.r_dlg(); }

	r_top() {
		const s = this.s;
		this.$p('banks').html(this.pills([['', __('All')]].concat(this.nums.map(b => [b, b])), s.view ? null : s.bank, 'bank'));
		this.$p('pends').html(this.pills([['pay', __('To Pay')], ['get', __('To Receive')]].concat(this.d.draft.length ? [['draft', __('Drafts')]] : []), s.view, 'view'));
		this.$p('sub').text({ pay: __('Supplier invoices waiting for payment'), get: __('Customer invoices waiting for payment'),
			draft: __('Bank payments saved as drafts, not posted yet') }[s.view]
			|| (s.bank ? __('Bank {0} — bank entries', [s.bank]) : __('All banks — bank entries (a transfer shows in both banks)')));
	}
	// drawn only when the view changes, so typing in a filter keeps its place
	r_head() {
		const v = this.s.view;
		if (this.head === v) return;
		this.head = v;
		const th = (l, w, n) => `<th scope="col" style="width:${w}%"${n ? ' class="n"' : ''}>${esc(l)}</th>`;
		this.$r.find('.bkl-tbl table').toggleClass('pend', !!v);
		this.$p('head').html(!v
			? `<tr>${th(__('Date'), 8)}${th(__('ID'), 11)}${th(__('Bank'), 6)}${th(__('User'), 8)}${th(__('Type'), 10)}${th(__('Transaction Notes'), 21)}${th(__('Business'), 9)}${th(__('Money In'), 9, 1)}${th(__('Money Out'), 9, 1)}${th(__('Balance'), 9, 1)}</tr>
			<tr class="fl">${LEDGER_F.map(k => this.cell(k, { no: 'ID', company: __('business'), in: __('money in'), out: __('money out') }[k] || __(k), k === 'in' || k === 'out')).join('')}<th></th></tr>`
			: `<tr>${th(v === 'draft' ? __('Date') : __('Due Date'), 10)}${th(v === 'draft' ? 'ID' : __('Invoice'), 18)}${th(v === 'pay' ? __('Supplier') : v === 'get' ? __('Customer') : __('Name'), 24)}${th(__('Business'), 14)}${th(__('Status'), 14)}${th(v === 'draft' ? __('Amount') : __('Pending'), 11, 1)}${th(__('Action'), 9, 1)}</tr>
			<tr class="fl"><th></th>${this.cell('inv', __('invoice'))}${this.cell('who', __('name'))}${this.cell('company', __('business'))}<th></th>${this.cell('amt', __('amount'), 1)}<th></th></tr>`);
	}

	r_rows() {
		const s = this.s, v = s.view, sum = (l, f) => cents(l.reduce((t, x) => t + f(x), 0));
		let list, cards, rows;
		if (!v) {
			list = this.ledger();
			const i = sum(list, x => x.r.in), o = sum(list, x => x.r.out), net = cents(i - o);
			cards = [['in', __('Money In'), usd(i)], ['out', __('Money Out'), usd(o)], [net < 0 ? 'net neg' : 'net', __('Net'), usd(net)], ['count', __('Entries'), list.length]];
			rows = list.slice(0, s.limit).map(({ r, notes, bal }) => `<tr><td class="nw">${day(r.date)}</td><td class="id">${link(r.dt, r.no)}</td><td><i class="tg b${esc(r.bank)}">${esc(r.bank)}</i></td>
				<td>${esc(r.user)}</td><td>${esc(__(r.type))}</td><td><span class="nt" title="${esc(notes)}">${esc(notes)}</span></td><td>${esc(r.company)}</td>
				<td class="n pos">${r.in ? usd(r.in) : ''}</td><td class="n neg">${r.out ? usd(r.out) : ''}</td><td class="n${bal < 0 ? ' neg' : ''}">${usd(bal)}</td></tr>`);
		} else {
			list = this.pending();
			const draft = v === 'draft', od = draft ? [] : list.filter(r => this.late(r.due) > 0), amt = r => r.amount;
			cards = draft ? [['in', __('To Receive'), usd(sum(list.filter(r => r.inward), amt))], ['out', __('To Pay'), usd(sum(list.filter(r => !r.inward), amt))], ['count', __('Drafts'), list.length]]
				: [v === 'pay' ? ['out', __('To Pay'), usd(sum(list, amt))] : ['in', __('To Receive'), usd(sum(list, amt))], ['warn', __('Overdue'), usd(sum(od, amt))],
					['net', __('Overdue Invoices'), od.length], ['count', __('Invoices'), list.length]];
			const dt = draft ? 'Payment Entry' : v === 'pay' ? 'Purchase Invoice' : 'Sales Invoice', act = draft ? __('Post') : v === 'pay' ? __('Pay') : __('Receive');
			rows = list.slice(0, s.limit).map(r => {
				const n = this.late(r.due), bad = draft ? r.flag || r.blocked : n > 0;
				const st = draft ? (r.blocked ? __('Needs correction') : r.flag || __('Draft, bank {0}', [r.bank])) : n > 0 ? (n === 1 ? __('1 day overdue') : __('{0} days overdue', [n])) : __('Not due yet');
				return `<tr><td class="nw">${day(r.due)}</td><td class="id">${link(dt, r.no)}</td><td>${esc(r.who)}</td><td>${esc(r.company)}</td><td class="st${bad ? ' neg' : ''}">${esc(st)}</td>
					<td class="n big">${usd(r.amount)}</td><td class="n"><button class="bkl-b act" data-a="open" data-v="${esc(r.no)}">${act}</button></td></tr>`;
			});
		}
		this.$p('cards').html(cards.map(([c, l, x]) => `<div class="bkl-card ${c}"><div class="l">${esc(l)}</div><div class="v">${esc(x)}</div></div>`).join(''));
		this.$p('body').html(rows.join(''));
		const more = list.length - s.limit;
		this.$p('foot').html(!list.length ? `<p class="bkl-none">${__('No entries for the selected filters.')}</p>`
			: more > 0 ? `<div class="bkl-more"><button class="bkl-b" data-a="more">${__('Show more ({0})', [more])}</button></div>` : '');
	}

	// ── dialog ─────────────────────────────────────────────────────────────
	row() { const s = this.s; return s.dlg && s.dlg !== 'move' && s.view ? this.d[s.view].find(r => r.no === s.dlg) : null; }
	bank_opts(list, cur) { return opts(list.map(([b, c]) => [b, `Blue Sky ${b}  (${usd(this.bal(b, c))})`]), cur); }

	r_dlg() {
		const s = this.s, move = s.dlg === 'move', r = this.row();
		if (!move && !r) { s.dlg = ''; this.$p('dlg').empty(); return; }
		const draft = s.view === 'draft' && !move, title = move ? __('New Bank Transfer') : draft ? __('Post Draft') : s.view === 'pay' ? __('Pay Supplier') : __('Receive Payment');
		const L = (label, body, wide) => `<label${wide ? ' class="wide"' : ''}>${label}${body}</label>`;
		let form;
		if (move) {
			const banks = this.move_banks(s.book).map(b => [b, s.book]);
			form = `<div class="bkl-form">${L(__('From Bank'), `<select data-k="from">${this.bank_opts(banks, s.from)}</select>`)}${L(__('To Bank'), `<select data-k="to">${this.bank_opts(banks, s.to)}</select>`)}
				${L(__('Amount'), `<input data-k="amt" inputmode="decimal" placeholder="0.00" autocomplete="off" value="${esc(s.amt)}">`)}${L(__('Transaction Date'), `<input type="date" data-k="date" value="${esc(s.date)}">`)}
				${L(__('Business'), `<select data-k="book">${opts(this.bank_cos.filter(c => this.move_banks(c).length > 1).map(c => [c, c]), s.book)}</select>`, 1)}
				${L(__('Transaction Notes'), `<textarea data-k="note" maxlength="500">${esc(s.note)}</textarea>`, 1)}</div>`;
		} else {
			form = `<div class="bkl-inv"><b>${esc(r.who)}</b><div>${esc(r.no)} · ${esc(r.company)} · ${usd(r.amount)} ${draft ? '· ' + __('Bank') + ' ' + esc(r.bank) : __('pending')}</div></div>`
				+ (draft ? '' : `<div class="bkl-form">${L(s.view === 'pay' ? __('Pay From') : __('Receive Into'), `<select data-k="payBank">${this.bank_opts(this.pay_banks(r.company).map(x => [x.bank, x.payer]), s.payBank)}</select>`)}
				${L(__('Amount'), `<input data-k="amt" inputmode="decimal" autocomplete="off" value="${esc(s.amt)}">`)}</div>`);
		}
		this.$p('dlg').html(`<div class="bkl-dlg"><button class="bkl-shade" data-a="close" tabindex="-1" aria-label="${__('Close')}"></button>
			<div class="bkl-box" role="dialog" aria-modal="true" aria-label="${esc(title)}"><div class="bkl-dh"><h2>${esc(title)}</h2><button class="bkl-x" data-a="close" aria-label="${__('Close dialog')}">×</button></div>
			${form}<div class="bkl-hint" role="status" data-p="hint"></div>
			<div class="bkl-df"><button class="bkl-b" data-a="close">${__('Cancel')}</button><button class="bkl-b pri" data-a="submit"></button></div></div></div>`);
		this.r_hint();
	}

	r_hint() {
		const s = this.s, move = s.dlg === 'move', r = this.row();
		if (!move && !r) return;
		const draft = !move && s.view === 'draft', amt = draft ? r.amount : num(s.amt), inward = draft ? r.inward : s.view === 'get';
		let hint = '', bad = false, stop = !(amt > 0);
		if (move) {
			if (s.from === s.to) { hint = __('From Bank and To Bank must be different.'); stop = bad = true; }
			else if (amt > 0) {
				const a = this.bal(s.from, s.book), b = this.bal(s.to, s.book);
				hint = `${s.from}: ${usd(a)} → ${usd(cents(a - amt))}   ${s.to}: ${usd(b)} → ${usd(cents(b + amt))}`;
				if (a - amt < 0) { hint = __('Bank {0} will be overdrawn.', [s.from]) + ' ' + hint; bad = true; }
			} else hint = __('One entry updates both banks.');
			stop = stop || !s.date;
		} else if (draft && r.blocked) { hint = r.blocked; stop = bad = true; }
		else {
			const use = draft ? { bank: r.bank, own: true, payer: r.company } : this.pay_banks(r.company).find(x => x.bank === s.payBank);
			if (!use) { hint = __('{0} has no bank that can be used here.', [r.company]); stop = bad = true; }
			else if (!(use.own ? this.d.can_pay : this.d.can_transfer)) { hint = __('You do not have permission to post this.'); stop = bad = true; }
			else if (amt > r.amount) { hint = __('Only {0} is pending on this invoice.', [usd(r.amount)]); stop = bad = true; }
			else {
				const after = cents(this.bal(use.bank, use.payer) + (inward ? amt : -amt));
				hint = __('Bank {0} after this: {1}.', [use.bank, usd(after)]);
				if (!inward && after < 0) { hint = __('Bank will be overdrawn.') + ' ' + hint; bad = true; }
				if (!use.own) hint += ' ' + __('{0} settles this for {1}, with an intercompany entry.', [use.payer, r.company]);
				if (draft) hint += ' ' + __('It is posted with its own date, {0}, and cannot be undone here.', [day(r.due)]) + (r.flag ? ' ' + r.flag + '.' : '');
			}
		}
		this.$p('hint').text(hint).toggleClass('neg', bad);
		this.$r.find('[data-a="submit"]').text((move ? __('Transfer') : draft ? __('Post') : inward ? __('Receive') : __('Pay')) + (amt > 0 ? ' ' + usd(amt) : ''))
			.prop('disabled', s.busy || stop);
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
		this.$r.on('input change', '[data-f]', e => {
			const k = e.currentTarget.dataset.f, v = e.currentTarget.value;
			if ((s.f[k] || '') === v) return;
			s.f[k] = v; s.limit = ROWS;
			this.r_rows();
		});
		this.$r.on('input change', '[data-k]', e => {
			const k = e.currentTarget.dataset.k, v = e.currentTarget.value;
			if (s[k] === v) return;
			s[k] = v;
			if (['co', 'd1', 'd2'].includes(k)) { s.limit = ROWS; this.r_rows(); }
			else if (k === 'book') { this.fit_banks(); this.r_dlg(); this.$r.find('[data-k="book"]').trigger('focus'); }
			else this.r_hint();
		});
		this.$r.on('click', '[data-a]', e => {
			const el = e.currentTarget, f = 'on_' + el.dataset.a;
			if (this[f]) this[f](el.dataset.v);
		});
		this.$r.on('keydown', '.bkl-dlg', e => {
			if (e.key === 'Escape') { e.stopPropagation(); this.on_close(); }
			if (e.key !== 'Tab') return;
			const all = this.$r.find('.bkl-box').find('button,input,select,textarea').filter(':enabled'), a = all[0], z = all[all.length - 1];
			if (e.shiftKey && document.activeElement === a) { e.preventDefault(); z.focus(); }
			else if (!e.shiftKey && document.activeElement === z) { e.preventDefault(); a.focus(); }
		});
	}
	on_refresh() { this.load().then(() => frappe.show_alert({ message: __('Refreshed'), indicator: 'green' }, 2)); }
	on_bank(v) { Object.assign(this.s, { bank: v, view: '', limit: ROWS }, this.s.view ? { f: {} } : {}); this.render(); }
	on_view(v) { if (this.s.view === v) return; Object.assign(this.s, { view: v, limit: ROWS, f: {} }); this.render(); }
	on_more() { this.s.limit += MORE; this.r_rows(); }
	on_tclose() { this.toast(''); }

	fit_banks() {
		const s = this.s, banks = this.move_banks(s.book);
		if (!banks.includes(s.from)) s.from = banks[0];
		if (!banks.includes(s.to) || s.to === s.from) s.to = banks.find(b => b !== s.from);
	}
	show_dlg(first) {
		// one id per dialog: pressing again after a lost connection cannot post twice
		this.req = uuid();
		this.back = document.activeElement;
		this.r_dlg();
		this.$r.find(`.bkl-box [data-k="${first}"], .bkl-box .bkl-df button`).first().trigger('focus');
	}
	on_move() {
		const s = this.s, able = this.bank_cos.filter(c => this.move_banks(c).length > 1);
		if (!able.length) return frappe.msgprint(__('No business has two banks to transfer between.'));
		const from = s.bank || s.from;
		Object.assign(s, { dlg: 'move', amt: '', note: '', date: this.d.today, from, book: able.includes(s.co) ? s.co : able.find(c => this.has(from, c)) || able[0] });
		this.fit_banks();
		this.show_dlg('amt');
	}
	on_open(v) {
		this.s.dlg = v;
		const r = this.row();
		if (!r) return;
		this.s.amt = r.amount.toFixed(2);
		if (this.s.view !== 'draft') {
			const banks = this.pay_banks(r.company);
			if (!banks.some(x => x.bank === this.s.payBank && x.own)) this.s.payBank = (banks[0] || {}).bank || '';
		}
		this.show_dlg('payBank');
	}
	on_close() {
		if (this.s.busy) return;
		this.s.dlg = '';
		this.$p('dlg').empty();
		if (this.back && document.contains(this.back)) this.back.focus();
	}

	send(method, args, msg) {
		const s = this.s;
		if (s.busy) return;
		s.busy = true;
		this.r_hint();
		frappe.call({ method: M + method, args, type: 'POST' }).then(r => {
			s.busy = false;
			this.on_close();
			this.toast(msg, (r.message || {}).undo);
			return this.load();
		}, () => { s.busy = false; this.r_hint(); });
	}
	on_submit() {
		const s = this.s, amt = num(s.amt), r = this.row();
		if (s.dlg === 'move') return this.send('transfer', { from_bank: s.from, to_bank: s.to, company: s.book, amount: amt, date: s.date, note: s.note, request_id: this.req },
			__('{0} transferred from {1} to {2}', [usd(amt), s.from, s.to]));
		if (!r) return;
		if (s.view === 'draft') return this.send('post_draft', { name: r.no }, __('{0} posted', [r.no]));
		const inward = s.view === 'get';
		this.send('pay_invoice', { doctype: inward ? 'Sales Invoice' : 'Purchase Invoice', name: r.no, bank: s.payBank, amount: amt, request_id: this.req },
			inward ? __('{0} received from {1}', [usd(amt), r.who]) : __('{0} paid to {1}', [usd(amt), r.who]));
	}
	on_undo() {
		const token = this.token;
		this.toast('');
		this.send('undo', { token }, __('Entry cancelled'));
	}
	on_csv() {
		// a leading = + - @ in a text cell would run as a formula in Excel
		const cell = x => '"' + (typeof x === 'number' ? x : String(x || '').replace(/^[=+\-@]/, "'$&")).toString().replace(/"/g, '""') + '"';
		const v = this.s.view, rows = !v
			? [['Date', 'ID', 'Bank', 'User', 'Type', 'Transaction Notes', 'Business', 'Money In', 'Money Out', 'Balance']]
				.concat(this.ledger().map(({ r, notes, bal }) => [day(r.date), r.no, r.bank, r.user, r.type, notes, r.company, r.in, r.out, bal]))
			: [[v === 'draft' ? 'Date' : 'Due Date', v === 'draft' ? 'ID' : 'Invoice', 'Name', 'Business', v === 'draft' ? 'Amount' : 'Pending']]
				.concat(this.pending().map(r => [day(r.due), r.no, r.who, r.company, r.amount]));
		if (rows.length < 2) return frappe.msgprint(__('There are no rows to export.'));
		const a = document.createElement('a');
		a.href = URL.createObjectURL(new Blob(['\ufeff' + rows.map(l => l.map(cell).join(',')).join('\n')], { type: 'text/csv' }));
		a.download = `bank-tracking-${v || this.s.bank || 'all'}-${this.d.today}.csv`;
		a.click();
		setTimeout(() => URL.revokeObjectURL(a.href), 1000);
	}
}
})();
