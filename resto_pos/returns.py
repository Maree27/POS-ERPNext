"""Returns on previous orders: dishes come back, the money goes back, and so do the ingredients.

The returned dishes move from the paid bill to a bill of their own with the status Refunded, together
with their share of discount, tax, service charge and payments. The paid bill keeps the rest, so every
report and the shift add up without knowing about returns. In ERPNext each return is a credit note
against the original Sales Invoice.
"""

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, now_datetime

from resto_pos import billing, orders, stock
from resto_pos.utils import lock, money, notify, settings

AMOUNTS = ("subtotal", "item_discount", "discount", "service_charge", "delivery_charge", "tax", "rounding", "total")


def give_back(order, picks, reason, mode=None):
	"""Return dishes of a completed order. picks: [{bill, line, qty, of}].

	`of` is the quantity the screen showed, so a request that is sent twice returns nothing twice.
	Returns the new refunded bills.
	"""
	if order.status != "Completed":
		frappe.throw(_("Only a finished order can be returned."))
	if not cstr(reason).strip():
		frappe.throw(_("Enter a reason for the return."))
	shift = billing.current_shift()
	by_bill = {}
	for pick in picks:
		by_bill.setdefault(cstr(pick.get("bill")), []).append(pick)
	if not by_bill:
		frappe.throw(_("Choose the dishes that come back."))
	result = []
	for name in sorted(by_bill):
		bill = lock("Resto Bill", name)
		if bill.resto_order != order.name:
			frappe.throw(_("That bill belongs to another order."))
		result.append(return_from(order, bill, chosen(bill, by_bill[name]), reason, mode, shift))
	if any(bill.invoice for bill in result):
		from resto_pos.invoicing import queue_invoice

		queue_invoice(order.name)
	notify("payment", order=order.name)
	return result


def chosen(bill, picks):
	"""{line name: quantity}, after checking that the bill still has these dishes."""
	lines = {line.name: line for line in bill.items}
	wanted = {}
	for pick in picks:
		line, qty = lines.get(pick.get("line")), flt(pick.get("qty"))
		if bill.status != "Paid" or not line or flt(pick.get("of", line.qty)) != flt(line.qty) or line.name in wanted:
			frappe.throw(_("This order changed. Open the return again."))
		if qty != cint(qty) or not 0 < qty <= flt(line.qty):
			frappe.throw(_("Only {0} of {1} can come back.").format(cint(line.qty), line.item_name))
		wanted[line.name] = qty
	return wanted


def is_whole(bill, wanted):
	return all(wanted.get(line.name) == flt(line.qty) for line in bill.items)


def share_of(bill, wanted):
	"""What the chosen dishes cost the guest, with their part of discount, tax and service charge."""
	if is_whole(bill, wanted):
		return {field: flt(bill.get(field)) for field in AMOUNTS}
	picked = [(line, wanted[line.name]) for line in bill.items if line.name in wanted]
	subtotal = money(sum(qty * flt(line.rate) for line, qty in picked))
	on_dishes = money(sum(flt(line.discount) * qty / flt(line.qty) for line, qty in picked))
	before = flt(bill.subtotal) - flt(bill.item_discount)
	on_bill = money((flt(bill.discount) - flt(bill.item_discount)) * (subtotal - on_dishes) / before) if before else 0
	after = money(subtotal - on_dishes - on_bill)
	whole = flt(bill.subtotal) - flt(bill.discount)
	part = after / whole if whole else 0
	service = money(flt(bill.service_charge) * part)
	# Tax that was added on top of the prices. The bill knows it, whatever the tax rate is today.
	on_top = flt(bill.total) - flt(bill.rounding) - whole - flt(bill.service_charge) - flt(bill.delivery_charge)
	exact = money(after + on_top * part + service)
	total, step = exact, billing.rounding_step()
	if step > 0:
		total = money(int(exact / step + 0.5) * step)
	total = min(total, flt(bill.total))
	return {
		"subtotal": subtotal,
		"item_discount": on_dishes,
		"discount": money(on_dishes + on_bill),
		"service_charge": service,
		# The food was delivered, so that charge stays.
		"delivery_charge": 0,
		"tax": money(flt(bill.tax) * part),
		"rounding": money(total - exact),
		"total": total,
	}


def return_from(order, bill, wanted, reason, mode, shift):
	put_back(order, [(line, wanted[line.name]) for line in bill.items if line.name in wanted])
	target = bill if is_whole(bill, wanted) else carve(bill, wanted, mode)
	target.update(
		{
			"status": "Refunded",
			"refunded_at": now_datetime(),
			"refunded_by": frappe.session.user,
			"refund_reason": cstr(reason).strip()[:140],
			"refund_shift": shift,
			# A sale that is not in the accounts yet only gets there without these dishes.
			"invoice_status": "Pending" if target.invoice else "Not Required",
			"invoice_error": None,
			"invoice_attempts": 0,
		}
	)
	for document in {bill.name or "": bill, target.name or "": target}.values():
		document.flags.ignore_permissions = True
		document.save()
	return target


def carve(bill, wanted, mode):
	"""Move dishes, with their money, from a paid bill to a new one."""
	amounts = share_of(bill, wanted)
	part = frappe.new_doc("Resto Bill")
	same = ("resto_order", "label", "order_type", "token", "table_no", "business_date", "cashier", "paid_at", "invoice")
	part.update({**{field: bill.get(field) for field in same}, **amounts, "return_of": bill.name, "paid": amounts["total"]})
	for line in list(bill.items):
		qty = wanted.get(line.name)
		if not qty:
			continue
		values = {field: line.get(field) for field in LINE}
		off = money(flt(line.discount) * qty / flt(line.qty))
		part.append(
			"items",
			{
				**values,
				"qty": qty,
				"amount": money(qty * flt(line.rate)),
				"discount": off,
				"invoice_line": line.invoice_line or line.name,
			},
		)
		if qty == flt(line.qty):
			bill.remove(line)
		else:
			line.update({"qty": flt(line.qty) - qty, "discount": money(flt(line.discount) - off)})
			line.amount = money(line.qty * flt(line.rate))
	move_money(bill, part, amounts["total"], mode)
	for field in AMOUNTS:
		bill.set(field, money(flt(bill.get(field)) - amounts[field]))
	bill.paid = bill.total
	return part


LINE = ("order_item", "item", "item_name", "seat", "rate", "discount_percent", "details", "addons")


def move_money(bill, part, amount, mode):
	"""Give the money back the way it came, starting with the mode that staff chose."""
	left = amount
	for row in sorted(bill.payments, key=lambda row: (row.mode_of_payment != mode, not billing.is_cash(row.mode_of_payment))):
		take = money(min(left, flt(row.amount)))
		if take <= 0:
			continue
		left = money(left - take)
		values = {field: row.get(field) for field in ("mode_of_payment", "payer", "reference", "shift", "cashier", "paid_at")}
		part.append("payments", {**values, "amount": take, "tendered": take})
		if take == flt(row.amount):
			bill.remove(row)
		else:
			row.update({"amount": money(row.amount - take), "tendered": money(flt(row.tendered) - take)})


def put_back(order, picked):
	"""Ingredients of returned dishes go back to stock, with add-ons and the dishes inside a combo."""
	taken_when_paid = settings().deduct_on == "Payment"
	rows = {row.name: row for row in order.items}
	lines = []
	for line, qty in picked:
		row = rows.get(line.order_item)
		if not row:
			continue
		for cooked in billing.choices.cooked_rows(order, row):
			if cooked.stock_used or (taken_when_paid and cooked.kitchen_status != "Cancelled"):
				lines.append(billing.stock_line(cooked, flt(cooked.qty) * qty / flt(row.qty)))
	if lines:
		stock.record(order.name, lines, direction=-1)


def returned_dishes(order):
	"""{order row: quantity} that came back after the order was finished."""
	if order.status != "Completed":
		return {}
	kept = dict(
		frappe.db.sql(
			"""select i.order_item, sum(i.qty) from `tabResto Bill Item` i join `tabResto Bill` b on b.name = i.parent
			where b.resto_order = %s and b.status = 'Paid' group by i.order_item""",
			order.name,
		)
	)
	return {
		row.name: max(0, flt(row.qty) - flt(kept.get(row.name)))
		for row in orders.priced_rows(order)
		if flt(row.paid_qty)
	}
