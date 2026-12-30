"""Books paid orders in ERPNext as Sales Invoices, one for each order however many guests paid.

This runs in the background by default so the queue at the counter never waits for accounting. An
order that fails keeps its error, is tried again by the scheduler, and shows up on the cash screen.
"""

from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, cstr, flt, get_time, now_datetime

from resto_pos.billing import tax_rows
from resto_pos.orders import OPEN
from resto_pos.utils import as_system, lock, notify, profile, read_committed, settings

MAX_ATTEMPTS = 5
TOLERANCE = 0.05
FORGOTTEN_HOURS = 6


def queue_invoice(order_name):
	if settings().invoice_timing == "Immediately":
		book(order_name)
		return
	frappe.enqueue(
		"resto_pos.invoicing.process",
		queue="default",
		enqueue_after_commit=True,
		job_id=f"resto_pos_invoice_{order_name}",
		deduplicate=True,
		order_name=order_name,
	)


def process(order_name=None, bill_name=None):
	"""`bill_name` comes from jobs that were queued before an update."""
	order_name = order_name or frappe.db.get_value("Resto Bill", bill_name, "resto_order")
	read_committed()
	try:
		book(order_name)
		frappe.db.commit()  # nosemgrep: one order is one unit of work
	except frappe.QueryDeadlockError:
		frappe.db.rollback()  # the bills stay Pending and the scheduler picks them up
	except Exception as error:
		frappe.db.rollback()
		message = frappe.utils.strip_html(str(error))[:500] or type(error).__name__
		frappe.db.sql(
			"""update `tabResto Bill` set invoice_status = 'Failed', invoice_error = %s,
			invoice_attempts = invoice_attempts + 1
			where resto_order = %s and invoice_status in ('Pending', 'Failed')""",
			(message, order_name),
		)
		frappe.log_error(title=f"Restaurant order {order_name} was not booked")
		notify("invoice")
		frappe.db.commit()  # nosemgrep: keep the error after the rollback


def retry_invoices(force=False):
	"""Pick up orders whose job was lost or failed, and money taken on orders that nobody finished."""
	for name in waiting(force):
		process(name)


def waiting(force=False):
	return frappe.db.sql(
		"""select b.resto_order from `tabResto Bill` b join `tabResto Order` o on o.name = b.resto_order
		where b.invoice_status in ('Pending', 'Failed') and (%(force)s or b.invoice_attempts < %(most)s)
			and (o.status not in %(open)s or o.payment_status = 'Paid' or b.status = 'Refunded' or b.paid_at < %(old)s)
		group by b.resto_order order by min(b.creation) limit 500""",
		{"force": cint(force), "most": MAX_ATTEMPTS, "open": OPEN, "old": forgotten()},
		pluck=True,
	)


def forgotten():
	"""Orders that still owe money this long after a payment are booked as far as they are paid."""
	return add_to_date(now_datetime(), hours=-FORGOTTEN_HOURS)


def book(order_name):
	"""Create what is missing for an order: one invoice for its paid bills, and credit notes for refunds.

	An order waits until everybody has paid, so guests who pay one after the other end up on the same
	invoice. Dishes ordered after that are a new sale, on an invoice with the same order number.
	"""
	order = lock("Resto Order", order_name)
	names = frappe.get_all(
		"Resto Bill", {"resto_order": order.name}, pluck="name", order_by="paid_at asc, creation asc, name asc"
	)
	bills = [lock("Resto Bill", name) for name in names]
	paid = [bill for bill in bills if bill.status == "Paid" and bill.invoice_status in ("Pending", "Failed")]
	new = [bill for bill in paid if not bill.invoice]
	owes = order.status in OPEN and order.payment_status != "Paid"
	if owes and max((bill.paid_at for bill in new), default=now_datetime()) > forgotten():
		new = []
	changed = [bill for bill in paid if bill.invoice]
	with as_system():
		if new:
			name = make_invoice(order, new)
			for bill in new:
				bill.invoice = name
			changed += new
		for bill in bills:
			if bill.status == "Refunded" and bill.invoice:
				if not bill.credit_note:
					bill.credit_note = make_credit_note(bill)
				changed.append(bill)
	for bill in changed:
		bill.update({"invoice_status": "Created", "invoice_error": None})
		bill.flags.ignore_permissions = True
		bill.save()


def customer_for(order, pos):
	if order.customer:
		return order.customer
	if order.channel:
		customer = frappe.get_cached_value("Resto Online Channel", order.channel, "customer")
		if customer:
			return customer
	return pos.customer


@contextmanager
def keep_price_list():
	"""Stop ERPNext from learning prices from restaurant invoices.

	By default ERPNext saves the first rate it sees as the Item Price. A burger first sold with extra
	cheese would keep that higher price. Other invoices go on as before.
	"""
	from erpnext.stock import get_item_details as erpnext_items

	original = erpnext_items.insert_item_price
	if not hasattr(original, "resto_pos"):

		def insert_item_price(ctx):
			if not frappe.flags.resto_keep_price_list:
				original(ctx)

		insert_item_price.resto_pos = True
		erpnext_items.insert_item_price = insert_item_price
	frappe.flags.resto_keep_price_list = True
	try:
		yield
	finally:
		frappe.flags.resto_keep_price_list = False


def make_invoice(order, bills):
	with keep_price_list():
		return create_invoice(order, bills)


def create_invoice(order, bills):
	pos = profile()
	moment = max(bill.paid_at for bill in bills)
	invoice = frappe.new_doc("Sales Invoice")
	invoice.update(
		{
			"is_pos": 1,
			"pos_profile": pos.name,
			"company": pos.company,
			"customer": customer_for(order, pos),
			"set_posting_time": 1,
			"posting_date": moment.date(),
			"posting_time": get_time(moment),
			"due_date": moment.date(),
			"currency": frappe.get_cached_value("Company", pos.company, "default_currency"),
			"conversion_rate": 1,
			"selling_price_list": pos.selling_price_list,
			"ignore_pricing_rule": 1,
			"disable_rounded_total": 1,
			"cost_center": cost_center_of(pos),
			"resto_order": order.name,
			"resto_order_no": cstr(order.token),
			"resto_bill": bills[0].name if len(bills) == 1 else None,
			"remarks": "\n".join([_("Restaurant order {0}").format(order.token), *(paid_line(bill) for bill in bills)]),
		}
	)
	lines = [(bill, line) for bill in bills for line in bill.items]
	for bill, line in lines:
		about = [line.item_name, *(line.details or "").splitlines()]
		if len(bills) > 1:
			about.append(bill.label)
		invoice.append(
			"items",
			{
				"item_code": line.item,
				"item_name": line.item_name,
				"description": "<br>".join(frappe.utils.escape_html(text) for text in about),
				"qty": line.qty,
				**price_of(line),
				"cost_center": cost_center_of(pos),
				"resto_bill_item": line.name,
			},
		)
	add_charges(invoice, bills, pos, tax_rows(pos))
	invoice.flags.ignore_permissions = True
	invoice.set_missing_values()
	for (_bill, line), item in zip(lines, invoice.items, strict=True):
		item.update(price_of(line))
	finish(invoice, bills, pos)
	return invoice.name


def price_of(line):
	"""A discount on one dish shows on its own line of the invoice."""
	off = flt(line.discount) / flt(line.qty)
	return {
		"price_list_rate": line.rate,
		"rate": flt(line.rate) - off,
		"discount_percentage": flt(line.discount_percent),
		"discount_amount": off,
	}


def paid_line(bill):
	return f"{bill.label}: " + (" + ".join(f"{row.mode_of_payment} {flt(row.amount):.2f}" for row in bill.payments) or "0")


def cost_center_of(pos):
	return pos.cost_center or frappe.get_cached_value("Company", pos.company, "cost_center")


def total_of(bills, field):
	return flt(sum(flt(bill.get(field)) for bill in bills), 2)


def add_charges(invoice, bills, pos, taxes, sign=1):
	"""Taxes, service and delivery. `sign` is -1 on a credit note."""
	cost_center = cost_center_of(pos)
	invoice.set("taxes", [])
	for tax in taxes:
		invoice.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"account_head": tax.account,
				"description": tax.description,
				"rate": tax.rate,
				"included_in_print_rate": tax.inclusive,
				"cost_center": tax.cost_center or cost_center,
			},
		)
	service, delivery = total_of(bills, "service_charge"), total_of(bills, "delivery_charge")
	if service:
		add_amount(invoice, settings().service_charge_account, _("Service Charge"), sign * service, cost_center)
	if delivery:
		add_amount(invoice, delivery_account(pos.company), _("Delivery Charge"), sign * delivery, cost_center)


def add_amount(invoice, account, description, amount, cost_center):
	invoice.append(
		"taxes",
		{
			"charge_type": "Actual",
			"account_head": account,
			"description": description,
			"tax_amount": amount,
			"cost_center": cost_center,
		},
	)


def finish(invoice, bills, pos, sign=1):
	"""Make the totals and payments equal to the bills, then submit."""
	inclusive = any(tax.included_in_print_rate for tax in invoice.taxes)
	# The profile and the original invoice fill in values of their own, so these are set again.
	invoice.update(
		{
			"payments": [],
			"update_stock": 0,
			"apply_discount_on": "Grand Total" if inclusive else "Net Total",
			"additional_discount_percentage": 0,
			"discount_amount": sign * flt(total_of(bills, "discount") - total_of(bills, "item_discount"), 2),
			"disable_rounded_total": 1,
		}
	)
	invoice.calculate_taxes_and_totals()
	total = sign * total_of(bills, "total")
	match_total(invoice, total, sign * total_of(bills, "rounding"), TOLERANCE * len(bills), cost_center_of(pos))
	for bill in bills:
		paid = {}
		for row in bill.payments:
			key = (row.mode_of_payment, row.reference or "")
			paid[key] = paid.get(key, 0) + flt(row.amount)
		for (mode, reference), amount in paid.items():
			invoice.append(
				"payments",
				{
					"mode_of_payment": mode,
					"amount": sign * amount,
					"reference_no": reference,
					"account": mode_account(mode, pos),
					"resto_paid_by": bill.label,
				},
			)
	invoice.flags.ignore_permissions = True
	invoice.insert()
	if abs(flt(invoice.grand_total) - total) > 0.001:
		frappe.throw(_("Invoice total {0} does not match bill total {1}.").format(invoice.grand_total, total))
	invoice.submit()


def delivery_account(company):
	account = settings().delivery_charge_account or frappe.get_cached_value(
		"Company", company, "default_income_account"
	)
	if not account:
		frappe.throw(_("Choose a Delivery Charge Account in Resto Settings."))
	return account


def match_total(invoice, total, rounding, tolerance, cost_center):
	"""Put bill rounding, and any cent ERPNext rounds differently, on the round off account."""
	gap = flt(total - flt(invoice.grand_total), 2)
	if not gap:
		return
	if abs(gap - rounding) > tolerance:
		frappe.throw(_("Invoice total {0} does not match bill total {1}.").format(invoice.grand_total, total))
	account = frappe.get_cached_value("Company", invoice.company, "round_off_account")
	if not account:
		frappe.throw(_("Set a Round Off Account in Company {0}.").format(invoice.company))
	add_amount(invoice, account, _("Rounding"), gap, cost_center)
	invoice.calculate_taxes_and_totals()


def mode_account(mode, pos):
	account = frappe.db.get_value(
		"Mode of Payment Account", {"parent": mode, "company": pos.company}, "default_account"
	)
	if not account:
		frappe.throw(_("Set a default account for {0} in Mode of Payment.").format(mode))
	return account


def make_credit_note(bill):
	"""Give back one bill. On an invoice that covers more guests, the others stay as they are."""
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return

	order = frappe.get_cached_doc("Resto Order", bill.resto_order)
	note = make_sales_return(bill.invoice)
	note.update(
		{
			"set_posting_time": 1,
			"posting_date": bill.refunded_at.date(),
			"posting_time": get_time(bill.refunded_at),
			# The closing of the shift that gave the money back sets these.
			"is_created_using_pos": 0,
			"pos_closing_entry": None,
			"update_stock": 0,
			"resto_order": order.name,
			"resto_order_no": cstr(order.token),
			"remarks": _("Restaurant order {0}, {1}. Refund: {2}").format(order.token, bill.label, bill.refund_reason),
		}
	)
	note.flags.ignore_permissions = True
	if not frappe.db.exists("Resto Bill", {"invoice": bill.invoice, "name": ["!=", bill.name]}):
		note.insert()
		note.submit()
		return note.name
	quantities = {line.invoice_line or line.name: flt(line.qty) for line in bill.items}
	sold = dict(
		frappe.get_all(
			"Sales Invoice Item",
			{"parent": bill.invoice, "resto_bill_item": ["in", list(quantities)]},
			["name", "resto_bill_item"],
			as_list=True,
		)
	)
	note.set("items", [item for item in note.items if item.sales_invoice_item in sold])
	for item in note.items:
		item.qty = -quantities[sold[item.sales_invoice_item]]
		item.stock_qty = item.qty * flt(item.conversion_factor or 1)
	pos = profile()
	# The tax of the day the guest paid, also when it changed since.
	taxes = [
		frappe._dict(
			account=row.account_head,
			description=row.description,
			rate=row.rate,
			inclusive=row.included_in_print_rate,
			cost_center=row.cost_center,
		)
		for row in note.taxes
		if row.charge_type == "On Net Total"
	]
	add_charges(note, [bill], pos, taxes, sign=-1)
	finish(note, [bill], pos, sign=-1)
	return note.name


def failed_count():
	return cint(frappe.db.count("Resto Bill", {"invoice_status": "Failed"}))
