import frappe
from frappe import _
from frappe.sessions import delete_session
from frappe.utils import now_datetime

from resto_pos import pin
from resto_pos.utils import api, read_committed


@frappe.whitelist(allow_guest=True, methods=["POST"])
def sign_in(user, code):
	"""Sign in on a device that a manager has set up for PINs."""
	read_committed()
	device = pin.known_device()
	if not device:
		frappe.throw(_("PINs do not work on this device yet. Sign in with your password."), frappe.PermissionError)
	result = pin.try_pin(user, code)
	if not result["ok"]:
		return {"ok": False, "message": result["message"]}
	frappe.db.set_value("Resto POS Device", device, "last_used", now_datetime(), update_modified=False)
	if frappe.session.user != "Guest":
		delete_session(frappe.session.sid, user=frappe.session.user, reason="Another person signed in with a PIN")
	frappe.local.login_manager.login_as(result["user"])
	return {"ok": True}


@api("manage_staff", write=True)
def set_pin(user, code):
	pin.set_pin(user, code)


@api("manage_staff", write=True)
def remove_pin(user):
	pin.remove_pin(user)


@api("manage_staff")
def get_devices():
	this = pin.known_device()
	rows = frappe.get_all("Resto POS Device", fields=["name", "label", "last_used"], order_by="label asc")
	for row in rows:
		row.this = row.name == this
		row.last_used = str(row.last_used)[:16] if row.last_used else None
	return rows


@api("manage_staff", write=True)
def add_device(label):
	pin.add_device(label)


@api("manage_staff", write=True)
def remove_device(name):
	"""PINs stop working there at once, for example when a tablet is lost."""
	frappe.delete_doc("Resto POS Device", name, ignore_permissions=True, force=True)
