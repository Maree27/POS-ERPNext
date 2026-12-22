"""Kitchen tickets moving from New to Served."""

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from resto_pos import orders
from resto_pos.utils import lock, notify

NEXT = {"New": "Preparing", "Preparing": "Ready", "Ready": "Served"}
BACK = {"Preparing": "New", "Ready": "Preparing"}
ACTIVE = ("New", "Preparing", "Ready")


def set_status(ticket_name, status):
	"""Move one ticket. Repeating a tap that already worked does nothing."""
	parents = sorted(
		frappe.get_all("Resto Order Item", {"kot": ticket_name}, pluck="parent", distinct=True)
	)
	# Orders are always locked before tickets, the same way round as in resto_pos.orders.
	documents = [lock("Resto Order", name) for name in parents]
	ticket = lock("Resto KOT", ticket_name)

	if ticket.kot_type == "Cancel":
		ticket.status = "Acknowledged"
		return save_ticket(ticket)
	if ticket.status == status:
		return ticket
	if status not in (NEXT.get(ticket.status), BACK.get(ticket.status), "Ready", "Served"):
		frappe.throw(_("This ticket cannot go from {0} to {1}.").format(ticket.status, status))
	if ticket.status not in ACTIVE:
		frappe.throw(_("This ticket is already closed."))

	now = now_datetime()
	ticket.status = status
	if status == "New":
		ticket.started_at = None
	if status == "Preparing":
		ticket.started_at = ticket.started_at or now
		ticket.ready_at = None
	if status in ("Ready", "Served"):
		ticket.started_at = ticket.started_at or now
		ticket.ready_at = ticket.ready_at or now
	if status == "Served":
		ticket.served_at = now
	save_ticket(ticket)

	row_status = "Sent" if status == "New" else status
	for order in documents:
		if order.status not in orders.OPEN:
			continue
		for row in order.items:
			if row.kot == ticket.name and row.kitchen_status != "Cancelled":
				row.kitchen_status = row_status
		orders.save(order, kind="order")
	if status == "Ready":
		notify(
			"ready",
			token=ticket.token,
			table=ticket.table_no,
			party=ticket.party,
			order_type=ticket.order_type,
			captain=ticket.captain,
			station=ticket.station,
		)
	return ticket


def save_ticket(ticket):
	ticket.flags.ignore_permissions = True
	ticket.save()
	notify("kitchen", kot=ticket.name)
	return ticket


def mark_line(ticket_name, line, done):
	"""Tick one dish on a ticket. Ticking the last one makes the ticket ready."""
	ticket = lock("Resto KOT", ticket_name)
	if ticket.status not in ("New", "Preparing"):
		return ticket
	for row in ticket.items:
		if row.name == line:
			row.done = cint(done)
	save_ticket(ticket)
	return ticket


def serve_order(name):
	"""Mark every ready dish of an order as served."""
	order = orders.load(name)
	tickets = {row.kot for row in order.items if row.kitchen_status == "Ready" and row.kot}
	if not tickets:
		frappe.throw(_("Nothing on this order is ready yet."))
	for row in order.items:
		if row.kot in tickets and row.kitchen_status == "Ready":
			row.kitchen_status = "Served"
	orders.save(order)
	close_tickets(tickets)
	return order


def close_tickets(names):
	"""Close ready tickets whose dishes have all left the kitchen."""
	if names:
		frappe.db.sql(
			"""update `tabResto KOT` k set k.status = 'Served', k.served_at = %s, k.modified = %s
			where k.name in %s and k.status = 'Ready' and not exists (
				select 1 from `tabResto Order Item` i where i.kot = k.name and i.kitchen_status = 'Ready'
			)""",
			(now_datetime(), now_datetime(), tuple(names)),
		)
		notify("kitchen")
