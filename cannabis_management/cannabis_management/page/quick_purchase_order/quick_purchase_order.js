// Copyright (c) 2026, alltechvirtual.com and contributors
// Quick Purchase Order: any desk user requests a purchase; the server saves a draft Purchase
// Order with status Pending, and a Quick PO Approver approves (submits) or rejects it here.
// The order creator records what arrived as a draft Purchase Receipt, approved the same way.
// Layout follows the approved "Quick Purchase Order for Leo" design.
// This file only collects input and shows it back: every rule is checked again on the server
// (quick_purchase_order.py). Wrapped in its own scope: desk page scripts share one window.

(function () {
const M = 'cannabis_management.cannabis_management.page.quick_purchase_order.quick_purchase_order.';
const MAX_MB = 10;
const FILE_TYPES = ['png', 'jpg', 'jpeg', 'gif', 'webp', 'heic', 'heif', 'pdf'];

const esc = v => frappe.utils.escape_html(v == null ? '' : String(v));
const num = v => { const n = parseFloat(String(v == null ? '' : v).replace(/,/g, '')); return isFinite(n) && n > 0 ? n : 0; };
const cents = n => Math.round(n * 100) / 100;
const usd = n => '$' + (n || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const rate_text = n => '$' + (Math.round(n * 100) / 100 === n ? n.toFixed(2) : String(n));
const decimals = v => { const m = String(v || '').match(/\.(\d+)$/); return m ? m[1].length : 0; };
const uuid = () => (window.crypto && crypto.randomUUID) ? crypto.randomUUID()
	: 'q' + Date.now().toString(36) + Math.random().toString(36).slice(2, 10);
const same = (a, b) => String(a || '').trim().toLowerCase() === String(b || '').trim().toLowerCase();
const clean = v => String(v || '').split(/\s+/).filter(Boolean).join(' ');
const fmt_date = d => { if (!d) return ''; const x = new Date(String(d).slice(0, 10) + 'T00:00:00'); return x.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }); };
const fmt_qty = n => (+n || 0).toLocaleString('en-US', { maximumFractionDigits: 3 });

const SVG = {
	chev: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>',
	x: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>',
	check: '<svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>',
};

const CARDS = [['All', __('All orders')], ['Pending', __('Pending approval')], ['Approved', __('Approved')], ['Rejected', __('Rejected')]];
const RCARDS = [['All', __('All receipts')], ['Pending', __('Pending approval')], ['Approved', __('Approved')], ['Rejected', __('Rejected')]];
const WAITING = 'Receipt waiting for approval';
const TONE = { 'Pending': 'wait', 'Rejected': 'bad', 'Received': 'good', 'Partly received': 'info', 'On the way': 'info', 'Cancelled': 'bad', 'Closed': 'muted',
	'Approved': 'good', 'Submitted': 'good', 'Draft': 'muted', [WAITING]: 'wait' };
const status_text = st => st === 'Pending' ? __('Pending approval') : __(st);
const ERP_TEXT = __('An approver receives this order in ERPNext.');
// ?order=PUR-ORD-… or ?receipt=MAT-PRE-… (links in the emails and the bell) open that record
const url_target = () => {
	const q = new URLSearchParams(window.location.search), o = frappe.route_options || {};
	const order = q.get('order') || o.order, receipt = q.get('receipt') || o.receipt;
	frappe.route_options = null;
	if (order || receipt) window.history.replaceState(null, '', window.location.pathname);
	return order ? { order } : (receipt ? { receipt } : null);
};

frappe.pages['quick-purchase-order'].on_page_load = function (wrapper) {
	frappe.ui.make_app_page({ parent: wrapper, title: __('Quick Purchase Order'), single_column: true });
	$(wrapper).addClass('mg-glass-page qpo-page');
	wrapper.qpo = new QuickPO(wrapper);
};

frappe.pages['quick-purchase-order'].on_page_show = function (wrapper) {
	const q = wrapper.qpo;
	if (!q || !q.ctx) return;
	const t = url_target();
	if (t) { q.open_target(t); return; }
	if (q.s.tab === 'list') q.load_orders();
	if (q.s.tab === 'receipts') q.load_receipts();
};

class QuickPO {
	constructor(wrapper) {
		this.$main = $(wrapper).find('.layout-main-section');
		this.uid = 0;
		this.s = { tab: 'new', step: 'form', q: '', filter: 'All', orders: [], cards: null, has_more: false, loading: false,
			rq: '', rfilter: 'All', receipts: [], rcards: null, rhas_more: false, rloading: false };
		this.$main.html('<div class="qpo mg" data-mg-native><div class="mg-bg" aria-hidden="true"><i></i></div><div class="qpo-in"><p class="qpo-muted">' + __('Loading…') + '</p></div></div>');
		this.$root = this.$main.find('.qpo');
		this.$in = this.$root.find('.qpo-in');
		this.bind();
		frappe.call(M + 'get_context').then(r => {
			this.ctx = r.message;
			this.sup_by_name = {};
			this.ctx.suppliers.forEach(x => { this.sup_by_name[x.name] = x; });
			Object.assign(this.s, this.empty());
			const c = this.ctx;
			if (c.can_approve) { this.s.filter = 'Pending'; this.s.rfilter = 'Pending'; }
			if (c.can_approve && c.pending_count) this.s.tab = 'list';
			else if (c.can_approve && c.pending_receipts) this.s.tab = 'receipts';
			const t = url_target();
			if (t) { this.open_target(t); return; }
			this.render();
			if (this.s.tab === 'list') this.load_orders();
			if (this.s.tab === 'receipts') this.load_receipts();
		}, () => this.$in.html('<p class="qpo-muted">' + __('Reload the page and try again.') + '</p>'));
	}

	// ── state ──────────────────────────────────────────────────────────────
	blank_line(o) {
		return Object.assign({ id: ++this.uid, name: '', item_code: null, is_new: false, type: '', qty: '', price: '', last: 0,
			uom: '', stock: 0, needs_project: 0 }, o || {});
	}

	empty() {
		return {
			step: 'form', request_id: uuid(), supplier: '', is_new: false, sup_open: false, sup_q: '',
			item_open: null, item_q: '',
			lines: [this.blank_line()], again: [], ship: '', tax: '', ref: '', arrive: this.ctx.arriving_by,
			deliver: this.ctx.default_warehouse, project: '', pay: '', file: null, file_label: '', uploading: false,
			note: '', sending: false, done: null,
		};
	}

	line(id) { return this.s.lines.find(l => l.id === id); }
	used() { return this.s.lines.filter(l => l.name.trim() || l.qty || l.price || l.type.trim()); }
	sup() { return this.sup_by_name[this.s.supplier] || null; }

	total() {
		const sub = this.used().reduce((t, l) => t + cents(num(l.qty) * num(l.price)), 0);
		return cents(sub + num(this.s.ship) + num(this.s.tax));
	}

	need_project() { return this.used().some(l => l.item_code && l.needs_project); }

	missing() {
		const s = this.s, used = this.used(), out = [];
		if (!s.supplier) out.push(__('Supplier'));
		if (!used.length) out.push(__('At least one item'));
		if (used.some(l => !l.item_code && !l.is_new)) out.push(__('Choose an item.'));
		if (used.some(l => !num(l.qty))) out.push(__('Quantity'));
		if (used.some(l => !num(l.price))) out.push(__('Price'));
		if (used.some(l => decimals(l.price) > 3 || decimals(l.qty) > 3)) out.push(__('Use at most 3 decimals'));
		if (!s.arrive || s.arrive < this.ctx.today) out.push(__('Arrival date'));
		if (!s.deliver) out.push(__('Deliver to'));
		if (this.need_project() && !s.project) out.push(__('Project'));
		if (num(s.tax) && !this.ctx.sales_tax_ready) out.push(__('Sales tax is not set up. Contact finance.'));
		if (num(s.ship) && !this.ctx.shipping_ready) out.push(__('Shipping is not set up. Contact finance.'));
		if (s.uploading) out.push(__('Receipt is still uploading'));
		return [...new Set(out)];
	}

	// any edit closes the confirmation
	edit(o) { Object.assign(this.s, o, { step: 'form' }); }

	// ── rendering ──────────────────────────────────────────────────────────
	render() {
		const s = this.s, c = this.ctx;
		const tab = (key, label) => `<button type="button" class="qpo-tab" data-act="tab" data-tab="${key}" aria-pressed="${s.tab === key}">${label}</button>`;
		let body = '';
		if (s.tab === 'new' && s.step === 'done') body = this.html_done();
		else if (s.tab === 'new') body = this.html_form();
		else if (s.tab === 'receipts') body = this.html_receipts();
		else body = this.html_list();
		const pend = c.pending_count ? ` <span class="qpo-tab-badge">${c.pending_count}</span>` : '';
		const rpend = c.can_approve && c.pending_receipts ? ` <span class="qpo-tab-badge">${c.pending_receipts}</span>` : '';
		this.$in.html(`
			<div class="qpo-head">
				<div>
					<h1>${__('Quick Purchase Order')}</h1>
					<p>${esc(c.company)}</p>
				</div>
				<div class="qpo-tabs" role="group">${tab('new', __('New order'))}${tab('list', __('Orders') + pend)}${tab('receipts', __('Receipts') + rpend)}</div>
			</div>
			${body}`);
		if (s.tab === 'new' && s.step !== 'done') this.refresh();
		if (s.tab === 'list') this.refresh_orders();
		if (s.tab === 'receipts') this.refresh_receipts();
		if (s.sup_open) setTimeout(() => { const el = this.$in.find('#qpo-sup-search')[0]; if (el) el.focus({ preventScroll: true }); }, 0);
		if (s.item_open) setTimeout(() => { const el = this.$in.find('#qpo-item-search')[0]; if (el) el.focus({ preventScroll: true }); }, 0);
	}

	html_form() {
		const s = this.s, c = this.ctx;
		const opts = (list, sel, blank) => (blank != null ? `<option value="">${esc(blank)}</option>` : '')
			+ list.map(o => { const v = typeof o === 'string' ? o : o.value, t = typeof o === 'string' ? o : o.label;
				return `<option value="${esc(v)}"${v === sel ? ' selected' : ''}>${esc(t)}</option>`; }).join('');
		return `
		<div class="qpo-grid">
			<div class="qpo-main">
				<section class="qpo-card qpo-sup-card${s.sup_open ? ' open' : ''}">
					<h2>${__('Where will you buy it?')}</h2>
					<div class="qpo-sup">
						<div class="qpo-lb"><span id="qpo-sup-label">${__('Supplier')}</span>
							<button type="button" class="qpo-sup-btn" data-act="sup-toggle" aria-expanded="${s.sup_open}" aria-labelledby="qpo-sup-label qpo-sup-value">
								<span id="qpo-sup-value">${esc(s.supplier || __('Choose a supplier'))}</span>${SVG.chev}</button></div>
						${s.sup_open ? `
						<div class="qpo-scrim" data-act="sup-close" aria-hidden="true"></div>
						<div class="qpo-pop">
							<div class="qpo-pop-search"><input class="qpo-in-field" id="qpo-sup-search" value="${esc(s.sup_q)}" aria-label="${__('Search suppliers')}" placeholder="${__('Search {0} suppliers', [c.suppliers.length])}" autocomplete="off"></div>
							<div class="qpo-pop-list"></div>
						</div>` : ''}
					</div>
					${s.is_new ? `<p class="qpo-warn-text">${__('New supplier. It will be created with this order.')}</p>` : ''}
				</section>

				<section class="qpo-card${s.item_open ? ' open' : ''}">
					<h2>${__('What do you need?')}</h2>
					<div class="qpo-again"></div>
					<div class="qpo-lines">${s.lines.map(l => this.html_line(l)).join('')}</div>
					<div class="qpo-items-foot">
						<button type="button" class="qpo-soft-btn" data-act="add-line">+ ${__('Add item')}</button>
						<div class="qpo-charges">
							<label class="qpo-lb">${__('Shipping ($)')}<input class="qpo-in-field" data-f="ship" inputmode="decimal" value="${esc(s.ship)}" placeholder="0.00"></label>
							<label class="qpo-lb">${__('Sales tax ($)')}<input class="qpo-in-field" data-f="tax" inputmode="decimal" value="${esc(s.tax)}" placeholder="0.00"></label>
						</div>
					</div>
				</section>

				<section class="qpo-card">
					<h2>${__('Order details')}</h2>
					<div class="qpo-details">
						<label class="qpo-lb"><span class="qpo-ref-label"></span><input class="qpo-in-field" data-f="ref" value="${esc(s.ref)}" placeholder="${__('You can add it after approval')}" autocomplete="off" maxlength="140"></label>
						<label class="qpo-lb">${__('Arriving by')}<input class="qpo-in-field" type="date" data-f="arrive" min="${c.today}" value="${esc(s.arrive)}"></label>
						<label class="qpo-lb">${__('Deliver to')}<select class="qpo-in-field" data-f="deliver">${opts(c.warehouses, s.deliver)}</select></label>
						<label class="qpo-lb qpo-project">${__('Project')}<select class="qpo-in-field" data-f="project">${opts(c.projects.map(p => ({ value: p.name, label: p.name + (p.project_name && p.project_name !== p.name ? ' · ' + p.project_name : '') })), s.project, __('Choose a project'))}</select></label>
					</div>
					<label class="qpo-lb qpo-pay">${__('How will it be paid?')}<select class="qpo-in-field" data-f="pay">${opts(c.payment_methods, s.pay, __('Not decided yet'))}</select></label>
					<div class="qpo-files">
						<label class="qpo-lb">${__('Screenshot or receipt')}
							<span class="qpo-drop">${esc(s.uploading ? __('Uploading…') : (s.file_label || __('Add a photo or PDF')))}<input type="file" data-f="file" accept="image/*,application/pdf"></span></label>
						<label class="qpo-lb">${__('Note (optional)')}<textarea class="qpo-in-field" data-f="note" maxlength="500" placeholder="${__('What is it for?')}">${esc(s.note)}</textarea></label>
					</div>
				</section>
			</div>
			<aside class="qpo-aside" aria-live="polite"></aside>
		</div>`;
	}

	html_line(l) {
		const open = this.s.item_open === l.id;
		const label = l.name.trim() || __('Choose an item');
		return `
		<div class="qpo-line${open ? ' open' : ''}" data-line="${l.id}">
			<div class="qpo-line-row">
				<div class="qpo-lb qpo-l-name"><span>${__('Item')}</span>
					<div class="qpo-sup qpo-item">
						<button type="button" class="qpo-sup-btn qpo-item-btn${l.item_code || l.is_new ? ' linked' : ''}" data-act="item-toggle" aria-expanded="${open}">
							<span>${esc(label)}</span>${SVG.chev}</button>
						${open ? `
						<div class="qpo-scrim" data-act="item-close" aria-hidden="true"></div>
						<div class="qpo-pop">
							<div class="qpo-pop-search"><input class="qpo-in-field" id="qpo-item-search" value="${esc(this.s.item_q)}" aria-label="${__('Search items')}" placeholder="${__('Search items or type a new one')}" autocomplete="off" maxlength="140"></div>
							<div class="qpo-pop-list qpo-item-list"></div>
						</div>` : ''}
					</div>
				</div>
				<label class="qpo-lb qpo-l-type">${__('Type (optional)')}<input class="qpo-in-field" data-lf="type" value="${esc(l.type)}" placeholder="${__('For example: lab supplies')}" autocomplete="off" maxlength="140"></label>
				<label class="qpo-lb qpo-l-qty"><span class="qpo-qty-label"></span><input class="qpo-in-field" data-lf="qty" inputmode="decimal" value="${esc(l.qty)}" placeholder="0"></label>
				<label class="qpo-lb qpo-l-price">${__('Price each ($)')}<input class="qpo-in-field" data-lf="price" inputmode="decimal" value="${esc(l.price)}" placeholder="0.00"></label>
				<div class="qpo-l-total"></div>
				<button type="button" class="qpo-x" data-act="remove-line" aria-label="${__('Remove item')}">${SVG.x}</button>
			</div>
			<p class="qpo-hint"></p>
		</div>`;
	}

	// parts that change while the user types: updated in place, so inputs keep focus
	refresh() {
		const s = this.s, $in = this.$in, sup = this.sup();
		if (s.sup_open) this.refresh_sup_list();
		if (s.item_open) this.refresh_item_list();
		$in.find('.qpo-ref-label').text(sup && sup.order_no_required ? __('{0} order number (optional now)', [s.supplier]) : __('Order number (if any)'));
		$in.find('.qpo-project').toggle(this.need_project());
		const again = s.again || [];
		$in.find('.qpo-again').html(again.length ? `<span>${__('Buy again:')}</span>` + again.map((a, i) =>
			`<button type="button" class="qpo-chip" data-act="again" data-i="${i}">+ ${esc(a.text)}</button>`).join('') : '');
		s.lines.forEach(l => {
			const $l = $in.find(`.qpo-line[data-line="${l.id}"]`);
			$l.find('.qpo-qty-label').text(l.uom && l.uom !== 'Nos' ? __('Qty ({0})', [l.uom.toLowerCase()]) : __('Qty'));
			$l.find('.qpo-l-total').text(usd(cents(num(l.qty) * num(l.price))));
			const p = num(l.price), up = l.last && p ? (p - l.last) / l.last : 0;
			let hint = '', warn = false;
			if (Math.abs(up) >= 0.05) { hint = __('{0}% {1} the last price, {2}', [Math.round(Math.abs(up) * 100), up > 0 ? __('above') : __('below'), rate_text(l.last)]); warn = true; }
			else if (l.is_new) { hint = __('New item. It will be created with this order.'); warn = true; }
			else if (l.item_code && l.stock) hint = __('Stock item {0}. It will be added to inventory when received.', [l.item_code]);
			else if (l.item_code) hint = __('Item {0}.', [l.item_code]);
			$l.find('.qpo-hint').text(hint).toggleClass('warn', warn).toggle(!!hint);
		});
		this.refresh_aside();
	}

	refresh_aside() {
		const s = this.s, missing = this.missing(), total = this.total();
		const rows = this.used().filter(l => l.name.trim()).map(l => [(l.qty || '0') + ' x ' + l.name, usd(cents(num(l.qty) * num(l.price)))]);
		if (num(s.ship)) rows.push([__('Shipping'), usd(num(s.ship))]);
		if (num(s.tax)) rows.push([__('Sales tax'), usd(num(s.tax))]);
		if (s.pay && rows.length) rows.push([__('Paid by'), s.pay]);
		if (!rows.length) rows.push([__('No items yet'), '']);
		const confirming = s.step === 'confirm' && !missing.length;
		this.$in.find('.qpo-aside').html(`
			<div>
				<div class="qpo-a-sup">${esc(s.supplier || __('Choose a supplier'))}</div>
				<div class="qpo-a-total">${usd(total)}</div>
			</div>
			<div class="qpo-a-rows">${rows.map(r => `<div><span>${esc(r[0])}</span><span>${esc(r[1])}</span></div>`).join('')}</div>
			${missing.length ? `<div class="qpo-a-missing"><b>${__('Still needed')}</b><ul>${missing.map(m => `<li>${esc(m)}</li>`).join('')}</ul></div>` : ''}
			${confirming ? `
			<div class="qpo-confirm">
				<div><b>${__('Send this order for {0}?', [usd(total)])}</b><p>${__('An approver will approve it before you buy.')}</p></div>
				<div class="qpo-confirm-btns">
					<button type="button" class="qpo-yes" data-act="submit"${s.sending ? ' disabled' : ''}>${s.sending ? __('Sending…') : __('Yes, send')}</button>
					<button type="button" class="qpo-back" data-act="back"${s.sending ? ' disabled' : ''}>${__('Go back')}</button>
				</div>
			</div>` : `<button type="button" class="qpo-go" data-act="ask"${missing.length ? ' disabled' : ''}>${__('Send for approval')}</button>`}
			<button type="button" class="qpo-clear" data-act="clear"${s.sending ? ' disabled' : ''}>${__('Clear form')}</button>`);
	}

	refresh_sup_list() {
		const s = this.s, c = this.ctx, sq = s.sup_q.trim(), sl = sq.toLowerCase();
		const row = x => `<button type="button" class="qpo-sup-row" data-act="pick-sup" data-name="${esc(x.name)}" aria-pressed="${x.name === s.supplier}">${esc(x.name)}${x.supplier_name && x.supplier_name !== x.name ? `<span>${esc(x.supplier_name)}</span>` : ''}</button>`;
		let groups;
		if (sl) {
			const found = c.suppliers.filter(x => (x.name + ' ' + (x.supplier_name || '')).toLowerCase().includes(sl))
				.sort((a, b) => b.name.toLowerCase().startsWith(sl) - a.name.toLowerCase().startsWith(sl));
			this.sup_first = found[0];
			groups = [[found.length ? (found.length === 1 ? __('1 match') : __('{0} matches', [found.length])) : __('No supplier found'), found]];
		} else {
			this.sup_first = null;
			groups = [[__('Often used'), c.suppliers.filter(x => x.often)], [__('All suppliers'), c.suppliers]];
		}
		this.can_add = c.allow_new_supplier && sq.length > 2 && !c.suppliers.some(x => same(x.name, sq) || same(x.supplier_name, sq));
		this.$in.find('.qpo-sup-card .qpo-pop-list').html(groups.filter(g => g[1].length || sl).map(g =>
			`<div class="qpo-pop-title">${esc(g[0])}</div>${g[1].map(row).join('')}`).join('')
			+ (this.can_add ? `<button type="button" class="qpo-add-sup" data-act="add-sup">+ ${__('Add "{0}" as a new supplier', [esc(sq)])}</button>` : ''));
	}

	// ── item dropdown ──────────────────────────────────────────────────────
	refresh_item_list() {
		const r = this.items || { list: [], loading: true }, q = clean(this.s.item_q), l = this.line(this.s.item_open);
		const row = (x, i) => `<button type="button" class="qpo-sup-row" data-act="pick-item" data-i="${i}" aria-pressed="${l && l.item_code === x.item_code}">${esc(x.item_name)}<span>${esc(x.item_group)}${x.last_rate ? ' · ' + __('last {0}', [rate_text(x.last_rate)]) : ''}${x.item_name !== x.item_code ? ' · ' + esc(x.item_code) : ''}</span></button>`;
		const bought = r.list.filter(x => x.bought), rest = r.list.filter(x => !x.bought);
		let html = '';
		if (bought.length) html += `<div class="qpo-pop-title">${__('Bought here before')}</div>` + bought.map(x => row(x, r.list.indexOf(x))).join('');
		if (rest.length) html += `<div class="qpo-pop-title">${q ? __('Items') : __('All items, A to Z')}</div>` + rest.map(x => row(x, r.list.indexOf(x))).join('');
		if (!r.list.length && !r.loading) html += `<div class="qpo-pop-title">${__('No item found')}</div>`;
		if (r.loading) html += `<div class="qpo-pop-title">${__('Loading…')}</div>`;
		this.can_add_item = q.length >= 3 && r.q === q && !r.loading && !r.exact && !r.list.some(x => same(x.item_name, q) || same(x.item_code, q));
		if (this.can_add_item) html = `<button type="button" class="qpo-add-sup" data-act="add-item">+ ${__('Add "{0}" as a new item', [esc(q)])}</button>` + html;
		this.$in.find('.qpo-item-list').html(html);
	}

	load_items(more) {
		const s = this.s, q = clean(s.item_q), seq = (this.item_seq = (this.item_seq || 0) + 1);
		if (!more) this.items = { q, list: [], has_more: false, exact: false, loading: true };
		else this.items.loading = true;
		this.refresh_item_list();
		frappe.call({ method: M + 'search_items', args: { txt: q, supplier: s.is_new ? '' : s.supplier, start: more ? this.items.list.length : 0 } })
			.then(r => {
				if (seq !== this.item_seq || !s.item_open) return;
				const m = r.message;
				this.items = { q, list: (more ? this.items.list : []).concat(m.items), has_more: m.has_more, exact: m.exact, loading: false };
				this.refresh_item_list();
			}, () => { if (seq === this.item_seq) { this.items.loading = false; this.refresh_item_list(); } });
	}

	open_item(l) {
		this.edit({ item_open: l.id, item_q: l.is_new ? l.name : '', sup_open: false, sup_q: '' });
		this.render();
		this.load_items();
	}

	pick_item(l, x) {
		if (!l || !x) return;
		Object.assign(l, { name: x.item_name, item_code: x.item_code, is_new: false, uom: x.stock_uom, stock: x.is_stock_item, needs_project: x.needs_project ? 1 : 0,
			last: x.last_rate || 0, price: x.last_rate ? String(x.last_rate) : (l.item_code === x.item_code ? l.price : ''), qty: l.qty || '1' });
		this.close_item(l, l.price ? 'qty' : 'price');
	}

	new_item(l, text) {
		Object.assign(l, { name: text, item_code: null, is_new: true, uom: '', stock: 0, needs_project: 0, last: 0, price: l.is_new ? l.price : '', qty: l.qty || '1' });
		this.close_item(l, 'price');
	}

	close_item(l, focus) {
		this.edit({ item_open: null, item_q: '' });
		this.items = null;
		this.render();
		const $f = this.$in.find(`.qpo-line[data-line="${l.id}"] [data-lf="${focus}"]`);
		if ($f.length) $f[0].focus({ preventScroll: true });
	}

	html_done() {
		const d = this.s.done;
		return `
		<section class="qpo-card qpo-done" role="status">
			<span class="qpo-done-icon">${SVG.check}</span>
			<div><h2>${__('Sent for approval')}</h2>
				<p>${esc(d.name)} ${__('for')} ${esc(d.supplier_name || d.supplier)}, ${usd(d.grand_total)}</p>
				<p><b>${__('Wait for approval before you buy.')}</b></p></div>
			<div class="qpo-done-btns">
				<button type="button" class="qpo-yes" data-act="tab" data-tab="new">${__('New order')}</button>
				<button type="button" class="qpo-back" data-act="tab" data-tab="list">${__('See orders')}</button>
			</div>
		</section>`;
	}

	// ── orders list ────────────────────────────────────────────────────────
	html_list() {
		const s = this.s, c = this.ctx;
		return `
		<div class="qpo-cards" role="group"></div>
		<section class="qpo-card">
			<div class="qpo-list-bar">
				<label class="qpo-lb">${__('Search orders')}<input class="qpo-in-field" data-f="q" value="${esc(s.q)}" placeholder="${c.can_approve ? __('Supplier, item, order number or requester') : __('Supplier, item or order number')}" autocomplete="off"></label>
			</div>
			<div class="qpo-orders"></div>
		</section>`;
	}

	refresh_orders() {
		const s = this.s, c = this.ctx, cards = s.cards || {};
		this.$in.find('.qpo-cards').html(CARDS.map(([k, label]) => {
			const v = cards[k] || { count: 0, total: 0 };
			return `<button type="button" class="qpo-stat ${k.toLowerCase()}" data-act="filter" data-f="${k}" aria-pressed="${s.filter === k}"><span>${label}</span><b>${s.cards ? v.count : '–'}</b><em>${s.cards ? usd(v.total) : ''}</em></button>`;
		}).join(''));
		const html = s.orders.map((o, i) => {
			const btns = [];
			btns.push(`<button type="button" class="qpo-chip" data-act="details" data-i="${i}">${__('Details')}</button>`);
			if (o.can_decide) {
				btns.push(`<button type="button" class="qpo-chip qpo-ok" data-act="approve" data-i="${i}">${__('Approve')}</button>`);
				btns.push(`<button type="button" class="qpo-chip qpo-no" data-act="reject" data-i="${i}">${__('Reject')}</button>`);
			}
			if (o.can_receive) btns.push(`<button type="button" class="qpo-chip qpo-ok" data-act="receive" data-i="${i}">${__('Create receipt')}</button>`);
			if (o.erp_link) btns.push(`<a class="qpo-chip" href="/app/purchase-order/${encodeURIComponent(o.name)}" target="_blank" rel="noopener" title="${esc(ERP_TEXT)}">${__('Receive in ERPNext')}</a>`);
			if (o.can_add_no) btns.push(`<button type="button" class="qpo-chip" data-act="add-no" data-i="${i}">${__('Add order number')}</button>`);
			if (o.mine && o.approval === 'Rejected') btns.push(`<button type="button" class="qpo-chip" data-act="order-again" data-i="${i}">${__('Edit and resend')}</button>`);
			else if (o.mine && o.approval === 'Approved') btns.push(`<button type="button" class="qpo-chip" data-act="order-again" data-i="${i}">${__('Order again')}</button>`);
			return `
			<div class="qpo-order">
				<div class="qpo-o-main"><b>${esc(o.supplier_name || o.supplier)}</b>
					<div>${esc(o.lines.map(l => fmt_qty(l.qty) + ' x ' + l.text).join(', '))}</div>
					<div class="qpo-o-sub">${esc(o.name)}, ${esc(fmt_date(o.date))}${c.can_approve && o.requester ? ', ' + __('by {0}', [esc(o.requester)]) : ''}${o.order_no ? ', ' + __('order no. {0}', [esc(o.order_no)]) : ''}</div>
					${o.reason ? `<div class="qpo-o-reason">${__('Reason: {0}', [esc(o.reason)])}</div>` : ''}
					${o.receive_in_erp && !o.erp_link ? `<div class="qpo-o-sub">${esc(ERP_TEXT)}</div>` : ''}</div>
				<span class="qpo-status ${TONE[o.status] || 'wait'}">${esc(status_text(o.status))}</span>
				<b class="qpo-o-total">${usd(o.grand_total)}</b>
				<div class="qpo-o-btns">${btns.join('')}</div>
			</div>`;
		}).join('');
		this.$in.find('.qpo-orders').html(
			(s.loading && !s.orders.length ? `<p class="qpo-muted">${__('Loading…')}</p>` : '')
			+ (!s.loading && !s.orders.length ? `<p class="qpo-muted">${s.q || s.filter !== 'All' ? __('No orders match. Try another word or choose All orders.') : __('No orders yet.')}</p>` : '')
			+ html
			+ (s.has_more ? `<button type="button" class="qpo-soft-btn qpo-more" data-act="more"${s.loading ? ' disabled' : ''}>${__('Show more')}</button>` : ''));
	}

	load_orders(more) {
		const s = this.s, seq = (this.order_seq = (this.order_seq || 0) + 1);
		s.loading = true;
		if (!more) s.orders = [];
		this.refresh_orders();
		frappe.call({ method: M + 'get_orders', args: { search: s.q, status: s.filter === 'All' ? '' : s.filter, start: more ? s.orders.length : 0 } })
			.then(r => {
				if (seq !== this.order_seq) return;
				s.orders = (more ? s.orders : []).concat(r.message.orders);
				s.has_more = r.message.has_more;
				s.cards = r.message.cards;
				const p = (s.cards.Pending || {}).count || 0;
				if (p !== this.ctx.pending_count) { this.ctx.pending_count = p; this.$in.find('.qpo-tab[data-tab="list"]').html(__('Orders') + (p ? ` <span class="qpo-tab-badge">${p}</span>` : '')); }
			})
			.always(() => { if (seq === this.order_seq) { s.loading = false; this.refresh_orders(); } });
	}

	show_details(o) {
		frappe.call({ method: M + 'get_order_details', args: { name: o.name } }).then(r => {
			if (!o.supplier) o = Object.assign({}, r.message, { name: r.message.name });
			const d = r.message;
			const row = (k, v) => v ? `<div><span>${esc(k)}</span><b>${v}</b></div>` : '';
			const approved = d.approval === 'Approved';
			const got = l => approved ? `<div class="qpo-muted">${__('Received {0}', [fmt_qty(l.received_qty)])}${l.pending_qty ? ', ' + __('{0} waiting', [fmt_qty(l.pending_qty)]) : ''}</div>` : '';
			const lines = d.lines.map(l => `<tr><td>${esc(l.text)}${l.type ? `<div class="qpo-muted">${esc(l.type)}</div>` : ''}</td><td>${fmt_qty(l.qty)} ${esc(l.uom || '')}${got(l)}</td><td>${rate_text(l.rate)}</td><td>${usd(l.amount)}</td></tr>`).join('')
				+ d.charges.map(t => `<tr><td colspan="3">${esc(t.label)}</td><td>${usd(t.amount)}</td></tr>`).join('');
			const receipts = (d.receipts || []).map(x => {
				const label = x.on_page ? `<a href="#" data-receipt="${esc(x.name)}">${esc(x.name)}</a>`
					: (x.erp_link ? `<a href="/app/purchase-receipt/${encodeURIComponent(x.name)}" target="_blank" rel="noopener">${esc(x.name)}</a>` : esc(x.name));
				return `${label}, ${esc(frappe.datetime.str_to_user(x.date))}, ${esc(status_text(x.status))}${x.is_return ? ' (' + __('return') + ')' : ''}`;
			}).join('<br>');
			const status = status_text(d.status);
			const decision = d.decided_by ? __('{0} by {1}, {2}', [d.approval, esc(d.decided_by), esc(frappe.datetime.str_to_user(d.decided_on))]) : '';
			const receipt = d.receipt ? `<a href="/api/method/${M}get_receipt?name=${encodeURIComponent(d.name)}" target="_blank" rel="noopener">${esc(d.receipt)}</a>` : '';
			const dlg = new frappe.ui.Dialog({
				title: `${d.name}: ${d.supplier_name || d.supplier}`,
				size: 'large',
				fields: [{ fieldtype: 'HTML', fieldname: 'body' }],
			});
			dlg.fields_dict.body.$wrapper.html(`
				<div class="qpo-detail">
					<div class="qpo-detail-grid">
						${row(__('Status'), esc(status))}
						${row(__('Total'), usd(d.grand_total))}
						${row(__('Requested by'), esc(d.requester))}
						${row(__('Date'), esc(frappe.datetime.str_to_user(d.date)))}
						${row(__('Arriving by'), esc(frappe.datetime.str_to_user(d.arriving_by)))}
						${row(__('Deliver to'), esc(d.warehouse))}
						${row(__('Project'), esc(d.project))}
						${row(__('Order number'), esc(d.order_no))}
						${row(__('Paid by'), esc(d.payment))}
						${row(__('Receipt'), receipt)}
						${row(__('Decision'), decision)}
						${row(__('Reason'), esc(d.reason))}
						${row(__('Purchase Receipts'), receipts)}
					</div>
					<table class="qpo-detail-lines"><thead><tr><th>${__('Item')}</th><th>${__('Qty')}</th><th>${__('Price each')}</th><th>${__('Amount')}</th></tr></thead><tbody>${lines}</tbody></table>
					${d.note ? `<p><b>${__('Note')}:</b> ${esc(d.note)}</p>` : ''}
					${d.receive_in_erp ? `<p class="qpo-o-reason">${esc(ERP_TEXT)} ${esc(d.receive_in_erp)}${d.erp_link ? ` <a href="/app/purchase-order/${encodeURIComponent(d.name)}" target="_blank" rel="noopener">${__('Open {0}', [esc(d.name)])}</a>` : ''}</p>` : ''}
				</div>`);
			dlg.$wrapper.on('click', 'a[data-receipt]', e => { e.preventDefault(); dlg.hide(); this.show_receipt({ name: $(e.currentTarget).attr('data-receipt') }); });
			if (d.can_decide) {
				const o2 = Object.assign({}, o, { modified: d.modified });
				dlg.set_primary_action(__('Approve'), () => { dlg.hide(); this.approve(o2); });
				dlg.set_secondary_action_label(__('Reject'));
				dlg.set_secondary_action(() => { dlg.hide(); this.reject(o2); });
			} else if (d.can_receive) {
				dlg.set_primary_action(__('Create receipt'), () => { dlg.hide(); this.receive_panel(d); });
			}
			dlg.show();
		});
	}

	receive(o) {
		frappe.call({ method: M + 'get_order_details', args: { name: o.name } }).then(r => {
			const d = r.message;
			if (!d.can_receive) { frappe.msgprint(d.receive_in_erp ? ERP_TEXT : __('This order has changed. Refresh and review it again.')); this.load_orders(); return; }
			this.receive_panel(d);
		});
	}

	receive_panel(d) {
		const open = d.lines.filter(l => l.open_qty > 0);
		const request_id = uuid();  // reused if the same panel sends twice
		const dlg = new frappe.ui.Dialog({
			title: __('Create receipt for {0}', [d.name]),
			fields: [{ fieldtype: 'HTML', fieldname: 'body' }],
			primary_action_label: __('Send for approval'),
			primary_action: () => {
				const lines = [];
				let bad = '';
				dlg.$wrapper.find('input[data-line]').each((_, el) => {
					const l = open.find(x => x.name === el.dataset.line);
					const raw = String(el.value).trim();
					const q = raw === '' ? 0 : parseFloat(raw);
					if (!isFinite(q) || q < 0) bad = __('Enter a quantity of 0 or more.');
					else if (q > l.open_qty) bad = __('You cannot receive more than the open quantity.');
					lines.push({ name: l.name, qty: q, open_qty: l.open_qty });
				});
				if (bad) { frappe.msgprint(bad); return; }
				if (!lines.some(l => l.qty > 0)) { frappe.msgprint(__('Enter a quantity to receive.')); return; }
				dlg.get_primary_btn().prop('disabled', true);
				frappe.call({ method: M + 'create_receipt', type: 'POST', args: { name: d.name, lines: JSON.stringify(lines), request_id }, freeze: true, freeze_message: __('Sending…') })
					.then(r => {
						dlg.hide();
						frappe.show_alert({ message: __('Receipt {0} sent for approval', [r.message.receipt]), indicator: 'green' });
					})
					.always(() => { dlg.get_primary_btn().prop('disabled', false); this.load_orders(); });
			},
		});
		dlg.fields_dict.body.$wrapper.html(`
			<div class="qpo-detail">
				<p class="qpo-muted">${__('Enter what arrived. Lower a quantity or set it to 0 for a part delivery. An approver checks it, then it goes into {0}.', [esc(d.warehouse || '')])}</p>
				<table class="qpo-detail-lines"><thead><tr><th>${__('Item')}</th><th>${__('Ordered')}</th><th>${__('Open')}</th><th>${__('Receive now')}</th></tr></thead><tbody>
				${open.map(l => `<tr><td>${esc(l.text)}</td><td>${fmt_qty(l.qty)} ${esc(l.uom || '')}</td><td>${fmt_qty(l.open_qty)}</td><td><input class="qpo-in-field qpo-rcv" type="number" inputmode="decimal" min="0" step="any" max="${l.open_qty}" data-line="${esc(l.name)}" value="${l.open_qty}" aria-label="${esc(__('Receive now'))}"></td></tr>`).join('')}
				</tbody></table>
			</div>`);
		dlg.show();
	}

	decide(o, action, reason) {
		return frappe.call({ method: M + 'decide_order', type: 'POST', args: { name: o.name, action, modified: o.modified, reason: reason || '' }, freeze: true })
			.then(r => {
				frappe.show_alert({ message: r.message.status === 'Approved' ? __('{0} approved', [o.name]) : __('{0} rejected', [o.name]), indicator: r.message.status === 'Approved' ? 'green' : 'orange' });
			})
			.always(() => this.load_orders());
	}

	approve(o) {
		frappe.confirm(__('Approve {0} for {1}, {2}? The order will be submitted.', [esc(o.name), esc(o.supplier_name || o.supplier), usd(o.grand_total)]), () => this.decide(o, 'approve'));
	}

	reject(o, receipt) {
		const d = new frappe.ui.Dialog({
			title: __('Reject {0}', [o.name]),
			fields: [{ fieldname: 'reason', fieldtype: 'Small Text', label: __('Reason'), reqd: 1, description: __('Up to 140 characters. The requester will see it.') }],
			primary_action_label: __('Reject'),
			primary_action: v => {
				const reason = String(v.reason || '').trim();
				if (!reason) return;
				if (reason.length > 140) { frappe.msgprint(__('The reason can have at most 140 characters.')); return; }
				d.hide();
				if (receipt) this.decide_receipt(o, 'reject', reason); else this.decide(o, 'reject', reason);
			},
		});
		d.show();
	}

	// ── receipts ───────────────────────────────────────────────────────────
	open_target(t) {
		if (t.order) { this.s.tab = 'list'; this.s.filter = 'All'; this.render(); this.load_orders(); this.show_details({ name: t.order }); }
		else { this.s.tab = 'receipts'; this.s.rfilter = 'All'; this.render(); this.load_receipts(); this.show_receipt({ name: t.receipt }); }
	}

	html_receipts() {
		const s = this.s, c = this.ctx;
		return `
		<div class="qpo-cards qpo-rcards" role="group"></div>
		<section class="qpo-card">
			<div class="qpo-list-bar">
				<label class="qpo-lb">${__('Search receipts')}<input class="qpo-in-field" data-f="rq" value="${esc(s.rq)}" placeholder="${c.can_approve ? __('Supplier, item, order or person') : __('Supplier, item or order')}" autocomplete="off"></label>
			</div>
			<div class="qpo-receipts"></div>
		</section>`;
	}

	refresh_receipts() {
		const s = this.s, c = this.ctx, cards = s.rcards || {};
		this.$in.find('.qpo-rcards').html(RCARDS.map(([k, label]) => {
			const v = cards[k] || { count: 0, total: 0 };
			return `<button type="button" class="qpo-stat ${k.toLowerCase()}" data-act="rfilter" data-f="${k}" aria-pressed="${s.rfilter === k}"><span>${label}</span><b>${s.rcards ? v.count : '–'}</b><em>${s.rcards ? usd(v.total) : ''}</em></button>`;
		}).join(''));
		const html = s.receipts.map((o, i) => {
			const btns = [`<button type="button" class="qpo-chip" data-act="rdetails" data-i="${i}">${__('Details')}</button>`];
			if (o.can_decide) {
				btns.push(`<button type="button" class="qpo-chip qpo-ok" data-act="rapprove" data-i="${i}">${__('Approve')}</button>`);
				btns.push(`<button type="button" class="qpo-chip qpo-no" data-act="rreject" data-i="${i}">${__('Reject')}</button>`);
			}
			return `
			<div class="qpo-order">
				<div class="qpo-o-main"><b>${esc(o.supplier_name || o.supplier)}</b>
					<div>${esc(o.lines.map(l => fmt_qty(l.qty) + ' x ' + l.text).join(', '))}</div>
					<div class="qpo-o-sub">${esc(o.name)}, ${esc(fmt_date(o.date))}${o.orders.length ? ', ' + __('order {0}', [esc(o.orders.join(', '))]) : ''}${c.can_approve && o.requester ? ', ' + __('by {0}', [esc(o.requester)]) : ''}</div>
					${o.reason ? `<div class="qpo-o-reason">${__('Reason: {0}', [esc(o.reason)])}</div>` : ''}</div>
				<span class="qpo-status ${TONE[o.status] || 'wait'}">${esc(status_text(o.status))}</span>
				<b class="qpo-o-total">${usd(o.grand_total)}</b>
				<div class="qpo-o-btns">${btns.join('')}</div>
			</div>`;
		}).join('');
		this.$in.find('.qpo-receipts').html(
			(s.rloading && !s.receipts.length ? `<p class="qpo-muted">${__('Loading…')}</p>` : '')
			+ (!s.rloading && !s.receipts.length ? `<p class="qpo-muted">${s.rq || s.rfilter !== 'All' ? __('No receipts match. Try another word or choose All receipts.') : __('No receipts yet.')}</p>` : '')
			+ html
			+ (s.rhas_more ? `<button type="button" class="qpo-soft-btn qpo-more" data-act="rmore"${s.rloading ? ' disabled' : ''}>${__('Show more')}</button>` : ''));
	}

	load_receipts(more) {
		const s = this.s, seq = (this.receipt_seq = (this.receipt_seq || 0) + 1);
		s.rloading = true;
		if (!more) s.receipts = [];
		this.refresh_receipts();
		frappe.call({ method: M + 'get_receipts', args: { search: s.rq, status: s.rfilter === 'All' ? '' : s.rfilter, start: more ? s.receipts.length : 0 } })
			.then(r => {
				if (seq !== this.receipt_seq) return;
				s.receipts = (more ? s.receipts : []).concat(r.message.receipts);
				s.rhas_more = r.message.has_more;
				s.rcards = r.message.cards;
				const p = (s.rcards.Pending || {}).count || 0;
				if (this.ctx.can_approve && p !== this.ctx.pending_receipts) { this.ctx.pending_receipts = p; this.$in.find('.qpo-tab[data-tab="receipts"]').html(__('Receipts') + (p ? ` <span class="qpo-tab-badge">${p}</span>` : '')); }
			})
			.always(() => { if (seq === this.receipt_seq) { s.rloading = false; if (s.tab === 'receipts') this.refresh_receipts(); } });
	}

	show_receipt(o) {
		frappe.call({ method: M + 'get_receipt_details', args: { name: o.name } }).then(r => {
			const d = r.message;
			const row = (k, v) => v ? `<div><span>${esc(k)}</span><b>${v}</b></div>` : '';
			const decision = d.decided_by ? __('{0} by {1}, {2}', [d.approval, esc(d.decided_by), esc(frappe.datetime.str_to_user(d.decided_on))]) : '';
			const orders = d.orders.map(n => `<a href="#" data-order="${esc(n)}">${esc(n)}</a>`).join(', ');
			const lines = d.lines.map(l => `<tr><td>${esc(l.text)}${l.order ? `<div class="qpo-muted">${esc(l.order)}</div>` : ''}</td><td>${fmt_qty(l.ordered_qty)} ${esc(l.uom || '')}<div class="qpo-muted">${__('Received {0}', [fmt_qty(l.received_qty)])}</div></td><td>${fmt_qty(l.qty)}</td><td>${usd(l.amount)}</td></tr>`).join('')
				+ d.charges.map(t => `<tr><td colspan="3">${esc(t.label)}</td><td>${usd(t.amount)}</td></tr>`).join('');
			const dlg = new frappe.ui.Dialog({ title: `${d.name}: ${d.supplier_name || d.supplier}`, size: 'large', fields: [{ fieldtype: 'HTML', fieldname: 'body' }] });
			dlg.fields_dict.body.$wrapper.html(`
				<div class="qpo-detail">
					<div class="qpo-detail-grid">
						${row(__('Status'), esc(status_text(d.status)))}
						${row(__('Total'), usd(d.grand_total))}
						${row(__('Received by'), esc(d.requester))}
						${row(__('Date'), esc(frappe.datetime.str_to_user(d.date)))}
						${row(__('Order'), orders)}
						${row(__('Warehouse'), esc(d.warehouse))}
						${row(__('Decision'), decision)}
						${row(__('Reason'), esc(d.reason))}
						${d.erp_link ? row(__('In ERPNext'), `<a href="/app/purchase-receipt/${encodeURIComponent(d.name)}" target="_blank" rel="noopener">${__('Open {0}', [esc(d.name)])}</a>`) : ''}
					</div>
					<table class="qpo-detail-lines"><thead><tr><th>${__('Item')}</th><th>${__('Ordered')}</th><th>${__('This receipt')}</th><th>${__('Amount')}</th></tr></thead><tbody>${lines}</tbody></table>
				</div>`);
			dlg.$wrapper.on('click', 'a[data-order]', e => { e.preventDefault(); dlg.hide(); this.show_details({ name: $(e.currentTarget).attr('data-order') }); });
			if (d.can_decide) {
				const o2 = Object.assign({}, o, { name: d.name, supplier: d.supplier, supplier_name: d.supplier_name, grand_total: d.grand_total, modified: d.modified });
				dlg.set_primary_action(__('Approve'), () => { dlg.hide(); this.approve_receipt(o2); });
				dlg.set_secondary_action_label(__('Reject'));
				dlg.set_secondary_action(() => { dlg.hide(); this.reject(o2, true); });
			}
			dlg.show();
		});
	}

	decide_receipt(o, action, reason) {
		return frappe.call({ method: M + 'decide_receipt', type: 'POST', args: { name: o.name, action, modified: o.modified, reason: reason || '' }, freeze: true })
			.then(r => {
				const ok = r.message.status === 'Approved';
				frappe.show_alert({ message: ok ? __('Receipt {0} approved', [o.name]) : __('Receipt {0} rejected', [o.name]), indicator: ok ? 'green' : 'orange' });
			})
			.always(() => this.load_receipts());
	}

	approve_receipt(o) {
		frappe.confirm(__('Approve receipt {0} for {1}, {2}? It will be submitted with today\'s date.', [esc(o.name), esc(o.supplier_name || o.supplier), usd(o.grand_total)]), () => this.decide_receipt(o, 'approve'));
	}

	add_order_no(o) {
		frappe.prompt({ fieldname: 'order_no', fieldtype: 'Data', label: __('{0} order number', [o.supplier_name || o.supplier]), reqd: 1 }, v => {
			frappe.call({ method: M + 'set_order_number', type: 'POST', args: { name: o.name, order_no: v.order_no } })
				.then(() => frappe.show_alert({ message: __('Order number saved'), indicator: 'green' }))
				.always(() => this.load_orders());
		}, __('Add order number'), __('Save'));
	}

	// ── events ─────────────────────────────────────────────────────────────
	bind() {
		const $r = this.$root;
		$r.on('click', '[data-act]', e => this.act($(e.currentTarget), e));
		$r.on('input change', '[data-f]', e => this.field($(e.currentTarget), e));
		$r.on('input change', '[data-lf]', e => this.line_field($(e.currentTarget), e));
		$r.on('input', '#qpo-sup-search', e => { this.s.sup_q = e.target.value; this.refresh_sup_list(); });
		$r.on('input', '#qpo-item-search', e => {
			this.s.item_q = e.target.value;
			clearTimeout(this.item_timer);
			this.item_timer = setTimeout(() => this.load_items(), 250);
		});
		$r.on('keydown', '.qpo-sup-card .qpo-sup', e => {
			if (e.key === 'Escape') { this.edit({ sup_open: false, sup_q: '' }); this.render(); }
			if (e.key === 'Enter' && e.target.id === 'qpo-sup-search') {
				e.preventDefault();
				if (this.sup_first) this.pick_supplier(this.sup_first.name);
				else if (this.can_add) this.pick_supplier(this.s.sup_q.trim(), true);
			}
		});
		$r.on('keydown', '.qpo-item', e => {
			const l = this.line(this.s.item_open);
			if (e.key === 'Escape' && l) this.close_item(l, 'type');
			if (e.key === 'Enter' && e.target.id === 'qpo-item-search' && l) {
				e.preventDefault();
				const r = this.items, q = clean(this.s.item_q);
				if (!r || r.q !== q || r.loading) return;
				if (r.list.length && (same(r.list[0].item_name, q) || same(r.list[0].item_code, q) || !this.can_add_item)) this.pick_item(l, r.list[0]);
				else if (this.can_add_item) this.new_item(l, q);
			}
		});
		// load more items on scroll
		$r[0].addEventListener('scroll', e => {
			const el = e.target;
			if (!el.classList || !el.classList.contains('qpo-item-list')) return;
			const r = this.items;
			if (r && r.has_more && !r.loading && el.scrollTop + el.clientHeight > el.scrollHeight - 60) this.load_items(true);
		}, true);
		$r.on('blur', '[data-lf="price"], [data-lf="qty"]', e => {
			const l = this.line(+$(e.target).closest('.qpo-line').data('line')), f = $(e.target).data('lf');
			if (l && decimals(l[f]) > 3) { l[f] = String(Math.round(num(l[f]) * 1000) / 1000); e.target.value = l[f]; this.refresh(); }
		});
	}

	act($b, e) {
		const a = $b.data('act'), s = this.s;
		const $line = $b.closest('.qpo-line'), l = $line.length ? this.line(+$line.data('line')) : null;
		if (a === 'tab') {
			const to = $b.data('tab');
			if (s.step === 'done') Object.assign(s, this.empty());
			s.tab = to;
			this.render();
			if (to === 'list') this.load_orders();
			if (to === 'receipts') this.load_receipts();
		} else if (a === 'sup-toggle') { this.edit({ sup_open: !s.sup_open, sup_q: '', item_open: null }); this.render(); }
		else if (a === 'sup-close') { this.edit({ sup_open: false, sup_q: '' }); this.render(); }
		else if (a === 'pick-sup') this.pick_supplier($b.attr('data-name'));
		else if (a === 'add-sup') this.pick_supplier(s.sup_q.trim(), true);
		else if (a === 'item-toggle') { if (s.item_open === l.id) this.close_item(l, 'type'); else this.open_item(l); }
		else if (a === 'item-close') { const o = this.line(s.item_open); if (o) this.close_item(o, 'type'); }
		else if (a === 'pick-item') this.pick_item(this.line(s.item_open), (this.items.list || [])[+$b.data('i')]);
		else if (a === 'add-item') { const o = this.line(s.item_open); if (o) this.new_item(o, clean(s.item_q)); }
		else if (a === 'again') {
			const g = s.again[+$b.data('i')];
			s.lines = s.lines.filter(x => x.name || x.qty || x.price || x.type).concat(this.from_server(g, true));
			this.edit({}); this.render();
		} else if (a === 'add-line') {
			const nl = this.blank_line();
			s.lines.push(nl); this.edit({}); this.open_item(nl);
		} else if (a === 'remove-line') {
			s.lines = s.lines.filter(x => x.id !== l.id);
			if (!s.lines.length) s.lines = [this.blank_line()];
			this.edit({ item_open: null }); this.render();
		}
		else if (a === 'ask') { if (!this.missing().length) { s.step = 'confirm'; this.refresh_aside(); this.$in.find('.qpo-yes').trigger('focus'); } }
		else if (a === 'back') { s.step = 'form'; this.refresh_aside(); }
		else if (a === 'clear') { Object.assign(s, this.empty()); this.render(); }
		else if (a === 'submit') this.submit();
		else if (a === 'filter') { s.filter = $b.data('f'); this.load_orders(); }
		else if (a === 'more') this.load_orders(true);
		else if (a === 'order-again') this.order_again(s.orders[+$b.data('i')]);
		else if (a === 'details') this.show_details(s.orders[+$b.data('i')]);
		else if (a === 'approve') this.approve(s.orders[+$b.data('i')]);
		else if (a === 'reject') this.reject(s.orders[+$b.data('i')]);
		else if (a === 'receive') this.receive(s.orders[+$b.data('i')]);
		else if (a === 'add-no') this.add_order_no(s.orders[+$b.data('i')]);
		else if (a === 'rfilter') { s.rfilter = $b.data('f'); this.load_receipts(); }
		else if (a === 'rmore') this.load_receipts(true);
		else if (a === 'rdetails') this.show_receipt(s.receipts[+$b.data('i')]);
		else if (a === 'rapprove') this.approve_receipt(s.receipts[+$b.data('i')]);
		else if (a === 'rreject') this.reject(s.receipts[+$b.data('i')], true);
	}

	from_server(x, again) {
		return this.blank_line({ name: x.text, item_code: x.item_code, type: x.type || '', qty: again ? '1' : String(x.qty), price: String(x.rate || ''),
			last: x.rate || 0, uom: x.uom, stock: x.is_stock_item, needs_project: x.needs_project ? 1 : 0 });
	}

	pick_supplier(name, is_new) {
		const s = this.s;
		if (is_new) {
			const hit = this.ctx.suppliers.find(x => same(x.name, name) || same(x.supplier_name, name));
			if (hit) { name = hit.name; is_new = false; }
		}
		this.edit({ supplier: name, is_new: !!is_new, sup_open: false, sup_q: '', again: [] });
		this.render();
		this.$in.find('.qpo-sup-btn').first().trigger('focus');
		if (!is_new) this.load_again(name);
	}

	load_again(name) {
		frappe.call({ method: M + 'get_buy_again', args: { supplier: name } }).then(r => {
			if (this.s.supplier !== name) return;
			this.s.again = r.message || [];
			if (this.s.tab === 'new' && this.s.step !== 'done') this.refresh();
		});
	}

	field($f, e) {
		const f = $f.data('f'), s = this.s, v = $f.val();
		if (f === 'q') {
			s.q = v; clearTimeout(this.q_timer);
			this.q_timer = setTimeout(() => this.load_orders(), 300);
			return;
		}
		if (f === 'rq') {
			s.rq = v; clearTimeout(this.rq_timer);
			this.rq_timer = setTimeout(() => this.load_receipts(), 300);
			return;
		}
		if (f === 'file') { if (e.type === 'change') this.upload(e.target); return; }
		if (e.type === 'change' && ['ship', 'tax', 'ref', 'note', 'arrive'].includes(f) && s[f] === v) return;
		this.edit({ [f]: v });
		this.refresh();
	}

	line_field($f) {
		const l = this.line(+$f.closest('.qpo-line').data('line'));
		if (!l) return;
		const f = $f.data('lf'), v = $f.val();
		if (l[f] === v) return;
		l[f] = v;
		this.edit({});
		this.refresh();
	}

	upload(input) {
		const s = this.s, file = input.files && input.files[0];
		input.value = '';
		if (!file) return;
		const ext = (file.name.split('.').pop() || '').toLowerCase();
		if (file.size > MAX_MB * 1024 * 1024 || !(FILE_TYPES.includes(ext) || /^image\//.test(file.type) && ext)) {
			frappe.msgprint(__('Upload an image or PDF up to 10 MB.'));
			return;
		}
		const fd = new FormData();
		fd.append('file', file, file.name);
		fd.append('is_private', 1);
		fd.append('folder', 'Home');
		this.edit({ uploading: true, file: null, file_label: '' });
		this.render();
		fetch('/api/method/upload_file', { method: 'POST', body: fd, headers: { 'X-Frappe-CSRF-Token': frappe.csrf_token, 'Accept': 'application/json' } })
			.then(r => r.json().then(j => ({ ok: r.ok, j })))
			.then(({ ok, j }) => {
				if (!ok || !j.message || !j.message.name) throw new Error('upload');
				Object.assign(s, { file: j.message.name, file_label: file.name });
			})
			.catch(() => frappe.msgprint(__('Upload an image or PDF up to 10 MB.')))
			.finally(() => { s.uploading = false; if (s.tab === 'new' && s.step !== 'done') this.render(); });
	}

	submit() {
		const s = this.s;
		if (s.sending || this.missing().length) return;
		const payload = {
			request_id: s.request_id,
			supplier: s.is_new ? null : s.supplier,
			new_supplier: s.is_new ? s.supplier : null,
			order_no: s.ref.trim(),
			arriving_by: s.arrive,
			warehouse: s.deliver,
			project: this.need_project() ? s.project : null,
			mode_of_payment: s.pay || null,
			shipping: num(s.ship),
			sales_tax: num(s.tax),
			note: s.note.trim(),
			receipt_file: s.file,
			expected_total: this.total(),
			lines: this.used().map(l => ({ item_code: l.item_code, text: clean(l.name), type: l.type.trim(), qty: num(l.qty), rate: num(l.price) })),
		};
		s.sending = true;
		this.refresh_aside();
		frappe.call({ method: M + 'create_order', type: 'POST', args: { payload: JSON.stringify(payload) } })
			.then(r => {
				const d = r.message;
				if (this.ctx.can_approve) this.ctx.pending_count += 1;
				Object.assign(s, this.empty(), { done: d, step: 'done' });
				this.render();
				window.scrollTo({ top: 0 });
			})
			.always(() => {
				// on error everything typed stays; the same request_id is reused for the retry
				if (s.sending) { s.sending = false; s.step = 'form'; this.refresh_aside(); }
			});
	}

	order_again(o) {
		frappe.call({ method: M + 'get_order_again', args: { name: o.name } }).then(r => {
			const d = r.message;
			Object.assign(this.s, this.empty(), {
				tab: 'new',
				supplier: d.supplier || '',
				note: d.note || '',
				lines: d.lines.map(x => this.from_server(x)),
			});
			if (!this.s.lines.length) this.s.lines = [this.blank_line()];
			this.render();
			window.scrollTo({ top: 0 });
			if (d.skipped) frappe.show_alert({ message: __('{0} item(s) can no longer be ordered and were left out.', [d.skipped]), indicator: 'orange' });
			if (d.supplier) this.load_again(d.supplier);
		});
	}
}
})();
