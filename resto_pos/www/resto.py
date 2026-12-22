import frappe

from resto_pos.api.boot import boot_data
from resto_pos.permissions import capabilities, left_out

no_cache = 1


def get_context(context):
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = "/login?redirect-to=/resto"
		raise frappe.Redirect
	context.no_access = not capabilities()
	context.left_out = left_out(frappe.session.user)
	context.csrf_token = frappe.sessions.get_csrf_token()
	context.boot = {} if context.no_access else boot_data()
	context.lang = frappe.local.lang
	frappe.db.commit()  # nosemgrep: a new CSRF token must be stored before the page is used
	return context
