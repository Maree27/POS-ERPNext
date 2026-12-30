"""Mirrors every shift in ERPNext: a POS Opening Entry when it opens, a POS Closing Entry when it closes.

The money in both comes from the shift itself, so ERPNext shows the same expected and counted amounts.
The closing entry lists the Sales Invoices that are booked already. It creates no invoices, so nothing
is counted twice. It waits until every sale of the shift is booked, and a problem never holds up the
restaurant: the shift keeps the reason and the scheduler tries again.
"""

import frappe
from frappe import _
from frappe.utils import cstr, flt, get_datetime, get_time
from frappe.utils.synchronization import filelock

from resto_pos.billing import is_cash
from resto_pos.orders import OPEN
from resto_pos.utils import as_system, notify, profile, read_committed, settings


class NotYet(Exception):
	"""Something else has to happen first."""


def queue():
	frappe.enqueue("resto_pos.shift_entries.sync", queue="default", enqueue_after_commit=True)


def sync():
	"""Create what is missing in ERPNext, oldest shift first."""
	if not settings().pos_profile:
		return
	with filelock("resto_pos_shift_entries", timeout=60):
		read_committed()
		for name in frappe.get_all("Resto Shift", {"entry_status": "Waiting"}, pluck="name", order_by="opened_at asc"):
			frappe.db.savepoint("resto_shift_entry")
			error = None
			try:
				mirror(name)
			except NotYet as reason:
				error = cstr(reason)
			except Exception as problem:
				frappe.db.rollback(save_point="resto_shift_entry")
				frappe.clear_messages()
				error = frappe.utils.strip_html(str(problem))[:500] or type(problem).__name__
			if cstr(frappe.db.get_value("Resto Shift", name, "entry_error")) != cstr(error):
				frappe.db.set_value("Resto Shift", name, "entry_error", error, update_modified=False)
				notify("shift", shift=name)
			if not frappe.in_test:
				frappe.db.commit()  # nosemgrep: each shift is complete on its own


def mirror(name):
	shift = frappe.get_doc("Resto Shift", name)
	with as_system():
		entry = opening_entry(shift)
		if shift.status == "Open":
			return
		closing = entry.pos_closing_entry if entry.status == "Closed" else make_closing(shift, entry)
	shift.db_set({"closing_entry": closing, "entry_status": "Done"}, update_modified=False)
	notify("shift", shift=name)


def opening_entry(shift):
	"""The POS Opening Entry of a shift, made when it is missing."""
	if shift.opening_entry:
		entry = frappe.get_doc("POS Opening Entry", shift.opening_entry)
		if entry.docstatus == 1:
			return entry
	pos = profile()
	found = frappe.db.get_value("POS Opening Entry", {"pos_profile": pos.name, "status": "Open", "docstatus": 1})
	if found and frappe.db.exists("Resto Shift", {"opening_entry": found, "name": ["!=", shift.name]}):
		raise NotYet(_("Waits until the shift before it is closed in ERPNext."))
	if found:
		# Somebody opened it in ERPNext already.
		entry = frappe.get_doc("POS Opening Entry", found)
	else:
		entry = frappe.new_doc("POS Opening Entry")
		entry.update(
			{
				"company": pos.company,
				"pos_profile": pos.name,
				"user": shift.cashier,
				"period_start_date": shift.opened_at,
				"posting_date": shift.opened_at.date(),
			}
		)
		for row in pos.payments:
			entry.append(
				"balance_details",
				{"mode_of_payment": row.mode_of_payment, "opening_amount": opening_of(shift, row.mode_of_payment)},
			)
		entry.flags.ignore_permissions = True
		entry.insert()
		entry.submit()
		entry.db_set("owner", shift.cashier, update_modified=False)
	shift.db_set("opening_entry", entry.name, update_modified=False)
	notify("shift", shift=shift.name)
	return entry


def opening_of(shift, mode):
	return flt(shift.opening_float) if is_cash(mode) else 0


def make_closing(shift, entry):
	from erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry import make_closing_entry_from_opening

	waiting = unbooked(shift)
	if waiting:
		raise NotYet(_("Waits until {0} paid orders are booked as Sales Invoices.").format(waiting))
	invoices = invoices_of(shift, entry)
	for invoice in invoices:
		# ERPNext only takes invoices of the person who opened the session.
		frappe.db.set_value(
			"Sales Invoice", invoice.name, {"is_created_using_pos": 1, "owner": entry.user}, update_modified=False
		)
	closing = make_closing_entry_from_opening(entry)
	listed = {row.sales_invoice for row in closing.sales_invoices}
	for invoice in invoices:
		if invoice.name in listed:
			continue
		# Paid before this shift, but booked after the last closing.
		closing.append("sales_invoices", {"sales_invoice": invoice.name, **{field: invoice[field] for field in LISTED}})
		closing.grand_total += flt(invoice.grand_total)
		closing.net_total += flt(invoice.net_total)
		closing.total_quantity += flt(invoice.total_qty)
		closing.total_taxes_and_charges += flt(invoice.total_taxes_and_charges)
	closing.update(
		{
			"period_end_date": shift.closed_at,
			"posting_date": shift.closed_at.date(),
			"posting_time": get_time(shift.closed_at),
			"payment_reconciliation": [],
		}
	)
	for row in shift.counts:
		closing.append(
			"payment_reconciliation",
			{
				"mode_of_payment": row.mode_of_payment,
				"opening_amount": opening_of(shift, row.mode_of_payment),
				"expected_amount": row.expected,
				"closing_amount": row.counted,
				"difference": row.difference,
			},
		)
	closing.flags.ignore_permissions = True
	closing.insert()
	closing.submit()
	closing.db_set("owner", shift.closed_by or shift.cashier, update_modified=False)
	return closing.name


def unbooked(shift):
	"""Finished orders with money of this shift that ERPNext does not have yet."""
	return frappe.db.sql(
		"""select count(distinct b.resto_order) from `tabResto Bill` b join `tabResto Order` o on o.name = b.resto_order
		where b.invoice_status in ('Pending', 'Failed')
			and (o.status not in %(open)s or o.payment_status = 'Paid' or b.status = 'Refunded')
			and (b.refund_shift = %(shift)s or exists (
				select 1 from `tabResto Bill Payment` p where p.parent = b.name and p.shift = %(shift)s
			))""",
		{"open": OPEN, "shift": shift.name},
	)[0][0]


LISTED = ("posting_date", "grand_total", "customer", "is_return", "return_against")


def invoices_of(shift, entry):
	"""Restaurant invoices of this shift, and older ones that were booked after the last closing."""
	last = frappe.db.sql(
		"""select max(c.creation) from `tabPOS Closing Entry` c
		join `tabResto Shift` s on s.closing_entry = c.name where c.docstatus = 1"""
	)[0][0]
	start = min(get_datetime(entry.period_start_date), shift.opened_at)
	return frappe.db.sql(
		"""select name, posting_date, grand_total, net_total, total_qty, total_taxes_and_charges, customer, is_return,
			return_against
		from `tabSales Invoice`
		where docstatus = 1 and is_pos = 1 and pos_profile = %(profile)s and coalesce(pos_closing_entry, '') = ''
			and coalesce(resto_order, '') != '' and timestamp(posting_date, posting_time) <= %(end)s
			and (timestamp(posting_date, posting_time) >= %(start)s or (creation >= %(late)s and exists (
				select 1 from `tabResto Bill` b
				join `tabResto Shift` s on s.entry_status != '' and (s.name = b.refund_shift or s.name in (
					select p.shift from `tabResto Bill Payment` p where p.parent = b.name
				))
				where b.invoice = `tabSales Invoice`.name or b.credit_note = `tabSales Invoice`.name
			)))
		order by posting_date, posting_time, name""",
		{"profile": entry.pos_profile, "start": start, "end": shift.closed_at, "late": last or shift.closed_at},
		as_dict=True,
	)
