import functools

import frappe
from frappe import _
from frappe.realtime import get_doctype_room
from frappe.utils import cint, flt, now_datetime, today

from resto_pos.permissions import require

SEQUENCES = {"Resto Order": "ORD", "Resto KOT": "KOT", "Resto Bill": "BILL", "Resto Shift": "SHIFT"}
MAX_TRIES = 4


def api(capability, write=False):
	"""Whitelist a function for users with `capability`.

	Writes are POST only and are run again when MariaDB picks them as a deadlock victim, which
	happens now and then when many devices work at once.
	"""

	def decorator(fn):
		@functools.wraps(fn)
		def wrapper(*args, **kwargs):
			require(capability)
			if not write:
				return fn(*args, **kwargs)
			for attempt in range(1, MAX_TRIES + 1):
				try:
					return fn(*args, **kwargs)
				except frappe.QueryDeadlockError:
					frappe.db.rollback()
					if attempt == MAX_TRIES:
						raise

		return frappe.whitelist(methods=["POST"] if write else ["GET", "POST"])(wrapper)

	return decorator


def parse(value, default=None):
	"""Arguments arrive as JSON text from forms and as real lists from JSON bodies."""
	if value in (None, ""):
		return default
	return frappe.parse_json(value)


def settings():
	return frappe.get_cached_doc("Resto Settings")


def profile():
	name = settings().pos_profile
	if not name:
		frappe.throw(_("Choose a POS Profile in Resto Settings first."))
	return frappe.get_cached_doc("POS Profile", name)


def next_name(doctype):
	"""Names come from a database sequence, so saving orders never waits on a shared counter row."""
	return f"{SEQUENCES[doctype]}-{frappe.db.get_next_sequence_val(doctype):07d}"


def create_sequences():
	for doctype in SEQUENCES:
		frappe.db.create_sequence(doctype, check_not_exists=True)


def lock(doctype, name):
	"""Load a document and hold its row until the transaction ends."""
	return frappe.get_doc(doctype, name, for_update=True)


def money(value):
	return flt(value, 2)


def business_date():
	return today()


def notify(kind, **data):
	"""Tell every open screen that something changed. Sent only once the change is committed."""

	def publish():
		revision = bump_revision()
		frappe.publish_realtime(
			"resto_update", {"kind": kind, "revision": revision, **data}, room=get_doctype_room("Resto Order")
		)

	frappe.db.after_commit.add(publish)


def _revision_key():
	return frappe.cache.make_key("resto_pos_revision")


def bump_revision():
	return frappe.cache.incr(_revision_key())


def revision():
	return cint(frappe.cache.get(_revision_key()))


def seconds_since(value, now=None):
	return max(0, int(((now or now_datetime()) - value).total_seconds())) if value else None
