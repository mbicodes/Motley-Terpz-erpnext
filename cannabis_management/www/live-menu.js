// Public live menu: one tab per storefront category, fed by
// cannabis_management.api.inventory.get_<category>_stock.
(function () {
	const root = document.getElementById("lm");
	if (!root) return;

	const API = "/api/method/cannabis_management.api.inventory.get_";
	const REFRESH_MS = 60 * 1000;
	const categories = JSON.parse(root.dataset.categories || "[]");
	const keys = categories.map((c) => c.key);
	const data = {};
	let active = keys.includes(location.hash.slice(1)) ? location.hash.slice(1) : keys[0];
	let term = "";

	const $body = document.getElementById("lmBody");

	const esc = (s) =>
		String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

	const fmt = (n) => Number(n || 0).toLocaleString(undefined, { maximumFractionDigits: 1 });

	const LOGO = "/assets/cannabis_management/images/motley-logo.png";
	const LB = 453.592;
	const POUND_CATEGORIES = ["fresh_frozen"];

	// In stock, reserved and available to sell, all in one unit so they add up.
	// Fresh Frozen is in pounds; every other category is in grams.
	function amounts(item, category) {
		const weighed = item.inventory_g != null;
		const on_hand = weighed ? item.inventory_g : Number(item.inventory_qty || 0);
		const available = weighed ? item.available_g : Number(item.available_qty || 0);
		let unit = item.uom || "";
		let div = 1;
		if (weighed) {
			const pounds = POUND_CATEGORIES.includes(category);
			unit = pounds ? "lb" : "g";
			div = pounds ? LB : 1;
		}
		const show = (n) => `${fmt(n / div)}<small>${esc(unit)}</small>`;
		return {
			on_hand: show(on_hand),
			reserved: show(Math.max(on_hand - available, 0)),
			available: show(available),
		};
	}

	function card(item, category) {
		const img = item.image
			? `<img src="${esc(item.image)}" alt="${esc(item.name)}" loading="lazy"><img class="lm-mark" src="${LOGO}" alt="">`
			: `<img class="lm-ph" src="${LOGO}" alt="" loading="lazy">`;
		const meta = [item.category, item.lot].filter(Boolean).map(esc).join(" · ");
		const a = amounts(item, category);
		return `<article class="lm-card">
			<div class="lm-img">${img}${item.made_to_order ? '<span class="lm-mto">Made to order</span>' : ""}</div>
			<div class="lm-info">
				<h3 class="lm-name">${esc(item.name)}</h3>
				${meta ? `<div class="lm-meta">${meta}</div>` : ""}
				<dl class="lm-nums">
					<div><dt>In stock</dt><dd>${a.on_hand}</dd></div>
					<div><dt>Reserved</dt><dd>${a.reserved}</dd></div>
					<div class="is-sell"><dt>Available to sell</dt><dd>${a.available}</dd></div>
				</dl>
				${item.notes ? `<p class="lm-note">${esc(item.notes)}</p>` : ""}
			</div>
		</article>`;
	}

	function matches(item) {
		return !term || `${item.name} ${item.lot || ""} ${item.category || ""}`.toLowerCase().includes(term);
	}

	function render() {
		document.querySelectorAll(".lm-tab").forEach((b) => b.classList.toggle("is-active", b.dataset.cat === active));
		keys.forEach((k) => {
			const el = root.querySelector(`[data-count="${k}"]`);
			const d = data[k];
			if (el) el.textContent = d ? d.tiers.reduce((n, t) => n + t.item_count, 0) : "";
		});

		const d = data[active];
		if (!d) {
			$body.innerHTML = `<div class="lm-grid">${'<div class="lm-card is-skel"></div>'.repeat(8)}</div>`;
			return;
		}
		if (d.error) {
			$body.innerHTML = `<p class="lm-empty">Couldn't load the menu. Trying again in a minute.</p>`;
			return;
		}

		const sections = d.tiers
			.map((t) => ({ ...t, shown: t.items.filter(matches) }))
			.filter((t) => t.shown.length)
			.map(
				(t) => `<section class="lm-tier">
					<div class="lm-tier-head">
						<h2>${esc(t.name)}</h2>
						<span class="lm-tier-n">${t.shown.length} ${t.shown.length === 1 ? "strain" : "strains"}</span>
					</div>
					${t.notes ? `<p class="lm-tier-note">${esc(t.notes)}</p>` : ""}
					<div class="lm-grid">${t.shown.map((item) => card(item, active)).join("")}</div>
				</section>`
			)
			.join("");

		$body.innerHTML =
			sections ||
			`<p class="lm-empty">${term ? "No strains match your search." : `No ${esc(d.title)} in stock right now.`}</p>`;

	}

	async function load(key) {
		try {
			const r = await fetch(API + key + "_stock", { headers: { Accept: "application/json" } });
			if (!r.ok) throw new Error(r.status);
			data[key] = await r.json();
		} catch (e) {
			if (!data[key] || data[key].error) data[key] = { error: true, tiers: [] };
		}
	}

	async function refresh() {
		await load(active);
		render();
		// The other tabs load after, so their counts fill in without slowing the first paint.
		await Promise.all(keys.filter((k) => k !== active).map(load));
		render();
	}

	document.getElementById("lmTabs").addEventListener("click", (e) => {
		const btn = e.target.closest(".lm-tab");
		if (!btn) return;
		active = btn.dataset.cat;
		history.replaceState(null, "", "#" + active);
		render();
		if (!data[active] || data[active].error) load(active).then(render);
	});

	document.getElementById("lmSearch").addEventListener("input", (e) => {
		term = e.target.value.trim().toLowerCase();
		render();
	});

	render();
	refresh();
	setInterval(() => {
		if (!document.hidden) refresh();
	}, REFRESH_MS);
})();

