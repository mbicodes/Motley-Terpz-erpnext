"""Work Hub hook registrations, merged into hooks.py (appends, never replaces)."""

M = "cannabis_management.work_management"

DOC_EVENTS = {
	"Task": {
		"before_validate": [f"{M}.task_hooks.task_before_validate"],
		"on_update": [f"{M}.task_hooks.task_on_update"],
		"on_trash": [f"{M}.task_hooks.task_on_trash"],
	},
	"ToDo": {
		"before_insert": [f"{M}.task_hooks.todo_before_insert"],
		"after_insert": [f"{M}.task_hooks.todo_after_insert"],
	},
	"Comment": {
		"after_insert": [f"{M}.task_hooks.comment_after_insert"],
	},
	"User": {
		"before_insert": [f"{M}.task_hooks.user_before_insert"],
		"on_update": [f"{M}.task_hooks.user_on_update"],
	},
}

PERMISSION_QUERY_CONDITIONS = {
	"Task": f"{M}.permissions.task_query",
	"Work Space": f"{M}.permissions.space_query",
	"Work Folder": f"{M}.permissions.folder_query",
	"Work List": f"{M}.permissions.list_query",
	"Work Time Log": f"{M}.permissions.time_log_query",
}

HAS_PERMISSION = {
	"Task": f"{M}.permissions.task_has_permission",
	"Work Space": f"{M}.permissions.space_has_permission",
	"Work Folder": f"{M}.permissions.folder_has_permission",
	"Work List": f"{M}.permissions.list_has_permission",
	"Work Time Log": f"{M}.permissions.time_log_has_permission",
}

SCHEDULER = {
	"hourly": [f"{M}.jobs.stop_stale_timers"],
	"cron": {"0 7 * * *": [f"{M}.jobs.send_overdue_digest"]},
}


def _merge(target, key, handlers):
	existing = target.get(key, [])
	if isinstance(existing, str):
		existing = [existing]
	target[key] = list(existing) + [h for h in handlers if h not in existing]


def extend(doc_events, permission_query_conditions, has_permission, scheduler_events, after_migrate,
		boot_session=None):
	for doctype, events in DOC_EVENTS.items():
		target = doc_events.setdefault(doctype, {})
		for event, handlers in events.items():
			_merge(target, event, handlers)
	for doctype, method in PERMISSION_QUERY_CONDITIONS.items():
		permission_query_conditions.setdefault(doctype, method)
	for doctype, method in HAS_PERMISSION.items():
		has_permission.setdefault(doctype, method)
	_merge(scheduler_events, "hourly", SCHEDULER["hourly"])
	cron = scheduler_events.setdefault("cron", {})
	for spec, handlers in SCHEDULER["cron"].items():
		_merge(cron, spec, handlers)
	if f"{M}.install.install" not in after_migrate:
		after_migrate.append(f"{M}.install.install")
	if boot_session is not None and f"{M}.access.boot_session" not in boot_session:
		boot_session.append(f"{M}.access.boot_session")
