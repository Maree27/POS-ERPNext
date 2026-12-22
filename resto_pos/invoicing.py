"""Books paid bills in ERPNext as Sales Invoices.

This runs in the background by default so the queue at the counter never waits for accounting. A
bill that fails keeps its error, is tried again by the scheduler, and shows up on the cash screen.
"""

from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils import cint, flt, get_time

from resto_pos.billing import tax_rows
from resto_pos.utils import as_system, lock, notify, profile, read_committed, settings

MAX_ATTEMPTS = 5
TOLERANCE = 0.05


def queue_invoice(bill_name):
	if settings().invoice_timing == "Immediately":
		book(bill_name)
		return
	frappe.enqueue(
		"resto_pos.invoicing.process",
		queue="default",
		enqueue_after_commit=True,
		job_id=f"resto_pos_invoice_{bill_name}",
		deduplicate=True,
		bill_name=bill_name,
	)


def process(bill_name):
	read_committed()
	try:
		book(bill_name)
		frappe.db.commit()  # nosemgrep: one bill is one unit of work
	except frappe.QueryDeadlockError:
		frappe.db.rollback()  # the bill stays Pending and the scheduler picks it up
	except Exception as error:
		frappe.db.rollback()
		message = frappe.utils.strip_html(str(error))[:500] or type(error).__name__
		frappe.db.sql(
			"""update `tabResto Bill` set invoice_status = 'Failed', invoice_error = %s,
			invoice_attempts = invoice_attempts + 1 where name = %s""",
			(message, bill_name),
		)
		frappe.log_error(title=f"Restaurant bill {bill_name} was not booked")
		notify("invoice")
		frappe.db.commit()  # nosemgrep: keep the error after the rollback


def retry_invoices(force=False):
	"""Pick up bills whose job was lost or failed."""
	filters = {"invoice_status": ["in", ("Pending", "Failed")]}
	if not force:
		filters["invoice_attempts"] = ["<", MAX_ATTEMPTS]
	for name in frappe.get_all("Resto Bill", filters, pluck="name", order_by="creation asc", limit=500):
		process(name)


def book(bill_name):
	"""Create what is missing for a bill: its invoice, and a credit note once refunded."""
	bill = lock("Resto Bill", bill_name)
	if bill.status not in ("Paid", "Refunded"):
		return
	with as_system():
		if not bill.invoice:
			bill.invoice = make_invoice(bill)
		if bill.status == "Refunded" and not bill.credit_note:
			bill.credit_note = make_credit_note(bill)
	bill.update({"invoice_status": "Created", "invoice_error": None})
	bill.flags.ignore_permissions = True
	bill.save()


def customer_for(bill, pos):
	order = frappe.db.get_value("Resto Order", bill.resto_order, ["customer", "channel"], as_dict=True)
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


def make_invoice(bill):
	with keep_price_list():
		return create_invoice(bill)


def create_invoice(bill):
	pos = profile()
	taxes = tax_rows(pos)
	cost_center = pos.cost_center or frappe.get_cached_value("Company", pos.company, "cost_center")
	invoice = frappe.new_doc("Sales Invoice")
	invoice.update(
		{
			"is_pos": 1,
			"pos_profile": pos.name,
			"company": pos.company,
			"customer": customer_for(bill, pos),
			"set_posting_time": 1,
			"posting_date": bill.paid_at.date(),
			"posting_time": get_time(bill.paid_at),
			"due_date": bill.paid_at.date(),
			"currency": frappe.get_cached_value("Company", pos.company, "default_currency"),
			"conversion_rate": 1,
			"selling_price_list": pos.selling_price_list,
			"ignore_pricing_rule": 1,
			"disable_rounded_total": 1,
			"cost_center": cost_center,
			"resto_bill": bill.name,
			"remarks": _("Restaurant order {0}, {1}").format(bill.token, bill.label),
		}
	)
	for line in bill.items:
		invoice.append(
			"items",
			{
				"item_code": line.item,
				"item_name": line.item_name,
				"description": "<br>".join(
					frappe.utils.escape_html(text) for text in (line.item_name, *(line.details or "").splitlines())
				),
				"qty": line.qty,
				"rate": line.rate,
				"price_list_rate": line.rate,
				"cost_center": cost_center,
			},
		)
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
	if flt(bill.service_charge):
		invoice.append(
			"taxes",
			{
				"charge_type": "Actual",
				"account_head": settings().service_charge_account,
				"description": _("Service Charge"),
				"tax_amount": bill.service_charge,
				"cost_center": cost_center,
			},
		)
	if flt(bill.delivery_charge):
		invoice.append(
			"taxes",
			{
				"charge_type": "Actual",
				"account_head": delivery_account(pos.company),
				"description": _("Delivery Charge"),
				"tax_amount": bill.delivery_charge,
				"cost_center": cost_center,
			},
		)
	inclusive = any(tax.inclusive for tax in taxes)
	if flt(bill.discount):
		invoice.apply_discount_on = "Grand Total" if inclusive else "Net Total"
		invoice.discount_amount = bill.discount

	invoice.flags.ignore_permissions = True
	invoice.set_missing_values()
	# set_missing_values copies the profile, so the parts that must match the bill are set again.
	invoice.update(
		{
			"payments": [],
			"update_stock": 0,
			"apply_discount_on": "Grand Total" if inclusive else "Net Total",
			"discount_amount": flt(bill.discount),
			"disable_rounded_total": 1,
		}
	)
	for line, item in zip(bill.items, invoice.items, strict=True):
		item.update({"rate": line.rate, "price_list_rate": line.rate, "discount_percentage": 0, "discount_amount": 0})
	invoice.calculate_taxes_and_totals()
	match_total(invoice, bill, cost_center)

	paid = {}
	for row in bill.payments:
		key = (row.mode_of_payment, row.reference or "")
		paid[key] = paid.get(key, 0) + flt(row.amount)
	for (mode, reference), amount in paid.items():
		invoice.append(
			"payments",
			{"mode_of_payment": mode, "amount": amount, "reference_no": reference, "account": mode_account(mode, pos)},
		)
	invoice.insert()
	if abs(flt(invoice.grand_total) - flt(bill.total)) > 0.001:
		frappe.throw(_("Invoice total {0} does not match bill total {1}.").format(invoice.grand_total, bill.total))
	invoice.submit()
	return invoice.name


def delivery_account(company):
	account = settings().delivery_charge_account or frappe.get_cached_value(
		"Company", company, "default_income_account"
	)
	if not account:
		frappe.throw(_("Choose a Delivery Charge Account in Resto Settings."))
	return account


def match_total(invoice, bill, cost_center):
	"""Put bill rounding, and any cent ERPNext rounds differently, on the round off account."""
	gap = flt(flt(bill.total) - flt(invoice.grand_total), 2)
	if not gap:
		return
	if abs(gap - flt(bill.rounding)) > TOLERANCE:
		frappe.throw(_("Invoice total {0} does not match bill total {1}.").format(invoice.grand_total, bill.total))
	account = frappe.get_cached_value("Company", invoice.company, "round_off_account")
	if not account:
		frappe.throw(_("Set a Round Off Account in Company {0}.").format(invoice.company))
	invoice.append(
		"taxes",
		{
			"charge_type": "Actual",
			"account_head": account,
			"description": _("Rounding"),
			"tax_amount": gap,
			"cost_center": cost_center,
		},
	)
	invoice.calculate_taxes_and_totals()


def mode_account(mode, pos):
	account = frappe.db.get_value(
		"Mode of Payment Account", {"parent": mode, "company": pos.company}, "default_account"
	)
	if not account:
		frappe.throw(_("Set a default account for {0} in Mode of Payment.").format(mode))
	return account


def make_credit_note(bill):
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return

	note = make_sales_return(bill.invoice)
	note.update(
		{
			"set_posting_time": 1,
			"posting_date": bill.refunded_at.date(),
			"posting_time": get_time(bill.refunded_at),
			"update_stock": 0,
			"remarks": _("Refund: {0}").format(bill.refund_reason),
		}
	)
	note.flags.ignore_permissions = True
	note.insert()
	note.submit()
	return note.name


def failed_count():
	return cint(frappe.db.count("Resto Bill", {"invoice_status": "Failed"}))
