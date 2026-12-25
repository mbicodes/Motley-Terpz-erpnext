"""Public live menu at /live-menu.

Reads the storefront feeds in cannabis_management.api.inventory from the
browser, so it shows exactly what the Shopify "Inventory" pages show, and
refreshes itself every minute. No login needed.
"""

from frappe import _

from cannabis_management.api.inventory import CATEGORIES


def get_context(context):
	context.no_cache = 1
	context.title = _("Live Menu")
	context.hide_login = 1  # public customer page: no Login link in the navbar
	context.categories = [{"key": key, "title": cfg["title"]} for key, cfg in CATEGORIES.items()]
	return context
