"""Bills, splits and payments.

An order has one bill by default. Splitting it creates several, each with its own dishes, so every
guest can pay for what they ate. Each bill takes any number of payments, such as part cash and part
card. All bills of an order go on one Sales Invoice once everybody has paid (see resto_pos.invoicing).
"""

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, now_datetime

from resto_pos import choices, orders, stock
from resto_pos.kitchen import close_tickets
from resto_pos.permissions import can, pos_profile
from resto_pos.recipes import stock_line
from resto_pos.utils import business_date, lock, money, notify, profile, settings

SETTLED = 0.005


def tax_rows(pos=None):
	"""Tax rates from the POS Profile. Percentages of the net total are supported."""
	pos = pos or profile()
	if not pos.taxes_and_charges:
		return []
	template = frappe.get_cached_doc("Sales Taxes and Charges Template", pos.taxes_and_charges)
	for row in template.taxes:
		if row.charge_type != "On Net Total":
			frappe.throw(
				_("Tax template {0}: only 'On Net Total' taxes work in the restaurant POS.").format(template.name)
			)
	return [
		frappe._dict(
			account=row.account_head,
			description=row.description,
			rate=flt(row.rate),
			inclusive=cint(row.included_in_print_rate),
			cost_center=row.cost_center,
		)
		for row in template.taxes
	]


def rounding_step():
	"""Totals are rounded to this amount, unless the POS Profile switches rounding off."""
	pos = pos_profile()
	if pos and cint(pos.disable_rounded_total):
		return 0
	return flt(settings().round_total_to)


def totals(subtotal, order_type, discount=0, delivery=0, item_discount=0):
	"""Everything between the dish prices and the amount to pay.

	`discount` is what comes off the bill as a whole, after `item_discount` on single dishes.
	"""
	conf = settings()
	discount = money(min(max(discount, 0) + flt(item_discount), subtotal))
	after = money(subtotal - discount)
	taxes = tax_rows()
	inclusive = sum(tax.rate for tax in taxes if tax.inclusive)
	net = after / (1 + inclusive / 100)
	tax = money(sum(net * tax.rate / 100 for tax in taxes))
	extra_tax = money(sum(net * tax.rate / 100 for tax in taxes if not tax.inclusive))
	service = 0
	if order_type == "Dine In":
		service = money(after * flt(conf.service_charge_percent) / 100)
	delivery = money(delivery)
	exact = money(after + extra_tax + service + delivery)
	total, step = exact, rounding_step()
	if step > 0:
		total = money(int(exact / step + 0.5) * step)
	return {
		"subtotal": money(subtotal),
		"item_discount": money(item_discount),
		"discount": discount,
		"service_charge": service,
		"delivery_charge": delivery,
		"tax": tax,
		"rounding": money(total - exact),
		"total": total,
	}


def order_discount(order, subtotal):
	"""The order's own discount on dishes worth `subtotal`, after any discount on single dishes."""
	if not flt(order.discount_value):
		return 0
	if order.discount_type == "Percent":
		return subtotal * flt(order.discount_value) / 100
	whole = flt(order.total) - flt(order.item_discount)
	return flt(order.discount_value) * subtotal / whole if whole else 0


FIXED = ("subtotal", "item_discount", "discount", "service_charge", "delivery_charge", "tax", "rounding", "total")


def fixed_bills(names):
	"""{order: amounts} of bills that stand as they are: with a payment, or with a discount of their own."""
	if not names:
		return {}
	rows = frappe.db.sql(
		f"""select resto_order, {", ".join(f"sum({field}) as {field}" for field in FIXED)} from `tabResto Bill`
		where resto_order in %s and (status in ('Partly Paid', 'Paid') or (status = 'Unpaid' and discount_value > 0))
		group by resto_order""",
		[names],
		as_dict=True,
	)
	return {row.resto_order: row for row in rows}


def closed_bills(names):
	"""{order: amounts} of finished orders: what guests paid and kept, and what was returned later."""
	if not names:
		return {}
	rows = frappe.db.sql(
		f"""select b.resto_order, {", ".join(f"sum(if(b.status = 'Refunded', 0, b.{field})) as {field}" for field in FIXED)},
			sum(if(b.status = 'Refunded' and b.refunded_at >= o.closed_at, b.paid, 0)) as returned
		from `tabResto Bill` b join `tabResto Order` o on o.name = b.resto_order
		where b.resto_order in %s group by b.resto_order""",
		[names],
		as_dict=True,
	)
	return {row.resto_order: row for row in rows}


def order_totals(order, fixed=None):
	"""What the whole order comes to: the bills that stand, and the rest at the order's own discount."""
	if order.status == "Completed":
		billed = closed_bills([order.name]).get(order.name)
		if billed:
			return {field: money(billed[field]) for field in (*FIXED, "returned")}
	if fixed is None:
		fixed = fixed_bills([order.name])
	billed = fixed.get(order.name)
	if not billed:
		total = flt(order.total)
		delivery = flt(order.delivery_charge) if total else 0
		on_dishes = flt(order.item_discount)
		return totals(total, order.order_type, order_discount(order, total - on_dishes), delivery, on_dishes)
	rest = max(0, money(flt(order.total) - flt(billed.subtotal)))
	delivery = max(0, flt(order.delivery_charge) - flt(billed.delivery_charge)) if rest else 0
	on_dishes = min(rest, max(0, money(flt(order.item_discount) - flt(billed.item_discount))))
	left = totals(rest, order.order_type, order_discount(order, rest - on_dishes), delivery, on_dishes)
	return {field: money(left[field] + flt(billed[field])) for field in FIXED}


def show_payable(rows):
	"""Give listed orders the amount guests pay, not only their dish prices.

	A completed order shows what was billed, so a later change of tax or service charge leaves it alone.
	"""
	closed = [row.name for row in rows if row.status == "Completed"]
	billed = closed_bills(closed)
	fixed = fixed_bills([row.name for row in rows if row.name not in billed])
	for row in rows:
		row.total = flt(billed[row.name].total) if row.name in billed else order_totals(row, fixed)["total"]
		row.returned = flt(billed[row.name].returned) if row.name in billed else 0
		for field in ("discount_type", "discount_value", "item_discount", "delivery_charge"):
			row.pop(field, None)
	return rows


def order_delivery(order, subtotal):
	"""The part of the delivery charge that belongs on a new bill, by its share of what is still open."""
	if not flt(order.delivery_charge):
		return 0
	charged = sum(
		flt(charge)
		for charge in frappe.get_all(
			"Resto Bill", {"resto_order": order.name, "status": ["!=", "Unpaid"]}, pluck="delivery_charge"
		)
	)
	open_total = sum(qty * flt(row.rate) for row, qty in open_lines(order))
	return max(0, flt(order.delivery_charge) - charged) * subtotal / open_total if open_total else 0


def set_discount(order, kind, value, reason, bill_name=None):
	"""Give a discount on the whole order, or on the bill of one guest."""
	if kind not in ("Percent", "Amount"):
		frappe.throw(_("Choose a percentage or an amount."))
	value = max(0, flt(value))
	bill = lock("Resto Bill", bill_name) if bill_name else None
	if bill and (bill.resto_order != order.name or bill.status != "Unpaid"):
		frappe.throw(_("A discount cannot change after a payment."))
	if not bill and has_paid_bills(order):
		frappe.throw(_("Someone has paid already. Give the discount on the bill of one guest."))
	target = bill or order
	whole = flt(bill.subtotal) if bill else flt(order.total)
	base = money(whole - flt(target.item_discount))
	off = base * value / 100 if kind == "Percent" else value
	if off - base > SETTLED:
		frappe.throw(_("The discount is more than the bill."))
	if value:
		check_limit((off + flt(target.item_discount)) / whole * 100 if whole else 0)
		check_reason(reason)
	values = {
		"discount_type": kind,
		"discount_value": value,
		"discount_reason": cstr(reason).strip()[:140] if value else None,
		"discount_by": frappe.session.user if value else None,
	}
	if not bill:
		orders.drop_unpaid_bills(order)
		order.update(values)
		return
	if not value:
		off = order_discount(order, base)
	bill.update({**values, **totals(whole, order.order_type, off, bill.delivery_charge, bill.item_discount)})
	bill.flags.ignore_permissions = True
	bill.save()


def check_limit(percent):
	limit = flt(settings().max_cashier_discount)
	if percent - limit > 0.01 and not can("discount_over_limit"):
		frappe.throw(
			_("You can give up to {0}% in all. Ask a cash supervisor or manager for more.").format(f"{limit:g}"),
			frappe.PermissionError,
		)


def check_reason(reason):
	if not cstr(reason).strip():
		frappe.throw(_("Enter a reason for the discount."))


def set_dish_discount(order, row_name, percent, reason, qty=None):
	"""Give a percentage off one dish, or off some pieces of it. The rest keep their price."""
	percent = flt(percent, 2)
	if not 0 <= percent <= 100:
		frappe.throw(_("Enter a percentage between 0 and 100."))
	row = orders.find_row(order, row_name)
	if row.kitchen_status == "Cancelled" or not orders.free_qty(row):
		frappe.throw(_("A discount cannot change after a payment."))
	if percent:
		check_limit(percent)
		check_reason(reason)
	orders.drop_unpaid_bills(order)
	part = orders.carve(order, row, qty or orders.free_qty(row))
	part.update(
		{
			"discount_percent": percent,
			"discount_reason": cstr(reason).strip()[:140] if percent else None,
			"discount_by": frappe.session.user if percent else None,
		}
	)
	orders.refresh_totals(order)
	if percent and flt(order.total):
		on_dishes = flt(order.item_discount)
		check_limit((on_dishes + order_discount(order, flt(order.total) - on_dishes)) / flt(order.total) * 100)


# Splitting


def open_lines(order):
	return [
		(row, orders.free_qty(row))
		for row in orders.priced_rows(order)
		if orders.free_qty(row) > 0
	]


def split(order, mode, groups=None):
	"""Replace the unpaid bills of an order.

	mode "single": one bill. "person": one bill for each person number, shared dishes apart.
	"items": groups of [{label, lines: [{row, qty}]}], anything left over goes on one more bill.
	"""
	orders.drop_unpaid_bills(order)
	lines = open_lines(order)
	if not lines:
		return
	if mode == "single":
		plan = [(_("Full bill") if not has_paid_bills(order) else _("Remaining"), lines)]
	elif mode == "person":
		plan = [(label, picks) for _seat, label, picks in plan_people(lines)]
	elif mode == "items":
		plan = plan_groups(order, lines, groups or [])
	else:
		frappe.throw(_("Unknown way to split."))
	for label, picks in plan:
		make_bill(order, label, picks)


def plan_people(lines):
	"""[(person number, label, dishes)], shared dishes last under number 0."""
	seats = {}
	for row, qty in lines:
		seats.setdefault(cint(row.seat), []).append((row, qty))
	return [
		(seat, _("Person {0}").format(seat) if seat else _("Shared"), seats[seat])
		for seat in sorted(seats, key=lambda seat: (seat == 0, seat))
	]


def preview(order):
	"""What each person, and all of them together, would pay for the dishes nobody paid yet."""
	lines = open_lines(order)
	people = [
		{
			"seat": seat,
			"label": label,
			"total": bill_totals(order, picks)["total"],
			"items": [{"item_name": row.item_name, "qty": qty} for row, qty in picks],
		}
		for seat, label, picks in plan_people(lines)
	]
	return {"people": people, "together": bill_totals(order, lines)["total"] if lines else 0}


def bill_totals(order, picks):
	subtotal = sum(money(qty * flt(row.rate)) for row, qty in picks)
	on_dishes = money(sum(orders.dish_discount(row, qty) for row, qty in picks))
	return totals(
		subtotal,
		order.order_type,
		order_discount(order, subtotal - on_dishes),
		order_delivery(order, subtotal),
		on_dishes,
	)


def has_paid_bills(order):
	return any(flt(row.billed_qty) for row in order.items)


def plan_groups(order, lines, groups):
	left = {row.name: qty for row, qty in lines}
	rows = {row.name: row for row, _qty in lines}
	plan = []
	for number, group in enumerate(groups, 1):
		picks = []
		for pick in group.get("lines") or []:
			name, qty = pick.get("row"), flt(pick.get("qty"))
			if qty <= 0:
				continue
			if name not in left or qty != cint(qty) or qty > left[name]:
				frappe.throw(_("The split does not match the order any more. Refresh and try again."))
			left[name] -= qty
			picks.append((rows[name], qty))
		if picks:
			plan.append((cstr(group.get("label")).strip()[:60] or _("Bill {0}").format(number), picks))
	rest = [(rows[name], qty) for name, qty in left.items() if qty > 0]
	if rest:
		plan.append((_("Remaining"), rest))
	return plan


def make_bill(order, label, picks):
	bill = frappe.new_doc("Resto Bill")
	for row, qty in picks:
		bill.append(
			"items",
			{
				"order_item": row.name,
				"item": row.item,
				"item_name": row.item_name,
				"seat": row.seat,
				"qty": qty,
				"rate": row.rate,
				"amount": money(qty * flt(row.rate)),
				"discount_percent": row.discount_percent,
				"discount": orders.dish_discount(row, qty),
				"details": "\n".join(choices.details(order, row)),
				"addons": choices.pack(choices.sold_addons(order, row)),
			},
		)
	bill.update(
		{
			"resto_order": order.name,
			"label": label,
			"order_type": order.order_type,
			"token": order.token,
			"table_no": order.table_no,
			"business_date": business_date(),
			**bill_totals(order, picks),
		}
	)
	bill.flags.ignore_permissions = True
	bill.insert()
	return bill


def bills_of(order_name):
	names = frappe.get_all("Resto Bill", {"resto_order": order_name}, pluck="name", order_by="creation asc, name asc")
	return [frappe.get_doc("Resto Bill", name) for name in names]


def ensure_bills(order):
	"""Make sure every dish is on a bill."""
	billed = {}
	for bill in bills_of(order.name):
		if bill.status == "Unpaid":
			for line in bill.items:
				billed[line.order_item] = billed.get(line.order_item, 0) + flt(line.qty)
	if any(billed.get(row.name, 0) != qty for row, qty in open_lines(order)):
		split(order, "single")


# Paying


def pay(order, bill_name, payments, moment=None):
	"""Take one or more payments on a bill. Returns the bill and any new kitchen tickets.

	`moment` is when an offline device took the money.
	"""
	bill = lock("Resto Bill", bill_name)
	if bill.resto_order != order.name:
		frappe.throw(_("That bill belongs to another order."))
	known = {row.client_id for row in bill.payments if row.client_id}
	payments = [row for row in payments if row.get("client_id") not in known or not row.get("client_id")]
	if not payments:
		return bill, []
	if bill.status not in ("Unpaid", "Partly Paid"):
		frappe.throw(_("This bill is already settled."))

	shift = current_shift()
	modes = {row.mode_of_payment for row in profile().payments}
	now = moment or now_datetime()
	for row in payments:
		mode, amount = row.get("mode"), money(row.get("amount"))
		if mode not in modes:
			frappe.throw(_("{0} is not a payment mode of this POS Profile.").format(mode))
		if amount <= 0:
			frappe.throw(_("Enter an amount above zero."))
		due = money(bill.total - flt(bill.paid))
		change = 0
		if amount > due:
			if not is_cash(mode):
				frappe.throw(_("Only {0} is left to pay. Only cash can give change.").format(due))
			change = money(amount - due)
		if due <= 0:
			frappe.throw(_("Nothing is left to pay on this bill."))
		bill.append(
			"payments",
			{
				"mode_of_payment": mode,
				"amount": money(amount - change),
				"tendered": amount,
				"change_amount": change,
				"payer": cstr(row.get("payer")).strip()[:60],
				"reference": cstr(row.get("reference")).strip()[:140],
				"shift": shift,
				"cashier": frappe.session.user,
				"paid_at": now,
				"client_id": row.get("client_id") or None,
			},
		)
		bill.paid = money(flt(bill.paid) + amount - change)
	return settle(order, bill, now)


def settle(order, bill, now):
	"""Bring order, kitchen, stock and accounts in line with what is now paid."""
	first_payment = bill.status == "Unpaid"
	done = bill.total - flt(bill.paid) < SETTLED
	bill.status = "Paid" if done else "Partly Paid"
	_usage, tickets = orders.send(order)
	rows = {row.name: row for row in order.items}
	for line in bill.items:
		row = rows.get(line.order_item)
		if not row:
			frappe.throw(_("The order changed. Open the bill again."))
		if first_payment:
			row.billed_qty = flt(row.billed_qty) + flt(line.qty)
		if done:
			row.paid_qty = flt(row.paid_qty) + flt(line.qty)
	if done:
		bill.update(
			{
				"cashier": frappe.session.user,
				"paid_at": now,
				"business_date": business_date(now),
				"invoice_status": "Not Required"
				if frappe.flags.resto_sample or not (flt(bill.total) or flt(bill.subtotal))
				else "Pending",
			}
		)
		if settings().deduct_on == "Payment":
			stock.record(order.name, billed_ingredients(order, bill))
	bill.flags.ignore_permissions = True
	bill.save()
	ready = [row for row in order.items if row.kitchen_status == "Ready" and not row.is_combo]
	if order.order_type == "Dine In" and orders.is_paid(order):
		# Guests who settle have eaten, even if nobody marked the plates as served.
		for row in ready:
			row.kitchen_status = "Served"
	orders.save(order, kind="payment")
	close_tickets({row.kot for row in ready})
	return bill, tickets


def billed_ingredients(order, bill):
	rows = {row.name: row for row in order.items}
	return [
		stock_line(cooked, flt(cooked.qty) * flt(line.qty) / flt(rows[line.order_item].qty))
		for line in bill.items
		if line.order_item in rows
		for cooked in choices.cooked_rows(order, rows[line.order_item])
	]


def settle_free_bill(order, bill_name):
	"""Close a bill that a full discount brought to zero."""
	bill = lock("Resto Bill", bill_name)
	if bill.resto_order != order.name or bill.status != "Unpaid" or flt(bill.total) > 0:
		frappe.throw(_("This bill still needs a payment."))
	return settle(order, bill, now_datetime())


def is_cash(mode):
	return frappe.get_cached_value("Mode of Payment", mode, "type") == "Cash"


def open_shift_name():
	"""The restaurant sells in one shift. Shifts from before that rule belong to one cashier each."""
	return frappe.db.get_value(
		"Resto Shift", {"cashier": frappe.session.user, "status": "Open"}
	) or frappe.db.get_value("Resto Shift", {"status": "Open"}, order_by="opened_at desc")


def current_shift(required=None):
	name = open_shift_name()
	# A shared lock lets payments run side by side but not while the shift is being closed.
	if name and not frappe.db.sql(
		"select name from `tabResto Shift` where name = %s and status = 'Open' lock in share mode", name
	):
		name = None
	if not name and (cint(settings().require_shift) if required is None else required):
		frappe.throw(_("The shift is not open. Ask a cash supervisor or manager to open it."), title=_("No Open Shift"))
	return name


def refund(bill_name, reason):
	"""Give back everything paid on a bill. The money leaves the drawer of the person refunding.

	While the order is still open its dishes can be billed again, for example without the one the
	kitchen turned down. On a finished order this is a return, so the ingredients go back too.
	"""
	order = lock("Resto Order", frappe.db.get_value("Resto Bill", bill_name, "resto_order"))
	bill = lock("Resto Bill", bill_name)
	if bill.status not in ("Paid", "Partly Paid"):
		frappe.throw(_("Only a bill with payments can be refunded."))
	if not cstr(reason).strip():
		frappe.throw(_("Enter a reason for the refund."))
	if order.status in orders.OPEN:
		release_dishes(order, bill)
	elif order.status == "Completed" and bill.status == "Paid":
		from resto_pos import returns

		picks = [{"bill": bill.name, "line": line.name, "qty": line.qty} for line in bill.items]
		return returns.give_back(order, picks, reason)[0]
	bill.update(
		{
			"status": "Refunded",
			"refunded_at": now_datetime(),
			"refunded_by": frappe.session.user,
			"refund_reason": cstr(reason).strip()[:140],
			"refund_shift": current_shift(),
		}
	)
	# A bill that is not in the accounts yet never gets there. Otherwise it needs a credit note.
	bill.update({"invoice_status": "Pending" if bill.invoice else "Not Required", "invoice_error": None})
	bill.flags.ignore_permissions = True
	bill.save()
	if bill.invoice:
		from resto_pos.invoicing import queue_invoice

		queue_invoice(order.name)
	notify("payment", order=bill.resto_order)
	return bill


def release_dishes(order, bill):
	"""Put the dishes of a bill back on the open part of the order."""
	was_paid = bill.status == "Paid"
	if was_paid and settings().deduct_on == "Payment":
		stock.record(order.name, billed_ingredients(order, bill), direction=-1)
	rows = {row.name: row for row in order.items}
	for line in bill.items:
		row = rows.get(line.order_item)
		if row:
			row.billed_qty = max(0, flt(row.billed_qty) - flt(line.qty))
			if was_paid:
				row.paid_qty = max(0, flt(row.paid_qty) - flt(line.qty))
	orders.save(order, kind="payment")


