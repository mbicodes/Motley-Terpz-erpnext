import frappe

LOGIN_COOKIE = "idle_login_at"

COOKIE_MAX_AGE = 200 * 60 * 60

SKIP_FIELD = "custom_skip_auto_logout"


def on_session_creation(login_manager):
	if frappe.session.user == "Guest":
		return
	frappe.local.cookie_manager.set_cookie(
		LOGIN_COOKIE, str(int(frappe.utils.now_datetime().timestamp() * 1000)), max_age=COOKIE_MAX_AGE
	)


def boot_session(bootinfo):
	"""Tells idle_logout.js whether this user is exempt from the 45-minute idle logout."""
	user = frappe.session.user
	if not user or user == "Guest" or not frappe.db.has_column("User", SKIP_FIELD):
		return
	bootinfo.skip_auto_logout = bool(frappe.db.get_value("User", user, SKIP_FIELD))


def install():
	"""after_migrate: the "Skip Auto Logout" checkbox on User (tick it to exempt someone)."""
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	create_custom_fields(
		{
			"User": [
				{
					"fieldname": SKIP_FIELD,
					"label": "Skip Auto Logout",
					"fieldtype": "Check",
					"insert_after": "enabled",
					"default": "0",
					"description": "Not logged out after 45 minutes without activity. Takes effect at the user's next login or page reload.",
					"permlevel": 1,
				}
			]
		},
		update=True,
	)
