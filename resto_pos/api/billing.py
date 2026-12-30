import frappe
from frappe.utils import cint, get_datetime

from resto_pos import billing, orders, returns
from resto_pos.api.orders import ticket_view, view
from resto_pos.permissions import capabilities
from resto_pos.utils import api, notify, parse, profile


def bill_view(bill):
	return {
		"name": bill.name,
		"label": bill.label,
		"status": bill.status,
		"subtotal": bill.subtotal,
		"item_discount": bill.item_discount,
		"discount": bill.discount,
		"discount_type": bill.discount_type,
		"discount_value": bill.discount_value,
		"discount_reason": bill.discount_reason,
		"service_charge": bill.service_charge,
		"delivery_charge": bill.delivery_charge,
		"tax": bill.tax,
		"rounding": bill.rounding,
		"total": bill.total,
		"paid": bill.paid,
		"paid_at": str(get_datetime(bill.paid_at))[:16] if bill.paid_at else None,
		"cashier": frappe.get_cached_value("User", bill.cashier, "full_name") if bill.cashier else None,
		"invoice": bill.invoice,
		"credit_note": bill.credit_note,
		"refunded_at": str(get_datetime(bill.refunded_at))[:16] if bill.refunded_at else None,
		"refunded_by": frappe.get_cached_value("User", bill.refunded_by, "full_name") if bill.refunded_by else None,
		"refund_reason": bill.refund_reason,
		"items": [
			{
				"name": row.name,
				"row": row.order_item,
				"item_name": row.item_name,
				"seat": row.seat,
				"qty": row.qty,
				"rate": row.rate,
				"amount": row.amount,
				"discount_percent": row.discount_percent,
				"discount": row.discount,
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
def set_discount(order, kind, value, reason=None, bill=None):
	document = orders.load(order)
	billing.set_discount(document, kind, value, reason, bill)
	orders.save(document)
	billing.ensure_bills(document)
	return checkout_view(document)


@api("discount", write=True)
def set_dish_discount(order, row, percent, reason=None, qty=None):
	document = orders.load(order)
	billing.set_dish_discount(document, row, percent, reason, qty)
	orders.save(document)
	billing.ensure_bills(document)
	return checkout_view(document)


@api("edit_settings", write=True)
def switch_on_discounts():
	"""Turn on "Allow User to Edit Discount" on the POS Profile, which ERPNext leaves off for a new one."""
	name = profile().name
	frappe.db.set_value("POS Profile", name, "allow_discount_change", 1)
	frappe.clear_document_cache("POS Profile", name)
	notify("permissions")
	return capabilities()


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


@api("refund")
def get_return(order):
	"""The paid bills of a finished order, to choose what comes back."""
	document = frappe.get_doc("Resto Order", order)
	return {"bills": [bill_view(bill) for bill in billing.bills_of(document.name) if bill.status == "Paid"]}


@api("refund")
def preview_return(picks):
	"""What the guest gets back for these dishes. picks: [{bill, line, qty, of}]"""
	by_bill = {}
	for pick in parse(picks, []):
		by_bill.setdefault(pick["bill"], []).append(pick)
	total = 0
	for name, chosen in by_bill.items():
		bill = frappe.get_doc("Resto Bill", name)
		total += returns.share_of(bill, returns.chosen(bill, chosen))["total"]
	return {"total": total}


@api("refund", write=True)
def return_items(order, picks, reason, mode=None):
	document = orders.load(order, allow_closed=True)
	made = returns.give_back(document, parse(picks, []), reason, mode)
	return {**checkout_view(document), "returned": [bill_view(bill) for bill in made]}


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
