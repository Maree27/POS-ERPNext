import frappe
from frappe import _
from frappe.model.document import Document

from resto_pos.utils import notify


class RestoTable(Document):
	def validate(self):
		if self.seats < 1:
			frappe.throw(_("A table needs at least one seat."))

	def on_update(self):
		notify("floor")

	def on_trash(self):
		from resto_pos.orders import OPEN

		if frappe.db.exists("Resto Order", {"table_no": self.name, "status": ["in", OPEN]}):
			frappe.throw(_("Table {0} has an open order.").format(self.name))
		notify("floor")
