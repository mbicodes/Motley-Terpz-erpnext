// Quotation Builder: white-label bids -> manager approval -> ERPNext Quotation (print + email).
// Spec: "White-Label Quotation Builder — Developer Build Spec" (M.Huzaifa). The server (api/quotation_builder.py)
// owns every saved number; qb.calc() below mirrors its formulas only for the live preview while typing.
frappe.pages['quotation-builder'].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: 'Quotation Builder', single_column: true });
	wrapper.qb = new QuotationBuilder(wrapper, page);
};
frappe.pages['quotation-builder'].on_page_show = function (wrapper) {
	if (wrapper.qb) wrapper.qb.on_show();
};

const QB_M = 'cannabis_management.api.quotation_builder.';
const QB_EDITABLE = ['Draft', 'Rejected'];
const QB_STATUSES = ['All', 'Draft', 'Pending Approval', 'Approved', 'Rejected', 'Cancelled'];
const QB_LINE_INPUTS = ['material', 'qty', 'fill_grams', 'hardware_cost', 'packaging_cost', 'hardware_entered',
	'packaging_entered', 'extra_touches', 'coa_cost', 'loss_pct', 'margin_pct', 'other_cost'];

const qb_esc = v => frappe.utils.escape_html(v == null ? '' : String(v));
const qb_flt = v => { const n = parseFloat(v); return isFinite(n) ? n : 0; };
const qb_cint = v => { const n = parseInt(v, 10); return isFinite(n) ? n : 0; };
const qb_money = n => { n = qb_flt(n); return (n < -0.004 ? '-' : '') + '$' + Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); };
const qb_money4 = n => { n = qb_flt(n); return (n < -0.00004 ? '-' : '') + '$' + Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 4 }); };
const qb_num = n => qb_flt(n).toLocaleString('en-US', { maximumFractionDigits: 2 });
const qb_pct = n => (Math.round(qb_flt(n) * 10) / 10).toFixed(1) + '%';
const qb_day = s => s ? moment(s).format('D MMM YYYY') : '';
const qb_size = f => (Math.round(qb_flt(f) * 1000) / 1000) + 'g';
const qb_ceil_cent = x => Math.ceil(Number((x * 100).toFixed(6))) / 100;
const qb_round2 = x => Math.round((x + Number.EPSILON) * 100) / 100;
const qb_pill = s => `<span class="qb-pill qb-st-${String(s || '').replace(/ /g, '-').toLowerCase()}">${qb_esc(s === 'Pending Approval' ? 'Pending' : s)}</span>`;

class QuotationBuilder {
	constructor(wrapper, page) {
		this.wrapper = wrapper;
		this.page = page;
		this.boot = null;
		this.tab = 'bids';
		this.list = { status: 'All', customer: '', from_date: '', to_date: '', search: '', start: 0, page_length: 20 };
		this.bid = null;
		this.dirty = false;
		this.cust_view = false;
		this.open_row = null;
		this.sdraft = null;
		$(wrapper).find('.page-head').hide();
		this.$root = $('<div class="qb-root" data-mg-native="1"></div>').appendTo(page.main);
		window.addEventListener('beforeunload', e => { if (this.dirty) { e.preventDefault(); e.returnValue = ''; } });
		this.$root.html('<div class="qb-skel"><div></div><div></div><div></div></div>');
		frappe.call(QB_M + 'get_bootstrap').then(r => {
			this.boot = r.message;
			this.render_shell();
			this.on_show(true);
		});
	}

	get s() { return this.boot.settings; }

	on_show(first) {
		if (!this.boot) return;
		const ro = frappe.route_options || {};
		const qs = new URLSearchParams(window.location.search);
		const bid = ro.bid || qs.get('bid');
		frappe.route_options = null;
		if (bid && (!this.bid || this.bid.name !== bid)) return this.open_bid(bid);
		if (first) this.show_tab(this.tab);
	}

	// ------------------------------------------------------------------------------------------- shell
	render_shell() {
		const settings_tab = this.boot.is_approver ? '<button data-tab="settings">Settings</button>' : '';
		this.$root.html(`
			<div class="qb-head">
				<div><h1>Quotation Builder</h1><div class="qb-sub">White-label bids and client quotes</div></div>
				<div class="qb-head-r">
					<input class="qb-in qb-search" type="search" placeholder="Search bid no or customer">
					${this.boot.can_create ? '<button class="qb-btn primary qb-new">+ New Bid</button>' : ''}
				</div>
			</div>
			<div class="qb-tabs"><button data-tab="bids">Bids</button><button data-tab="builder">Builder</button>${settings_tab}</div>
			<div class="qb-body"></div>`);
		this.$body = this.$root.find('.qb-body');
		this.$root.on('click', '.qb-tabs button', e => this.show_tab($(e.currentTarget).data('tab')));
		this.$root.on('click', '.qb-new', () => this.new_bid());
		let t = null;
		this.$root.on('input', '.qb-search', e => {
			clearTimeout(t);
			t = setTimeout(() => { this.list.search = e.target.value.trim(); this.list.start = 0; this.show_tab('bids'); }, 300);
		});
	}

	show_tab(tab) {
		if (tab === 'builder' && !this.bid) { this.tab = 'builder'; this.mark_tab(); return this.render_builder_empty(); }
		this.tab = tab;
		this.mark_tab();
		if (tab === 'bids') this.load_list();
		else if (tab === 'builder') this.render_builder();
		else if (tab === 'settings') this.render_settings();
	}

	mark_tab() {
		this.$root.find('.qb-tabs button').removeClass('on').filter(`[data-tab="${this.tab}"]`).addClass('on');
	}

	confirm_leave(fn) {
		if (!this.dirty) return fn();
		frappe.confirm(__('You have unsaved changes on this bid. Discard them?'), () => { this.dirty = false; fn(); });
	}

	// ------------------------------------------------------------------------------------------- bids tab
	load_list() {
		if (!this.$list_wrap || !this.$body.find('.qb-bids').length) this.render_list_frame();
		this.$list_wrap.html(this.skeleton(6));
		const a = Object.assign({}, this.list);
		frappe.call({ method: QB_M + 'list_bids', args: a }).then(r => {
			if (this.tab !== 'bids') return;
			this.render_list(r.message);
		}, () => this.$list_wrap.html('<div class="qb-empty">Could not load bids.</div>'));
	}

	skeleton(n) { return '<div class="qb-skel">' + '<div></div>'.repeat(n) + '</div>'; }

	render_list_frame() {
		this.$body.off();
		this.$body.html(`<div class="qb-bids">
			<div class="qb-kpis"></div>
			<div class="qb-filters">
				<div class="qb-chips"></div>
				<div class="qb-frow">
					<label>From <input type="date" class="qb-in qb-f-from" value="${qb_esc(this.list.from_date)}"></label>
					<label>To <input type="date" class="qb-in qb-f-to" value="${qb_esc(this.list.to_date)}"></label>
					<div class="qb-f-cust"></div>
				</div>
			</div>
			<div class="qb-card qb-list"></div>
		</div>`);
		this.$list_wrap = this.$body.find('.qb-list');
		const $b = this.$body;
		$b.find('.qb-f-from').on('change', e => { this.list.from_date = e.target.value; this.list.start = 0; this.load_list(); });
		$b.find('.qb-f-to').on('change', e => { this.list.to_date = e.target.value; this.list.start = 0; this.load_list(); });
		this.f_cust = frappe.ui.form.make_control({
			parent: $b.find('.qb-f-cust'), render_input: true,
			df: { fieldtype: 'Link', options: 'Customer', placeholder: 'Customer', fieldname: 'qb_f_customer',
				change: () => { const v = this.f_cust.get_value() || ''; if (v !== this.list.customer) { this.list.customer = v; this.list.start = 0; this.load_list(); } } },
		});
		this.f_cust.set_value(this.list.customer || '');
		$b.on('click', '.qb-chip', e => { this.list.status = $(e.currentTarget).data('st'); this.list.start = 0; this.load_list(); });
		$b.on('click', '.qb-open', e => { e.preventDefault(); this.open_bid($(e.currentTarget).data('name')); });
		$b.on('click', '.qb-dup', e => { e.stopPropagation(); this.duplicate($(e.currentTarget).data('name')); });
		$b.on('click', '.qb-print-q', e => { e.stopPropagation(); this.print_quotation($(e.currentTarget).data('q')); });
		$b.on('click', 'tr.qb-row', e => { if ($(e.target).closest('a,button').length) return; this.open_bid($(e.currentTarget).data('name')); });
		$b.on('click', '.qb-page', e => { this.list.start = qb_cint($(e.currentTarget).data('start')); this.load_list(); });
	}

	render_list(d) {
		const k = d.kpis;
		this.$body.find('.qb-kpis').html(`
			<div class="qb-kpi"><div class="k">Drafts</div><div class="v">${k.drafts}</div></div>
			<div class="qb-kpi"><div class="k">Pending Approval</div><div class="v">${k.pending}</div></div>
			<div class="qb-kpi"><div class="k">Approved this month</div><div class="v">${k.approved_count}</div><div class="s">${qb_money(k.approved_value)}</div></div>
			<div class="qb-kpi"><div class="k">Avg margin, approved this month</div><div class="v">${k.approved_count ? qb_pct(k.approved_margin) : '—'}</div></div>`);
		this.$body.find('.qb-chips').html(QB_STATUSES.map(st =>
			`<button class="qb-chip ${this.list.status === st ? 'on' : ''}" data-st="${st}">${st} <b>${d.counts[st] || 0}</b></button>`).join(''));
		if (!d.rows.length) {
			const none = !d.counts.All && !this.list.search && !this.list.customer && !this.list.from_date && !this.list.to_date;
			this.$list_wrap.html(`<div class="qb-empty"><div class="qb-empty-t">${none ? 'No bids yet' : 'No bids match these filters'}</div>
				${none && this.boot.can_create ? '<button class="qb-btn primary qb-new">+ New Bid</button>' : ''}</div>`);
			return;
		}
		const rows = d.rows.map(r => {
			const t = qb_flt(r.target_margin), m = qb_flt(r.margin_pct);
			const mc = !r.total_revenue ? '' : (m >= t - 0.005 ? 'good' : (m >= t - 5 ? 'warn' : 'bad'));
			return `<tr class="qb-row" data-name="${qb_esc(r.name)}">
				<td><a href="#" class="qb-open qb-strong" data-name="${qb_esc(r.name)}">${qb_esc(r.name)}</a></td>
				<td>${qb_esc(r.customer_name || r.customer)}</td>
				<td>${qb_day(r.transaction_date)}</td>
				<td class="r">${r.skus}</td>
				<td class="r">${qb_num(r.total_qty)}</td>
				<td class="r qb-strong">${qb_money(r.total_revenue)}</td>
				<td class="r"><span class="qb-m ${mc}">${r.total_revenue ? qb_pct(m) : '—'}</span></td>
				<td>${qb_pill(r.status)}</td>
				<td>${r.quotation ? `<a href="/app/quotation/${encodeURIComponent(r.quotation)}" target="_blank">${qb_esc(r.quotation)}</a>` : ''}</td>
				<td class="qb-owner">${frappe.avatar(r.owner, 'avatar-xs')} <span>${qb_esc(r.owner_name)}</span>
					<span class="qb-quick">
						<button class="qb-btn sm qb-open" data-name="${qb_esc(r.name)}">Open</button>
						${this.boot.can_create ? `<button class="qb-btn sm qb-dup" data-name="${qb_esc(r.name)}">Duplicate</button>` : ''}
						${r.status === 'Approved' && r.quotation ? `<button class="qb-btn sm qb-print-q" data-q="${qb_esc(r.quotation)}">Print</button>` : ''}
					</span></td>
			</tr>`;
		}).join('');
		const st = this.list.start, pl = this.list.page_length;
		const pager = d.total > pl ? `<div class="qb-pager"><span>${st + 1}–${Math.min(st + pl, d.total)} of ${d.total}</span>
			<button class="qb-btn sm qb-page" data-start="${Math.max(st - pl, 0)}" ${st ? '' : 'disabled'}>‹ Prev</button>
			<button class="qb-btn sm qb-page" data-start="${st + pl}" ${st + pl < d.total ? '' : 'disabled'}>Next ›</button></div>` : '';
		this.$list_wrap.html(`<div class="qb-scroll"><table class="qb-table">
			<thead><tr><th>Bid</th><th>Customer</th><th>Date</th><th class="r">SKUs</th><th class="r">Units</th><th class="r">Total</th>
			<th class="r">Margin</th><th>Status</th><th>Quotation</th><th>Owner</th></tr></thead><tbody>${rows}</tbody></table></div>${pager}`);
	}

	// ------------------------------------------------------------------------------------------- open / new
	open_bid(name) {
		this.confirm_leave(() => {
			this.tab = 'builder';
			this.mark_tab();
			this.$body.html(this.skeleton(8));
			frappe.call({ method: QB_M + 'get_bid', args: { name } }).then(r => {
				this.set_bid(r.message);
				this.render_builder();
			}, () => this.render_builder_empty());
		});
	}

	new_bid() {
		this.confirm_leave(() => {
			frappe.call(QB_M + 'new_bid').then(r => {
				this.set_bid(r.message);
				this.dirty = false;
				this.show_tab('builder');
			});
		});
	}

	set_bid(b) {
		this.bid = b;
		(b.lines || []).forEach(l => { l._key = l.name || frappe.utils.get_random(8); });
		this.dirty = false;
		this.open_row = null;
		const url = new URL(window.location.href);
		if (b.name) url.searchParams.set('bid', b.name); else url.searchParams.delete('bid');
		window.history.replaceState(window.history.state, '', url.pathname + url.search);
	}

	duplicate(name) {
		this.confirm_leave(() => {
			frappe.call({ method: QB_M + 'duplicate_bid', args: { name }, freeze: true }).then(r => {
				this.set_bid(r.message);
				frappe.show_alert({ message: __('New draft {0} created', [r.message.name]), indicator: 'green' });
				this.show_tab('builder');
			});
		});
	}

	render_builder_empty() {
		this.$body.off();
		this.$body.html(`<div class="qb-card qb-empty"><div class="qb-empty-t">No bid open</div>
			<div class="qb-muted">Open a bid from the Bids tab or start a new one.</div>
			${this.boot.can_create ? '<button class="qb-btn primary qb-new">+ New Bid</button>' : ''}</div>`);
	}

	// ------------------------------------------------------------------------------------------- calc mirror
	materials() {
		const out = {};
		(this.s.materials || []).forEach(m => { if (qb_cint(m.active)) out[m.material_name] = m; });
		return out;
	}

	validate_line(l, mats) {
		const m = mats[l.material];
		if (!m) return 'Select a material.';
		if (qb_flt(m.cost_per_gram) <= 0) return 'Material price missing in Settings.';
		if (qb_flt(l.qty) <= 0 || qb_flt(l.qty) !== qb_cint(l.qty)) return 'Enter whole units above 0.';
		if (qb_flt(l.fill_grams) <= 0) return 'Enter fill grams above 0.';
		if (!(qb_cint(l.hardware_entered) || qb_flt(l.hardware_cost)) || !(qb_cint(l.packaging_entered) || qb_flt(l.packaging_cost)))
			return 'Enter hardware and packaging (0 is allowed).';
		if (qb_flt(l.hardware_cost) < 0 || qb_flt(l.packaging_cost) < 0) return 'Hardware and packaging cannot be negative.';
		if (qb_cint(l.extra_touches) < 0 || qb_flt(l.coa_cost) < 0 || qb_flt(l.other_cost) < 0) return 'Costs cannot be negative.';
		if (!(qb_flt(l.loss_pct) >= 0 && qb_flt(l.loss_pct) < 100)) return 'Loss must be 0% to below 100%.';
		if (!(qb_flt(l.margin_pct) >= 0 && qb_flt(l.margin_pct) < 100)) return 'Margin must be 0% to below 100%.';
		return 'Ready';
	}

	calc() {
		const doc = this.bid, s = this.s, mats = this.materials();
		const lines = doc.lines || [];
		const total_qty = lines.reduce((a, l) => a + qb_cint(l.qty), 0);
		const freight_u = total_qty ? qb_flt(doc.project_freight) / total_qty : 0;
		lines.forEach(l => {
			const m = mats[l.material], loss = qb_flt(l.loss_pct) / 100;
			l.gross_grams = (loss >= 0 && loss < 1) ? qb_cint(l.qty) * qb_flt(l.fill_grams) / (1 - loss) : 0;
			l.eligible_grams = m ? l.gross_grams * qb_flt(m.eligible_fraction) : 0;
		});
		const pooled = l => {
			if (s.discount_scope === 'Whole Quote') return lines.reduce((a, x) => a + x.eligible_grams, 0);
			if (s.discount_scope === 'Per Material') return lines.filter(x => x.material === l.material).reduce((a, x) => a + x.eligible_grams, 0);
			return l.eligible_grams;
		};
		const zero = ['base_cost_per_gram', 'discount_per_gram', 'material_unit', 'labor_unit', 'coa_unit', 'other_unit',
			'unit_cost', 'unit_price', 'line_total', 'line_cost', 'line_profit', 'line_margin'];
		lines.forEach((l, i) => {
			l.sku_label = 'SKU ' + (i + 1);
			l.line_status = this.validate_line(l, mats);
			const m = mats[l.material];
			if (m) { l.product_type = m.product_type; l.item = m.item; }
			if (l.line_status !== 'Ready') { zero.forEach(f => { l[f] = 0; }); return; }
			const base = qb_flt(m.cost_per_gram);
			let disc = 0;
			if (qb_cint(s.discount_enabled)) {
				const g = pooled(l), t = qb_flt(s.discount_threshold_g);
				if (s.discount_comparison === '>=' ? g >= t : g > t) disc = Math.min(base, qb_flt(m.eligible_fraction) * qb_flt(s.discount_per_gram));
			}
			const qty = qb_cint(l.qty);
			const fill_cap = qb_flt(m.product_type === 'Bucket' ? s.bucket_fill_cap_cost : s.vape_fill_cap_cost);
			l.base_cost_per_gram = base; l.discount_per_gram = disc;
			l.material_unit = l.gross_grams * (base - disc) / qty;
			l.labor_unit = fill_cap + (qb_cint(s.min_touches) + qb_cint(l.extra_touches)) * qb_flt(s.labor_per_touch);
			l.coa_unit = qb_flt(l.coa_cost) / qty;
			l.other_unit = qb_flt(s.overhead_per_unit) + freight_u;
			l.unit_cost = l.material_unit + qb_flt(l.hardware_cost) + qb_flt(l.packaging_cost) + l.labor_unit + l.coa_unit + l.other_unit + qb_flt(l.other_cost);
			l.unit_price = qb_ceil_cent(l.unit_cost / (1 - qb_flt(l.margin_pct) / 100));
			l.line_total = qb_round2(l.unit_price * qty);
			l.line_cost = l.unit_cost * qty;
			l.line_profit = l.line_total - l.line_cost;
			l.line_margin = l.line_total ? l.line_profit / l.line_total * 100 : 0;
		});
		const ready = lines.filter(l => l.line_status === 'Ready');
		doc.total_qty = total_qty;
		doc.total_revenue = qb_round2(ready.reduce((a, l) => a + qb_flt(l.line_total), 0));
		doc.total_cost = ready.reduce((a, l) => a + qb_flt(l.line_cost), 0);
		doc.total_profit = doc.total_revenue - doc.total_cost;
		doc.margin_pct = doc.total_revenue ? doc.total_profit / doc.total_revenue * 100 : 0;
		const rev = lines.reduce((a, l) => a + qb_flt(l.line_total), 0);
		doc.target_margin = rev ? lines.reduce((a, l) => a + qb_flt(l.margin_pct) * qb_flt(l.line_total), 0) / rev : 0;
	}

	// ------------------------------------------------------------------------------------------- builder tab
	editable() {
		const b = this.bid;
		return !!b && QB_EDITABLE.includes(b.status) && (b.__islocal || b.can_write);
	}

	render_builder() {
		const b = this.bid;
		if (!b) return this.render_builder_empty();
		const ed = this.editable();
		const dis = ed ? '' : 'disabled';
		this.$body.off();
		this.$body.html(`<div class="qb-builder">
			<div class="qb-main">
				<div class="qb-card qb-hdr">
					<div class="qb-card-t"><span class="qb-bidno">${qb_esc(b.name || 'New bid')}</span> ${qb_pill(b.status)}
						${b.owner_name ? `<span class="qb-muted qb-sm">by ${qb_esc(b.owner_name)}</span>` : ''}</div>
					<div class="qb-hgrid">
						<div class="qb-fld qb-w2"><span>Customer</span><div class="qb-cust"></div></div>
						<label class="qb-fld"><span>Contact Email</span><input class="qb-in" data-h="contact_email" type="email" value="${qb_esc(b.contact_email)}" ${dis}></label>
						<label class="qb-fld"><span>Quote Date</span><input class="qb-in" data-h="transaction_date" type="date" value="${qb_esc(b.transaction_date)}" ${dis}></label>
						<label class="qb-fld"><span>Valid Till</span><input class="qb-in" data-h="valid_till" type="date" value="${qb_esc(b.valid_till)}" ${dis}></label>
						<label class="qb-fld"><span>Project Setup / Freight</span><input class="qb-in num" data-h="project_freight" type="number" step="0.01" min="0" value="${qb_flt(b.project_freight) || ''}" placeholder="0.00" ${dis}></label>
						<label class="qb-fld qb-w2"><span>Terms</span><textarea class="qb-in" data-h="terms" rows="2" ${dis}>${qb_esc(b.terms)}</textarea></label>
						<label class="qb-fld qb-w2"><span>Internal Notes <em>never printed</em></span><textarea class="qb-in" data-h="internal_notes" rows="2" ${dis}>${qb_esc(b.internal_notes)}</textarea></label>
					</div>
				</div>
				<div class="qb-card qb-lines">
					<div class="qb-card-t">SKU lines <span class="qb-muted qb-sm">max 20</span></div>
					<div class="qb-scroll"><table class="qb-grid"><thead><tr>
						<th>SKU</th><th class="wide">Material / Tier</th><th class="r">Units</th><th>Fill (g)</th><th class="r">Hardware / unit</th>
						<th class="r">Packaging / unit</th><th class="r">Extra touches</th><th class="r">COA (SKU)</th><th class="r">Margin %</th>
						<th class="r">Cost / unit</th><th class="r">Price / unit</th><th class="r">Line total</th><th>Status</th><th></th>
					</tr></thead><tbody class="qb-gbody"></tbody></table></div>
					${ed ? `<div class="qb-gfoot"><button class="qb-btn qb-add">+ Add SKU</button><button class="qb-btn qb-copy-last">Copy last row</button></div>` : ''}
				</div>
				<div class="qb-card qb-sumtbl">
					<div class="qb-card-t">Line summary
						<div class="qb-seg"><button data-cv="0" class="${this.cust_view ? '' : 'on'}">Internal</button><button data-cv="1" class="${this.cust_view ? 'on' : ''}">Customer view</button></div></div>
					<div class="qb-scroll qb-sum-body"></div>
				</div>
			</div>
			<div class="qb-side"><div class="qb-card qb-panel"></div></div>
		</div>`);
		this.bind_builder();
		this.mk_customer(ed);
		this.render_lines();
		this.refresh_calc();
	}

	mk_customer(ed) {
		const b = this.bid;
		this.c_cust = frappe.ui.form.make_control({
			parent: this.$body.find('.qb-cust'), render_input: true,
			df: { fieldtype: 'Link', options: 'Customer', fieldname: 'qb_customer', placeholder: 'Search customer', read_only: !ed,
				change: () => {
					const v = this.c_cust.get_value() || null;
					if (v === (this.bid.customer || null)) return;
					this.bid.customer = v;
					this.mark_dirty();
					if (v) frappe.call({ method: QB_M + 'customer_email', args: { customer: v } }).then(r => {
						if (r.message && this.bid.customer === v) {
							this.bid.contact_email = r.message;
							this.$body.find('[data-h="contact_email"]').val(r.message);
						}
					});
				} },
		});
		this.c_cust.set_value(b.customer || '');
		if (!ed) this.c_cust.$input && this.c_cust.$input.prop('disabled', true);
	}

	bind_builder() {
		const $b = this.$body;
		$b.on('input change', '[data-h]', e => {
			const f = $(e.target).data('h');
			this.bid[f] = f === 'project_freight' ? qb_flt(e.target.value) : e.target.value;
			this.mark_dirty();
			if (f === 'project_freight') this.refresh_calc();
		});
		$b.on('input change', '[data-l]', e => this.on_line_input(e));
		$b.on('click', '.qb-add', () => this.add_line());
		$b.on('click', '.qb-copy-last', () => { const ls = this.bid.lines || []; if (ls.length) this.add_line(ls[ls.length - 1]); else this.add_line(); });
		$b.on('click', '.qb-menu-btn', e => { e.stopPropagation(); const l = this.line_of(e); if (l) this.row_menu(e.currentTarget, l); });
		$b.on('click', 'tr.qb-gl td.qb-sku', e => { const l = this.line_of(e); if (l) this.toggle_row(l._key); });
		$b.on('click', '.qb-seg button', e => { this.cust_view = $(e.currentTarget).data('cv') == 1; $b.find('.qb-seg button').removeClass('on'); $(e.currentTarget).addClass('on'); this.render_summary_table(); });
		$b.on('click', '[data-act]', e => this.action($(e.currentTarget).data('act')));
	}

	row_menu(btn, l) {
		$('.qb-rowmenu').remove();
		const ed = this.editable();
		const items = (ed ? [['dup', 'Duplicate row'], ['del', 'Delete row']] : []).concat([['bd', (this.open_row === l._key ? 'Hide' : 'Show') + ' breakdown']]);
		const $m = $(`<div class="qb-rowmenu">${items.map(i => `<button data-m="${i[0]}">${i[1]}</button>`).join('')}</div>`).appendTo(document.body);
		const r = btn.getBoundingClientRect();
		const top = r.bottom + 4 + $m.outerHeight() > window.innerHeight ? r.top - 4 - $m.outerHeight() : r.bottom + 4;
		$m.css({ top, left: Math.max(8, r.right - $m.outerWidth()) });
		const close = () => { $m.remove(); $(document).off('mousedown.qbmenu'); };
		$(document).on('mousedown.qbmenu', e => { if (!$(e.target).closest('.qb-rowmenu').length) close(); });
		$m.on('click', 'button', e => {
			const k = $(e.currentTarget).data('m');
			close();
			if (k === 'dup') this.add_line(l, this.bid.lines.indexOf(l) + 1);
			else if (k === 'bd') this.toggle_row(l._key);
			else if (k === 'del') {
				this.bid.lines.splice(this.bid.lines.indexOf(l), 1);
				if (this.open_row === l._key) this.open_row = null;
				this.mark_dirty(); this.render_lines(); this.refresh_calc();
			}
		});
	}

	line_of(e) {
		const key = $(e.target).closest('[data-key]').data('key');
		return (this.bid.lines || []).find(l => l._key === key);
	}

	toggle_row(key) {
		this.open_row = this.open_row === key ? null : key;
		this.render_lines();
		this.refresh_calc();
	}

	mark_dirty() {
		this.dirty = true;
		this.$body.find('.qb-save').addClass('dirty');
	}

	default_margin(ptype) {
		return qb_flt(ptype === 'Vape' ? this.s.vape_margin : this.s.bucket_margin);
	}

	add_line(src, at) {
		const lines = this.bid.lines = this.bid.lines || [];
		if (lines.length >= 20) return frappe.msgprint(__('A bid can have at most 20 SKU lines.'));
		let l;
		if (src) {
			l = {}; QB_LINE_INPUTS.forEach(f => { l[f] = src[f]; });
		} else {
			// design rule: copy the current Settings defaults into the line; the user edits the line directly
			l = { material: '', qty: '', fill_grams: 1, hardware_cost: 0, packaging_cost: 0, hardware_entered: 0, packaging_entered: 0,
				extra_touches: 0, coa_cost: qb_flt(this.s.default_coa_cost), loss_pct: qb_flt(this.s.default_loss),
				margin_pct: this.default_margin('Bucket'), other_cost: 0 };
		}
		l._key = frappe.utils.get_random(8);
		if (at == null) lines.push(l); else lines.splice(at, 0, l);
		this.mark_dirty();
		this.render_lines();
		this.refresh_calc();
		if (!src) setTimeout(() => this.$body.find(`tr[data-key="${l._key}"] [data-l="material"]`).focus(), 30);
	}

	on_line_input(e) {
		const $t = $(e.target), f = $t.data('l'), l = this.line_of(e);
		if (!l) return;
		const v = e.target.value;
		if (f === 'material') {
			const mats = this.materials(), old = mats[l.material], m = mats[v];
			const old_def = old ? this.default_margin(old.product_type) : this.default_margin('Bucket');
			if (m && (qb_flt(l.margin_pct) === old_def || !old)) {
				l.margin_pct = this.default_margin(m.product_type);
				this.$body.find(`tr[data-key="${l._key}"] [data-l="margin_pct"]`).val(l.margin_pct);
			}
			l.material = v;
		} else if (f === 'hardware_cost' || f === 'packaging_cost') {
			l[f] = qb_flt(v);
			l[f === 'hardware_cost' ? 'hardware_entered' : 'packaging_entered'] = v === '' ? 0 : 1;
			$t.toggleClass('need', v === '');
		} else if (['qty', 'extra_touches'].includes(f)) {
			l[f] = v === '' ? '' : Number(v);
		} else {
			l[f] = v === '' ? 0 : qb_flt(v);
		}
		this.mark_dirty();
		this.refresh_calc();
	}

	material_options(sel) {
		const all = this.s.materials || [];
		const opt = m => `<option value="${qb_esc(m.material_name)}" ${m.material_name === sel ? 'selected' : ''}>${qb_esc(m.material_name)}</option>`;
		const grp = t => { const ms = all.filter(m => qb_cint(m.active) && m.product_type === t); return ms.length ? `<optgroup label="${t}">${ms.map(opt).join('')}</optgroup>` : ''; };
		const known = all.some(m => qb_cint(m.active) && m.material_name === sel);
		return `<option value="">Select…</option>${grp('Bucket')}${grp('Vape')}${sel && !known ? `<option value="${qb_esc(sel)}" selected>${qb_esc(sel)} (inactive)</option>` : ''}`;
	}

	render_lines() {
		const ed = this.editable(), dis = ed ? '' : 'disabled';
		const lines = this.bid.lines || [];
		const num = (l, f, step, extra) => `<input class="qb-in num" type="number" step="${step}" min="0" data-l="${f}" value="${l[f] === '' || l[f] == null ? '' : l[f]}" ${extra || ''} ${dis}>`;
		const money_in = (l, f, ef) => {
			const empty = !qb_cint(l[ef]) && !qb_flt(l[f]);
			return `<input class="qb-in num ${empty ? 'need' : ''}" type="number" step="0.01" min="0" data-l="${f}" placeholder="0.00" value="${empty ? '' : l[f]}" ${dis}>`;
		};
		const fills = [1, 2];
		const rows = lines.map((l, i) => {
			const fill_opts = (fills.includes(qb_flt(l.fill_grams)) ? fills : fills.concat([qb_flt(l.fill_grams)]))
				.map(f => `<option value="${f}" ${qb_flt(l.fill_grams) === f ? 'selected' : ''}>${f}</option>`).join('');
			const menu = `<button class="qb-ico qb-menu-btn" aria-label="Row menu">⋮</button>`;
			let html = `<tr class="qb-gl" data-key="${l._key}">
				<td class="qb-sku" title="Show breakdown">SKU ${i + 1}</td>
				<td class="wide"><select class="qb-in" data-l="material" ${dis}>${this.material_options(l.material)}</select></td>
				<td>${num(l, 'qty', 1, 'placeholder="0"')}</td>
				<td><select class="qb-in sm" data-l="fill_grams" ${dis}>${fill_opts}</select></td>
				<td>${money_in(l, 'hardware_cost', 'hardware_entered')}</td>
				<td>${money_in(l, 'packaging_cost', 'packaging_entered')}</td>
				<td>${num(l, 'extra_touches', 1)}</td>
				<td>${num(l, 'coa_cost', 0.01)}</td>
				<td>${num(l, 'margin_pct', 0.1)}</td>
				<td class="r c-cost"></td><td class="r c-price qb-strong"></td><td class="r c-total qb-strong"></td>
				<td class="c-st"></td><td>${menu}</td></tr>`;
			if (this.open_row === l._key) html += `<tr class="qb-bd" data-key="${l._key}"><td colspan="14"><div class="qb-bd-in"></div></td></tr>`;
			return html;
		}).join('');
		this.$body.find('.qb-gbody').html(rows || `<tr><td colspan="14" class="qb-empty-row">No SKU lines yet.${ed ? ' Click + Add SKU.' : ''}</td></tr>`);
	}

	render_breakdown(l) {
		const ed = this.editable(), dis = ed ? '' : 'disabled';
		const r = (k, v, cls) => `<div class="qb-bd-r ${cls || ''}"><span>${k}</span><b>${v}</b></div>`;
		const disc = qb_flt(l.discount_per_gram) ? ` − ${qb_money4(l.discount_per_gram)} discount` : '';
		return `<div class="qb-bd-list">
			${r(`Material <em>${qb_num(l.gross_grams)} g × ${qb_money4(l.base_cost_per_gram)}/g${disc} ÷ ${qb_num(l.qty)} units</em>`, qb_money4(l.material_unit))}
			${r('Hardware', qb_money4(l.hardware_cost))}
			${r('Packaging', qb_money4(l.packaging_cost))}
			${r(`Labor <em>fill/cap + ${qb_cint(this.s.min_touches) + qb_cint(l.extra_touches)} touches</em>`, qb_money4(l.labor_unit))}
			${r(`COA <em>${qb_money(l.coa_cost)} ÷ ${qb_num(l.qty)} units</em>`, qb_money4(l.coa_unit))}
			${r('Overhead + freight', qb_money4(l.other_unit))}
			${r('Other', qb_money4(l.other_cost))}
			${r('Total cost / unit', qb_money4(l.unit_cost), 'tot')}
			${r('Margin %', qb_pct(l.margin_pct))}
			${r('Price / unit', qb_money(l.unit_price), 'tot')}
		</div>
		<div class="qb-bd-edit">
			<label class="qb-fld"><span>Material Loss %</span><input class="qb-in num" type="number" step="0.1" min="0" max="99.99" data-l="loss_pct" value="${qb_flt(l.loss_pct)}" ${dis}></label>
			<label class="qb-fld"><span>Other cost per unit</span><input class="qb-in num" type="number" step="0.01" min="0" data-l="other_cost" value="${qb_flt(l.other_cost)}" ${dis}></label>
			<div class="qb-muted qb-sm">Line margin ${qb_pct(l.line_margin)} · profit ${qb_money(l.line_profit)}</div>
		</div>`;
	}

	refresh_calc() {
		this.calc();
		const b = this.bid;
		(b.lines || []).forEach(l => {
			const $r = this.$body.find(`tr.qb-gl[data-key="${l._key}"]`);
			const ok = l.line_status === 'Ready';
			$r.toggleClass('bad', !ok);
			$r.find('.c-cost').text(ok ? qb_money4(l.unit_cost) : '—');
			$r.find('.c-price').text(ok ? qb_money(l.unit_price) : '—');
			$r.find('.c-total').text(ok ? qb_money(l.line_total) : '—');
			$r.find('.c-st').html(ok ? '<span class="qb-pill qb-ok">Ready</span>' : `<span class="qb-pill qb-warn" title="${qb_esc(l.line_status)}">${qb_esc(l.line_status)}</span>`);
			if (this.open_row === l._key) this.$body.find(`tr.qb-bd[data-key="${l._key}"] .qb-bd-in`).html(this.render_breakdown(l));
		});
		this.render_summary_table();
		this.render_panel();
	}

	render_summary_table() {
		const b = this.bid, lines = b.lines || [], mats = this.materials();
		let html;
		if (this.cust_view) {
			html = `<table class="qb-table"><thead><tr><th>SKU</th><th>Description</th><th>Size</th><th class="r">Qty</th><th class="r">Unit Price</th><th class="r">Line Total</th></tr></thead><tbody>
				${lines.map(l => { const m = mats[l.material]; return `<tr><td>${l.sku_label}</td><td>${qb_esc(m ? (m.customer_label || m.material_name) : l.material)}</td>
				<td>${qb_size(l.fill_grams)}</td><td class="r">${qb_num(l.qty)}</td><td class="r">${qb_money(l.unit_price)}</td><td class="r">${qb_money(l.line_total)}</td></tr>`; }).join('')}
				<tr class="qb-tot"><td colspan="5" class="r">Total</td><td class="r">${qb_money(b.total_revenue)}</td></tr></tbody></table>`;
		} else {
			html = `<table class="qb-table"><thead><tr><th>SKU</th><th>Material</th><th class="r">Units</th><th class="r">Cost / unit</th><th class="r">Price / unit</th>
				<th class="r">Revenue</th><th class="r">Cost</th><th class="r">Profit</th><th class="r">Margin %</th></tr></thead><tbody>
				${lines.map(l => `<tr><td>${l.sku_label}</td><td>${qb_esc(l.material)}</td><td class="r">${qb_num(l.qty)}</td><td class="r">${qb_money4(l.unit_cost)}</td>
				<td class="r">${qb_money(l.unit_price)}</td><td class="r">${qb_money(l.line_total)}</td><td class="r">${qb_money(l.line_cost)}</td>
				<td class="r">${qb_money(l.line_profit)}</td><td class="r">${qb_pct(l.line_margin)}</td></tr>`).join('')}
				<tr class="qb-tot"><td colspan="2">Total</td><td class="r">${qb_num(b.total_qty)}</td><td></td><td></td><td class="r">${qb_money(b.total_revenue)}</td>
				<td class="r">${qb_money(b.total_cost)}</td><td class="r">${qb_money(b.total_profit)}</td><td class="r">${qb_pct(b.margin_pct)}</td></tr></tbody></table>`;
		}
		this.$body.find('.qb-sum-body').html(lines.length ? html : '<div class="qb-muted qb-pad">Add SKU lines to see the summary.</div>');
	}

	render_panel() {
		const b = this.bid, boot = this.boot;
		const rev = qb_flt(b.total_revenue), cost = qb_flt(b.total_cost), profit = qb_flt(b.total_profit);
		const cpct = rev ? Math.max(0, Math.min(100, cost / rev * 100)) : 0;
		const bad = (b.lines || []).filter(l => l.line_status !== 'Ready').length;
		const st = b.status;
		const own = b.__islocal || b.is_owner;
		const appr = boot.is_approver;
		const btn = (act, label, cls, extra) => `<button class="qb-btn ${cls || ''}" data-act="${act}" ${extra || ''}>${label}</button>`;
		let acts = [];
		if (QB_EDITABLE.includes(st) && this.editable()) {
			acts.push(btn('save', 'Save', 'primary qb-save' + (this.dirty ? ' dirty' : '')));
			const block = !(b.lines || []).length ? 'Add at least one SKU line' : (bad ? `Fix ${bad} SKU line${bad > 1 ? 's' : ''} first` : '');
			acts.push(btn('submit', 'Submit for Approval', 'good', block ? `disabled title="${block}"` : ''));
		}
		if (st === 'Pending Approval') {
			if (own || boot.is_sysman) acts.push(btn('recall', 'Recall'));
			if (appr) { acts.push(btn('approve', 'Approve', 'good')); acts.push(btn('reject', 'Reject', 'danger')); }
		}
		if (st === 'Approved' && b.quotation) {
			acts.push(btn('print', 'Print', 'primary'));
			acts.push(btn('pdf', 'Download PDF'));
			acts.push(btn('email', 'Email to Client'));
			acts.push(btn('open_q', 'Open Quotation'));
			if (appr) acts.push(btn('cancel', 'Cancel', 'danger'));
		}
		if (st !== 'Approved') acts.push(btn('preview', 'Preview'));
		if (b.name && boot.can_create) acts.push(btn('duplicate', 'Duplicate'));
		if (st === 'Draft' && b.name && b.can_write) acts.push(btn('delete', 'Delete', 'danger ghost'));

		const info = [];
		if (b.submitted_by) info.push(`<div><span>Submitted</span>${qb_esc(b.submitted_by_name || b.submitted_by)} · ${qb_day(b.submitted_on)}</div>`);
		if (b.approved_by) info.push(`<div><span>Approved</span>${qb_esc(b.approved_by_name || b.approved_by)} · ${qb_day(b.approved_on)}</div>`);
		if (st === 'Rejected' && b.rejection_reason) info.push(`<div class="qb-rej"><span>Rejected</span>${qb_esc(b.rejection_reason)}</div>`);
		if (b.quotation) info.push(`<div><span>Quotation</span><a href="/app/quotation/${encodeURIComponent(b.quotation)}" target="_blank">${qb_esc(b.quotation)}</a>
			${b.quotation_info ? `<em>${qb_esc(b.quotation_info.status)}</em>` : ''}</div>`);
		if (b.last_email) info.push(`<div><span>Emailed</span>${qb_day(b.last_email.communication_date || b.last_email.creation)} to ${qb_esc(b.last_email.recipients)}</div>`);

		this.$body.find('.qb-panel').html(`
			<div class="qb-big-k">Total</div><div class="qb-big">${qb_money(rev)}</div>
			<div class="qb-prow"><span>Total cost</span><b>${qb_money(cost)}</b></div>
			<div class="qb-prow"><span>Profit</span><b>${qb_money(profit)}</b></div>
			<div class="qb-prow"><span>Margin %</span><b>${qb_pct(b.margin_pct)} <em>target ${qb_pct(b.target_margin)}</em></b></div>
			<div class="qb-prow"><span>Units</span><b>${qb_num(b.total_qty)}</b></div>
			<div class="qb-bar" title="Cost ${qb_pct(cpct)} · Profit ${qb_pct(100 - cpct)}"><i style="width:${cpct}%"></i><s style="width:${rev ? 100 - cpct : 0}%"></s></div>
			<div class="qb-bar-k"><span><i></i>Cost</span><span><s></s>Profit</span></div>
			<div class="qb-status">${qb_pill(st)}${info.join('')}</div>
			<div class="qb-acts">${acts.join('')}</div>
			${this.dirty && !this.editable() ? '' : ''}`);
	}

	// ------------------------------------------------------------------------------------------- actions
	payload() {
		const b = this.bid;
		return {
			name: b.__islocal ? null : b.name, customer: b.customer, contact_email: b.contact_email,
			transaction_date: b.transaction_date, valid_till: b.valid_till, terms: b.terms,
			project_freight: qb_flt(b.project_freight), internal_notes: b.internal_notes,
			lines: (b.lines || []).map(l => { const o = {}; QB_LINE_INPUTS.forEach(f => { o[f] = l[f] === '' ? 0 : l[f]; }); return o; }),
		};
	}

	call(method, args, msg) {
		return frappe.call({ method: QB_M + method, args, freeze: true, freeze_message: msg || __('Working…') })
			.then(r => r.message);
	}

	save() {
		if (!this.bid.customer) { frappe.show_alert({ message: __('Select a customer first.'), indicator: 'red' }); return Promise.reject(); }
		const open = this.open_row, keys = (this.bid.lines || []).map(l => l._key);
		return this.call('save_bid', { doc: JSON.stringify(this.payload()) }, __('Saving…')).then(d => {
			const idx = keys.indexOf(open);
			this.set_bid(d);
			if (idx >= 0 && d.lines[idx]) this.open_row = d.lines[idx]._key;
			this.render_builder();
			frappe.show_alert({ message: __('Saved {0}', [d.name]), indicator: 'green' });
			return d;
		});
	}

	action(act) {
		const b = this.bid;
		const after = d => { this.set_bid(d.bid || d); this.render_builder(); };
		switch (act) {
			case 'save': return this.save();
			case 'submit': {
				const go = () => this.call('submit_bid', { name: this.bid.name }, __('Submitting…')).then(d => {
					after(d); frappe.show_alert({ message: __('Sent for approval'), indicator: 'green' });
				});
				if (this.dirty || b.__islocal) return this.save().then(go);
				return go();
			}
			case 'recall': return this.call('recall_bid', { name: b.name }).then(after);
			case 'approve':
				return frappe.confirm(__('Create and submit Quotation for {0}?', [qb_money(b.total_revenue)]), () =>
					this.call('approve_bid', { name: b.name }, __('Creating Quotation…')).then(d => {
						after(d);
						frappe.show_alert({ message: __('Approved — Quotation {0} created', [d.quotation]), indicator: 'green' });
					}));
			case 'reject': {
				const dlg = new frappe.ui.Dialog({
					title: __('Reject {0}', [b.name]),
					fields: [{ fieldname: 'reason', fieldtype: 'Small Text', label: 'Reason', reqd: 1 }],
					primary_action_label: __('Reject'),
					primary_action: v => {
						if (!(v.reason || '').trim()) return;
						dlg.hide();
						this.call('reject_bid', { name: b.name, reason: v.reason }).then(after);
					},
				});
				return dlg.show();
			}
			case 'cancel':
				return frappe.confirm(__('Cancel bid {0} and its Quotation {1}?', [b.name, b.quotation]), () =>
					this.call('cancel_bid', { name: b.name }).then(after));
			case 'delete':
				return frappe.confirm(__('Delete draft {0}?', [b.name]), () =>
					this.call('delete_bid', { name: b.name }).then(() => {
						this.dirty = false; this.bid = null; this.set_url(null);
						frappe.show_alert({ message: __('Deleted'), indicator: 'green' });
						this.show_tab('bids');
					}));
			case 'duplicate': return this.duplicate(b.name);
			case 'preview': return this.preview();
			case 'print': return this.print_quotation(b.quotation);
			case 'pdf': return window.open(`/api/method/frappe.utils.print_format.download_pdf?doctype=Quotation&name=${encodeURIComponent(b.quotation)}&format=${encodeURIComponent(this.s.print_format || 'Standard')}`);
			case 'open_q': return window.open(`/app/quotation/${encodeURIComponent(b.quotation)}`);
			case 'email': return this.email();
		}
	}

	set_url(name) {
		const url = new URL(window.location.href);
		if (name) url.searchParams.set('bid', name); else url.searchParams.delete('bid');
		window.history.replaceState(window.history.state, '', url.pathname + url.search);
	}

	print_quotation(q) {
		window.open(`/printview?doctype=Quotation&name=${encodeURIComponent(q)}&format=${encodeURIComponent(this.s.print_format || 'Standard')}&no_letterhead=0`);
	}

	email() {
		const b = this.bid, pf = this.s.print_format;
		frappe.model.with_doc('Quotation', b.quotation, () => {
			const c = new frappe.views.CommunicationComposer({
				doc: frappe.get_doc('Quotation', b.quotation),
				frm: null,
				recipients: b.contact_email || '',
				subject: `Quotation ${b.quotation} — Motley Terpz White-Label`,
				attach_document_print: true,
				print_format: pf,
			});
			const d = c.dialog;
			if (d) d.onhide = () => setTimeout(() => { if (this.bid && this.bid.name === b.name) this.open_bid(b.name); }, 1500);
		});
	}

	preview() {
		this.calc();
		const b = this.bid, mats = this.materials(), approved = b.status === 'Approved';
		const rows = (b.lines || []).map(l => { const m = mats[l.material]; return `<tr><td>${l.sku_label}</td><td>${qb_esc(m ? (m.customer_label || m.material_name) : l.material)}</td>
			<td>${qb_size(l.fill_grams)}</td><td class="r">${qb_num(l.qty)}</td><td class="r">${qb_money(l.unit_price)}</td><td class="r">${qb_money(l.line_total)}</td></tr>`; }).join('');
		const terms = [(b.terms || '').trim(), (this.s.footer_note || '').trim()].filter(Boolean).join('\n');
		const d = new frappe.ui.Dialog({ title: __('Customer preview'), size: 'large' });
		d.$body.html(`<div class="qb-prev">
			${approved ? '' : '<div class="qb-prev-mark">DRAFT — not approved</div>'}
			<div class="qb-prev-t1">PROJECT QUOTE</div><div class="qb-prev-t2">White-Label Manufacturing</div>
			<table class="qb-prev-info"><tr><td class="k">Client</td><td>${qb_esc(b.customer_name || b.customer || '')}</td><td class="k">Quote No.</td><td>${qb_esc(b.quotation || b.name || '—')}</td></tr>
			<tr><td class="k">Date</td><td>${qb_day(b.transaction_date)}</td><td class="k">Valid Till</td><td>${qb_day(b.valid_till)}</td></tr></table>
			<table class="qb-prev-items"><thead><tr><th>SKU</th><th>Description</th><th>Size</th><th class="r">Qty</th><th class="r">Unit Price</th><th class="r">Line Total</th></tr></thead>
			<tbody>${rows}<tr class="tot"><td colspan="5" class="r">Total</td><td class="r">${qb_money(b.total_revenue)}</td></tr></tbody></table>
			${terms ? `<div class="qb-prev-terms"><b>Terms</b><br>${qb_esc(terms).replace(/\n/g, '<br>')}</div>` : ''}
			<div class="qb-prev-foot">MOTLEY TERPZ • WHITE-LABEL PROJECTS</div></div>`);
		d.show();
	}

	// ------------------------------------------------------------------------------------------- settings tab
	render_settings() {
		if (!this.boot.is_approver) { this.tab = 'bids'; return this.show_tab('bids'); }
		const s = this.sdraft = JSON.parse(JSON.stringify(this.s));
		s.materials = s.materials || [];
		this.$body.off();
		const f = (fn, label, type, extra) => {
			const v = s[fn] == null ? '' : s[fn];
			if (type === 'check') return `<label class="qb-fld qb-chk"><input type="checkbox" data-s="${fn}" ${qb_cint(v) ? 'checked' : ''}> <span>${label}</span></label>`;
			if (type === 'select') return `<label class="qb-fld"><span>${label}</span><select class="qb-in" data-s="${fn}">${extra.map(o => `<option ${o === v ? 'selected' : ''}>${qb_esc(o)}</option>`).join('')}</select></label>`;
			if (type === 'text') return `<label class="qb-fld qb-w2"><span>${label}</span><textarea class="qb-in" rows="2" data-s="${fn}">${qb_esc(v)}</textarea></label>`;
			if (type === 'link') return `<div class="qb-fld"><span>${label}</span><div class="qb-link" data-s-link="${fn}" data-opt="${extra}"></div></div>`;
			return `<label class="qb-fld"><span>${label}</span><input class="qb-in ${type === 'number' ? 'num' : ''}" type="${type || 'text'}" step="any" data-s="${fn}" value="${qb_esc(v)}"></label>`;
		};
		this.$body.html(`<div class="qb-settings">
			<div class="qb-set-head"><div class="qb-muted">New calculations use these values. Approved bids do not change.</div>
				<button class="qb-btn primary qb-set-save">Save Settings</button></div>
			<div class="qb-set-cards">
				<div class="qb-card"><div class="qb-card-t">Costs</div><div class="qb-sgrid">
					${f('default_coa_cost', 'Default COA Cost per SKU', 'number')}${f('bucket_fill_cap_cost', 'Bucket Fill / Cap Cost', 'number')}
					${f('vape_fill_cap_cost', 'Vape Fill / Cap Cost', 'number')}${f('labor_per_touch', 'Labor per Extra Touch', 'number')}
					${f('min_touches', 'Minimum Sticker Touches', 'number')}${f('overhead_per_unit', 'Overhead per Unit', 'number')}
					${f('default_loss', 'Default Material Loss %', 'number')}</div></div>
				<div class="qb-card"><div class="qb-card-t">Margins</div><div class="qb-sgrid">
					${f('bucket_margin', 'Bucket Target Margin %', 'number')}${f('vape_margin', 'Vape Target Margin %', 'number')}</div></div>
				<div class="qb-card qb-disc"><div class="qb-card-t">Volume discount</div><div class="qb-sgrid">
					${f('discount_enabled', 'Enabled', 'check')}${f('discount_threshold_g', 'Threshold (g)', 'number')}
					${f('discount_comparison', 'Comparison', 'select', ['>', '>='])}${f('discount_per_gram', 'Discount per Eligible Gram', 'number')}
					${f('discount_scope', 'Scope', 'select', ['Per Line', 'Per Material', 'Whole Quote'])}</div></div>
				<div class="qb-card"><div class="qb-card-t">Quote defaults</div><div class="qb-sgrid">
					${f('company', 'Company', 'link', 'Company')}${f('validity_days', 'Default Validity (Days)', 'number')}
					${f('approver_role', 'Approver Role', 'link', 'Role')}${f('print_format', 'Quotation Print Format', 'link', 'Print Format')}
					${f('default_terms', 'Default Terms', 'text')}${f('footer_note', 'Quote Footer Note', 'text')}</div></div>
			</div>
			<div class="qb-card"><div class="qb-card-t">Materials <span class="qb-muted qb-sm">delete is blocked for materials in open bids — make them inactive instead</span></div>
				<div class="qb-scroll"><table class="qb-table qb-mats"><thead><tr><th>Material / Tier</th><th>Product Type</th><th>Quotation Item</th>
				<th>Customer Description</th><th class="r">Cost / g</th><th class="r">Eligible Fraction</th><th>Active</th><th></th></tr></thead><tbody></tbody></table></div>
				<div class="qb-gfoot"><button class="qb-btn qb-mat-add">+ Add material</button></div></div>
		</div>`);
		const $b = this.$body;
		$b.find('[data-s-link]').each((i, el) => {
			const fn = $(el).data('s-link');
			const c = frappe.ui.form.make_control({ parent: $(el), render_input: true,
				df: { fieldtype: 'Link', options: $(el).data('opt'), fieldname: 'qbs_' + fn,
					get_query: fn === 'print_format' ? () => ({ filters: { doc_type: 'Quotation' } }) : null,
					change: () => { s[fn] = c.get_value(); } } });
			c.set_value(s[fn] || '');
		});
		$b.on('input change', '[data-s]', e => {
			const fn = $(e.target).data('s');
			s[fn] = e.target.type === 'checkbox' ? (e.target.checked ? 1 : 0) : e.target.value;
			if (fn === 'discount_enabled') this.disc_state();
		});
		$b.on('click', '.qb-set-save', () => this.save_settings());
		$b.on('click', '.qb-mat-add', () => { s.materials.push({ material_name: '', product_type: 'Bucket', item: '', customer_label: '', cost_per_gram: 0, eligible_fraction: 1, active: 1 }); this.render_mats(); });
		$b.on('click', '.qb-mat-del', e => { s.materials.splice(qb_cint($(e.currentTarget).data('i')), 1); this.render_mats(); });
		$b.on('input change', '[data-m]', e => {
			const i = qb_cint($(e.target).closest('tr').data('i')), fn = $(e.target).data('m');
			s.materials[i][fn] = e.target.type === 'checkbox' ? (e.target.checked ? 1 : 0) : e.target.value;
		});
		this.render_mats();
		this.disc_state();
	}

	disc_state() {
		const on = qb_cint(this.sdraft.discount_enabled);
		this.$body.find('.qb-disc [data-s]').not('[data-s="discount_enabled"]').prop('disabled', !on).closest('.qb-fld').toggleClass('off', !on);
	}

	render_mats() {
		const s = this.sdraft;
		const $tb = this.$body.find('.qb-mats tbody');
		$tb.html(s.materials.map((m, i) => `<tr data-i="${i}">
			<td><input class="qb-in" data-m="material_name" value="${qb_esc(m.material_name)}"></td>
			<td><select class="qb-in sm" data-m="product_type">${['Bucket', 'Vape'].map(t => `<option ${t === m.product_type ? 'selected' : ''}>${t}</option>`).join('')}</select></td>
			<td class="qb-mat-item"></td>
			<td><input class="qb-in" data-m="customer_label" value="${qb_esc(m.customer_label)}"></td>
			<td><input class="qb-in num" type="number" step="0.01" min="0" data-m="cost_per_gram" value="${qb_flt(m.cost_per_gram)}"></td>
			<td><input class="qb-in num" type="number" step="0.05" min="0" max="1" data-m="eligible_fraction" value="${qb_flt(m.eligible_fraction)}"></td>
			<td><input type="checkbox" data-m="active" ${qb_cint(m.active) ? 'checked' : ''}></td>
			<td><button class="qb-ico qb-mat-del" data-i="${i}" title="Delete row">✕</button></td></tr>`).join(''));
		$tb.find('tr').each((i, tr) => {
			const m = s.materials[i];
			const c = frappe.ui.form.make_control({ parent: $(tr).find('.qb-mat-item'), render_input: true,
				df: { fieldtype: 'Link', options: 'Item', fieldname: 'qbm_item_' + i, get_query: () => ({ filters: { disabled: 0, is_sales_item: 1 } }),
					change: () => { m.item = c.get_value(); } } });
			c.set_value(m.item || '');
		});
	}

	save_settings() {
		const s = this.sdraft;
		this.call('save_settings', { doc: JSON.stringify(s) }, __('Saving settings…')).then(d => {
			this.boot.settings = d;
			frappe.show_alert({ message: __('Settings saved. New calculations use these values.'), indicator: 'green' });
			this.render_settings();
		});
	}
}
