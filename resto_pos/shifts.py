"""Cash shifts: opening float, cash in and out, closing count and approval."""

import frappe
from frappe import _
from frappe.utils import cstr, flt, now_datetime

from resto_pos.billing import is_cash
from resto_pos.utils import lock, money, notify, profile


def open_shift(opening_float):
	user = frappe.session.user
	# Lock the user row so a double tap cannot open two shifts.
	frappe.db.get_value("User", user, "name", for_update=True)
	if frappe.db.exists("Resto Shift", {"cashier": user, "status": "Open"}):
		frappe.throw(_("You already have an open shift."))
	if flt(opening_float) < 0:
		frappe.throw(_("The opening float cannot be negative."))
	shift = frappe.new_doc("Resto Shift")
	shift.update({"cashier": user, "status": "Open", "opened_at": now_datetime(), "opening_float": money(opening_float)})
	return save(shift)


def save(shift):
	shift.flags.ignore_permissions = True
	shift.save()
	notify("shift", shift=shift.name)
	return shift


def move_cash(shift, direction, amount, reason):
	if direction not in ("In", "Out"):
		frappe.throw(_("Choose cash in or cash out."))
	if shift.status != "Open":
		frappe.throw(_("This shift is closed."))
	if flt(amount) <= 0 or not cstr(reason).strip():
		frappe.throw(_("Enter an amount and a reason."))
	if direction == "Out" and flt(amount) > expected_cash(shift):
		frappe.throw(_("The drawer does not hold that much cash."))
	shift.append(
		"movements",
		{
			"direction": direction,
			"amount": money(amount),
			"reason": cstr(reason).strip()[:140],
			"by_user": frappe.session.user,
			"at": now_datetime(),
		},
	)
	return save(shift)


def expected(shift):
	"""{mode: amount the shift should hand over}"""
	result = {row.mode_of_payment: 0.0 for row in profile().payments}
	for mode, amount in frappe.db.sql(
		"select mode_of_payment, sum(amount) from `tabResto Bill Payment` where shift = %s group by mode_of_payment",
		shift.name,
	):
		result[mode] = result.get(mode, 0) + flt(amount)
	for mode, amount in frappe.db.sql(
		"""select p.mode_of_payment, sum(p.amount) from `tabResto Bill` b
		join `tabResto Bill Payment` p on p.parent = b.name
		where b.refund_shift = %s and b.status = 'Refunded' group by p.mode_of_payment""",
		shift.name,
	):
		result[mode] = result.get(mode, 0) - flt(amount)
	cash = cash_mode(result)
	if cash:
		result[cash] += flt(shift.opening_float)
		for row in shift.movements:
			result[cash] += flt(row.amount) if row.direction == "In" else -flt(row.amount)
	return {mode: money(amount) for mode, amount in result.items()}


def cash_mode(modes):
	return next((mode for mode in modes if is_cash(mode)), None)


def expected_cash(shift):
	amounts = expected(shift)
	return amounts.get(cash_mode(amounts), 0)


def close_shift(shift, counted, note):
	if shift.status != "Open":
		frappe.throw(_("This shift is already closed."))
	shift.set("counts", [])
	for mode, amount in expected(shift).items():
		if counted.get(mode) in (None, ""):
			frappe.throw(_("Enter the counted amount for {0}.").format(mode))
		actual = money(counted[mode])
		shift.append(
			"counts",
			{"mode_of_payment": mode, "expected": amount, "counted": actual, "difference": money(actual - amount)},
		)
	shift.update(
		{
			"status": "Closed",
			"closed_at": now_datetime(),
			"closing_note": cstr(note).strip()[:500],
			"difference": money(sum(row.difference for row in shift.counts)),
		}
	)
	return save(shift)


def approve_shift(shift, note):
	if shift.status != "Closed":
		frappe.throw(_("Only a closed shift can be approved."))
	if shift.cashier == frappe.session.user and "System Manager" not in frappe.get_roles():
		frappe.throw(_("Someone else must approve your shift."))
	shift.update(
		{
			"status": "Approved",
			"approved_by": frappe.session.user,
			"approved_at": now_datetime(),
			"approval_note": cstr(note).strip()[:500],
		}
	)
	return save(shift)


def load(name):
	return lock("Resto Shift", name)
