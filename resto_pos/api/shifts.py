import frappe
from frappe.utils import cint, now_datetime

from resto_pos import shifts
from resto_pos.billing import open_shift_name
from resto_pos.orders import OPEN
from resto_pos.permissions import ROLES, can, require
from resto_pos.utils import api, parse


def view(shift):
	open_now = shift.status == "Open"
	return {
		"name": shift.name,
		"cashier": frappe.get_cached_value("User", shift.cashier, "full_name"),
		"mine": shift.cashier == frappe.session.user,
		"status": shift.status,
		"opened_at": str(shift.opened_at)[:16],
		"closed_at": str(shift.closed_at)[:16] if shift.closed_at else None,
		"opening_float": shift.opening_float,
		"difference": shift.difference,
		"closing_note": shift.closing_note,
		"approval_note": shift.approval_note,
		"closed_by": frappe.get_cached_value("User", shift.closed_by, "full_name") if shift.closed_by else None,
		"opening_entry": shift.opening_entry,
		"closing_entry": shift.closing_entry,
		"entry_error": shift.entry_error if shift.entry_status == "Waiting" else None,
		"expected": shifts.expected(shift) if open_now else {row.mode_of_payment: row.expected for row in shift.counts},
		"counted": {row.mode_of_payment: row.counted for row in shift.counts},
		"movements": [
			{"direction": row.direction, "amount": row.amount, "reason": row.reason, "at": str(row.at)[:16]}
			for row in shift.movements
		],
	}


@api("run_shift")
def get_shifts():
	"""The open shift, and for supervisors everyone's recent shifts."""
	name = open_shift_name()
	result = {"open": view(frappe.get_doc("Resto Shift", name)) if name else None, "team": []}
	if can("approve_shift"):
		names = frappe.get_all("Resto Shift", pluck="name", order_by="opened_at desc", limit=30)
		result["team"] = [view(frappe.get_doc("Resto Shift", name)) for name in names]
	else:
		names = frappe.get_all(
			"Resto Shift",
			{"cashier": frappe.session.user, "status": ["!=", "Open"]},
			pluck="name",
			order_by="opened_at desc",
			limit=15,
		)
		result["past"] = [view(frappe.get_doc("Resto Shift", name)) for name in names]
	result["open_orders"] = frappe.db.count("Resto Order", {"status": ["in", OPEN]})
	return result


@api("run_shift")
def report(shift):
	"""What was sold and paid in one shift, for the closing report."""
	document = frappe.get_doc("Resto Shift", shift)
	if document.status != "Open" and document.cashier != frappe.session.user:
		require("approve_shift")
	bills = frappe.db.sql(
		"""select b.name, b.token, b.label, b.order_type, b.table_no, b.total, b.discount, b.tax,
			b.service_charge, b.delivery_charge, b.status, b.return_of, b.resto_order, sum(p.amount) as taken
		from `tabResto Bill` b join `tabResto Bill Payment` p on p.parent = b.name
		where p.shift = %s group by b.name order by min(p.paid_at)""",
		shift,
		as_dict=True,
	)
	types = {}
	for bill in bills:
		row = types.setdefault(bill.order_type, {"order_type": bill.order_type, "bills": 0, "taken": 0})
		row["bills"] += 0 if bill.return_of else 1
		row["taken"] += bill.taken
	refunds = frappe.db.sql(
		"select count(*), coalesce(sum(paid), 0) from `tabResto Bill` where refund_shift = %s and status = 'Refunded'",
		shift,
	)[0]
	people = frappe.db.sql(
		"""select coalesce(u.full_name, p.cashier) as name, p.mode_of_payment as mode, sum(p.amount) as amount
		from `tabResto Bill Payment` p left join `tabUser` u on u.name = p.cashier
		where p.shift = %s group by p.cashier, p.mode_of_payment order by name, mode""",
		shift,
		as_dict=True,
	)
	sold = [bill for bill in bills if bill.status != "Refunded"]
	return {
		**view(document),
		"printed_at": str(now_datetime())[:16],
		"bills": bills,
		"types": list(types.values()),
		"people": people,
		"taken": sum(bill.taken for bill in bills),
		"discount": sum(bill.discount for bill in sold),
		"tax": sum(bill.tax for bill in sold),
		"refunds": {"count": refunds[0], "amount": refunds[1]},
	}


@api("view_floor")
def who_opens():
	"""Names of the people who may open the shift, for everyone who is waiting for it."""
	users = frappe.db.sql(
		"""select distinct u.name, u.full_name from `tabUser` u join `tabHas Role` h on h.parent = u.name
		where u.enabled = 1 and h.parenttype = 'User' and h.role in %s order by u.full_name limit 50""",
		[ROLES],
		as_dict=True,
	)
	return [user.full_name for user in users if can("run_shift", user.name)][:6]


@api("run_shift", write=True)
def open_shift(opening_float=0):
	return view(shifts.open_shift(opening_float))


def load_allowed(name):
	shift = shifts.load(name)
	if shift.status != "Open" and shift.cashier != frappe.session.user:
		require("approve_shift")
	return shift


@api("run_shift", write=True)
def move_cash(shift, direction, amount, reason):
	return view(shifts.move_cash(load_allowed(shift), direction, amount, reason))


@api("run_shift", write=True)
def close_shift(shift, counted, note=None):
	return view(shifts.close_shift(load_allowed(shift), parse(counted, {}), note))


@api("approve_shift", write=True)
def approve_shift(shift, note=None):
	return view(shifts.approve_shift(shifts.load(shift), note))


@api("approve_shift")
def waiting():
	return cint(frappe.db.count("Resto Shift", {"status": "Closed"}))
