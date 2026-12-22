"""Work that a device did without a connection, sent once it is back.

Every call can be repeated: orders, dishes and payments carry ids made on the device, so an answer
that got lost never doubles anything.
"""

from pathlib import Path

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, cstr, get_datetime, now_datetime
from werkzeug.wrappers import Response

from resto_pos import billing, kitchen, orders
from resto_pos.api.orders import place, view
from resto_pos.utils import api, parse

MAX_AGE_DAYS = 7


@frappe.whitelist(allow_guest=True, methods=["GET"])
def worker():
	"""The service worker. It is served here because /assets cannot send the scope header."""
	source = Path(frappe.get_app_path("resto_pos", "public", "js", "offline_worker.js")).read_text()
	return Response(
		source,
		content_type="text/javascript; charset=utf-8",
		headers={"Service-Worker-Allowed": "/resto", "Cache-Control": "no-cache"},
	)


def moment(seconds_ago):
	"""When it happened, from the age the device reports, so a wrong device clock does no harm."""
	age = min(max(0, cint(seconds_ago)), MAX_AGE_DAYS * 86400)
	return add_to_date(now_datetime(), seconds=-age)


def find(order=None, client_id=None):
	name = order or (client_id and frappe.db.get_value("Resto Order", {"client_id": client_id}))
	if not name:
		frappe.throw(_("The order itself has not arrived yet. Send that first."))
	return name


@api("take_order", write=True)
def submit(details=None, order=None, client_id=None, lines=None, reservation=None, age=0, ref=None):
	"""A new order, or more dishes for one. `client_id` names an order that also began offline."""
	details = parse(details, {})
	offline = frappe._dict(at=moment(age), ref=cstr(ref)[:20])
	if order or client_id:
		order = find(order, client_id)
	return place(details, parse(lines, []), order, True, reservation, offline)


@api("take_payment", write=True)
def pay(payments, order=None, client_id=None, age=0):
	"""Payments for everything still open on an order."""
	payments = parse(payments, [])
	document = orders.load(find(order, client_id), allow_closed=True)
	known = {row.client_id for bill in billing.bills_of(document.name) for row in bill.payments}
	payments = [row for row in payments if row.get("client_id") not in known]
	if not payments:
		return view(document)
	if document.status not in orders.OPEN or orders.is_paid(document):
		frappe.throw(_("Order {0} was already paid on another device.").format(document.token))
	if billing.has_paid_bills(document):
		frappe.throw(_("Order {0} was partly paid on another device. Take the rest there.").format(document.token))
	billing.split(document, "single")
	bill = next(bill for bill in billing.bills_of(document.name) if bill.status == "Unpaid")
	billing.pay(document, bill.name, payments, moment=get_datetime(moment(age)))
	return view(document)


@api("serve", write=True)
def finish(order=None, client_id=None):
	"""The food of an order taken offline was already handed over."""
	document = orders.load(find(order, client_id), allow_closed=True)
	if document.status in orders.OPEN:
		kitchen.finish_order(document)
	return view(document)
