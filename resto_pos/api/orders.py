import frappe
from frappe import _
from frappe.utils import add_to_date, cint, cstr, flt

from resto_pos import billing, choices, kitchen, orders, reporting, returns, shifts
from resto_pos.permissions import can, left_out, matrix, require
from resto_pos.utils import api, business_date, day_bounds, now_datetime, parse, seconds_since

PAGE = 60


def view(order, usage=None, tickets=None):
	"""An order as the screens show it."""
	now = now_datetime()
	names = {row.captain for row in [order] if row.captain}
	full_names = dict(
		frappe.get_all("User", filters={"name": ["in", list(names) or [""]]}, fields=["name", "full_name"], as_list=True)
	)
	came_back = returns.returned_dishes(order)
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
		"promised_at": str(order.promised_at)[:16] if order.promised_at else None,
		"delivery_mode": order.delivery_mode,
		"delivery_charge": order.delivery_charge,
		"rider": order.rider,
		"alert": order.alert,
		"offline_ref": order.offline_ref,
		"opened_at": str(order.opened_at)[:16],
		"open_seconds": seconds_since(frappe.utils.get_datetime(order.opened_at), now),
		"discount_type": order.discount_type,
		"discount_value": order.discount_value,
		"discount_reason": order.discount_reason,
		"item_discount": order.item_discount,
		"totals": billing.order_totals(order),
		"items": [
			{
				"name": row.name,
				"item": row.item,
				"item_name": row.item_name,
				"qty": row.qty,
				"rate": row.rate,
				"amount": row.amount,
				"discount_percent": row.discount_percent,
				"discount_reason": row.discount_reason,
				"discount": orders.dish_discount(row, row.qty),
				"seat": row.seat,
				"notes": None if row.is_combo else row.notes,
				"status": row.kitchen_status,
				"reason": row.cancel_reason if row.kitchen_status == "Cancelled" else None,
				"rejected": row.rejected,
				"free": orders.free_qty(row),
				"paid": row.paid_qty,
				"returned": came_back.get(row.name, 0),
				"details": choices.details(order, row),
				"parts": [
					{
						"name": part.name,
						"item_name": part.item_name,
						"notes": part.notes,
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
		"moved_from": ticket.moved_from,
		"captain": frappe.get_cached_value("User", ticket.captain, "full_name") if ticket.captain else None,
		"order_notes": frappe.db.get_value("Resto Order", ticket.resto_order, "notes"),
		"status": ticket.status,
		"cook_time": cint(ticket.cook_time),
		"customer_name": ticket.customer_name,
		"promised_at": str(ticket.promised_at)[11:16] if ticket.promised_at else None,
		"sent_at": str(ticket.sent_at),
		"items": [
			{
				"item_name": row.item_name,
				"qty": row.qty,
				"seat": row.seat,
				"notes": row.notes,
				"addons": row.addons,
				"combo": row.combo,
				"cancelled": row.cancelled,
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
	shifts.require_open()
	return place(parse(details, {}), parse(lines, []), order, cint(send), reservation)


def place(details, lines, order=None, send=True, reservation=None, offline=None):
	if order:
		document = orders.load(order, allow_closed=bool(offline))
		if document.status not in orders.OPEN:
			known = {row.client_id for row in document.items if row.client_id}
			if all(line.get("client_id") in known for line in lines):
				return view(document)  # the answer to an earlier try was lost
			frappe.throw(_("Order {0} was closed on another device.").format(document.token))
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
			document = orders.new_order(details, offline)
	orders.add_lines(document, lines, offline=bool(offline))
	usage, tickets = orders.send(document, offline) if send else ([], [])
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
def list_orders(order_type=None, state="open", search=None, start=0, from_date=None, to_date=None, status=None):
	"""One page of orders. Search looks at the token, table, customer and channel number.

	`state` "closed" goes back one day, or as far as wanted for staff who may see the history.
	"""
	conditions, values = [], {"start": cint(start), "page": PAGE + 1, "open": orders.OPEN}
	summary = None
	if state == "open":
		conditions.append("o.status in %(open)s")
	else:
		if status in ("Completed", "Cancelled"):
			conditions.append("o.status = %(status)s")
			values["status"] = status
		else:
			conditions.append("o.status in ('Completed', 'Cancelled')")
		values["since"] = add_to_date(now_datetime(), days=-1, as_datetime=True)
		if not can("view_history"):
			conditions.append("o.opened_at >= %(since)s")
		elif from_date and to_date and not search:
			values["since"], values["until"] = day_bounds(from_date, to_date)
			conditions.append("o.opened_at >= %(since)s and o.opened_at < %(until)s")
		elif not search:
			conditions.append("o.opened_at >= %(since)s")
	if order_type:
		conditions.append("o.order_type = %(order_type)s")
		values["order_type"] = order_type
	if search:
		text = cstr(search).strip().lstrip("#")
		values["like"] = f"%{text}%"
		values["token"] = cint(text) or -1
		conditions.append(
			"""(o.token = %(token)s or o.table_no like %(like)s or o.customer_name like %(like)s
			or o.phone like %(like)s or o.channel_ref like %(like)s or o.offline_ref like %(like)s)"""
		)
	where = " and ".join(conditions)
	now = now_datetime()
	rows = frappe.db.sql(
		f"""select o.name, o.token, o.order_type, o.status, o.payment_status, o.table_no, o.party, o.guests,
			o.customer_name, o.phone, o.channel, o.channel_ref, o.total, o.opened_at, o.promised_at, o.delivery_mode,
			o.alert, o.rider, o.cancel_reason, o.discount_type, o.discount_value, o.item_discount, o.delivery_charge,
			(select sum(i.qty) from `tabResto Order Item` i
				where i.parent = o.name and i.kitchen_status != 'Cancelled' and i.is_part = 0) as dishes
		from `tabResto Order` o where {where}
		order by o.opened_at {"asc" if state == "open" else "desc"}
		limit %(page)s offset %(start)s""",
		values,
		as_dict=True,
	)
	cooking = orders.cooking_now([row.name for row in rows if row.status == "In Kitchen"])
	for row in billing.show_payable(rows):
		row.promised_in = int((row.promised_at - now).total_seconds()) if row.promised_at else None
		row.promised_at = str(row.promised_at)[:16] if row.promised_at else None
		row.open_seconds = seconds_since(row.opened_at, now)
		row.opened_at = str(row.opened_at)[:16]
		row.cooking = cooking.get(row.name)
	counts = dict(
		frappe.db.sql(
			"select order_type, count(*) from `tabResto Order` where status in %s group by order_type", [orders.OPEN]
		)
	)
	if state != "open" and not cint(start):
		summary = frappe.db.sql(
			f"""select count(*) as orders, coalesce(sum(if(o.status = 'Completed',
					(select sum(b.total) from `tabResto Bill` b where b.resto_order = o.name and b.status != 'Refunded'), 0)), 0) as total,
				coalesce(sum(o.status = 'Cancelled'), 0) as cancelled
			from `tabResto Order` o where {where}""",
			values,
			as_dict=True,
		)[0]
	return {"orders": rows[:PAGE], "more": len(rows) > PAGE, "counts": counts, "summary": summary}


@api("view_floor")
def list_rejected(from_date=None, to_date=None):
	"""Orders that the kitchen rejected, with the reason. Only today without the right to see the history."""
	if not can("view_history") or not (from_date and to_date):
		from_date = to_date = business_date()
	return {"rejected": reporting.run("rejected", {"from_date": from_date, "to_date": to_date})[1]}


@api("take_order", write=True)
def clear_alert(order):
	"""The captain has read what the kitchen turned down."""
	document = orders.load(order, allow_closed=True)
	document.alert = None
	orders.save(document)
	return view(document)


@api("move_order")
def get_captains():
	"""Staff who can take over an order."""
	staff = frappe.db.sql(
		"""select distinct u.name, u.full_name from `tabUser` u
		join `tabHas Role` r on r.parent = u.name and r.parenttype = 'User'
		where u.enabled = 1 and r.role in %s order by u.full_name""",
		[tuple(matrix()["take_order"]) or ("",)],
		as_dict=True,
	)
	return [row for row in staff if not left_out(row.name)]


@api("move_order", write=True)
def set_captain(order, captain):
	"""Hand an order to another captain, for example at the end of a shift."""
	if captain not in {row.name for row in get_captains()}:
		frappe.throw(_("Choose someone who can take orders."))
	document = orders.load(order)
	document.captain = captain
	orders.save(document)
	frappe.db.set_value(
		"Resto KOT", {"resto_order": order, "status": ["in", kitchen.ACTIVE]}, "captain", captain
	)
	return view(document)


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
def set_notes(order, notes):
	"""Change the kitchen notes of dishes on an order. notes: {row name: text}"""
	document = orders.load(order)
	tickets = orders.set_notes(document, parse(notes, {}))
	orders.save(document)
	return view(document, tickets=tickets)


@api("take_order", write=True)
def split_order(order, picks, table=None, target=None):
	"""Move dishes to a new party on the same or another table, or to another open order."""
	picks = parse(picks, [])
	if not picks:
		frappe.throw(_("Choose the dishes to move."))
	if target:
		source, destination = load_two(order, target)
	else:
		source = orders.load(order)
		destination = orders.new_order(
			{
				"order_type": source.order_type,
				"table_no": table or source.table_no,
				"share": 1,
				"channel": source.channel,
				"customer_name": source.customer_name,
				"phone": source.phone,
				"address": source.address,
				"delivery_mode": source.delivery_mode,
				"channel_ref": source.channel_ref,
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
	"""Bring everything from one order into another. Its guests get the next free person numbers."""
	source, destination = load_two(order, target)
	return join_guests(source, destination, orders.priced_rows(source), orders.party_size(source))


@api("move_order", write=True)
def move_guests(order, guests=1, picks=None, table=None, target=None, share=0):
	"""Some guests move to another table with their dishes. The others stay with theirs.

	They get an order of their own at `table`, or join the open order `target`.
	With `share` they may sit down at a table that already has guests.
	"""
	picks = parse(picks, [])
	if target:
		source, destination = load_two(order, target)
	else:
		source, destination = orders.load(order), None
	if source.order_type != "Dine In":
		frappe.throw(_("Only dine in orders have a table."))
	if not destination:
		if not table:
			frappe.throw(_("Choose a table first."))
		destination = orders.new_order(
			{"order_type": "Dine In", "table_no": table, "share": cint(share), "guests": 1}
		)
		if destination.table_no == source.table_no:
			frappe.throw(_("They already sit at table {0}.").format(source.table_no))
		# The same waiter looks after them, and they have been here since the first order.
		destination.update({field: source.get(field) for field in ("captain", "opened_at", "business_date")})
	rows = [(orders.find_row(source, pick["row"]), pick.get("qty")) for pick in picks]
	seats = {cint(row.seat) for row, _qty in rows} - {0}
	guests = max(cint(guests), len(seats), 1)
	return join_guests(source, destination, rows, guests, new=not target)


def load_two(order, target):
	if order == target:
		frappe.throw(_("Choose a different order."))
	loaded = {name: orders.load(name) for name in sorted((order, target))}
	return loaded[order], loaded[target]


def join_guests(source, destination, rows, guests, new=False):
	"""Move `guests` people with their dishes. The order they leave closes when nobody is left."""
	rows = [row if isinstance(row, tuple) else (row, None) for row in rows]
	for row, qty in rows:
		if flt(qty or row.qty) > orders.free_qty(row):
			frappe.throw(_("{0} is already paid, so it stays on this bill.").format(row.item_name))
	size = orders.party_size(source)
	there = 0 if new else orders.party_size(destination)
	# Person numbers stay when somebody leaves, so the highest one can be above the number of guests.
	last = max(there, *orders.seats_used(destination), 0)
	seats = sorted({cint(row.seat) for row, _qty in rows} - {0})
	picks = []
	for row, qty in rows:
		seat = last + seats.index(cint(row.seat)) + 1 if cint(row.seat) else 0
		picks.append({"row": row.name, "qty": qty, "seat": seat})
	orders.move_rows(source, destination, picks)
	destination.guests = there + guests
	orders.save(destination)
	if guests < size or orders.priced_rows(source):
		source.guests = max(1, size - guests)
	else:
		orders.complete(source, "Cancelled")
		source.cancel_reason = _("Moved to order {0}").format(destination.token)
		if source.table_no and not orders.open_parties(source.table_no, exclude=source.name):
			orders.release_table(source.table_no, dirty=True)
	orders.save(source)
	return {"source": view(source), "target": view(destination)}


@api("serve", write=True)
def serve(order):
	return view(kitchen.serve_order(order))


@api("view_floor")
def get_tickets(order):
	"""Kitchen tickets of an order, for printing again."""
	names = frappe.get_all(
		"Resto KOT", {"resto_order": order, "status": ["!=", "Cancelled"]}, pluck="name", order_by="sent_at asc"
	)
	return [ticket_view(frappe.get_doc("Resto KOT", name)) for name in names]


@api("view_floor", write=True)
def print_tickets(order):
	"""Tickets to print now: those without paper yet, or all of them again as copies."""
	names = frappe.get_all("Resto KOT", {"resto_order": order, "status": ["!=", "Cancelled"]}, pluck="name")
	return tickets_to_print(names)


def tickets_to_print(names):
	rows = frappe.get_all(
		"Resto KOT", {"name": ["in", names]}, ["name", "printed"], order_by="sent_at asc, station asc"
	)
	fresh = [row for row in rows if not row.printed]
	for row in fresh:
		frappe.db.set_value("Resto KOT", row.name, "printed", 1, update_modified=False)
	return [
		{**ticket_view(frappe.get_doc("Resto KOT", row.name)), "copy": row.printed} for row in fresh or rows
	]


@api("view_floor")
def find_customers(text):
	"""Recent guests by name or phone, so staff do not type them again."""
	text = cstr(text).strip()
	if len(text) < 3 or not can("take_order"):
		return []
	guests = frappe.db.sql(
		"""select customer_name, phone, max(address) as address, count(*) as visits,
			date(max(opened_at)) as last_visit
		from `tabResto Order`
		where (phone like %(text)s or customer_name like %(text)s) and customer_name is not null
			and status != 'Cancelled'
		group by customer_name, phone order by max(opened_at) desc limit 6""",
		{"text": f"{text}%"},
		as_dict=True,
	)
	for guest in guests:
		guest.last_visit = str(guest.last_visit)
		guest.favourites = [
			row[0]
			for row in frappe.db.sql(
				"""select max(i.item_name) from `tabResto Order` o join `tabResto Order Item` i on i.parent = o.name
				where o.customer_name = %s and o.phone <=> %s and i.kitchen_status != 'Cancelled' and i.is_part = 0
				group by i.item order by sum(i.qty) desc limit 3""",
				(guest.customer_name, guest.phone),
			)
		]
	return guests
