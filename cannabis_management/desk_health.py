import hashlib
import json
import logging
import re

import frappe
from werkzeug.exceptions import NotFound

UNDEFINED_ROUTE = re.compile(r"^/app(/.*)?/undefined/?$")

REPORT_KINDS = {
	"stuck_boot": 5 * 60,
	"startup_error": 6 * 60 * 60,
	"undefined_url": 24 * 60 * 60,
}


def reject_undefined_route():
	request = getattr(frappe.local, "request", None)
	if request is None or request.method != "GET":
		return
	if UNDEFINED_ROUTE.match(request.path or ""):
		raise NotFound()


@frappe.whitelist(methods=["POST"])
def report(kind, details=None):
	if kind not in REPORT_KINDS:
		return {"logged": False}

	if isinstance(details, str):
		try:
			details = json.loads(details)
		except ValueError:
			details = {"raw": details}
	details = details if isinstance(details, dict) else {}

	signature = str(details.get("signature") or "")[:120]
	digest = hashlib.sha1(signature.encode()).hexdigest()[:12] if signature else ""
	key = f"desk_health:{kind}:{frappe.session.user}:{digest}"
	cache = frappe.cache()
	if cache.get_value(key, expires=True):
		return {"logged": False}
	cache.set_value(key, 1, expires_in_sec=REPORT_KINDS[kind])

	details["user"] = frappe.session.user
	try:
		details["user_agent"] = (frappe.get_request_header("User-Agent") or "")[:300]
	except RuntimeError:
		details["user_agent"] = None
	frappe.log_error(
		title=f"Desk health: {kind}"[:140],
		message=json.dumps(details, indent=1, default=str)[:30000],
	)
	return {"logged": True}


PERF_EVERY_SEC = 50


def _clip(value, n=120):
	return str(value or "")[:n]


@frappe.whitelist(methods=["POST"])
def report_perf(data=None):
	"""Real-user speed samples from desk_health.js (page open times, scroll stutter, scripts
	that block frames), one JSON line per batch in logs/desk_perf.log."""
	if isinstance(data, str):
		try:
			data = json.loads(data)
		except ValueError:
			return {"logged": False}
	if not isinstance(data, dict):
		return {"logged": False}

	key = f"desk_health:perf:{frappe.session.user}"
	cache = frappe.cache()
	if cache.get_value(key, expires=True):
		return {"logged": False}
	cache.set_value(key, 1, expires_in_sec=PERF_EVERY_SEC)

	pages = [
		{"route": _clip(p.get("route")), "ms": int(p.get("ms") or 0), "kind": _clip(p.get("kind"), 12)}
		for p in (data.get("pages") or [])[:60]
		if isinstance(p, dict)
	]
	scroll = {
		_clip(r): {k: int((v or {}).get(k) or 0) for k in ("frames", "slow", "worst")}
		for r, v in list((data.get("scroll") or {}).items())[:30]
		if isinstance(v, dict)
	}
	loaf = [
		{"script": _clip(s.get("script"), 200), "route": _clip(s.get("route")), "ms": int(s.get("ms") or 0),
		 "layout_ms": int(s.get("layout_ms") or 0), "n": int(s.get("n") or 0)}
		for s in (data.get("loaf") or [])[:20]
		if isinstance(s, dict)
	]
	try:
		ua = (frappe.get_request_header("User-Agent") or "")[:160]
	except RuntimeError:
		ua = ""
	line = {"ts": frappe.utils.now(), "user": frappe.session.user, "ua": ua, "pages": pages, "scroll": scroll, "loaf": loaf}
	logger = frappe.logger("desk_perf", allow_site=True, max_size=5_000_000, file_count=5)
	logger.setLevel(logging.INFO)  # Frappe loggers only record errors in production
	logger.info(json.dumps(line, default=str))
	return {"logged": True}
