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
	safe: '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><rect x="3" y="3.5" width="18" height="15.5" rx="2.5"/><path d="M6.5 19v2M17.5 19v2M18 9v4.5"/><circle cx="10.5" cy="11.2" r="4"/><path d="M10.5 5.8v2M10.5 14.6v2M5.1 11.2h2M13.9 11.2h2"/></svg>',
	chev: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>',
	x: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>',
	check: '<svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>',
};

const CARDS = [['All', __('All orders')], ['Pending', __('Pending approval')], ['Approved', __('Approved')], ['Rejected', __('Rejected')]];
const RCARDS = [['All', __('All receipts')]].concat(CARDS.slice(1));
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
		this.s = { tab: 'new', step: 'form', act: null, open: '', det: {}, q: '', filter: 'All', orders: [], cards: null, has_more: false, loading: false,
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
			this.reset_lists();
			if (c.can_approve && c.pending_count) this.s.tab = 'list';
			else if (c.can_approve && c.pending_receipts) this.s.tab = 'receipts';
			const t = url_target();
			if (t) { this.open_target(t); return; }
			this.render();
			if (this.s.tab === 'list') this.load_orders();
			if (this.s.tab === 'receipts') this.load_receipts();
		}, () => this.$in.html('<p class="qpo-muted">' + __('Reload the page and try again.') + '</p>'));
	}

	// each visit to a list starts on the default card, with no search and nothing open
	reset_lists() {
		const f = this.ctx.can_approve ? 'Pending' : 'All';
		Object.assign(this.s, { filter: f, rfilter: f, q: '', rq: '', act: null, open: '', det: {} });
	}

	// ── state ──────────────────────────────────────────────────────────────
	blank_line(o) {
		return Object.assign({ id: ++this.uid, name: '', item_code: null, is_new: false, type: '', qty: '', price: '', last: 0,
			uom: '', stock: 0, needs_project: 0 }, o || {});
	}

	// the company this order is for, with its warehouses and projects
	co() { return this.ctx.companies.find(c => c.company === this.s.company) || this.ctx.companies[0]; }

	pick_company(name) {
		const s = this.s;
		if (name === s.company) return;
		this.edit({ company: name, project: '', again: [], sup_open: false, sup_q: '', item_open: null, item_q: '' });
		s.deliver = this.co().default_warehouse;
		this.check_no();
		this.render();
		this.$in.find('.qpo-co [aria-pressed="true"]').trigger('focus');
		if (s.supplier && !s.is_new) this.load_again(s.supplier);
	}

	// a new form keeps the company that was picked last
	empty() {
		this.no_seq = (this.no_seq || 0) + 1;
		clearTimeout(this.no_timer);
		return {
			step: 'form', request_id: uuid(), company: this.co().company, rf: [], rf_open: false, rf_q: '', supplier: '', is_new: false, sup_open: false, sup_q: '',
			item_open: null, item_q: '',
			lines: [this.blank_line()], again: [], ship: '', tax: '', ref: '', dupe: '', arrive: this.ctx.arriving_by,
			deliver: this.co().default_warehouse, project: '', pay: '', file: null, file_label: '', uploading: false,
			note: '', sending: false, done: null, editing: null,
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
		if (used.some(l => !l.item_code && !l.is_new)) out.push(__('Item name'));
		if (used.some(l => !num(l.qty))) out.push(__('Quantity'));
		if (used.some(l => !num(l.price))) out.push(__('Price'));
		if (used.some(l => decimals(l.price) > 3 || decimals(l.qty) > 3)) out.push(__('Use at most 3 decimals'));
		if (!s.arrive || s.arrive < this.ctx.today) out.push(__('Arrival date'));
		if (!s.deliver) out.push(__('Deliver to'));
		if (this.need_project() && !s.project) out.push(__('Project'));
		if (s.dupe) out.push(__('A different order number'));
		if (num(s.tax) && !this.co().sales_tax_ready) out.push(__('Sales tax is not set up. Contact finance.'));
		if (num(s.ship) && !this.co().shipping_ready) out.push(__('Shipping is not set up. Contact finance.'));
		if (s.uploading) out.push(__('Receipt is still uploading'));
		return [...new Set(out)];
	}

	// any edit closes the confirmation
	edit(o) {
		if (o.sup_open || o.item_open) Object.assign(o, { rf_open: false, rf_q: '' });  // one dropdown at a time
		Object.assign(this.s, o, { step: 'form' });
	}

	// ── rendering ──────────────────────────────────────────────────────────
	render() {
		const s = this.s, c = this.ctx;
		const tab = (key, label) => `<button type="button" class="qpo-tab" data-act="tab" data-tab="${key}" aria-pressed="${s.tab === key}">${label}</button>`;
		let body = '';
		if (s.tab === 'new' && s.step === 'done') body = this.html_done();
		else if (s.tab === 'new') body = this.html_form();
		else if (s.tab === 'receipts') body = this.html_receipts();
		else body = this.html_list();
		this.$in.html(`
			<div class="qpo-head">
				<div>
					<h1>${__('Quick Purchase Order')}</h1>
					<p>${esc(c.companies.length > 1 ? __('Signed in as {0}.', [c.user_name]) : __('{0}, signed in as {1}.', [c.company, c.user_name]))}</p>
				</div>
				<div class="qpo-tabs" role="group">${tab('new', __('New order'))}${tab('list', this.tab_label('list'))}${tab('receipts', this.tab_label('receipts'))}</div>
			</div>
			${body}`);
		if (s.tab === 'new' && s.step !== 'done') this.refresh();
		if (s.tab === 'list') this.refresh_orders();
		if (s.tab === 'receipts') this.refresh_receipts();
		if (s.sup_open) setTimeout(() => { const el = this.$in.find('#qpo-sup-search')[0]; if (el) el.focus({ preventScroll: true }); }, 0);
		if (s.rf_open) setTimeout(() => { const el = this.$in.find('#qpo-rf-search')[0]; if (el) el.focus({ preventScroll: true }); }, 0);
		if (s.item_open) setTimeout(() => { const el = this.$in.find('#qpo-item-search')[0]; if (el) el.focus({ preventScroll: true }); }, 0);
	}

	tab_label(key) {
		const n = key === 'list' ? this.ctx.pending_count : this.ctx.pending_receipts;
		return (key === 'list' ? __('Orders') : __('Receipts')) + (n ? `<span class="qpo-tab-badge">${n}<span class="sr-only"> ${__('pending')}</span></span>` : '');
	}

	html_form() {
		const s = this.s, c = this.ctx;
		const opts = (list, sel, blank) => (blank != null ? `<option value="">${esc(blank)}</option>` : '')
			+ list.map(o => { const v = typeof o === 'string' ? o : o.value, t = typeof o === 'string' ? o : o.label;
				return `<option value="${esc(v)}"${v === sel ? ' selected' : ''}>${esc(t)}</option>`; }).join('');
		const co = this.co();
		return `
		<div class="qpo-grid">
			<div class="qpo-main">
				${s.editing ? `
				<section class="qpo-card qpo-editing" role="status">
					<div><h2>${esc(__('Editing {0}', [s.editing.name]))}</h2>
						<p>${s.editing.approval === 'Approved' ? __('This order is approved. When you save, it is cancelled and replaced by a new version that needs approval again.') : __('When you save, the order needs approval again.')}</p></div>
					<button type="button" class="qpo-btn plain" data-act="edit-cancel">${__('Cancel editing')}</button>
				</section>` : ''}
				${c.companies.length > 1 ? `
				<section class="qpo-card">
					<h2 id="qpo-co-label">${__('Which company is buying?')}</h2>
					<div class="qpo-co" role="group" aria-labelledby="qpo-co-label">${c.companies.map(x =>
						`<button type="button" data-act="pick-co" data-name="${esc(x.company)}" aria-pressed="${x.company === co.company}">${esc(x.company)}</button>`).join('')}</div>
				</section>` : ''}
				<section class="qpo-card qpo-sup-card${s.sup_open || s.rf_open ? ' open' : ''}">
					<h2>${__('Where are you buying from?')}</h2>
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
					<div class="qpo-sup qpo-rf">
						<div class="qpo-lb"><span id="qpo-rf-label">${__('Requested for (optional)')}</span>
							<button type="button" class="qpo-sup-btn qpo-rf-btn" data-act="rf-toggle" aria-expanded="${s.rf_open}" aria-labelledby="qpo-rf-label qpo-rf-value"><span id="qpo-rf-value"></span>${SVG.chev}</button></div>
						${s.rf_open ? `
						<div class="qpo-scrim" data-act="rf-close" aria-hidden="true"></div>
						<div class="qpo-pop">
							<div class="qpo-pop-search"><input class="qpo-in-field" id="qpo-rf-search" value="${esc(s.rf_q)}" aria-label="${__('Search users')}" placeholder="${__('Search {0} users', [c.users.length])}" autocomplete="off"></div>
							<div class="qpo-rf-list qpo-pop-list"></div>
						</div>` : ''}
						<div class="qpo-rf-chips"></div>
						<p class="qpo-hint">${__('Only you, these users and the approvers can see the order and its receipts here.')}</p>
					</div>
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
						<label class="qpo-lb"><span class="qpo-ref-label"></span><input class="qpo-in-field" data-f="ref" value="${esc(s.ref)}" placeholder="${__('Add now or after approval')}" autocomplete="off" maxlength="140"></label>
						<label class="qpo-lb">${__('Arriving by')}<input class="qpo-in-field" type="date" data-f="arrive" min="${c.today}" value="${esc(s.arrive)}"></label>
						<label class="qpo-lb">${__('Deliver to')}<select class="qpo-in-field" data-f="deliver">${opts(co.warehouses, s.deliver, s.deliver ? null : __('Choose a warehouse'))}</select></label>
						<label class="qpo-lb qpo-project">${__('Project')}<select class="qpo-in-field" data-f="project">${opts(co.projects.map(p => ({ value: p.name, label: p.name + (p.project_name && p.project_name !== p.name ? ' · ' + p.project_name : '') })), s.project, __('Choose a project'))}</select></label>
					</div>
					<p class="qpo-alert qpo-dupe" role="alert" hidden></p>
					<label class="qpo-lb qpo-pay">${__('How will it be paid?')}<select class="qpo-in-field" data-f="pay">${opts(c.payment_methods, s.pay, __('Not selected'))}</select><span class="qpo-help">${__('Leave empty if not decided yet.')}</span></label>
					<div class="qpo-files">
						<label class="qpo-lb">${__('Screenshot or receipt')}
							<span class="qpo-drop">${esc(s.uploading ? __('Uploading…') : (s.file_label || (s.editing && s.editing.receipt ? __('{0} (choose a file to replace it)', [s.editing.receipt]) : __('Add a photo or PDF'))))}<input type="file" data-f="file" accept="image/*,application/pdf"></span></label>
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
							<div class="qpo-pop-search"><input class="qpo-in-field" id="qpo-item-search" value="${esc(this.s.item_q)}" aria-label="${__('Search items')}" placeholder="${__('Search or type a new item')}" autocomplete="off" maxlength="140"></div>
							<div class="qpo-pop-list qpo-item-list"></div>
						</div>` : ''}
					</div>
				</div>
				<label class="qpo-lb qpo-l-type">${__('Type (optional)')}<input class="qpo-in-field" data-lf="type" value="${esc(l.type)}" placeholder="${__('e.g. Lab supplies')}" autocomplete="off" maxlength="140"></label>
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
		this.refresh_rf();
		if (s.item_open) this.refresh_item_list();
		$in.find('.qpo-ref-label').text(sup && sup.order_no_required ? __('{0} order number (optional)', [s.supplier]) : __('Order number (optional)'));
		$in.find('.qpo-project').toggle(this.need_project());
		$in.find('.qpo-dupe').prop('hidden', !s.dupe).text(s.dupe ? __('This order number is already on {0}. Check Orders before entering it again.', [s.dupe]) : '');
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
			else if (l.item_code && l.stock) hint = __('Stock item. It will be added to inventory when received.');
			$l.find('.qpo-hint').text(hint).toggleClass('warn', warn).toggle(!!hint);
		});
		this.refresh_aside();
	}

	refresh_aside() {
		const s = this.s, missing = this.missing(), total = this.total();
		const rows = this.used().filter(l => l.name.trim()).map(l => [(l.qty || '0') + ' x ' + l.name, usd(cents(num(l.qty) * num(l.price)))]);
		if (num(s.ship)) rows.push([__('Shipping'), usd(num(s.ship))]);
		if (num(s.tax)) rows.push([__('Sales tax'), usd(num(s.tax))]);
		if (s.pay && rows.length) rows.push([__('Payment'), s.pay]);
		if (!rows.length) rows.push([__('No items yet'), '']);
		const confirming = s.step === 'confirm' && !missing.length;
		this.$in.find('.qpo-aside').html(`
			<div>
				<div class="qpo-a-sup">${esc(s.supplier || __('Choose a supplier'))}</div>
				<div class="qpo-a-total">${usd(total)}</div>
				${this.ctx.companies.length > 1 ? `<div class="qpo-a-co">${esc(__('For {0}', [this.co().company]))}</div>` : ''}
			</div>
			<div class="qpo-a-rows">${rows.map(r => `<div><span>${esc(r[0])}</span><span>${esc(r[1])}</span></div>`).join('')}</div>
			${missing.length ? `<div class="qpo-a-missing"><b>${__('Still needed')}</b><ul>${missing.map(m => `<li>${esc(m)}</li>`).join('')}</ul></div>` : ''}
			${confirming ? `
			<div class="qpo-confirm">
				<div><b>${s.editing ? __('Save the changes for {0}?', [usd(total)]) : __('Send this order for {0}?', [usd(total)])}</b><p>${s.editing ? __('An approver must approve it again before you buy.') : __('An approver must approve it. If you edit it later, it must be approved again.')}</p></div>
				<div class="qpo-confirm-btns">
					<button type="button" class="qpo-yes" data-act="submit"${s.sending ? ' disabled' : ''}>${s.sending ? __('Sending…') : __('Yes, send')}</button>
					<button type="button" class="qpo-back" data-act="back"${s.sending ? ' disabled' : ''}>${__('Go back')}</button>
				</div>
			</div>` : `<button type="button" class="qpo-go" data-act="ask"${missing.length ? ' disabled' : ''}>${s.editing ? __('Save and send for approval') : __('Send for approval')}</button>`}
			${s.editing ? '' : `<button type="button" class="qpo-clear" data-act="clear"${s.sending ? ' disabled' : ''}>${__('Clear form')}</button>`}`);
	}

	user_name(u) { const x = this.ctx.users.find(y => y.name === u); return (x && x.full_name) || u; }

	// names, chips and the open list; the search box keeps its focus
	refresh_rf() {
		const s = this.s, q = s.rf_q.trim().toLowerCase();
		this.$in.find('#qpo-rf-value').text(!s.rf.length ? __('Choose users') : (s.rf.length === 1 ? this.user_name(s.rf[0]) : __('{0} users', [s.rf.length])));
		this.$in.find('.qpo-rf-chips').html(s.rf.map(u => `<button type="button" class="qpo-chip" data-act="rf-remove" data-name="${esc(u)}" aria-label="${esc(__('Remove {0}', [this.user_name(u)]))}">${esc(this.user_name(u))}${SVG.x}</button>`).join(''));
		if (!s.rf_open) return;
		const found = this.ctx.users.filter(u => !q || ((u.full_name || '') + ' ' + u.name).toLowerCase().includes(q));
		this.$in.find('.qpo-rf-list').html(found.length ? found.map(u =>
			`<button type="button" class="qpo-sup-row" data-act="rf-pick" data-name="${esc(u.name)}" aria-pressed="${s.rf.includes(u.name)}">${esc(u.full_name || u.name)}<span>${esc(u.name)}</span></button>`).join('')
			: `<div class="qpo-pop-title">${__('No user found')}</div>`);
	}

	toggle_rf(u) {
		const rf = this.s.rf;
		if (!rf.includes(u) && rf.length >= 20) { frappe.show_alert({ message: __('Choose at most {0} users.', [20]), indicator: 'orange' }); return; }
		this.edit({ rf: rf.includes(u) ? rf.filter(x => x !== u) : rf.concat(u) });
		const top = this.$in.find('.qpo-rf-list').scrollTop();
		this.refresh();
		this.$in.find('.qpo-rf-list').scrollTop(top || 0);
		// the list was drawn again: put the focus back, so the keyboard keeps working
		const el = this.$in.find('.qpo-rf-list [data-act="rf-pick"]').get().find(b => b.dataset.name === u);
		if (el && document.activeElement.id !== 'qpo-rf-search') el.focus({ preventScroll: true });
	}

	close_rf() {
		this.edit({ rf_open: false, rf_q: '' });
		this.render();
		this.$in.find('.qpo-rf-btn').trigger('focus');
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
		const row = (x, i) => `<button type="button" class="qpo-sup-row" data-act="pick-item" data-i="${i}" aria-pressed="${l && l.item_code === x.item_code}">${esc(x.item_name)}<span>${esc(x.item_group)}${x.last_rate ? ', ' + __('last {0}', [rate_text(x.last_rate)]) : ''}${x.item_name !== x.item_code ? ', ' + esc(x.item_code) : ''}</span></button>`;
		const bought = r.list.filter(x => x.bought), rest = r.list.filter(x => !x.bought);
		let html = '';
		if (bought.length) html += `<div class="qpo-pop-title">${__('Bought here before')}</div>` + bought.map(x => row(x, r.list.indexOf(x))).join('');
		if (rest.length) html += `<div class="qpo-pop-title">${q ? (r.has_more ? __('{0}+ matches', [r.list.length]) : (r.list.length === 1 ? __('1 match') : __('{0} matches', [r.list.length]))) : __('All items')}</div>` + rest.map(x => row(x, r.list.indexOf(x))).join('');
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
		frappe.call({ method: M + 'search_items', args: { txt: q, company: this.co().company, supplier: s.is_new ? '' : s.supplier, start: more ? this.items.list.length : 0 } })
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
			<div><h2>${d.edited ? __('Changes sent for approval') : __('Sent for approval')}</h2>
				<p>${esc(this.ctx.companies.length > 1 ? __('{0} from {1} for {2}, {3}. Wait for approval before you buy.', [d.name, d.supplier_name || d.supplier, d.company, usd(d.grand_total)]) : __('{0} for {1}, {2}. Wait for approval before you buy.', [d.name, d.supplier_name || d.supplier, usd(d.grand_total)]))}</p></div>
			<div class="qpo-done-btns">
				<button type="button" class="qpo-yes" data-act="tab" data-tab="new">${__('New order')}</button>
				<button type="button" class="qpo-back" data-act="tab" data-tab="list">${__('See orders')}</button>
			</div>
		</section>`;
	}

	// ── orders and receipts ────────────────────────────────────────────────
	html_list() { return this.html_records(this.s.q, 'q'); }
	html_receipts() { return this.html_records(this.s.rq, 'rq'); }

	html_records(q, field) {
		return `
		<div class="qpo-cards" role="group"></div>
		<section class="qpo-card">
			<div class="qpo-list-bar">
				<div><h2 class="qpo-list-title"></h2><p class="qpo-list-scope"></p></div>
				<label class="qpo-lb">${__('Search')}<input class="qpo-in-field" data-f="${field}" value="${esc(q)}" placeholder="${this.ctx.can_approve ? __('Supplier, item, number or user') : __('Supplier, item or number')}" autocomplete="off"></label>
			</div>
			<div class="qpo-rows"></div>
		</section>`;
	}

	row($b) {
		const name = $b.closest('.qpo-order').attr('data-name');
		return (this.s.tab === 'receipts' ? this.s.receipts : this.s.orders).find(o => o.name === name);
	}

	refresh_list() { if (this.s.tab === 'receipts') this.refresh_receipts(); else if (this.s.tab === 'list') this.refresh_orders(); }

	// v: what differs between orders and receipts
	paint(v) {
		const s = this.s, boss = this.ctx.can_approve;
		this.$in.find('.qpo-cards').html(v.labels.map(([k, label]) => {
			const c = (v.cards || {})[k] || { count: 0, total: 0 };
			return `<button type="button" class="qpo-stat look-${k.toLowerCase()}" data-act="filter" data-f="${k}" aria-pressed="${v.filter === k}"><span>${label}</span><b>${v.cards ? c.count : '–'}</b><em>${v.cards ? usd(c.total) : ''}</em></button>`;
		}).join(''));
		this.$in.find('.qpo-list-title').html(v.labels.find(x => x[0] === v.filter)[1]);
		this.$in.find('.qpo-list-scope').text(v.scope);
		const empty = v.q.trim() ? __('Nothing matches your search.') : (v.filter === 'Pending' ? __('Nothing is waiting for approval.') : __('Nothing here yet.'));
		this.$in.find('.qpo-rows').html(
			(!v.rows.length ? `<p class="qpo-muted">${v.loading ? __('Loading…') : empty}</p>` : '')
			+ v.rows.map(o => {
				const act = s.act && s.act.name === o.name ? s.act : null, open = s.open === o.name;
				return `
			<article class="qpo-order" data-name="${esc(o.name)}">
				<div class="qpo-o-row">
					<div class="qpo-o-main">
						<div class="qpo-o-top"><b>${esc(o.supplier_name || o.supplier)}</b><span class="qpo-status look-${String(o.approval).toLowerCase()}">${esc(status_text(o.approval))}</span>${v.state(o) ? `<span class="qpo-o-recv">${esc(v.state(o))}</span>` : ''}</div>
						<div>${esc(v.what(o))}</div>
						<div class="qpo-o-sub">${v.meta(o, boss).filter(Boolean).map(x => x === o.name ? this.number_link(o) : esc(x)).join(', ')}</div>
						${o.receive_in_erp && !o.erp_link ? `<div class="qpo-o-sub">${esc(ERP_TEXT)}</div>` : ''}
					</div>
					<b class="qpo-o-total">${usd(o.grand_total)}</b>
					<div class="qpo-o-btns">${act ? '' : v.buttons(o)}<button type="button" class="qpo-btn text" data-act="details" aria-expanded="${open}">${open ? __('Hide details') : __('Details')}</button>${o.can_safe ? this.safe_btn(o) : ''}${o.status === 'Cancelled' ? '' : `<button type="button" class="qpo-btn text" data-act="print">${__('Print')}</button>`}</div>
				</div>
				${o.reason ? `<p class="qpo-reason"><b>${o.decided_by ? esc(__('Rejected by {0}:', [o.decided_by])) : __('Rejected:')}</b> ${esc(o.reason)}</p>` : ''}
				${act ? this.html_act(o, act) : ''}
				${open ? this.html_details(s.det[o.name]) : ''}
			</article>`;
			}).join('')
			+ (v.more ? `<button type="button" class="qpo-soft-btn qpo-more" data-act="more"${v.loading ? ' disabled' : ''}>${__('Show more')}</button>` : ''));
		if (s.act) this.refresh_act();
	}

	decide_buttons(o) {
		return o.can_decide ? this.start_btn('approve', 'yes', __('Approve')) + this.start_btn('reject', 'no', __('Reject')) : '';
	}

	// the order number opens the Purchase Order, or its details here for users without access to it
	number_link(o) {
		if (this.s.tab !== 'list') return esc(o.name);
		return o.can_open ? `<a class="qpo-no" href="/app/purchase-order/${encodeURIComponent(o.name)}">${esc(o.name)}</a>`
			: `<a class="qpo-no" href="#" data-act="number">${esc(o.name)}</a>`;
	}

	safe_btn(o) {
		const label = o.safe_entry ? __('Open Safe entry {0}', [o.safe_entry]) : __('Create Safe Cash Tracking entry');
		return `<button type="button" class="qpo-btn text qpo-safe${o.safe_entry ? ' has' : ''}" data-act="safe" title="${esc(label)}" aria-label="${esc(label)}">${SVG.safe}</button>`;
	}

	// makes a draft Safe entry from the order and opens it; an order that has one opens that one
	open_safe(o) {
		if (!o || this.safe_busy) return;
		this.safe_busy = true;
		frappe.call({ method: M + 'create_safe_entry', type: 'POST', args: { name: o.name }, freeze: true }).then(r => {
			const d = r.message;
			o.safe_entry = d.name;
			this.refresh_list();
			if (!d.can_open) { frappe.msgprint(__('This order already has Safe entry {0}, made by another user.', [d.name])); return; }
			frappe.show_alert({ message: d.existing ? __('This order already has Safe entry {0}', [d.name]) : __('Draft Safe entry {0} created. Check it and submit.', [d.name]), indicator: d.existing ? 'blue' : 'green' });
			frappe.set_route('Form', 'Safe Cash Tracking', d.name);
		}).always(() => { this.safe_busy = false; });
	}

	start_btn(kind, cls, label) { return `<button type="button" class="qpo-btn ${cls}" data-act="start" data-kind="${kind}">${label}</button>`; }

	co_text(o) { return this.ctx.companies.length > 1 ? o.company : ''; }

	refresh_orders() {
		const s = this.s;
		if (s.tab !== 'list') return;
		this.paint({
			labels: CARDS, cards: s.cards, filter: s.filter, q: s.q, rows: s.orders, loading: s.loading, more: s.has_more,
			scope: this.ctx.can_approve ? __('Orders from all users') : __('Orders you created and orders requested for you'),
			state: o => o.approval === 'Approved' ? __(o.status) : '',
			what: o => o.lines.map(l => fmt_qty(l.qty) + ' x ' + l.text).join(', '),
			meta: (o, boss) => [this.co_text(o), o.name, (boss || !o.mine) && o.requester ? __('by {0}', [o.requester]) : '', (o.requested_for || []).length ? __('for {0}', [o.requested_for.join(', ')]) : '', fmt_date(o.date), o.order_no ? __('order no. {0}', [o.order_no]) : '', o.replaces ? __('replaces {0}', [o.replaces]) : ''],
			buttons: o => this.decide_buttons(o)
				+ (o.can_receive ? this.start_btn('receive', 'blue', __('Create receipt')) : '')
				+ (o.erp_link ? `<a class="qpo-btn blue" href="/app/purchase-order/${encodeURIComponent(o.name)}" target="_blank" rel="noopener" title="${esc(ERP_TEXT)}">${__('Receive in ERPNext')}</a>` : '')
				+ (o.can_add_no ? this.start_btn('ref', 'yes', __('Add order number')) : '')
				+ (o.can_edit ? `<button type="button" class="qpo-btn" data-act="edit-order">${o.approval === 'Rejected' ? __('Edit and resend') : __('Edit')}</button>` : '')
				+ (o.mine && o.approval === 'Approved' ? `<button type="button" class="qpo-btn" data-act="order-again">${__('Order again')}</button>` : ''),
		});
	}

	refresh_receipts() {
		const s = this.s;
		if (s.tab !== 'receipts') return;
		this.paint({
			labels: RCARDS, cards: s.rcards, filter: s.rfilter, q: s.rq, rows: s.receipts, loading: s.rloading, more: s.rhas_more,
			scope: this.ctx.can_approve ? __('Receipts from all users') : __('Receipts you created and receipts of orders requested for you'),
			state: o => ['Pending', 'Approved', 'Rejected', 'Submitted'].includes(o.status)
				? (o.lines.some(l => l.qty < l.ordered_qty) ? __('Part delivery') : __('Full delivery')) : __(o.status),
			what: o => o.lines.map(l => (l.ordered_qty ? __('{0} of {1}', [fmt_qty(l.qty), fmt_qty(l.ordered_qty)]) : fmt_qty(l.qty)) + ' x ' + l.text).join(', '),
			meta: (o, boss) => [this.co_text(o), o.name, o.orders.length ? __('for order {0}', [o.orders.join(', ')]) : '', (boss || !o.mine) && o.requester ? __('by {0}', [o.requester]) : '', fmt_date(o.date)],
			buttons: o => this.decide_buttons(o),
		});
	}

	load_orders(more) {
		const s = this.s, seq = (this.order_seq = (this.order_seq || 0) + 1);
		s.loading = true;
		if (!more) { s.orders = []; s.det = {}; }
		this.refresh_orders();
		frappe.call({ method: M + 'get_orders', args: { search: s.q, status: s.filter === 'All' ? '' : s.filter, start: more ? s.orders.length : 0 } })
			.then(r => {
				if (seq !== this.order_seq) return;
				s.orders = (more ? s.orders : []).concat(r.message.orders);
				s.has_more = r.message.has_more;
				s.cards = r.message.cards;
				this.ctx.pending_count = (s.cards.Pending || {}).count || 0;
				this.$in.find('.qpo-tab[data-tab="list"]').html(this.tab_label('list'));
			})
			.always(() => { if (seq === this.order_seq) { s.loading = false; this.refresh_orders(); if (s.tab === 'list') this.load_details(); } });
	}

	load_receipts(more) {
		const s = this.s, seq = (this.receipt_seq = (this.receipt_seq || 0) + 1);
		s.rloading = true;
		if (!more) { s.receipts = []; s.det = {}; }
		this.refresh_receipts();
		frappe.call({ method: M + 'get_receipts', args: { search: s.rq, status: s.rfilter === 'All' ? '' : s.rfilter, start: more ? s.receipts.length : 0 } })
			.then(r => {
				if (seq !== this.receipt_seq) return;
				s.receipts = (more ? s.receipts : []).concat(r.message.receipts);
				s.rhas_more = r.message.has_more;
				s.rcards = r.message.cards;
				this.ctx.pending_receipts = (s.rcards.Pending || {}).count || 0;
				this.$in.find('.qpo-tab[data-tab="receipts"]').html(this.tab_label('receipts'));
			})
			.always(() => { if (seq === this.receipt_seq) { s.rloading = false; this.refresh_receipts(); if (s.tab === 'receipts') this.load_details(); } });
	}

	// show one record from a link: search for its number and open its details
	open_target(t) {
		this.reset_lists();
		if (t.order) Object.assign(this.s, { tab: 'list', filter: 'All', q: t.order, open: t.order });
		else Object.assign(this.s, { tab: 'receipts', rfilter: 'All', rq: t.receipt, open: t.receipt });
		this.render();
		if (t.order) this.load_orders(); else this.load_receipts();
	}

	// ── details under a row ────────────────────────────────────────────────
	toggle_details(o) {
		this.s.open = this.s.open === o.name ? '' : o.name;
		this.refresh_list();
		this.load_details();
	}

	load_details() {
		const s = this.s, name = s.open, rec = s.tab === 'receipts', det = s.det;
		if (!name || det[name] || !(rec ? s.receipts : s.orders).some(o => o.name === name)) return;
		frappe.call({ method: M + (rec ? 'get_receipt_details' : 'get_order_details'), args: { name } }).then(r => {
			if (s.det !== det) return;  // the list was loaded again
			det[name] = Object.assign({ is_receipt: rec }, r.message);
			if (s.open === name) this.refresh_list();
		}, () => { if (s.det === det && s.open === name) { s.open = ''; this.refresh_list(); } });
	}

	html_details(d) {
		if (!d) return `<div class="qpo-det"><p>${__('Loading…')}</p></div>`;
		const line = (k, t, v) => `<div><span>${esc(k)}${t ? `<small>${esc(t)}</small>` : ''}</span><b>${usd(v)}</b></div>`;
		const fact = (k, v) => v ? `<div><span>${esc(k)}</span><span>${v}</span></div>` : '';
		const decision = d.decided_by ? fact(status_text(d.approval), esc(d.decided_by + ', ' + fmt_date(d.decided_on))) : '';
		const charges = d.charges.map(t => line(t.label, '', t.amount)).join('');
		let lines, facts;
		if (d.is_receipt) {
			lines = d.lines.map(l => line(l.text, __('{0} received of {1} ordered', [fmt_qty(l.qty), fmt_qty(l.ordered_qty)]), l.amount)).join('');
			facts = d.orders.map(n => fact(__('Order'), `<a href="#" data-act="go-order" data-name="${esc(n)}">${esc(n)}</a>`)).join('')
				+ fact(__('Company'), esc(d.company)) + fact(__('Received by'), esc(d.requester)) + fact(__('Warehouse'), esc(d.warehouse)) + decision
				+ (d.erp_link ? fact(__('In ERPNext'), `<a href="/app/purchase-receipt/${encodeURIComponent(d.name)}" target="_blank" rel="noopener">${__('Open {0}', [esc(d.name)])}</a>`) : '');
		} else {
			const got = l => d.approval !== 'Approved' ? '' : [l.received_qty ? __('{0} received', [fmt_qty(l.received_qty)]) : '', l.pending_qty ? __('{0} waiting for approval', [fmt_qty(l.pending_qty)]) : ''].filter(Boolean).join(', ');
			lines = d.lines.map(l => line(__('{0} x {1} at {2}', [fmt_qty(l.qty), l.text, rate_text(l.rate)]), [l.type, got(l)].filter(Boolean).join(', '), l.amount)).join('');
			facts = fact(__('Replaces'), esc(d.replaces)) + fact(__('Company'), esc(d.company)) + fact(__('Requested by'), esc(d.requester)) + fact(__('Requested for'), esc((d.requested_for || []).join(', '))) + fact(__('Arriving by'), esc(fmt_date(d.arriving_by))) + fact(__('Deliver to'), esc(d.warehouse))
				+ fact(__('Project'), esc(d.project)) + fact(__('Payment'), esc(d.payment || __('Not decided')))
				+ fact(__('Attachment'), d.receipt ? `<a href="/api/method/${M}get_receipt?name=${encodeURIComponent(d.name)}" target="_blank" rel="noopener">${esc(d.receipt)}</a>` : __('None'))
				+ fact(__('Note'), esc(d.note || __('None'))) + decision
				+ (d.receipts || []).map(x => fact(x.is_return ? __('Return') : __('Receipt'), (x.on_page ? `<a href="#" data-act="go-receipt" data-name="${esc(x.name)}">${esc(x.name)}</a>`
					: (x.erp_link ? `<a href="/app/purchase-receipt/${encodeURIComponent(x.name)}" target="_blank" rel="noopener">${esc(x.name)}</a>` : esc(x.name))) + ', ' + esc(status_text(x.status).toLowerCase()))).join('')
				+ (d.receive_in_erp ? fact(__('Receiving'), esc(ERP_TEXT + ' ' + d.receive_in_erp)) : '');
		}
		return `<div class="qpo-det"><div class="qpo-det-lines">${lines}${charges}</div><div class="qpo-det-facts">${facts}</div></div>`;
	}

	// ── print ──────────────────────────────────────────────────────────────
	// The tab opens inside the click, else the browser blocks it. It is filled when the details arrive.
	print(o) {
		if (!o) return;
		const rec = this.s.tab === 'receipts', w = window.open('', '_blank');
		if (!w) { frappe.msgprint(__('Allow pop-ups for this site to print.')); return; }
		w.document.write(`<title>${esc(o.name)}</title><p style="font:15px sans-serif;padding:24px">${__('Loading…')}</p>`);
		frappe.call({ method: M + (rec ? 'get_receipt_details' : 'get_order_details'), args: { name: o.name } }).then(r => {
			if (w.closed) return;
			w.document.open();
			w.document.write(this.html_print(r.message, rec));
			w.document.close();
			w.focus();
			setTimeout(() => { if (!w.closed) w.print(); }, 300);
		}, () => w.close());
	}

	html_print(d, rec) {
		const day = v => v ? new Date(String(v).slice(0, 10) + 'T00:00:00').toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' }) : '';
		const fact = (k, v) => v ? `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>` : '';
		const title = rec ? __('Purchase Receipt') : __('Purchase Order');
		const decided = d.decided_by ? `${d.decided_by}, ${day(d.decided_on)}` : '';
		const facts = rec
			? fact(__('Supplier'), d.supplier_name || d.supplier) + fact(__('Receipt date'), day(d.date)) + fact(__('Order'), d.orders.join(', '))
				+ fact(__('Received into'), d.warehouse) + fact(__('Received by'), d.requester) + fact(d.approval === 'Approved' ? __('Approved by') : __('Rejected by'), decided)
			: fact(__('Supplier'), d.supplier_name || d.supplier) + fact(__('Order date'), day(d.date)) + fact(__('Arriving by'), day(d.arriving_by))
				+ fact(__('Deliver to'), d.warehouse) + fact(__('Supplier order number'), d.order_no) + fact(__('Project'), d.project) + fact(__('Payment'), d.payment)
				+ fact(__('Requested by'), d.requester) + fact(__('Requested for'), (d.requested_for || []).join(', ')) + fact(d.approval === 'Approved' ? __('Approved by') : __('Rejected by'), decided);
		const cols = rec ? 6 : 5;
		const rows = d.lines.map((l, i) => `<tr><td>${i + 1}</td><td>${esc(l.text)}${l.item_code && l.item_code !== l.text ? `<small>${esc(l.item_code)}</small>` : ''}</td>${rec ? `<td class="n">${fmt_qty(l.ordered_qty)}</td>` : ''}<td class="n">${fmt_qty(l.qty)} ${esc(l.uom)}</td><td class="n">${rate_text(l.rate)}</td><td class="n">${usd(l.amount)}</td></tr>`).join('');
		const charges = d.charges.map(t => `<tr><td colspan="${cols - 1}" class="n">${esc(t.label)}</td><td class="n">${usd(t.amount)}</td></tr>`).join('');
		return `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>${esc(d.name)}</title><style>
			* { box-sizing: border-box; } body { margin: 0 auto; max-width: 800px; padding: 28px; color: #1f1a29; font: 14px/1.45 -apple-system, "Segoe UI", Arial, sans-serif; }
			header { display: flex; justify-content: space-between; gap: 20px; padding-bottom: 14px; border-bottom: 2px solid #4d129e; } h1 { margin: 0; font-size: 22px; } header div:last-child { text-align: right; } header b { font-size: 16px; }
			.state { margin: 16px 0 0; padding: 9px 12px; border: 2px solid #8f2f0c; color: #8f2f0c; font-weight: 700; }
			dl { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px 20px; margin: 18px 0; } dt { color: #565065; font-size: 12px; } dd { margin: 0; font-weight: 600; overflow-wrap: anywhere; }
			table { width: 100%; border-collapse: collapse; } th, td { padding: 8px 6px; border-bottom: 1px solid #d9d2e4; text-align: left; vertical-align: top; } th { color: #565065; font-size: 12px; } .n { text-align: right; white-space: nowrap; } td small { display: block; color: #565065; }
			tfoot td { font-size: 16px; font-weight: 700; border-bottom: 0; } tr { break-inside: avoid; } .note { margin-top: 18px; white-space: pre-wrap; overflow-wrap: anywhere; } @page { margin: 14mm; } @media print { body { padding: 0; max-width: none; } }
			</style></head><body>
			<header><div><h1>${esc(d.company)}</h1></div><div><b>${esc(title)}</b><br>${esc(d.name)}</div></header>
			${d.approval === 'Approved' ? '' : `<p class="state">${d.approval === 'Rejected' ? esc(__('Rejected. {0}', [d.reason || ''])) : esc(__('Pending approval. Not approved yet.'))}</p>`}
			<dl>${facts}</dl>
			<table><thead><tr><th>#</th><th>${__('Item')}</th>${rec ? `<th class="n">${__('Ordered')}</th>` : ''}<th class="n">${rec ? __('Received') : __('Qty')}</th><th class="n">${__('Price each')}</th><th class="n">${__('Amount')}</th></tr></thead>
			<tbody>${rows}${charges}</tbody><tfoot><tr><td colspan="${cols - 1}" class="n">${__('Total')}</td><td class="n">${usd(d.grand_total)}</td></tr></tfoot></table>
			${d.note ? `<p class="note"><b>${__('Note')}:</b> ${esc(d.note)}</p>` : ''}</body></html>`;
	}

	// ── approve, reject, create receipt, add order number: one panel under the row ──
	start_act(o, kind) {
		const s = this.s, a = { name: o.name, kind, supplier: o.supplier, text: '', dupe: '', busy: false };
		const show = () => {
			s.act = a;
			this.refresh_list();
			const el = this.$in.find('.qpo-act input')[0] || this.$in.find('.qpo-act [data-act="act-go"]')[0];
			if (el) el.focus({ preventScroll: true });
		};
		if (kind !== 'receive') { show(); return; }
		const seq = this.order_seq;
		frappe.call({ method: M + 'get_order_details', args: { name: o.name } }).then(r => {
			if (s.tab !== 'list' || seq !== this.order_seq) return;
			const d = r.message;
			if (!d.can_receive) { frappe.msgprint(d.receive_in_erp ? ERP_TEXT : __('This order has changed. Refresh and review it again.')); this.load_orders(); return; }
			Object.assign(a, { warehouse: d.warehouse, request_id: uuid(),  // the id is reused if the same panel sends twice
				lines: d.lines.filter(l => l.open_qty > 0).map(l => ({ name: l.name, text: l.text, open_qty: l.open_qty, val: String(l.open_qty) })) });
			show();
		});
	}

	html_act(o, a) {
		const rec = this.s.tab === 'receipts';
		const main = (title, text, more) => `<div class="qpo-act-main${more ? ' wide' : ''}"><b>${esc(title)}</b><p>${esc(text)}</p>${more || ''}</div>`;
		const input = label => `<label class="qpo-lb qpo-act-main">${esc(label)}<input class="qpo-in-field" data-act-text value="${esc(a.text)}" maxlength="140" autocomplete="off"></label>`;
		let body, label, cls = 'yes';
		if (a.kind === 'approve') {
			body = rec ? main(__('Approve this receipt for {0}?', [usd(o.grand_total)]), __('The receipt will be submitted with today\'s date and stock items added to inventory.'))
				: main(__('Approve {0} to {1}?', [usd(o.grand_total), o.supplier_name || o.supplier]), __('The purchase order will be submitted.'));
			label = __('Yes, approve');
		} else if (a.kind === 'reject') {
			body = input(__('Reason for rejecting')); label = rec ? __('Reject receipt') : __('Reject order'); cls = 'red';
		} else if (a.kind === 'ref') {
			body = input(__('{0} order number', [o.supplier_name || o.supplier])); label = __('Save number');
		} else {
			body = main(__('Receive into {0}', [a.warehouse || '']), __('Enter what arrived. Lower a quantity for a part delivery. An approver must approve the receipt.'),
				a.lines.map((l, i) => `<label class="qpo-rec"><span>${esc(l.text)}</span><input class="qpo-in-field" inputmode="decimal" data-rec="${i}" value="${esc(l.val)}" autocomplete="off"><span>${__('of {0} open', [fmt_qty(l.open_qty)])}</span></label>`).join(''));
			label = __('Send for approval'); cls = 'blue';
		}
		return `<div class="qpo-act">${body}<div class="qpo-o-btns"><button type="button" class="qpo-btn ${cls}" data-act="act-go">${label}</button><button type="button" class="qpo-btn plain" data-act="act-cancel">${__('Cancel')}</button></div></div>
			<p class="qpo-act-err" role="alert" hidden></p>`;
	}

	rec_qty(l) { const t = String(l.val).trim().replace(/,/g, ''); return t === '' ? 0 : Number(t); }

	// button state and message only, so the input keeps focus while typing
	refresh_act() {
		const a = this.s.act;
		if (!a) return;
		let err = '', blocked = a.busy;
		if (a.kind === 'reject' || a.kind === 'ref') {
			if (!a.text.trim() || a.dupe) blocked = true;
			if (a.dupe) err = __('This order number is already on {0}.', [a.dupe]);
		} else if (a.kind === 'receive') {
			const q = a.lines.map(l => this.rec_qty(l));
			if (q.some(n => !isFinite(n) || n < 0)) err = __('Enter a quantity of 0 or more.');
			else if (q.some((n, i) => n > a.lines[i].open_qty)) err = __('You cannot receive more than the open quantity.');
			if (err || !q.some(n => n > 0)) blocked = true;
		}
		this.$in.find('.qpo-act [data-act="act-go"]').prop('disabled', blocked);
		this.$in.find('.qpo-act [data-act="act-cancel"]').prop('disabled', a.busy);
		this.$in.find('.qpo-act-err').prop('hidden', !err).text(err);
	}

	run_act(o) {
		const s = this.s, a = s.act, rec = s.tab === 'receipts';
		if (!a || a.busy || !o) return;
		let method, args, done;
		if (a.kind === 'receive') {
			method = 'create_receipt';
			args = { name: a.name, request_id: a.request_id, lines: JSON.stringify(a.lines.map(l => ({ name: l.name, qty: this.rec_qty(l), open_qty: l.open_qty }))) };
			done = m => { this.ctx.pending_receipts += 1; this.$in.find('.qpo-tab[data-tab="receipts"]').html(this.tab_label('receipts')); return [__('Receipt {0} sent for approval', [m.receipt]), 'green']; };
		} else if (a.kind === 'ref') {
			method = 'set_order_number'; args = { name: a.name, order_no: a.text.trim() };
			done = () => [__('Order number saved'), 'green'];
		} else {
			method = rec ? 'decide_receipt' : 'decide_order';
			args = { name: a.name, action: a.kind, modified: o.modified, reason: a.text.trim() };
			done = m => m.status === 'Approved' ? [__('{0} approved', [a.name]), 'green'] : [__('{0} rejected', [a.name]), 'orange'];
		}
		a.busy = true;
		this.refresh_act();
		frappe.call({ method: M + method, type: 'POST', args, freeze: true }).then(r => {
			if (s.act === a) s.act = null;
			const [message, indicator] = done(r.message);
			frappe.show_alert({ message, indicator });
			if (rec) this.load_receipts(); else this.load_orders();
		}, () => {
			// the server showed why. A typed number stays to be corrected; otherwise show the current record
			a.busy = false;
			if (a.kind === 'ref') { this.refresh_act(); return; }
			if (s.act === a) s.act = null;
			if (rec) this.load_receipts(); else this.load_orders();
		});
	}

	// ── events ─────────────────────────────────────────────────────────────
	bind() {
		const $r = this.$root;
		$r.on('click', '[data-act]', e => this.act($(e.currentTarget), e));
		$r.on('input change', '[data-f]', e => this.field($(e.currentTarget), e));
		$r.on('input change', '[data-lf]', e => this.line_field($(e.currentTarget), e));
		$r.on('input', '#qpo-sup-search', e => { this.s.sup_q = e.target.value; this.refresh_sup_list(); });
		$r.on('input', '#qpo-rf-search', e => { this.s.rf_q = e.target.value; this.refresh_rf(); });
		$r.on('keydown', '.qpo-rf', e => {
			if (e.key === 'Escape' && this.s.rf_open) this.close_rf();
			if (e.key === 'Enter' && e.target.id === 'qpo-rf-search') {
				e.preventDefault();
				const first = this.$in.find('.qpo-rf-list [data-act="rf-pick"]')[0];
				if (first && this.s.rf_q.trim()) this.toggle_rf(first.dataset.name);
			}
		});
		$r.on('input', '#qpo-item-search', e => {
			this.s.item_q = e.target.value;
			clearTimeout(this.item_timer);
			this.item_timer = setTimeout(() => this.load_items(), 250);
		});
		$r.on('keydown', '.qpo-sup-card .qpo-sup:not(.qpo-rf)', e => {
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
		// the inline panel under an order or receipt
		$r.on('input', '[data-act-text]', e => { this.s.act.text = e.target.value; this.s.act.dupe = ''; this.refresh_act(); this.check_act_no(); });
		$r.on('input', '[data-rec]', e => { this.s.act.lines[+e.target.dataset.rec].val = e.target.value; this.refresh_act(); });
		$r.on('keydown', '.qpo-act input', e => {
			if (e.key === 'Escape') { this.s.act = null; this.refresh_list(); }
			if (e.key === 'Enter') { e.preventDefault(); this.$in.find('.qpo-act [data-act="act-go"]:not(:disabled)').trigger('click'); }
		});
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
			this.reset_lists();
			this.render();
			if (to === 'list') this.load_orders();
			if (to === 'receipts') this.load_receipts();
		} else if (a === 'sup-toggle') { this.edit({ sup_open: !s.sup_open, sup_q: '', item_open: null }); this.render(); }
		else if (a === 'rf-toggle') { if (s.rf_open) this.close_rf(); else { this.edit({ rf_open: true, rf_q: '', sup_open: false, sup_q: '', item_open: null, item_q: '' }); this.render(); } }
		else if (a === 'rf-close') this.close_rf();
		else if (a === 'rf-pick' || a === 'rf-remove') this.toggle_rf($b.attr('data-name'));
		else if (a === 'pick-co') this.pick_company($b.attr('data-name'));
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
		else if (a === 'filter') {
			const rec = s.tab === 'receipts';
			s[rec ? 'rfilter' : 'filter'] = $b.data('f'); s.act = null;
			if (rec) this.load_receipts(); else this.load_orders();
		}
		else if (a === 'more') { if (s.tab === 'receipts') this.load_receipts(true); else this.load_orders(true); }
		else if (a === 'order-again') this.order_again(this.row($b));
		else if (a === 'edit-order') this.edit_order(this.row($b));
		else if (a === 'edit-cancel') { if (s.sending) return; Object.assign(s, this.empty(), { tab: 'list' }); this.reset_lists(); this.render(); this.load_orders(); }
		else if (a === 'number') { e.preventDefault(); this.toggle_details(this.row($b)); }
		else if (a === 'details') this.toggle_details(this.row($b));
		else if (a === 'print') this.print(this.row($b));
		else if (a === 'safe') this.open_safe(this.row($b));
		else if (a === 'start') this.start_act(this.row($b), $b.data('kind'));
		else if (a === 'act-cancel') { s.act = null; this.refresh_list(); }
		else if (a === 'act-go') this.run_act(this.row($b));
		else if (a === 'go-order') { e.preventDefault(); this.open_target({ order: $b.attr('data-name') }); }
		else if (a === 'go-receipt') { e.preventDefault(); this.open_target({ receipt: $b.attr('data-name') }); }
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
		this.check_no();
		this.render();
		this.$in.find('.qpo-sup-btn').first().trigger('focus');
		if (!is_new) this.load_again(name);
	}

	load_again(name) {
		const company = this.co().company;
		frappe.call({ method: M + 'get_buy_again', args: { supplier: name, company } }).then(r => {
			if (this.s.supplier !== name || this.co().company !== company) return;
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
		if (f === 'ref') this.check_no();
		this.refresh();
	}

	// no company: the server uses the company of the excluded order
	find_no(supplier, no, exclude, company) {
		if (!supplier || !no) return Promise.resolve('');
		return frappe.call({ method: M + 'find_order_no', args: { supplier, order_no: no, exclude: exclude || '', company: company || '' } }).then(r => r.message || '');
	}

	// warn while typing; the server checks again when the order is sent
	check_no() {
		const s = this.s, seq = (this.no_seq = (this.no_seq || 0) + 1);
		s.dupe = '';
		clearTimeout(this.no_timer);
		if (!s.ref.trim() || !s.supplier || s.is_new) return;
		this.no_timer = setTimeout(() => this.find_no(s.supplier, s.ref.trim(), s.editing ? s.editing.name : '', this.co().company).then(hit => {
			if (seq !== this.no_seq) return;
			s.dupe = hit;
			if (s.tab === 'new' && s.step !== 'done') { if (hit) s.step = 'form'; this.refresh(); }
		}), 350);
	}

	check_act_no() {
		const a = this.s.act;
		clearTimeout(this.act_timer);
		if (!a || a.kind !== 'ref' || !a.text.trim()) return;
		const text = a.text;
		this.act_timer = setTimeout(() => this.find_no(a.supplier, text.trim(), a.name).then(hit => {
			if (this.s.act !== a || a.text !== text) return;
			a.dupe = hit;
			this.refresh_act();
		}), 350);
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
			company: this.co().company,
			supplier: s.is_new ? null : s.supplier,
			new_supplier: s.is_new ? s.supplier : null,
			requested_for: s.rf,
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
		const ed = s.editing, args = { payload: JSON.stringify(payload) };
		if (ed) Object.assign(args, { name: ed.name, modified: ed.modified });
		frappe.call({ method: M + (ed ? 'update_order' : 'create_order'), type: 'POST', args })
			.then(r => {
				const d = r.message;
				if (this.ctx.can_approve && !(ed && ed.approval === 'Pending')) this.ctx.pending_count += 1;
				Object.assign(s, this.empty(), { done: d, step: 'done' });
				this.render();
				window.scrollTo({ top: 0 });
			})
			.always(() => {
				// on error everything typed stays; the same request_id is reused for the retry
				if (s.sending) { s.sending = false; s.step = 'form'; this.refresh_aside(); }
			});
	}

	// opens the order in the form; nothing changes until it is saved
	edit_order(o) {
		if (!o) return;
		frappe.call({ method: M + 'get_order_for_edit', args: { name: o.name }, freeze: true }).then(r => {
			const d = r.message, s = this.s;
			s.company = d.company;  // before empty(): it sets this company's warehouse
			Object.assign(s, this.empty(), {
				tab: 'new', act: null,
				editing: { name: d.name, modified: d.modified, approval: d.approval, receipt: d.receipt },
				supplier: d.supplier || '', rf: d.requested_for, ref: d.order_no, arrive: d.arriving_by,
				deliver: d.warehouse, project: d.project, pay: d.payment, note: d.note,
				ship: d.shipping ? String(d.shipping) : '', tax: d.sales_tax ? String(d.sales_tax) : '',
				lines: d.lines.map(x => this.from_server(x)),
			});
			if (!s.lines.length) s.lines = [this.blank_line()];
			this.render();
			window.scrollTo({ top: 0 });
			if (d.skipped) frappe.show_alert({ message: __('{0} item(s) can no longer be ordered and were left out.', [d.skipped]), indicator: 'orange' });
			if (d.supplier) this.load_again(d.supplier);
		});
	}

	order_again(o) {
		frappe.call({ method: M + 'get_order_again', args: { name: o.name } }).then(r => {
			const d = r.message;
			this.s.company = d.company;  // before empty(): it sets this company's warehouse
			Object.assign(this.s, this.empty(), {
				tab: 'new',
				supplier: d.supplier || '',
				note: d.note || '',
				rf: d.requested_for || [],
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
