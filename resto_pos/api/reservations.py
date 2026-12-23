import frappe
from frappe import _
from frappe.utils import add_to_date, cint, get_datetime, getdate

from resto_pos.utils import api, settings

FIELDS = ["name", "customer_name", "phone", "guests", "table_no", "from_time", "to_time", "status", "notes"]


@api("reserve")
def get_day(date):
	day = getdate(date)
	rows = frappe.get_all(
		"Resto Reservation",
		filters=[["from_time", ">=", day], ["from_time", "<", add_to_date(day, days=1)]],
		fields=FIELDS,
		order_by="from_time asc",
	)
	for row in rows:
		row.from_time, row.to_time = str(row.from_time)[:16], str(row.to_time)[:16]
	return rows


@api("reserve")
def get_book(date):
	"""The bookings of a day and the tables to show them against."""
	tables = frappe.get_all(
		"Resto Table", filters={"disabled": 0}, fields=["name", "floor", "seats"], order_by="name asc"
	)
	return {"bookings": get_day(date), "tables": tables}


@api("reserve")
def free_tables(from_time, minutes=None, guests=1, exclude=None):
	"""Tables that are not booked in the slot, best fit first."""
	start = get_datetime(from_time)
	end = add_to_date(start, minutes=cint(minutes) or cint(settings().reservation_minutes) or 90, as_datetime=True)
	return frappe.db.sql(
		"""select t.name, t.floor, t.seats, t.shape, t.seats >= %(guests)s as fits from `tabResto Table` t
		where t.disabled = 0 and not exists (
			select 1 from `tabResto Reservation` r where r.table_no = t.name and r.status in ('Booked', 'Seated')
			and r.name != %(exclude)s and r.from_time < %(end)s and r.to_time > %(start)s
		)
		order by fits desc, abs(t.seats - %(guests)s), t.name""",
		{"start": start, "end": end, "guests": cint(guests), "exclude": exclude or ""},
		as_dict=True,
	)


@api("reserve", write=True)
def save(details):
	details = frappe.parse_json(details)
	if details.get("name"):
		doc = frappe.get_doc("Resto Reservation", details["name"], for_update=True)
		if doc.status != "Booked":
			frappe.throw(_("This reservation is already {0}.").format(doc.status))
	else:
		doc = frappe.new_doc("Resto Reservation")
	minutes = cint(details.get("minutes")) or cint(settings().reservation_minutes) or 90
	start = get_datetime(details["from_time"])
	doc.update(
		{
			"customer_name": details.get("customer_name"),
			"phone": details.get("phone"),
			"guests": cint(details.get("guests")),
			"table_no": details.get("table_no") or None,
			"from_time": start,
			"to_time": add_to_date(start, minutes=minutes, as_datetime=True),
			"notes": details.get("notes"),
		}
	)
	doc.flags.ignore_permissions = True
	doc.save()
	return doc.name


@api("reserve", write=True)
def set_status(name, status):
	if status not in ("Cancelled", "No Show", "Booked"):
		frappe.throw(_("Choose a valid status."))
	doc = frappe.get_doc("Resto Reservation", name, for_update=True)
	if doc.status in ("Seated", "Completed"):
		frappe.throw(_("This reservation is already {0}.").format(doc.status))
	doc.status = status
	doc.flags.ignore_permissions = True
	doc.save()
