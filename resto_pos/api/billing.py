import frappe
from frappe.utils import cint, get_datetime

from resto_pos import billing, orders
from resto_pos.api.orders import ticket_view, view
from resto_pos.utils import api, parse


def bill_view(bill):
	return {
		"name": bill.name,
		"label": bill.label,
		"status": bill.status,
		"subtotal": bill.subtotal,
		"discount": bill.discount,
		"service_charge": bill.service_charge,
		"delivery_charge": bill.delivery_charge,
		"tax": bill.tax,
		"rounding": bill.rounding,
		"total": bill.total,
		"paid": bill.paid,
		"paid_at": str(get_datetime(bill.paid_at))[:16] if bill.paid_at else None,
		"invoice": bill.invoice,
		"items": [
			{
				"row": row.order_item,
				"item_name": row.item_name,
				"seat": row.seat,
				"qty": row.qty,
				"rate": row.rate,
				"amount": row.amount,
				"details": (row.details or "").splitlines(),
			}
			for row in bill.items
		],
		"payments": [
			{
				"mode": row.mode_of_payment,
				"amount": row.amount,
				"tendered": row.tendered,
				"change": row.change_amount,
				"payer": row.payer,
				"reference": row.reference,
			}
			for row in bill.payments
		],
	}


def checkout_view(order):
	taxes = [
		{"label": tax.description, "rate": tax.rate, "inclusive": tax.inclusive} for tax in billing.tax_rows()
	]
	return {
		"order": view(order),
		"bills": [bill_view(bill) for bill in billing.bills_of(order.name)],
		"taxes": taxes,
		**billing.preview(order),
	}


@api("split_bill", write=True)
def open_checkout(order):
	"""The bills of an order. Makes a single full bill when there is none yet."""
	document = orders.load(order, allow_closed=True)
	if document.status in orders.OPEN:
		billing.ensure_bills(document)
	return checkout_view(document)


@api("split_bill", write=True)
def split(order, mode, groups=None):
	document = orders.load(order)
	billing.split(document, mode, parse(groups, []))
	return checkout_view(document)


@api("discount", write=True)
def set_discount(order, kind, value, reason=None):
	document = orders.load(order)
	billing.set_discount(document, kind, value, reason)
	orders.save(document)
	billing.ensure_bills(document)
	return checkout_view(document)


@api("take_payment", write=True)
def pay(order, bill, payments):
	"""payments: [{mode, amount, payer, reference, client_id}]. Safe to send twice."""
	document = orders.load(order, allow_closed=True)
	paid, tickets = billing.pay(document, bill, parse(payments, []))
	return {**checkout_view(document), "bill": bill_view(paid), "tickets": [ticket_view(t) for t in tickets]}


@api("take_payment", write=True)
def close_free_bill(order, bill):
	document = orders.load(order)
	paid, tickets = billing.settle_free_bill(document, bill)
	return {**checkout_view(document), "bill": bill_view(paid), "tickets": [ticket_view(t) for t in tickets]}


@api("refund", write=True)
def refund(bill, reason):
	return bill_view(billing.refund(bill, reason))


@api("view_reports")
def booking_problems():
	"""Paid bills that ERPNext did not accept yet."""
	return frappe.get_all(
		"Resto Bill",
		filters={"invoice_status": "Failed"},
		fields=["name", "token", "total", "invoice_error", "invoice_attempts", "paid_at"],
		order_by="paid_at desc",
		limit=50,
	)


@api("refund", write=True)
def retry_booking():
	frappe.enqueue(
		"resto_pos.invoicing.retry_invoices", queue="default", force=True, job_id="resto_pos_retry", deduplicate=True
	)
	return cint(frappe.db.count("Resto Bill", {"invoice_status": ["in", ("Failed", "Pending")]}))
