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
	"refund": (SUPERVISOR, MANAGER),
	"run_shift": (CASHIER, SUPERVISOR, MANAGER),
	"approve_shift": (SUPERVISOR, MANAGER),
	# back office
	"view_stock": (CAPTAIN, CASHIER, SUPERVISOR, MANAGER),
	"manage_stock": (MANAGER,),
	"toggle_availability": (SUPERVISOR, MANAGER, KITCHEN),
	"view_reports": (SUPERVISOR, MANAGER),
	"edit_settings": (MANAGER,),
}


def capabilities(user=None):
	user = user or frappe.session.user
	if user == "Guest":
		return []
	roles = set(frappe.get_roles(user))
	if user == "Administrator" or "System Manager" in roles:
		return list(CAPABILITIES)
	return [cap for cap, allowed in CAPABILITIES.items() if roles.intersection(allowed)]


def can(capability, user=None):
	return capability in capabilities(user)


def require(capability):
	if not can(capability):
		frappe.throw(_("Your role does not allow this. Ask a manager."), frappe.PermissionError)


def has_app_permission():
	return bool(capabilities())
