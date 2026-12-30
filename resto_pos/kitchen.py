"""Kitchen tickets moving from New to Served."""

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, now_datetime

from resto_pos import orders
from resto_pos.menu import set_available
from resto_pos.utils import lock, notify, settings

NEXT = {"New": "Preparing", "Preparing": "Ready", "Ready": "Served"}
BACK = {"Preparing": "New", "Ready": "Preparing"}
ACTIVE = ("New", "Preparing", "Ready")


def orders_of(ticket_name):
	return sorted(frappe.get_all("Resto Order Item", {"kot": ticket_name}, pluck="parent", distinct=True))


def lock_ticket(ticket_name):
	"""The orders behind a ticket, then the ticket: always locked this way round, as in resto_pos.orders."""
	names = orders_of(ticket_name)
	documents = [lock("Resto Order", name) for name in names]
	ticket = lock("Resto KOT", ticket_name)
	if set(orders_of(ticket_name)) - set(names):
		# The guests moved to another order while this was waiting for the lock.
		frappe.throw(_("This changed on another device. Refresh and try again."))
	return documents, ticket


def set_status(ticket_name, status):
	"""Move one ticket. Repeating a tap that already worked does nothing."""
	documents, ticket = lock_ticket(ticket_name)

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
	on_accept = settings().deduct_on == "Kitchen Accepts"
	for order in documents:
		if order.status not in orders.OPEN:
			continue
		rows = [row for row in order.items if row.kot == ticket.name and row.kitchen_status != "Cancelled"]
		for row in rows:
			row.kitchen_status = row_status
		if on_accept and status == "New":
			orders.return_ingredients(order, rows)
		elif on_accept:
			orders.take_ingredients(order, rows)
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


def reject(ticket_name, lines, reason, sold_out=False):
	"""The kitchen turns down a whole ticket or some of its dishes, and says why.

	The dishes come off the order, their ingredients go back, and the captain sees the reason until
	someone confirms it. `lines` are rows of the ticket; empty means all of them.
	"""
	reason = cstr(reason).strip()[:140]
	if not reason:
		frappe.throw(_("Write why, so the captain can tell the guest."))
	documents, ticket = lock_ticket(ticket_name)
	if ticket.kot_type != "New" or ticket.status not in ("New", "Preparing"):
		frappe.throw(_("Only a new or cooking ticket can be rejected."))
	turned_down = [line for line in ticket.items if not line.cancelled and (not lines or line.name in lines)]
	if not turned_down:
		frappe.throw(_("Choose the dishes to reject."))

	wanted = [[line, flt(line.qty)] for line in turned_down]
	names = {}
	for order in documents:
		if order.status not in orders.OPEN:
			continue
		picks = rows_for(order, ticket.name, wanted)
		if not picks:
			continue
		for row, qty in picks:
			names[row.item_name] = names.get(row.item_name, 0) + qty
		paid = any(flt(row.billed_qty) for row, _qty in picks)
		orders.cancel_rows(
			order,
			[{"row": row.name, "qty": qty} for row, qty in picks],
			reason,
			keep_served=True,
			include_paid=True,
			rejected_kot=ticket.name,
		)
		dishes = ", ".join(f"{cint(qty)}× {row.item_name}" for row, qty in picks)
		alert = _("Kitchen rejected {0}: {1}").format(dishes, reason)
		if paid:
			alert += " " + _("Already paid: refund the bill, then bill the other dishes again.")
		order.alert = "\n".join(filter(None, (order.alert, alert)))[:1000]
		orders.save(order)

	ticket.reload()
	ticket.update({"reject_reason": reason, "rejected_by": frappe.session.user, "rejected_at": now_datetime()})
	if ticket.status == "Cancelled":
		ticket.status = "Rejected"
	save_ticket(ticket)
	if sold_out:
		for item in {line.item for line in turned_down}:
			set_available(item, 0)
		notify("menu")
	notify(
		"rejected",
		token=ticket.token,
		table=ticket.table_no,
		station=ticket.station,
		reason=reason,
		dishes=", ".join(f"{cint(qty)}× {name}" for name, qty in names.items()),
	)
	return ticket


def rows_for(order, ticket_name, wanted):
	"""[(order row, quantity)] behind some ticket lines. A combo is always turned down as a whole."""
	combos = {row.combo_key: row for row in order.items if row.is_combo}
	names = {key: row.item_name for key, row in combos.items()}
	picks = {}
	spare = {row.name: flt(row.qty) for row in order.items}
	for need in wanted:
		line, left = need
		# Two guests may have the same dish on one ticket, so the closest row goes first.
		for row in sorted(order.items, key=lambda row: (row.seat != line.seat, row.qty != line.qty, row.idx)):
			if left <= 0:
				break
			if row.kot != ticket_name or row.kitchen_status not in orders.COOKING:
				continue
			if spare[row.name] <= 0 or not orders.same_dish(line, row, names):
				continue
			target = combos[row.combo_key] if row.is_part else row
			taken = min(spare[row.name], left)
			spare[row.name] -= taken
			left -= taken
			whole = target.is_combo or flt(target.billed_qty)
			before = picks[target.name][1] if target.name in picks else 0
			picks[target.name] = (target, flt(target.qty) if whole else before + taken)
		need[1] = left
	return list(picks.values())


def finish_order(order):
	"""Close every ticket of an order whose food was already handed over, accepted or not."""
	rows = [row for row in order.items if row.kitchen_status in (*orders.COOKING, "Ready")]
	names = {row.kot for row in rows if row.kot}
	for row in rows:
		row.kitchen_status = "Served"
	if settings().deduct_on == "Kitchen Accepts":
		orders.take_ingredients(order, rows)
	orders.save(order)
	if names:
		now = now_datetime()
		frappe.db.sql(
			"""update `tabResto KOT` k set k.status = 'Served', k.served_at = %(now)s, k.modified = %(now)s,
				k.started_at = coalesce(k.started_at, k.sent_at), k.ready_at = coalesce(k.ready_at, k.sent_at)
			where k.name in %(names)s and k.status in %(active)s and not exists (
				select 1 from `tabResto Order Item` i where i.kot = k.name
				and i.kitchen_status in ('Sent', 'Preparing', 'Ready')
			)""",
			{"now": now, "names": tuple(names), "active": ACTIVE},
		)
		notify("kitchen")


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
