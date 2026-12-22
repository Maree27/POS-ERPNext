import frappe
from frappe import _
from frappe.utils import add_to_date, cint, cstr

from resto_pos import billing, choices, kitchen, orders
from resto_pos.permissions import can, require
from resto_pos.utils import api, now_datetime, parse, seconds_since

PAGE = 60


def view(order, usage=None, tickets=None):
	"""An order as the screens show it."""
	now = now_datetime()
	names = {row.captain for row in [order] if row.captain}
	full_names = dict(
		frappe.get_all("User", filters={"name": ["in", list(names) or [""]]}, fields=["name", "full_name"], as_list=True)
	)
	return {
		"name": order.name,
		"token": order.token,
		"order_type": order.order_type,
		"status": order.status,
		"payment_status": order.payment_status,
		"table_no": order.table_no,
		"party": order.party,
		"guests": order.guests,
		"captain": full_names.get(order.captain),
		"customer_name": order.customer_name,
		"phone": order.phone,
		"address": order.address,
		"channel": order.channel,
		"channel_ref": order.channel_ref,
		"notes": order.notes,
		"open_seconds": seconds_since(frappe.utils.get_datetime(order.opened_at), now),
		"discount_type": order.discount_type,
		"discount_value": order.discount_value,
		"discount_reason": order.discount_reason,
		"totals": billing.order_totals(order),
		"items": [
			{
				"name": row.name,
				"item": row.item,
				"item_name": row.item_name,
				"qty": row.qty,
				"rate": row.rate,
				"amount": row.amount,
				"seat": row.seat,
				"notes": row.notes,
				"status": row.kitchen_status,
				"free": orders.free_qty(row),
				"paid": row.paid_qty,
				"details": choices.details(order, row),
				"parts": [
					{
						"item_name": part.item_name,
						"qty": part.qty,
						"addons": choices.text(part.addons),
						"status": part.kitchen_status,
					}
					for part in choices.parts_of(order, row)
				],
			}
			for row in order.items
			if not row.is_part
		],
		"usage": usage or [],
		"tickets": [ticket_view(ticket) for ticket in tickets or []],
	}


def ticket_view(ticket):
	return {
		"name": ticket.name,
		"kot_type": ticket.kot_type,
		"station": ticket.station,
		"token": ticket.token,
		"order_type": ticket.order_type,
		"table_no": ticket.table_no,
		"party": ticket.party,
		"sent_at": str(ticket.sent_at),
		"items": [
			{
				"item_name": row.item_name,
				"qty": row.qty,
				"seat": row.seat,
				"notes": row.notes,
				"addons": row.addons,
				"combo": row.combo,
			}
			for row in ticket.items
		],
	}


@api("view_floor")
def get_order(name):
	return view(frappe.get_doc("Resto Order", name))


@api("take_order", write=True)
def submit(details=None, order=None, lines=None, send=1, reservation=None):
	"""Create an order or add dishes to one, then send it to the kitchen unless it is only held."""
	details, lines = parse(details, {}), parse(lines, [])
	if order:
		document = orders.load(order)
		orders.set_customer(document, details)
		if cint(details.get("guests")):
			document.guests = cint(details["guests"])
	else:
		# A repeat of a request that already went through returns the same order.
		existing = details.get("client_id") and frappe.db.get_value(
			"Resto Order", {"client_id": details["client_id"]}, "name"
		)
		if existing:
			document = orders.load(existing, allow_closed=True)
			if document.status not in orders.OPEN:
				return view(document)
		else:
			document = orders.new_order(details)
	orders.add_lines(document, lines)
	usage, tickets = orders.send(document) if cint(send) else ([], [])
	orders.save(document)
	if reservation:
		seat_reservation(reservation, document)
	return view(document, usage, tickets)


def seat_reservation(name, order):
	booking = frappe.get_doc("Resto Reservation", name, for_update=True)
	if booking.status != "Booked":
		return
	booking.update({"status": "Seated", "resto_order": order.name, "table_no": order.table_no})
	booking.flags.ignore_permissions = True
	booking.save()


@api("view_floor")
def list_orders(order_type=None, state="open", search=None, start=0):
	"""One page of orders. Search looks at the token, table, customer and channel number."""
	conditions, values = [], {"start": cint(start), "page": PAGE + 1, "open": orders.OPEN}
	if state == "open":
		conditions.append("o.status in %(open)s")
	else:
		conditions.append("o.status in ('Completed', 'Cancelled')")
		if not search:
			conditions.append("o.opened_at >= %(since)s")
			values["since"] = add_to_date(now_datetime(), days=-1, as_datetime=True)
	if order_type:
		conditions.append("o.order_type = %(order_type)s")
		values["order_type"] = order_type
	if search:
		text = cstr(search).strip().lstrip("#")
		values["like"] = f"%{text}%"
		values["token"] = cint(text) or -1
		conditions.append(
			"""(o.token = %(token)s or o.table_no like %(like)s or o.customer_name like %(like)s
			or o.phone like %(like)s or o.channel_ref like %(like)s)"""
		)
	where = " and ".join(conditions)
	now = now_datetime()
	rows = frappe.db.sql(
		f"""select o.name, o.token, o.order_type, o.status, o.payment_status, o.table_no, o.party, o.guests,
			o.customer_name, o.channel, o.channel_ref, o.total, o.opened_at,
			(select min(k.sent_at) from `tabResto KOT` k where k.resto_order = o.name
				and k.kot_type = 'New' and k.status in ('New', 'Preparing')) as waiting_since,
			(select sum(i.qty) from `tabResto Order Item` i
				where i.parent = o.name and i.kitchen_status != 'Cancelled' and i.is_part = 0) as dishes
		from `tabResto Order` o where {where}
		order by o.opened_at {"asc" if state == "open" else "desc"}
		limit %(page)s offset %(start)s""",
		values,
		as_dict=True,
	)
	for row in rows:
		row.open_seconds = seconds_since(row.pop("opened_at"), now)
		row.waiting_seconds = seconds_since(row.pop("waiting_since"), now)
	counts = dict(
		frappe.db.sql(
			"select order_type, count(*) from `tabResto Order` where status in %s group by order_type", [orders.OPEN]
		)
	)
	return {"orders": rows[:PAGE], "more": len(rows) > PAGE, "counts": counts}


@api("take_order", write=True)
def cancel_items(order, picks, reason=None):
	"""Take dishes off. Once a dish is in the kitchen this needs a manager."""
	document = orders.load(order)
	picks = parse(picks, [])
	if any(orders.find_row(document, pick["row"]).kitchen_status != "New" for pick in picks):
		require("void_sent")
		if not cstr(reason).strip():
			frappe.throw(_("Enter a reason."))
	orders.cancel_rows(document, picks, cstr(reason).strip()[:140])
	orders.save(document)
	return view(document)


@api("take_order", write=True)
def cancel_order(order, reason=None):
	document = orders.load(order)
	if any(row.kitchen_status not in ("New", "Cancelled") for row in document.items):
		require("void_sent")
		if not cstr(reason).strip():
			frappe.throw(_("Enter a reason."))
	orders.cancel_order(document, cstr(reason).strip()[:140])
	orders.save(document)


@api("take_order", write=True)
def set_seat(order, row, seat):
	"""Give a dish to another person at the table."""
	document = orders.load(order)
	line = orders.find_row(document, row)
	if orders.free_qty(line) != line.qty:
		frappe.throw(_("This dish is already paid."))
	orders.drop_unpaid_bills(document)
	for member in (line, *choices.parts_of(document, line)):
		member.seat = max(0, cint(seat))
	orders.save(document)
	return view(document)


@api("take_order", write=True)
def split_order(order, picks, table=None, target=None):
	"""Move dishes to a new party on the same or another table, or to another open order."""
	picks = parse(picks, [])
	if not picks:
		frappe.throw(_("Choose the dishes to move."))
	if target:
		first, second = sorted((order, target))
		loaded = {name: orders.load(name) for name in (first, second)}
		source, destination = loaded[order], loaded[target]
	else:
		source = orders.load(order)
		destination = orders.new_order(
			{
				"order_type": source.order_type,
				"table_no": table or source.table_no,
				"share": 1,
				"channel": source.channel,
				"customer_name": source.customer_name,
				"guests": len({cint(pick.get("seat")) for pick in picks}) or 1,
			}
		)
	orders.move_rows(source, destination, picks)
	orders.save(destination)
	if any(row.kitchen_status != "Cancelled" for row in source.items):
		orders.save(source)
	else:
		orders.complete(source, "Cancelled")
		source.cancel_reason = _("Moved to order {0}").format(destination.token)
		orders.save(source)
	return {"source": view(source), "target": view(destination)}


@api("move_order", write=True)
def merge_orders(order, target):
	"""Bring everything from one order into another."""
	rows = frappe.get_all(
		"Resto Order Item", {"parent": order, "kitchen_status": ["!=", "Cancelled"], "is_part": 0}, pluck="name"
	)
	guests = frappe.db.get_value("Resto Order", order, "guests")
	result = split_order(order, [{"row": name} for name in rows], target=target)
	document = orders.load(target)
	document.guests = cint(document.guests) + cint(guests)
	orders.save(document)
	return {"target": view(document), "source": result["source"]}


@api("serve", write=True)
def serve(order):
	return view(kitchen.serve_order(order))


@api("view_floor")
def get_tickets(order):
	"""Kitchen tickets of an order, for printing again."""
	names = frappe.get_all("Resto KOT", {"resto_order": order}, pluck="name", order_by="sent_at asc")
	return [ticket_view(frappe.get_doc("Resto KOT", name)) for name in names]


@api("view_floor")
def find_customers(text):
	"""Recent guests by name or phone, so staff do not type them again."""
	text = cstr(text).strip()
	if len(text) < 3 or not can("take_order"):
		return []
	return frappe.db.sql(
		"""select customer_name, phone, max(address) as address from `tabResto Order`
		where (phone like %(text)s or customer_name like %(text)s) and customer_name is not null
		group by customer_name, phone order by max(opened_at) desc limit 6""",
		{"text": f"{text}%"},
		as_dict=True,
	)
