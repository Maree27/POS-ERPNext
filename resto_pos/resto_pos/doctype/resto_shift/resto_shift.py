from frappe.model.document import Document

from resto_pos.utils import next_name


class RestoShift(Document):
	def autoname(self):
		self.name = next_name(self.doctype)
