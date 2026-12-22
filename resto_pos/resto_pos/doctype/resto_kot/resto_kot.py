from frappe.model.document import Document

from resto_pos.utils import next_name


class RestoKOT(Document):
	def autoname(self):
		self.name = next_name(self.doctype)
