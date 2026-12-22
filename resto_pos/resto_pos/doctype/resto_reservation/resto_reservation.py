import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_to_date, cint, format_datetime, get_datetime

from resto_pos.utils import notify, settings


class RestoReservation(Document):
	def validate(self):
		if cint(self.guests) < 1:
			frappe.throw(_("Enter the number of guests."))
		if not self.to_time:
			self.to_time = add_to_date(
				self.from_time, minutes=cint(settings().reservation_minutes) or 90, as_datetime=True
			)
		if get_datetime(self.to_time) <= get_datetime(self.from_time):
			frappe.throw(_("The reservation must end after it starts."))
		if self.table_no and self.status in ("Booked", "Seated"):
			self.validate_clash()

	def validate_clash(self):
		# Holding the table row makes two people booking the same slot take turns.
		frappe.db.get_value("Resto Table", self.table_no, "name", for_update=True)
		clash = frappe.db.sql(
			"""select customer_name, from_time from `tabResto Reservation`
			where table_no = %s and status in ('Booked', 'Seated') and name != %s
			and from_time < %s and to_time > %s limit 1 lock in share mode""",
			(self.table_no, self.name or "", self.to_time, self.from_time),
			as_dict=True,
		)
		if clash:
			frappe.throw(
				_("Table {0} is already reserved for {1} at {2}.").format(
					self.table_no, clash[0].customer_name, format_datetime(clash[0].from_time)
				),
				title=_("Table Taken"),
			)

	def on_update(self):
		notify("reservation")
