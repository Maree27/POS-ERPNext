import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

from resto_pos.recipes import clear_cache
from resto_pos.utils import notify


class RestoAddonGroup(Document):
	def validate(self):
		if cint(self.max_select) and cint(self.min_select) > cint(self.max_select):
			frappe.throw(_("The least number of choices is higher than the most."))
		names = set()
		for row in self.addons:
			key = row.addon_name.strip().lower()
			if key in names:
				frappe.throw(_("{0} is listed twice.").format(row.addon_name))
			names.add(key)
			if flt(row.price) < 0 or flt(row.online_price) < 0:
				frappe.throw(_("A price cannot be negative."))
			if row.item and flt(row.qty) <= 0:
				frappe.throw(_("Row {0}: enter how much {1} one portion uses.").format(row.idx, row.item))

	def on_update(self):
		clear_cache()
		notify("menu")

	def on_trash(self):
		clear_cache()
		notify("menu")
