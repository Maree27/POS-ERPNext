import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

from resto_pos.menu import list_prices
from resto_pos.recipes import clear_cache
from resto_pos.utils import notify


class RestoMenuItem(Document):
	def validate(self):
		if flt(self.price) < 0 or (self.online_price or 0) < 0:
			frappe.throw(_("A price cannot be negative."))
		if self.is_combo:
			self.validate_combo()
		else:
			self.combo_items = []
			if not self.station:
				frappe.throw(_("Choose the kitchen station that cooks {0}.").format(self.menu_name or self.item))
		if self.bom:
			bom = frappe.db.get_value("BOM", self.bom, ["item", "docstatus"], as_dict=True)
			if bom.item != self.item or bom.docstatus != 1:
				frappe.throw(_("The recipe must be a submitted BOM of {0}.").format(self.item))

		self.warn_without_price()

	def warn_without_price(self):
		if not flt(self.price) and not list_prices([self.item]):
			frappe.msgprint(
				_("{0} has no price, so it is free. Add an Item Price to the price list of the POS Profile.").format(
					self.menu_name or self.item
				),
				indicator="orange",
				alert=True,
			)

	def validate_combo(self):
		# The dishes in a combo bring their own station, recipe and add-ons.
		self.update({"station": None, "bom": None, "addon_groups": []})
		if not self.combo_items:
			frappe.throw(_("Add the dishes of this combo."))
		if frappe.db.exists("Resto Combo Item", {"dish": self.name, "parenttype": "Resto Menu Item"}):
			frappe.throw(_("{0} is part of another combo, so it cannot be a combo itself.").format(self.menu_name))
		seen = set()
		for row in self.combo_items:
			row.slot = row.slot.strip()
			row.qty = cint(row.qty) or 1
			if row.qty < 0 or flt(row.extra_price) < 0:
				frappe.throw(_("Row {0}: quantity and extra price cannot be negative.").format(row.idx))
			if row.dish == self.item or frappe.db.get_value("Resto Menu Item", row.dish, "is_combo"):
				frappe.throw(_("Row {0}: a combo cannot contain another combo.").format(row.idx))
			if (row.slot.lower(), row.dish) in seen:
				frappe.throw(_("Row {0}: {1} is listed twice for {2}.").format(row.idx, row.dish, row.slot))
			seen.add((row.slot.lower(), row.dish))

	def on_update(self):
		clear_cache()
		notify("menu")

	def on_trash(self):
		clear_cache()
		notify("menu")
