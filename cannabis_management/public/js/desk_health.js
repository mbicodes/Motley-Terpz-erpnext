(function () {
	"use strict";

	if (!/^\/app(\/|$)/.test(location.pathname)) return;

	// The "Not Permitted / Log in" page (the Time's up screen after the idle logout) stores the
	// /app path in localStorage.session_last_route, and logging in sends the user back to that
	// same path. Frappe's startup then calls set_route(session_last_route); because the address
	// does not change, push_state never runs the router, frappe.get_route() stays null and the
	// page stays blank until a refresh. When the stored route is the page being opened anyway,
	// drop it before Frappe starts so the normal route runs.
	try {
		var lastRoute = localStorage.getItem("session_last_route");
		if (lastRoute) {
			var norm = function (p) {
				p = String(p).split(/[?#]/)[0];
				try { p = decodeURIComponent(p); } catch (e) {}
				return p.replace(/\/+$/, "");
			};
			if (norm(lastRoute) === norm(location.pathname)) localStorage.removeItem("session_last_route");
		}
	} catch (e) {}

	var BOOT_TIMEOUT_MS = 15000;
	var STARTUP_WINDOW_MS = 30000;
	var RELOAD_GUARD_MS = 180000;
	var RELOAD_KEY = "mlt-desk-auto-reload-at";
	var REPORT_URL = "/api/method/cannabis_management.desk_health.report";

	var startedAt = Date.now();
	var errors = [];
	var failedResources = [];
	var reportedUndefined = false;

	function short(text, n) {
		text = text == null ? "" : String(text);
		return text.length > n ? text.slice(0, n) + "…" : text;
	}

	function elementPath(el) {
		var parts = [];
		for (var i = 0; el && el.nodeType === 1 && i < 7; i++, el = el.parentElement) {
			var part = el.tagName.toLowerCase();
			if (el.id) part += "#" + el.id;
			var cls = (el.getAttribute("class") || "").trim().split(/\s+/).slice(0, 3).join(".");
			if (cls) part += "." + cls;
			parts.unshift(part);
		}
		return parts.join(" > ");
	}

	function send(kind, details) {
		try {
			var token = (window.frappe && (frappe.csrf_token || (frappe.boot && frappe.boot.csrf_token))) || "";
			fetch(REPORT_URL, {
				method: "POST",
				credentials: "same-origin",
				keepalive: true,
				headers: { "Content-Type": "application/json", "X-Frappe-CSRF-Token": token },
				body: JSON.stringify({ kind: kind, details: details }),
			}).catch(function () {});
		} catch (e) {}
	}

	// frappe.get_route_str() throws while the router has not routed yet (route null), which is the
	// stuck case itself, so read the route defensively
	function routeStr() {
		try {
			var r = window.frappe && frappe.get_route && frappe.get_route();
			return r ? short(r.join("/"), 200) : null;
		} catch (e) {
			return null;
		}
	}

	function context() {
		var nav = performance.getEntriesByType && performance.getEntriesByType("navigation")[0];
		return {
			path: location.pathname + location.search,
			since_load_ms: Date.now() - startedAt,
			route: routeStr(),
			routed: !!(window.frappe && frappe.router && frappe.router.current_route),
			splash_present: !!document.querySelector(".splash"),
			container_ready: !!(window.frappe && frappe.container),
			page_ready: pageReady(),
			freeze_shown: !!document.querySelector("#freeze.in, .freeze-message-container"),
			timing: nav ? {
				response_end: Math.round(nav.responseEnd),
				dom_content_loaded: Math.round(nav.domContentLoadedEventEnd),
				load: Math.round(nav.loadEventEnd),
			} : null,
			errors: errors.slice(-10),
			failed_resources: failedResources.slice(-10),
		};
	}

	function pageReady() {
		var page = window.frappe && frappe.container && frappe.container.page;
		return !!(page && page.isConnected && (page.offsetWidth || page.offsetHeight || page.getClientRects().length));
	}

	function reportUndefined(el, url) {
		if (reportedUndefined) return;
		reportedUndefined = true;
		send("undefined_url", {
			signature: "undefined_url",
			url: url,
			tag: el && el.tagName,
			element: el && el.outerHTML ? short(el.outerHTML, 800) : null,
			parent_path: el ? elementPath(el) : null,
			route: location.pathname,
		});
	}

	window.addEventListener("error", function (event) {
		var target = event.target;
		if (target && target !== window && target.nodeType === 1) {
			var url = target.currentSrc || target.src || target.href || "";
			if (typeof url !== "string") url = "";
			failedResources.push({ tag: target.tagName, url: short(url, 300) });
			if (/\/undefined$/.test(url.split("?")[0])) reportUndefined(target, url);
			return;
		}
		var item = {
			message: short(event.message, 300),
			source: short(event.filename, 200),
			line: event.lineno,
			col: event.colno,
			stack: short(event.error && event.error.stack, 1500),
			at_ms: Date.now() - startedAt,
		};
		errors.push(item);
		if (item.at_ms <= STARTUP_WINDOW_MS) {
			send("startup_error", Object.assign({ signature: item.message + "@" + item.source + ":" + item.line }, item, { path: location.pathname }));
		}
	}, true);

	window.addEventListener("unhandledrejection", function (event) {
		var reason = event.reason || {};
		var item = {
			message: short(reason.message || reason, 300),
			stack: short(reason.stack, 1500),
			at_ms: Date.now() - startedAt,
			kind: "unhandledrejection",
		};
		errors.push(item);
		// a router promise that rejects during startup leaves the page blank without any error event
		if (item.at_ms <= STARTUP_WINDOW_MS) {
			send("startup_error", Object.assign({ signature: "unhandledrejection: " + item.message }, item, { path: location.pathname }));
		}
	});

	if (window.PerformanceObserver) {
		try {
			new PerformanceObserver(function (list) {
				list.getEntries().forEach(function (entry) {
					if (reportedUndefined || !/\/undefined$/.test(String(entry.name).split("?")[0])) return;
					var match = document.querySelector('[src="undefined"], [href="undefined"], [poster="undefined"], [data="undefined"], source[src="undefined"]');
					reportUndefined(match, entry.name + " (initiator: " + entry.initiatorType + ")");
				});
			}).observe({ type: "resource", buffered: true });
		} catch (e) {}
	}

	function showRecoveryNotice() {
		if (document.getElementById("mlt-desk-recover")) return;
		var box = document.createElement("div");
		box.id = "mlt-desk-recover";
		box.setAttribute("role", "alert");
		box.style.cssText = "position:fixed;inset:0;z-index:2147483600;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:16px;" +
			"background:#12061f;color:#f6efff;font:500 18px/1.4 'Outfit','Segoe UI',system-ui,sans-serif;text-align:center;padding:24px;";
		box.innerHTML = "<div>MotleyERP didn't finish loading.</div>" +
			"<button type='button' style='font:600 16px/1 inherit;padding:14px 26px;border:0;border-radius:12px;background:#8d3fd6;color:#fff;cursor:pointer'>Reload</button>";
		box.querySelector("button").addEventListener("click", function () { location.reload(); });
		(document.body || document.documentElement).appendChild(box);
	}

	var rerouted = false;

	function checkBoot() {
		if (!document.querySelector(".splash") && pageReady()) return;
		if (document.visibilityState === "hidden") {
			document.addEventListener("visibilitychange", function retry() {
				if (document.visibilityState !== "visible") return;
				document.removeEventListener("visibilitychange", retry);
				setTimeout(checkBoot, 3000);
			});
			return;
		}

		// the desk started but the router never routed: run it once before reloading the page
		if (!rerouted && window.frappe && frappe.app && frappe.router && !frappe.router.current_route) {
			rerouted = true;
			send("stuck_boot", Object.assign(context(), { signature: "stuck_boot: never routed, rerouting" }));
			try { frappe.router.route(); } catch (e) {}
			setTimeout(checkBoot, 4000);
			return;
		}

		var details = context();
		details.signature = "stuck_boot";
		send("stuck_boot", details);

		var last = 0;
		try { last = Number(sessionStorage.getItem(RELOAD_KEY) || 0); } catch (e) {}
		if (Date.now() - last > RELOAD_GUARD_MS) {
			try { sessionStorage.setItem(RELOAD_KEY, String(Date.now())); } catch (e) {}
			setTimeout(function () { location.reload(); }, 400);
		} else {
			showRecoveryNotice();
		}
	}

	setTimeout(checkBoot, BOOT_TIMEOUT_MS);

	// ---- real-user speed samples: how long each page takes to open, how often scrolling stutters,
	// and which scripts block frames (Chrome's Long Animation Frames). Sent at most once a minute
	// to desk_health.report_perf, which writes logs/desk_perf.log. Passive and cheap: nothing here
	// runs unless the user navigates or scrolls.
	var PERF_URL = "/api/method/cannabis_management.desk_health.report_perf";
	var perf = { pages: [], scroll: {}, loaf: {} };
	var perfDirty = false;

	function routeKey() {
		var r = routeStr();
		return r ? r.split("/").slice(0, 2).join("/") : location.pathname;
	}

	function notePage(kind, route, ms) {
		perf.pages.push({ kind: kind, route: route, ms: Math.round(ms) });
		if (perf.pages.length > 60) perf.pages.shift();
		perfDirty = true;
	}

	function whenSettled(cb) {
		// after the page's own requests finish and the next frame is painted
		setTimeout(function () {
			if (window.frappe && frappe.after_ajax) frappe.after_ajax(function () { requestAnimationFrame(cb); });
			else requestAnimationFrame(cb);
		}, 30);
	}

	$(document).on("app_ready", function () {
		whenSettled(function () { notePage("load", routeKey(), performance.now()); });
		if (!(window.frappe && frappe.router && frappe.router.on)) return;
		frappe.router.on("change", function () {
			var t0 = performance.now();
			whenSettled(function () {
				var ms = performance.now() - t0;
				if (ms < 30000) notePage("open", routeKey(), ms);
			});
		});
	});

	// scroll stutter: while the user scrolls, count frames and frames that took > 50 ms (3+ dropped)
	var scrolling = false, lastScroll = 0;
	document.addEventListener("scroll", function () {
		lastScroll = performance.now();
		if (scrolling) return;
		scrolling = true;
		var route = routeKey(), prev = performance.now();
		var s = perf.scroll[route] || (perf.scroll[route] = { frames: 0, slow: 0, worst: 0 });
		requestAnimationFrame(function tick(t) {
			var gap = t - prev;
			prev = t;
			s.frames++;
			if (gap > 50) s.slow++;
			if (gap > s.worst) s.worst = Math.round(gap);
			if (t - lastScroll < 300) requestAnimationFrame(tick);
			else { scrolling = false; perfDirty = true; }
		});
	}, { capture: true, passive: true });

	try {
		new PerformanceObserver(function (list) {
			var route = routeKey();
			list.getEntries().forEach(function (e) {
				if (e.duration < 100) return;
				(e.scripts || []).slice().sort(function (a, b) { return b.duration - a.duration; }).slice(0, 2).forEach(function (sc) {
					var src = String(sc.sourceURL || "").replace(location.origin, "").split("?")[0].split("/").slice(-2).join("/");
					var key = (src || sc.invokerType || "?") + " " + (sc.sourceFunctionName || sc.invoker || "");
					var a = perf.loaf[key] || (perf.loaf[key] = { script: short(key, 200), route: route, ms: 0, layout_ms: 0, n: 0 });
					a.ms += sc.duration;
					a.layout_ms += sc.forcedStyleAndLayoutDuration || 0;
					a.n++;
				});
				perfDirty = true;
			});
		}).observe({ type: "long-animation-frame", buffered: true });
	} catch (e) {}

	function flushPerf() {
		if (!perfDirty) return;
		var loaf = Object.keys(perf.loaf).map(function (k) { return perf.loaf[k]; })
			.sort(function (a, b) { return b.ms - a.ms; }).slice(0, 15)
			.map(function (a) { return { script: a.script, route: a.route, ms: Math.round(a.ms), layout_ms: Math.round(a.layout_ms), n: a.n }; });
		var body = { pages: perf.pages, scroll: perf.scroll, loaf: loaf };
		perf = { pages: [], scroll: {}, loaf: {} };
		perfDirty = false;
		try {
			var token = (window.frappe && (frappe.csrf_token || (frappe.boot && frappe.boot.csrf_token))) || "";
			fetch(PERF_URL, {
				method: "POST",
				credentials: "same-origin",
				keepalive: true,
				headers: { "Content-Type": "application/json", "X-Frappe-CSRF-Token": token },
				body: JSON.stringify({ data: body }),
			}).catch(function () {});
		} catch (e) {}
	}
	setInterval(flushPerf, 60000);
	document.addEventListener("visibilitychange", function () {
		if (document.visibilityState === "hidden") flushPerf();
	});
})();
