import frappe
from frappe.model.document import Document


class CannabisManagementSettings(Document):
	def on_update(self):
		apply_period_lock(self)


def apply_period_lock(doc):
	"""One switch for the 2025 lock: sets or clears ERPNext's own freeze dates
	(Accounts Settings acc_frozen_upto + Stock Settings stock_frozen_upto)."""
	upto = doc.freeze_upto if doc.freeze_2025_transactions else None
	for dt, field in (("Accounts Settings", "acc_frozen_upto"), ("Stock Settings", "stock_frozen_upto")):
		if str(frappe.db.get_single_value(dt, field) or "") != str(upto or ""):
			frappe.db.set_single_value(dt, field, upto)
		frappe.clear_document_cache(dt, dt)
