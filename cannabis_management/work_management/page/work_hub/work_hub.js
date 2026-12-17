// Work Hub — Spaces, Folders and Lists in a sidebar; tasks in List, Board and
// Gantt views; the task drawer opens on the right over any of them.
//
// Routes:  /app/work-hub                      my tasks across every Space
//          /app/work-hub/list/<list>?view=board|gantt
//          /app/work-hub/task/<task>          the task's list with its drawer open
//
// Desk page scripts share one global scope, so everything lives in this IIFE.

(function () {
	const DRAWER_JS = "/assets/cannabis_management/js/work_hub/drawer.js";
	const GANTT_ASSETS = [
		"assets/frappe/node_modules/frappe-gantt/dist/frappe-gantt.css",
		"assets/frappe/node_modules/frappe-gantt/dist/frappe-gantt.min.js",
	];
	const TREE_KEY = "wh_tree_open::" + frappe.session.user;
	const GROUP_KEY = "wh_group_by::" + frappe.session.user;
	const VIEW_KEY = "wh_view::" + frappe.session.user;
	const VIEWS = ["list", "board", "gantt"];

	const ICON = {
		home: '<path d="M3 11l9-8 9 8v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z"/>',
		me: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
		folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
		list: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
		lock: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
	};
	const svg = (name, size) =>
		`<svg width="${size || 16}" height="${size || 16}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICON[name]}</svg>`;

	let wh; // cannabis_management.work_hub, once drawer.js is loaded
	const esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));

	class Hub {
		constructor(wrapper, page) {
			this.wrapper = wrapper;
			this.page = page;
			this.open_nodes = JSON.parse(localStorage.getItem(TREE_KEY) || "{}");
			this.group_by = localStorage.getItem(GROUP_KEY) || "status";
			this.views = JSON.parse(localStorage.getItem(VIEW_KEY) || "{}");
			this.filters = { me: 0, assignee: "", status: "", priority: "", from: "", to: "", q: "" };
			this.collapsed = {};
			this.include_done = 0;

			const root = $(`<div class="wh-page" data-mg-native>
				<aside class="wh-side" aria-label="${__("Spaces")}"></aside>
				<section class="wh-main"><div class="wh-timer-bar wh-glass" hidden></div><div class="wh-main-in"></div></section>
			</div>`).appendTo(page.main);
			this.side = root.find(".wh-side")[0];
			this.main = root.find(".wh-main-in")[0];
			this.timer_bar = root.find(".wh-timer-bar")[0];

			page.set_primary_action(__("New Task"), () => this.focus_add(), "add");
			page.add_menu_item(__("Status Templates"), () => frappe.set_route("List", "Work Status Template"));
			page.add_menu_item(__("List Templates"), () => frappe.set_route("List", "Work List Template"));
			page.add_menu_item(__("My Time Logs"), () => frappe.set_route("List", "Work Time Log", { user: frappe.session.user }));

			wh.on("task-changed", () => this.refresh_soon());
			wh.on("timer", () => this.render_timer_bar());
			wh.on("drawer-closed", () => {
				const r = frappe.get_route();
				if (r[0] === "work-hub" && r[1] === "task" && this.current_list) {
					frappe.set_route("work-hub", "list", this.current_list);
				}
			});
			this.bind_side();
			this.bind_main();
			wh.load_timer();
			this.load_tree().then(() => this.route());
		}

		// ── data ─────────────────────────────────────────────────────────

		load_tree() {
			return wh.call("get_tree").then((tree) => {
				this.tree = tree;
				wh.set_users(tree.users);
				this.render_side();
			});
		}

		refresh_soon() {
			clearTimeout(this._refresh);
			this._refresh = setTimeout(() => {
				this.load_tree();
				this.reload_view();
			}, 300);
		}

		reload_view() {
			if (this.mode === "list" && this.current_list) return this.load_list(this.current_list, true);
			if (this.mode === "home") return this.load_home(true);
		}

		route() {
			const r = frappe.get_route();
			if (r[1] === "list" && r[2]) return this.show_list(r[2]);
			if (r[1] === "task" && r[2]) return this.show_task(r[2]);
			return this.show_home();
		}

		// ── sidebar ──────────────────────────────────────────────────────

		save_tree_state() {
			localStorage.setItem(TREE_KEY, JSON.stringify(this.open_nodes));
		}

		is_open(key, fallback) {
			return key in this.open_nodes ? !!this.open_nodes[key] : fallback;
		}

		render_side() {
			const t = this.tree;
			const active = this.mode === "list" ? this.current_list : null;
			const list_row = (l, depth) => `
				<div class="wh-node wh-list-node ${l.name === active ? "on" : ""}" data-kind="list" data-name="${esc(l.name)}" style="--d:${depth}">
					<a class="wh-node-main" href="/app/work-hub/list/${encodeURIComponent(l.name)}" data-list="${esc(l.name)}">
						${svg("list", 15)}<span class="wh-node-label">${esc(l.list_name)}</span><span class="wh-count">${l.open || ""}</span></a>
					<button type="button" class="wh-more" data-more="list" data-name="${esc(l.name)}" title="${__("More")}">⋯</button>
				</div>`;
			const spaces = t.spaces
				.map((s) => {
					const open = this.is_open("s:" + s.name, true);
					const folders = s.folders
						.map((f) => {
							const fopen = this.is_open("f:" + f.name, true);
							return `<div class="wh-node" data-kind="folder" data-name="${esc(f.name)}" style="--d:1">
									<button type="button" class="wh-node-main" data-toggle="f:${esc(f.name)}" aria-expanded="${fopen}">
										<span class="wh-caret">${fopen ? "▾" : "▸"}</span>${svg("folder", 15)}<span class="wh-node-label">${esc(f.folder_name)}</span></button>
									<button type="button" class="wh-more" data-more="folder" data-name="${esc(f.name)}" title="${__("More")}">⋯</button>
								</div>
								${fopen ? f.lists.map((l) => list_row(l, 2)).join("") || `<div class="wh-node-empty" style="--d:2">${__("No lists")}</div>` : ""}`;
						})
						.join("");
					return `<div class="wh-space">
						<div class="wh-node wh-space-node" data-kind="space" data-name="${esc(s.name)}" style="--d:0">
							<button type="button" class="wh-node-main" data-toggle="s:${esc(s.name)}" aria-expanded="${open}">
								<span class="wh-caret">${open ? "▾" : "▸"}</span>
								<span class="wh-sp-icon" style="background:${esc(s.color || "#166534")}">${esc(s.icon)}</span>
								<span class="wh-node-label">${esc(s.space_name)}</span>${s.is_private ? `<span class="wh-lock" title="${__("Private")}">${svg("lock", 13)}</span>` : ""}</button>
							<button type="button" class="wh-more" data-more="space" data-name="${esc(s.name)}" title="${__("More")}">⋯</button>
						</div>
						${open ? folders + s.lists.map((l) => list_row(l, 1)).join("") + (!s.folders.length && !s.lists.length ? `<div class="wh-node-empty" style="--d:1">${__("No lists yet")}</div>` : "") : ""}
					</div>`;
				})
				.join("");

			this.side.innerHTML = `
				<a class="wh-nav" href="/app/my-dashboard" data-route="/app/my-dashboard">${svg("home")}<span>${__("My Dashboard")}</span></a>
				<a class="wh-nav ${this.mode === "home" ? "on" : ""}" href="/app/work-hub" data-route="/app/work-hub">${svg("me")}<span>${__("My Tasks")}</span></a>
				<div class="wh-side-head"><span>${__("Spaces")}</span>
					<button type="button" class="wh-new" data-act="new" title="${__("New Space, Folder or List")}">+ ${__("New")}</button></div>
				${spaces || `<div class="wh-node-empty">${t.is_admin ? __("Create the first Space with + New.") : __("You are not in any Space yet.")}</div>`}`;
		}

		bind_side() {
			this.side.addEventListener("click", (e) => {
				const toggle = e.target.closest("[data-toggle]");
				if (toggle) {
					const key = toggle.dataset.toggle;
					this.open_nodes[key] = !this.is_open(key, true);
					this.save_tree_state();
					this.render_side();
					return;
				}
				const more = e.target.closest("[data-more]");
				if (more) {
					const r = more.getBoundingClientRect();
					this.node_menu(more.dataset.more, more.dataset.name, r.left, r.bottom + 4);
					return;
				}
				if (e.target.closest('[data-act="new"]')) {
					const r = e.target.closest('[data-act="new"]').getBoundingClientRect();
					this.new_menu(r.left, r.bottom + 4);
					return;
				}
				const link = e.target.closest("a[data-list], a[data-route]");
				if (link && e.button === 0 && !e.ctrlKey && !e.metaKey && !e.shiftKey) {
					e.preventDefault();
					if (link.dataset.list) frappe.set_route("work-hub", "list", link.dataset.list);
					else frappe.set_route(link.dataset.route);
				}
			});
			this.side.addEventListener("contextmenu", (e) => {
				const node = e.target.closest(".wh-node[data-kind]");
				if (!node) return;
				e.preventDefault();
				this.node_menu(node.dataset.kind, node.dataset.name, e.clientX, e.clientY);
			});
		}

		find_space(name) {
			return this.tree.spaces.find((s) => s.name === name);
		}
		find_folder(name) {
			for (const s of this.tree.spaces) {
				const f = s.folders.find((x) => x.name === name);
				if (f) return [s, f];
			}
			return [];
		}
		find_list(name) {
			for (const s of this.tree.spaces) {
				for (const l of s.lists) if (l.name === name) return [s, null, l];
				for (const f of s.folders) for (const l of f.lists) if (l.name === name) return [s, f, l];
			}
			return [];
		}

		new_menu(x, y) {
			const t = this.tree;
			const managed = t.spaces.filter((s) => s.can_manage);
			const items = [];
			if (t.is_admin) items.push({ label: __("New Space"), action: () => this.space_dialog() });
			if (managed.length) {
				items.push({ label: __("New Folder"), action: () => this.folder_dialog() });
				items.push({ label: __("New List"), action: () => this.list_dialog() });
			}
			if (!items.length) {
				frappe.msgprint(__("Only Space Owners can add folders and lists, and only Work Hub Admins can add Spaces."));
				return;
			}
			wh.menu(x, y, items);
		}

		node_menu(kind, name, x, y) {
			const items = [];
			const call = (method, args) => wh.call(method, args).then(() => this.load_tree());
			const move = (doctype) => [
				{ label: __("Move up"), action: () => call("move_node", { doctype, name, direction: "up" }) },
				{ label: __("Move down"), action: () => call("move_node", { doctype, name, direction: "down" }) },
			];
			if (kind === "space") {
				const s = this.find_space(name);
				if (!s) return;
				if (s.can_manage) {
					items.push({ label: __("New Folder"), action: () => this.folder_dialog(s.name) });
					items.push({ label: __("New List"), action: () => this.list_dialog(s.name) });
				}
				if (this.tree.is_admin) {
					items.push("-", { label: __("Settings and members"), action: () => this.space_dialog(s.name) });
					items.push({ label: __("Rename"), action: () => this.rename("Work Space", s.name, s.space_name) });
					items.push(...move("Work Space"));
					items.push("-", { label: __("Archive Space"), danger: true, action: () => this.archive("Work Space", s.name, s.space_name) });
				} else if (!s.can_manage) {
					items.push({ label: __("Members"), action: () => this.space_dialog(s.name, true) });
				}
			} else if (kind === "folder") {
				const [s, f] = this.find_folder(name);
				if (!s || !s.can_manage) return;
				items.push({ label: __("New List here"), action: () => this.list_dialog(s.name, f.name) });
				items.push({ label: __("Rename"), action: () => this.rename("Work Folder", f.name, f.folder_name) });
				items.push(...move("Work Folder"));
				items.push("-", { label: __("Archive Folder"), danger: true, action: () => this.archive("Work Folder", f.name, f.folder_name) });
			} else if (kind === "list") {
				const [s, f, l] = this.find_list(name);
				if (!l) return;
				items.push({ label: __("Open"), action: () => frappe.set_route("work-hub", "list", l.name) });
				items.push({
					label: __("Copy link"),
					action: () => frappe.utils.copy_to_clipboard(`${location.origin}/app/work-hub/list/${encodeURIComponent(l.name)}`),
				});
				if (s.can_manage) {
					items.push("-", { label: __("Rename"), action: () => this.rename("Work List", l.name, l.list_name) });
					items.push({ label: __("List settings"), action: () => this.list_settings(l.name) });
					if (s.folders.length || f) items.push({ label: __("Move to folder…"), action: () => this.move_list(s, l) });
					items.push(...move("Work List"));
					items.push("-", { label: __("Archive List"), danger: true, action: () => this.archive("Work List", l.name, l.list_name) });
				}
			}
			if (items.length) wh.menu(x, y, items);
		}

		rename(doctype, name, current) {
			frappe.prompt(
				[{ fieldtype: "Data", fieldname: "title", label: __("Name"), reqd: 1, default: current }],
				(v) =>
					wh.call("rename_node", { doctype, name, title: v.title }).then((r) => {
						this.load_tree().then(() => {
							if (doctype === "Work List" && this.current_list === name) this.load_list(name, true);
						});
						return r;
					}),
				__("Rename"),
				__("Save")
			);
		}

		archive(doctype, name, title) {
			frappe.confirm(__("Archive {0}? It disappears from the sidebar; its tasks are kept.", [esc(title)]), () =>
				wh.call("archive_node", { doctype, name, archived: 1 }).then(() => {
					this.load_tree();
					if (doctype === "Work List" && this.current_list === name) frappe.set_route("work-hub");
				})
			);
		}

		space_dialog(space, read_only) {
			const t = this.tree;
			const show = (data) => {
				const dialog = new frappe.ui.Dialog({
					title: data ? (read_only ? __("Members of {0}", [data.space_name]) : __("Space settings")) : __("New Space"),
					size: "large",
					fields: [
						{ fieldtype: "Data", fieldname: "space_name", label: __("Name"), reqd: 1, read_only: read_only },
						{ fieldtype: "Color", fieldname: "color", label: __("Colour"), default: "#166534", read_only: read_only },
						{ fieldtype: "Data", fieldname: "icon", label: __("Icon letter"), length: 2, read_only: read_only },
						{ fieldtype: "Column Break" },
						{
							fieldtype: "Check",
							fieldname: "is_private",
							label: __("Private"),
							description: __("Only members (and people with a task assigned in it) can see a private Space."),
							read_only: read_only,
						},
						{ fieldtype: "Link", fieldname: "status_template", label: __("Status template"), options: "Work Status Template", default: t.default_template, read_only: read_only },
						{ fieldtype: "Section Break", label: __("Members") },
						{
							fieldtype: "Table",
							fieldname: "members",
							label: __("Members"),
							cannot_add_rows: read_only,
							cannot_delete_rows: read_only,
							in_place_edit: true,
							read_only: read_only,
							data: [],
							fields: [
								{ fieldtype: "Link", fieldname: "user", label: __("User"), options: "User", in_list_view: 1, reqd: 1, columns: 6, read_only: read_only },
								{ fieldtype: "Select", fieldname: "space_role", label: __("Role"), options: "Owner\nMember\nViewer", default: "Member", in_list_view: 1, columns: 3, read_only: read_only },
							],
						},
						{ fieldtype: "Small Text", fieldname: "description", label: __("Description"), read_only: read_only },
					],
					primary_action_label: read_only ? __("Close") : __("Save"),
					primary_action: (v) => {
						if (read_only) return dialog.hide();
						wh.call("save_space", {
							space: data ? data.name : null,
							space_name: v.space_name,
							color: v.color,
							icon: v.icon,
							is_private: v.is_private ? 1 : 0,
							status_template: v.status_template,
							description: v.description,
							members: (v.members || []).filter((m) => m.user).map((m) => ({ user: m.user, space_role: m.space_role || "Member" })),
						}).then(() => {
							dialog.hide();
							this.load_tree();
						});
					},
				});
				if (data) {
					dialog.set_values({
						space_name: data.space_name,
						color: data.color,
						icon: data.icon,
						is_private: data.is_private,
						status_template: data.status_template,
						description: data.description,
					});
					dialog.fields_dict.members.df.data = data.members.map((m) => Object.assign({}, m));
					dialog.fields_dict.members.grid.refresh();
				}
				dialog.show();
			};
			if (space) wh.call("get_space", { space }).then(show);
			else show(null);
		}

		folder_dialog(space) {
			const managed = this.tree.spaces.filter((s) => s.can_manage);
			const dialog = new frappe.ui.Dialog({
				title: __("New Folder"),
				fields: [
					{
						fieldtype: "Select",
						fieldname: "space",
						label: __("Space"),
						reqd: 1,
						options: managed.map((s) => ({ value: s.name, label: s.space_name })),
						default: space || (managed[0] && managed[0].name),
					},
					{ fieldtype: "Data", fieldname: "folder_name", label: __("Folder name"), reqd: 1 },
				],
				primary_action_label: __("Create"),
				primary_action: (v) =>
					wh.call("create_folder", v).then(() => {
						dialog.hide();
						this.open_nodes["s:" + v.space] = true;
						this.save_tree_state();
						this.load_tree();
					}),
			});
			dialog.show();
		}

		list_dialog(space, folder) {
			const managed = this.tree.spaces.filter((s) => s.can_manage);
			const folder_options = (sp) => {
				const s = this.find_space(sp);
				return [{ value: "", label: __("(directly under the Space)") }].concat(
					(s ? s.folders : []).map((f) => ({ value: f.name, label: f.folder_name }))
				);
			};
			const first = space || (managed[0] && managed[0].name);
			const dialog = new frappe.ui.Dialog({
				title: __("New List"),
				fields: [
					{
						fieldtype: "Select",
						fieldname: "space",
						label: __("Space"),
						reqd: 1,
						options: managed.map((s) => ({ value: s.name, label: s.space_name })),
						default: first,
						onchange: () => {
							const f = dialog.fields_dict.folder;
							f.df.options = folder_options(dialog.get_value("space"));
							f.refresh();
							dialog.set_value("folder", "");
						},
					},
					{ fieldtype: "Select", fieldname: "folder", label: __("Folder"), options: folder_options(first), default: folder || "" },
					{ fieldtype: "Data", fieldname: "list_name", label: __("List name"), reqd: 1 },
					{ fieldtype: "Column Break" },
					{ fieldtype: "Link", fieldname: "project", label: __("Project"), options: "Project", description: __("Every task in the list gets this Project.") },
					{ fieldtype: "Link", fieldname: "status_template", label: __("Status template"), options: "Work Status Template", description: __("Blank uses the Space's template.") },
					{ fieldtype: "Link", fieldname: "list_template", label: __("Start from template"), options: "Work List Template" },
					{ fieldtype: "Date", fieldname: "start_date", label: __("Start date"), default: frappe.datetime.get_today(), depends_on: "list_template" },
				],
				primary_action_label: __("Create"),
				primary_action: (v) =>
					wh.call("create_list", v).then((r) => {
						dialog.hide();
						this.open_nodes["s:" + v.space] = true;
						if (v.folder) this.open_nodes["f:" + v.folder] = true;
						this.save_tree_state();
						this.load_tree().then(() => frappe.set_route("work-hub", "list", r.name));
					}),
			});
			dialog.show();
		}

		list_settings(name) {
			wh.call("get_list", { work_list: name }).then((data) => {
				const l = data.list;
				const dialog = new frappe.ui.Dialog({
					title: __("List settings"),
					fields: [
						{ fieldtype: "Link", fieldname: "project", label: __("Project"), options: "Project", default: l.project, description: __("Every task in the list gets this Project.") },
						{ fieldtype: "Link", fieldname: "status_template", label: __("Status template"), options: "Work Status Template", default: l.template, description: __("Tasks keep their status name when the new template has it, otherwise they move to the first status of the same kind.") },
						{ fieldtype: "Small Text", fieldname: "description", label: __("Description"), default: l.description },
					],
					primary_action_label: __("Save"),
					primary_action: (v) =>
						wh.call("update_list", Object.assign({ work_list: name }, v)).then(() => {
							dialog.hide();
							this.strip = null;
							this.load_tree();
							if (this.current_list === name) this.load_list(name, true);
						}),
				});
				dialog.show();
			});
		}

		move_list(space, list) {
			const dialog = new frappe.ui.Dialog({
				title: __("Move {0}", [list.list_name]),
				fields: [
					{
						fieldtype: "Select",
						fieldname: "folder",
						label: __("Folder"),
						options: [{ value: "", label: __("(directly under the Space)") }].concat(space.folders.map((f) => ({ value: f.name, label: f.folder_name }))),
						default: list.folder || "",
					},
				],
				primary_action_label: __("Move"),
				primary_action: (v) =>
					wh.call("move_list", { work_list: list.name, folder: v.folder || null }).then(() => {
						dialog.hide();
						this.load_tree();
					}),
			});
			dialog.show();
		}

		// ── timer bar ────────────────────────────────────────────────────

		render_timer_bar() {
			const t = wh.timer;
			this.timer_bar.hidden = !t;
			if (!t) return;
			this.timer_bar.innerHTML = `<span class="wh-rec"></span>
				<button type="button" class="wh-timer-open" data-open="${esc(t.task)}">${__("Timer running")} · ${esc(t.subject || t.task)}</button>
				<strong data-wh-clock>${wh.clock(wh.timer_seconds())}</strong>
				<button type="button" class="btn btn-xs btn-danger" data-act="stop-timer">${__("Stop")}</button>`;
		}

		// ── main area ────────────────────────────────────────────────────

		bind_main() {
			const main = this.main;
			this.timer_bar.addEventListener("click", (e) => {
				if (e.target.closest("[data-open]")) wh.open_task(e.target.closest("[data-open]").dataset.open);
				if (e.target.closest('[data-act="stop-timer"]'))
					wh.call("stop_timer").then(() => {
						wh.set_timer(null);
						this.refresh_soon();
					});
			});
			main.addEventListener("click", (e) => {
				const el = e.target.closest("[data-open],[data-toggle-task],[data-view],[data-people],[data-act],[data-crumb]");
				if (!el) return;
				if (el.dataset.open) {
					e.preventDefault();
					wh.open_task(el.dataset.open);
				} else if (el.dataset.toggleTask) {
					this.collapsed[el.dataset.toggleTask] = !this.collapsed[el.dataset.toggleTask];
					this.render_view();
				} else if (el.dataset.view) {
					this.set_view(el.dataset.view);
				} else if (el.dataset.people) {
					const task = this.task_by_name(el.dataset.people);
					if (task) wh.pick_users(el, task.assignees, (users) => this.save(task.name, "set_assignees", { users }));
				} else if (el.dataset.crumb) {
					e.preventDefault();
					frappe.set_route(el.dataset.crumb);
				} else {
					this.main_action(el.dataset.act, el, e);
				}
			});
			main.addEventListener("change", (e) => {
				const el = e.target;
				if (el.dataset.f && el.dataset.name) {
					this.save(el.dataset.name, "update_task", { field: el.dataset.f, value: el.value });
				} else if (el.dataset.filter) {
					this.filters[el.dataset.filter] = el.type === "checkbox" ? (el.checked ? 1 : 0) : el.value;
					this.render_view();
				} else if (el.dataset.groupBy !== undefined) {
					this.group_by = el.value;
					localStorage.setItem(GROUP_KEY, el.value);
					this.render_view();
				} else if (el.dataset.includeDone !== undefined) {
					this.include_done = el.checked ? 1 : 0;
					this.load_home(true);
				}
			});
			main.addEventListener("input", (e) => {
				if (e.target.dataset.filter === "q") {
					this.filters.q = e.target.value;
					clearTimeout(this._q);
					this._q = setTimeout(() => this.render_view(true), 150);
				}
			});
			main.addEventListener("keydown", (e) => {
				const input = e.target.closest("input[data-add-task]");
				if (!input || e.key !== "Enter" || !input.value.trim()) return;
				const subject = input.value.trim();
				input.disabled = true;
				wh.call("create_task", {
					work_list: this.current_list,
					subject,
					board_status: input.dataset.addTask || null,
				})
					.then((row) => {
						this.data.tasks.push(row);
						this.render_view();
						this.load_tree();
						const again = this.main.querySelector(`input[data-add-task="${CSS.escape(input.dataset.addTask || "")}"]`);
						if (again) again.focus();
					})
					.catch(() => (input.disabled = false));
			});
		}

		main_action(act, el) {
			if (act === "clear-filters") {
				this.filters = { me: 0, assignee: "", status: "", priority: "", from: "", to: "", q: "" };
				this.render_view();
			} else if (act === "me") {
				this.filters.me = this.filters.me ? 0 : 1;
				this.render_view();
			} else if (act === "gantt-mode") {
				this.gantt_mode = el.dataset.mode;
				if (this.gantt) {
					this.gantt.change_view_mode(this.gantt_mode);
					this.draw_today();
				}
				this.main.querySelectorAll('[data-act="gantt-mode"]').forEach((b) => b.classList.toggle("on", b.dataset.mode === this.gantt_mode));
			}
		}

		focus_add() {
			if (this.mode !== "list") {
				frappe.msgprint(__("Open a list first, then add the task at the bottom of it."));
				return;
			}
			if (this.view === "gantt") this.set_view("list");
			const input = this.main.querySelector("input[data-add-task]");
			if (input) {
				input.scrollIntoView({ block: "center" });
				input.focus();
			}
		}

		task_by_name(name) {
			return this.data && (this.data.tasks || []).find((t) => t.name === name);
		}

		save(name, method, args) {
			return wh
				.call(method, Object.assign({ name }, args))
				.then((row) => {
					if (row && row.name && this.data) {
						const i = this.data.tasks.findIndex((t) => t.name === row.name);
						if (i >= 0) this.data.tasks[i] = row;
					}
					this.render_view();
					this.load_tree();
				})
				.catch(() => this.reload_view());
		}

		// ── home: my tasks ───────────────────────────────────────────────

		show_home() {
			this.mode = "home";
			this.current_list = null;
			this.page.set_title(__("Work Hub"));
			this.render_side();
			this.main.innerHTML = `<div class="wh-loading">${__("Loading…")}</div>`;
			this.load_home();
		}

		load_home(keep) {
			return wh.call("get_my_tasks", { include_done: this.include_done }).then((d) => {
				if (this.mode !== "home") return;
				this.data = d;
				this.render_home();
			});
		}

		render_home() {
			const d = this.data;
			const today = wh.today();
			const buckets = [
				{ key: "overdue", label: __("Overdue"), cls: "late", tasks: [] },
				{ key: "today", label: __("Due today"), cls: "today", tasks: [] },
				{ key: "upcoming", label: __("Upcoming"), cls: "", tasks: [] },
				{ key: "none", label: __("No due date"), cls: "muted", tasks: [] },
				{ key: "done", label: __("Done"), cls: "muted", tasks: [] },
			];
			const by = Object.fromEntries(buckets.map((b) => [b.key, b]));
			d.tasks.forEach((t) => {
				if (t.closed) by.done.tasks.push(t);
				else if (!t.exp_end_date) by.none.tasks.push(t);
				else if (t.exp_end_date < today) by.overdue.tasks.push(t);
				else if (t.exp_end_date === today) by.today.tasks.push(t);
				else by.upcoming.tasks.push(t);
			});
			const open = d.tasks.filter((t) => !t.closed).length;
			const body = buckets
				.filter((b) => b.tasks.length)
				.map((b) => this.group_rows({ label: b.label, cls: b.cls, tasks: b.tasks }, { with_path: true }))
				.join("");
			this.main.innerHTML = `
				<div class="wh-head">
					<div class="wh-titlebar"><div><h2>${__("My Tasks")}</h2>
						<div class="wh-sub">${__("{0} open tasks assigned to you across every Space", [open])}</div></div>
						<label class="wh-check"><input type="checkbox" data-include-done ${this.include_done ? "checked" : ""}> ${__("Show done")}</label>
					</div>
				</div>
				${
					body
						? `<div class="wh-table-wrap"><table class="wh-table">${this.table_head()}<tbody>${body}</tbody></table></div>`
						: `<div class="wh-empty">${__("Nothing is assigned to you. Pick a list on the left to see your team's work.")}</div>`
				}`;
		}

		// ── list ─────────────────────────────────────────────────────────

		show_list(name) {
			const changed = this.current_list !== name || this.mode !== "list";
			this.mode = "list";
			this.current_list = name;
			const param = new URLSearchParams(location.search).get("view");
			this.view = VIEWS.includes(param) ? param : this.views[name] || "list";
			if (changed) {
				this.filters = { me: 0, assignee: "", status: "", priority: "", from: "", to: "", q: "" };
				this.data = null;
				this.main.innerHTML = `<div class="wh-loading">${__("Loading…")}</div>`;
			}
			this.render_side();
			return this.load_list(name);
		}

		show_task(task) {
			return wh.call("get_task", { name: task }).then((d) => {
				if (!d.work_hub) return frappe.set_route(d.route);
				const list = d.task.custom_work_list;
				const go = this.current_list === list && this.mode === "list" ? Promise.resolve() : this.show_list(list);
				return go.then(() => wh.open_task(task));
			});
		}

		load_list(name, keep) {
			return wh
				.call("get_list", { work_list: name })
				.then((d) => {
					if (this.current_list !== name) return;
					this.data = d;
					this.page.set_title(d.list.list_name);
					if (!keep) this.strip = null;
					this.render_list_page();
					if (d.list.project && !this.strip) this.load_strip(name);
				})
				.catch(() => {
					if (this.current_list === name) {
						this.main.innerHTML = `<div class="wh-empty">${__("This list does not exist or you do not have access to it.")}</div>`;
					}
				});
		}

		load_strip(name) {
			wh.call("get_project_strip", { work_list: name }).then((s) => {
				if (this.current_list !== name) return;
				this.strip = s;
				const el = this.main.querySelector(".wh-strip");
				if (el) el.outerHTML = this.strip_html();
			});
		}

		strip_html() {
			const s = this.strip;
			const l = this.data.list;
			if (!l.project) return "";
			const pct = (v) => (v == null ? "—" : `${flt(v, 1)}%`);
			if (!s) return `<div class="wh-strip"><span>${__("Linked project")} <a href="/app/project/${encodeURIComponent(l.project)}" data-crumb="/app/project/${esc(l.project)}">${esc(l.project)}</a></span><span class="wh-muted">${__("Loading figures…")}</span></div>`;
			if (s.restricted) return `<div class="wh-strip"><span>${__("Linked project")} <b>${esc(s.project)}</b></span></div>`;
			const parts = [
				`<span>${__("Linked project")} <a href="/app/project/${encodeURIComponent(s.project)}" data-crumb="/app/project/${esc(s.project)}"><b>${esc(s.project)}</b></a> <span class="wh-muted">${esc(s.project_name || "")}</span></span>`,
			];
			if (s.tracker) {
				parts.push(`<span>${__("FF lbs sent")} <b>${s.ff_sent == null ? "—" : format_number(s.ff_sent, null, 1)}</b></span>`);
				parts.push(`<span>${__("Hash yield")} <b>${pct(s.hash_pct)}</b></span>`);
				parts.push(`<span>${__("Rosin yield")} <b>${pct(s.overall_pct)}</b></span>`);
				if (s.stage) parts.push(`<span>${__("Stage")} <b>${esc(s.stage)}</b></span>`);
			} else {
				parts.push(`<span>${__("Status")} <b>${esc(s.status || "")}</b></span>`);
				parts.push(`<span>${__("Complete")} <b>${pct(s.percent_complete)}</b></span>`);
			}
			if (s.show_cost) parts.push(`<span>${__("Cost to date")} <b>${format_currency(s.cost || 0, s.currency, 2)}</b></span>`);
			return `<div class="wh-strip">${parts.join("")}</div>`;
		}

		set_view(view) {
			if (!VIEWS.includes(view)) return;
			this.view = view;
			this.views[this.current_list] = view;
			localStorage.setItem(VIEW_KEY, JSON.stringify(this.views));
			const url = `/app/work-hub/list/${encodeURIComponent(this.current_list)}${view === "list" ? "" : "?view=" + view}`;
			window.history.replaceState(window.history.state, "", url);
			this.render_list_page();
		}

		render_list_page() {
			const d = this.data;
			const l = d.list;
			const crumb = [l.space_name, l.folder_name].filter(Boolean).map(esc).join(" › ");
			const statuses = d.statuses;
			const people = [...new Set(d.tasks.flatMap((t) => t.assignees))].sort((a, b) => wh.user_name(a).localeCompare(wh.user_name(b)));
			const f = this.filters;
			this.main.innerHTML = `
				<div class="wh-head">
					<div class="wh-crumb"><span class="wh-dot" style="background:${esc(l.color)}"></span>${crumb}${l.archived ? ` · <b>${__("Archived")}</b>` : ""}</div>
					<div class="wh-titlebar">
						<h2>${esc(l.list_name)}</h2>
						<div class="wh-tabs wh-glass" role="tablist">${VIEWS.map(
							(v) => `<button type="button" role="tab" aria-selected="${this.view === v}" class="${this.view === v ? "on" : ""}" data-view="${v}">${__(v.charAt(0).toUpperCase() + v.slice(1))}</button>`
						).join("")}</div>
					</div>
					${l.description ? `<div class="wh-sub">${esc(l.description)}</div>` : ""}
					${this.strip_html()}
					<div class="wh-tools">
						${this.view === "list" ? `<label>${__("Group by")} <select data-group-by>
							${[["status", __("Status")], ["assignee", __("Assignee")], ["due", __("Due date")]].map(([k, t]) => `<option value="${k}" ${this.group_by === k ? "selected" : ""}>${t}</option>`).join("")}
						</select></label>` : ""}
						<button type="button" class="wh-chip ${f.me ? "on" : ""}" data-act="me" aria-pressed="${!!f.me}">${__("Me")}</button>
						<select data-filter="assignee" aria-label="${__("Assignee")}"><option value="">${__("Any assignee")}</option>
							${people.map((u) => `<option value="${esc(u)}" ${f.assignee === u ? "selected" : ""}>${esc(wh.user_name(u))}</option>`).join("")}
							<option value="__none" ${f.assignee === "__none" ? "selected" : ""}>${__("Unassigned")}</option></select>
						<select data-filter="status" aria-label="${__("Status")}"><option value="">${__("Any status")}</option>
							${statuses.map((s) => `<option ${f.status === s.label ? "selected" : ""}>${esc(s.label)}</option>`).join("")}</select>
						<select data-filter="priority" aria-label="${__("Priority")}"><option value="">${__("Any priority")}</option>
							${wh.PRIORITIES.map((p) => `<option ${f.priority === p ? "selected" : ""}>${p}</option>`).join("")}</select>
						<label class="wh-due">${__("Due")} <input type="date" data-filter="from" value="${esc(f.from)}" aria-label="${__("Due from")}">
							– <input type="date" data-filter="to" value="${esc(f.to)}" aria-label="${__("Due to")}"></label>
						<input type="search" class="wh-search" data-filter="q" value="${esc(f.q)}" placeholder="${__("Search tasks")}">
						${this.has_filters() ? `<button type="button" class="wh-link" data-act="clear-filters">${__("Clear filters")}</button>` : ""}
					</div>
				</div>
				<div class="wh-view"></div>`;
			this.render_view();
		}

		has_filters() {
			const f = this.filters;
			return !!(f.me || f.assignee || f.status || f.priority || f.from || f.to || f.q);
		}

		visible_tasks() {
			const f = this.filters;
			const me = frappe.session.user;
			const q = (f.q || "").trim().toLowerCase();
			return this.data.tasks.filter((t) => {
				if (f.me && !t.assignees.includes(me)) return false;
				if (f.assignee === "__none" ? t.assignees.length : f.assignee && !t.assignees.includes(f.assignee)) return false;
				if (f.status && t.custom_board_status !== f.status) return false;
				if (f.priority && t.priority !== f.priority) return false;
				if (f.from && (!t.exp_end_date || t.exp_end_date < f.from)) return false;
				if (f.to && (!t.exp_end_date || t.exp_end_date > f.to)) return false;
				if (q && !(`${t.subject} ${t.name}`.toLowerCase().includes(q))) return false;
				return true;
			});
		}

		render_view(only_body) {
			if (this.mode === "home") return this.render_home();
			if (!this.data || this.mode !== "list") return;
			if (!only_body) {
				const clear = this.main.querySelector('[data-act="clear-filters"]');
				const want = this.has_filters();
				if (!!clear !== want) return this.render_list_page();
				const me = this.main.querySelector('[data-act="me"]');
				if (me) me.classList.toggle("on", !!this.filters.me);
			}
			const host = this.main.querySelector(".wh-view");
			if (!host) return;
			if (this.gantt && this.view !== "gantt") this.gantt = null;
			if (this.view === "board") return this.render_board(host);
			if (this.view === "gantt") return this.render_gantt(host);
			return this.render_table(host);
		}

		// ── list view ────────────────────────────────────────────────────

		table_head() {
			return `<thead><tr>
				<th class="c-task">${__("Task")}</th><th class="c-st" id="wh-h-status">${__("Status")}</th><th class="c-who">${__("Assignees")}</th>
				<th class="c-due">${__("Due")}</th><th class="c-pri" id="wh-h-priority">${__("Priority")}</th><th class="c-time">${__("Time logged")}</th></tr></thead>`;
		}

		statuses_for(t) {
			if (this.mode === "list") return this.data.statuses;
			const path = this.data.paths[t.custom_work_list];
			return (path && this.data.statuses[path.template]) || [];
		}

		can_edit(t) {
			if (this.mode === "home") return true;
			return this.data.list.can_edit || t.assignees.includes(frappe.session.user);
		}

		task_row(t, depth, opts) {
			const statuses = this.statuses_for(t);
			const color = wh.status_color(statuses, t.custom_board_status);
			const due = wh.due(t.exp_end_date, t.closed);
			const kids = opts.children ? opts.children[t.name] || [] : [];
			const open = !this.collapsed[t.name];
			const ro = this.can_edit(t) ? "" : "disabled";
			const subtask_ids = new Set((opts.all_children || {})[t.name] || []);
			const blockers = t.deps.filter((x) => !subtask_ids.has(x));
			const meta = [];
			if (t.checklist.total) meta.push(`${t.checklist.done}/${t.checklist.total} ${__("checklist")}`);
			if (kids.length) meta.push(__("{0} subtasks", [kids.length]));
			if (blockers.length) meta.push(__("waits on {0}", [blockers.length]));
			if (opts.with_path) {
				const p = this.data.paths[t.custom_work_list];
				if (p) meta.unshift(esc(p.path));
			}
			let html = `<tr data-name="${esc(t.name)}" class="${t.closed ? "closed" : ""}">
				<td class="c-task"><div class="wh-t" style="--depth:${depth}">
					${kids.length ? `<button type="button" class="wh-caret-btn" data-toggle-task="${esc(t.name)}" aria-expanded="${open}" title="${open ? __("Hide subtasks") : __("Show subtasks")}">${open ? "▾" : "▸"}</button>` : `<span class="wh-caret-sp"></span>`}
					<div class="wh-t-text"><a href="/app/work-hub/task/${encodeURIComponent(t.name)}" class="wh-t-name" data-open="${esc(t.name)}">${esc(t.subject)}</a>
					${meta.length ? `<div class="wh-t-meta">${meta.join(" · ")}</div>` : ""}</div></div></td>
				<td class="c-st"><select class="wh-st-sel" style="${wh.status_style(color)}" data-f="custom_board_status" data-name="${esc(t.name)}" ${ro} aria-labelledby="wh-h-status">
					${statuses.map((s) => `<option ${s.label === t.custom_board_status ? "selected" : ""}>${esc(s.label)}</option>`).join("")}</select></td>
				<td class="c-who"><button type="button" class="wh-people-btn" data-people="${esc(t.name)}" ${ro} title="${__("Change assignees")}">
					${t.assignees.length ? wh.avatars(t.assignees, 24) : `<span class="wh-muted">+</span>`}</button></td>
				<td class="c-due"><input type="date" class="wh-date ${due.cls}" data-f="exp_end_date" data-name="${esc(t.name)}" value="${esc(t.exp_end_date || "")}" ${ro} aria-label="${__("Due date")}"></td>
				<td class="c-pri"><select class="wh-pri p-${esc(t.priority || "Medium")}" data-f="priority" data-name="${esc(t.name)}" ${ro} aria-labelledby="wh-h-priority">
					${wh.PRIORITIES.map((p) => `<option ${p === t.priority ? "selected" : ""}>${p}</option>`).join("")}</select></td>
				<td class="c-time">${esc(wh.minutes(t.minutes))}</td></tr>`;
			if (kids.length && open) kids.forEach((k) => (html += this.task_row(k, depth + 1, opts)));
			return html;
		}

		group_rows(group, opts) {
			opts = opts || {};
			const style = group.color ? `style="${wh.status_style(group.color)}"` : "";
			return `<tr class="wh-grp ${group.cls || ""}" ${style}><td colspan="6"><span class="wh-grp-name">${esc(group.label)}</span>
				<span class="wh-grp-count">${group.tasks.length}</span></td></tr>
				${group.tasks.map((t) => this.task_row(t, 0, opts)).join("")}`;
		}

		render_table(host) {
			const tasks = this.visible_tasks();
			const names = new Set(tasks.map((t) => t.name));
			const children = {};
			const all_children = {};
			this.data.tasks.forEach((t) => {
				if (t.parent_task) (all_children[t.parent_task] = all_children[t.parent_task] || []).push(t.name);
			});
			tasks.forEach((t) => {
				if (t.parent_task && names.has(t.parent_task)) (children[t.parent_task] = children[t.parent_task] || []).push(t);
			});
			const top = tasks.filter((t) => !t.parent_task || !names.has(t.parent_task));
			const opts = { children, all_children };
			const groups = this.make_groups(top);
			const body = groups.map((g) => this.group_rows(g, opts)).join("");
			const can_add = this.data.list.can_edit;
			host.innerHTML = `<div class="wh-table-wrap"><table class="wh-table">${this.table_head()}<tbody>
				${body || `<tr><td colspan="6" class="wh-empty-row">${this.has_filters() ? __("No tasks match these filters.") : __("No tasks yet.")}</td></tr>`}
				${can_add ? `<tr class="wh-add-row"><td colspan="6"><input data-add-task="" placeholder="+ ${__("Add a task and press Enter (assigned to you)")}"></td></tr>` : ""}
			</tbody></table></div>`;
		}

		make_groups(tasks) {
			const statuses = this.data.statuses;
			if (this.group_by === "assignee") {
				const map = {};
				tasks.forEach((t) => (t.assignees.length ? t.assignees : ["__none"]).forEach((u) => (map[u] = map[u] || []).push(t)));
				return Object.keys(map)
					.sort((a, b) => (a === "__none" ? 1 : b === "__none" ? -1 : wh.user_name(a).localeCompare(wh.user_name(b))))
					.map((u) => ({ label: u === "__none" ? __("Unassigned") : wh.user_name(u), tasks: map[u] }));
			}
			if (this.group_by === "due") {
				const today = wh.today();
				const week_end = frappe.datetime.add_days(today, 7);
				const g = [
					{ label: __("Overdue"), cls: "late", tasks: [] },
					{ label: __("Due today"), cls: "today", tasks: [] },
					{ label: __("Next 7 days"), tasks: [] },
					{ label: __("Later"), tasks: [] },
					{ label: __("No due date"), cls: "muted", tasks: [] },
					{ label: __("Closed"), cls: "muted", tasks: [] },
				];
				tasks.forEach((t) => {
					const d = t.exp_end_date;
					if (t.closed) g[5].tasks.push(t);
					else if (!d) g[4].tasks.push(t);
					else if (d < today) g[0].tasks.push(t);
					else if (d === today) g[1].tasks.push(t);
					else if (d <= week_end) g[2].tasks.push(t);
					else g[3].tasks.push(t);
				});
				g.slice(0, 4).forEach((x) => x.tasks.sort((a, b) => (a.exp_end_date || "").localeCompare(b.exp_end_date || "")));
				return g.filter((x) => x.tasks.length);
			}
			const by = {};
			tasks.forEach((t) => (by[t.custom_board_status] = by[t.custom_board_status] || []).push(t));
			const out = statuses.filter((s) => by[s.label]).map((s) => ({ label: s.label, color: s.color, tasks: by[s.label] }));
			Object.keys(by)
				.filter((k) => !statuses.some((s) => s.label === k))
				.forEach((k) => out.push({ label: k || __("No status"), tasks: by[k] }));
			return out;
		}

		// ── board view ───────────────────────────────────────────────────

		render_board(host) {
			const tasks = this.visible_tasks();
			const statuses = this.data.statuses;
			const subjects = Object.fromEntries(this.data.tasks.map((t) => [t.name, t.subject]));
			const kids = {};
			this.data.tasks.forEach((t) => t.parent_task && (kids[t.parent_task] = (kids[t.parent_task] || 0) + 1));
			const can_add = this.data.list.can_edit;
			const list_project = this.data.list.project;
			const people = (users) => {
				if (!users.length) return `<span class="wh-who none">${__("Unassigned")}</span>`;
				const names = users.slice(0, 2).map((u) => esc(wh.user_name(u).split(" ")[0])).join(", ");
				const more = users.length > 2 ? ` +${users.length - 2}` : "";
				return `<span class="wh-who">${wh.avatars(users, 22)}<span class="wh-who-names">${names}${more}</span></span>`;
			};
			const card = (t) => {
				const due = wh.due(t.exp_end_date, t.closed);
				const project = t.project || list_project;
				const tags = [];
				if (project) tags.push(`<span class="wh-tag wh-tag-proj" title="${__("Project")}">${esc(project)}</span>`);
				tags.push(`<span class="wh-tag wh-tag-pri p-${esc(t.priority || "Medium")}">${esc(t.priority || "Medium")}</span>`);
				if (t.waits) tags.push(`<span class="wh-tag wh-tag-wait">${__("Waits on {0}", [t.waits])}</span>`);
				const meta = [];
				if (t.checklist.total) meta.push(`<span title="${__("Checklist")}">☑ ${t.checklist.done}/${t.checklist.total}</span>`);
				if (kids[t.name]) meta.push(`<span>${__("{0} subtasks", [kids[t.name]])}</span>`);
				if (t.minutes) meta.push(`<span>${esc(wh.minutes(t.minutes))}</span>`);
				return `<div class="wh-card ${t.closed ? "closed" : ""}" data-name="${esc(t.name)}">
					${t.parent_task ? `<div class="wh-card-parent">↳ ${esc(subjects[t.parent_task] || t.parent_task)}</div>` : ""}
					<a href="/app/work-hub/task/${encodeURIComponent(t.name)}" class="wh-card-title" data-open="${esc(t.name)}" draggable="false">${esc(t.subject)}</a>
					<div class="wh-card-tags">${tags.join("")}</div>
					${meta.length ? `<div class="wh-card-meta">${meta.join("")}</div>` : ""}
					<div class="wh-card-foot">${people(t.assignees)}
						<span class="wh-due-tag ${t.exp_end_date ? due.cls : "none"}">${t.exp_end_date ? esc(due.label) : __("No due date")}</span></div>
				</div>`;
			};
			host.innerHTML = `<div class="wh-board">${statuses
				.map((s) => {
					const items = tasks.filter((t) => t.custom_board_status === s.label);
					return `<div class="wh-col" style="${wh.status_style(s.color)}">
						<div class="wh-col-head"><span class="wh-col-name">${esc(s.label)}</span><span class="wh-col-count">${items.length}</span></div>
						<div class="wh-cards" data-status="${esc(s.label)}">${items.map(card).join("")}</div>
						${can_add ? `<input class="wh-col-add" data-add-task="${esc(s.label)}" placeholder="+ ${__("Add task")}">` : ""}
					</div>`;
				})
				.join("")}</div>`;

			if (!this.data.list.can_edit && !tasks.some((t) => t.assignees.includes(frappe.session.user))) return;
			host.querySelectorAll(".wh-cards").forEach((el) => {
				new Sortable(el, {
					group: "wh-board",
					animation: 150,
					ghostClass: "wh-card-ghost",
					filter: "button,input",
					preventOnFilter: false,
					onEnd: (evt) => {
						const name = evt.item.dataset.name;
						const status = evt.to.dataset.status;
						if (evt.from === evt.to && evt.oldIndex === evt.newIndex) return;
						const prev = evt.item.previousElementSibling;
						const next = evt.item.nextElementSibling;
						wh.call("move_card", {
							name,
							status,
							prev: prev ? prev.dataset.name : null,
							next: next ? next.dataset.name : null,
						})
							.then((row) => {
								const i = this.data.tasks.findIndex((t) => t.name === row.name);
								if (i >= 0) this.data.tasks[i] = row;
								this.data.tasks.sort((a, b) => (a.custom_sort_order || 0) - (b.custom_sort_order || 0));
								this.render_view();
								this.load_tree();
							})
							.catch(() => this.reload_view());
					},
				});
			});
		}

		// ── gantt view ───────────────────────────────────────────────────

		render_gantt(host) {
			const tasks = this.visible_tasks();
			const dated = tasks.filter((t) => t.exp_start_date || t.exp_end_date);
			const undated = tasks.filter((t) => !t.exp_start_date && !t.exp_end_date);
			const statuses = this.data.statuses;
			const mode = this.gantt_mode || "Day";
			host.innerHTML = `
				<div class="wh-gantt-tools">${["Day", "Week", "Month"]
					.map((m) => `<button type="button" class="wh-chip ${m === mode ? "on" : ""}" data-act="gantt-mode" data-mode="${m}">${__(m)}</button>`)
					.join("")}
					<span class="wh-muted">${__("Drag a bar to change its dates. Arrows show what each task waits on.")}</span></div>
				${dated.length ? `<div class="wh-gantt"><svg></svg></div>` : `<div class="wh-empty">${__("No task in this list has a start or due date yet.")}</div>`}
				${undated.length ? `<div class="wh-undated"><b>${__("No dates")}:</b> ${undated.map((t) => `<a href="#" data-open="${esc(t.name)}">${esc(t.subject)}</a>`).join(", ")}</div>` : ""}`;
			if (!dated.length) return;

			const names = new Set(dated.map((t) => t.name));
			const index = Object.fromEntries(statuses.map((s, i) => [s.label, i]));
			const rows = dated.map((t) => {
				const start = t.exp_start_date || t.exp_end_date;
				const end = t.exp_end_date && t.exp_end_date >= start ? t.exp_end_date : start;
				const child_ids = new Set(this.data.tasks.filter((c) => c.parent_task === t.name).map((c) => c.name));
				const done = t.closed ? 100 : t.checklist.total ? Math.round((t.checklist.done / t.checklist.total) * 100) : 0;
				return {
					id: t.name,
					name: t.subject,
					start,
					end,
					progress: done,
					dependencies: t.deps.filter((x) => names.has(x) && !child_ids.has(x)).join(","),
					custom_class: `wh-gs-${index[t.custom_board_status] != null ? index[t.custom_board_status] : 0}`,
				};
			});
			const style = statuses
				.map(
					(s, i) => `.wh-gantt .wh-gs-${i} .bar { fill: color-mix(in srgb, ${s.color} 35%, #fff); }
					.wh-gantt .wh-gs-${i} .bar-progress { fill: ${s.color}; }`
				)
				.join("\n");
			const editable = this.data.list.can_edit;
			frappe.require(GANTT_ASSETS, () => {
				const holder = host.querySelector(".wh-gantt");
				if (!holder || this.view !== "gantt") return;
				holder.insertAdjacentHTML("afterbegin", `<style>${style}</style>`);
				this.gantt = new Gantt(holder.querySelector("svg"), rows, {
					view_mode: mode,
					bar_height: 24,
					padding: 16,
					date_format: "YYYY-MM-DD",
					custom_popup_html: (task) => {
						const t = this.task_by_name(task.id);
						return `<div class="details-container"><div class="title">${esc(task.name)}</div>
							<div class="subtitle">${esc(t ? t.custom_board_status : "")} · ${moment(task._start).format("MMM D")} – ${moment(task._end).subtract(1, "second").format("MMM D")}</div>
							${t && t.assignees.length ? `<div class="subtitle">${esc(t.assignees.map(wh.user_name).join(", "))}</div>` : ""}</div>`;
					},
					on_click: (task) => wh.open_task(task.id),
					on_date_change: (task, start, end) => {
						if (!editable) {
							frappe.show_alert({ message: __("You cannot change dates in this list."), indicator: "orange" });
							return this.render_view(true);
						}
						clearTimeout(this._gantt_save);
						this._gantt_save = setTimeout(() => {
							wh.call("set_dates", {
								name: task.id,
								start: moment(start).format("YYYY-MM-DD"),
								end: moment(end).format("YYYY-MM-DD"),
							})
								.then((row) => {
									const i = this.data.tasks.findIndex((t) => t.name === row.name);
									if (i >= 0) this.data.tasks[i] = row;
									frappe.show_alert({ message: __("Dates saved"), indicator: "green" });
								})
								.catch(() => this.reload_view());
						}, 250);
					},
					on_progress_change: () => this.render_view(true),
					on_view_change: () => setTimeout(() => this.draw_today(), 0),
				});
				this.draw_today();
			});
		}

		draw_today() {
			const g = this.gantt;
			if (!g || !g.$svg) return;
			g.$svg.querySelectorAll(".wh-today").forEach((n) => n.remove());
			const today = frappe.datetime.str_to_obj(wh.today());
			const hours = (today - g.gantt_start) / 36e5 + 12;
			const x = (hours / g.options.step) * g.options.column_width;
			if (x < 0) return;
			const height = g.$svg.getAttribute("height") || 400;
			const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
			line.setAttribute("x1", x);
			line.setAttribute("x2", x);
			line.setAttribute("y1", 0);
			line.setAttribute("y2", height);
			line.setAttribute("class", "wh-today");
			g.$svg.appendChild(line);
		}
	}

	frappe.pages["work-hub"].on_page_load = function (wrapper) {
		const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Work Hub"), single_column: true });
		$(wrapper).addClass("wh-page-wrapper");
		frappe.require(DRAWER_JS, () => {
			wh = cannabis_management.work_hub;
			wrapper.work_hub = new Hub(wrapper, page);
		});
	};

	// The desk sidebar folds away on Work Hub (its own Space tree is the sidebar here)
	// and comes back as the user had it once they leave. localStorage is not touched,
	// so the user's saved preference stays theirs.
	const desk_sidebar = {
		saved: null,
		set(collapsed) {
			document.documentElement.classList.toggle("sidebar-collapsed", collapsed);
			$(".header-toggle iconify-icon").attr("icon", collapsed ? "line-md:menu" : "line-md:menu-fold-left");
		},
		fold() {
			if (this.saved === null) this.saved = document.documentElement.classList.contains("sidebar-collapsed");
			this.set(true);
		},
		restore() {
			if (this.saved === null) return;
			this.set(this.saved);
			this.saved = null;
		},
	};
	if (!window.__wh_sidebar_hook) {
		window.__wh_sidebar_hook = true;
		frappe.router.on("change", () => {
			const r = frappe.get_route() || [];
			if (r[0] === "work-hub") desk_sidebar.fold();
			else desk_sidebar.restore();
		});
	}

	frappe.pages["work-hub"].on_page_show = function (wrapper) {
		desk_sidebar.fold();
		if (wrapper.work_hub && wrapper.work_hub.tree) wrapper.work_hub.route();
	};
})();
