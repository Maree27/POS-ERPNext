import frappe
from frappe import _
from frappe.utils import add_to_date, cint, flt

from resto_pos import billing, orders
from resto_pos.api.orders import merge_orders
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
			"split_into",
		],
		order_by="name asc",
	)
	open_orders = frappe.db.sql(
		"""select o.name, o.token, o.table_no, o.party, o.guests, o.status, o.payment_status, o.total,
			o.order_type, o.discount_type, o.discount_value, o.item_discount, o.delivery_charge,
			o.customer_name, o.opened_at, o.alert, o.home_table, u.full_name as captain,
			(select min(k.started_at) from `tabResto KOT` k where k.resto_order = o.name
				and k.kot_type = 'New' and k.status = 'Preparing') as waiting_since
		from `tabResto Order` o left join `tabUser` u on u.name = o.captain
		where o.status in %(open)s and o.order_type = 'Dine In' order by o.party""",
		{"open": orders.OPEN},
		as_dict=True,
	)
	by_table = {}
	for order in billing.show_payable(open_orders):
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
	"""Move a whole party to another table. With `share` it may be one that already has guests."""
	document = orders.load(order)
	if document.order_type != "Dine In":
		frappe.throw(_("Only dine in orders have a table."))
	old = document.table_no
	document.home_table = None
	orders.take_seat(document, table, share=cint(share))
	if document.table_no == old:
		frappe.throw(_("They already sit at table {0}.").format(old))
	if not orders.open_parties(old, exclude=document.name):
		orders.release_table(old, dirty=True)
	orders.save(document, kind="floor")
	orders.relabel_tickets(document)
	frappe.db.set_value(
		"Resto Reservation", {"resto_order": document.name, "status": "Seated"}, "table_no", document.table_no
	)
	return {"table": document.table_no}


@api("move_order", write=True)
def join_tables(table, others, one_bill=0):
	"""Push tables together for one large group. Tables with guests bring their orders along.

	With `one_bill` everything at the joined tables becomes one order. Otherwise each party keeps
	its own order and goes back to its own table when the tables are pulled apart.
	"""
	others = sorted({name for name in parse(others, []) if name != table})
	if not others:
		frappe.throw(_("Choose the tables to join."))
	# Orders are always locked before tables, the same way round as when an order is closed.
	names = frappe.get_all(
		"Resto Order", {"table_no": ["in", (table, *others)], "status": ["in", orders.OPEN]}, pluck="name"
	)
	documents = [orders.load(name) for name in sorted(names)]
	rows = {
		row.name: row
		for row in frappe.db.sql(
			"""select name, joined_to, needs_cleaning, disabled from `tabResto Table`
			where name in %s order by name for update""",
			[(table, *others)],
			as_dict=True,
		)
	}
	if table not in rows or rows[table].joined_to:
		frappe.throw(_("Choose the main table first."))
	for name in (table, *others):
		row = rows.get(name)
		if not row or row.disabled or row.needs_cleaning or (name != table and row.joined_to):
			frappe.throw(_("Table {0} is not ready to join.").format(name))
	arrived = frappe.get_all(
		"Resto Order", {"table_no": ["in", (table, *others)], "status": ["in", orders.OPEN]}, pluck="name"
	)
	if set(arrived) != set(names):
		frappe.throw(_("An order just started at one of these tables. Try again."))

	taken = {document.party for document in documents if document.table_no == table}
	for document in documents:
		if document.table_no == table:
			continue
		document.home_table = document.home_table or document.table_no
		document.table_no = table
		document.party = next(letter for letter in orders.party_letters() if letter not in taken)
		taken.add(document.party)
		orders.save(document, kind="floor")
		orders.relabel_tickets(document)
	frappe.db.sql(
		"""update `tabResto Table` set joined_to = %(table)s, split_into = 0
		where name in %(others)s or joined_to in %(others)s""",
		{"table": table, "others": tuple(others)},
	)
	result = None
	if cint(one_bill) and len(documents) > 1:
		first, *rest = sorted(documents, key=lambda document: (document.home_table is not None, document.party))
		if any(flt(row.billed_qty) for document in rest for row in document.items):
			frappe.throw(_("One of these orders has payments. Join the tables with separate bills."))
		for document in rest:
			merge_orders(document.name, first.name)
		result = first.name
	notify("floor", table=table)
	return {"order": result}


@api("move_order", write=True)
def separate_tables(table, names=None):
	"""Pull joined tables apart again. A party that came from another table goes back to it."""
	joined = frappe.get_all("Resto Table", {"joined_to": table}, pluck="name")
	names = [name for name in parse(names, []) or joined if name in joined]
	returning = frappe.get_all(
		"Resto Order", {"table_no": table, "home_table": ["in", names or [""]], "status": ["in", orders.OPEN]}, pluck="name"
	)
	documents = [orders.load(name) for name in sorted(returning)]
	if names:
		frappe.db.sql("update `tabResto Table` set joined_to = null where name in %s", [tuple(names)])
	for document in documents:
		home = document.home_table
		document.home_table = None
		orders.take_seat(document, home, share=True)
		orders.save(document, kind="floor")
		orders.relabel_tickets(document)
	notify("floor", table=table)


@api("move_order", write=True)
def split_table(table, parts=2):
	"""Divide one table so that two or more parties can sit at it, each with their own order."""
	parts = cint(parts)
	if parts and not 2 <= parts <= 4:
		frappe.throw(_("A table can be split into two, three or four."))
	row = frappe.db.get_value(
		"Resto Table", table, ["joined_to", "needs_cleaning", "seats"], as_dict=True, for_update=True
	)
	if not row or row.joined_to:
		frappe.throw(_("Pull the joined tables apart first."))
	if row.needs_cleaning and parts:
		frappe.throw(_("Table {0} needs cleaning first.").format(table))
	if len(orders.open_parties(table)) > max(parts, 1):
		frappe.throw(_("{0} parties are sitting here. Close or merge their orders first.").format(len(orders.open_parties(table))))
	frappe.db.set_value("Resto Table", table, "split_into", parts)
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
