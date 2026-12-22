import frappe
from frappe.utils import cint

from resto_pos import shifts
from resto_pos.permissions import can, require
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
		"expected": shifts.expected(shift) if open_now else {row.mode_of_payment: row.expected for row in shift.counts},
		"counted": {row.mode_of_payment: row.counted for row in shift.counts},
		"movements": [
			{"direction": row.direction, "amount": row.amount, "reason": row.reason, "at": str(row.at)[:16]}
			for row in shift.movements
		],
	}


@api("run_shift")
def get_shifts():
	"""My open shift, and for supervisors everyone's recent shifts."""
	mine = frappe.db.get_value("Resto Shift", {"cashier": frappe.session.user, "status": "Open"})
	result = {"mine": view(frappe.get_doc("Resto Shift", mine)) if mine else None, "team": []}
	if can("approve_shift"):
		names = frappe.get_all("Resto Shift", pluck="name", order_by="opened_at desc", limit=30)
		result["team"] = [view(frappe.get_doc("Resto Shift", name)) for name in names]
	return result


@api("run_shift", write=True)
def open_shift(opening_float=0):
	return view(shifts.open_shift(opening_float))


def load_allowed(name):
	shift = shifts.load(name)
	if shift.cashier != frappe.session.user:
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
