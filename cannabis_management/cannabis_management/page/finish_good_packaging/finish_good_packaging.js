// VRR Manufacturing. Decarb: rosin -> VRR or Food Grade oven runs (one run = one or more batches, one batch = one Work
// Order). Filling & Packaging: vapes and jars (one run = one SKU = one Work Order). Reports: decarb loss and monthly
// production. Server: cannabis_management.api.vrr_manufacturing and .vrr_filling. Look: the Motley Glass kit (public/css/motley_glass.css).
// All times are the server's (system) time, so they match the Stock Entries whatever the user's own time zone is.
const VRR_M = 'cannabis_management.api.vrr_manufacturing.';
const VRR_F = 'cannabis_management.api.vrr_filling.';
const VRR_REFRESH_MS = 2 * 60 * 1000;

const vrr_esc = v => String(v == null ? '' : v).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const vrr_g = n => Number(n || 0).toLocaleString('en-US', { maximumFractionDigits: 2 });
const vrr_pct = n => Number(n || 0).toLocaleString('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 }) + '%';
const vrr_r3 = n => Math.round((Number(n) || 0) * 1000) / 1000;
const vrr_wh = w => String(w || '').replace(/ - MTM$/, '');
const vrr_ms = s => (s ? new Date(String(s).replace(' ', 'T')).getTime() : 0);
const vrr_when = s => {
	if (!s) return '';
	const d = new Date(vrr_ms(s));
	return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }) + ', ' + d.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' });
};
const vrr_day = s => (s ? new Date(vrr_ms(String(s).slice(0, 10) + ' 00:00:00')).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : '');
const vrr_dur = ms => {
	const m = Math.max(0, Math.round(ms / 60000)), d = Math.floor(m / 1440), h = Math.floor((m % 1440) / 60);
	return d ? `${d}d ${h}h` : h ? `${h}h ${m % 60}m` : `${m}m`;
};
const vrr_link = (doctype, name, label) => (name
	? `<a href="/app/${frappe.router.slug(doctype)}/${encodeURIComponent(name)}" target="_blank" rel="noopener">${vrr_esc(label || name)}</a>` : '');
const vrr_call = (method, args, freeze) => frappe.call({ method: method.includes('.') ? method : VRR_M + method, args, freeze: !!freeze, freeze_message: freeze || undefined }).then(r => r.message);
const VRR_PLUS = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>';
const VRR_X = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>';
const VRR_CAM = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 8V5a2 2 0 0 1 2-2h3M16 3h3a2 2 0 0 1 2 2v3M21 16v3a2 2 0 0 1-2 2h-3M8 21H5a2 2 0 0 1-2-2v-3M8 8v8M12 8v8M16 8v8"/></svg>';

frappe.pages['finish-good-packaging'].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __('Finish Good Packaging'), single_column: true });
	$(wrapper).addClass('mg-glass-page vrr-manufacturing-page');
	const root = $('<div class="mg vrr"></div>').appendTo(page.main);
	wrapper.vrr = new VRRManufacturing(root[0], page);
};
frappe.pages['finish-good-packaging'].on_page_show = function (wrapper) {
	const v = wrapper.vrr;
	if (!v) return;
	v.place_bar();
	if (v.loaded_at && Date.now() - v.loaded_at > 30000) v.refresh();
};

class VRRManufacturing {
	constructor(el, page) {
		this.el = el;
		this.$ = $(el);
		this.page = page;
		this.tab = 'decarb';
		this.rep = 'loss';
		this.f = { from_date: frappe.datetime.month_start(), to_date: frappe.datetime.month_end(), run: '', oven: '', operator: '', vrr_item: '', tier: '', output_type: '', process: '', packaging: '' };
		this.shell();
		page.set_secondary_action(__('Refresh'), () => this.refresh(), 'refresh');
		$(window).on('resize', () => this.place_bar());
		this.refresh();
		setInterval(() => this.on_page() && this.refresh(), VRR_REFRESH_MS);
		setInterval(() => this.tick(), 20000);
	}

	on_page() { return frappe.get_route()[0] === 'finish-good-packaging' && document.visibilityState === 'visible'; }
	now() { return vrr_ms(this.board && this.board.now) + (Date.now() - this.loaded_at); }

	shell() {
		const selects = list => list.map(([k, label]) =>
			`<span class="mg-sep"></span><select class="mg-in" data-f="${k}" data-all="${label}" aria-label="${label}"><option value="">${__('{0}: All', [label])}</option></select>`).join('');
		this.el.innerHTML = `<div class="mg-bg" aria-hidden="true"><i></i></div>
			<div class="mg-bar">
				<div class="mg-glass vrr-tabs" role="tablist">
					<button class="mg-chip" role="tab" data-tab="decarb">${__('Decarb')}</button>
					<button class="mg-chip" role="tab" data-tab="filling">${__('Filling & Packaging')}</button>
					<button class="mg-chip" role="tab" data-tab="reports">${__('Reports')}</button>
				</div>
				<div class="mg-glass" role="toolbar" aria-label="${__('Date range')}">
					<label class="vrr-lbl">${__('From')}<input class="mg-in vrr-date" type="date" data-f="from_date" value="${this.f.from_date}"></label>
					<span class="mg-sep"></span>
					<label class="vrr-lbl">${__('To')}<input class="mg-in vrr-date" type="date" data-f="to_date" value="${this.f.to_date}"></label>
				</div>
			</div>
			<div class="mg-kpis vrr-kpis"></div>
			<div class="vrr-body" data-body="decarb"><div class="mg-loading">${__('Loading…')}</div></div>
			<div class="vrr-body" data-body="filling" hidden></div>
			<div class="vrr-body" data-body="reports" hidden>
				<div class="mg-glass vrr-tabs vrr-reps" role="tablist" aria-label="${__('Report')}">
					<button class="mg-chip" role="tab" data-rep="loss">${__('Decarb Loss')}</button>
					<button class="mg-chip" role="tab" data-rep="monthly">${__('Monthly Production')}</button>
				</div>
				<div class="vrr-body" data-report="loss">
				<div class="vrr-filters"><div class="mg-glass" role="toolbar" aria-label="${__('Filters')}">
					<input class="mg-in" type="search" data-f="run" placeholder="${__('Oven Run ID')}" aria-label="${__('Oven Run ID')}">
					${selects([['output_type', __('Output Type')], ['oven', __('Oven')], ['operator', __('Operator')], ['vrr_item', __('Output Item')], ['tier', __('Input tier')]])}
				</div><button class="mg-btn vrr-export" data-export="loss">${__('Export to Excel')}</button></div>
				<div class="vrr-chart"></div><div class="vrr-table"></div>
				</div>
				<div class="vrr-body" data-report="monthly" hidden>
				<div class="vrr-filters"><div class="mg-glass" role="toolbar" aria-label="${__('Filters')}">
					${selects([['process', __('Process')], ['packaging', __('White Label / Retail')]]).replace('<span class="mg-sep"></span>', '')}
				</div><button class="mg-btn vrr-export" data-export="monthly">${__('Export to Excel')}</button></div>
				<div class="vrr-monthly"></div>
				</div>
			</div>`;
		this.$.on('click', '[data-rep]', e => this.show_report(e.currentTarget.dataset.rep));
		this.$.on('click', '[data-tab]', e => this.show_tab(e.currentTarget.dataset.tab));
		this.$.on('input change', '[data-f]', e => {
			const t = e.currentTarget;
			if (this.f[t.dataset.f] === t.value) return;
			this.f[t.dataset.f] = t.value;
			clearTimeout(this._t);
			this._t = setTimeout(() => {
				const shared = ['from_date', 'to_date'].includes(t.dataset.f), fill = ['process', 'packaging'].includes(t.dataset.f);
				if (!fill) this.load_report();
				if (shared || fill) this.load_filling();
			}, t.tagName === 'SELECT' ? 0 : 350);
		});
		this.$.on('click', '.vrr-export', e => {
			open_url_post('/api/method/' + (e.currentTarget.dataset.export === 'loss' ? VRR_M + 'export_report' : VRR_F + 'export_monthly'), { filters: JSON.stringify(this.f) });
		});
		this.$.on('click', '.vrr-complete', e => { e.stopPropagation(); this.complete_dialog(this.find(e.currentTarget.closest('[data-run]').dataset.run)); });
		this.$.on('click', '.vrr-card', e => this.detail_dialog(this.find(e.currentTarget.dataset.run)));
		this.$.on('keydown', '.vrr-card', e => {
			if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); e.currentTarget.click(); }
		});
		this.show_tab(this.tab);
		this.place_bar();
	}

	show_tab(tab) {
		this.tab = tab;
		this.$.find('[data-tab]').each((i, b) => { const on = b.dataset.tab === tab; b.classList.toggle('on', on); b.setAttribute('aria-selected', on); });
		this.$.find('[data-body]').each((i, b) => { b.hidden = b.dataset.body !== tab; });
		this.$.find('.vrr-kpis')[0].hidden = tab === 'reports';
		if (tab === 'reports') this.show_report(this.rep);
		this.render_kpis();
		this.main_action();
	}

	show_report(rep) {
		this.rep = rep;
		this.$.find('[data-rep]').each((i, b) => { const on = b.dataset.rep === rep; b.classList.toggle('on', on); b.setAttribute('aria-selected', on); });
		this.$.find('[data-report]').each((i, b) => { b.hidden = b.dataset.report !== rep; });
		if (rep === 'loss') this.render_chart();
	}

	main_action() {
		const can = this.board && this.board.can_run;
		if (can && this.tab === 'decarb') this.page.set_primary_action(__('New Oven Run'), () => this.new_run_dialog(), 'add');
		else if (can && this.tab === 'filling') this.page.set_primary_action(__('New Filling Run'), () => this.new_filling_dialog(), 'add');
		else this.page.clear_primary_action();
	}

	place_bar() {
		if (frappe.get_route()[0] !== 'finish-good-packaging') return;
		const head = this.$.closest('.page-container').find('.page-head').get(0);
		if (head) this.el.style.setProperty('--mg-stick', Math.max(0, Math.round(head.getBoundingClientRect().bottom)) + 8 + 'px');
	}

	find(id) { return [...this.board.in_oven, ...this.board.completed].find(r => r.id === id); }

	refresh() { return Promise.all([this.load_board(), this.load_report(), this.load_filling(), this.load_options()]); }

	async load_board() {
		this.board = await vrr_call('get_board');
		this.loaded_at = Date.now();
		this.main_action();
		this.render_board();
	}

	async load_options() {
		const o = await vrr_call('get_filter_options');
		const fill = (key, rows) => {
			const el = this.$.find(`select[data-f="${key}"]`)[0];
			const html = `<option value="">${__('{0}: All', [el.dataset.all])}</option>` + rows.map(([v, l]) => `<option value="${vrr_esc(v)}"${v === this.f[key] ? ' selected' : ''}>${vrr_esc(l)}</option>`).join('');
			if (el._html !== html) { el._html = html; el.innerHTML = html; }
		};
		fill('oven', o.ovens.map(v => [v, v]));
		fill('operator', o.operators.map(e => [e.name, e.employee_name]));
		fill('vrr_item', o.vrr_items.map(i => [i.name, i.item_name]));
		fill('tier', o.tiers.map(t => [t, t]));
		fill('output_type', o.output_types.map(t => [t, __(t)]));
		this.fill_select = fill;
		this.fill_options();
	}

	fill_options() {
		if (!this.filling || !this.fill_select) return;
		this.fill_select('process', this.filling.processes.map(p => [p, __(p)]));
		this.fill_select('packaging', this.filling.labels.map(p => [p, __(p)]));
	}

	// the Filling tab follows the date range; the monthly report follows its own filters too
	async load_filling() {
		const turn = (this._fturn = (this._fturn || 0) + 1);
		const { from_date, to_date, process, packaging } = this.f;
		const [list, monthly] = await Promise.all([
			vrr_call(VRR_F + 'get_filling', { filters: JSON.stringify({ from_date, to_date }) }),
			vrr_call(VRR_F + 'get_monthly', { filters: JSON.stringify({ from_date, to_date, process, packaging }) }),
		]);
		if (turn !== this._fturn) return;
		this.filling = list;
		this.monthly = monthly;
		this.fill_options();
		this.render_kpis();
		this.render_filling();
		this.render_monthly();
	}

	// KPI header follows the date range only; the Decarb Loss table follows every filter
	async load_report() {
		const turn = (this._turn = (this._turn || 0) + 1);
		const { from_date, to_date } = this.f;
		const narrowed = ['run', 'output_type', 'oven', 'operator', 'vrr_item', 'tier'].some(k => this.f[k]);
		const [all, some] = await Promise.all([
			vrr_call('get_report', { filters: JSON.stringify({ from_date, to_date }) }),
			narrowed ? vrr_call('get_report', { filters: JSON.stringify(this.f) }) : null,
		]);
		if (turn !== this._turn) return;
		this.kpi = all.total;
		this.report = some || all;
		this.render_kpis();
		this.render_table();
		this.render_chart();
	}

	// ---------- render ----------
	render_kpis() {
		const filling = this.tab === 'filling', t = filling ? this.filling && this.filling.total : this.kpi;
		if (!t) return this.$.find('.vrr-kpis').empty();
		const tile = (label, value, sub) => `<div class="mg-kpi"><div class="mg-kpi-label">${label}</div><div class="mg-kpi-value">${value}</div><div class="mg-kpi-sub">${sub || '&nbsp;'}</div></div>`;
		if (filling) return this.$.find('.vrr-kpis').html(
			tile(__('Filling Runs'), t.runs)
			+ tile(__('Units Made'), vrr_g(t.units), t.units ? __('{0} white label · {1} retail', [vrr_g(t.white_label), vrr_g(t.units - t.white_label)]) : '')
			+ tile(__('Vapes'), vrr_g(t.vapes)) + tile(__('Jars'), vrr_g(t.jars))
			+ tile(__('Oil Used (g)'), vrr_g(t.oil), t.units ? __('{0} g over fill size', [vrr_g(t.loss)]) : ''));
		const both = t.by_type['Food Grade'] > 0;
		this.$.find('.vrr-kpis').html(
			tile(__('Oven Runs'), t.runs, t.batches ? __('{0} batches completed', [t.batches]) : __('None completed'))
			+ tile(__('Rosin In (g)'), vrr_g(t.rosin_in))
			+ tile(both ? __('Output (g)') : __('VRR Out (g)'), vrr_g(t.vrr_out), both ? __('VRR {0} · Food Grade {1}', [vrr_g(t.by_type.VRR), vrr_g(t.by_type['Food Grade'])]) : t.rosin_in ? __('{0} yield', [vrr_pct(t.yield_pct)]) : '')
			+ tile(__('Decarb Loss (g)'), vrr_g(t.loss))
			+ tile(__('Avg Decarb Loss %'), t.rosin_in ? vrr_pct(t.loss_pct) : '–', __('Loss ÷ Rosin In')));
	}

	render_board() {
		const b = this.board;
		const col = (title, sub, color, runs, empty) => `<section class="mg-col" style="--mg-stage:${color}" aria-label="${title}">
			<div class="mg-col-head"><div class="mg-col-title"><span>${title}</span><span class="mg-col-count">${runs.length}</span></div><div class="mg-col-sub">${sub}</div></div>
			<div class="vrr-cards">${runs.map(r => this.card(r)).join('') || `<div class="mg-col-empty">${empty}</div>`}</div></section>`;
		const grams = b.in_oven.reduce((a, r) => a + r.rosin_in, 0);
		this.$.find('[data-body="decarb"]').html(`<div class="vrr-cols">
			${col(__('In Oven'), __('{0} g of rosin', [vrr_g(grams)]), '#ff9f0a', b.in_oven, b.can_run ? __('No run in the oven. Click New Oven Run to start one.') : __('No run in the oven.'))}
			${col(__('Completed'), __('Last {0} days', [b.days]), '#34c759', b.completed, __('No completed runs yet.'))}</div>`);
	}

	card(r) {
		const done = !!r.end, n = r.batches.length;
		const names = r.batches.map(b => b.vrr_name || b.vrr_item);
		return `<article class="mg-card vrr-card" data-run="${vrr_esc(r.id)}" tabindex="0" role="button" aria-label="${vrr_esc(r.id)}">
			<div class="vrr-card-top"><b>${vrr_esc(r.id)}</b><span class="mg-badge ${done ? '' : 'act'}" ${done ? '' : `data-since="${vrr_esc(r.start)}"`}>${vrr_dur((done ? vrr_ms(r.end) : this.now()) - vrr_ms(r.start))}</span></div>
			<div class="mg-muted">${vrr_esc(r.oven)}${r.operator_name ? ' · ' + vrr_esc(r.operator_name) : ''}</div>
			<div class="mg-muted">${done ? __('Completed {0}', [vrr_when(r.end)]) : __('Started {0}', [vrr_when(r.start)])}</div>
			<div class="vrr-names">${vrr_esc(names.slice(0, 3).join(', '))}${n > 3 ? ' ' + __('+{0} more', [n - 3]) : ''}</div>
			<dl class="vrr-nums"><div><dt>${__('Batches')}</dt><dd>${n}</dd></div><div><dt>${__('Rosin In')}</dt><dd>${vrr_g(r.rosin_in)} g</dd></div>
				${done ? `<div><dt>${r.batches.some(b => b.output_type !== 'VRR') ? __('Output') : __('VRR Out')}</dt><dd>${vrr_g(r.vrr_out)} g</dd></div><div><dt>${__('Loss')}</dt><dd>${vrr_pct(r.loss_pct)}</dd></div>` : ''}</dl>
			${!done && this.board.can_run ? `<button class="mg-btn primary vrr-complete">${__('Complete Run')}</button>` : ''}</article>`;
	}

	tick() {
		if (!this.board) return;
		this.$.find('[data-since]').each((i, e) => { e.textContent = vrr_dur(this.now() - vrr_ms(e.dataset.since)); });
	}

	render_table() {
		const runs = this.report.runs, t = this.report.total;
		const nums = x => `<td class="num">${vrr_g(x.rosin_in)}</td><td class="num">${vrr_g(x.vrr_out)}</td><td class="num">${vrr_g(x.loss)}</td><td class="num">${vrr_pct(x.loss_pct)}</td><td class="num">${vrr_pct(x.yield_pct)}</td>`;
		const $t = this.$.find('.vrr-table');
		if (!runs.length) return $t.html(`<div class="mg-panel mg-empty">${__('No completed oven runs match these filters.')}</div>`);
		const body = runs.map(r => r.batches.map(b => `<tr>
				<td>${vrr_esc(b.run)}</td><td>${vrr_day(b.end)}</td><td>${vrr_esc(b.oven)}</td><td>${vrr_esc(b.operator_name)}</td><td>${vrr_link('Work Order', b.work_order)}</td>
				<td>${vrr_esc(b.output_type)}</td><td title="${vrr_esc(b.vrr_item)}">${vrr_link('Item', b.vrr_item, b.vrr_name)}</td>
				<td class="vrr-inputs">${b.inputs.map(i => `<div>${vrr_esc(i.item_name || i.item_code)} <span class="mg-badge">${vrr_esc(i.tier)}</span></div>`).join('')}</td>${nums(b)}</tr>`).join('')
			+ `<tr class="mg-group"><td colspan="8">${__('{0} total', [vrr_esc(r.id)])}</td>${nums(r)}</tr>`).join('');
		$t.html(`<div class="mg-table-wrap"><table class="mg-table vrr-loss"><thead><tr>
			${['Oven Run ID', 'Date', 'Oven', 'Operator', 'Work Order', 'Output Type', 'Output Item', 'Input Items / Tiers'].map(h => `<th>${__(h)}</th>`).join('')}
			${['Rosin In (g)', 'Output (g)', 'Decarb Loss (g)', 'Loss %', 'Yield %'].map(h => `<th class="num">${__(h)}</th>`).join('')}</tr></thead>
			<tbody>${body}</tbody><tfoot><tr class="mg-total"><td colspan="8">${__('Grand total')}</td>${nums(t)}</tr></tfoot></table></div>`);
	}

	render_filling() {
		const { runs, total: t, can_run } = this.filling;
		const $b = this.$.find('[data-body="filling"]');
		if (!runs.length) return $b.html(`<div class="mg-panel mg-empty">${can_run ? __('No filling runs in these dates. Click New Filling Run to post one.') : __('No filling runs in these dates.')}</div>`);
		const lines = rows => rows.map(i => `<div>${vrr_link('Item', i.item_code, i.item_name)} <span class="mg-muted">${vrr_g(i.qty)}${i.package ? ' · ' + vrr_link('Metrc Package', i.package) : ''}</span></div>`).join('');
		$b.html(`<div class="mg-table-wrap"><table class="mg-table vrr-fill"><thead><tr>
			${['Date', 'Process', 'Product', 'Packaging'].map(h => `<th>${__(h)}</th>`).join('')}<th class="num">${__('Units')}</th><th class="num">${__('Oil (g)')}</th>
			${['Oil', 'Hardware / Packaging', 'Operator', 'Documents'].map(h => `<th>${__(h)}</th>`).join('')}</tr></thead>
			<tbody>${runs.map(r => `<tr><td>${vrr_when(r.at)}</td><td>${vrr_esc(__(r.process))}</td>
				<td>${vrr_link('Item', r.sku, r.sku_name)}${r.tag ? `<div class="mg-muted">${vrr_link('Metrc Package', r.tag)}</div>` : ''}</td>
				<td><span class="mg-badge">${vrr_esc(__(r.packaging))}</span></td><td class="num">${vrr_g(r.units)}</td><td class="num">${vrr_g(r.oil)}</td>
				<td>${lines(r.oils)}</td><td>${lines(r.parts)}</td><td>${vrr_esc(r.operator_name)}</td>
				<td class="vrr-docs"><div>${vrr_link('Work Order', r.work_order)}</div><div>${vrr_link('Stock Entry', r.stock_entry)}</div></td></tr>`).join('')}</tbody>
			<tfoot><tr class="mg-total"><td colspan="4">${__('Total')}</td><td class="num">${vrr_g(t.units)}</td><td class="num">${vrr_g(t.oil)}</td><td colspan="4"></td></tr></tfoot></table></div>`);
	}

	render_monthly() {
		const { months, total } = this.monthly, $m = this.$.find('.vrr-monthly');
		if (!months.length) return $m.html(`<div class="mg-panel mg-empty">${__('No filling runs match these filters.')}</div>`);
		const name = m => new Date(vrr_ms(m + '-01 00:00:00')).toLocaleDateString('en-US', { month: 'long', year: 'numeric' });
		const nums = x => `<td class="num">${vrr_g(x.runs)}</td><td class="num">${vrr_g(x.units)}</td><td class="num">${vrr_g(x.oil)}</td><td class="num">${vrr_g(x.oil_per_unit)}</td><td class="num">${vrr_g(x.loss)}</td>`;
		$m.html(`<div class="mg-table-wrap"><table class="mg-table"><thead><tr>
			${['Month', 'SKU Type', 'Oil', 'White Label / Retail'].map(h => `<th>${__(h)}</th>`).join('')}
			${['Runs', 'Units Made', 'Oil Used (g)', 'Oil per Unit (g)', 'Filling Loss (g)'].map(h => `<th class="num">${__(h)}</th>`).join('')}</tr></thead>
			<tbody>${months.map(m => m.rows.map(r => `<tr><td>${name(m.month)}</td><td>${vrr_esc(r.sku_type)}</td><td>${vrr_esc(r.oil_type)}</td><td>${vrr_esc(__(r.packaging))}</td>${nums(r)}</tr>`).join('')
				+ `<tr class="mg-group"><td colspan="4">${__('{0} total', [name(m.month)])}</td>${nums(m)}</tr>`).join('')}</tbody>
			<tfoot><tr class="mg-total"><td colspan="4">${__('Grand total')}</td>${nums(total)}</tr></tfoot></table></div>
			<p class="mg-hint">${__('Filling loss = oil used minus units × fill size. Its cost is already inside the unit cost.')}</p>`);
	}

	// loss % per oven run, oldest to newest; the table below holds the same numbers
	render_chart() {
		const $c = this.$.find('.vrr-chart');
		if (!this.report || this.tab !== 'reports' || this.rep !== 'loss') return;
		const runs = [...this.report.runs].reverse();
		if (runs.length < 2) return $c.empty();
		const W = Math.max(320, $c.width() || 900), H = 190, L = 44, R = 56, T = 14, B = 28;
		const peak = Math.max(...runs.map(r => r.loss_pct), 1), step = [1, 2, 5, 10, 20, 25].find(s => peak / s <= 4) || 50, max = Math.ceil(peak / step) * step;
		const x = i => L + (W - L - R) * i / (runs.length - 1), y = v => T + (H - T - B) * (1 - v / max);
		const grid = [];
		for (let v = 0; v <= max; v += step) grid.push(`<line class="grid" x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}"/><text x="${L - 8}" y="${y(v) + 4}" text-anchor="end">${v}%</text>`);
		const last = runs.length - 1;
		$c.html(`<div class="mg-panel"><div class="mg-panel-head"><h2 class="mg-h2">${__('Loss % per oven run')}</h2></div>
			<div class="vrr-plot"><svg width="${W}" height="${H}" role="img" aria-label="${__('Loss % per oven run')}">${grid.join('')}
			<text x="${L}" y="${H - 8}">${vrr_day(runs[0].date)}</text><text x="${W - R}" y="${H - 8}" text-anchor="end">${vrr_day(runs[last].date)}</text>
			<line class="cross" y1="${T}" y2="${H - B}" hidden/>
			<polyline class="line" points="${runs.map((r, i) => x(i) + ',' + y(r.loss_pct)).join(' ')}"/>
			${runs.length <= 40 ? runs.map((r, i) => `<circle class="dot" cx="${x(i)}" cy="${y(r.loss_pct)}" r="4"/>`).join('') : ''}
			<circle class="dot hot" r="6" hidden/><text class="end" x="${x(last) + 10}" y="${y(runs[last].loss_pct) + 4}">${vrr_pct(runs[last].loss_pct)}</text></svg>
			<div class="vrr-tip" hidden></div></div></div>`);
		const plot = $c.find('.vrr-plot')[0], tip = $c.find('.vrr-tip')[0], cross = $c.find('.cross')[0], hot = $c.find('.hot')[0];
		const show = on => [tip, cross, hot].forEach(e => e.toggleAttribute('hidden', !on));
		plot.addEventListener('pointerleave', () => show(false));
		plot.addEventListener('pointermove', e => {
			const px = e.clientX - plot.getBoundingClientRect().left;
			const i = Math.min(last, Math.max(0, Math.round((px - L) / ((W - L - R) / last)))), r = runs[i];
			cross.setAttribute('x1', x(i)); cross.setAttribute('x2', x(i));
			hot.setAttribute('cx', x(i)); hot.setAttribute('cy', y(r.loss_pct));
			tip.innerHTML = `<b>${vrr_pct(r.loss_pct)}</b><div>${vrr_esc(r.id)}</div><div>${vrr_day(r.date)} · ${vrr_g(r.loss)} g of ${vrr_g(r.rosin_in)} g</div>`;
			show(true);
			tip.style.left = (x(i) + tip.offsetWidth + 20 < W ? x(i) + 14 : x(i) - tip.offsetWidth - 14) + 'px';
			tip.style.top = H - B - tip.offsetHeight - 6 + 'px';
		});
	}

	// ---------- run detail ----------
	detail_dialog(run) {
		const done = !!run.end;
		const d = new frappe.ui.Dialog({
			title: run.id, size: 'extra-large', fields: [{ fieldname: 'body', fieldtype: 'HTML' }],
			...(!done && this.board.can_run ? { primary_action_label: __('Complete Run'), primary_action: () => { d.hide(); this.complete_dialog(run); } } : {}),
		});
		const fact = (k, v) => (v ? `<div><dt>${k}</dt><dd>${v}</dd></div>` : '');
		d.fields_dict.body.$wrapper.html(`<div class="vrr-dlg">
			<dl class="vrr-facts">${fact(__('Status'), `<span class="mg-badge ${done ? 'good' : 'act'}">${done ? __('Completed') : __('In Oven')}</span>`)}
				${fact(__('Oven'), vrr_esc(run.oven))}${fact(__('Operator'), vrr_esc(run.operator_name))}${fact(__('Started'), vrr_when(run.start))}${fact(__('Completed'), vrr_when(run.end))}
				${fact(__('Elapsed'), vrr_dur((done ? vrr_ms(run.end) : this.now()) - vrr_ms(run.start)))}${fact(__('Notes'), vrr_esc(run.notes))}</dl>
			<div class="vrr-scroll"><table class="mg-table"><thead><tr><th>${__('Output Item')}</th><th>${__('Rosin Inputs')}</th><th class="num">${__('Rosin In (g)')}</th><th class="num">${__('Output (g)')}</th><th class="num">${__('Loss (g)')}</th><th class="num">${__('Loss %')}</th><th>${__('Documents')}</th></tr></thead>
			<tbody>${run.batches.map(b => `<tr><td>${vrr_link('Item', b.vrr_item, b.vrr_name)}<div class="mg-muted">${vrr_esc(b.output_type)} · ${vrr_esc(b.vrr_item)}${b.tag ? ' · ' + vrr_link('Metrc Package', b.tag) : ''}</div></td>
				<td>${b.inputs.map(i => `<div>${vrr_link('Item', i.item_code, i.item_name)} · ${vrr_g(i.qty)} g <span class="mg-badge">${vrr_esc(i.tier)}</span><div class="mg-muted">${vrr_esc(vrr_wh(i.warehouse))}${i.package ? ' · ' + vrr_link('Metrc Package', i.package) : ''}</div></div>`).join('')}</td>
				<td class="num">${vrr_g(b.rosin_in)}</td>${b.done ? `<td class="num">${vrr_g(b.vrr_out)}</td><td class="num">${vrr_g(b.loss)}</td><td class="num">${vrr_pct(b.loss_pct)}</td>` : '<td class="num">–</td><td class="num">–</td><td class="num">–</td>'}
				<td class="vrr-docs">${[['Work Order', b.work_order, __('Work Order')], ['Job Card', b.job_card, __('Job Card')], ...b.transfer_entries.map(s => ['Stock Entry', s, __('Transfer')]), ['Stock Entry', b.manufacture_entry, __('Manufacture')]]
					.filter(x => x[1]).map(x => `<div><span class="mg-muted">${x[2]}</span> ${vrr_link(x[0], x[1])}</div>`).join('')}</td></tr>`).join('')}</tbody>
			${done ? `<tfoot><tr class="mg-total"><td colspan="2">${__('Oven run total')}</td><td class="num">${vrr_g(run.rosin_in)}</td><td class="num">${vrr_g(run.vrr_out)}</td><td class="num">${vrr_g(run.loss)}</td><td class="num">${vrr_pct(run.loss_pct)}</td><td></td></tr></tfoot>` : ''}</table></div></div>`);
		d.show();
	}

	// ---------- complete run ----------
	complete_dialog(run) {
		const open = run.batches.filter(b => !b.done && !b.stopped);
		const only_vrr = open.every(b => b.output_type === 'VRR');
		const out_label = only_vrr ? __('VRR Out (g)') : __('Output (g)'), tag_label = only_vrr ? __('METRC Tag for VRR') : __('METRC Tag for Output');
		const now = new Date(this.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16);
		const d = new frappe.ui.Dialog({
			title: __('Complete {0}', [run.id]), size: 'extra-large', fields: [{ fieldname: 'body', fieldtype: 'HTML' }],
			primary_action_label: __('Complete Run'), primary_action: () => submit(),
		});
		const $b = d.fields_dict.body.$wrapper.html(`<div class="vrr-dlg">
			<div class="vrr-head"><label><span>${__('End Date/Time')}</span><input type="datetime-local" class="vrr-in" data-k="end" value="${now}"></label></div>
			<div class="vrr-scroll"><table class="mg-table vrr-edit"><thead><tr><th>${only_vrr ? __('VRR Item') : __('Output Item')}</th><th class="num">${__('Rosin In (g)')}</th><th>${out_label}</th><th class="num">${__('Decarb Loss (g)')}</th><th class="num">${__('Loss %')}</th><th>${tag_label}</th></tr></thead>
			<tbody>${open.map((b, i) => `<tr data-i="${i}"><td><b>${vrr_esc(b.vrr_name)}</b><div class="mg-muted">${b.inputs.map(x => vrr_esc(x.item_name)).join(' + ')}</div></td>
				<td class="num">${vrr_g(b.rosin_in)}</td><td><input class="vrr-in num" type="number" min="0" step="any" inputmode="decimal" data-k="out" aria-label="${out_label}"></td>
				<td class="num" data-k="loss">–</td><td class="num" data-k="pct">–</td>
				<td><div class="vrr-tag"><input class="vrr-in" data-k="tag" placeholder="${__('Optional')}" aria-label="${tag_label}"><button type="button" class="mg-btn icon vrr-scan" aria-label="${__('Scan with camera')}" title="${__('Scan with camera')}">${VRR_CAM}</button></div></td></tr>`).join('')}</tbody>
			<tfoot><tr class="mg-total"><td>${__('Oven run total')}</td><td class="num">${vrr_g(open.reduce((a, b) => a + b.rosin_in, 0))}</td><td data-t="out">–</td><td class="num" data-t="loss">–</td><td class="num" data-t="pct">–</td><td></td></tr></tfoot></table></div></div>`);
		const rows = $b.find('tbody tr').toArray();
		const out = i => Number(rows[i].querySelector('[data-k="out"]').value) || 0;
		const calc = () => {
			let tin = 0, tout = 0;
			open.forEach((b, i) => {
				const o = out(i), loss = vrr_r3(b.rosin_in - o), bad = o > b.rosin_in;
				rows[i].querySelector('[data-k="loss"]').textContent = o ? vrr_g(loss) : '–';
				rows[i].querySelector('[data-k="pct"]').textContent = o ? vrr_pct(loss / b.rosin_in * 100) : '–';
				rows[i].classList.toggle('bad', bad);
				if (o) { tin += b.rosin_in; tout += o; }
			});
			$b.find('[data-t="out"]').text(tout ? vrr_g(tout) : '–');
			$b.find('[data-t="loss"]').text(tout ? vrr_g(tin - tout) : '–');
			$b.find('[data-t="pct"]').text(tout ? vrr_pct((tin - tout) / tin * 100) : '–');
		};
		$b.on('input', '[data-k="out"]', calc);
		rows.forEach(tr => {
			const input = tr.querySelector('[data-k="tag"]');
			vrr_combo(input, { free: true, options: async txt => (await vrr_call('search_tags', { txt })).map(t => ({ value: t, label: t })), on_pick: () => {} });
			tr.querySelector('.vrr-scan').addEventListener('click', () => vrr_scan_camera(tag => { input.value = tag; }));
		});
		const submit = async () => {
			const fail = (i, msg) => { rows[i].querySelector('[data-k="out"]').focus(); frappe.msgprint({ title: open[i].vrr_name, message: msg, indicator: 'orange' }); };
			for (let i = 0; i < open.length; i++) {
				if (out(i) <= 0) return fail(i, __('Enter {0} output.', [__(open[i].output_type)]));
				if (out(i) > open[i].rosin_in) return fail(i, __('{0} output cannot exceed rosin input.', [__(open[i].output_type)]));
			}
			d.disable_primary_action();
			try {
				const end = $b.find('[data-k="end"]').val();
				await vrr_call('complete_run', {
					oven_run_id: run.id, end: end === now ? null : end.replace('T', ' ') + ':00',
					outputs: JSON.stringify(open.map((b, i) => ({ work_order: b.work_order, vrr_out: out(i), tag: rows[i].querySelector('[data-k="tag"]').value.trim().toUpperCase() || null }))),
				}, __('Completing run…'));
				d.hide();
				frappe.show_alert({ message: __('{0} completed.', [run.id]), indicator: 'green' });
				this.refresh();
			} catch (e) {
				d.enable_primary_action();
			}
		};
		d.show();
		setTimeout(() => rows[0] && rows[0].querySelector('[data-k="out"]').focus(), 350);
	}

	// ---------- new oven run ----------
	async new_run_dialog() {
		const setup = await vrr_call('get_setup', {}, __('Loading…'));
		new VRRNewRun(this, setup);
	}

	async new_filling_dialog(keep) {
		const setup = await vrr_call(VRR_F + 'get_filling_setup', {}, __('Loading…'));
		new VRRFilling(this, setup, keep);
	}
}

class VRRNewRun {
	constructor(board, setup) {
		this.board = board;
		this.s = setup;
		this.items = {}; // rosin item -> {name, tier, stock: [{warehouse, available}]}
		setup.stock.forEach(r => {
			(this.items[r.item_code] = this.items[r.item_code] || { name: r.item_name, tier: r.item_group, stock: [] }).stock.push({ warehouse: r.warehouse, available: r.available });
		});
		this.batches = [this.blank()];
		this.d = new frappe.ui.Dialog({
			title: __('New Oven Run'), size: 'extra-large', fields: [{ fieldname: 'body', fieldtype: 'HTML' }],
			primary_action_label: __('Start Run'), primary_action: () => this.start(),
			secondary_action_label: __('Add Batch'), secondary_action: () => { this.batches.push(this.blank()); this.render(); this.focus_last(); },
		});
		this.start_default = setup.now.slice(0, 16).replace(' ', 'T');
		const opt = (v, l, on) => `<option value="${vrr_esc(v)}"${on ? ' selected' : ''}>${vrr_esc(l)}</option>`;
		this.$b = this.d.fields_dict.body.$wrapper.html(`<div class="vrr-dlg"><div class="vrr-head">
			<label><span>${__('Oven')}</span><select class="vrr-in" data-h="oven">${setup.ovens.map(o => opt(o, o, o === setup.default_oven)).join('')}</select></label>
			<label><span>${__('Start Date/Time')}</span><input class="vrr-in" type="datetime-local" data-h="start" value="${this.start_default}"></label>
			<label><span>${__('Operator')}</span><select class="vrr-in" data-h="operator"><option value=""></option>${setup.employees.map(e => opt(e.name, e.employee_name, e.name === setup.operator)).join('')}</select></label>
			<label class="wide"><span>${__('Notes')}</span><input class="vrr-in" data-h="notes" maxlength="300"></label></div><div class="vrr-batches"></div></div>`);
		this.events();
		this.render();
		this.d.show();
	}

	blank() { const last = this.batches && this.batches[this.batches.length - 1]; return { type: last ? last.type : 'VRR', vrr: '', auto: false, inputs: [{}] }; }
	focus_last() { const b = this.$b.find('.vrr-batch').last(); b[0].scrollIntoView({ block: 'nearest' }); b.find('[data-k="item"]').first().focus(); }
	stock(r) { const i = this.items[r.item_code]; return i && i.stock.find(s => s.warehouse === r.warehouse); }
	vrr_name(b) { const v = this.s.output_items[b.type].find(x => x.name === b.vrr); return v ? v.item_name : ''; }
	total(b) { return vrr_r3(b.inputs.reduce((a, r) => a + (Number(r.qty) || 0), 0)); }
	// rows of every batch draw from the same stock
	taken(r) { return vrr_r3(this.batches.flatMap(b => b.inputs).filter(x => x.item_code === r.item_code && x.warehouse === r.warehouse).reduce((a, x) => a + (Number(x.qty) || 0), 0)); }

	render() {
		const many = this.batches.length > 1;
		this.$b.find('.vrr-batches').html(this.batches.map((b, bi) => `<section class="vrr-batch" data-b="${bi}">
			<div class="vrr-batch-head"><h3>${__('Batch {0}', [bi + 1])}</h3>
				<div class="vrr-tag"><input class="vrr-in" data-k="scan" placeholder="${__('Scan METRC package')}" aria-label="${__('Scan METRC package')}"><button type="button" class="mg-btn icon vrr-scan" aria-label="${__('Scan with camera')}" title="${__('Scan with camera')}">${VRR_CAM}</button></div>
				${many ? `<button type="button" class="mg-btn sm danger" data-do="drop-batch">${__('Remove batch')}</button>` : ''}</div>
			<div class="vrr-rows"><div class="vrr-row vrr-row-h"><span>${__('Rosin Item')}</span><span>${__('Source Warehouse')}</span><span class="num">${__('Available (g)')}</span><span>${__('Qty In (g)')}</span><span>${__('METRC Package')}</span><span></span></div>
			${b.inputs.map((r, ri) => this.row(r, ri, b.inputs.length)).join('')}</div>
			<button type="button" class="mg-btn sm" data-do="add-row">${VRR_PLUS} ${__('Add rosin')}</button>
			<div class="vrr-batch-foot"><label class="vrr-type"><span>${__('Output Type')}</span><select class="vrr-in" data-k="type">${Object.keys(this.s.output_items).map(t => `<option value="${t}"${t === b.type ? ' selected' : ''}>${__(t)}</option>`).join('')}</select></label>
				<label><span>${__('{0} Item', [__(b.type)])}</span><input class="vrr-in" data-k="vrr" placeholder="${__('Select {0} item', [__(b.type)])}" value="${vrr_esc(this.vrr_name(b))}"></label>
				<span class="mg-hint" data-k="hint"></span><div class="vrr-total"><span>${__('Rosin In (g)')}</span><b data-k="total"></b></div></div></section>`).join(''));
		this.$b.find('.vrr-batch').each((bi, el) => this.wire(el, this.batches[bi]));
		this.update();
	}

	row(r, ri, n) {
		const item = this.items[r.item_code];
		const packs = this.s.packages.filter(p => p.item_code === r.item_code && p.warehouse === r.warehouse);
		return `<div class="vrr-row" data-r="${ri}">
			<input class="vrr-in" data-k="item" data-l="${__('Rosin Item')}" placeholder="${__('Search rosin')}" aria-label="${__('Rosin Item')}" value="${vrr_esc(item ? item.name : '')}">
			<select class="vrr-in" data-k="warehouse" aria-label="${__('Source Warehouse')}" ${item ? '' : 'disabled'}>${item ? item.stock.map(s => `<option value="${vrr_esc(s.warehouse)}"${s.warehouse === r.warehouse ? ' selected' : ''}>${vrr_esc(vrr_wh(s.warehouse))}</option>`).join('') : ''}</select>
			<span class="num vrr-avail" data-k="avail"></span>
			<input class="vrr-in num" type="number" min="0" step="any" inputmode="decimal" data-k="qty" placeholder="${__('Grams')}" aria-label="${__('Qty In (g)')}" value="${r.qty == null ? '' : r.qty}">
			<select class="vrr-in" data-k="package" aria-label="${__('METRC Package')}" ${packs.length ? '' : 'disabled'}><option value="">${packs.length ? __('None') : __('No package')}</option>${packs.map(p => `<option value="${vrr_esc(p.name)}"${p.name === r.package ? ' selected' : ''}>${vrr_esc(p.name)} (${vrr_g(p.quantity)} g)</option>`).join('')}</select>
			${n > 1 ? `<button type="button" class="mg-btn icon" data-do="drop-row" aria-label="${__('Remove rosin')}" title="${__('Remove rosin')}">${VRR_X}</button>` : '<span></span>'}</div>`;
	}

	wire(el, b) {
		const all = Object.entries(this.items).map(([code, i]) => ({
			value: code, label: i.name, sub: `${i.tier} · ${vrr_g(i.stock.reduce((a, s) => a + s.available, 0))} g`, find: `${i.name} ${code}`,
		}));
		el.querySelectorAll('[data-r]').forEach(row => {
			const r = b.inputs[row.dataset.r];
			const input = row.querySelector('[data-k="item"]');
			vrr_combo(input, {
				options: txt => vrr_match(all, txt), text: () => (this.items[r.item_code] || { name: '' }).name,
				on_pick: o => { Object.assign(r, { item_code: o.value, warehouse: this.items[o.value].stock[0].warehouse, package: '' }); this.suggest(b); this.render(); this.focus(b, r, 'qty'); },
			});
		});
		const vrr = el.querySelector('[data-k="vrr"]');
		vrr_combo(vrr, {
			options: txt => [...vrr_match(this.s.output_items[b.type].map(v => ({ value: v.name, label: v.item_name, sub: v.name, find: `${v.item_name} ${v.name}` })), txt),
				{ value: '', label: __('Create new {0} item…', [__(b.type)]), action: () => this.create_item(b, txt) }],
			text: () => this.vrr_name(b), on_pick: o => { b.vrr = o.value; b.auto = false; this.update(); },
		});
		const scan = el.querySelector('[data-k="scan"]');
		scan.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); const t = scan.value; scan.value = ''; this.add_package(b, t); } });
		el.querySelector('.vrr-scan').addEventListener('click', () => vrr_scan_camera(t => this.add_package(b, t)));
	}

	events() {
		const at = e => { const b = this.batches[e.target.closest('[data-b]').dataset.b], row = e.target.closest('[data-r]'); return [b, row && b.inputs[row.dataset.r], row]; };
		this.$b.on('input', '[data-k="qty"]', e => { at(e)[1].qty = e.target.value === '' ? null : Number(e.target.value); this.update(); });
		this.$b.on('change', '[data-k="warehouse"]', e => { Object.assign(at(e)[1], { warehouse: e.target.value, package: '' }); this.render(); });
		this.$b.on('change', '[data-k="type"]', e => { const b = at(e)[0]; Object.assign(b, { type: e.target.value, vrr: '', auto: false }); this.suggest(b); this.render(); });
		this.$b.on('change', '[data-k="package"]', e => {
			const [b, r] = at(e);
			r.package = e.target.value;
			const p = this.s.packages.find(x => x.name === r.package);
			if (p && !r.qty) r.qty = Math.min(p.quantity, this.stock(r).available);
			this.render();
			this.focus(b, r, 'qty');
		});
		this.$b.on('click', '[data-do]', e => {
			const [b, , row] = at(e), what = e.currentTarget.dataset.do;
			if (what === 'add-row') b.inputs.push({});
			if (what === 'drop-row') b.inputs.splice(row.dataset.r, 1);
			if (what === 'drop-batch') this.batches.splice(this.batches.indexOf(b), 1);
			this.suggest(b);
			this.render();
			if (what === 'add-row') this.focus(b, b.inputs[b.inputs.length - 1], 'item');
		});
	}

	focus(b, r, k) { this.$b.find(`[data-b="${this.batches.indexOf(b)}"] [data-r="${b.inputs.indexOf(r)}"] [data-k="${k}"]`).trigger('focus'); }

	// one rosin: its strain's VRR item. A blend: the user picks, so an automatic pick is taken back.
	suggest(b) {
		const codes = [...new Set(b.inputs.map(r => r.item_code).filter(Boolean))];
		if (b.vrr && !b.auto) return;
		b.vrr = codes.length === 1 ? this.s.suggestions[b.type][codes[0]] || '' : '';
		b.auto = !!b.vrr;
	}

	update() {
		this.$b.find('.vrr-batch').each((bi, el) => {
			const b = this.batches[bi], kinds = new Set(b.inputs.map(r => r.item_code).filter(Boolean)).size;
			el.querySelector('[data-k="total"]').textContent = vrr_g(this.total(b));
			el.querySelector('[data-k="hint"]').textContent = b.auto ? __('Suggested from the strain name') : !b.vrr && kinds > 1 ? __('Blend: select the {0} item', [__(b.type)]) : !b.vrr && kinds === 1 ? __('No match for this strain') : '';
			el.querySelectorAll('[data-r]').forEach(row => {
				const r = b.inputs[row.dataset.r], s = this.stock(r);
				row.querySelector('[data-k="avail"]').textContent = s ? vrr_g(s.available) : '';
				row.classList.toggle('bad', !!s && this.taken(r) > s.available + 0.0005);
			});
		});
	}

	async add_package(b, value) {
		const tag = String(value || '').trim().toUpperCase();
		if (!tag) return;
		if (this.batches.some(x => x.inputs.some(r => r.package === tag))) return frappe.show_alert({ message: __('Package {0} is already added.', [vrr_esc(tag)]), indicator: 'orange' });
		// same lookup as Pull Packages on the Conversion Entry
		const p = await frappe.call({ method: 'cm_metrc_package_lookup', args: { tag } }).then(r => r.message).catch(() => null);
		if (!p) return;
		if (!this.items[p.item_code]) return frappe.msgprint(__('{0} is not a Tier 1, Tier 2 or Tier 3 rosin in stock.', [vrr_esc(p.item_name || p.item_code)]));
		const row = { item_code: p.item_code, warehouse: p.warehouse, package: p.name };
		const s = this.stock(row);
		if (!s) return frappe.msgprint(__('{0} has no stock in {1}.', [vrr_esc(p.item_name), vrr_esc(p.warehouse)]));
		if (!this.s.packages.some(x => x.name === p.name)) this.s.packages.push({ name: p.name, item_code: p.item_code, quantity: p.quantity, warehouse: p.warehouse });
		row.qty = Math.min(p.quantity, s.available);
		const empty = b.inputs.findIndex(r => !r.item_code);
		if (empty >= 0) b.inputs[empty] = row; else b.inputs.push(row);
		this.suggest(b);
		this.render();
		this.$b.find(`[data-b="${this.batches.indexOf(b)}"] [data-k="scan"]`).trigger('focus');
	}

	create_item(b, txt) {
		const first = this.items[(b.inputs.find(r => r.item_code) || {}).item_code];
		const guess = txt || (first ? first.name.replace(/\s*-?\s*t\d\s*$/i, '') : '');
		frappe.prompt([{ fieldname: 'strain', fieldtype: 'Data', label: __('Strain Name'), reqd: 1, default: guess, description: __('Item group {0}, UOM Gram, Moving Average.', [__(b.type)]) }], async v => {
			const item = await vrr_call('create_vrr_item', { strain: v.strain, output_type: b.type }, __('Creating item…'));
			this.s.output_items[b.type].push(item);
			b.vrr = item.name;
			b.auto = false;
			this.render();
			frappe.show_alert({ message: __('{0} created.', [vrr_esc(item.item_name)]), indicator: 'green' });
		}, __('New {0} Item', [__(b.type)]), __('Create'));
	}

	async start() {
		const fail = (bi, msg) => frappe.msgprint({ title: __('Batch {0}', [bi + 1]), message: msg, indicator: 'orange' });
		for (const [bi, b] of this.batches.entries()) {
			const rows = b.inputs.filter(r => r.item_code);
			if (!rows.length) return fail(bi, __('Add at least one rosin input.'));
			if (rows.some(r => !(r.qty > 0))) return fail(bi, __('Enter Qty In.'));
			if (rows.some(r => this.taken(r) > this.stock(r).available + 0.0005)) return fail(bi, __('Qty exceeds available stock in the selected warehouse.'));
			if (!b.vrr) return fail(bi, b.type === 'VRR' ? __('Select a VRR item.') : __('Select a Food Grade item.'));
		}
		const h = k => this.$b.find(`[data-h="${k}"]`).val();
		this.d.disable_primary_action();
		try {
			const r = await vrr_call('start_run', {
				oven: h('oven'), operator: h('operator'), notes: h('notes'),
				start: h('start') && h('start') !== this.start_default ? h('start').replace('T', ' ') + ':00' : null,
				batches: JSON.stringify(this.batches.map(b => ({ output_type: b.type, vrr_item: b.vrr, inputs: b.inputs.filter(x => x.item_code) }))),
			}, __('Starting run…'));
			this.d.hide();
			frappe.show_alert({ message: __('{0} started.', [r.oven_run_id]), indicator: 'green' });
			this.board.show_tab('decarb');
			this.board.refresh();
		} catch (e) {
			this.d.enable_primary_action();
		}
	}
}

// New filling run: oil + hardware (+ packaging for Retail) -> units of one SKU, posted in one step.
class VRRFilling {
	constructor(board, setup, keep) {
		this.board = board;
		this.s = setup;
		const index = rows => rows.reduce((m, r) => {
			(m[r.item_code] = m[r.item_code] || { name: r.item_name, group: r.item_group, strain: r.strain, stock: [] }).stock.push({ warehouse: r.warehouse, available: r.available });
			return m;
		}, {});
		this.items = { oils: index(setup.oils), hardware: index(setup.hardware), packing: index(setup.hardware) };
		this.st = { process: setup.processes[0].name, packaging: setup.labels[0], sku: '', auto: false, units: null, tag: '', start: '', end: setup.now.slice(0, 16).replace(' ', 'T'), operator: setup.operator || '', ...(keep || {}), oils: [{}], hardware: [{}], packing: [{}] };
		// same hardware again when posting several SKUs in a row
		if (keep && keep.hw && this.items.hardware[keep.hw]) this.st.hardware = [this.pick('hardware', keep.hw)];
		this.end_default = this.st.end;
		this.d = new frappe.ui.Dialog({
			title: __('New Filling Run'), size: 'extra-large', fields: [{ fieldname: 'body', fieldtype: 'HTML' }],
			primary_action_label: __('Post'), primary_action: () => this.post(false),
			secondary_action_label: __('Post and Add Another'), secondary_action: () => this.post(true),
		});
		this.$b = this.d.fields_dict.body.$wrapper;
		this.events();
		this.render();
		this.d.show();
	}

	get p() { return this.s.processes.find(p => p.name === this.st.process); }
	get sku() { return this.s.skus.find(x => x.name === this.st.sku); }
	get size() { return this.p.size || (this.sku ? this.s.jar_sizes[this.sku.item_group] || 0 : 0); }
	lists() { return this.st.packaging === 'Retail' ? ['oils', 'hardware', 'packing'] : ['oils', 'hardware']; }
	pick(list, code) { return { item_code: code, warehouse: this.items[list][code].stock[0].warehouse, package: '', qty: null, auto: true }; }
	stock(list, r) { const i = this.items[list][r.item_code]; return i && i.stock.find(s => s.warehouse === r.warehouse); }
	// hardware and packaging rows can draw from the same stock
	taken(r) { return vrr_r3(this.lists().flatMap(l => this.st[l]).filter(x => x.item_code === r.item_code && x.warehouse === r.warehouse).reduce((a, x) => a + (Number(x.qty) || 0), 0)); }
	oil() { return vrr_r3(this.st.oils.filter(r => r.item_code).reduce((a, r) => a + (Number(r.qty) || 0), 0)); }

	// untouched quantities follow the units: one hardware / box per unit, and the full fill when there is one oil
	fill_auto() {
		const u = Number(this.st.units) || 0;
		this.st.hardware.concat(this.st.packing).forEach(r => { if (r.auto) r.qty = u || null; });
		const o = this.st.oils.filter(r => r.item_code);
		o.forEach(r => { if (r.auto) r.qty = o.length === 1 && u && this.size ? vrr_r3(u * this.size) : null; });
	}

	suggest() {
		if (this.st.sku && !this.st.auto) return;
		const codes = [...new Set(this.st.oils.map(r => r.item_code).filter(Boolean))], strain = codes.length === 1 && this.items.oils[codes[0]].strain;
		const same = strain ? this.s.skus.filter(x => this.p.outputs.includes(x.item_group) && x.strain === strain) : [];
		// one strain can have a live resin and a VRR product, and an old duplicate kept in Gram
		const score = x => (/live resin|llr/i.test(x.item_name) === (this.p.oil === 'LLR') ? 2 : 0) + (x.stock_uom !== 'Gram' ? 1 : 0);
		const hit = [...same].sort((a, b) => score(b) - score(a))[0];
		this.st.sku = hit ? hit.name : '';
		this.st.auto = !!hit;
	}

	render() {
		const st = this.st, opt = (v, l, on) => `<option value="${vrr_esc(v)}"${on ? ' selected' : ''}>${vrr_esc(l)}</option>`;
		const title = { oils: this.p.oil === 'Rosin' ? __('Rosin') : __('{0} oil', [this.p.oil]), hardware: this.p.kind === 'Jars' ? __('Jar') : __('Hardware'), packing: __('Packaging') };
		this.$b.html(`<div class="vrr-dlg"><div class="vrr-head four">
			<label><span>${__('Process')}</span><select class="vrr-in" data-h="process">${this.s.processes.map(p => opt(p.name, __(p.name), p.name === st.process)).join('')}</select></label>
			<label><span>${__('White Label / Retail')}</span><select class="vrr-in" data-h="packaging">${this.s.labels.map(l => opt(l, __(l), l === st.packaging)).join('')}</select></label>
			<label><span>${__('Start Date/Time')}</span><input class="vrr-in" type="datetime-local" data-h="start" value="${st.start}"></label>
			<label><span>${__('End Date/Time')}</span><input class="vrr-in" type="datetime-local" data-h="end" value="${st.end}"></label></div>
			${this.lists().map(l => `<section class="vrr-batch" data-l="${l}"><div class="vrr-batch-head"><h3>${title[l]}</h3></div>
				<div class="vrr-rows"><div class="vrr-row vrr-row-h ${l === 'oils' ? '' : 'part'}"><span>${__('Item')}</span><span>${__('Source Warehouse')}</span><span class="num">${__('Available')}</span><span>${l === 'oils' ? __('Grams Used (incl. filler loss)') : __('Qty Used')}</span>${l === 'oils' ? `<span>${__('METRC Package')}</span>` : ''}<span></span></div>
				${st[l].map((r, i) => this.row(l, r, i)).join('')}</div>
				<button type="button" class="mg-btn sm" data-do="add">${VRR_PLUS} ${l === 'oils' ? __('Add oil') : __('Add item')}</button></section>`).join('')}
			<section class="vrr-batch"><div class="vrr-batch-head"><h3>${__('Finished product')}</h3><span class="mg-hint" data-k="hint"></span></div>
				<div class="vrr-head four"><label class="two"><span>${__('Product')}</span><input class="vrr-in" data-h="sku" placeholder="${__('Select product')}" value="${vrr_esc(this.sku ? this.sku.item_name : '')}"></label>
				<label><span>${__('Units Made')}</span><input class="vrr-in num" type="number" min="1" step="1" inputmode="numeric" data-h="units" value="${st.units == null ? '' : st.units}"></label>
				<label><span>${__('Operator')}</span><select class="vrr-in" data-h="operator"><option value=""></option>${this.s.employees.map(e => opt(e.name, e.employee_name, e.name === st.operator)).join('')}</select></label>
				<label class="two"><span>${__('METRC Tag')}</span><div class="vrr-tag"><input class="vrr-in" data-h="tag" placeholder="${__('Optional')}" value="${vrr_esc(st.tag)}"><button type="button" class="mg-btn icon vrr-scan" aria-label="${__('Scan with camera')}" title="${__('Scan with camera')}">${VRR_CAM}</button></div></label></div>
				<dl class="vrr-nums vrr-sum"><div><dt>${__('Oil used')}</dt><dd data-k="oil"></dd></div><div><dt>${__('Units × fill size')}</dt><dd data-k="target"></dd></div><div><dt>${__('Filling loss')}</dt><dd data-k="loss"></dd></div><div><dt>${__('Oil per unit')}</dt><dd data-k="per"></dd></div></dl></section></div>`);
		this.wire();
		this.update();
	}

	row(l, r, i) {
		const item = this.items[l][r.item_code], oil = l === 'oils';
		const packs = oil ? this.s.packages.filter(p => p.item_code === r.item_code && p.warehouse === r.warehouse) : [];
		return `<div class="vrr-row ${oil ? '' : 'part'}" data-r="${i}">
			<input class="vrr-in" data-k="item" placeholder="${__('Search')}" aria-label="${__('Item')}" value="${vrr_esc(item ? item.name : '')}">
			<select class="vrr-in" data-k="warehouse" aria-label="${__('Source Warehouse')}" ${item ? '' : 'disabled'}>${item ? item.stock.map(s => `<option value="${vrr_esc(s.warehouse)}"${s.warehouse === r.warehouse ? ' selected' : ''}>${vrr_esc(vrr_wh(s.warehouse))}</option>`).join('') : ''}</select>
			<span class="num vrr-avail" data-k="avail"></span>
			<input class="vrr-in num" type="number" min="0" step="any" inputmode="decimal" data-k="qty" placeholder="${oil ? __('Grams') : __('Qty')}" aria-label="${oil ? __('Grams Used') : __('Qty Used')}">
			${oil ? `<select class="vrr-in" data-k="package" aria-label="${__('METRC Package')}" ${packs.length ? '' : 'disabled'}><option value="">${packs.length ? __('None') : __('No package')}</option>${packs.map(p => `<option value="${vrr_esc(p.name)}"${p.name === r.package ? ' selected' : ''}>${vrr_esc(p.name)} (${vrr_g(p.quantity)} g)</option>`).join('')}</select>` : ''}
			${this.st[l].length > 1 ? `<button type="button" class="mg-btn icon" data-do="drop" aria-label="${__('Remove')}" title="${__('Remove')}">${VRR_X}</button>` : '<span></span>'}</div>`;
	}

	wire() {
		const p = this.p;
		this.$b.find('[data-l] [data-r]').each((i, row) => {
			const l = row.closest('[data-l]').dataset.l, r = this.st[l][row.dataset.r];
			const all = Object.entries(this.items[l]).filter(([, x]) => l !== 'oils' || p.oils.includes(x.group)).map(([code, x]) => ({
				value: code, label: x.name, sub: `${l === 'oils' ? x.group + ' · ' : ''}${vrr_g(x.stock.reduce((a, s) => a + s.available, 0))}${l === 'oils' ? ' g' : ''}`, find: `${x.name} ${code}`,
			}));
			vrr_combo(row.querySelector('[data-k="item"]'), {
				options: txt => vrr_match(all, txt), text: () => (this.items[l][r.item_code] || { name: '' }).name,
				on_pick: o => { Object.assign(r, this.pick(l, o.value)); if (l === 'oils') this.suggest(); this.fill_auto(); this.render(); },
			});
		});
		const skus = this.s.skus.filter(x => p.outputs.includes(x.item_group)).map(x => ({ value: x.name, label: x.item_name, sub: p.size ? x.name : x.item_group, find: `${x.item_name} ${x.name}` }));
		vrr_combo(this.$b.find('[data-h="sku"]')[0], {
			options: txt => vrr_match(skus, txt), text: () => (this.sku ? this.sku.item_name : ''),
			on_pick: o => { this.st.sku = o.value; this.st.auto = false; this.fill_auto(); this.update(); },
		});
		const tag = this.$b.find('[data-h="tag"]')[0];
		vrr_combo(tag, { free: true, options: async txt => (await vrr_call('search_tags', { txt })).map(t => ({ value: t, label: t })), on_pick: o => { this.st.tag = o.value; } });
		this.$b.find('.vrr-scan').on('click', () => vrr_scan_camera(t => { tag.value = this.st.tag = t; }));
	}

	events() {
		const at = e => { const l = e.target.closest('[data-l]').dataset.l, row = e.target.closest('[data-r]'); return [l, row && this.st[l][row.dataset.r], row]; };
		this.$b.on('input change', '[data-h]', e => {
			const k = e.currentTarget.dataset.h, v = e.currentTarget.value;
			if (k === 'sku' || String(this.st[k] == null ? '' : this.st[k]) === v) return;
			this.st[k] = k === 'units' ? (v === '' ? null : Number(v)) : v;
			if (k === 'units') { this.fill_auto(); this.update(); }
			if (k === 'packaging') this.render();
			if (k === 'process') {
				Object.assign(this.st, { sku: '', auto: false });
				this.st.oils = this.st.oils.filter(r => r.item_code && this.p.oils.includes(this.items.oils[r.item_code].group));
				if (!this.st.oils.length) this.st.oils = [{}];
				this.suggest();
				this.fill_auto();
				this.render();
			}
		});
		this.$b.on('input', '[data-k="qty"]', e => { const r = at(e)[1]; r.qty = e.target.value === '' ? null : Number(e.target.value); r.auto = false; this.update(e.target); });
		this.$b.on('change', '[data-k="warehouse"]', e => { Object.assign(at(e)[1], { warehouse: e.target.value, package: '' }); this.render(); });
		this.$b.on('change', '[data-k="package"]', e => { at(e)[1].package = e.target.value; });
		this.$b.on('click', '[data-do]', e => {
			const [l, , row] = at(e);
			if (e.currentTarget.dataset.do === 'add') this.st[l].push({}); else this.st[l].splice(row.dataset.r, 1);
			if (l === 'oils') this.suggest();
			this.fill_auto();
			this.render();
		});
	}

	update(typing) {
		const st = this.st, size = this.size, oil = this.oil(), u = Number(st.units) || 0, target = vrr_r3(u * size);
		this.$b.find('[data-l] [data-r]').each((i, row) => {
			const l = row.closest('[data-l]').dataset.l, r = st[l][row.dataset.r], s = this.stock(l, r), qty = row.querySelector('[data-k="qty"]');
			if (qty !== typing) qty.value = r.qty == null ? '' : r.qty;
			row.querySelector('[data-k="avail"]').textContent = s ? vrr_g(s.available) : '';
			row.classList.toggle('bad', !!s && this.taken(r) > s.available + 0.0005);
		});
		const sku = this.$b.find('[data-h="sku"]')[0];
		if (sku !== document.activeElement) sku.value = this.sku ? this.sku.item_name : '';
		const set = (k, v) => this.$b.find(`[data-k="${k}"]`).text(v);
		set('oil', vrr_g(oil) + ' g');
		set('target', target ? vrr_g(target) + ' g' : '–');
		set('loss', target && oil ? vrr_g(oil - target) + ' g' : '–');
		set('per', u && oil ? vrr_g(oil / u) + ' g' : '–');
		this.$b.find('[data-k="loss"]').toggleClass('vrr-bad', !!target && !!oil && oil < target - 0.0005);
		set('hint', target && oil && oil < target - 0.0005 ? __('Oil used is less than units × fill size. Check the numbers.') : st.auto ? __('Product suggested from the strain name') : '');
	}

	async post(again) {
		const st = this.st, fail = msg => frappe.msgprint({ title: __('New Filling Run'), message: msg, indicator: 'orange' });
		const rows = l => st[l].filter(r => r.item_code), oil = this.p.oil;
		if (!rows('oils').length) return fail(__('Add at least one {0} input.', [oil]));
		if (!rows('hardware').length) return fail(this.p.kind === 'Jars' ? __('Add the jar.') : __('Add the hardware.'));
		if (!st.sku) return fail(__('Select the finished product.'));
		if (!(st.units > 0) || st.units % 1) return fail(__('Enter the units made.'));
		if (!st.start) return fail(__('Enter the start time.'));
		for (const l of this.lists()) for (const r of rows(l)) {
			if (!(r.qty > 0)) return fail(l === 'oils' ? __('Enter the grams used.') : __('Enter the quantity used.'));
			if (this.taken(r) > this.stock(l, r).available + 0.0005) return fail(__('Qty exceeds available stock in the selected warehouse.'));
		}
		if (this._busy) return;
		this._busy = true;
		const send = l => JSON.stringify(rows(l).map(r => ({ item_code: r.item_code, warehouse: r.warehouse, qty: r.qty, package: r.package || null })));
		try {
			const r = await vrr_call(VRR_F + 'post_filling', {
				process: st.process, packaging: st.packaging, sku: st.sku, units: st.units, operator: st.operator || null, tag: (st.tag || '').trim().toUpperCase() || null,
				start: st.start.replace('T', ' ') + ':00', end: st.end && st.end !== this.end_default ? st.end.replace('T', ' ') + ':00' : null,
				oils: send('oils'), hardware: send('hardware'), packing: this.lists().includes('packing') ? send('packing') : '[]',
			}, __('Posting…'));
			const name = this.sku.item_name;
			this.d.hide();
			frappe.show_alert({ message: __('{0} × {1} posted ({2}).', [vrr_g(st.units), vrr_esc(name), vrr_link('Stock Entry', r.stock_entry)]), indicator: 'green' }, 8);
			this.board.refresh();
			if (again) this.board.new_filling_dialog({ process: st.process, packaging: st.packaging, start: st.start, operator: st.operator, hw: rows('hardware')[0].item_code });
		} finally {
			this._busy = false;
		}
	}
}

const vrr_match = (rows, txt) => {
	const words = (txt || '').toLowerCase().split(/\s+/).filter(Boolean);
	return rows.filter(r => words.every(w => r.find.toLowerCase().includes(w))).slice(0, 50);
};

// Type-to-search list under an input. options(txt) -> [{value, label, sub, action}] or a promise of it; text() = what
// the input shows when nothing new was picked; free = keep whatever was typed.
function vrr_combo(input, { options, on_pick, text, free }) {
	let list = null, rows = [], at = 0, turn = 0, timer = null;
	input.setAttribute('autocomplete', 'off');
	input.setAttribute('role', 'combobox');
	input.setAttribute('aria-expanded', 'false');
	const close = () => { turn++; if (list) list.remove(); list = null; input.setAttribute('aria-expanded', 'false'); window.removeEventListener('scroll', moved, true); };
	const moved = e => { if (list && !list.contains(e.target)) place(); };
	const place = () => {
		const r = input.getBoundingClientRect(), below = innerHeight - r.bottom, h = Math.min(list.scrollHeight, 280);
		Object.assign(list.style, { left: r.left + 'px', width: Math.max(r.width, 260) + 'px', top: (below < h + 12 && r.top > below ? r.top - h - 4 : r.bottom + 4) + 'px' });
	};
	const mark = () => list.querySelectorAll('button').forEach((b, i) => { b.setAttribute('aria-selected', i === at); if (i === at) b.scrollIntoView({ block: 'nearest' }); });
	const pick = o => {
		close();
		if (o.action) { input.value = text ? text() : ''; return o.action(); }
		input.value = o.label;
		on_pick(o);
	};
	const open = async txt => {
		const t = ++turn, got = await options(txt);
		if (t !== turn || document.activeElement !== input || !input.isConnected) return;
		rows = got;
		at = free ? -1 : 0; // a free field never takes a row the user did not choose
		if (!list) {
			list = document.createElement('div');
			list.className = 'vrr-combo';
			list.setAttribute('role', 'listbox');
			document.body.appendChild(list);
			window.addEventListener('scroll', moved, true);
			list.addEventListener('mousedown', e => {
				e.preventDefault(); // keep focus in the input
				const b = e.target.closest('button');
				if (b) pick(rows[b.dataset.i]);
			});
		}
		input.setAttribute('aria-expanded', 'true');
		list.innerHTML = rows.map((o, i) => `<button type="button" role="option" tabindex="-1" data-i="${i}" class="${o.action ? 'act' : ''}"><span>${vrr_esc(o.label)}</span>${o.sub ? `<small>${vrr_esc(o.sub)}</small>` : ''}</button>`).join('') || `<div class="mg-muted">${__('Nothing found')}</div>`;
		place();
		if (rows.length) mark();
	};
	input.addEventListener('focus', () => { input.select(); open(''); });
	input.addEventListener('click', () => { if (!list) open(''); });
	input.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => open(input.value), free ? 250 : 0); });
	input.addEventListener('blur', () => { clearTimeout(timer); close(); if (!free && text) input.value = text(); });
	input.addEventListener('keydown', e => {
		if (!list) { if (e.key === 'ArrowDown') open(''); return; }
		if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (rows.length) { at = e.key === 'ArrowDown' ? (at + 1) % rows.length : (Math.max(at, 0) + rows.length - 1) % rows.length; mark(); } }
		else if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); if (rows[at]) pick(rows[at]); else close(); }
		else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); }
	});
}

// Camera scan (barcode or QR), same approach as Pull Packages: a wide, short box so a long METRC barcode fits.
function vrr_scan_camera(on_tag) {
	let scanner = null, done = false, closed = false;
	const stop = () => {
		closed = true;
		const s = scanner;
		scanner = null;
		if (s) s.stop().then(() => s.clear()).catch(() => {});
	};
	const sd = new frappe.ui.Dialog({ title: __('Scan Barcode / QR Code'), fields: [{ fieldname: 'area', fieldtype: 'HTML' }], on_hide: stop });
	sd.show();
	const $area = sd.fields_dict.area.$wrapper.empty().append(`<div style="width:100%"></div><div class="text-muted small text-center mt-2">${__('Hold the barcode flat and level across the box.')}</div>`);
	const id = frappe.dom.set_unique_id($area.children().first());
	frappe.require('/assets/frappe/node_modules/html5-qrcode/html5-qrcode.min.js').then(() => {
		if (closed) return;
		const formats = Object.values(Html5QrcodeSupportedFormats).filter(v => typeof v === 'number'); // eslint-disable-line
		scanner = new Html5Qrcode(id, { formatsToSupport: formats, experimentalFeatures: { useBarCodeDetectorIfSupported: true }, verbose: false }); // eslint-disable-line
		const video = { facingMode: 'environment', width: { ideal: 1920 }, height: { ideal: 1080 }, advanced: [{ focusMode: 'continuous' }] };
		const box = (w, h) => ({ width: Math.max(50, Math.floor(w * 0.92)), height: Math.max(50, Math.floor(Math.min(h * 0.55, w * 0.5))) });
		const on_code = text => { if (done) return; done = true; sd.hide(); on_tag(String(text || '').trim().toUpperCase()); };
		const start = config => scanner.start({ facingMode: 'environment' }, config, on_code, () => {});
		start({ fps: 15, qrbox: box, videoConstraints: video })
			.catch(() => (scanner && !closed ? start({ fps: 15, qrbox: box }) : null))
			.catch(err => { scanner = null; sd.hide(); frappe.msgprint(__('Could not open the camera: {0}', [vrr_esc(err)])); });
	});
}
