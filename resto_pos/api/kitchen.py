import frappe
from frappe.utils import add_to_date, cint

from resto_pos import billing, kitchen, orders
from resto_pos.api.orders import tickets_to_print
from resto_pos.utils import api, business_date, day_bounds, now_datetime, parse, seconds_since

LIMIT = 200
SERVED_LIMIT = 1000


@api("view_kitchen")
def get_board(station=None):
	"""Tickets for the kitchen screen: work to do before finished food, then oldest first."""
	now = now_datetime()
	values = {"station": station, "limit": LIMIT, "active": kitchen.ACTIVE}
	where = """((k.kot_type = 'New' and k.status in %(active)s) or (k.kot_type = 'Cancel' and k.status = 'New'))"""
	if station:
		where += " and k.station = %(station)s"
	query = f"""select k.name, k.resto_order as `order`, k.kot_type, k.station, k.status, k.token, k.order_type, k.table_no, k.party, k.moved_from,
			k.sent_at, k.started_at, k.cook_time, k.ready_at, k.customer_name, k.promised_at, k.offline, o.delivery_mode,
			u.full_name as captain, o.channel, o.notes as order_notes
		from `tabResto KOT` k
		left join `tabUser` u on u.name = k.captain
		left join `tabResto Order` o on o.name = k.resto_order
		where {where} and k.status {{}} 'Ready' order by k.sent_at limit %(limit)s"""
	# Each half has a limit of its own, so a rush of new orders never hides food that is ready.
	tickets = [row for half in ("!=", "=") for row in frappe.db.sql(query.format(half), values, as_dict=True)]
	by_name = {ticket.name: ticket for ticket in tickets}
	for ticket in tickets:
		# The timer runs from the moment the kitchen accepts. Before that there is only the waiting time.
		ticket.waited = seconds_since(ticket.sent_at, now)
		ticket.age = seconds_since(ticket.started_at, now)
		# A finished ticket keeps the time it took, so its colour stops changing.
		ticket.took = (
			seconds_since(ticket.started_at or ticket.sent_at, ticket.ready_at) if ticket.ready_at else None
		)
		ticket.cook_time = cint(ticket.cook_time)
		ticket.warn, ticket.late = orders.timer_limits(ticket.station, ticket.cook_time)
		ticket.due = (
			add_to_date(ticket.started_at, seconds=ticket.cook_time).strftime("%H:%M")
			if ticket.cook_time and ticket.started_at and not ticket.ready_at
			else None
		)
		ticket.sent_at = ticket.sent_at.strftime("%H:%M")
		ticket.promised_at = ticket.promised_at.strftime("%H:%M") if ticket.promised_at else None
		ticket.pop("started_at")
		ticket.pop("ready_at")
		ticket["items"] = []
	if tickets:
		for row in frappe.get_all(
			"Resto KOT Item",
			filters={"parent": ["in", list(by_name)]},
			fields=[
				"name",
				"parent",
				"item_name",
				"qty",
				"seat",
				"notes",
				"addons",
				"combo",
				"done",
				"cancelled",
				"reject_reason",
			],
			order_by="idx asc",
		):
			by_name[row.pop("parent")]["items"].append(row)
	counts = frappe.db.sql(
		f"""select k.station, k.status, count(*) as tickets from `tabResto KOT` k
		where {where.replace(" and k.station = %(station)s", "")} and k.kot_type = 'New'
		group by k.station, k.status""",
		values,
		as_dict=True,
	)
	return {"tickets": tickets, "counts": counts}


@api("view_kitchen")
def get_served(station=None):
	"""Every order served today, and since the shift opened when that was earlier. The latest comes first."""
	start = day_bounds(business_date(), business_date())[0]
	shift = billing.open_shift_name()
	if shift:
		start = min(start, frappe.db.get_value("Resto Shift", shift, "opened_at"))
	where = "k.kot_type = 'New' and k.status = 'Served' and k.served_at >= %(start)s"
	if station:
		where += " and k.station = %(station)s"
	values = {"start": start, "station": station}
	tickets = frappe.db.sql(
		f"""select k.name, k.resto_order as `order`, k.station, k.token, k.order_type, k.table_no, k.party, k.customer_name,
			k.sent_at, k.started_at, k.ready_at, k.served_at, k.cook_time, u.full_name as captain, o.channel, o.delivery_mode
		from `tabResto KOT` k
		left join `tabUser` u on u.name = k.captain
		left join `tabResto Order` o on o.name = k.resto_order
		where {where} order by k.served_at desc limit {SERVED_LIMIT}""",
		values,
		as_dict=True,
	)
	dishes = {}
	for row in frappe.get_all(
		"Resto KOT Item",
		filters={"parent": ["in", [ticket.name for ticket in tickets] or [""]], "cancelled": 0},
		fields=["parent", "item_name", "qty", "seat", "notes", "addons"],
		order_by="idx asc",
	):
		dishes.setdefault(row.pop("parent"), []).append(row)
	served = {}
	for ticket in tickets:
		card = served.setdefault(
			ticket.order,
			{
				**{
					field: ticket[field]
					for field in (
						"order",
						"token",
						"order_type",
						"table_no",
						"party",
						"customer_name",
						"captain",
						"channel",
						"delivery_mode",
					)
				},
				"served_at": str(ticket.served_at)[:16],
				"parts": [],
			},
		)
		warn, late = orders.timer_limits(ticket.station, ticket.cook_time)
		card["parts"].append(
			{
				"name": ticket.name,
				"station": ticket.station,
				"sent_at": ticket.sent_at.strftime("%H:%M"),
				"served_at": ticket.served_at.strftime("%H:%M"),
				"took": seconds_since(
					ticket.started_at or ticket.sent_at, ticket.ready_at or ticket.served_at
				),
				"warn": warn,
				"late": late,
				"items": dishes.get(ticket.name, []),
			}
		)
	return {"orders": list(served.values()), "more": len(tickets) == SERVED_LIMIT}


@api("run_kitchen", write=True)
def set_status(ticket, status):
	return {"status": kitchen.set_status(ticket, status).status}


@api("run_kitchen", write=True)
def reject(ticket, reason, lines=None, sold_out=0):
	return {"status": kitchen.reject(ticket, parse(lines, []), reason, cint(sold_out)).status}


@api("serve", write=True)
def serve_ticket(ticket):
	return {"status": kitchen.set_status(ticket, "Served").status}


@api("run_kitchen", write=True)
def mark_line(ticket, line, done=1):
	document = kitchen.mark_line(ticket, line, cint(done))
	if document.status == "New" and cint(done):
		# Work has begun, so the ticket counts as accepted.
		document = kitchen.set_status(ticket, "Preparing")
	if document.status == "Preparing" and all(row.done or row.cancelled for row in document.items):
		document = kitchen.set_status(ticket, "Ready")
	return {"status": document.status}


@api("view_kitchen", write=True)
def print_tickets(tickets):
	return tickets_to_print(parse(tickets, []))
