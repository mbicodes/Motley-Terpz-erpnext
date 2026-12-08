// Production Flow Board: every Master Touch Manufacturing batch (Project) as a card that walks Received -> In Wash /
// At Lab -> Hash Ready -> Pressing -> Completed. Read-only: the server (cannabis_management.production_flow_board)
// builds every number from submitted Stock Ledger Entries and decides each card's column; this file only renders.
// Look: the Sales Operation Board / Wash Plan Board glass kit (public/css/motley_glass.css).
const PFB_M = 'cannabis_management.production_flow_board.';
const PFB_REFRESH_MS = 5 * 60 * 1000;
const PFB_COLS = [
	{ c: '#8e8e93', empty: __('No batch waiting to be sent.') },
	{ c: '#0a84ff', empty: __('Nothing in the wash or at the lab.') },
	{ c: '#ff9f0a', empty: __('No washed batch waiting to press.') },
	{ c: '#af52de', empty: __('Nothing on the press.') },
	{ c: '#34c759', empty: __('No batch completed in this view.') },
];
const PFB_MO = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const PFB_X = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>';

const pfb_esc = v => String(v == null ? '' : v).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const pfb_num = (n, d = 0) => Number(n || 0).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
const pfb_lbs = n => pfb_num(Math.round((n || 0) * 10) / 10, Math.abs(n % 1) > 0.049 ? 1 : 0);
const pfb_g = n => pfb_num(Math.round(n || 0));
const pfb_pct = n => (n ? pfb_num(n, 2) + '%' : '–');
const pfb_date = s => {
	if (!s) return '—';
	const [y, m, d] = String(s).slice(0, 10).split('-').map(Number);
	return d + ' ' + PFB_MO[m - 1] + ' ' + y;
};
const pfb_day = s => {
	// card dates: "23 Nov" this year, "23 Nov 2025" otherwise
	const full = pfb_date(s);
	return String(s || '').slice(0, 4) === String(new Date().getFullYear()) ? full.replace(/ \d{4}$/, '') : full;
};
const pfb_link = (doctype, name, label) => name
	? '<a href="/app/' + frappe.router.slug(doctype) + '/' + encodeURIComponent(name) + '" target="_blank" rel="noopener">' + pfb_esc(label || name) + '</a>'
	: '';
const pfb_short_wh = w => String(w || '').replace(/ - MTM$/, '');

frappe.pages['production-flow-board'].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __('Production Flow Board'), single_column: true });
	$(wrapper).addClass('mg-glass-page production-flow-board-page');
	page.set_secondary_action(__('Refresh'), () => wrapper.pfb && wrapper.pfb.refresh(true), 'refresh');
	page.add_inner_button(__('Wash Plan Board'), () => frappe.set_route('wash-plan-board'));
	page.add_inner_button(__('Press Plan Board'), () => frappe.set_route('press-plan-board'));
	if (frappe.user.has_role(['System Manager', 'Manufacturing Manager'])) {
		page.add_menu_item(__('Board Settings'), () => frappe.set_route('Form', 'Production Flow Board Settings'));
	}
	// the backdrop lives inside the .mg root (z-index 1), like the Toll Processing Board
	const root = $('<div class="mg pfb"><div class="mg-bg" aria-hidden="true"><i></i></div><div class="mg-loading">' + __('Loading…') + '</div></div>').appendTo(page.main);
	wrapper.pfb = new ProductionFlowBoard(root[0], page);
	$(wrapper).on('hide', () => wrapper.pfb && wrapper.pfb.close_drawer());
};

frappe.pages['production-flow-board'].on_page_show = function (wrapper) {
	const b = wrapper.pfb;
	if (!b) return;
	b.place_bar();
	if (b.loaded_at && Date.now() - b.loaded_at > 60000) b.refresh();
};

class ProductionFlowBoard {
	constructor(el, page) {
		this.el = el;
		this.page = page;
		this.data = null;
		this.loaded_at = 0;
		this.filters = { from_date: '', to_date: '', batch_type: '', freezer: '', search: '', show_completed: 0 };
		this.detail = null;
		this.tab = 'strains';
		this.shell();
		this.drawer_shell();
		this.place_bar();
		$(window).on('resize', () => this.place_bar());
		this.refresh();
		setInterval(() => {
			if (this.on_board() && document.visibilityState === 'visible') this.refresh();
		}, PFB_REFRESH_MS);
	}

	on_board() { return frappe.get_route()[0] === 'production-flow-board'; }

	debounce(fn, ms) { clearTimeout(this._t); this._t = setTimeout(fn, ms); }

	// ---------- shell ----------
	shell() {
		this.el.innerHTML = `<div class="mg-bg" aria-hidden="true"><i></i></div>
			<div class="mg-hint pfb-hint">${__('Master Touch Manufacturing batches, from Fresh Frozen received to hash and rosin back. Every number comes from submitted stock entries; cards move on their own.')}</div>
			<div class="mg-bar"><div class="mg-glass" role="toolbar" aria-label="${__('Filters')}">
				<label class="pfb-lbl">${__('Received')}<input class="mg-in pfb-date" type="date" data-f="from_date" aria-label="${__('Received from')}" title="${__('First Fresh Frozen receipt, from')}"></label>
				<label class="pfb-lbl">${__('to')}<input class="mg-in pfb-date" type="date" data-f="to_date" aria-label="${__('Received to')}" title="${__('First Fresh Frozen receipt, to')}"></label>
				<span class="mg-sep"></span>
				<select class="mg-in" data-f="batch_type" aria-label="${__('Batch type')}">
					<option value="">${__('All batch types')}</option><option value="In-house">${__('In-house')}</option><option value="Lab">${__('Lab')}</option>
				</select>
				<span class="mg-sep"></span>
				<select class="mg-in" data-f="freezer" aria-label="${__('Freezer')}"><option value="">${__('All freezers')}</option></select>
				<span class="mg-sep"></span>
				<input class="mg-in pfb-search" type="search" data-f="search" placeholder="${__('Search, e.g. Batch 17')}" aria-label="${__('Search')}">
				<span class="mg-sep"></span>
				<button class="mg-chip" data-done aria-pressed="false" title="${__('Off: Completed shows only batches finished in the last 14 days')}">${__('Show completed')}</button>
			</div><span class="mg-sp"></span><span class="mg-hint pfb-updated" aria-live="polite"></span></div>
			<div class="mg-kpis pfb-kpis"></div>
			<div class="mg-scroll pfb-scroll"><div class="mg-cols pfb-board"></div></div>`;
		const $el = $(this.el);
		$el.on('input change', '[data-f]', e => {
			const t = e.currentTarget;
			if (this.filters[t.dataset.f] === t.value) return;
			this.filters[t.dataset.f] = t.value;
			this.debounce(() => this.refresh(), t.dataset.f === 'search' ? 350 : 0);
		});
		$el.on('click', '[data-done]', e => {
			this.filters.show_completed = this.filters.show_completed ? 0 : 1;
			e.currentTarget.setAttribute('aria-pressed', this.filters.show_completed ? 'true' : 'false');
			this.refresh();
		});
		$el.on('click', '.pfb-card', e => this.open_drawer(e.currentTarget.dataset.id, e.currentTarget));
		$el.on('keydown', '.pfb-card', e => {
			if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); this.open_drawer(e.currentTarget.dataset.id, e.currentTarget); }
		});
	}

	// the filter bar sticks right under the frosted title bar
	place_bar() {
		if (!this.on_board()) return;
		const head = $(this.el).closest('.page-container').find('.page-head').get(0) || document.querySelector('.navbar');
		const stick = head ? Math.max(0, Math.round(head.getBoundingClientRect().bottom)) + 8 : 108;
		this.el.style.setProperty('--mg-stick', stick + 'px');
	}

	async refresh(alert) {
		const seq = (this._seq = (this._seq || 0) + 1);
		try {
			const r = await frappe.call({ method: PFB_M + 'get_board', args: { filters: this.filters } });
			if (seq !== this._seq) return;
			this.data = r.message;
			this.loaded_at = Date.now();
			if (!this.filters.from_date && this.data.filters.from_date) {
				this.filters.from_date = this.data.filters.from_date;
				const inp = this.el.querySelector('[data-f="from_date"]');
				if (inp) inp.value = this.filters.from_date;
			}
			this.render();
			if (this.detail && this.drawer_open()) this.load_detail(this.detail.card.project, true);
			if (alert) frappe.show_alert({ message: __('Board refreshed.'), indicator: 'green' }, 3);
		} catch (e) {
			if (!this.data) this.el.querySelector('.pfb-board').innerHTML = '<div class="mg-empty">' + __('The board could not be loaded.') + '</div>';
		}
	}

	// ---------- board ----------
	render() {
		const d = this.data, k = d.kpis;
		const sel = this.el.querySelector('[data-f="freezer"]');
		const cur = this.filters.freezer;
		const opts = d.freezers.slice();
		if (cur && !opts.includes(cur)) opts.push(cur);
		sel.innerHTML = '<option value="">' + __('All freezers') + '</option>' + opts.map(w =>
			'<option value="' + pfb_esc(w) + '"' + (w === cur ? ' selected' : '') + '>' + pfb_esc(w) + '</option>').join('');

		const kpi = (label, value, sub, cls) => `<div class="mg-kpi ${cls || ''}"><div class="mg-kpi-label">${label}</div><div class="mg-kpi-value">${value}</div><div class="mg-kpi-sub">${sub}</div></div>`;
		let html = kpi(__('FF received'), pfb_lbs(k.ff_received) + ' lbs', __('{0} batches shown', [d.cards.length]))
			+ kpi(__('FF sent'), pfb_lbs(k.ff_sent) + ' lbs', __('wash {0} · lab {1} lbs', [pfb_lbs(k.ff_wash), pfb_lbs(k.ff_lab)]), 'pfb-key')
			+ kpi(__('FF balance'), pfb_lbs(k.ff_balance) + ' lbs', __('not sent yet (freezers, WIP)'))
			+ kpi(__('Hash received'), pfb_g(k.hash_received) + ' g', __('{0} avg hash yield', [pfb_pct(k.hash_yield)]))
			+ kpi(__('Rosin received'), pfb_g(k.rosin_received) + ' g', __('{0} avg rosin yield', [pfb_pct(k.rosin_yield)]));
		if (k.lab_cards) html += kpi(__('Lab return'), pfb_g(k.lab_return) + ' g', __('{0} lab batches', [k.lab_cards]));
		this.el.querySelector('.pfb-kpis').innerHTML = html;

		this.el.querySelector('.pfb-board').innerHTML = d.columns.map(col => {
			const cards = d.cards.filter(c => c.stage === col.stage);
			const cfg = PFB_COLS[col.stage];
			let empty = cfg.empty;
			if (col.stage === 4 && !this.filters.show_completed) empty = __('No batch completed in the last {0} days. Turn on Show completed for older ones.', [d.recent_days]);
			return `<section class="mg-col" style="--mg-stage:${cfg.c}" aria-label="${pfb_esc(__(col.name))}">
				<div class="mg-col-head"><div class="mg-col-title"><span>${__(col.name)}</span><span class="mg-col-count">${col.count}</span></div>
				<div class="mg-col-sub">${pfb_lbs(col.lbs)} lbs ${__('received')}</div></div>
				${cards.length ? cards.map(c => this.card(c)).join('') : `<div class="mg-col-empty">${empty}</div>`}</section>`;
		}).join('');

		const t = new Date(this.loaded_at);
		this.el.querySelector('.pfb-updated').textContent = __('Updated {0}', [t.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })]);
	}

	card(c) {
		const lab = c.type === 'Lab';
		let out = '';
		if (lab) {
			if (c.lab_return > 0) out += `<div class="pfb-out"><span>${__('Lab return')}</span><b>${pfb_g(c.lab_return)} g</b></div>`;
			if (c.at_lab.length) out += c.at_lab.map(w => `<div class="pfb-out"><span>${__('At {0}', [pfb_esc(pfb_short_wh(w.warehouse))])}</span><b>${pfb_lbs(w.lbs)} lbs</b></div>`).join('');
			if (!c.lab_return && c.at_lab.length) out += `<div class="pfb-wait">${__('waiting for lab output')}</div>`;
		} else {
			if (c.hash_received > 0) out += `<div class="pfb-out"><span>${__('Hash')} ${pfb_g(c.hash_received)} g</span><b>${pfb_pct(c.hash_yield)}</b></div>`;
			if (c.hash_pressed > 0) out += `<div class="pfb-out"><span>${__('Rosin')} ${pfb_g(c.rosin_received)} g</span><b>${pfb_pct(c.rosin_yield)}</b></div>`;
		}
		const frz = c.freezers.length
			? `<div class="pfb-frz" title="${__('Where the balance sits')}">${c.freezers.map(f => pfb_esc(f.warehouse) + (c.freezers.length > 1 ? ' · ' + pfb_lbs(f.lbs) : '')).join(', ')}</div>` : '';
		const chips = (c.warnings || []).map(w => `<span class="mg-badge ${w.indexOf('Balance') === 0 ? 'bad' : 'warn'}">${pfb_esc(w)}</span>`);
		if (c.ff_other_out > 0) chips.push(`<span class="mg-badge" title="${__('Received but neither washed, sent to the lab nor still held under this batch (re-graded or moved without the batch tag, sold, or used under another batch).')}">${__('{0} lbs left untagged', [pfb_lbs(c.ff_other_out)])}</span>`);
		if (c.ff_other_out < 0) chips.push(`<span class="mg-badge" title="${__('This batch washed more than it still held: stock of another batch was used under this batch tag.')}">${__('{0} lbs from other stock', [pfb_lbs(-c.ff_other_out)])}</span>`);
		return `<article class="mg-card pfb-card" tabindex="0" role="button" data-id="${pfb_esc(c.project)}" aria-label="${pfb_esc(c.project_name + ', ' + __(c.stage_label))}">
			<div class="pfb-top"><span class="pfb-name">${pfb_esc(c.project_name)}</span><span class="mg-badge ${lab ? 'accent' : 'info'}">${lab ? __('Lab') : __('In-house')}</span></div>
			<div class="pfb-meta">${pfb_esc(c.project)} · ${pfb_day(c.first_receipt)} · ${__('{0} days', [c.days_open])}</div>
			<div class="pfb-trio">
				<div><span>${__('Received')}</span><b>${pfb_lbs(c.ff_received)}</b></div>
				<div><span>${__('Sent')}</span><b>${pfb_lbs(c.ff_sent)}</b></div>
				<div><span>${__('Balance')}</span><b>${pfb_lbs(c.ff_balance)}</b></div>
			</div>
			<div class="pfb-bar" role="img" aria-label="${__('Sent {0}% of received', [pfb_num(c.progress)])}" title="${__('Sent ÷ Received {0}%', [pfb_num(c.progress)])}"><i style="width:${Math.max(0, Math.min(100, c.progress))}%"></i></div>
			<div class="pfb-barlbl"><span>lbs</span><span>${pfb_num(c.progress)}% ${__('sent')}</span></div>
			${out}${frz}${chips.length ? '<div class="pfb-chips">' + chips.join('') + '</div>' : ''}
		</article>`;
	}

	// ---------- drawer ----------
	drawer_shell() {
		$('.pfb-dw').remove();
		this.dw = $(`<div class="pfb-dw" hidden>
			<div class="pfb-scrim"></div>
			<aside class="pfb-drawer mg" role="dialog" aria-modal="true" aria-labelledby="pfb-d-title">
				<header class="pfb-dh"><div><h3 id="pfb-d-title"></h3><div class="pfb-dsub"></div></div>
				<button class="mg-btn icon pfb-dx" aria-label="${__('Close')}">${PFB_X}</button></header>
				<div class="pfb-dbody"></div>
			</aside></div>`).appendTo(document.body)[0];
		const $dw = $(this.dw);
		$dw.on('click', '.pfb-scrim, .pfb-dx', () => this.close_drawer());
		$dw.on('click', '[data-tab]', e => { this.tab = e.currentTarget.dataset.tab; this.render_detail(); });
		$dw.on('click', '[data-act="open"]', () => window.open('/app/project/' + encodeURIComponent(this.detail.card.project), '_blank'));
		$dw.on('click', '[data-act="export"]', () => {
			window.open('/api/method/' + PFB_M + 'export_batch?project=' + encodeURIComponent(this.detail.card.project));
		});
		$dw.on('click', '[data-act="close"]', () => this.close_batch());
		document.addEventListener('keydown', e => {
			if (e.key === 'Escape' && this.drawer_open() && !(window.cur_dialog && cur_dialog.display)) this.close_drawer();
		});
		frappe.router && frappe.router.on && frappe.router.on('change', () => { if (!this.on_board()) this.close_drawer(); });
	}

	drawer_open() { return this.dw && !this.dw.hidden; }

	open_drawer(project, from) {
		this.return_focus = from || null;
		this.tab = 'strains';
		this.detail = null;
		this.dw.querySelector('#pfb-d-title').textContent = project;
		this.dw.querySelector('.pfb-dsub').textContent = '';
		this.dw.querySelector('.pfb-dbody').innerHTML = '<div class="mg-loading">' + __('Loading…') + '</div>';
		this.dw.hidden = false;
		document.body.classList.add('pfb-noscroll');
		requestAnimationFrame(() => this.dw.classList.add('on'));
		this.dw.querySelector('.pfb-dx').focus();
		this.load_detail(project);
	}

	close_drawer() {
		if (!this.drawer_open()) return;
		this.dw.classList.remove('on');
		document.body.classList.remove('pfb-noscroll');
		setTimeout(() => { if (!this.dw.classList.contains('on')) this.dw.hidden = true; }, 220);
		if (this.return_focus && document.body.contains(this.return_focus)) this.return_focus.focus();
	}

	async load_detail(project, quiet) {
		const seq = (this._dseq = (this._dseq || 0) + 1);
		try {
			const r = await frappe.call({ method: PFB_M + 'get_batch_detail', args: { project } });
			if (seq !== this._dseq || !this.drawer_open()) return;
			this.detail = r.message;
			this.render_detail();
		} catch (e) {
			if (!quiet) this.dw.querySelector('.pfb-dbody').innerHTML = '<div class="mg-empty">' + __('This batch could not be loaded.') + '</div>';
		}
	}

	render_detail() {
		const d = this.detail, c = d.card, lab = c.type === 'Lab';
		this.dw.querySelector('#pfb-d-title').textContent = c.project_name;
		this.dw.querySelector('.pfb-dsub').innerHTML = [
			pfb_esc(c.project), lab ? __('Lab') : __('In-house'), '<b>' + pfb_esc(__(c.stage_label)) + '</b>',
			__('first receipt {0}', [pfb_date(c.first_receipt)]), __('last movement {0}', [pfb_date(c.last_move)]),
			c.project_status ? __('Project {0}', [pfb_esc(__(c.project_status))]) : '',
		].filter(Boolean).join(' · ');

		const kpi = (label, value, sub, cls) => `<div class="mg-kpi ${cls || ''}"><div class="mg-kpi-label">${label}</div><div class="mg-kpi-value">${value}</div><div class="mg-kpi-sub">${sub || ''}</div></div>`;
		const six = [
			kpi(__('Received'), pfb_lbs(c.ff_received) + ' lbs', __('Fresh Frozen')),
			kpi(__('Sent'), pfb_lbs(c.ff_sent) + ' lbs', lab ? __('to the lab') : __('to wash'), 'pfb-key'),
			kpi(__('Balance'), pfb_lbs(c.ff_balance) + ' lbs', c.freezers.length ? c.freezers.map(f => pfb_esc(pfb_short_wh(f.warehouse)) + ' · ' + pfb_lbs(f.lbs) + ' lbs').join(', ') : __('nothing left to send')),
		];
		if (lab) {
			six.push(kpi(__('At lab'), pfb_lbs(c.ff_at_lab) + ' lbs', c.at_lab.map(w => pfb_esc(pfb_short_wh(w.warehouse))).join(', ') || __('nothing left at the lab')));
			six.push(kpi(__('Lab return'), pfb_g(c.lab_return) + ' g', c.lab_yield ? __('{0} of FF sent', [pfb_pct(c.lab_yield)]) : __('no output posted yet')));
		} else {
			six.push(kpi(__('Hash received'), pfb_g(c.hash_received) + ' g', __('{0} yield · {1} g pressed', [pfb_pct(c.hash_yield), pfb_g(c.hash_pressed)])));
			six.push(kpi(__('Rosin received'), pfb_g(c.rosin_received) + ' g', c.hash_pressed > 0 ? __('{0} of hash pressed', [pfb_pct(c.rosin_yield)]) : __('pressing not started')));
		}

		const notes = [];
		(c.warnings || []).forEach(w => notes.push(`<span class="mg-badge ${w.indexOf('Balance') === 0 ? 'bad' : 'warn'}">${pfb_esc(w)}</span>`));
		if (c.ff_other_out > 0) notes.push(`<span class="pfb-note">${__('{0} lbs of this batch were neither washed, sent to the lab nor are still held under it: re-graded or moved without the batch tag, sold, or used under another batch. The balance follows Stock Balance for this project.', [pfb_lbs(c.ff_other_out)])}</span>`);
		if (c.ff_other_out < 0) notes.push(`<span class="pfb-note">${__('Washed {0} lbs more than this batch still held: another batch\'s stock was used under this batch tag. The balance follows Stock Balance for this project.', [pfb_lbs(-c.ff_other_out)])}</span>`);

		const tabs = [['strains', __('Strains'), d.strains.length], ['received', __('Received'), d.received.length], ['sent', __('Sent'), d.sent.length], ['output', __('Output'), d.output.length]];
		const seg = '<div class="mg-seg pfb-tabs" role="tablist">' + tabs.map(([k, l, n]) =>
			`<button role="tab" data-tab="${k}" aria-selected="${this.tab === k}" class="${this.tab === k ? 'on' : ''}">${l} <span class="pfb-n">${n}</span></button>`).join('') + '</div>';

		const acts = `<div class="pfb-acts">
			<button class="mg-btn primary" data-act="open">${__('Open Project')}</button>
			<button class="mg-btn" data-act="export">${__('Export')}</button>
			${d.can_close ? `<button class="mg-btn good" data-act="close">${__('Close Batch')}</button>` : ''}
		</div>`;

		this.dw.querySelector('.pfb-dbody').innerHTML = `<div class="mg-kpis pfb-dk">${six.join('')}</div>
			${notes.length ? '<div class="pfb-notes">' + notes.join('') + '</div>' : ''}
			${seg}<div class="mg-table-wrap pfb-twrap">${this.table(this.tab, d, lab)}</div>${acts}`;
	}

	table(tab, d, lab) {
		const empty = t => `<div class="mg-empty">${t}</div>`;
		const doc = r => pfb_link(r.doc.doctype, r.doc.name);
		if (tab === 'strains') {
			if (!d.strains.length) return empty(__('No Fresh Frozen in this batch.'));
			const head = `<tr><th>${__('Strain')}</th><th class="num">${__('Received lbs')}</th><th class="num">${__('Sent lbs')}</th><th class="num">${__('Balance lbs')}</th>`
				+ (lab ? `<th class="num">${__('At lab lbs')}</th><th class="num">${__('Lab return g')}</th><th class="num">${__('% of FF')}</th>`
					: `<th class="num">${__('Hash g')}</th><th class="num">${__('Hash Yield %')}</th><th class="num">${__('Rosin g')}</th><th class="num">${__('Rosin Yield %')}</th>`) + '</tr>';
			const gz = n => (n ? pfb_g(n) : '–');
			const row = s => `<tr><td title="${pfb_esc(s.item_name)}">${s.item_code ? pfb_link('Item', s.item_code, s.strain) : pfb_esc(s.strain)}</td>
				<td class="num">${pfb_lbs(s.received)}</td><td class="num">${pfb_lbs(s.sent)}</td><td class="num">${pfb_lbs(s.balance)}</td>`
				+ (lab ? `<td class="num">${pfb_lbs(s.at_lab)}</td><td class="num">${gz(s.hash)}</td><td class="num">${pfb_pct(s.hash_yield)}</td>`
					: `<td class="num">${gz(s.hash)}</td><td class="num">${pfb_pct(s.hash_yield)}</td><td class="num">${gz(s.rosin)}</td><td class="num">${pfb_pct(s.rosin_yield)}</td>`) + '</tr>';
			const c = d.card;
			const sum = k => d.strains.reduce((a, s) => a + (s[k] || 0), 0);
			const foot = `<tr class="mg-total"><td>${__('Total')}</td><td class="num">${pfb_lbs(sum('received'))}</td><td class="num">${pfb_lbs(sum('sent'))}</td><td class="num">${pfb_lbs(sum('balance'))}</td>`
				+ (lab ? `<td class="num">${pfb_lbs(sum('at_lab'))}</td><td class="num">${pfb_g(c.lab_return)}</td><td class="num">${pfb_pct(c.lab_yield)}</td>`
					: `<td class="num">${pfb_g(c.hash_received)}</td><td class="num">${pfb_pct(c.hash_yield)}</td><td class="num">${pfb_g(c.rosin_received)}</td><td class="num">${pfb_pct(c.rosin_yield)}</td>`) + '</tr>';
			return `<table class="mg-table"><thead>${head}</thead><tbody>${d.strains.map(row).join('')}${foot}</tbody></table>`;
		}
		if (tab === 'received') {
			if (!d.received.length) return empty(__('No Fresh Frozen receipt yet.'));
			const total = d.received.reduce((a, r) => a + r.lbs, 0);
			return `<table class="mg-table"><thead><tr><th>${__('Date')}</th><th>${__('Document')}</th><th>${__('Supplier')}</th><th>${__('Strain')}</th><th>${__('Warehouse')}</th><th class="num">lbs</th></tr></thead><tbody>`
				+ d.received.map(r => `<tr><td>${pfb_date(r.date)}</td><td>${doc(r)}${r.is_return ? ' <span class="mg-badge bad">' + __('Return') + '</span>' : ''}</td><td>${pfb_esc(r.supplier)}</td>
					<td title="${pfb_esc(r.item_code)}">${pfb_esc(r.strain)}</td><td title="${pfb_esc(r.warehouse)}">${pfb_esc(pfb_short_wh(r.warehouse))}</td><td class="num">${pfb_lbs(r.lbs)}</td></tr>`).join('')
				+ `<tr class="mg-total"><td colspan="5">${__('Total')}</td><td class="num">${pfb_lbs(total)}</td></tr></tbody></table>`;
		}
		if (tab === 'sent') {
			if (!d.sent.length) return empty(__('Nothing sent to wash or to the lab yet.'));
			const counted = d.sent.filter(r => !r.other).reduce((a, r) => a + r.lbs, 0);
			return `<table class="mg-table"><thead><tr><th>${__('Date')}</th><th>${__('Document')}</th><th>${__('Type')}</th><th>${__('Work Order')}</th><th>${__('Strain')}</th><th>${__('From warehouse')}</th><th class="num">lbs</th></tr></thead><tbody>`
				+ d.sent.map(r => `<tr class="${r.other ? 'pfb-other' : ''}"><td>${pfb_date(r.date)}</td><td>${doc(r)}</td><td>${pfb_esc(r.type)}</td><td>${pfb_link('Work Order', r.work_order)}</td>
					<td title="${pfb_esc(r.item_code)}">${pfb_esc(r.strain)}</td><td title="${pfb_esc(r.warehouse)}">${pfb_esc(pfb_short_wh(r.warehouse))}</td><td class="num">${pfb_lbs(r.lbs)}</td></tr>`).join('')
				+ `<tr class="mg-total"><td colspan="6">${__('Sent (wash + lab)')}</td><td class="num">${pfb_lbs(counted)}</td></tr></tbody></table>`;
		}
		if (!d.output.length) return empty(lab ? __('No lab output posted yet.') : __('No hash or rosin posted yet.'));
		const totals = {};
		d.output.forEach(r => { totals[r.kind] = (totals[r.kind] || 0) + r.g; });
		return `<table class="mg-table"><thead><tr><th>${__('Date')}</th><th>${__('Document')}</th><th>${__('Kind')}</th><th>${__('Item')}</th><th>${__('Item group')}</th><th class="num">g</th></tr></thead><tbody>`
			+ d.output.map(r => `<tr class="${r.pressed ? 'pfb-other' : ''}"><td>${pfb_date(r.date)}</td><td>${doc(r)}${r.conversion_entry ? ' <span class="pfb-ce">' + pfb_link('Conversion Entry', r.conversion_entry) + '</span>' : ''}</td>
				<td>${pfb_esc(r.kind)}</td><td title="${pfb_esc(r.item_code)}">${pfb_esc(r.item_name)}</td><td>${pfb_esc(r.item_group)}</td><td class="num">${pfb_g(r.g)}</td></tr>`).join('')
			+ Object.keys(totals).map(k => `<tr class="mg-total"><td colspan="5">${pfb_esc(k)}</td><td class="num">${pfb_g(totals[k])}</td></tr>`).join('')
			+ '</tbody></table>';
	}

	close_batch() {
		const c = this.detail.card;
		frappe.confirm(
			__('Set Project {0} ({1}) to Completed? The card stays in Completed from now on.', [pfb_esc(c.project), pfb_esc(c.project_name)]),
			async () => {
				try {
					await frappe.call({ method: PFB_M + 'close_batch', args: { project: c.project }, freeze: true });
					frappe.show_alert({ message: __('{0} closed.', [c.project]), indicator: 'green' }, 4);
					this.refresh();
				} catch (e) { /* frappe shows the error */ }
			}
		);
	}
}
