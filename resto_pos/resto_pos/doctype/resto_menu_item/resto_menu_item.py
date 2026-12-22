import frappe
from frappe import _
from frappe.model.document import Document

from resto_pos.recipes import clear_cache
from resto_pos.utils import notify


class RestoMenuItem(Document):
	def validate(self):
		if self.price < 0 or (self.online_price or 0) < 0:
			frappe.throw(_("A price cannot be negative."))
		if self.bom:
			bom = frappe.db.get_value("BOM", self.bom, ["item", "docstatus"], as_dict=True)
			if bom.item != self.item or bom.docstatus != 1:
				frappe.throw(_("The recipe must be a submitted BOM of {0}.").format(self.item))

	def on_update(self):
		clear_cache()
		notify("menu")

	def on_trash(self):
		clear_cache()
		notify("menu")
