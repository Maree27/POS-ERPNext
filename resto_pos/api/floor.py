import frappe
from frappe import _
from frappe.utils import add_to_date, cint

from resto_pos import orders
from resto_pos.utils import api, notify, now_datetime, parse, seconds_since, settings


@api("view_floor")
def get_floor():
	"""Tables with their open orders and next reservation."""
	now = now_datetime()
	tables = frappe.get_all(
		"Resto Table",
		filters={"disabled": 0},
		fields=[
			"name",
			"floor",
			"shape",
			"seats",
			"pos_x",
			"pos_y",
			"width",
			"height",
			"needs_cleaning",
			"joined_to",
		],
		order_by="name asc",
	)
	open_orders = frappe.db.sql(
		"""select o.name, o.token, o.table_no, o.party, o.guests, o.status, o.payment_status, o.total,
			o.customer_name, o.opened_at, u.full_name as captain,
			(select min(k.sent_at) from `tabResto KOT` k where k.resto_order = o.name
				and k.kot_type = 'New' and k.status in ('New', 'Preparing')) as waiting_since
		from `tabResto Order` o left join `tabUser` u on u.name = o.captain
		where o.status in %(open)s and o.order_type = 'Dine In' order by o.party""",
		{"open": orders.OPEN},
		as_dict=True,
	)
	by_table = {}
	for order in open_orders:
		order.open_seconds = seconds_since(order.pop("opened_at"), now)
		order.waiting_seconds = seconds_since(order.pop("waiting_since"), now)
		by_table.setdefault(order.table_no, []).append(order)

	hold = cint(settings().hold_minutes)
	booked = {}
	for row in frappe.db.sql(
		"""select name, table_no, customer_name, guests, from_time, phone from `tabResto Reservation`
		where status = 'Booked' and table_no is not null and from_time <= %s and to_time > %s
		order by from_time""",
		(add_to_date(now, hours=12, as_datetime=True), now),
		as_dict=True,
	):
		row.minutes = int((row.from_time - now).total_seconds() // 60)
		row.holding = row.minutes <= hold
		booked.setdefault(row.table_no, row)
	for table in tables:
		table.orders = by_table.get(table.name, [])
		table.reservation = booked.get(table.name)
	return {"tables": tables}


@api("view_floor", write=True)
def clean_table(table):
	frappe.db.set_value("Resto Table", table, "needs_cleaning", 0)
	notify("floor", table=table)


@api("move_order", write=True)
def move_order(order, table, share=0):
	"""Move a whole party to another table."""
	document = orders.load(order)
	if document.order_type != "Dine In":
		frappe.throw(_("Only dine in orders have a table."))
	old = document.table_no
	orders.take_seat(document, table, share=cint(share))
	if not orders.open_parties(old, exclude=document.name):
		orders.release_table(old, dirty=True)
	orders.save(document, kind="floor")
	orders.relabel_tickets(document)
	return {"table": document.table_no}


@api("move_order", write=True)
def join_tables(table, others):
	"""Push free tables together with `table` for a large party."""
	others = [name for name in parse(others, []) if name != table]
	rows = {
		row.name: row
		for row in frappe.db.sql(
			"""select name, joined_to, needs_cleaning from `tabResto Table`
			where name in %s order by name for update""",
			[(table, *others)],
			as_dict=True,
		)
	}
	if table not in rows or rows[table].joined_to:
		frappe.throw(_("Choose the main table first."))
	for name in others:
		row = rows.get(name)
		if (
			not row
			or row.joined_to
			or row.needs_cleaning
			or orders.open_parties(name)
			or frappe.db.exists("Resto Table", {"joined_to": name})
		):
			frappe.throw(_("Table {0} is not free to join.").format(name))
		frappe.db.set_value("Resto Table", name, "joined_to", table)
	notify("floor", table=table)


@api("move_order", write=True)
def separate_tables(table):
	"""Pull joined tables apart again."""
	frappe.db.sql("update `tabResto Table` set joined_to = null where joined_to = %s or name = %s", (table, table))
	notify("floor", table=table)


@api("edit_layout", write=True)
def save_layout(tables, removed=None):
	"""Save the floor plan editor."""
	for row in parse(tables, []):
		name = (row.get("name") or "").strip()
		if row.get("is_new") and frappe.db.get_value("Resto Table", name, "disabled"):
			# A removed table comes back under its old name.
			doc = frappe.get_doc("Resto Table", name)
			doc.disabled = 0
		elif row.get("is_new"):
			doc = frappe.new_doc("Resto Table")
			doc.table_name = name
		else:
			doc = frappe.get_doc("Resto Table", row["name"])
		doc.update(
			{
				"floor": row["floor"],
				"shape": row["shape"],
				"seats": cint(row["seats"]),
				"pos_x": max(0, cint(row["pos_x"])),
				"pos_y": max(0, cint(row["pos_y"])),
				"width": min(400, max(64, cint(row["width"]))),
				"height": min(400, max(64, cint(row["height"]))),
			}
		)
		doc.save()
	for name in parse(removed, []):
		if frappe.db.exists("Resto Table", {"joined_to": name}):
			frappe.throw(_("Table {0} is joined to another table.").format(name))
		# Closed orders keep the table name, so the table is retired and not deleted.
		if orders.open_parties(name):
			frappe.throw(_("Table {0} has an open order.").format(name))
		frappe.db.set_value("Resto Table", name, "disabled", 1)
	notify("floor")


@api("edit_layout", write=True)
def add_floor(name):
	doc = frappe.new_doc("Resto Floor")
	doc.floor_name = name.strip()
	doc.sort_order = frappe.db.count("Resto Floor")
	doc.insert()
	return doc.name
