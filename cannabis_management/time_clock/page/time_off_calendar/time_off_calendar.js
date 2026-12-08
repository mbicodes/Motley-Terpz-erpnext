// Team time off at a glance: a month grid naming everyone off each weekday, waiting and approved.
// Data: time_off.calendar_events (permission-aware: HR sees everyone, a manager the requests shared
// with them as approver, an employee their own).
frappe.pages["time-off-calendar"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Time Off Calendar"), single_column: true });
	page.set_primary_action(__("Request Time Off"), () => frappe.new_doc("Time Off Request"));
	page.add_inner_button(__("My Time Off"), () => frappe.set_route("my-time-off"));
	page.add_inner_button(__("All Requests"), () => frappe.set_route("List", "Time Off Request"));
	const type = page.add_field({
		fieldname: "leave_type", fieldtype: "Select", label: __("Type"),
		options: ["", "PTO", "Sick Time"].join("\n"), change: () => render(),
	});
	const waiting = page.add_field({
		fieldname: "waiting", fieldtype: "Check", label: __("Show waiting approval"), default: 1, change: () => render(),
	});

	$(`<style>
		.toc { display: grid; gap: 12px; padding-block: 8px 24px; }
		.toc-nav { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
		.toc-nav h4 { margin: 0 8px; min-width: 150px; }
		.toc-legend { display: flex; gap: 14px; margin-left: auto; font-size: 12px; color: var(--text-muted); flex-wrap: wrap; }
		.toc-legend i { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 4px; vertical-align: -1px; }
		.toc-grid { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 6px; }
		.toc-head { font-size: 12px; font-weight: 600; color: var(--text-muted); text-align: center; }
		.toc-day { background: var(--card-bg); border: 1px solid var(--border-color); border-radius: var(--border-radius-md);
			min-height: 108px; padding: 6px; display: flex; flex-direction: column; gap: 4px; min-width: 0; }
		.toc-day.out { opacity: .45; }
		.toc-day.today { border-color: var(--primary); box-shadow: 0 0 0 1px var(--primary); }
		.toc-top { display: flex; justify-content: space-between; align-items: center; font-size: 12px; }
		.toc-count { font-size: 11px; font-weight: 600; padding: 1px 7px; border-radius: 9px; background: var(--gray-100); color: var(--text-color); }
		.toc-chip { display: block; font-size: 12px; line-height: 1.35; padding: 2px 6px; border-radius: 5px; color: #fff;
			white-space: nowrap; overflow: hidden; text-overflow: ellipsis; text-decoration: none !important; }
		.toc-chip:hover { filter: brightness(.92); color: #fff; }
		.toc-chip.wait { background: transparent !important; color: var(--text-color); border: 1px dashed var(--gray-500); }
		.toc-chip.wait:hover { color: var(--text-color); background: var(--gray-100) !important; }
		.toc-more { font-size: 11px; color: var(--text-muted); cursor: pointer; }
		.toc-day:not(.open) .toc-chip:nth-of-type(n+6) { display: none; }
		.toc-note { font-size: 12px; color: var(--text-muted); }
		@media (max-width: 768px) { .toc-day { min-height: 70px; } .toc-chip { font-size: 11px; } }
	</style>`).appendTo(wrapper);

	const $b = $('<div class="toc"></div>').appendTo(page.main);
	const COLOUR = { PTO: "#7c3aed", "Sick Time": "#ea580c" };
	const DOW = [__("Mon"), __("Tue"), __("Wed"), __("Thu"), __("Fri")];
	const iso = (d) => frappe.datetime.obj_to_str(d);
	let month = new Date(), rows = [];
	month.setDate(1);

	function load() {
		// Monday on or before the 1st through the Friday on or after the month's last day
		const first = new Date(month), last = new Date(month.getFullYear(), month.getMonth() + 1, 0);
		const start = new Date(first); start.setDate(first.getDate() - ((first.getDay() + 6) % 7));
		const end = new Date(last); end.setDate(last.getDate() + ((5 - last.getDay() + 7) % 7));
		frappe.call({
			method: "cannabis_management.time_clock.time_off.calendar_events",
			args: { start: iso(start), end: iso(end) },
		}).then((r) => { rows = r.message || []; render(start, end); });
	}

	function render(start, end) {
		if (start) Object.assign(render, { start, end });
		({ start, end } = render);
		if (!start) return;
		const t = type.get_value(), showWait = waiting.get_value();
		const list = rows.filter((r) => (!t || r.leave_type === t) && (showWait || r.status !== "Pending"));
		const today = frappe.datetime.get_today(), esc = frappe.utils.escape_html;
		let cells = DOW.map((d) => `<div class="toc-head">${d}</div>`).join("");
		for (let d = new Date(start); d <= end; d.setDate(d.getDate() + 1)) {
			if (d.getDay() === 0 || d.getDay() === 6) continue; // hours count weekdays only
			const day = iso(d);
			const off = list.filter((r) => r.from_date <= day && day <= r.to_date)
				.sort((a, b) => (a.status === "Pending") - (b.status === "Pending") || a.employee_name.localeCompare(b.employee_name));
			const chips = off.map((r) => {
				const wait = r.status === "Pending";
				return `<a class="toc-chip${wait ? " wait" : ""}" style="background:${COLOUR[r.leave_type] || "#64748b"}"
					href="/app/time-off-request/${encodeURIComponent(r.name)}"
					title="${esc(r.employee_name)} · ${__(r.leave_type)} · ${__(r.status)}">${esc(r.employee_name)}${wait ? " ?" : ""}</a>`;
			}).join("");
			const more = off.length > 5 ? `<span class="toc-more">${__("+{0} more", [off.length - 5])}</span>` : "";
			cells += `<div class="toc-day${d.getMonth() !== month.getMonth() ? " out" : ""}${day === today ? " today" : ""}">
				<div class="toc-top"><b>${d.getDate()}</b>${off.length ? `<span class="toc-count">${__("{0} off", [off.length])}</span>` : ""}</div>
				${chips}${more}</div>`;
		}
		$b.html(`
			<div class="toc-nav">
				<button class="btn btn-default btn-sm" data-go="-1">‹</button>
				<h4>${month.toLocaleString(undefined, { month: "long", year: "numeric" })}</h4>
				<button class="btn btn-default btn-sm" data-go="1">›</button>
				<button class="btn btn-default btn-sm" data-go="0">${__("Today")}</button>
				<div class="toc-legend">
					<span><i style="background:${COLOUR.PTO}"></i>${__("PTO approved")}</span>
					<span><i style="background:${COLOUR["Sick Time"]}"></i>${__("Sick Time approved")}</span>
					<span><i style="border:1px dashed var(--gray-500)"></i>${__("Waiting approval (?)")}</span>
				</div>
			</div>
			<div class="toc-grid">${cells}</div>
			<div class="toc-note">${frappe.user.has_role(["HR Manager", "HR User", "System Manager"])
				? __("Showing everyone's time off.")
				: __("Showing your own time off and the requests you approve.")}</div>`);
		$b.find("[data-go]").on("click", (e) => {
			const go = +e.currentTarget.dataset.go;
			if (go) month.setMonth(month.getMonth() + go);
			else { month = new Date(); month.setDate(1); }
			load();
		});
		$b.find(".toc-more").on("click", (e) => $(e.currentTarget).closest(".toc-day").addClass("open").end().remove());
	}

	this.load = load;
};

frappe.pages["time-off-calendar"].on_page_show = function () {
	this.load && this.load();
};
