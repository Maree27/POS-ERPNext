"""Signing in with a 4-digit PIN.

Four digits are easy to guess, so a PIN only works on a device that a manager has set up: that
device keeps a long secret in a cookie the page cannot read. Wrong tries lock the PIN for a while,
and after many of them until a manager sets a new one. System Managers always need their password.
"""

import hashlib
import re
import secrets

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, cstr, get_datetime, now_datetime
from frappe.utils.password import check_password, delete_all_passwords_for, update_password

from resto_pos.permissions import ROLES, capabilities

COOKIE = "resto_device"
COOKIE_DAYS = 365
TRIES = 5  # then wait
WAIT_MINUTES = 10
MOST_TRIES = 15  # then a manager has to set a new PIN
TOO_EASY = {"1234", "4321", *(str(digit) * 4 for digit in range(10))}


def digest(token):
	return hashlib.sha256(cstr(token).encode()).hexdigest()


def known_device():
	"""The Resto POS Device this browser was set up as, or None."""
	request = getattr(frappe.local, "request", None)
	token = request.cookies.get(COOKIE) if request else None
	return frappe.db.get_value("Resto POS Device", {"token_hash": digest(token)}) if token else None


def add_device(label):
	label = cstr(label).strip()[:80]
	if not label:
		frappe.throw(_("Give this device a name, such as Counter or Tablet 2."))
	token = secrets.token_urlsafe(32)
	old = known_device()
	doc = frappe.get_doc("Resto POS Device", old) if old else frappe.new_doc("Resto POS Device")
	doc.update({"label": label, "token_hash": digest(token), "added_by": frappe.session.user, "last_used": now_datetime()})
	doc.save(ignore_permissions=True)
	frappe.local.cookie_manager.set_cookie(COOKIE, token, httponly=True, max_age=COOKIE_DAYS * 86400)


def may_use(user):
	"""PINs are for restaurant staff. An account that can change all of ERPNext needs its password."""
	enabled = frappe.db.get_value("User", user, "enabled")
	return bool(
		enabled
		and user not in ("Administrator", "Guest")
		and "System Manager" not in frappe.get_roles(user)
		and capabilities(user)
	)


def set_pin(user, pin):
	pin = cstr(pin).strip()
	if not re.fullmatch(r"[0-9]{4}", pin):
		frappe.throw(_("A PIN has 4 digits."))
	if pin in TOO_EASY:
		frappe.throw(_("This PIN is too easy to guess. Choose another one."))
	if not may_use(user):
		frappe.throw(_("Only staff with a restaurant role can have a PIN. System Managers sign in with their password."))
	if frappe.db.exists("Resto Staff PIN", user):
		frappe.db.set_value("Resto Staff PIN", user, {"failed": 0, "locked_until": None})
	else:
		frappe.get_doc({"doctype": "Resto Staff PIN", "user": user}).insert(ignore_permissions=True)
	update_password(user, pin, "Resto Staff PIN", "pin")


def remove_pin(user):
	if frappe.db.exists("Resto Staff PIN", user):
		frappe.delete_doc("Resto Staff PIN", user, ignore_permissions=True, force=True)
		delete_all_passwords_for("Resto Staff PIN", user)


def people():
	"""Who can sign in with a PIN, for the sign-in screen."""
	found = frappe.get_all("Resto Staff PIN", pluck="name")
	names = [user for user in found if may_use(user)]
	rows = frappe.get_all("User", {"name": ["in", names or [""]]}, ["name", "full_name"], order_by="full_name asc")
	for row in rows:
		held = set(frappe.get_roles(row.name))
		row.role = ", ".join(role.removeprefix("Resto ") for role in ROLES if role in held)
	return rows


def try_pin(user, pin):
	"""{ok} or why not. The caller must not raise on a wrong PIN, or the count would be lost."""
	row = frappe.db.get_value("Resto Staff PIN", user, ["name", "failed", "locked_until"], as_dict=True, for_update=True)
	if not row or not may_use(row.name):
		return {"ok": False, "message": _("This person has no PIN. Sign in with the password.")}
	if cint(row.failed) >= MOST_TRIES:
		return {"ok": False, "message": _("Too many wrong tries. A manager has to set a new PIN.")}
	if row.locked_until and get_datetime(row.locked_until) > now_datetime():
		minutes = int((get_datetime(row.locked_until) - now_datetime()).total_seconds() // 60) + 1
		return {"ok": False, "message": _("Too many wrong tries. Try again in {0} minutes, or use the password.").format(minutes)}
	try:
		check_password(row.name, cstr(pin), "Resto Staff PIN", "pin", delete_tracker_cache=False)
	except frappe.AuthenticationError:
		failed = cint(row.failed) + 1
		wait = add_to_date(now_datetime(), minutes=WAIT_MINUTES) if failed % TRIES == 0 else None
		frappe.db.set_value("Resto Staff PIN", row.name, {"failed": failed, "locked_until": wait})
		return {"ok": False, "message": _("Wrong PIN. Try again.")}
	frappe.db.set_value("Resto Staff PIN", row.name, {"failed": 0, "locked_until": None})
	return {"ok": True, "user": row.name}
