from frappe.model.document import Document

from resto_pos.utils import notify


class RestoKitchenStation(Document):
	def on_update(self):
		notify("menu")
