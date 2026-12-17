// Work Hub — shared helpers and the task drawer.
//
// Loaded on demand with frappe.require() by the Work Hub page and by My
// Dashboard, so it costs nothing on other desk pages. The drawer opens over
// whatever is on screen and talks only to
// cannabis_management.work_management.api, which checks every permission.

(function () {
	frappe.provide("cannabis_management.work_hub");
	const wh = cannabis_management.work_hub;
	if (wh.__drawer_loaded) return;
	wh.__drawer_loaded = true;

	const API = "cannabis_management.work_management.api.";
	wh.call = (method, args) => frappe.xcall(API + method, args || {});

	// ── small helpers ────────────────────────────────────────────────────

	const esc = (wh.esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v)));

	wh.users = wh.users || {};
	wh.set_users = function (list) {
		(list || []).forEach((u) => (wh.users[u.name] = u));
	};
	wh.user_name = function (user) {
		const u = wh.users[user];
		if (u && u.full_name) return u.full_name;
		const info = frappe.boot.user_info && frappe.boot.user_info[user];
		return (info && info.fullname) || user || "";
	};
	const PALETTE = ["#166534", "#1d4ed8", "#9a3412", "#6d28d9", "#0f766e", "#b45309", "#be123c", "#334155"];
	function hash(text) {
		let h = 0;
		for (let i = 0; i < text.length; i++) h = (h * 31 + text.charCodeAt(i)) | 0;
		return Math.abs(h);
	}
	wh.avatar = function (user, size) {
		const name = wh.user_name(user);
		const u = wh.users[user] || {};
		const px = size || 24;
		const style = `width:${px}px;height:${px}px;font-size:${Math.round(px * 0.42)}px;`;
		const initials = name
			.split(/\s+/)
			.filter(Boolean)
			.slice(0, 2)
			.map((p) => p[0])
			.join("")
			.toUpperCase();
		const photo = u.user_image ? `<img src="${esc(u.user_image)}" alt="" onerror="this.remove()">` : "";
		return `<span class="wh-av" title="${esc(name)}" style="${style}background:${PALETTE[hash(user || "") % PALETTE.length]}">${esc(initials || "?")}${photo}</span>`;
	};
	wh.avatars = (users, size) =>
		(users || []).length
			? `<span class="wh-avs">${users.slice(0, 4).map((u) => wh.avatar(u, size)).join("")}${
					users.length > 4 ? `<span class="wh-av wh-av-more">+${users.length - 4}</span>` : ""
			  }</span>`
			: "";

	wh.minutes = function (m) {
		m = Math.round(m || 0);
		if (!m) return "—";
		const h = Math.floor(m / 60);
		const r = m % 60;
		return (h ? h + "h " : "") + (r ? r + "m" : "").trim() || "0m";
	};
	wh.clock = function (seconds) {
		seconds = Math.max(0, Math.floor(seconds || 0));
		const h = Math.floor(seconds / 3600);
		const m = Math.floor((seconds % 3600) / 60);
		const s = seconds % 60;
		return [h, m, s].map((x) => String(x).padStart(2, "0")).join(":");
	};
	wh.today = () => frappe.datetime.get_today();
	wh.due = function (date, closed) {
		if (!date) return { label: __("No date"), cls: "none" };
		const today = wh.today();
		if (!closed && date < today) return { label: frappe.datetime.str_to_user(date), cls: "late" };
		if (date === today) return { label: __("Today"), cls: "today" };
		return { label: frappe.datetime.str_to_user(date), cls: "" };
	};
	wh.status_style = function (color) {
		const c = color || "#78716c";
		return `--wh-st:${c};`;
	};
	wh.status_color = function (statuses, label) {
		const s = (statuses || []).find((x) => x.label === label);
		return s ? s.color : "#78716c";
	};
	wh.PRIORITIES = ["Low", "Medium", "High", "Urgent"];

	// Comment HTML comes from the rich text box; drop anything executable.
	wh.clean_html = function (html) {
		const doc = new DOMParser().parseFromString(`<div>${html || ""}</div>`, "text/html");
		doc.querySelectorAll("script,style,iframe,object,embed,link,meta,form").forEach((n) => n.remove());
		doc.querySelectorAll("*").forEach((n) => {
			[...n.attributes].forEach((a) => {
				const v = (a.value || "").trim().toLowerCase();
				if (a.name.startsWith("on") || ((a.name === "href" || a.name === "src") && v.startsWith("javascript:"))) {
					n.removeAttribute(a.name);
				}
			});
		});
		return doc.body.firstChild.innerHTML;
	};

	// ── events between drawer, page and dashboard ────────────────────────

	const bus = $({});
	wh.on = (event, fn) => {
		const handler = (e, data) => fn(data);
		bus.on(event, handler);
		return handler;
	};
	wh.off = (event, handler) => bus.off(event, handler);
	wh.emit = (event, data) => bus.trigger(event, [data]);

	// ── timer state (one running timer per user) ─────────────────────────

	wh.timer = null; // {task, subject, started: ms since epoch (client clock)}
	wh.set_timer = function (payload) {
		wh.timer = payload ? { task: payload.task, subject: payload.subject, started: Date.now() - payload.seconds * 1000 } : null;
		wh.emit("timer", wh.timer);
	};
	wh.timer_seconds = () => (wh.timer ? (Date.now() - wh.timer.started) / 1000 : 0);
	wh.load_timer = () => wh.call("get_timer").then((t) => (wh.set_timer(t), t));
	setInterval(() => {
		if (!wh.timer) return;
		const text = wh.clock(wh.timer_seconds());
		document.querySelectorAll("[data-wh-clock]").forEach((el) => (el.textContent = text));
	}, 1000);

	// ── people picker (assignees) ────────────────────────────────────────

	wh.pick_users = function (anchor, selected, on_done) {
		document.querySelectorAll(".wh-pop").forEach((p) => p.remove());
		const chosen = new Set(selected || []);
		const pop = document.createElement("div");
		pop.className = "wh-pop wh-sheet-glass";
		const people = Object.values(wh.users).sort((a, b) => (a.full_name || a.name).localeCompare(b.full_name || b.name));
		pop.innerHTML = `
			<input class="wh-pop-search" type="search" placeholder="${__("Search people")}">
			<div class="wh-pop-list">${people
				.map(
					(u) => `<label class="wh-pop-row" data-search="${esc((u.full_name + " " + u.name).toLowerCase())}">
						<input type="checkbox" value="${esc(u.name)}" ${chosen.has(u.name) ? "checked" : ""}>
						${wh.avatar(u.name, 22)}<span>${esc(u.full_name || u.name)}</span></label>`
				)
				.join("")}</div>
			<div class="wh-pop-foot"><button type="button" class="btn btn-xs btn-default" data-act="cancel">${__("Cancel")}</button>
				<button type="button" class="btn btn-xs btn-primary" data-act="ok">${__("Apply")}</button></div>`;
		document.body.appendChild(pop);
		const r = anchor.getBoundingClientRect();
		const top = Math.min(r.bottom + 4, window.innerHeight - 340);
		const left = Math.min(r.left, window.innerWidth - 280);
		pop.style.top = Math.max(8, top) + "px";
		pop.style.left = Math.max(8, left) + "px";
		const search = pop.querySelector(".wh-pop-search");
		search.focus();
		search.addEventListener("input", () => {
			const term = search.value.trim().toLowerCase();
			pop.querySelectorAll(".wh-pop-row").forEach((row) => row.classList.toggle("hidden", term && !row.dataset.search.includes(term)));
		});
		pop.addEventListener("change", (e) => {
			if (e.target.type === "checkbox") e.target.checked ? chosen.add(e.target.value) : chosen.delete(e.target.value);
		});
		const close = () => {
			pop.remove();
			document.removeEventListener("mousedown", outside, true);
		};
		const outside = (e) => {
			if (!pop.contains(e.target)) close();
		};
		setTimeout(() => document.addEventListener("mousedown", outside, true), 0);
		pop.addEventListener("click", (e) => {
			const act = e.target.dataset && e.target.dataset.act;
			if (act === "cancel") close();
			if (act === "ok") {
				close();
				on_done([...chosen]);
			}
		});
	};

	// ── drawer ───────────────────────────────────────────────────────────

	const CSS = `
	/* Liquid Glass: the task sheet, menus and the people popover are the functional layer.
	   Everything inside them is fills, never a second glass. */
	.wh-drawer-wrap, .wh-pop, .wh-menu {
		--wh-fg: var(--lg-fg, #1a1622); --wh-fg-2: var(--lg-fg-2, #5f5869); --wh-line: var(--lg-line, rgba(26, 22, 34, .09));
		--wh-field: var(--lg-field, rgba(26, 22, 34, .07)); --wh-press: var(--lg-press, rgba(26, 22, 34, .05));
		--wh-accent: var(--lg-accent, #5a1ab0); --wh-ink: var(--lg-link, var(--wh-accent)); --wh-bad: var(--lg-bad, #b42318); --wh-good: var(--lg-good, #157347);
		--wh-spring: var(--lg-spring, cubic-bezier(.2, .8, .2, 1)); --wh-ease: var(--lg-ease, cubic-bezier(.2, .8, .2, 1));
		font-family: var(--lg-font, inherit); color: var(--wh-fg); letter-spacing: -.003em;
	}
	.wh-sheet-glass {
		position: relative; isolation: isolate;
		background: var(--lg-fill-pop, rgba(250, 250, 252, .9));
		-webkit-backdrop-filter: blur(var(--lg-blur, 24px)) saturate(1.7); backdrop-filter: blur(var(--lg-blur, 24px)) saturate(1.7);
		box-shadow: 0 2px 6px rgba(0, 0, 0, .08), 0 24px 56px rgba(0, 0, 0, .22), inset 0 1px 1px rgba(255, 255, 255, .28);
	}
	.wh-sheet-glass::before {
		content: ""; position: absolute; inset: 0; z-index: -1; padding: 1px; border-radius: inherit; pointer-events: none;
		background: linear-gradient(135deg, var(--lg-rim, rgba(255, 255, 255, .85)), var(--lg-rim-low, rgba(255, 255, 255, .22)) 38%, var(--lg-rim-low, rgba(255, 255, 255, .22)) 62%, var(--lg-rim, rgba(255, 255, 255, .85)));
		-webkit-mask: linear-gradient(#000 0 0) content-box exclude, linear-gradient(#000 0 0); mask: linear-gradient(#000 0 0) content-box exclude, linear-gradient(#000 0 0);
	}
	@keyframes wh-materialize { from { transform: scale(.92); opacity: 0; filter: blur(4px); } }
	@keyframes wh-sheet-in { from { transform: translateX(28px) scale(.98); opacity: 0; filter: blur(4px); } }
	@keyframes wh-veil-in { from { opacity: 0; } }

	.wh-drawer-wrap { position: fixed; inset: 0; z-index: 1030; font-size: 13.5px; }
	.wh-drawer-veil { position: absolute; inset: 0; background: rgba(0, 0, 0, .35); animation: wh-veil-in .25s var(--wh-ease) both; }
	.wh-drawer { position: absolute; top: 12px; right: 12px; bottom: 12px; width: min(600px, calc(100% - 24px)); display: flex; flex-direction: column;
		border-radius: var(--lg-r-lg, 22px); overflow: hidden; animation: wh-sheet-in .42s var(--wh-spring) both; transform-origin: right center; }
	.wh-drawer.wh-drop { box-shadow: inset 0 0 0 2px var(--wh-accent), 0 24px 56px rgba(0, 0, 0, .22); }
	.wh-d-head { padding: 18px 22px 12px; }
	.wh-d-crumb { display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--wh-fg-2); min-width: 0; }
	.wh-d-crumb .wh-dot { flex: none; width: 8px; height: 8px; border-radius: 50%; }
	.wh-d-crumb a { color: inherit; } .wh-d-crumb a:hover { color: var(--wh-fg); }
	.wh-d-crumb .wh-grow { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
	.wh-d-title { width: 100%; margin: 8px 0 0 -8px; font-size: 21px; line-height: 1.25; font-weight: 700; letter-spacing: -.015em; border: 0; border-radius: 12px;
		padding: 4px 8px; background: transparent; color: inherit; font-family: inherit; transition: background-color .16s; }
	.wh-d-title:hover:not(:disabled), .wh-d-title:focus { outline: none; background: var(--wh-field); }
	.wh-d-icon { border: 0; background: var(--wh-field); width: 32px; height: 32px; border-radius: 50%; color: inherit; flex: none;
		display: inline-flex; align-items: center; justify-content: center; font-size: 16px; line-height: 1; cursor: pointer; transition: transform .35s var(--wh-spring), background-color .16s; }
	.wh-d-icon:hover { transform: scale(1.06); background: color-mix(in srgb, var(--wh-fg) 12%, transparent); }
	.wh-d-body { flex: 1; overflow-y: auto; padding: 6px 22px 28px; display: flex; flex-direction: column; gap: 22px; scrollbar-width: thin; }
	.wh-d-sec h4 { margin: 0 0 8px; font-size: 13px; font-weight: 650; color: var(--wh-fg); display: flex; align-items: center; justify-content: space-between; gap: 8px; }
	.wh-link { border: 0; background: none; padding: 0; font-size: 12.5px; font-weight: 600; color: var(--wh-ink); cursor: pointer; }
	.wh-link:hover { text-decoration: underline; }
	.wh-muted { color: var(--wh-fg-2); }
	.wh-sts { display: flex; flex-wrap: wrap; gap: 4px; padding: 4px; border-radius: 16px; background: var(--wh-field); }
	.wh-stb { border: 0; background: transparent; color: var(--wh-fg); border-radius: 12px; padding: 6px 12px; font-size: 12.5px; font-weight: 600; cursor: pointer;
		display: inline-flex; align-items: center; gap: 7px; transition: background-color .16s; }
	.wh-stb::before { content: ""; width: 8px; height: 8px; border-radius: 50%; background: var(--wh-st); }
	.wh-stb:hover:not(:disabled) { background: var(--wh-press); }
	.wh-stb.on { background: var(--lg-surface, #fff); color: color-mix(in srgb, var(--wh-st) 80%, var(--wh-fg)); box-shadow: 0 1px 2px rgba(0, 0, 0, .08), 0 2px 8px rgba(0, 0, 0, .06); }
	.wh-stb:disabled { cursor: default; }
	.wh-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 2px; border-radius: 16px; overflow: hidden; background: var(--wh-line); }
	.wh-cell { padding: 9px 12px; min-width: 0; background: var(--lg-surface, #fff); }
	.wh-cell label { display: block; font-size: 11.5px; color: var(--wh-fg-2); margin: 0 0 3px; font-weight: 600; }
	.wh-cell input, .wh-cell select { width: 100%; border: 0; background: transparent; color: inherit; border-radius: 8px; font-family: inherit;
		padding: 3px 6px; font-size: 13px; margin-left: -6px; transition: background-color .14s; }
	.wh-cell input:hover:not(:disabled), .wh-cell select:hover:not(:disabled), .wh-cell input:focus, .wh-cell select:focus { outline: none; background: var(--wh-field); }
	.wh-dates { display: flex; align-items: center; gap: 4px; } .wh-dates input { flex: 1; min-width: 0; }
	.wh-people { display: flex; align-items: center; gap: 6px; min-height: 28px; cursor: pointer; border-radius: 8px; }
	.wh-people.ro { cursor: default; }
	.wh-av { position: relative; display: inline-flex; align-items: center; justify-content: center; border-radius: 50%; color: #fff; font-weight: 600;
		overflow: hidden; flex: none; box-shadow: 0 0 0 2px var(--lg-surface, #fff); }
	.wh-av img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }
	.wh-avs { display: inline-flex; } .wh-avs .wh-av + .wh-av { margin-left: -6px; }
	.wh-av-more { width: 24px; height: 24px; background: var(--wh-field); color: var(--wh-fg); font-size: 10px; }
	.wh-timer { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 10px 10px 10px 16px; border-radius: 16px; background: var(--wh-field); }
	.wh-timer strong { font-size: 20px; font-weight: 650; font-variant-numeric: tabular-nums; letter-spacing: -.01em; }
	.wh-timer.run strong { color: var(--wh-bad); }
	.wh-btn-go { border: 0; border-radius: 999px; padding: 8px 18px; font-weight: 600; color: #fff; background: var(--wh-accent); cursor: pointer; transition: transform .35s var(--wh-spring); }
	.wh-btn-go:hover:not(:disabled) { transform: scale(1.04); }
	.wh-btn-go:active:not(:disabled) { transform: scale(1.07); }
	.wh-btn-go.stop { background: #d92d20; }
	.wh-btn-go:disabled { opacity: .5; }
	.wh-rows { display: flex; flex-direction: column; border-radius: 16px; overflow: hidden; background: var(--lg-surface, #fff); }
	.wh-row { display: flex; align-items: center; gap: 9px; padding: 8px 12px; border-bottom: 1px solid var(--wh-line); min-width: 0; }
	.wh-row:last-child { border-bottom: 0; }
	.wh-row .wh-grow { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
	.wh-row.blk { background: color-mix(in srgb, var(--wh-bad) 7%, var(--lg-surface, #fff)); }
	.wh-row.ok { background: color-mix(in srgb, var(--wh-good) 7%, var(--lg-surface, #fff)); }
	.wh-row .wh-x { border: 0; background: none; color: var(--wh-fg-2); font-size: 16px; line-height: 1; padding: 0 4px; border-radius: 6px; opacity: 0; cursor: pointer; }
	.wh-row:hover .wh-x, .wh-row .wh-x:focus-visible { opacity: 1; }
	.wh-row .wh-x:hover { color: var(--wh-bad); background: var(--wh-field); }
	@media (hover: none) { .wh-row .wh-x { opacity: 1; } }
	.wh-row.done .wh-ck-text { text-decoration: line-through; color: var(--wh-fg-2); }
	.wh-row input[type=checkbox] { width: 16px; height: 16px; accent-color: var(--wh-accent); margin: 0; flex: none; }
	.wh-drawer .wh-tag { display: inline-block; padding: 1px 8px; border-radius: 6px; font-size: 11px; font-weight: 600; white-space: nowrap;
		color: color-mix(in srgb, var(--wh-st, #8e8e93) 80%, var(--wh-fg)); background: color-mix(in srgb, var(--wh-st, #8e8e93) 13%, transparent); }
	.wh-add { display: flex; gap: 6px; margin-top: 8px; }
	.wh-add input { flex: 1; min-width: 0; border: 0; border-radius: 12px; padding: 8px 12px; background: var(--wh-field); color: inherit; font-family: inherit; outline: none; }
	.wh-add input:focus { box-shadow: 0 0 0 2px color-mix(in srgb, var(--wh-accent) 45%, transparent); }
	.wh-desc { border-radius: 16px; padding: 12px 14px; min-height: 46px; background: var(--lg-surface, #fff); }
	.wh-desc.empty { color: var(--wh-fg-2); }
	.wh-desc img { max-width: 100%; border-radius: 10px; }
	.wh-cmt { display: flex; gap: 10px; }
	.wh-cmt-body { flex: 1; min-width: 0; background: var(--lg-surface, #fff); border-radius: 4px 16px 16px 16px; padding: 9px 13px; }
	.wh-cmt-body .ql-editor, .wh-cmt-body p { margin: 0; }
	.wh-cmt-meta { font-size: 11.5px; color: var(--wh-fg-2); margin-bottom: 2px; }
	.wh-cbox .comment-input-header { display: none; }
	.wh-cbox .comment-input-container { display: flex; gap: 8px; align-items: flex-start; }
	.wh-cbox .comment-input-container .frappe-control { flex: 1; min-width: 0; border-radius: 14px; background: var(--lg-surface, #fff); overflow: hidden; }
	.wh-cbox .btn-comment { margin-top: 6px; border-radius: 999px; }
	.wh-act { font-size: 12px; color: var(--wh-fg-2); padding: 3px 0; }
	.wh-act b { color: var(--wh-fg); font-weight: 600; }
	.wh-files a { color: inherit; } .wh-files a:hover { color: var(--wh-ink); }
	.wh-d-foot { padding: 12px 22px; border-top: 1px solid var(--wh-line); display: flex; justify-content: space-between; align-items: center; font-size: 12px; color: var(--wh-fg-2); }
	.wh-d-foot a { color: var(--wh-ink); font-weight: 600; }

	.wh-pop, .wh-menu { position: fixed; z-index: 1060; border-radius: 18px; transform-origin: var(--lg-origin, top left); animation: wh-materialize .32s var(--wh-spring) both; }
	.wh-pop { width: 280px; padding: 8px; }
	.wh-pop-search { width: 100%; border: 0; border-radius: 12px; padding: 8px 11px; background: var(--wh-field); color: inherit; font-family: inherit; outline: none; }
	.wh-pop-search:focus { box-shadow: 0 0 0 2px color-mix(in srgb, var(--wh-accent) 45%, transparent); }
	.wh-pop-list { max-height: 250px; overflow-y: auto; margin: 6px 0; scrollbar-width: thin; }
	.wh-pop-row { display: flex; align-items: center; gap: 9px; min-height: 36px; padding: 0 8px; border-radius: 10px; margin: 0; font-weight: 500; cursor: pointer; }
	.wh-pop-row:hover { background: var(--wh-press); }
	.wh-pop-row input { margin: 0; accent-color: var(--wh-accent); }
	.wh-pop-foot { display: flex; justify-content: flex-end; gap: 6px; padding-top: 6px; }
	.wh-pop-foot .btn { border-radius: 999px; padding: 4px 14px; font-weight: 600; }
	.wh-menu { min-width: 200px; padding: 6px; }
	.wh-menu button { display: block; width: 100%; text-align: left; border: 0; background: none; min-height: 34px; padding: 0 12px; border-radius: 12px; color: inherit; font-size: 13px; font-family: inherit; font-weight: 500; cursor: pointer; }
	.wh-menu button:hover { background: var(--wh-press); }
	.wh-menu button.danger { color: var(--wh-bad); }
	.wh-menu hr { margin: 4px 8px; border: 0; border-top: 1px solid var(--wh-line); }
	.wh-drawer-wrap :focus-visible, .wh-pop :focus-visible, .wh-menu :focus-visible { outline: 2px solid var(--wh-accent); outline-offset: 2px; }

	@media (max-width: 600px) {
		.wh-drawer { top: 8px; right: 8px; bottom: 8px; width: calc(100% - 16px); }
		.wh-grid { grid-template-columns: 1fr; }
	}
	@media (prefers-reduced-transparency: reduce) {
		.wh-sheet-glass { background: var(--lg-bar-fill, rgba(246, 246, 248, .97)); -webkit-backdrop-filter: none; backdrop-filter: none; }
	}
	@media (prefers-contrast: more) {
		.wh-sheet-glass { background: var(--lg-surface, #fff); -webkit-backdrop-filter: none; backdrop-filter: none; outline: 1.5px solid currentColor; }
		.wh-sheet-glass::before { display: none; }
	}
	@media (prefers-reduced-motion: reduce) {
		.wh-drawer, .wh-drawer-veil, .wh-pop, .wh-menu { animation: none; }
		.wh-drawer-wrap *, .wh-pop *, .wh-menu * { transition-duration: .01ms !important; }
	}
	`;

	function ensure_css() {
		if (document.getElementById("wh-drawer-css")) return;
		const style = document.createElement("style");
		style.id = "wh-drawer-css";
		style.textContent = CSS;
		document.head.appendChild(style);
	}

	// A small menu at a point; items = [{label, action, danger}] or "-"
	wh.menu = function (x, y, items) {
		document.querySelectorAll(".wh-menu").forEach((m) => m.remove());
		ensure_css();
		const menu = document.createElement("div");
		menu.className = "wh-menu wh-sheet-glass";
		menu.setAttribute("role", "menu");
		menu.innerHTML = items
			.map((it, i) => (it === "-" ? "<hr>" : `<button type="button" data-i="${i}" class="${it.danger ? "danger" : ""}">${esc(it.label)}</button>`))
			.join("");
		document.body.appendChild(menu);
		menu.style.left = Math.max(8, Math.min(x, window.innerWidth - menu.offsetWidth - 8)) + "px";
		menu.style.top = Math.max(8, Math.min(y, window.innerHeight - menu.offsetHeight - 8)) + "px";
		const close = () => {
			menu.remove();
			document.removeEventListener("mousedown", outside, true);
		};
		const outside = (e) => {
			if (!menu.contains(e.target)) close();
		};
		setTimeout(() => document.addEventListener("mousedown", outside, true), 0);
		menu.addEventListener("click", (e) => {
			const btn = e.target.closest("button[data-i]");
			if (!btn) return;
			close();
			items[+btn.dataset.i].action();
		});
	};

	class Drawer {
		constructor() {
			ensure_css();
			this.wrap = document.createElement("div");
			this.wrap.className = "wh-drawer-wrap";
			this.wrap.innerHTML = `<div class="wh-drawer-veil"></div>
				<aside class="wh-drawer wh-sheet-glass" role="dialog" aria-modal="true" aria-label="${__("Task details")}">
					<div class="wh-d-head"></div><div class="wh-d-body"></div><div class="wh-d-foot"></div>
				</aside>`;
			document.body.appendChild(this.wrap);
			this.panel = this.wrap.querySelector(".wh-drawer");
			this.$head = this.wrap.querySelector(".wh-d-head");
			this.$body = this.wrap.querySelector(".wh-d-body");
			this.$foot = this.wrap.querySelector(".wh-d-foot");
			this.wrap.querySelector(".wh-drawer-veil").addEventListener("click", () => this.close());
			this.on_key = (e) => {
				if (e.key === "Escape" && !document.querySelector(".modal.show, .wh-pop, .wh-menu")) this.close();
			};
			document.addEventListener("keydown", this.on_key);
			this.bind_drop();
			this.timer_handler = wh.on("timer", () => !this.closed && this.data && this.render_timer());
		}

		open(name) {
			this.name = name;
			this.$head.innerHTML = `<div class="wh-muted">${__("Loading…")}</div>`;
			this.$body.innerHTML = "";
			return this.load();
		}

		load() {
			return wh.call("get_task", { name: this.name }).then(
				(d) => {
					if (this.closed) return;
					if (!d.work_hub) {
						this.close();
						frappe.set_route(d.route);
						return;
					}
					this.data = d;
					this.render();
					wh.set_timer(d.timer);
				},
				() => this.close() // the server already said why (not found, no access)
			);
		}

		changed(row) {
			wh.emit("task-changed", { name: this.name, row: row });
		}

		close() {
			if (this.closed) return;
			this.closed = true;
			document.removeEventListener("keydown", this.on_key);
			wh.off("timer", this.timer_handler);
			this.wrap.remove();
			if (wh.drawer === this) wh.drawer = null;
			wh.emit("drawer-closed", { name: this.name });
		}

		// ── render ──
		render() {
			const d = this.data;
			const t = d.task;
			const p = d.path || {};
			const ro = !d.can_write;
			const list_href = `/app/work-hub/list/${encodeURIComponent(p.list || "")}`;
			this.$head.innerHTML = `
				<div class="wh-d-crumb">
					<span class="wh-dot" style="background:${esc(p.color || "#166534")}"></span>
					<span class="wh-grow">${esc(p.space_name || "")}${p.folder_name ? " / " + esc(p.folder_name) : ""} /
						<a href="${esc(list_href)}" data-route="${esc(list_href)}">${esc(p.list_name || "")}</a> · ${esc(t.name)}
						${t.parent_task ? ` · ${__("subtask of")} <a href="#" data-open="${esc(t.parent_task)}">${esc(t.parent_subject || t.parent_task)}</a>` : ""}</span>
					<button type="button" class="wh-d-icon" data-act="more" title="${__("More")}">⋯</button>
					<button type="button" class="wh-d-icon" data-act="close" title="${__("Close")}" aria-label="${__("Close task")}">×</button>
				</div>
				<input class="wh-d-title" value="${esc(t.subject)}" ${ro ? "disabled" : ""} aria-label="${__("Title")}">`;

			this.$body.innerHTML = `
				<div class="wh-d-sec" data-sec="status"></div>
				<div class="wh-d-sec" data-sec="meta"></div>
				<div class="wh-d-sec" data-sec="timer"></div>
				<div class="wh-d-sec" data-sec="deps"></div>
				<div class="wh-d-sec" data-sec="checklist"></div>
				<div class="wh-d-sec" data-sec="subtasks"></div>
				<div class="wh-d-sec" data-sec="desc"></div>
				<div class="wh-d-sec" data-sec="files"></div>
				<div class="wh-d-sec" data-sec="comments"></div>
				<div class="wh-d-sec" data-sec="activity"></div>`;
			this.$foot.innerHTML = `<a href="/app/task/${encodeURIComponent(t.name)}" data-route="/app/task/${esc(t.name)}">${__("Open full form")} →</a>
				<span class="wh-muted">${__("Created by {0}", [esc(wh.user_name(t.owner))])} · ${esc(frappe.datetime.prettyDate(t.creation))}</span>`;

			this.render_status();
			this.render_meta();
			this.render_timer();
			this.render_deps();
			this.render_checklist();
			this.render_subtasks();
			this.render_desc();
			this.render_files();
			this.render_comments();
			this.render_activity();
			this.bind();
		}

		sec(name) {
			return this.$body.querySelector(`[data-sec="${name}"]`);
		}

		render_status() {
			const d = this.data;
			this.sec("status").innerHTML = `<div class="wh-sts">${d.statuses
				.map(
					(s) => `<button type="button" class="wh-stb ${s.label === d.task.custom_board_status ? "on" : ""}" style="${wh.status_style(s.color)}"
						data-status="${esc(s.label)}" ${d.can_write ? "" : "disabled"}>${esc(s.label)}</button>`
				)
				.join("")}</div>`;
		}

		render_meta() {
			const d = this.data;
			const t = d.task;
			const ro = d.can_write ? "" : "disabled";
			const people = d.open_assignees.length ? d.open_assignees : d.assignees;
			this.sec("meta").innerHTML = `
				<div class="wh-grid">
					<div class="wh-cell"><label>${__("Assignees")}</label>
						<div class="wh-people ${d.can_write ? "" : "ro"}" data-act="people" title="${d.can_write ? __("Change assignees") : ""}">
							${people.length ? wh.avatars(people, 26) + `<span class="wh-muted">${esc(people.map(wh.user_name).join(", "))}</span>` : `<span class="wh-muted">${__("Nobody")}</span>`}
						</div></div>
					<div class="wh-cell"><label>${__("Priority")}</label>
						<select data-field="priority" ${ro}>${wh.PRIORITIES.map((p) => `<option ${p === t.priority ? "selected" : ""}>${p}</option>`).join("")}</select></div>
					<div class="wh-cell"><label>${__("Start → Due")}</label>
						<div class="wh-dates"><input type="date" data-field="exp_start_date" value="${esc(t.exp_start_date || "")}" ${ro}>
						<span class="wh-muted">→</span><input type="date" data-field="exp_end_date" value="${esc(t.exp_end_date || "")}" ${ro}></div></div>
					<div class="wh-cell"><label>${__("Estimate / Logged")}</label>
						<div class="wh-dates"><input type="number" min="0" step="0.25" data-field="expected_time" value="${t.expected_time ? esc(t.expected_time) : ""}" placeholder="${__("hours")}" ${ro}>
						<span class="wh-muted" style="white-space:nowrap">h / ${esc(wh.minutes(t.minutes))}</span></div></div>
				</div>`;
		}

		render_timer() {
			const d = this.data;
			if (!this.sec("timer")) return;
			const running = wh.timer && wh.timer.task === d.task.name;
			const other = wh.timer && !running;
			const logs = (d.my_logs || [])
				.map(
					(l) => `<div class="wh-row"><span class="wh-grow">${esc(frappe.datetime.str_to_user(String(l.from_time).split(" ")[0]))} · ${esc(wh.minutes(l.minutes))}
						${l.note ? `<span class="wh-muted"> · ${esc(l.note)}</span>` : ""}</span>
						<button type="button" class="wh-x" data-del-log="${esc(l.name)}" title="${__("Delete entry")}">×</button></div>`
				)
				.join("");
			this.sec("timer").innerHTML = `
				<h4>${__("Time tracking")} ${d.can_write ? `<button type="button" class="wh-link" data-act="add-time">+ ${__("Add time")}</button>` : ""}</h4>
				<div class="wh-timer ${running ? "run" : ""}">
					<div><div class="wh-muted" style="font-size:12px">${running ? __("Timer running") : other ? __("Timer running on {0}", [esc(wh.timer.subject || wh.timer.task)]) : __("Not running")}</div>
						<strong ${running ? "data-wh-clock" : ""}>${running ? wh.clock(wh.timer_seconds()) : "00:00:00"}</strong></div>
					<button type="button" class="wh-btn-go ${running ? "stop" : ""}" data-act="timer" ${d.can_write || running ? "" : "disabled"}>
						${running ? __("Stop") : other ? __("Switch timer here") : __("Start timer")}</button>
				</div>
				${logs ? `<div class="wh-rows" style="margin-top:8px">${logs}</div>` : ""}`;
		}

		render_deps() {
			const d = this.data;
			const rows = d.deps
				.map(
					(x) => `<div class="wh-row ${x.done ? "ok" : "blk"}">
						<a href="#" class="wh-grow" data-open="${esc(x.name)}">${esc(x.name)} · ${esc(x.subject)}</a>
						<strong style="font-size:12px;color:${x.done ? "#15803d" : "#b91c1c"}">${esc(x.status)}</strong>
						${d.can_write ? `<button type="button" class="wh-x" data-undep="${esc(x.name)}" title="${__("Remove")}">×</button>` : ""}</div>`
				)
				.join("");
			this.sec("deps").innerHTML = `
				<h4>${__("Blocked by")} ${d.can_write ? `<button type="button" class="wh-link" data-act="add-dep">+ ${__("Add dependency")}</button>` : ""}</h4>
				${rows ? `<div class="wh-rows">${rows}</div>` : `<div class="wh-muted">${__("Not waiting on anything.")}</div>`}`;
		}

		render_checklist() {
			const d = this.data;
			const done = d.checklist.filter((c) => c.is_done).length;
			const rows = d.checklist
				.map(
					(c) => `<label class="wh-row ${c.is_done ? "done" : ""}" style="margin:0;font-weight:400">
						<input type="checkbox" data-check="${esc(c.name)}" ${c.is_done ? "checked" : ""} ${d.can_write ? "" : "disabled"}>
						<span class="wh-grow wh-ck-text">${esc(c.item)}</span>
						${c.is_done && c.done_by ? `<span class="wh-muted" style="font-size:11px">${esc(wh.user_name(c.done_by))}</span>` : ""}
						${d.can_write ? `<button type="button" class="wh-x" data-uncheck-row="${esc(c.name)}" title="${__("Remove")}">×</button>` : ""}</label>`
				)
				.join("");
			this.sec("checklist").innerHTML = `
				<h4>${__("Checklist")} ${d.checklist.length ? `<span class="wh-muted">${done}/${d.checklist.length}</span>` : ""}</h4>
				${rows ? `<div class="wh-rows">${rows}</div>` : ""}
				${d.can_write ? `<div class="wh-add"><input data-add="checklist" placeholder="${__("Add an item and press Enter")}"></div>` : rows ? "" : `<div class="wh-muted">${__("No checklist.")}</div>`}`;
		}

		render_subtasks() {
			const d = this.data;
			const rows = d.subtasks
				.map(
					(s) => `<div class="wh-row">
						<span class="wh-tag" style="${wh.status_style(wh.status_color(d.statuses, s.custom_board_status))}">${esc(s.custom_board_status || s.status)}</span>
						<a href="#" class="wh-grow" data-open="${esc(s.name)}" style="${s.closed ? "text-decoration:line-through" : ""}">${esc(s.subject)}</a>
						${wh.avatars(s.assignees, 20)}
						${s.exp_end_date ? `<span class="wh-muted" style="font-size:11.5px">${esc(wh.due(s.exp_end_date, s.closed).label)}</span>` : ""}</div>`
				)
				.join("");
			this.sec("subtasks").innerHTML = `
				<h4>${__("Subtasks")} ${d.subtasks.length ? `<span class="wh-muted">${d.subtasks.filter((s) => s.closed).length}/${d.subtasks.length}</span>` : ""}</h4>
				${rows ? `<div class="wh-rows">${rows}</div>` : ""}
				${d.can_write ? `<div class="wh-add"><input data-add="subtask" placeholder="${__("Add a subtask and press Enter")}"></div>` : rows ? "" : `<div class="wh-muted">${__("No subtasks.")}</div>`}`;
		}

		render_desc() {
			const d = this.data;
			const html = (d.task.description || "").trim();
			this.sec("desc").innerHTML = `
				<h4>${__("Description")} ${d.can_write ? `<button type="button" class="wh-link" data-act="edit-desc">${__("Edit")}</button>` : ""}</h4>
				<div class="wh-desc ${html ? "" : "empty"}">${html ? wh.clean_html(html) : __("No description.")}</div>`;
		}

		render_files() {
			const d = this.data;
			const rows = d.files
				.map(
					(f) => `<div class="wh-row"><a class="wh-grow" href="${esc(f.file_url)}" target="_blank" rel="noopener">${esc(f.file_name || f.file_url)}</a>
						<span class="wh-muted" style="font-size:11.5px">${esc(wh.user_name(f.owner))}</span></div>`
				)
				.join("");
			this.sec("files").innerHTML = `
				<h4>${__("Attachments")} ${d.can_write ? `<button type="button" class="wh-link" data-act="attach">+ ${__("Attach file")}</button>` : ""}</h4>
				${rows ? `<div class="wh-rows wh-files">${rows}</div>` : `<div class="wh-muted">${d.can_write ? __("Drop files on this panel or use Attach file.") : __("No attachments.")}</div>`}`;
		}

		render_comments() {
			const d = this.data;
			const list = d.comments
				.map(
					(c) => `<div class="wh-cmt">${wh.avatar(c.owner, 28)}
						<div class="wh-cmt-body"><div class="wh-cmt-meta"><b>${esc(wh.user_name(c.owner))}</b> · ${esc(frappe.datetime.prettyDate(c.creation))}</div>
						<div>${wh.clean_html(c.content)}</div></div></div>`
				)
				.join("");
			const draft = this.comment_box ? this.comment_box.get_value() : "";
			const sec = this.sec("comments");
			sec.innerHTML = `<h4>${__("Comments")}</h4><div style="display:flex;flex-direction:column;gap:10px">${list}</div><div class="wh-cbox" style="margin-top:10px"></div>`;
			this.comment_box = frappe.ui.form.make_control({
				parent: sec.querySelector(".wh-cbox"),
				df: { fieldtype: "Comment", fieldname: "comment" },
				render_input: true,
				only_input: true,
				enable_mentions: true,
				on_submit: (content) => this.add_comment(content),
			});
			if (draft && strip_html(draft).trim()) this.comment_box.set_value(draft);
		}

		render_activity() {
			const items = this.data.activity
				.map(
					(a) => `<div class="wh-act"><b>${esc(wh.user_name(a.by))}</b> ${a.text} · ${esc(frappe.datetime.prettyDate(a.at))}</div>`
				)
				.join("");
			this.sec("activity").innerHTML = items ? `<h4>${__("Activity")}</h4>${items}` : "";
		}

		// ── actions ──
		run(method, args, then) {
			return wh
				.call(method, Object.assign({ name: this.name }, args))
				.then((r) => {
					this.changed(r && r.name ? r : null);
					return then ? then(r) : this.load();
				})
				.catch(() => this.load());
		}

		set_field(field, value) {
			return this.run("update_task", { field: field, value: value });
		}

		add_comment(content) {
			if (!strip_html(content || "").trim() && !(content || "").includes("<img")) return;
			frappe
				.xcall("frappe.desk.form.utils.add_comment", {
					reference_doctype: "Task",
					reference_name: this.name,
					content: content,
					comment_email: frappe.session.user,
					comment_by: frappe.session.user_fullname,
				})
				.then(() => {
					if (this.comment_box) this.comment_box.set_value("");
					this.comment_box = null;
					this.load();
				});
		}

		toggle_timer() {
			const running = wh.timer && wh.timer.task === this.name;
			const call = running ? wh.call("stop_timer") : wh.call("start_timer", { task: this.name });
			call.then((r) => {
				wh.set_timer(running ? null : r);
				this.changed(null);
				this.load();
			});
		}

		add_time() {
			const dialog = new frappe.ui.Dialog({
				title: __("Add time"),
				fields: [
					{ fieldtype: "Date", fieldname: "date", label: __("Date"), default: wh.today(), reqd: 1 },
					{ fieldtype: "Int", fieldname: "minutes", label: __("Minutes"), reqd: 1 },
					{ fieldtype: "Small Text", fieldname: "note", label: __("Note") },
				],
				primary_action_label: __("Add"),
				primary_action: (v) => {
					dialog.hide();
					wh.call("add_time", { task: this.name, minutes: v.minutes, date: v.date, note: v.note }).then(() => {
						this.changed(null);
						this.load();
					});
				},
			});
			dialog.show();
		}

		add_dep() {
			const d = this.data;
			const dialog = new frappe.ui.Dialog({
				title: __("Blocked by"),
				fields: [
					{
						fieldtype: "Link",
						fieldname: "task",
						label: __("Task this one waits for"),
						options: "Task",
						reqd: 1,
						get_query: () => ({ filters: { name: ["!=", d.task.name], status: ["not in", ["Cancelled"]] } }),
					},
				],
				primary_action_label: __("Add"),
				primary_action: (v) => {
					dialog.hide();
					wh.call("add_dependency", { name: this.name, depends_on: v.task }).then((data) => {
						this.data = data;
						this.render();
						this.changed(null);
					});
				},
			});
			dialog.show();
		}

		edit_desc() {
			const d = this.data;
			const dialog = new frappe.ui.Dialog({
				title: __("Description"),
				size: "large",
				fields: [{ fieldtype: "Text Editor", fieldname: "description", default: d.task.description || "" }],
				primary_action_label: __("Save"),
				primary_action: (v) => {
					dialog.hide();
					this.set_field("description", v.description || "");
				},
			});
			dialog.show();
		}

		attach(files) {
			const upload = (file) => {
				const form = new FormData();
				form.append("file", file, file.name);
				form.append("doctype", "Task");
				form.append("docname", this.name);
				form.append("is_private", "1");
				return fetch("/api/method/upload_file", {
					method: "POST",
					headers: { "X-Frappe-CSRF-Token": frappe.csrf_token, Accept: "application/json" },
					body: form,
				}).then((r) => {
					if (!r.ok) throw new Error(r.statusText);
				});
			};
			if (files && files.length) {
				frappe.show_alert({ message: __("Uploading {0} file(s)…", [files.length]), indicator: "blue" });
				Promise.all([...files].map(upload))
					.then(() => this.load())
					.catch(() => {
						frappe.msgprint(__("The upload failed. Try again with Attach file."));
						this.load();
					});
				return;
			}
			new frappe.ui.FileUploader({
				doctype: "Task",
				docname: this.name,
				make_attachments_public: 0,
				on_success: () => this.load(),
			});
		}

		bind_drop() {
			const panel = this.panel;
			panel.addEventListener("dragover", (e) => {
				if (!this.data || !this.data.can_write || ![...(e.dataTransfer.types || [])].includes("Files")) return;
				e.preventDefault();
				panel.classList.add("wh-drop");
			});
			panel.addEventListener("dragleave", (e) => {
				if (!panel.contains(e.relatedTarget)) panel.classList.remove("wh-drop");
			});
			panel.addEventListener("drop", (e) => {
				panel.classList.remove("wh-drop");
				if (!this.data || !this.data.can_write || !e.dataTransfer.files.length) return;
				e.preventDefault();
				this.attach(e.dataTransfer.files);
			});
		}

		more_menu(anchor) {
			const d = this.data;
			const r = anchor.getBoundingClientRect();
			const items = [
				{ label: __("Open full form"), action: () => this.go(`/app/task/${encodeURIComponent(this.name)}`) },
				{
					label: __("Copy link"),
					action: () => frappe.utils.copy_to_clipboard(`${location.origin}/app/work-hub/task/${encodeURIComponent(this.name)}`),
				},
			];
			if (d.can_write) items.push({ label: __("Move to another list…"), action: () => this.move() });
			if (d.can_delete) items.push("-", { label: __("Delete task"), danger: true, action: () => this.remove() });
			wh.menu(r.left - 150, r.bottom + 4, items);
		}

		move() {
			const dialog = new frappe.ui.Dialog({
				title: __("Move to list"),
				fields: [{ fieldtype: "Link", fieldname: "work_list", label: __("List"), options: "Work List", reqd: 1, get_query: () => ({ filters: { archived: 0 } }) }],
				primary_action_label: __("Move"),
				primary_action: (v) => {
					dialog.hide();
					this.run("move_task", { work_list: v.work_list });
				},
			});
			dialog.show();
		}

		remove() {
			frappe.confirm(__("Delete {0}? This cannot be undone.", [esc(this.data.task.subject)]), () => {
				wh.call("delete_task", { name: this.name }).then(() => {
					this.changed(null);
					this.close();
				});
			});
		}

		go(route) {
			this.close();
			frappe.set_route(route);
		}

		bind() {
			const head = this.$head;
			const body = this.$body;
			head.querySelector('[data-act="close"]').onclick = () => this.close();
			head.querySelector('[data-act="more"]').onclick = (e) => this.more_menu(e.currentTarget);
			const title = head.querySelector(".wh-d-title");
			title.addEventListener("keydown", (e) => e.key === "Enter" && title.blur());
			title.addEventListener("change", () => {
				const v = title.value.trim();
				if (v && v !== this.data.task.subject) this.set_field("subject", v);
				else title.value = this.data.task.subject;
			});

			const route_click = (e) => {
				const a = e.target.closest("a[data-route]");
				if (a && e.button === 0 && !e.ctrlKey && !e.metaKey) {
					e.preventDefault();
					this.go(a.dataset.route);
					return true;
				}
				const o = e.target.closest("[data-open]");
				if (o) {
					e.preventDefault();
					this.open(o.dataset.open);
					return true;
				}
				return false;
			};
			head.addEventListener("click", route_click);
			this.$foot.onclick = route_click;

			body.onclick = (e) => {
				if (route_click(e)) return;
				const el = e.target.closest("[data-status],[data-act],[data-undep],[data-uncheck-row],[data-del-log]");
				if (!el) return;
				if (el.dataset.status !== undefined) {
					if (el.dataset.status !== this.data.task.custom_board_status) this.set_field("custom_board_status", el.dataset.status);
					return;
				}
				if (el.dataset.undep) return this.run("remove_dependency", { depends_on: el.dataset.undep }, (data) => ((this.data = data), this.render()));
				if (el.dataset.uncheckRow) {
					e.preventDefault();
					return this.run("checklist", { action: "remove", row: el.dataset.uncheckRow });
				}
				if (el.dataset.delLog) return wh.call("delete_time_log", { name: el.dataset.delLog }).then(() => (this.changed(null), this.load()));
				switch (el.dataset.act) {
					case "people":
						if (!this.data.can_write) return;
						wh.pick_users(el, this.data.open_assignees, (users) => this.run("set_assignees", { users: users }));
						break;
					case "timer":
						this.toggle_timer();
						break;
					case "add-time":
						this.add_time();
						break;
					case "add-dep":
						this.add_dep();
						break;
					case "edit-desc":
						this.edit_desc();
						break;
					case "attach":
						this.attach();
						break;
				}
			};
			body.onchange = (e) => {
				const el = e.target;
				if (el.dataset.field) {
					const value = el.value;
					const current = this.data.task[el.dataset.field];
					if (String(value || "") !== String(current == null ? "" : current)) this.set_field(el.dataset.field, value);
				} else if (el.dataset.check) {
					this.run("checklist", { action: "toggle", row: el.dataset.check, is_done: el.checked ? 1 : 0 });
				}
			};
			body.querySelectorAll("[data-add]").forEach((input) => {
				input.addEventListener("keydown", (e) => {
					if (e.key !== "Enter" || !input.value.trim()) return;
					const value = input.value.trim();
					input.disabled = true;
					if (input.dataset.add === "checklist") {
						this.run("checklist", { action: "add", item: value });
					} else {
						wh.call("create_task", { work_list: this.data.task.custom_work_list, subject: value, parent_task: this.name })
							.then((row) => (this.changed(row), this.load()))
							.catch(() => (input.disabled = false));
					}
				});
			});
		}
	}

	ensure_css();

	wh.open_task = function (name) {
		if (!name) return;
		if (!wh.drawer || wh.drawer.closed) wh.drawer = new Drawer();
		wh.drawer.open(name);
		return wh.drawer;
	};
})();
