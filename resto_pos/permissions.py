"""Roles and what each of them may do in the POS.

Every API call names one capability. The screens hide what a user may not do, but the check that
counts is `require` on the server.
"""

import frappe
from frappe import _

CAPTAIN = "Resto Captain"
CASHIER = "Resto Cashier"
SUPERVISOR = "Resto Cash Supervisor"
MANAGER = "Resto Manager"
KITCHEN = "Resto Kitchen"

ROLES = (CAPTAIN, CASHIER, SUPERVISOR, MANAGER, KITCHEN)

CAPABILITIES = {
	# floor and orders
	"view_floor": (CAPTAIN, CASHIER, SUPERVISOR, MANAGER),
	"take_order": (CAPTAIN, CASHIER, SUPERVISOR, MANAGER),
	"move_order": (CAPTAIN, SUPERVISOR, MANAGER),
	"serve": (CAPTAIN, CASHIER, SUPERVISOR, MANAGER, KITCHEN),
	"ready_alert": (CAPTAIN,),
	"reserve": (CAPTAIN, CASHIER, SUPERVISOR, MANAGER),
	"void_sent": (MANAGER,),
	"edit_layout": (MANAGER,),
	# kitchen
	"view_kitchen": (CAPTAIN, SUPERVISOR, MANAGER, KITCHEN),
	"run_kitchen": (MANAGER, KITCHEN),
	# money
	"split_bill": (CAPTAIN, CASHIER, SUPERVISOR, MANAGER),
	"take_payment": (CASHIER, SUPERVISOR, MANAGER),
	"discount": (CASHIER, SUPERVISOR, MANAGER),
	"discount_over_limit": (SUPERVISOR, MANAGER),
	"refund": (CASHIER, SUPERVISOR, MANAGER),
	"run_shift": (SUPERVISOR, MANAGER),
	"approve_shift": (SUPERVISOR, MANAGER),
	# back office
	"view_stock": (CAPTAIN, CASHIER, SUPERVISOR, MANAGER),
	"manage_stock": (MANAGER,),
	"toggle_availability": (SUPERVISOR, MANAGER, KITCHEN),
	"view_reports": (SUPERVISOR, MANAGER),
	"view_history": (CASHIER, SUPERVISOR, MANAGER),
	"edit_settings": (MANAGER,),
	"manage_staff": (MANAGER,),
}

# Only while the POS Profile has "Allow User to Edit Discount" on.
DISCOUNTS = ("discount", "discount_over_limit")

# A manager can never lock every manager out of these.
LOCKED = {("edit_settings", MANAGER), ("manage_staff", MANAGER), ("view_floor", MANAGER)}

# How the permission screen describes them: (group, [(capability, what it allows)])
GROUPS = (
	(
		"Floor and orders",
		(
			("view_floor", "See tables and orders"),
			("take_order", "Take orders and add dishes"),
			("move_order", "Move, join, split and merge tables and orders"),
			("serve", "Mark food as served or handed over"),
			("ready_alert", "Get an alert when food is ready to serve"),
			("reserve", "Manage reservations"),
			("void_sent", "Cancel dishes already sent to the kitchen"),
			("view_history", "Look up all previous orders"),
		),
	),
	(
		"Kitchen",
		(
			("view_kitchen", "See the kitchen screen"),
			("run_kitchen", "Accept, reject and cook tickets"),
			("toggle_availability", "Mark dishes sold out"),
		),
	),
	(
		"Money",
		(
			("split_bill", "Open and split bills"),
			("take_payment", "Take payments"),
			("discount", "Give a discount up to the limit"),
			("discount_over_limit", "Give any discount"),
			("refund", "Return dishes and refund bills"),
			("run_shift", "Open and close the shift"),
			("approve_shift", "See and approve every shift"),
		),
	),
	(
		"Back office",
		(
			("view_stock", "See ingredient stock"),
			("manage_stock", "Receive, write off and add ingredients"),
			("view_reports", "See reports"),
			("edit_layout", "Edit the floor plan"),
			("edit_settings", "Change settings and permissions"),
			("manage_staff", "Add staff and give them roles"),
		),
	),
)


def matrix():
	"""{capability: roles}, the defaults above with the changes a manager saved."""
	result = {capability: set(roles) for capability, roles in CAPABILITIES.items()}
	for row in frappe.get_cached_doc("Resto Settings").get("permissions") or []:
		if row.capability not in result or row.role not in ROLES or (row.capability, row.role) in LOCKED:
			continue
		if row.allowed:
			result[row.capability].add(row.role)
		else:
			result[row.capability].discard(row.role)
	return result


def pos_profile():
	"""The chosen POS Profile, or None while the restaurant is not set up."""
	name = frappe.get_cached_doc("Resto Settings").pos_profile
	return frappe.get_cached_doc("POS Profile", name) if name else None


def listed_users():
	"""Users on the POS Profile. An empty list means everyone with a restaurant role, as in ERPNext."""
	pos = pos_profile()
	return {row.user for row in pos.applicable_for_users} if pos else set()


def left_out(user):
	"""True when the POS Profile lists its users and this one is not among them."""
	listed = listed_users()
	return bool(listed) and user not in listed


def capabilities(user=None):
	"""What someone may do: their roles, within what the POS Profile allows."""
	user = user or frappe.session.user
	if user == "Guest":
		return []
	allowed = by_role(user)
	pos = pos_profile()
	if pos and not pos.allow_discount_change:
		allowed = [capability for capability in allowed if capability not in DISCOUNTS]
	return allowed


def discounts_off(user=None):
	"""True when someone's role may give discounts but the POS Profile does not let anybody."""
	pos = pos_profile()
	return bool(pos and not pos.allow_discount_change) and "discount" in by_role(user or frappe.session.user)


def by_role(user):
	roles = set(frappe.get_roles(user))
	if user == "Administrator" or "System Manager" in roles:
		return list(CAPABILITIES)
	if left_out(user):
		return []
	return [capability for capability, allowed in matrix().items() if roles & allowed]


def can(capability, user=None):
	return capability in capabilities(user)


def require(capability):
	if not can(capability):
		if left_out(frappe.session.user) and not by_role(frappe.session.user):
			frappe.throw(_("You are not listed on the POS Profile. Ask a manager."), frappe.PermissionError)
		if capability in DISCOUNTS and capability in by_role(frappe.session.user):
			frappe.throw(_("Discounts are switched off on the POS Profile. A manager can switch them on."), frappe.PermissionError)
		frappe.throw(_("Your role does not allow this. Ask a manager."), frappe.PermissionError)


def has_app_permission():
	return bool(capabilities())
