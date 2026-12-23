import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

from resto_pos.recipes import clear_cache
from resto_pos.utils import notify


class RestoSettings(Document):
	def validate(self):
		if cint(self.warn_minutes) < 1 or cint(self.late_minutes) <= cint(self.warn_minutes):
			frappe.throw(_("The red time must be later than the yellow time, and both must be above zero."))
		if flt(self.service_charge_percent) and not self.service_charge_account:
			frappe.throw(_("Choose a Service Charge Account."))
		if self.pos_profile:
			self.validate_profile()

	def validate_profile(self):
		profile = frappe.get_doc("POS Profile", self.pos_profile)
		if profile.disabled:
			frappe.throw(_("POS Profile {0} is disabled.").format(profile.name))
		missing = [
			_(label)
			for field, label in (("customer", "Customer"), ("warehouse", "Warehouse"))
			if not profile.get(field)
		]
		if missing:
			frappe.throw(_("POS Profile {0} needs: {1}").format(profile.name, ", ".join(missing)))
		if profile.taxes_and_charges:
			from resto_pos.billing import tax_rows

			tax_rows(profile)

	def on_update(self):
		clear_cache()
		notify("menu")
