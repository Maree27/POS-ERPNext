import frappe
from frappe.utils import cint

from resto_pos import kitchen
from resto_pos.api.orders import tickets_to_print
from resto_pos.utils import api, now_datetime, parse, seconds_since

LIMIT = 200


@api("view_kitchen")
def get_board(station=None):
	"""Tickets for the kitchen screen: work to do before finished food, then oldest first."""
	now = now_datetime()
	values = {"station": station, "limit": LIMIT, "active": kitchen.ACTIVE}
	where = """((k.kot_type = 'New' and k.status in %(active)s) or (k.kot_type = 'Cancel' and k.status = 'New'))"""
	if station:
		where += " and k.station = %(station)s"
	tickets = frappe.db.sql(
		f"""select k.name, k.resto_order as `order`, k.kot_type, k.station, k.status, k.token, k.order_type, k.table_no, k.party, k.moved_from,
			k.sent_at, k.started_at, k.ready_at, k.customer_name, k.promised_at, k.offline, o.delivery_mode,
			u.full_name as captain, o.channel, o.notes as order_notes
		from `tabResto KOT` k
		left join `tabUser` u on u.name = k.captain
		left join `tabResto Order` o on o.name = k.resto_order
		where {where} order by k.status = 'Ready', k.sent_at limit %(limit)s""",
		values,
		as_dict=True,
	)
	by_name = {ticket.name: ticket for ticket in tickets}
	for ticket in tickets:
		# The timer runs from the moment the kitchen accepts. Before that there is only the waiting time.
		ticket.waited = seconds_since(ticket.sent_at, now)
		ticket.age = seconds_since(ticket.started_at, now)
		# A finished ticket keeps the time it took, so its colour stops changing.
		ticket.took = seconds_since(ticket.started_at or ticket.sent_at, ticket.ready_at) if ticket.ready_at else None
		ticket.sent_at = ticket.sent_at.strftime("%H:%M")
		ticket.promised_at = ticket.promised_at.strftime("%H:%M") if ticket.promised_at else None
		ticket.pop("started_at")
		ticket.pop("ready_at")
		ticket["items"] = []
	if tickets:
		for row in frappe.get_all(
			"Resto KOT Item",
			filters={"parent": ["in", list(by_name)]},
			fields=["name", "parent", "item_name", "qty", "seat", "notes", "addons", "combo", "done", "cancelled", "reject_reason"],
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
