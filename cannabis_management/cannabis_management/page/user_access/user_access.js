// Copyright (c) 2026, alltechvirtual.com and contributors
// User Access Monitor (route user-access): read-only view of who can open what, and through which role.
(function () {
const METHOD = 'cannabis_management.cannabis_management.page.user_access.user_access.get_access';
// Same bit order as RIGHTS in user_access.py
const READ = 1, WRITE = 2, CREATE = 4, DELETE = 8, SUBMIT = 16, CANCEL = 32, EXPORT = 128, REPORT = 512, EVERY = 1023;
const COLS = [['View', READ], ['Create', CREATE], ['Edit', WRITE], ['Delete', DELETE], ['Submit', SUBMIT], ['Cancel', CANCEL], ['Export', EXPORT]];
const LEVEL = { full: 'Full access', edit: 'Can edit', view: 'View only' };
// Framework modules, hidden until asked for
const SYSTEM = new Set(['Core', 'Desk', 'Custom', 'Email', 'Website', 'Integrations', 'Automation', 'Printing', 'Geo', 'Workflow', 'Contacts', 'Social', 'Infix Theme', 'Assistant Core', 'Telemetry', 'Portal', 'ERPNext Integrations', 'Bulk Transaction']);
const FINANCE = ['Payment Entry', 'Journal Entry', 'Sales Invoice', 'Purchase Invoice'];
const IDLE_DAYS = 60;

const esc = v => frappe.utils.escape_html(v == null ? '' : String(v));
const by = k => (a, b) => String(a[k]).localeCompare(String(b[k]));
const has = (text, q) => !q || text.toLowerCase().includes(q.toLowerCase());
const base = () => window.UAM_BASE || '';
const chip = l => `<span class="chip ${l}">${__(LEVEL[l])}</span>`;

frappe.pages['user-access'].on_page_load = function (wrapper) {
	frappe.ui.make_app_page({ parent: wrapper, title: __('User Access Monitor'), single_column: true });
	new UserAccess(wrapper.querySelector('.layout-main-section'));
};

class UserAccess {
	constructor(el) {
		this.s = { tab: 'user', user: '', show: 'active', uq: '', sub: 'doctypes', q: '', level: '', system: false, open: {}, via: {},
			kind: 'pages', item: '', iq: '' };
		el.innerHTML = `<div class="uam" data-mg-native><div class="in"><p>${__('Loading…')}</p></div></div>`;
		this.r = el.querySelector('.in');
		this.r.addEventListener('click', e => this.click(e));
		this.r.addEventListener('input', e => this.input(e));
		this.load();
	}

	load() {
		return frappe.call(METHOD).then(r => {
			this.d = r.message;
			this.prepare();
			this.shell();
			this.render();
		}, () => { this.r.innerHTML = `<p>${__('Access data could not be loaded. Reload the page and try again.')}</p>`; });
	}

	prepare() {
		const d = this.d;
		d.users.sort(by('name')); d.doctypes.sort(by('id')); d.pages.sort(by('title')); d.reports.sort(by('id'));
		this.dt = Object.fromEntries(d.doctypes.map(x => [x.id, x]));
		const sm = d.roles.indexOf('System Manager');
		for (const u of d.users) {
			u.set = new Set([...u.roles, ...u.auto]);
			u.admin = !!u.all || u.roles.includes(sm);
			u.pages = d.pages.map(p => this.open_access(u, p)).filter(Boolean);
			u.doctypes = d.doctypes.map(t => this.doc_access(u, t)).filter(Boolean);
			u.reports = d.reports.map(p => {
				const a = this.open_access(u, p), t = this.dt[p.ref];
				// a report also needs the Report right on its doctype
				return a && (!t || (this.doc_access(u, t, true) & REPORT)) ? a : null;
			}).filter(Boolean);
		}
		if (!d.users.some(u => u.id === this.s.user)) this.s.user = (d.users.find(u => u.on && !u.admin && u.type === 'System User') || d.users[0]).id;
	}

	open_access(u, x) {
		if (u.all) return { x, via: [], why: __('Administrator') };
		if (!x.roles.length) return { x, via: [], why: __('Open to everyone') };
		const via = x.roles.filter(r => u.set.has(r));
		return via.length ? { x, via } : null;
	}

	doc_access(u, t, mask_only) {
		let mask = u.all ? EVERY : 0, own = 0;
		const via = new Set();
		if (!u.all) for (const [role, m, owner] of t.perms) if (u.set.has(role) && m) {
			if (owner) own |= m; else mask |= m;
			via.add(role);
		}
		const sum = mask | own;
		if (mask_only) return mask; // rights limited to own records do not open a report
		if (!(sum & (READ | WRITE | CREATE))) return null;
		const need = WRITE | CREATE | DELETE | (t.sub ? SUBMIT | CANCEL : 0);
		const level = (mask & need) === need ? 'full' : sum & (WRITE | CREATE | DELETE | SUBMIT | CANCEL) ? 'edit' : 'view';
		return { x: t, mask: sum, own: own & ~mask, level, via: [...via], why: u.all ? __('Administrator') : '' };
	}

	// ---------- drawing ----------
	shell() {
		const tab = (k, l) => `<button class="tab" data-a="tab" data-v="${k}">${l}</button>`;
		this.r.innerHTML = `<div class="row sp"><div><h1>${__('User Access Monitor')}</h1>
			<p class="mut">${__('Read only. Updated {0}', [esc(this.d.at)])}</p></div>
			<div class="row">${window.UAM_BASE ? '' : `<button class="btn" data-a="csv">${__('Export CSV')}</button><button class="btn" data-a="refresh">${__('Refresh')}</button>`}</div></div>
			<div class="tabs" data-p="tabs">${tab('user', __('By user'))}${tab('item', __('By page or doctype'))}${tab('review', __('Needs review'))}</div>
			<div data-p="body"></div>`;
	}
	part(k) { return this.r.querySelector(`[data-p="${k}"]`); }
	press(k, v) { this.part(k).querySelectorAll('[data-v]').forEach(b => b.setAttribute('aria-pressed', b.dataset.v === v)); }

	render() {
		const s = this.s;
		this.press('tabs', s.tab);
		if (s.tab === 'review') { this.part('body').innerHTML = this.review(); return; }
		const user = s.tab === 'user';
		this.part('body').innerHTML = `<div class="split"><div class="panel side">
			${user ? `<input type="search" data-k="uq" aria-label="${__('Search user')}" placeholder="${__('Search user')}" value="${esc(s.uq)}">
				<select data-k="show" aria-label="${__('Show users')}">${[['active', __('Active users')], ['admin', __('System Managers')], ['off', __('Disabled users')], ['', __('All users')]]
					.map(o => `<option value="${o[0]}"${o[0] === s.show ? ' selected' : ''}>${o[1]}</option>`).join('')}</select>`
			: `<select data-k="kind" aria-label="${__('Type')}">${[['pages', __('Pages')], ['doctypes', __('DocTypes')], ['reports', __('Reports')]]
					.map(o => `<option value="${o[0]}"${o[0] === s.kind ? ' selected' : ''}>${o[1]}</option>`).join('')}</select>
				<input type="search" data-k="iq" aria-label="${__('Search name')}" placeholder="${__('Search name')}" value="${esc(s.iq)}">`}
			<div class="list" data-p="list"></div></div><div class="panel main" data-p="main"></div></div>`;
		this.list(); this.main();
	}

	list() {
		const s = this.s, pick = (a, v, on, t, sub, c = '') => `<button class="pick" data-a="${a}" data-v="${esc(v)}" aria-pressed="${on}"><span><span class="t">${esc(t)}</span><span class="s">${esc(sub)}</span></span>${c}</button>`;
		let h;
		if (s.tab === 'user') {
			h = this.d.users.filter(u => has(u.name + ' ' + u.id, s.uq) && (!s.show || (s.show === 'off' ? !u.on : s.show === 'admin' ? u.admin : u.on)))
				.map(u => pick('user', u.id, u.id === s.user, u.name, u.id, !u.on ? `<span class="chip">${__('Disabled')}</span>` : u.admin ? `<span class="chip full">${__('Admin')}</span>` : ''));
		} else {
			const items = this.d[s.kind];
			if (!items.some(i => i.id === s.item)) s.item = items[0] ? items[0].id : '';
			h = items.filter(i => has((i.title || '') + ' ' + i.id, s.iq)).map(i => pick('item', i.id, i.id === s.item, i.title || i.id, i.module || ''));
		}
		this.part('list').innerHTML = h.join('') || `<p class="mut">${__('Nothing matches.')}</p>`;
	}

	main() {
		if (this.s.tab === 'item') { this.part('main').innerHTML = this.item(); return; }
		const s = this.s, u = this.d.users.find(x => x.id === s.user);
		const del = u.doctypes.filter(a => a.mask & DELETE).length;
		const tab = (k, l, n) => `<button class="tab" data-a="sub" data-v="${k}">${l}<b>${n}</b></button>`;
		this.part('main').innerHTML = `<div class="row sp"><div><h2>${esc(u.name)}</h2><p class="mut">${esc(u.id)} · ${u.seen ? __('Last active {0}', [esc(frappe.datetime.str_to_user(u.seen))]) : __('No activity recorded')}</p></div>
			<a class="btn" href="${base()}/app/user/${encodeURIComponent(u.id)}">${__('Open user')}</a></div>
			${u.on ? '' : `<p class="note">${__('This user is disabled and cannot log in. The access below applies if the user is enabled again.')}</p>`}
			${u.on && u.admin ? `<p class="note">${u.all ? __('Administrator can open and change everything.') : __('System Manager: can also give roles to any user, including this one.')}</p>` : ''}
			<div class="stats"><div><b>${u.pages.length}</b>${__('Pages')}</div><div><b>${u.doctypes.length}</b>${__('DocTypes')}</div><div><b>${u.reports.length}</b>${__('Reports')}</div><div><b>${del}</b>${__('DocTypes with delete')}</div></div>
			<div class="tabs" data-p="subs">${tab('doctypes', __('DocTypes'), u.doctypes.length)}${tab('pages', __('Pages'), u.pages.length)}${tab('reports', __('Reports'), u.reports.length)}${tab('roles', __('Roles'), u.roles.length)}${tab('limits', __('Data limits'), u.limits.length)}</div>
			<div class="row" data-p="tools"></div><div data-p="rows"></div>`;
		this.press('subs', s.sub);
		if (['doctypes', 'pages', 'reports'].includes(s.sub)) this.part('tools').innerHTML =
			`<input type="search" data-k="q" aria-label="${__('Search name')}" placeholder="${__('Search name')}" value="${esc(s.q)}">
			${s.sub === 'doctypes' ? `<select data-k="level" aria-label="${__('Access level')}"><option value="">${__('All access levels')}</option>${Object.keys(LEVEL).map(l => `<option value="${l}"${l === s.level ? ' selected' : ''}>${__(LEVEL[l])}</option>`).join('')}</select>` : ''}
			<label class="chk"><input type="checkbox" data-k="system"${s.system ? ' checked' : ''}>${__('Show system modules')}</label>`;
		else this.part('tools').remove();
		this.rows();
	}

	via(a, key) {
		if (a.why) return a.why;
		const n = a.via.map(r => esc(this.d.roles[r])), all = this.s.via[key];
		return n.length < 3 || all ? n.join(', ') : `${n.slice(0, 2).join(', ')} <button class="more" data-a="via" data-v="${esc(key)}">${__('+{0} more', [n.length - 2])}</button>`;
	}
	marks(a, t) {
		return COLS.map(([l, b]) => (b === SUBMIT || b === CANCEL) && !t.sub ? `<td class="c x" title="${__('Not applicable')}"></td>`
			: a.mask & b ? `<td class="c y">${a.own & b ? __('Own') : '✓'}</td>` : '<td class="c x">–</td>').join('');
	}
	head(first) { return `<tr><th scope="col">${first}</th><th scope="col">${__('Access')}</th>${COLS.map(c => `<th scope="col" class="c">${__(c[0])}</th>`).join('')}<th scope="col">${__('Through role')}</th></tr>`; }

	rows() {
		const s = this.s, u = this.d.users.find(x => x.id === s.user), box = this.part('rows');
		if (s.sub === 'roles') {
			const tags = l => `<div class="tags">${l.map(r => `<span class="chip">${esc(this.d.roles[r])}</span>`).join('')}</div>`;
			box.innerHTML = (u.roles.length ? tags(u.roles) : `<p class="mut">${__('No roles assigned.')}</p>`) + (u.auto.length ? `<h3 style="margin:18px 0 8px">${__('Given automatically')}</h3>${tags(u.auto)}` : '');
			return;
		}
		if (s.sub === 'limits') {
			box.innerHTML = u.limits.length ? `<p class="mut" style="margin-bottom:10px">${__('The user sees only records linked to these values.')}</p><div class="scroll"><table><tr><th>${__('Field')}</th><th>${__('Allowed value')}</th><th>${__('Applies to')}</th></tr>
				${u.limits.map(l => `<tr><td>${esc(l[0])}</td><td>${esc(l[1])}</td><td>${esc(l[2]) || __('All doctypes')}</td></tr>`).join('')}</table></div>`
				: `<p class="mut">${__('No data limits. The user sees all records in the doctypes they can open.')}</p>`;
			return;
		}
		const doc = s.sub === 'doctypes';
		const hit = u[s.sub].filter(a => (s.q || s.system || !SYSTEM.has(a.x.module)) && has((a.x.title || '') + ' ' + a.x.id, s.q) && (!doc || !s.level || a.level === s.level));
		const mods = {};
		hit.forEach(a => (mods[a.x.module || __('Other')] = mods[a.x.module || __('Other')] || []).push(a));
		const names = Object.keys(mods).sort((a, b) => mods[b].length - mods[a].length || a.localeCompare(b));
		box.innerHTML = names.map((m, i) => {
			const l = mods[m], key = s.sub + ':' + m, open = s.q ? s.open[key] !== false : key in s.open ? s.open[key] : i === 0;
			const mix = doc ? Object.keys(LEVEL).map(k => [k, l.filter(a => a.level === k).length]).filter(x => x[1]).map(x => `<span class="chip ${x[0]}">${x[1]} ${__(LEVEL[x[0]])}</span>`).join('') : `<span class="chip">${l.length}</span>`;
			const slug = t => t.toLowerCase().replace(/ /g, '-');
			return `<div class="mod"><button class="modh" data-a="mod" data-v="${esc(key)}" aria-expanded="${open}"><span><span class="ar">${open ? '▾' : '▸'}</span>${esc(m)}</span><span class="mix">${mix}</span></button>
				${!open ? '' : `<div class="scroll"><table>${doc ? this.head(__('DocType')) : `<tr><th scope="col">${s.sub === 'pages' ? __('Page') : __('Report')}</th><th scope="col">${s.sub === 'pages' ? __('Link') : __('Based on')}</th><th scope="col">${__('Through role')}</th></tr>`}
				${l.map(a => doc ? `<tr><td>${esc(a.x.id)}</td><td>${chip(a.level)}</td>${this.marks(a, a.x)}<td class="via">${this.via(a, 'd:' + a.x.id)}</td></tr>`
					: `<tr><td>${esc(a.x.title || a.x.id)}</td><td>${s.sub === 'pages' ? `<a href="${base()}/app/${encodeURIComponent(a.x.id)}">/app/${esc(a.x.id)}</a>` : esc(a.x.ref)}</td><td class="via">${this.via(a, s.sub + a.x.id)}</td></tr>`).join('')}</table></div>`}</div>`;
		}).join('') || `<p class="mut">${__('Nothing matches.')}</p>`;
	}

	item() {
		const s = this.s, x = this.d[s.kind].find(i => i.id === s.item);
		if (!x) return `<p class="mut">${__('Nothing to show.')}</p>`;
		const doc = s.kind === 'doctypes', order = { full: 0, edit: 1, view: 2 };
		const l = this.d.users.filter(u => u.on).map(u => ({ u, a: u[s.kind].find(a => a.x === x) })).filter(r => r.a);
		if (doc) l.sort((a, b) => order[a.a.level] - order[b.a.level]);
		const everyone = !doc && !x.roles.length;
		return `<div class="row sp"><div><h2>${esc(x.title || x.id)}</h2><p class="mut">${esc(x.module || '')}${x.ref ? ' · ' + esc(x.ref) : ''}</p></div>
			${doc ? `<a class="btn" href="${base()}/app/permission-manager/${encodeURIComponent(x.id)}">${__('Role permissions')}</a>` : ''}</div>
			<p><b>${__('{0} active users have access', [l.length])}</b>${doc ? ' · ' + Object.keys(LEVEL).map(k => `${l.filter(r => r.a.level === k).length} ${__(LEVEL[k]).toLowerCase()}`).join(', ') : ''}</p>
			${everyone ? `<p class="note">${__('No role is set here, so it is not restricted by role.')}</p>` : ''}
			<div class="scroll"><table>${doc ? this.head(__('User')) : `<tr><th scope="col">${__('User')}</th><th scope="col">${__('Email')}</th><th scope="col">${__('Through role')}</th></tr>`}
			${l.map(({ u, a }) => `<tr><td><button class="more" data-a="goto" data-v="${esc(u.id)}" style="font-size:14px;text-align:left;padding:0">${esc(u.name)}</button>${doc ? `<div class="mail" title="${esc(u.id)}">${esc(u.id)}</div>` : ''}</td>
				${doc ? `<td>${chip(a.level)}</td>${this.marks(a, x)}` : `<td>${esc(u.id)}</td>`}<td class="via">${this.via(a, 'u:' + u.id + x.id)}</td></tr>`).join('')}</table></div>`;
	}

	review() {
		const U = this.d.users, idle = u => !u.seen || (new Date(this.d.at.slice(0, 10)) - new Date(u.seen)) / 864e5 > IDLE_DAYS;
		const fin = u => FINANCE.filter(f => { const a = u.doctypes.find(x => x.x.id === f); return a && a.mask & (CANCEL | DELETE); });
		const seen = u => u.seen ? __('Last active {0}', [frappe.datetime.str_to_user(u.seen)]) : __('No activity recorded');
		const sets = [
			[__('System Managers'), __('They can change any setting and give any role.'), U.filter(u => u.on && u.admin && !u.all), seen],
			[__('Can cancel or delete finance records'), __('Users who are not System Managers.'), U.filter(u => u.on && !u.admin && fin(u).length), u => fin(u).join(', ')],
			[__('Enabled but not active for {0} days', [IDLE_DAYS]), __('Disable the login if it is no longer needed.'), U.filter(u => u.on && !u.all && u.type === 'System User' && idle(u)), seen],
			[__('Disabled users that still hold roles'), __('The access returns if the user is enabled again.'), U.filter(u => !u.on && u.roles.length), u => __('{0} roles', [u.roles.length])],
		];
		const free = this.d.pages.filter(p => !p.roles.length);
		const box = (t, sub, n, h) => `<section class="panel rev"><div><h3><span class="n">${n}</span>${t}</h3><p class="mut">${sub}</p></div><div class="who">${h}</div></section>`;
		return `<div class="in">${sets.map(([t, sub, l, f]) => box(t, sub, l.length, l.map(u => `<button class="pick" data-a="goto" data-v="${esc(u.id)}"><span><span class="t">${esc(u.name)}</span><span class="s">${esc(u.id)}</span><span class="s">${esc(f(u))}</span></span></button>`).join(''))).join('')}
			${box(__('Pages with no role set'), __('These pages are not restricted by role.'), free.length, free.map(p => `<button class="pick" data-a="gopage" data-v="${esc(p.id)}"><span><span class="t">${esc(p.title)}</span><span class="s">${esc(p.module || '')}</span></span></button>`).join(''))}</div>`;
	}

	// ---------- events ----------
	click(e) {
		const b = e.target.closest('[data-a]');
		if (!b) return;
		const s = this.s, v = b.dataset.v, a = b.dataset.a;
		if (a === 'tab') { s.tab = v; this.render(); }
		else if (a === 'user') { s.user = v; s.open = {}; s.via = {}; this.mark(b); this.main(); }
		else if (a === 'item') { s.item = v; s.via = {}; this.mark(b); this.main(); }
		else if (a === 'sub') { s.sub = v; s.q = ''; s.level = ''; this.main(); }
		else if (a === 'mod') { s.open[v] = b.getAttribute('aria-expanded') !== 'true'; this.rows(); this.focus('mod', v); }
		else if (a === 'via') { s.via[v] = true; if (s.tab === 'item') this.main(); else this.rows(); }
		else if (a === 'goto') { Object.assign(s, { tab: 'user', user: v, show: '', uq: '', open: {}, via: {} }); this.render(); this.reveal(); }
		else if (a === 'gopage') { Object.assign(s, { tab: 'item', kind: 'pages', item: v, iq: '' }); this.render(); this.reveal(); }
		else if (a === 'refresh') this.load();
		else if (a === 'csv') this.csv();
	}
	mark(b) {
		this.part('list').querySelectorAll('.pick').forEach(x => x.setAttribute('aria-pressed', x === b));
		if (window.innerWidth <= 860) this.part('main').scrollIntoView({ block: 'start' });
	}
	focus(a, v) { [...this.r.querySelectorAll(`[data-a="${a}"]`)].filter(x => x.dataset.v === v).forEach(x => x.focus()); }
	reveal() {
		const p = this.part('list').querySelector('[aria-pressed="true"]');
		if (p) this.part('list').scrollTop = p.offsetTop - this.part('list').offsetTop - 60;
		this.r.scrollIntoView({ block: 'start' });
	}
	input(e) {
		const k = e.target.dataset.k, s = this.s;
		if (!k) return;
		s[k] = e.target.type === 'checkbox' ? e.target.checked : e.target.value;
		if (k === 'uq' || k === 'show' || k === 'iq') this.list();
		else if (k === 'kind') { s.item = ''; s.iq = ''; this.render(); }
		else { if (k === 'q') s.open = {}; this.rows(); }
	}
	csv() {
		// one line per user and item, for every enabled user
		const out = [['User', 'Email', 'Type', 'Name', 'Module', 'Access', ...COLS.map(c => c[0]), 'Through role']];
		const via = a => a.why || a.via.map(r => this.d.roles[r]).join(', ');
		for (const u of this.d.users.filter(x => x.on)) {
			u.pages.forEach(a => out.push([u.name, u.id, 'Page', a.x.title, a.x.module, 'Open', ...COLS.map(() => ''), via(a)]));
			u.doctypes.forEach(a => out.push([u.name, u.id, 'DocType', a.x.id, a.x.module, LEVEL[a.level], ...COLS.map(c => !(a.mask & c[1]) || ((c[1] === SUBMIT || c[1] === CANCEL) && !a.x.sub) ? 'No' : a.own & c[1] ? 'Own' : 'Yes'), via(a)]));
			u.reports.forEach(a => out.push([u.name, u.id, 'Report', a.x.id, a.x.module, 'Open', ...COLS.map(() => ''), via(a)]));
		}
		const cell = v => `"${String(v == null ? '' : v).replace(/^([=+\-@])/, "'$1").replace(/"/g, '""')}"`;
		const url = URL.createObjectURL(new Blob(['\ufeff' + out.map(r => r.map(cell).join(',')).join('\r\n')], { type: 'text/csv;charset=utf-8' }));
		const l = Object.assign(document.createElement('a'), { href: url, download: 'user-access.csv' });
		document.body.appendChild(l); l.click(); l.remove();
		setTimeout(() => URL.revokeObjectURL(url), 1000);
	}
}
})();
