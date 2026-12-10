// Production Flow Board: one column per production stage from the Stage Map on Production Flow Board Settings
// (warehouse + item group). Stock cards show material sitting in a stage; job cards show one wash or press Work Order
// with its Job Card clocks and the people on it. Read-only: the server (cannabis_management.production_flow_board)
// builds every number from submitted documents; this file renders and filters (batch, employee, search).
// Look: the Motley Glass kit (public/css/motley_glass.css), like the Wash Plan Board.
const PFB_M = 'cannabis_management.production_flow_board.';
const PFB_REFRESH_MS = 5 * 60 * 1000;
const PFB_COLORS = ['#8e8e93', '#0a84ff', '#ff9f0a', '#af52de', '#34c759', '#30b0c7', '#ff375f', '#5e5ce6'];
const PFB_MO = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const PFB_X = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>';

const pfb_esc = v => String(v == null ? '' : v).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const pfb_num = (n, d = 0) => Number(n || 0).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
const pfb_lbs = n => pfb_num(Math.round((n || 0) * 10) / 10, Math.abs((n || 0) % 1) > 0.049 ? 1 : 0);
const pfb_g = n => pfb_num(Math.round(n || 0));
const pfb_qn = (n, unit) => (unit === 'lbs' ? pfb_lbs(n) : pfb_g(n));
const pfb_qty = (n, unit) => pfb_qn(n, unit) + ' ' + unit;
const pfb_pct = n => (n ? pfb_num(n, 2) + '%' : '–');
const pfb_date = s => {
	if (!s) return '—';
	const [y, m, d] = String(s).slice(0, 10).split('-').map(Number);
	return d + ' ' + PFB_MO[m - 1] + ' ' + y;
};
// "6 Dec 13:23" this year, "6 Dec 2025 13:23" otherwise
const pfb_when = s => {
	if (!s) return '';
	const day = pfb_date(s), t = String(s).slice(11, 16);
	const short = String(s).slice(0, 4) === String(new Date().getFullYear()) ? day.replace(/ \d{4}$/, '') : day;
	return t ? short + ' ' + t : short;
};
// minutes -> "2d 4h" / "3h 12m" / "5m" / "33s"
const pfb_dur = mins => {
	const m0 = Math.max(0, mins || 0);
	if (m0 > 0 && m0 < 1) return Math.round(m0 * 60) + 's';
	const m = Math.round(m0), d = Math.floor(m / 1440), h = Math.floor((m % 1440) / 60), mi = m % 60;
	return d ? d + 'd ' + h + 'h' : h ? h + 'h ' + mi + 'm' : mi + 'm';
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
		this.emp_name = {};
		this.f = { batch: '', emp: '', q: '' };
		this.open = null; // {kind: 'job'|'stock', id}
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

	// minutes since the server built the board, so clocks keep moving between refreshes
	drift() { return this.loaded_at ? (Date.now() - this.loaded_at) / 60000 : 0; }

	// ---------- shell ----------
	shell() {
		this.el.innerHTML = `<div class="mg-bg" aria-hidden="true"><i></i></div>
			<div class="mg-hint pfb-hint">${__('Master Touch Manufacturing. Each column is one stage, set by warehouse and item group. Numbers come from submitted stock entries, Work Orders and Job Cards, so cards move on their own.')}</div>
			<div class="mg-bar"><div class="mg-glass" role="toolbar" aria-label="${__('Filters')}">
				<select class="mg-in pfb-batch" data-f="batch" aria-label="${__('Batch')}"><option value="">${__('All batches')}</option></select>
				<span class="mg-sep"></span>
				<select class="mg-in pfb-emp" data-f="emp" aria-label="${__('Employee')}"><option value="">${__('All employees')}</option></select>
				<span class="mg-sep"></span>
				<input class="mg-in pfb-search" type="search" data-f="q" placeholder="${__('Search strain or work order')}" aria-label="${__('Search strain or work order')}">
			</div><span class="mg-sp"></span><span class="mg-hint pfb-updated" aria-live="polite"></span></div>
			<div class="mg-kpis pfb-kpis"></div>
			<div class="pfb-people" role="group" aria-label="${__('Who is working now')}"></div>
			<div class="mg-scroll pfb-scroll"><div class="mg-cols pfb-board"></div></div>`;
		const $el = $(this.el);
		$el.on('input change', '[data-f]', e => {
			const t = e.currentTarget;
			if (this.f[t.dataset.f] === t.value) return;
			this.f[t.dataset.f] = t.value;
			clearTimeout(this._t);
			this._t = setTimeout(() => this.render(), t.dataset.f === 'q' ? 200 : 0);
		});
		$el.on('click', '.pfb-person', e => {
			const id = e.currentTarget.dataset.e;
			this.f.emp = this.f.emp === id ? '' : id;
			this.render();
		});
		$el.on('click', '.pfb-card', e => this.open_card(e.currentTarget));
		$el.on('keydown', '.pfb-card', e => {
			if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); this.open_card(e.currentTarget); }
		});
	}

	place_bar() {
		if (!this.on_board()) return;
		const head = $(this.el).closest('.page-container').find('.page-head').get(0) || document.querySelector('.navbar');
		const stick = head ? Math.max(0, Math.round(head.getBoundingClientRect().bottom)) + 8 : 108;
		this.el.style.setProperty('--mg-stick', stick + 'px');
	}

	async refresh(alert) {
		const seq = (this._seq = (this._seq || 0) + 1);
		try {
			const r = await frappe.call({ method: PFB_M + 'get_board' });
			if (seq !== this._seq) return;
			this.data = r.message;
			this.loaded_at = Date.now();
			this.emp_name = {};
			(this.data.employees || []).forEach(e => { this.emp_name[e.id] = e.name; });
			this.render();
			if (this.open && this.drawer_open()) this.render_open(true);
			if (alert) frappe.show_alert({ message: __('Board refreshed.'), indicator: 'green' }, 3);
		} catch (e) {
			if (!this.data) this.el.querySelector('.pfb-board').innerHTML = '<div class="mg-empty">' + __('The board could not be loaded.') + '</div>';
		}
	}

	// ---------- filters ----------
	visible() {
		const d = this.data, f = this.f, q = f.q.trim().toLowerCase();
		const stock = d.stock.filter(c => !f.emp && (!f.batch || c.project === f.batch)
			&& (!q || [c.title, c.project].concat(c.strains.map(s => s.item_name + ' ' + s.item_code)).join(' ').toLowerCase().includes(q)));
		const jobs = d.jobs.filter(j => !j.planned_only && (!f.batch || j.project === f.batch)
			&& (!f.emp || j.employees.includes(f.emp))
			&& (!q || [j.strain, j.item_name, j.item_code, j.work_order, j.project_name, j.production_name].join(' ').toLowerCase().includes(q)));
		return { stock, jobs, filtered: !!(f.batch || f.emp || q) };
	}

	is_late(j) {
		return j.status !== 'done' && !j.planned_only && (j.late || j.age + this.drift() > this.data.late_days * 1440);
	}

	// ---------- board ----------
	render() {
		const d = this.data;
		if (!d) return;
		this.fill_selects();
		const { stock, jobs, filtered } = this.visible();
		const stage_total = s => {
			if (!filtered) return s.total;
			if (s.type === 'Wash job' || s.type === 'Press job') return jobs.filter(j => j.stage === s.key && j.status === 'run').reduce((a, j) => a + j.qty, 0);
			return stock.filter(c => c.stage === s.key).reduce((a, c) => a + c.qty, 0);
		};

		// KPI strip
		const wash = d.stages.find(s => s.type === 'Wash job'), press = d.stages.find(s => s.type === 'Press job');
		const ff = wash && d.stages.find(s => s.key === wash.input), hash = press && d.stages.find(s => s.key === press.input);
		const run = jobs.filter(j => j.status === 'run').length, wait = jobs.filter(j => j.status === 'wait').length;
		const lateN = jobs.filter(j => this.is_late(j)).length;
		const short = s => (s ? s.warehouses.map(pfb_short_wh).join(', ') : '');
		this.el.querySelector('.pfb-kpis').innerHTML = [
			ff ? this.kpi(__('FF untouched'), pfb_lbs(stage_total(ff)) + ' lbs', pfb_esc(short(ff))) : '',
			wash ? this.kpi(__('FF in washing'), pfb_lbs(stage_total(wash)) + ' lbs', pfb_esc(short(wash)), 'pfb-key') : '',
			hash ? this.kpi(__('Hash ready'), pfb_g(stage_total(hash)) + ' g', pfb_esc(short(hash))) : '',
			this.kpi(__('Jobs running / waiting'), run + ' / ' + wait, __('wash and press Work Orders')),
			this.kpi(__('Open more than {0} days', [d.late_days]), __('{0} jobs', [lateN]), __('running or waiting'), lateN ? 'pfb-bad' : ''),
		].join('');

		// employee strip
		const people = d.employees || [];
		this.el.querySelector('.pfb-people').innerHTML = people.length ? people.map(e => `<button class="pfb-person" data-e="${pfb_esc(e.id)}" aria-pressed="${this.f.emp === e.id}">
				<b>${pfb_esc(e.name)}</b><span class="${e.now ? 'pfb-now' : ''}">${e.now ? __('Now: {0}', [pfb_esc(e.now)]) : __('Idle')}</span>
				<span class="pfb-logged">${__('today {0} · week {1}', [pfb_dur(e.today), pfb_dur(e.week)])}</span></button>`).join('')
			: `<span class="mg-hint">${__('No Job Card time logged this week.')}</span>`;

		// columns
		const board = this.el.querySelector('.pfb-board');
		board.style.setProperty('--pfb-n', d.stages.length);
		board.innerHTML = d.stages.map((s, i) => {
			let body = '';
			if (s.type === 'Wash job' || s.type === 'Press job') {
				const js = jobs.filter(j => j.stage === s.key).sort((a, b) => b.age - a.age);
				const r = js.filter(j => j.status === 'run'), w = js.filter(j => j.status === 'wait');
				const done = js.filter(j => j.status === 'done').sort((a, b) => String(b.made || '').localeCompare(String(a.made || '')));
				if (r.length) body += `<div class="pfb-grp">${s.type === 'Wash job' ? __('In wash') : __('In press')} <span>${r.length}</span></div>` + r.map(j => this.job_card(j)).join('');
				if (w.length) body += `<div class="pfb-grp">${__('Waiting to start')} <span>${w.length}</span></div>` + w.map(j => this.job_card(j)).join('');
				if (done.length) body += `<div class="pfb-grp">${__('Finished, last {0} days', [d.late_days])} <span>${done.length}</span></div>` + done.map(j => this.job_card(j)).join('');
			} else {
				body = stock.filter(c => c.stage === s.key).map(c => this.stock_card(c, s)).join('');
			}
			const where = s.warehouses.map(pfb_short_wh).join(', ') + ' · ' + s.groups.join(', ');
			return `<section class="mg-col" style="--mg-stage:${PFB_COLORS[i % PFB_COLORS.length]}" aria-label="${pfb_esc(s.name)}">
				<div class="mg-col-head"><div class="mg-col-title"><span>${pfb_esc(s.name)}</span><span class="mg-col-count">${pfb_qty(stage_total(s), s.unit)}</span></div>
				<div class="mg-col-sub" title="${pfb_esc(s.warehouses.join(', ') + ' · ' + s.groups.join(', '))}">${pfb_esc(where)}</div></div>
				${body || `<div class="mg-col-empty">${filtered ? __('Nothing here for this filter.') : __('Nothing here.')}</div>`}</section>`;
		}).join('');

		const t = new Date(this.loaded_at);
		this.el.querySelector('.pfb-updated').textContent = __('Updated {0}', [t.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })]);
	}

	fill_selects() {
		const d = this.data;
		const bsel = this.el.querySelector('[data-f="batch"]'), esel = this.el.querySelector('[data-f="emp"]');
		const projects = d.projects.slice();
		if (this.f.batch && !projects.some(p => p.name === this.f.batch)) projects.push({ name: this.f.batch, title: this.f.batch });
		bsel.innerHTML = '<option value="">' + __('All batches') + '</option>' + projects.map(p =>
			`<option value="${pfb_esc(p.name)}"${p.name === this.f.batch ? ' selected' : ''}>${pfb_esc(p.title === p.name ? p.name : p.title + ' (' + p.name + ')')}</option>`).join('');
		const emps = (d.employees || []).slice().sort((a, b) => String(a.name).localeCompare(String(b.name)));
		if (this.f.emp && !emps.some(e => e.id === this.f.emp)) emps.push({ id: this.f.emp, name: this.f.emp });
		esel.innerHTML = '<option value="">' + __('All employees') + '</option>' + emps.map(e =>
			`<option value="${pfb_esc(e.id)}"${e.id === this.f.emp ? ' selected' : ''}>${pfb_esc(e.name)}</option>`).join('');
	}

	kpi(label, value, sub, cls) {
		return `<div class="mg-kpi ${cls || ''}"><div class="mg-kpi-label">${label}</div><div class="mg-kpi-value">${value}</div><div class="mg-kpi-sub">${sub || ''}</div></div>`;
	}

	stock_card(c, s) {
		const age = c.since ? c.age + this.drift() : 0, old = age > this.data.age_days * 1440;
		const whs = c.warehouses.map(w => pfb_short_wh(w.warehouse)).join(', ');
		const n = c.strains.length;
		const wash = this.data.stages.find(x => x.type === 'Wash job');
		const planned = c.planned.length
			? `<div class="pfb-meta pfb-plan">${wash && s.key === wash.input
				? __('{0} wash jobs planned', [c.planned.length]) : __('{0} press jobs planned', [c.planned.length])}</div>` : '';
		const badge = c.lab ? `<span class="mg-badge accent">${__('Lab')}</span>` : '';
		return `<article class="mg-card pfb-card${c.project || c.kind === 'tier' ? '' : ' pfb-untagged'}" tabindex="0" role="button" data-s="${pfb_esc(c.id)}" aria-label="${pfb_esc(c.title + ', ' + pfb_qty(c.qty, s.unit))}">
			<div class="pfb-top"><span class="pfb-name">${pfb_esc(c.title)}</span><span class="pfb-badges">${this.notes_badge(c.notes)}${badge}<span class="mg-badge">${n === 1 ? __('1 strain') : __('{0} strains', [n])}</span></span></div>
			<div class="pfb-meta">${c.project ? pfb_esc(c.project) + ' · ' : ''}${pfb_esc(whs)}</div>
			<div class="pfb-row"><span class="pfb-big">${pfb_qty(c.qty, s.unit)}</span>${c.since ? `<span class="pfb-clock ${old ? 'late' : 'wait'}" title="${__('Since {0}', [pfb_when(c.since)])}">${__('here {0}', [pfb_dur(age)])}</span>` : ''}</div>
			${planned}
		</article>`;
	}

	job_card(j) {
		const late = this.is_late(j), age = j.age + this.drift();
		const chip = j.status === 'done' ? `<span class="pfb-clock" title="${__('Manufacture posted')}">${__('done {0}', [pfb_when(j.made)])}</span>`
			: j.status === 'run' ? `<span class="pfb-clock ${late ? 'late' : 'run'}">${__('open {0}', [pfb_dur(age)])}</span>`
				: `<span class="pfb-clock ${late ? 'late' : 'wait'}">${__('waiting {0}', [pfb_dur(age)])}</span>`;
		const worked = this.worked(j);
		const names = j.employees.map(e => this.emp_name[e] || e);
		const now = j.current ? __('Now: {0}', [pfb_esc(j.current)]) : (j.status === 'run' && j.next_op ? __('Next: {0}', [pfb_esc(j.next_op)]) : '');
		return `<article class="mg-card pfb-card pfb-job${late ? ' late' : ''}${j.status === 'done' ? ' pfb-done' : ''}" tabindex="0" role="button" data-j="${pfb_esc(j.work_order)}" aria-label="${pfb_esc(j.strain + ', ' + j.work_order)}">
			<div class="pfb-top"><span class="pfb-name">${pfb_esc(j.strain)}</span><span class="pfb-badges">${this.notes_badge(j.notes)}${chip}</span></div>
			<div class="pfb-meta">${pfb_esc(j.work_order)} · ${pfb_esc(j.project_name || j.project)}</div>
			<div class="pfb-row"><b class="pfb-num">${pfb_qty(j.qty, j.unit)}</b><span class="pfb-num">${j.status !== 'wait' || worked ? __('worked {0}', [pfb_dur(worked)]) : __('not started')}</span></div>
			${now ? `<div class="pfb-row pfb-op"><span>${now}</span></div>` : ''}
			${names.length ? `<div class="pfb-who">${names.map(n => `<span class="pfb-av">${pfb_esc(n)}</span>`).join('')}</div>` : `<div class="pfb-meta">${__('No one assigned')}</div>`}
		</article>`;
	}

	worked(j) {
		const drift = this.drift();
		return j.logs.reduce((a, l) => a + l.mins + (l.running ? drift : 0), 0);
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
		$dw.on('click', '[data-tab]', e => { this.tab = e.currentTarget.dataset.tab; this.render_batch(); });
		$dw.on('click', '[data-act]', e => this.act(e.currentTarget.dataset.act));
		$dw.on('input', '.pfb-note-in', e => { this.note_draft = e.currentTarget.value; });
		$dw.on('keydown', '.pfb-note-in', e => {
			if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); this.add_note(); }
		});
		document.addEventListener('keydown', e => {
			if (e.key === 'Escape' && this.drawer_open() && !(window.cur_dialog && cur_dialog.display)) this.close_drawer();
		});
		frappe.router && frappe.router.on && frappe.router.on('change', () => { if (!this.on_board()) this.close_drawer(); });
	}

	drawer_open() { return this.dw && !this.dw.hidden; }

	open_card(el) {
		this.return_focus = el;
		this.open = el.dataset.j ? { kind: 'job', id: el.dataset.j } : { kind: 'stock', id: el.dataset.s };
		this.tab = 'strains';
		this.note_draft = '';
		this.dw.hidden = false;
		document.body.classList.add('pfb-noscroll');
		requestAnimationFrame(() => this.dw.classList.add('on'));
		this.render_open();
		this.dw.querySelector('.pfb-dx').focus();
	}

	close_drawer() {
		if (!this.drawer_open()) return;
		this.dw.classList.remove('on');
		document.body.classList.remove('pfb-noscroll');
		setTimeout(() => { if (!this.dw.classList.contains('on')) this.dw.hidden = true; }, 220);
		if (this.return_focus && document.body.contains(this.return_focus)) this.return_focus.focus();
	}

	render_open(refresh) {
		const o = this.open, d = this.data;
		if (o.kind === 'job') {
			const j = d.jobs.find(x => x.work_order === o.id);
			if (j) return this.render_job(j);
		} else {
			const c = d.stock.find(x => x.id === o.id);
			if (c) return this.render_stock(c, refresh);
		}
		this.dw.querySelector('.pfb-dbody').innerHTML = '<div class="mg-empty">' + __('This card is no longer on the board.') + '</div>';
	}

	render_job(j) {
		const press = j.kind === 'press', drift = this.drift();
		const age = j.age + (j.status === 'done' ? 0 : drift), worked = this.worked(j), late = this.is_late(j);
		const names = j.employees.map(e => this.emp_name[e] || e);
		this.dw.querySelector('#pfb-d-title').textContent = j.strain + ' · ' + (press ? __('Press') : __('Wash'));
		this.dw.querySelector('.pfb-dsub').innerHTML = [
			pfb_link('Work Order', j.work_order), j.project ? pfb_esc(j.project_name) + ' (' + pfb_link('Project', j.project) + ')' : '',
			'<b>' + (j.status === 'done' ? __('Finished') : j.status === 'run' ? __('In progress') : __('Waiting to start')) + '</b>', pfb_esc(j.production_name),
		].filter(Boolean).join(' · ');

		const clock_sub = j.status === 'done' ? __('from moved to Work In Progress to Manufacture posted')
			: j.status === 'run' ? __('open since moved to Work In Progress')
			: (press && j.hash_ready && j.hash_ready > j.created ? __('waiting since hash ready') : __('waiting since job created'));
		const kpis = [
			this.kpi(press ? __('Hash to press') : __('FF to wash'), pfb_qty(j.qty, j.unit), pfb_esc(j.item_name)),
			this.kpi(__('Time worked'), pfb_dur(worked), __('{0} min in Job Card time logs', [pfb_num(worked, 2)]), 'pfb-key'),
			this.kpi(j.status === 'done' ? __('Was open') : j.status === 'run' ? __('Open') : __('Waiting'), pfb_dur(age), clock_sub + ' · ' + pfb_when(j.clock_from), late ? 'pfb-bad' : ''),
			this.kpi(__('Employees'), pfb_esc(names.join(', ') || '–'), names.length ? '' : __('no one on the Job Card yet')),
		];

		const steps = [[__('Job created'), j.created, true, '']];
		if (press) steps.push([__('Hash ready in Finished Goods'), j.hash_ready, !!j.hash_ready, '']);
		steps.push([__('Material moved to Work In Progress'), j.moved, !!j.moved, '']);
		j.logs.forEach(l => steps.push([
			pfb_esc(l.op || __('Time log')) + ' · ' + pfb_esc(this.emp_name[l.employee] || l.employee || ''), l.start, !l.running,
			l.running ? __('running {0}', [pfb_dur(l.mins + drift)]) : pfb_dur(l.mins),
		]));
		steps.push([press ? __('Manufacture posted, rosin to Finished Goods') : __('Manufacture posted, hash to Finished Goods'), j.made, !!j.made, '']);
		const timeline = `<h4 class="pfb-h">${__('Timeline')}</h4><ul class="pfb-tl">${steps.map(([t, at, done, x]) =>
			`<li class="${done ? 'done' : ''}">${t}<small>${at ? pfb_when(at) : __('pending')}${x ? ' · ' + x : ''}</small></li>`).join('')}</ul>`;

		const rows = j.logs.map(l => `<tr><td>${pfb_esc(this.emp_name[l.employee] || l.employee || '–')}</td><td>${pfb_esc(l.op)}</td>
			<td>${pfb_when(l.start)}</td><td class="num" title="${pfb_num(l.mins, 2)} min">${l.running ? __('running {0}', [pfb_dur(l.mins + drift)]) : pfb_dur(l.mins)}</td><td>${pfb_link('Job Card', l.job_card)}</td></tr>`).join('');
		const table = j.logs.length
			? `<h4 class="pfb-h">${__('Time by employee')}</h4><div class="mg-table-wrap pfb-twrap"><table class="mg-table"><thead><tr><th>${__('Employee')}</th><th>${__('Sub-operation')}</th><th>${__('Started')}</th><th class="num">${__('Time')}</th><th>${__('Job Card')}</th></tr></thead>
				<tbody>${rows}<tr class="mg-total"><td colspan="3">${__('Total')}</td><td class="num">${pfb_dur(worked)} <span class="pfb-n">(${pfb_num(worked, 2)} min)</span></td><td></td></tr></tbody></table></div>`
			: `<div class="pfb-note">${__('No time logged on the Job Card yet. Washers and pressers press Start and Complete on the Job Card when each sub-operation really starts and ends.')}</div>`;

		const jc = j.job_cards[0];
		this.dw.querySelector('.pfb-dbody').innerHTML = `<div class="mg-kpis pfb-dk">${kpis.join('')}</div>${timeline}${table}
			<div class="pfb-acts">${jc ? `<button class="mg-btn primary" data-act="jc">${__('Open Job Card')}</button>` : ''}
			<button class="mg-btn${jc ? '' : ' primary'}" data-act="wo">${__('Open Work Order')}</button></div>${this.notes_box()}`;
		this.load_notes(['Work Order', j.work_order]);
	}

	render_stock(c, refresh) {
		const d = this.data, s = d.stages.find(x => x.key === c.stage), drift = this.drift();
		const age = c.since ? c.age + drift : 0;
		this.dw.querySelector('#pfb-d-title').textContent = c.title + ' · ' + s.name;
		this.dw.querySelector('.pfb-dsub').innerHTML = [
			c.project ? pfb_link('Project', c.project) : '', pfb_esc(c.warehouses.map(w => w.warehouse).join(', ')),
			c.since ? __('since {0}', [pfb_when(c.since)]) : '', c.lab ? __('Lab batch') : '',
		].filter(Boolean).join(' · ');
		const kpis = [
			this.kpi(__('In this stage'), pfb_qty(c.qty, s.unit), pfb_esc(c.warehouses.map(w => pfb_short_wh(w.warehouse) + (c.warehouses.length > 1 ? ' ' + pfb_qty(w.qty, s.unit) : '')).join(', ')), 'pfb-key'),
			this.kpi(__('Strains'), String(c.strains.length), ''),
			this.kpi(__('Sitting here'), c.since ? pfb_dur(age) : '–', c.since ? __('red after {0} days', [d.age_days]) : '', age > d.age_days * 1440 ? 'pfb-bad' : ''),
		];
		if (c.planned.length) kpis.push(this.kpi(__('Jobs planned'), String(c.planned.length), __('Work Orders not started')));
		const strains = `<h4 class="pfb-h">${__('By strain')}</h4><div class="mg-table-wrap pfb-twrap"><table class="mg-table"><thead><tr><th>${__('Strain')}</th><th>${__('Item')}</th><th class="num">${s.unit}</th></tr></thead><tbody>`
			+ c.strains.map(x => `<tr><td title="${pfb_esc(x.item_name)}">${pfb_esc(x.strain)}</td><td>${pfb_link('Item', x.item_code)}</td><td class="num">${pfb_qn(x.qty, s.unit)}</td></tr>`).join('')
			+ `<tr class="mg-total"><td colspan="2">${__('Total')}</td><td class="num">${pfb_qn(c.qty, s.unit)}</td></tr></tbody></table></div>`;
		const planned = c.planned.length ? `<div class="pfb-note">${__('Planned')}: ${c.planned.map(w => pfb_link('Work Order', w)).join(', ')}</div>` : '';
		const untagged = !c.project && c.kind === 'batch'
			? `<div class="pfb-note">${__('Stock in this stage that carries no batch (project) tag, for example Fresh Frozen re-graded by a Conversion Entry. It keeps the column total equal to Stock Balance.')}</div>` : '';
		const acts = `<div class="pfb-acts"><button class="mg-btn primary" data-act="sb">${__('Open Stock Balance')}</button>
			${c.project ? `<button class="mg-btn" data-act="project">${__('Open Project')}</button><button class="mg-btn" data-act="export">${__('Export batch')}</button>` : ''}</div>`;
		const batch = c.project ? `<h4 class="pfb-h">${__('Whole batch')}</h4><div class="pfb-batch"><div class="mg-loading">${__('Loading…')}</div></div>` : '';
		const ref = this.note_ref(c);
		this.dw.querySelector('.pfb-dbody').innerHTML = `<div class="mg-kpis pfb-dk">${kpis.join('')}</div>${untagged}${strains}${planned}${acts}${ref ? this.notes_box() : ''}${batch}`;
		if (ref) this.load_notes(ref);
		if (c.project) {
			if (this.detail && this.detail.card.project === c.project && !refresh) this.render_batch();
			else this.load_batch(c.project);
		}
	}

	async load_batch(project) {
		const seq = (this._dseq = (this._dseq || 0) + 1);
		try {
			const r = await frappe.call({ method: PFB_M + 'get_batch_detail', args: { project } });
			if (seq !== this._dseq || !this.drawer_open()) return;
			this.detail = r.message;
			this.render_batch();
		} catch (e) {
			const box = this.dw.querySelector('.pfb-batch');
			if (box) box.innerHTML = '<div class="mg-empty">' + __('This batch could not be loaded.') + '</div>';
		}
	}

	// the batch totals of the spec: FF received, sent to wash / lab, hash and rosin back
	render_batch() {
		const box = this.dw.querySelector('.pfb-batch');
		if (!box || !this.detail) return;
		const d = this.detail, c = d.card, lab = c.type === 'Lab';
		const k = [
			this.kpi(__('FF received'), pfb_lbs(c.ff_received) + ' lbs', __('receipts, returns netted')),
			this.kpi(__('Sent to wash'), pfb_lbs(c.ff_wash) + ' lbs', __('Manufacture entries')),
			this.kpi(__('Sent to lab'), pfb_lbs(c.ff_lab) + ' lbs', lab ? c.at_lab.map(w => pfb_esc(pfb_short_wh(w.warehouse)) + ' ' + pfb_lbs(w.lbs) + ' lbs').join(', ') : ''),
			this.kpi(__('FF balance'), pfb_lbs(c.ff_balance) + ' lbs', __('outside labs, as Stock Balance')),
		];
		if (lab) {
			k.push(this.kpi(__('Lab return'), pfb_g(c.lab_return) + ' g', c.lab_yield ? __('{0} of FF sent', [pfb_pct(c.lab_yield)]) : __('no output posted yet')));
		} else {
			k.push(this.kpi(__('Hash received'), pfb_g(c.hash_received) + ' g', __('hash yield {0}', [pfb_pct(c.hash_yield)])));
			k.push(this.kpi(__('Hash sent to press'), pfb_g(c.hash_pressed) + ' g', ''));
			k.push(this.kpi(__('Rosin received'), pfb_g(c.rosin_received) + ' g', c.hash_pressed > 0 ? __('rosin yield {0}', [pfb_pct(c.rosin_yield)]) : __('pressing not started')));
		}
		const notes = [];
		if (c.ff_other_out > 0) notes.push(__('{0} lbs of this batch were neither washed, sent to the lab nor are still held under it: re-graded or moved without the batch tag, sold, or used under another batch.', [pfb_lbs(c.ff_other_out)]));
		if (c.ff_other_out < 0) notes.push(__('Washed {0} lbs more than this batch still held: another batch\'s stock was used under this batch tag.', [pfb_lbs(-c.ff_other_out)]));
		const tabs = [['strains', __('Strains'), d.strains.length], ['received', __('Received'), d.received.length], ['sent', __('Sent'), d.sent.length], ['output', __('Output'), d.output.length]];
		const seg = '<div class="mg-seg pfb-tabs" role="tablist">' + tabs.map(([key, l, n]) =>
			`<button role="tab" data-tab="${key}" aria-selected="${this.tab === key}" class="${this.tab === key ? 'on' : ''}">${l} <span class="pfb-n">${n}</span></button>`).join('') + '</div>';
		box.innerHTML = `<div class="mg-kpis pfb-dk">${k.join('')}</div>${notes.map(n => `<div class="pfb-note">${n}</div>`).join('')}
			${seg}<div class="mg-table-wrap pfb-twrap">${this.table(this.tab, d, lab)}</div>`;
	}

	act(a) {
		const o = this.open, d = this.data;
		if (!o) return;
		if (a === 'add_note') return this.add_note();
		if (o.kind === 'job') {
			const j = d.jobs.find(x => x.work_order === o.id);
			if (!j) return;
			if (a === 'jc' && j.job_cards[0]) window.open('/app/job-card/' + encodeURIComponent(j.job_cards[0]), '_blank');
			if (a === 'wo') window.open('/app/work-order/' + encodeURIComponent(j.work_order), '_blank');
			return;
		}
		const c = d.stock.find(x => x.id === o.id);
		if (!c) return;
		if (a === 'project') window.open('/app/project/' + encodeURIComponent(c.project), '_blank');
		if (a === 'export') window.open('/api/method/' + PFB_M + 'export_batch?project=' + encodeURIComponent(c.project));
		if (a === 'sb') {
			const opts = { company: d.company, warehouse: c.warehouses.map(w => w.warehouse), item_code: c.strains.map(x => x.item_code) };
			if (c.project) opts.project = [c.project];
			this.close_drawer();
			frappe.route_options = opts;
			frappe.set_route('query-report', 'Stock Balance');
		}
	}

	// ---------- notes: Comments on the Work Order (job), Project (batch) or Item Group (tier) behind the card ----------
	note_ref(c) {
		if (c.kind === 'tier') return ['Item Group', c.title];
		return c.project ? ['Project', c.project] : null;
	}

	open_note_ref() {
		const o = this.open;
		if (!o || !this.data) return null;
		if (o.kind === 'job') return ['Work Order', o.id];
		const c = this.data.stock.find(x => x.id === o.id);
		return c ? this.note_ref(c) : null;
	}

	notes_badge(n) {
		return n ? `<span class="mg-badge pfb-nb" title="${pfb_esc(n === 1 ? __('1 note') : __('{0} notes', [n]))}">✎ ${n}</span>` : '';
	}

	notes_box() {
		return `<h4 class="pfb-h">${__('Notes')}</h4><div class="pfb-notes-add">
			<textarea class="mg-in pfb-note-in" rows="2" maxlength="1000" placeholder="${__('Add a note for this card')}" aria-label="${__('Note')}">${pfb_esc(this.note_draft || '')}</textarea>
			<button class="mg-btn primary" data-act="add_note">${__('Add Note')}</button></div>
			<div class="pfb-notes"><div class="mg-loading">${__('Loading…')}</div></div>`;
	}

	async load_notes(ref) {
		const key = ref.join('|');
		this._notes_key = key;
		try {
			const r = await frappe.call({ method: PFB_M + 'get_notes', args: { doctype: ref[0], name: ref[1] } });
			if (this._notes_key === key) this.render_notes(r.message || []);
		} catch (e) {
			const box = this.dw.querySelector('.pfb-notes');
			if (box) box.innerHTML = '<div class="mg-empty">' + __('Notes could not be loaded.') + '</div>';
		}
	}

	render_notes(notes) {
		const box = this.dw.querySelector('.pfb-notes');
		if (!box) return;
		// content is HTML (add_note or the form's comment box); DOMParser reads it as text without running it
		box.innerHTML = notes.length ? notes.map(n => `<div class="pfb-note pfb-note-item">
				<div>${pfb_esc(new DOMParser().parseFromString(String(n.content || '').replace(/<br\s*\/?>/gi, '\n'), 'text/html').body.textContent)}</div>
				<small>${pfb_esc(n.comment_by || n.comment_email || '')} · ${pfb_when(n.creation)}</small></div>`).join('')
			: `<div class="pfb-n">${__('No notes yet.')}</div>`;
	}

	async add_note() {
		const ref = this.open_note_ref(), input = this.dw.querySelector('.pfb-note-in');
		const note = (input && input.value || '').trim();
		if (!ref || !note) return;
		const btn = this.dw.querySelector('[data-act="add_note"]');
		if (btn) btn.disabled = true;
		try {
			const r = await frappe.call({ method: PFB_M + 'add_note', args: { doctype: ref[0], name: ref[1], note } });
			this.note_draft = '';
			if (input) input.value = '';
			this.render_notes(r.message || []);
			// keep the card badge in step without reloading the board
			const n = (r.message || []).length;
			if (ref[0] === 'Work Order') (this.data.jobs.find(j => j.work_order === ref[1]) || {}).notes = n;
			else this.data.stock.forEach(c => { const cr = this.note_ref(c); if (cr && cr[0] === ref[0] && cr[1] === ref[1]) c.notes = n; });
			this.render();
		} finally {
			if (btn) btn.disabled = false;
		}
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
}
