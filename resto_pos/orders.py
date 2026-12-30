"""Order rules: adding dishes, sending them, moving them, and working out where an order stands."""

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, get_datetime, now_datetime

from resto_pos import choices, stock
from resto_pos.menu import cook_times, item_groups
from resto_pos.menu import rows as menu_rows
from resto_pos.recipes import stock_line
from resto_pos.utils import business_date, lock, money, next_name, notify, seconds_since, settings

OPEN = ("Open", "In Kitchen", "Ready", "Served")
ORDER_TYPES = ("Dine In", "Take Away", "Online")
COOKING = ("Sent", "Preparing")
MAX_QTY = 999


def new_order(details, offline=None):
	"""Build an unsaved order from what the screen sent.

	`offline` is {at, ref} when a device took the order without a connection.
	"""
	moment = offline.at if offline else now_datetime()
	order_type = details.get("order_type")
	if order_type not in ORDER_TYPES:
		frappe.throw(_("Choose Dine In, Take Away or Online."))
	order = frappe.new_doc("Resto Order")
	order.update(
		{
			"order_type": order_type,
			"guests": max(1, cint(details.get("guests"))),
			"captain": frappe.session.user,
			"business_date": business_date(moment),
			"opened_at": moment,
			"offline_ref": offline.ref if offline else None,
			"client_id": details.get("client_id") or None,
		}
	)
	# The name is taken now so kitchen tickets made before the first save can refer to it.
	order.name = next_name("Resto Order")
	order.token = cint(order.name.rsplit("-", 1)[1]) % 10000 or 10000
	set_customer(order, details)
	if order_type == "Dine In":
		if not details.get("table_no"):
			frappe.throw(_("Choose a table first."))
		take_seat(
			order,
			details["table_no"],
			share=cint(details.get("share")) or bool(offline),
			party=cstr(details.get("party")),
			offline=bool(offline),
		)
	if order_type == "Online" and not order.channel:
		frappe.throw(_("Choose the online channel."))
	if order_type != "Dine In" and not offline:
		check_guest(order)
	return order


def check_guest(order):
	"""Take away and online orders need someone to hand the food to."""
	if order.delivery_mode == "Delivery" and not order.address:
		frappe.throw(_("Enter the delivery address."))
	# An online channel often sends only its own order number.
	if cint(settings().require_guest_details) and not (order.customer_name and order.phone):
		if not (order.order_type == "Online" and order.channel_ref):
			frappe.throw(_("Enter the guest's name and phone number."))


def set_customer(order, details):
	for field in ("customer_name", "phone", "address", "channel_ref", "rider", "notes"):
		if field in details:
			order.set(field, cstr(details[field]).strip()[:500] or None)
	if "channel" in details:
		order.channel = details["channel"] or None
	if "customer" in details:
		order.customer = details["customer"] or None
	if "promised_at" in details:
		order.promised_at = get_datetime(details["promised_at"]) if details["promised_at"] else None
	if order.order_type == "Dine In":
		return
	if details.get("delivery_mode") in ("Pickup", "Delivery"):
		order.delivery_mode = details["delivery_mode"]
	if "delivery_charge" in details or "delivery_mode" in details:
		charge = details.get("delivery_charge", order.delivery_charge)
		charge = money(max(0, flt(charge))) if order.delivery_mode == "Delivery" else 0
		if charge != flt(order.delivery_charge):
			if any(flt(row.billed_qty) for row in order.items):
				frappe.throw(_("The delivery charge cannot change after a payment."))
			drop_unpaid_bills(order)
			order.delivery_charge = charge


def open_parties(table_no, exclude=None):
	return frappe.get_all(
		"Resto Order",
		filters={"table_no": table_no, "status": ["in", OPEN], "name": ["!=", exclude or ""]},
		pluck="party",
	)


def take_seat(order, table_no, share=False, party=None, offline=False):
	"""Put an order on a table. A second order on the same table is a split table."""
	table = frappe.db.get_value(
		"Resto Table",
		table_no,
		["name", "needs_cleaning", "disabled", "joined_to", "split_into"],
		as_dict=True,
		for_update=True,
	)
	if not table or table.disabled:
		frappe.throw(_("Table {0} is not in use.").format(table_no))
	if table.joined_to:
		return take_seat(order, table.joined_to, share, party, offline)
	if table.needs_cleaning and offline:
		# The guests already sat there, so somebody cleaned it.
		frappe.db.set_value("Resto Table", table.name, "needs_cleaning", 0)
	elif table.needs_cleaning:
		frappe.throw(_("Table {0} needs cleaning first.").format(table.name))
	taken = open_parties(table.name, exclude=order.name)
	if taken and not share and len(taken) >= cint(table.split_into):
		frappe.throw(
			_("Table {0} is already taken. Split the table to seat another party.").format(table.name),
			title=_("Table Taken"),
		)
	order.table_no = table.name
	split_letters = [letter for letter, _i in zip(party_letters(), range(cint(table.split_into)), strict=False)]
	if party in split_letters and party not in taken:
		order.party = party
	else:
		order.party = next(letter for letter in party_letters() if letter not in taken)


def party_letters():
	for number in range(1, 1000):
		yield chr(64 + number) if number <= 26 else f"P{number}"


def load_dishes(codes):
	"""{item: menu row} for the dishes asked for and every dish inside their combos."""
	menu = {row["item"]: row for row in menu_rows(codes) if row.on_menu}
	slots = choices.combo_slots([row.item for row in menu.values() if row.is_combo])
	inside = {choice.dish for combo in slots.values() for slot in combo for choice in slot["choices"]}
	menu.update({row["item"]: row for row in menu_rows(inside - set(menu))})
	linked = choices.dish_groups(menu)
	groups = choices.addon_groups({name for names in linked.values() for name in names}) if linked else {}
	for row in menu.values():
		row.slots = slots.get(row.item, [])
		row.groups = [groups[name] for name in linked.get(row.item, []) if name in groups]
	return menu


def add_lines(order, lines, offline=False):
	"""Append dishes. A line the server already has is skipped, so a retry never doubles an order.

	Dishes sold offline are already cooked, so they are not refused as sold out.
	"""
	known = {row.client_id for row in order.items if row.client_id}
	lines = [line for line in lines if not (line.get("client_id") and line["client_id"] in known)]
	menu = load_dishes({line.get("item") for line in lines})
	online = order.order_type == "Online"
	if not offline:
		check_groups([menu[line["item"]] for line in lines if line.get("item") in menu])
	added = []
	for line in lines:
		dish = menu.get(line.get("item"))
		if not dish or not dish.on_menu:
			frappe.throw(_("{0} is not on the menu.").format(line.get("item")))
		if not offline:
			check_available(dish)
		qty = flt(line.get("qty"))
		if qty != cint(qty) or not 1 <= qty <= MAX_QTY:
			frappe.throw(_("Enter a whole quantity for {0}.").format(dish.name))
		rate = flt(dish.online_price) if online and flt(dish.online_price) else flt(dish.price)
		shared = {
			"seat": max(0, cint(line.get("seat"))),
			"kitchen_status": "New",
			"added_by": frappe.session.user,
		}
		note = clean_note(line.get("notes"))
		if not dish.is_combo:
			check_station(dish)
			addons = choices.pick_addons(dish.name, dish.groups, line.get("addons"), online)
			added.append(
				order.append(
					"items",
					{
						**dish_values(dish, addons),
						**shared,
						"notes": note,
						"qty": qty,
						"rate": money(rate + choices.price_of(addons)),
						"client_id": line.get("client_id"),
					},
				)
			)
			continue

		key = frappe.generate_hash(length=12)
		parts = []
		for choice, pick in choices.pick_parts(dish.name, dish.slots, line.get("parts")):
			inner = menu[choice.dish]
			check_station(inner)
			if not offline:
				check_available(inner)
			addons = choices.pick_addons(inner.name, inner.groups, pick.get("addons"), online)
			rate += flt(choice.extra_price) + choices.price_of(addons) * cint(choice.qty)
			# Every dish has its own note. A note on the combo as a whole goes to all of them.
			own = clean_note(pick["notes"]) if "notes" in pick else note
			parts.append({**dish_values(inner, addons), "qty": qty * cint(choice.qty), "notes": own})
		combo = {**dish_values(dish), "qty": qty, "rate": money(rate), "is_combo": 1, "client_id": line.get("client_id")}
		added.append(order.append("items", {**combo, **shared, "combo_key": key}))
		for part in parts:
			order.append("items", {**part, **shared, "rate": 0, "is_part": 1, "combo_key": key})
	if added:
		drop_unpaid_bills(order)
	return added


def clean_note(text):
	return " ".join(cstr(text).split())[:140]


def check_groups(dishes):
	"""The POS Profile can limit which Item Groups are sold."""
	allowed = set(item_groups())
	for dish in dishes:
		if dish.group not in allowed:
			frappe.throw(_("{0} is in an Item Group that this POS Profile does not sell.").format(dish.name))


def check_available(dish):
	if dish.disabled:
		frappe.throw(_("{0} is not sold any more.").format(dish.name))
	if not dish.available:
		frappe.throw(_("{0} is sold out.").format(dish.name), title=_("Sold Out"))


def check_station(dish):
	if not dish.station:
		frappe.throw(_("Add a Resto Kitchen Station first, so the kitchen gets {0}.").format(dish.name))


def dish_values(dish, addons=None):
	return {
		"item": dish.item,
		"item_name": dish.name,
		"station": dish.station,
		"addons": choices.pack(addons),
	}


def drop_unpaid_bills(order):
	"""A split that nobody has paid towards is only a draft, so any change to the order resets it."""
	if order.is_new():
		return
	for name in frappe.get_all("Resto Bill", {"resto_order": order.name, "status": "Unpaid"}, pluck="name"):
		frappe.delete_doc("Resto Bill", name, ignore_permissions=True, force=True, delete_permanently=True)


def send(order, offline=None):
	"""Send every held dish to its kitchen station. Returns the stock changes and new KOTs."""
	held = [row for row in order.items if row.kitchen_status == "New" and not row.is_combo]
	if not held:
		return [], []
	usage = [] if offline else stock.check([stock_line(row) for row in held])
	tickets = []
	for station, cook_time, rows in by_cook_time(held):
		ticket = make_ticket(order, station, rows, offline=offline, cook_time=cook_time)
		for row in rows:
			row.kot, row.kitchen_status = ticket.name, "Sent"
		tickets.append(ticket)
	if settings().deduct_on == "Send to Kitchen":
		take_ingredients(order, held)
	return usage, tickets


def take_ingredients(order, rows):
	"""Take the ingredients of dishes from stock, once for each dish."""
	rows = [row for row in rows if not row.is_combo and not row.stock_used]
	if rows:
		stock.record(order.name, [stock_line(row) for row in rows])
	for row in rows:
		row.stock_used = 1


def return_ingredients(order, rows):
	"""Put the ingredients of dishes back that nobody cooked."""
	rows = [row for row in rows if row.stock_used]
	if rows:
		stock.record(order.name, [stock_line(row) for row in rows], direction=-1)
	for row in rows:
		row.stock_used = 0


def by_cook_time(rows):
	"""[(station, cooking time, rows)], one for each kitchen ticket.

	A dish that takes longer than the kitchen's red limit gets a ticket of its own, so the quick
	dishes are not held back by it. The others share one, timed by the slowest of them.
	"""
	times = cook_times({row.item for row in rows})
	groups, limits = {}, {}
	for row in rows:
		if row.station not in limits:
			limits[row.station] = timer_limits(row.station)
		own = times.get(row.item, 0)
		slow = own if own > limits[row.station][1] else 0
		groups.setdefault((row.station, slow), []).append(row)
	result = []
	for (station, slow), dishes in groups.items():
		usual = limits[station][0]
		longest = max(times.get(row.item) or usual for row in dishes)
		result.append((station, slow or (0 if longest == usual else longest), dishes))
	return result


def timer_limits(station, cook_time=0):
	"""(yellow, red) in seconds. A cooking time turns yellow when it is over, and red a quarter later."""
	if cint(cook_time):
		return cint(cook_time), cint(cook_time) + max(300, cint(cook_time) // 4)
	own = frappe.get_cached_value("Resto Kitchen Station", station, ["warn_minutes", "late_minutes"], as_dict=True) or {}
	conf = settings()
	warn = cint(own.get("warn_minutes")) or cint(conf.warn_minutes) or 10
	late = cint(own.get("late_minutes")) or cint(conf.late_minutes) or 20
	return warn * 60, late * 60


def cooking_now(names):
	"""{order: {seconds, warn, late}} of the ticket that is nearest to being late, for the timers outside the kitchen."""
	now, result = now_datetime(), {}
	for row in frappe.get_all(
		"Resto KOT",
		{"resto_order": ["in", list(names) or [""]], "kot_type": "New", "status": "Preparing", "started_at": ["is", "set"]},
		["resto_order", "station", "started_at", "cook_time"],
	):
		seconds = seconds_since(row.started_at, now)
		warn, late = timer_limits(row.station, row.cook_time)
		known = result.get(row.resto_order)
		if not known or seconds / late > known["seconds"] / known["late"]:
			result[row.resto_order] = {"seconds": seconds, "warn": warn, "late": late}
	return result


def make_ticket(order, station, rows, kot_type="New", offline=None, cook_time=0):
	combos = {row.combo_key: row.item_name for row in order.items if row.is_combo}
	ticket = frappe.new_doc("Resto KOT")
	ticket.update(
		{
			"kot_type": kot_type,
			"station": station,
			"status": "New",
			**ticket_labels(order),
			"sent_at": offline.at if offline else now_datetime(),
			"offline": 1 if offline else 0,
			"cook_time": cook_time,
		}
	)
	for row in rows:
		ticket.append(
			"items",
			{
				"item": row.item,
				"item_name": row.item_name,
				"qty": row.qty,
				"seat": row.seat,
				"notes": row.notes if kot_type == "New" else row.cancel_reason,
				"addons": choices.text(row.addons),
				"combo": combos.get(row.combo_key) if row.is_part else None,
			},
		)
	ticket.flags.ignore_permissions = True
	ticket.flags.ignore_links = True
	ticket.insert()
	return ticket


def ticket_labels(order):
	"""What a kitchen ticket says about its order."""
	fields = ("token", "order_type", "table_no", "party", "captain", "customer_name", "promised_at")
	return {"resto_order": order.name, **{field: order.get(field) for field in fields}}


def refresh(order):
	"""Work out amounts and status from the dishes."""
	choices.sync_combos(order)
	live = refresh_totals(order)
	if order.status == "Cancelled":
		return

	paid = is_paid(order)
	some = any(flt(row.billed_qty) for row in live)
	order.payment_status = "Paid" if paid else "Partly Paid" if some else "Unpaid"

	states = {row.kitchen_status for row in live}
	if states & set(COOKING):
		order.status = "In Kitchen"
	elif "Ready" in states:
		order.status = "Ready"
	elif "Served" in states:
		order.status = "Served"
	else:
		order.status = "Open"
	if paid and order.status == "Served":
		complete(order)


def refresh_totals(order):
	"""Add up the dishes that count. Returns them."""
	live = [row for row in order.items if row.kitchen_status != "Cancelled"]
	for row in order.items:
		row.amount = money(row.qty * row.rate) if row.kitchen_status != "Cancelled" else 0
	order.total = money(sum(row.amount for row in live))
	order.item_discount = money(sum(dish_discount(row, row.qty) for row in live))
	return live


def dish_discount(row, qty):
	"""What a discount on one dish takes off. It is worked out for each piece, so splitting a row changes nothing."""
	if not flt(row.discount_percent):
		return 0
	rate = flt(row.rate)
	return money(flt(qty) * (rate - money(rate * (1 - flt(row.discount_percent) / 100))))


def priced_rows(order):
	"""Rows that belong on a bill. The dishes inside a combo are covered by the combo."""
	return [row for row in order.items if row.kitchen_status != "Cancelled" and not row.is_part]


def is_paid(order):
	rows = priced_rows(order)
	return bool(rows) and all(flt(row.paid_qty) >= flt(row.qty) for row in rows)


def complete(order, status="Completed"):
	order.status = status
	order.closed_at = now_datetime()
	close_reservation(order)
	if order.table_no and not open_parties(order.table_no, exclude=order.name):
		release_table(order.table_no, dirty=status == "Completed")


def release_table(table_no, dirty):
	frappe.db.sql(
		"""update `tabResto Table` set needs_cleaning = %(dirty)s, joined_to = null, split_into = 0
		where name = %(table)s or joined_to = %(table)s""",
		{"dirty": cint(dirty), "table": table_no},
	)


def close_reservation(order):
	frappe.db.set_value(
		"Resto Reservation", {"resto_order": order.name, "status": "Seated"}, "status", "Completed"
	)


def save(order, kind="order"):
	order.flags.ignore_permissions = True
	refresh(order)
	if order.status not in OPEN:
		order.alert = None
	if order.is_new():
		order.insert(set_name=order.name)
	else:
		order.save()
	notify(kind, order=order.name, table=order.table_no, status=order.status, token=order.token)
	if (order.payment_status == "Paid" or order.status not in OPEN) and frappe.db.exists(
		"Resto Bill", {"resto_order": order.name, "status": "Paid", "invoice_status": "Pending"}
	):
		from resto_pos.invoicing import queue_invoice

		queue_invoice(order.name)
	return order


def load(name, allow_closed=False):
	"""Lock an order for a change."""
	order = lock("Resto Order", name)
	if not allow_closed and order.status not in OPEN:
		frappe.throw(_("Order {0} is already closed.").format(order.token))
	return order


def find_row(order, name):
	row = next((row for row in order.items if row.name == name), None)
	if not row:
		frappe.throw(_("That dish is no longer on the order. Refresh and try again."))
	if row.is_part:
		frappe.throw(_("{0} is part of a combo. Change the whole combo.").format(row.item_name))
	return row


def free_qty(row):
	"""What can still be moved or cancelled: everything that no payment covers."""
	return flt(row.qty) - flt(row.billed_qty)


def carve(order, row, qty, paid=False):
	"""Return a row holding exactly `qty`, splitting the original when needed. A combo keeps its dishes.

	Paid dishes stay as they are unless `paid` is set and the whole row is taken.
	"""
	qty = flt(qty)
	limit = flt(row.qty) if paid and qty == flt(row.qty) else free_qty(row)
	if qty != cint(qty) or qty < 1 or qty > limit:
		frappe.throw(_("Only {0} of {1} can be changed.").format(cint(free_qty(row)), row.item_name))
	if qty == flt(row.qty):
		return row
	whole = flt(row.qty)
	key = frappe.generate_hash(length=12) if row.is_combo else None
	inside = choices.parts_of(order, row)
	part = split_row(order, row, qty, key)
	for line in inside:
		split_row(order, line, flt(line.qty) * qty / whole, key)
	return part


def split_row(order, row, qty, combo_key=None):
	row.qty = flt(row.qty) - qty
	values = {
		field: row.get(field)
		for field in (
			"item",
			"item_name",
			"rate",
			"seat",
			"notes",
			"addons",
			"is_combo",
			"is_part",
			"station",
			"kitchen_status",
			"kot",
			"stock_used",
			"added_by",
			"discount_percent",
			"discount_reason",
			"discount_by",
		)
	}
	return order.append("items", {**values, "qty": qty, "combo_key": combo_key})


def cancel_rows(order, picks, reason, keep_served=False, include_paid=False, rejected_kot=None):
	"""Take dishes off an order. Dishes already sent get a cancel ticket in the kitchen.

	With `keep_served`, dishes of a combo that already reached the guest are left as they are.
	`include_paid` also takes dishes that a payment covers. The bill itself is not touched.
	`rejected_kot` is the ticket a kitchen turned down. That kitchen needs no cancel ticket.
	"""
	drop_unpaid_bills(order)
	sent = {}
	put_back = []
	for pick in picks:
		row = find_row(order, pick["row"])
		if row.kitchen_status == "Cancelled":
			continue
		if row.kitchen_status == "New":
			part = carve(order, row, pick.get("qty") or row.qty)
			for line in (*choices.parts_of(order, part), part):
				order.remove(line)
			continue
		served = [line for line in choices.cooked_rows(order, row) if line.kitchen_status == "Served"]
		if served and not keep_served:
			frappe.throw(_("{0} is already served. Use a discount or a refund.").format(served[0].item_name))
		part = carve(order, row, pick.get("qty") or row.qty, paid=include_paid)
		part.cancel_reason = reason
		part.rejected = int(bool(rejected_kot))
		for line in choices.cooked_rows(order, part):
			if line.kitchen_status in ("Served", "Cancelled"):
				continue
			if line.kitchen_status == "Sent" or rejected_kot:
				# Nobody cooked it, so the ingredients are still there.
				put_back.append(line)
			line.cancel_reason = reason
			line.rejected = int(bool(rejected_kot))
			sent.setdefault(line.station, []).append(line)
	for station, parts in sent.items():
		mark_ticket_items(order, parts, reason if rejected_kot else None)
		others = [part for part in parts if part.kot != rejected_kot]
		if others:
			make_ticket(order, station, others, kot_type="Cancel")
		for part in parts:
			part.kitchen_status = "Cancelled"
	return_ingredients(order, put_back)


def same_dish(line, row, combos):
	"""Whether a ticket line was made from an order row like this one."""
	return (
		line.item == row.item
		and cstr(line.notes) == cstr(row.notes)
		and cstr(line.addons) == choices.text(row.addons)
		and cstr(line.combo) == cstr(combos.get(row.combo_key) if row.is_part else None)
	)


def mark_ticket_items(order, parts, reject_reason=None):
	"""Show the cancelled quantity on the original ticket too."""
	values = {"cancelled": 1}
	if reject_reason:
		values.update({"reject_reason": reject_reason, "rejected_by": frappe.session.user, "rejected_at": now_datetime()})
	for part in parts:
		change_ticket(order, part, values)


def change_ticket(order, part, values):
	"""Change the ticket lines made from one order row. A line that covers more dishes is split."""
	ticket = lock("Resto KOT", part.kot)
	for line in ticket_lines(ticket, order, part):
		line.update(values)
	if all(line.cancelled for line in ticket.items):
		ticket.status = "Cancelled"
	ticket.flags.ignore_permissions = True
	ticket.save()
	return ticket


def ticket_lines(ticket, order, part, skip=()):
	"""Ticket lines holding exactly the dishes of one order row. `skip` are lines already used."""
	combos = {row.combo_key: row.item_name for row in order.items if row.is_combo}
	left = flt(part.qty)
	found = []
	for line in sorted(ticket.items, key=lambda line: (line.seat != part.seat, line.qty != part.qty, line.idx)):
		if left <= 0:
			break
		if line.cancelled or line in skip or not same_dish(line, part, combos):
			continue
		if flt(line.qty) <= left:
			left -= flt(line.qty)
			found.append(line)
		else:
			line.qty = flt(line.qty) - left
			found.append(ticket.append("items", {**ticket_line(line), "qty": left}))
			left = 0
	return found


def ticket_line(line):
	fields = ("item", "item_name", "qty", "seat", "notes", "addons", "combo", "done")
	return {field: line.get(field) for field in fields}


def set_notes(order, notes):
	"""Write kitchen notes on dishes that nobody has started. Returns the tickets that changed.

	notes: {row name: text}. Each dish inside a combo has a row of its own.
	"""
	tickets = {}
	for name, text in notes.items():
		row = next((row for row in order.items if row.name == name and not row.is_combo), None)
		if not row:
			frappe.throw(_("This dish is no longer on the order."))
		text = clean_note(text)
		if text == cstr(row.notes):
			continue
		if row.kitchen_status not in ("New", "Sent"):
			frappe.throw(_("The kitchen has already started {0}. Tell them in person.").format(row.item_name))
		if row.kitchen_status == "Sent":
			ticket = change_ticket(order, row, {"notes": text})
			tickets[ticket.name] = ticket
		row.notes = text
	return list(tickets.values())


def move_rows(source, target, picks):
	"""Move dishes from one open order to another. Their kitchen tickets follow them.

	picks: [{row, qty, seat}]. Without a seat the dish stays with the same person number.
	"""
	if source.name == target.name:
		frappe.throw(_("Choose a different order."))
	drop_unpaid_bills(source)
	drop_unpaid_bills(target)
	moved = []
	for pick in picks:
		row = find_row(source, pick["row"])
		if row.kitchen_status == "Cancelled":
			continue
		part = carve(source, row, pick.get("qty") or row.qty)
		seat = cint(pick.get("seat", part.seat))
		moved += [(line, seat) for line in (part, *choices.parts_of(source, part))]
	move_tickets(source, target, moved)
	for line, seat in moved:
		target.append("items", {**copy_row(line), "seat": seat})
		source.remove(line)


def move_tickets(source, target, moved):
	"""Give the kitchen the new table of moved dishes. Status, times and ticks stay as they are.

	A ticket that also has dishes of guests who stay is divided in two.
	moved: [(row of the source order, new person number)].
	"""
	waiting = (*COOKING, "Ready")
	tickets = {}
	for row, seat in moved:
		if row.kot and row.kitchen_status in waiting:
			tickets.setdefault(row.kot, []).append((row, seat))
	leaving = [row for row, _seat in moved]
	for name, rows in sorted(tickets.items()):
		stays = any(
			row.kot == name and row.kitchen_status in waiting and row not in leaving for row in source.items
		) or frappe.get_all(
			"Resto Order Item",
			{"kot": name, "kitchen_status": ["in", waiting], "parent": ["not in", (source.name, target.name)]},
			limit=1,
		)
		ticket = lock("Resto KOT", name)
		taken = []
		for row, seat in rows:
			lines = ticket_lines(ticket, source, row, skip=taken)
			taken += lines
			for line in lines:
				line.seat = seat
		moved_from = ticket.table_no if ticket.table_no != target.table_no else ticket.moved_from
		if stays:
			part = frappe.new_doc("Resto KOT")
			same = ("kot_type", "station", "status", "sent_at", "started_at", "ready_at", "offline", "cook_time")
			part.update({field: ticket.get(field) for field in same})
			for line in taken:
				part.append("items", ticket_line(line))
				ticket.remove(line)
			ticket.flags.ignore_permissions = True
			ticket.save()
			ticket = part
		ticket.update({**ticket_labels(target), "moved_from": moved_from})
		ticket.flags.ignore_permissions = True
		# A new order is saved after its tickets.
		ticket.flags.ignore_links = True
		ticket.save()
		for row, _seat in rows:
			row.kot = ticket.name
	if tickets:
		notify("kitchen")


def copy_row(row):
	skip = {"name", "parent", "parentfield", "parenttype", "idx", "doctype", "creation", "modified", "client_id"}
	return {key: value for key, value in row.as_dict().items() if key not in skip and not key.startswith("__")}


def cancel_order(order, reason):
	if frappe.db.exists("Resto Bill", {"resto_order": order.name, "status": ["in", ("Paid", "Partly Paid")]}):
		frappe.throw(_("This order has payments. Refund the bill first."))
	cancel_rows(
		order,
		[{"row": row.name} for row in priced_rows(order) if row.kitchen_status != "Served"],
		reason,
		keep_served=True,
		include_paid=True,
	)
	order.update({"cancel_reason": reason, "alert": None})
	complete(order, "Cancelled")


def relabel_tickets(order):
	"""Show the kitchen where the guests sit now."""
	frappe.db.sql(
		"""update `tabResto KOT` set moved_from = if(table_no <=> %(table)s, moved_from, table_no),
			table_no = %(table)s, party = %(party)s
		where resto_order = %(order)s and status in ('New', 'Preparing', 'Ready')""",
		{"table": order.table_no, "party": order.party, "order": order.name},
	)
	notify("kitchen")


def party_size(order):
	"""Guests at the table: at least as many as there are people with dishes."""
	return max(cint(order.guests), len(seats_used(order)), 1)


def seats_used(order):
	return {cint(row.seat) for row in order.items if row.kitchen_status != "Cancelled"} - {0}
