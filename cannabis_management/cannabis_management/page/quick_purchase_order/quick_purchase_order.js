// Copyright (c) 2026, alltechvirtual.com and contributors
// Quick Purchase Order: record what was bought; the server creates and submits a standard
// Purchase Order. Layout follows the approved "Quick Purchase Order for Leo" design.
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
const same = (a, b) => String(a || '').toLowerCase() === String(b || '').toLowerCase();
const fmt_date = d => { if (!d) return ''; const x = new Date(d + 'T00:00:00'); return x.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }); };
const fmt_qty = n => (+n || 0).toLocaleString('en-US', { maximumFractionDigits: 3 });

const SVG = {
	chev: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>',
	x: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>',
	check: '<svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>',
};

frappe.pages['quick-purchase-order'].on_page_load = function (wrapper) {
	frappe.ui.make_app_page({ parent: wrapper, title: __('Quick Purchase Order'), single_column: true });
	$(wrapper).addClass('mg-glass-page qpo-page');
	wrapper.qpo = new QuickPO(wrapper);
};

frappe.pages['quick-purchase-order'].on_page_show = function (wrapper) {
	if (wrapper.qpo && wrapper.qpo.ctx && wrapper.qpo.s.tab === 'list') wrapper.qpo.load_orders();
};

class QuickPO {
	constructor(wrapper) {
		this.$main = $(wrapper).find('.layout-main-section');
		this.uid = 0;
		this.s = { tab: 'new', step: 'form', q: '', filter: 'All', orders: [], has_more: false, loading: false };
		this.$main.html('<div class="qpo mg" data-mg-native><div class="mg-bg" aria-hidden="true"><i></i></div><div class="qpo-in"><p class="qpo-muted">' + __('Loading…') + '</p></div></div>');
		this.$root = this.$main.find('.qpo');
		this.$in = this.$root.find('.qpo-in');
		this.bind();
		frappe.call(M + 'get_context').then(r => {
			this.ctx = r.message;
			this.types = {};
			(this.ctx.item_types || []).forEach(t => { this.types[t.key] = t; });
			this.sup_by_name = {};
			this.ctx.suppliers.forEach(x => { this.sup_by_name[x.name] = x; });
			Object.assign(this.s, this.empty());
			this.render();
		}, () => this.$in.html('<p class="qpo-muted">' + __('Reload the page and try again.') + '</p>'));
	}

	// ── state ──────────────────────────────────────────────────────────────
	blank_line(o) {
		const first = (this.ctx.item_types[0] || {}).key || '';
		return Object.assign({ id: ++this.uid, name: '', type: first, qty: '', price: '', last: 0, item_code: null, uom: '', stock: 0, found: [], searched: '' }, o || {});
	}

	empty() {
		return {
			tab: 'new', step: 'form', request_id: uuid(), supplier: '', is_new: false, sup_open: false, sup_q: '',
			lines: [this.blank_line()], again: [], ship: '', tax: '', ref: '', arrive: this.ctx.arriving_by,
			deliver: this.ctx.default_warehouse, project: '', pay: '', file: null, file_label: '', uploading: false,
			note: '', sending: false, done: null,
		};
	}

	line(id) { return this.s.lines.find(l => l.id === id); }
	used() { return this.s.lines.filter(l => l.name.trim() || l.qty || l.price); }
	sup() { return this.sup_by_name[this.s.supplier] || null; }

	total() {
		const sub = this.used().reduce((t, l) => t + cents(num(l.qty) * num(l.price)), 0);
		return cents(sub + num(this.s.ship) + num(this.s.tax));
	}

	need_project() { return this.used().some(l => (this.types[l.type] || {}).requires_project); }

	missing() {
		const s = this.s, used = this.used(), out = [];
		const sup = this.sup();
		if (!s.supplier) out.push(__('Supplier'));
		if (!used.length) out.push(__('At least one item'));
		if (used.some(l => !l.name.trim())) out.push(__('Item name'));
		if (used.some(l => !num(l.qty))) out.push(__('Quantity'));
		if (used.some(l => !num(l.price))) out.push(__('Price'));
		if (used.some(l => decimals(l.price) > 3 || decimals(l.qty) > 3)) out.push(__('Use at most 3 decimals'));
		used.forEach(l => {
			const t = this.types[l.type];
			if (!t || !t.ready) out.push(__('This item type is not set up. Contact finance.'));
			else if (t.select_from_items && !l.item_code) out.push(__('Select an item from the list for {0}.', [t.label]));
			else if (!l.item_code && l.name.trim()) out.push(__('Pick or create the item "{0}"', [l.name.trim()]));
		});
		if (sup && sup.order_no_required && !s.ref.trim()) out.push(__('Order number'));
		if (!s.arrive || s.arrive < this.ctx.today) out.push(__('Arrival date'));
		if (!s.deliver) out.push(__('Deliver to'));
		if (this.need_project() && !s.project) out.push(__('Project'));
		if (num(s.tax) && !this.ctx.sales_tax_ready) out.push(__('Sales tax is not set up. Contact finance.'));
		if (num(s.ship) && !this.ctx.shipping_ready) out.push(__('Shipping is not set up. Contact finance.'));
		if (this.ctx.limit && this.total() > this.ctx.limit) out.push(__('This order is above your limit of {0}. Contact finance.', [usd(this.ctx.limit)]));
		if (s.uploading) out.push(__('Receipt is still uploading'));
		return [...new Set(out)];
	}

	// any edit closes the confirmation
	edit(o) { Object.assign(this.s, o, { step: 'form' }); }

	// ── rendering ──────────────────────────────────────────────────────────
	render() {
		const s = this.s;
		const tab = (key, label) => `<button type="button" class="qpo-tab" data-act="tab" data-tab="${key}" aria-pressed="${s.tab === key}">${label}</button>`;
		let body = '';
		if (s.tab === 'new' && s.step === 'done') body = this.html_done();
		else if (s.tab === 'new') body = this.html_form();
		else body = this.html_list();
		this.$in.html(`
			<div class="qpo-head">
				<div>
					<h1>${__('Quick Purchase Order')}</h1>
					<p>${esc(this.ctx.company)}</p>
				</div>
				<div class="qpo-tabs" role="group">${tab('new', __('New order'))}${tab('list', __('My orders ({0})', [this.ctx.order_count]))}</div>
			</div>
			${body}`);
		if (s.tab === 'new' && s.step !== 'done') this.refresh();
		if (s.sup_open) setTimeout(() => { const el = this.$in.find('#qpo-sup-search')[0]; if (el) el.focus({ preventScroll: true }); }, 0);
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
					<h2>${__('Where did you buy it?')}</h2>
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

				<section class="qpo-card">
					<h2>${__('What did you buy?')}</h2>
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
						<label class="qpo-lb"><span class="qpo-ref-label"></span><input class="qpo-in-field" data-f="ref" value="${esc(s.ref)}" placeholder="${__('From your confirmation')}" autocomplete="off" maxlength="140"></label>
						<label class="qpo-lb">${__('Arriving by')}<input class="qpo-in-field" type="date" data-f="arrive" min="${c.today}" value="${esc(s.arrive)}"></label>
						<label class="qpo-lb">${__('Deliver to')}<select class="qpo-in-field" data-f="deliver">${opts(c.warehouses, s.deliver)}</select></label>
						<label class="qpo-lb qpo-project">${__('Project')}<select class="qpo-in-field" data-f="project">${opts(c.projects.map(p => ({ value: p.name, label: p.name + (p.project_name && p.project_name !== p.name ? ' · ' + p.project_name : '') })), s.project, __('Choose a project'))}</select></label>
					</div>
					<label class="qpo-lb qpo-pay">${__('How was it paid?')}<select class="qpo-in-field" data-f="pay">${opts(c.payment_methods, s.pay, __('Not selected'))}</select><span class="qpo-help">${__('Leave empty if it is not paid yet.')}</span></label>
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
		const types = this.ctx.item_types.map(t => `<option value="${esc(t.key)}"${t.key === l.type ? ' selected' : ''}>${esc(t.label)}</option>`).join('');
		return `
		<div class="qpo-line" data-line="${l.id}">
			<div class="qpo-line-row">
				<label class="qpo-lb qpo-l-name">${__('Item')}<input class="qpo-in-field" data-lf="name" value="${esc(l.name)}" placeholder="${__('Search or create an item')}" autocomplete="off" maxlength="140"></label>
				<label class="qpo-lb qpo-l-type">${__('Type')}<select class="qpo-in-field" data-lf="type">${types}</select></label>
				<label class="qpo-lb qpo-l-qty"><span class="qpo-qty-label"></span><input class="qpo-in-field" data-lf="qty" inputmode="decimal" value="${esc(l.qty)}" placeholder="0"></label>
				<label class="qpo-lb qpo-l-price">${__('Price each ($)')}<input class="qpo-in-field" data-lf="price" inputmode="decimal" value="${esc(l.price)}" placeholder="0.00"></label>
				<div class="qpo-l-total"></div>
				<button type="button" class="qpo-x" data-act="remove-line" aria-label="${__('Remove item')}">${SVG.x}</button>
			</div>
			<div class="qpo-found"></div>
			<p class="qpo-hint"></p>
		</div>`;
	}

	// parts that change while the user types: updated in place, so inputs keep focus
	refresh() {
		const s = this.s, c = this.ctx, $in = this.$in, sup = this.sup();
		if (s.sup_open) this.refresh_sup_list();
		$in.find('.qpo-ref-label').text(sup && sup.order_no_required ? __('{0} order number', [s.supplier]) : __('Order number (if any)'));
		$in.find('.qpo-project').toggle(this.need_project());
		// buy again
		const again = s.again || [];
		$in.find('.qpo-again').html(again.length ? `<span>${__('Buy again:')}</span>` + again.map((a, i) =>
			`<button type="button" class="qpo-chip" data-act="again" data-i="${i}">+ ${esc(a.text)}</button>`).join('') : '');
		// lines
		s.lines.forEach(l => {
			const $l = $in.find(`.qpo-line[data-line="${l.id}"]`);
			const t = this.types[l.type] || {};
			$l.find('.qpo-qty-label').text(l.uom && l.uom !== 'Nos' ? __('Qty ({0})', [l.uom.toLowerCase()]) : __('Qty'));
			$l.find('.qpo-l-total').text(usd(cents(num(l.qty) * num(l.price))));
			const found = l.item_code ? [] : (l.found || []);
			const txt = l.name.trim();
			const can_create = !l.item_code && txt.length >= 2 && l.searched === txt && !t.select_from_items;
			$l.find('.qpo-found').html(found.map((f, i) => `<button type="button" class="qpo-sugg" data-act="use" data-i="${i}"><b>${esc(f.item_name)}</b>${f.last_rate ? ` <span>${__('last {0}', [rate_text(f.last_rate)])}</span>` : ''}</button>`).join('')
				+ (can_create ? `<button type="button" class="qpo-sugg qpo-create" data-act="create-item">+ ${__('Create a new item "{0}"', [esc(txt)])}</button>` : ''));
			$l.find('[data-lf="name"]').toggleClass('linked', !!l.item_code);
			const p = num(l.price), up = l.last && p ? (p - l.last) / l.last : 0;
			let hint = '', warn = false;
			if (!t.ready && t.key) { hint = __('This item type is not set up. Contact finance.'); warn = true; }
			else if (Math.abs(up) >= 0.05) { hint = __('{0}% {1} the last price, {2}', [Math.round(Math.abs(up) * 100), up > 0 ? __('above') : __('below'), rate_text(l.last)]); warn = true; }
			else if (t.select_from_items && !l.item_code && l.name.trim()) { hint = __('Select an item from the list for {0}.', [t.label]); warn = true; }
			else if (l.item_code && l.stock) hint = __('Stock item {0}. It will be added to inventory when received.', [l.item_code]);
			else if (l.item_code) hint = __('Item {0}.', [l.item_code]);
			else if (txt.length >= 2 && l.searched === txt && !found.length) hint = __('Not in the item list. Create it to order it.');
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
				<div><b>${__('Submit this order for {0}?', [usd(total)])}</b><p>${__("You can't edit it after this.")}</p></div>
				<div class="qpo-confirm-btns">
					<button type="button" class="qpo-yes" data-act="submit"${s.sending ? ' disabled' : ''}>${s.sending ? __('Submitting…') : __('Yes, submit')}</button>
					<button type="button" class="qpo-back" data-act="back"${s.sending ? ' disabled' : ''}>${__('Go back')}</button>
				</div>
			</div>` : `<button type="button" class="qpo-go" data-act="ask"${missing.length ? ' disabled' : ''}>${__('Create purchase order')}</button>`}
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
		this.$in.find('.qpo-pop-list').html(groups.filter(g => g[1].length || sl).map(g =>
			`<div class="qpo-pop-title">${esc(g[0])}</div>${g[1].map(row).join('')}`).join('')
			+ (this.can_add ? `<button type="button" class="qpo-add-sup" data-act="add-sup">+ ${__('Add "{0}" as a new supplier', [esc(sq)])}</button>` : ''));
	}

	html_done() {
		const d = this.s.done;
		return `
		<section class="qpo-card qpo-done" role="status">
			<span class="qpo-done-icon">${SVG.check}</span>
			<div><h2>${__('Purchase order created')}</h2>
				<p>${esc(d.name)} ${__('for')} ${esc(d.supplier_name || d.supplier)}, ${usd(d.grand_total)}</p></div>
			<div class="qpo-done-btns">
				<button type="button" class="qpo-yes" data-act="tab" data-tab="new">${__('New order')}</button>
				<button type="button" class="qpo-back" data-act="tab" data-tab="list">${__('See my orders')}</button>
			</div>
		</section>`;
	}

	html_list() {
		const s = this.s;
		const chips = ['All', 'On the way', 'Received'].map(n =>
			`<button type="button" class="qpo-filter" data-act="filter" data-f="${n}" aria-pressed="${s.filter === n}">${__(n)}</button>`).join('');
		return `
		<section class="qpo-card">
			<div class="qpo-list-bar">
				<label class="qpo-lb">${__('Search my orders')}<input class="qpo-in-field" data-f="q" value="${esc(s.q)}" placeholder="${__('Supplier, item or order number')}" autocomplete="off"></label>
				<div class="qpo-filters">${chips}</div>
			</div>
			<div class="qpo-orders"></div>
		</section>`;
	}

	refresh_orders() {
		const s = this.s;
		const tone = { 'Received': 'good', 'Partly received': 'info', 'Cancelled': 'bad', 'Closed': 'muted' };
		const html = s.orders.map((o, i) => `
			<div class="qpo-order">
				<div class="qpo-o-main"><b>${esc(o.supplier_name || o.supplier)}</b>
					<div>${esc(o.lines.map(l => fmt_qty(l.qty) + ' x ' + l.text).join(', '))}</div>
					<div class="qpo-o-sub">${esc(o.name)}, ${esc(fmt_date(o.date))}${o.order_no ? ', ' + __('order no. {0}', [esc(o.order_no)]) : ''}</div></div>
				<span class="qpo-status ${tone[o.status] || 'wait'}">${esc(o.status)}</span>
				<b class="qpo-o-total">${usd(o.grand_total)}</b>
				<button type="button" class="qpo-chip" data-act="order-again" data-i="${i}">${__('Order again')}</button>
			</div>`).join('');
		this.$in.find('.qpo-orders').html(
			(s.loading && !s.orders.length ? `<p class="qpo-muted">${__('Loading…')}</p>` : '')
			+ (!s.loading && !s.orders.length ? `<p class="qpo-muted">${s.q || s.filter !== 'All' ? __('No orders match. Try another word or choose All.') : __('No orders yet.')}</p>` : '')
			+ html
			+ (s.has_more ? `<button type="button" class="qpo-soft-btn qpo-more" data-act="more"${s.loading ? ' disabled' : ''}>${__('Show more')}</button>` : ''));
	}

	load_orders(more) {
		const s = this.s, seq = (this.order_seq = (this.order_seq || 0) + 1);
		s.loading = true;
		if (!more) s.orders = [];
		this.refresh_orders();
		frappe.call({ method: M + 'my_orders', args: { search: s.q, status: s.filter === 'All' ? '' : s.filter, start: more ? s.orders.length : 0 } })
			.then(r => {
				if (seq !== this.order_seq) return;
				s.orders = (more ? s.orders : []).concat(r.message.orders);
				s.has_more = r.message.has_more;
			})
			.always(() => { if (seq === this.order_seq) { s.loading = false; this.refresh_orders(); } });
	}

	// ── events ─────────────────────────────────────────────────────────────
	bind() {
		const $r = this.$root;
		$r.on('click', '[data-act]', e => this.act($(e.currentTarget), e));
		$r.on('input change', '[data-f]', e => this.field($(e.currentTarget), e));
		$r.on('input change', '[data-lf]', e => this.line_field($(e.currentTarget), e));
		$r.on('input', '#qpo-sup-search', e => { this.s.sup_q = e.target.value; this.refresh_sup_list(); });
		$r.on('keydown', '.qpo-sup', e => {
			if (e.key === 'Escape') { this.edit({ sup_open: false, sup_q: '' }); this.render(); }
			if (e.key === 'Enter' && e.target.id === 'qpo-sup-search') {
				e.preventDefault();
				if (this.sup_first) this.pick_supplier(this.sup_first.name);
				else if (this.can_add) this.pick_supplier(this.s.sup_q.trim(), true);
			}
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
			this.render();
			if (to === 'list') this.load_orders();
		} else if (a === 'sup-toggle') { this.edit({ sup_open: !s.sup_open, sup_q: '' }); this.render(); }
		else if (a === 'sup-close') { this.edit({ sup_open: false, sup_q: '' }); this.render(); }
		else if (a === 'pick-sup') this.pick_supplier($b.attr('data-name'));
		else if (a === 'add-sup') this.pick_supplier(s.sup_q.trim(), true);
		else if (a === 'again') {
			const g = s.again[+$b.data('i')];
			s.lines = s.lines.filter(x => x.name || x.qty || x.price).concat(this.blank_line({
				name: g.text, type: g.type_key, qty: '1', price: String(g.rate || ''), last: g.rate || 0, item_code: g.item_code, uom: g.uom, stock: g.is_stock_item }));
			this.edit({}); this.render();
		} else if (a === 'add-line') { s.lines.push(this.blank_line()); this.edit({}); this.render(); this.$in.find('.qpo-line:last [data-lf="name"]').trigger('focus'); }
		else if (a === 'remove-line') {
			s.lines = s.lines.filter(x => x.id !== l.id);
			if (!s.lines.length) s.lines = [this.blank_line()];
			this.edit({}); this.render();
		} else if (a === 'use') {
			this.link_item(l, (l.found || [])[+$b.data('i')]);
		} else if (a === 'create-item') {
			this.create_item_dialog(l);
		} else if (a === 'ask') { if (!this.missing().length) { s.step = 'confirm'; this.refresh_aside(); this.$in.find('.qpo-yes').trigger('focus'); } }
		else if (a === 'back') { s.step = 'form'; this.refresh_aside(); }
		else if (a === 'clear') { Object.assign(s, this.empty()); this.render(); }
		else if (a === 'submit') this.submit();
		else if (a === 'filter') { s.filter = $b.data('f'); this.$in.find('.qpo-filter').each((_, x) => x.setAttribute('aria-pressed', x.dataset.f === s.filter)); this.load_orders(); }
		else if (a === 'more') this.load_orders(true);
		else if (a === 'order-again') this.order_again(s.orders[+$b.data('i')]);
	}

	pick_supplier(name, is_new) {
		const s = this.s;
		if (is_new) {
			const hit = this.ctx.suppliers.find(x => same(x.name, name) || same(x.supplier_name, name));
			if (hit) { name = hit.name; is_new = false; }
		}
		this.edit({ supplier: name, is_new: !!is_new, sup_open: false, sup_q: '', again: [] });
		this.render();
		this.$in.find('.qpo-sup-btn').trigger('focus');
		if (!is_new) {
			frappe.call({ method: M + 'get_buy_again', args: { supplier: name } }).then(r => {
				if (s.supplier !== name) return;
				s.again = r.message || [];
				if (s.tab === 'new' && s.step !== 'done') this.refresh();
			});
		}
	}

	field($f, e) {
		const f = $f.data('f'), s = this.s, v = $f.val();
		if (f === 'q') {
			s.q = v; clearTimeout(this.q_timer);
			this.q_timer = setTimeout(() => this.load_orders(), 300);
			return;
		}
		if (f === 'file') { if (e.type === 'change') this.upload(e.target); return; }
		if (e.type === 'change' && ['ship', 'tax', 'ref', 'note', 'arrive'].includes(f) && s[f] === v) return;
		this.edit({ [f]: v });
		this.refresh();
	}

	line_field($f, e) {
		const l = this.line(+$f.closest('.qpo-line').data('line'));
		if (!l) return;
		const f = $f.data('lf'), v = $f.val();
		if (l[f] === v && f !== 'type') return;
		if (f === 'name') {
			l.name = v;
			if (l.item_code) { l.item_code = null; l.uom = ''; l.stock = 0; }
			l.last = 0;
			this.search(l);
		} else if (f === 'type') {
			if (l.type === v) return;
			l.type = v;
			if (l.item_code && (this.types[v] || {}).select_from_items) { l.item_code = null; l.uom = ''; l.stock = 0; }
			this.search(l);
		} else l[f] = v;
		this.edit({});
		this.refresh();
	}

	search(l) {
		clearTimeout(l.timer);
		const txt = l.name.trim();
		if (txt.length < 2 || l.item_code) { l.found = []; return; }
		l.timer = setTimeout(() => {
			frappe.call({ method: M + 'search_items', args: { txt, type_key: l.type } }).then(r => {
				if (l.name.trim() !== txt || !this.line(l.id)) return;
				l.found = r.message || [];
				l.searched = txt;
				this.refresh();
			});
		}, 250);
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

	link_item(l, f) {
		if (!l || !f) return;
		Object.assign(l, { name: f.item_name, item_code: f.item_code, uom: f.stock_uom, stock: f.is_stock_item, type: f.type_key || l.type,
			last: f.last_rate || 0, price: f.last_rate ? String(f.last_rate) : l.price, qty: l.qty || '1', found: [], searched: '' });
		this.edit({});
		this.render();
		const $next = this.$in.find(`.qpo-line[data-line="${l.id}"] [data-lf="${l.price ? 'qty' : 'price'}"]`);
		if ($next.length) $next[0].focus({ preventScroll: true });
	}

	create_item_dialog(l) {
		const c = this.ctx, def = (c.new_item_defaults || {})[l.type] || {};
		const d = new frappe.ui.Dialog({
			title: __('Create a new item'),
			fields: [
				{ fieldname: 'item_name', fieldtype: 'Data', label: __('Item name'), reqd: 1, default: l.name.trim(), length: 140 },
				{ fieldname: 'item_group', fieldtype: 'Autocomplete', label: __('Item group'), reqd: 1, options: c.item_groups, default: def.item_group || '' },
				{ fieldname: 'stock_uom', fieldtype: 'Autocomplete', label: __('Unit'), reqd: 1, options: c.uoms, default: 'Nos' },
				{ fieldname: 'is_stock_item', fieldtype: 'Check', label: __('Keep stock of this item'), default: def.is_stock_item ? 1 : 0,
					description: __('Leave off for supplies, services and equipment that are not counted in inventory.') },
				{ fieldname: 'description', fieldtype: 'Small Text', label: __('Description (optional)') },
			],
			primary_action_label: __('Create item'),
			primary_action: v => {
				if (!c.item_groups.includes(v.item_group)) { frappe.msgprint(__('Choose an item group from the list.')); return; }
				if (!c.uoms.includes(v.stock_uom)) { frappe.msgprint(__('Choose a unit from the list.')); return; }
				d.get_primary_btn().prop('disabled', true);
				frappe.call({ method: M + 'create_item', type: 'POST', args: { payload: JSON.stringify(Object.assign({}, v, { type_key: l.type })) } })
					.then(r => {
						d.hide();
						const it = r.message;
						frappe.show_alert({ message: it.created ? __('Item {0} created', [it.item_code]) : __('{0} already exists. Using it.', [it.item_name]), indicator: 'green' });
						if (this.line(l.id)) this.link_item(l, it);
					})
					.always(() => d.get_primary_btn().prop('disabled', false));
			},
		});
		d.show();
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
			lines: this.used().map(l => ({ type_key: l.type, item_code: l.item_code, text: l.name.trim(), qty: num(l.qty), rate: num(l.price) })),
		};
		s.sending = true;
		this.refresh_aside();
		frappe.call({ method: M + 'create_order', type: 'POST', args: { payload: JSON.stringify(payload) } })
			.then(r => {
				const d = r.message;
				this.ctx.order_count += 1;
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
			const fresh = this.empty();
			Object.assign(this.s, fresh, {
				supplier: d.supplier || '',
				lines: d.lines.map(x => this.blank_line({ name: x.text, type: x.type_key, qty: String(x.qty), price: String(x.rate), last: x.rate,
					item_code: x.item_code, uom: x.item_code ? x.uom : '', stock: x.is_stock_item })),
			});
			if (!this.s.lines.length) this.s.lines = [this.blank_line()];
			this.render();
			window.scrollTo({ top: 0 });
			if (d.supplier) this.pick_supplier_again(d.supplier);
		});
	}

	pick_supplier_again(name) {
		frappe.call({ method: M + 'get_buy_again', args: { supplier: name } }).then(r => {
			if (this.s.supplier !== name) return;
			this.s.again = r.message || [];
			if (this.s.tab === 'new' && this.s.step !== 'done') this.refresh();
		});
	}
}
})();
