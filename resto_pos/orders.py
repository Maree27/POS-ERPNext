"""Order rules: adding dishes, sending them, moving them, and working out where an order stands."""

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, now_datetime

from resto_pos import choices, stock
from resto_pos.recipes import stock_line
from resto_pos.utils import business_date, lock, money, next_name, notify, settings

OPEN = ("Open", "In Kitchen", "Ready", "Served")
ORDER_TYPES = ("Dine In", "Take Away", "Online")
COOKING = ("Sent", "Preparing")
MAX_QTY = 999


def new_order(details):
	"""Build an unsaved order from what the screen sent."""
	order_type = details.get("order_type")
	if order_type not in ORDER_TYPES:
		frappe.throw(_("Choose Dine In, Take Away or Online."))
	order = frappe.new_doc("Resto Order")
	order.update(
		{
			"order_type": order_type,
			"guests": max(1, cint(details.get("guests"))),
			"captain": frappe.session.user,
			"business_date": business_date(),
			"opened_at": now_datetime(),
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
		take_seat(order, details["table_no"], share=cint(details.get("share")))
	if order_type == "Online" and not order.channel:
		frappe.throw(_("Choose the online channel."))
	return order


def set_customer(order, details):
	for field in ("customer_name", "phone", "address", "channel_ref", "notes"):
		if field in details:
			order.set(field, cstr(details[field]).strip()[:500] or None)
	if "channel" in details:
		order.channel = details["channel"] or None
	if "customer" in details:
		order.customer = details["customer"] or None


def open_parties(table_no, exclude=None):
	return frappe.get_all(
		"Resto Order",
		filters={"table_no": table_no, "status": ["in", OPEN], "name": ["!=", exclude or ""]},
		pluck="party",
	)


def take_seat(order, table_no, share=False):
	"""Put an order on a table. A second order on the same table is a split table."""
	table = frappe.db.get_value(
		"Resto Table",
		table_no,
		["name", "needs_cleaning", "disabled", "joined_to"],
		as_dict=True,
		for_update=True,
	)
	if not table or table.disabled:
		frappe.throw(_("Table {0} is not in use.").format(table_no))
	if table.joined_to:
		return take_seat(order, table.joined_to, share)
	if table.needs_cleaning:
		frappe.throw(_("Table {0} needs cleaning first.").format(table.name))
	taken = open_parties(table.name, exclude=order.name)
	if taken and not share:
		frappe.throw(
			_("Table {0} is already taken. Split the table to seat another party.").format(table.name),
			title=_("Table Taken"),
		)
	order.table_no = table.name
	order.party = next(letter for letter in party_letters() if letter not in taken) if taken else "A"


def party_letters():
	for number in range(1, 1000):
		yield chr(64 + number) if number <= 26 else f"P{number}"


def load_dishes(codes):
	"""{item: menu row} for the dishes asked for and every dish inside their combos."""

	def fetch(items):
		return {
			row.item: row
			for row in frappe.get_all(
				"Resto Menu Item",
				filters={"item": ["in", list(items) or [""]]},
				fields=["item", "menu_name", "course", "station", "price", "online_price", "available", "is_combo"],
			)
		}

	menu = fetch(codes)
	slots = choices.combo_slots([row.item for row in menu.values() if row.is_combo])
	inside = {choice.dish for combo in slots.values() for slot in combo for choice in slot["choices"]}
	menu.update(fetch(inside - set(menu)))
	linked = choices.dish_groups(menu)
	groups = choices.addon_groups({name for names in linked.values() for name in names}) if linked else {}
	for row in menu.values():
		row.slots = slots.get(row.item, [])
		row.groups = [groups[name] for name in linked.get(row.item, []) if name in groups]
	return menu


def add_lines(order, lines):
	"""Append dishes. A line the server already has is skipped, so a retry never doubles an order."""
	known = {row.client_id for row in order.items if row.client_id}
	lines = [line for line in lines if not (line.get("client_id") and line["client_id"] in known)]
	menu = load_dishes({line.get("item") for line in lines})
	online = order.order_type == "Online"
	added = []
	for line in lines:
		dish = menu.get(line.get("item"))
		if not dish:
			frappe.throw(_("{0} is not on the menu.").format(line.get("item")))
		check_available(dish)
		qty = flt(line.get("qty"))
		if qty != cint(qty) or not 1 <= qty <= MAX_QTY:
			frappe.throw(_("Enter a whole quantity for {0}.").format(dish.menu_name))
		rate = flt(dish.online_price) if online and flt(dish.online_price) else flt(dish.price)
		shared = {
			"seat": max(0, cint(line.get("seat"))),
			"notes": cstr(line.get("notes")).strip()[:140],
			"kitchen_status": "New",
			"added_by": frappe.session.user,
		}
		if not dish.is_combo:
			addons = choices.pick_addons(dish.menu_name, dish.groups, line.get("addons"), online)
			added.append(
				order.append(
					"items",
					{
						**dish_values(dish, addons),
						**shared,
						"qty": qty,
						"rate": money(rate + choices.price_of(addons)),
						"client_id": line.get("client_id"),
					},
				)
			)
			continue

		key = frappe.generate_hash(length=12)
		parts = []
		for choice, picks in choices.pick_parts(dish.menu_name, dish.slots, line.get("parts")):
			inner = menu[choice.dish]
			check_available(inner)
			addons = choices.pick_addons(inner.menu_name, inner.groups, picks, online)
			rate += flt(choice.extra_price) + choices.price_of(addons) * cint(choice.qty)
			parts.append({**dish_values(inner, addons), "qty": qty * cint(choice.qty)})
		combo = {**dish_values(dish), "qty": qty, "rate": money(rate), "is_combo": 1, "client_id": line.get("client_id")}
		added.append(order.append("items", {**combo, **shared, "combo_key": key}))
		for part in parts:
			order.append("items", {**part, **shared, "rate": 0, "is_part": 1, "combo_key": key})
	if added:
		drop_unpaid_bills(order)
	return added


def check_available(dish):
	if not dish.available:
		frappe.throw(_("{0} is sold out.").format(dish.menu_name), title=_("Sold Out"))


def dish_values(dish, addons=None):
	return {
		"item": dish.item,
		"item_name": dish.menu_name,
		"course": dish.course,
		"station": dish.station,
		"addons": choices.pack(addons),
	}


def drop_unpaid_bills(order):
	"""A split that nobody has paid towards is only a draft, so any change to the order resets it."""
	if order.is_new():
		return
	for name in frappe.get_all("Resto Bill", {"resto_order": order.name, "status": "Unpaid"}, pluck="name"):
		frappe.delete_doc("Resto Bill", name, ignore_permissions=True, force=True, delete_permanently=True)


def send(order):
	"""Send every held dish to its kitchen station. Returns the stock changes and new KOTs."""
	held = [row for row in order.items if row.kitchen_status == "New" and not row.is_combo]
	if not held:
		return [], []
	usage = stock.check([stock_line(row) for row in held])
	stations = {}
	for row in held:
		stations.setdefault(row.station, []).append(row)
	tickets = []
	for station, rows in stations.items():
		ticket = make_ticket(order, station, rows)
		for row in rows:
			row.kot, row.kitchen_status = ticket.name, "Sent"
		tickets.append(ticket)
	if settings().deduct_on == "Send to Kitchen":
		stock.record(order.name, [stock_line(row) for row in held])
	return usage, tickets


def make_ticket(order, station, rows, kot_type="New"):
	now = now_datetime()
	combos = {row.combo_key: row.item_name for row in order.items if row.is_combo}
	ticket = frappe.new_doc("Resto KOT")
	ticket.update(
		{
			"resto_order": order.name,
			"kot_type": kot_type,
			"station": station,
			"status": "New",
			"token": order.token,
			"order_type": order.order_type,
			"table_no": order.table_no,
			"party": order.party,
			"captain": order.captain,
			"sent_at": now,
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


def refresh(order):
	"""Work out amounts and status from the dishes."""
	choices.sync_combos(order)
	live = [row for row in order.items if row.kitchen_status != "Cancelled"]
	for row in order.items:
		row.amount = money(row.qty * row.rate) if row.kitchen_status != "Cancelled" else 0
	order.total = money(sum(row.amount for row in live))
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
		"""update `tabResto Table` set needs_cleaning = %(dirty)s, joined_to = null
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
	if order.is_new():
		order.insert(set_name=order.name)
	else:
		order.save()
	notify(kind, order=order.name, table=order.table_no, status=order.status, token=order.token)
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


def carve(order, row, qty):
	"""Return a row holding exactly `qty`, splitting the original when needed. A combo keeps its dishes."""
	qty = flt(qty)
	if qty != cint(qty) or qty < 1 or qty > free_qty(row):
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
			"course",
			"station",
			"kitchen_status",
			"kot",
			"added_by",
		)
	}
	return order.append("items", {**values, "qty": qty, "combo_key": combo_key})


def cancel_rows(order, picks, reason, keep_served=False):
	"""Take dishes off an order. Dishes already sent get a cancel ticket in the kitchen.

	With `keep_served`, dishes of a combo that already reached the guest are left as they are.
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
		part = carve(order, row, pick.get("qty") or row.qty)
		part.cancel_reason = reason
		for line in choices.cooked_rows(order, part):
			if line.kitchen_status in ("Served", "Cancelled"):
				continue
			if line.kitchen_status == "Sent":
				# The cook has not started, so the ingredients are still there.
				put_back.append(stock_line(line))
			line.cancel_reason = reason
			sent.setdefault(line.station, []).append(line)
	for station, parts in sent.items():
		mark_ticket_items(order, parts)
		make_ticket(order, station, parts, kot_type="Cancel")
		for part in parts:
			part.kitchen_status = "Cancelled"
	if put_back and settings().deduct_on == "Send to Kitchen":
		stock.record(order.name, put_back, direction=-1)


def same_dish(line, row, combos):
	"""Whether a ticket line was made from an order row like this one."""
	return (
		line.item == row.item
		and cstr(line.notes) == cstr(row.notes)
		and cstr(line.addons) == choices.text(row.addons)
		and cstr(line.combo) == cstr(combos.get(row.combo_key) if row.is_part else None)
	)


def mark_ticket_items(order, parts):
	"""Show the cancelled quantity on the original ticket too."""
	combos = {row.combo_key: row.item_name for row in order.items if row.is_combo}
	for part in parts:
		ticket = lock("Resto KOT", part.kot)
		left = flt(part.qty)
		for line in ticket.items:
			if left <= 0:
				break
			if line.cancelled or not same_dish(line, part, combos):
				continue
			if flt(line.qty) <= left:
				left -= flt(line.qty)
				line.cancelled = 1
			else:
				line.qty = flt(line.qty) - left
				ticket.append(
					"items",
					{
						"item": line.item,
						"item_name": line.item_name,
						"qty": left,
						"seat": line.seat,
						"notes": line.notes,
						"addons": line.addons,
						"combo": line.combo,
						"cancelled": 1,
					},
				)
				left = 0
		if all(line.cancelled for line in ticket.items):
			ticket.status = "Cancelled"
		ticket.flags.ignore_permissions = True
		ticket.save()


def move_rows(source, target, picks):
	"""Move dishes from one open order to another, keeping their kitchen tickets."""
	if source.name == target.name:
		frappe.throw(_("Choose a different order."))
	drop_unpaid_bills(source)
	drop_unpaid_bills(target)
	for pick in picks:
		row = find_row(source, pick["row"])
		if row.kitchen_status == "Cancelled":
			continue
		part = carve(source, row, pick.get("qty") or row.qty)
		for line in (part, *choices.parts_of(source, part)):
			target.append("items", {**copy_row(line), "seat": pick.get("seat", part.seat)})
			source.remove(line)


def copy_row(row):
	skip = {"name", "parent", "parentfield", "parenttype", "idx", "doctype", "creation", "modified", "client_id"}
	return {key: value for key, value in row.as_dict().items() if key not in skip and not key.startswith("__")}


def cancel_order(order, reason):
	if any(flt(row.billed_qty) for row in order.items):
		frappe.throw(_("This order has payments. Refund the bill instead."))
	cancel_rows(
		order,
		[{"row": row.name} for row in priced_rows(order) if row.kitchen_status != "Served"],
		reason,
		keep_served=True,
	)
	order.cancel_reason = reason
	complete(order, "Cancelled")


def relabel_tickets(order):
	frappe.db.sql(
		"""update `tabResto KOT` set table_no = %s, party = %s
		where resto_order = %s and status in ('New', 'Preparing', 'Ready')""",
		(order.table_no, order.party, order.name),
	)
