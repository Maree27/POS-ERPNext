import functools
from contextlib import contextmanager

import frappe
from frappe import _
from frappe.realtime import get_doctype_room
from frappe.utils import add_to_date, cint, flt, get_datetime, getdate, now_datetime

from resto_pos.permissions import require

SEQUENCES = {"Resto Order": "ORD", "Resto KOT": "KOT", "Resto Bill": "BILL", "Resto Shift": "SHIFT"}
MAX_TRIES = 4


def api(capability, write=False):
	"""Whitelist a function for users with `capability`.

	Writes are POST only, see the latest committed data, and are run again when MariaDB picks them
	as a deadlock victim, which can happen when many devices work at once.
	"""

	def decorator(fn):
		@functools.wraps(fn)
		def wrapper(*args, **kwargs):
			require(capability)
			if not write:
				return fn(*args, **kwargs)
			for attempt in range(1, MAX_TRIES + 1):
				read_committed()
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


def read_committed():
	"""Start a transaction in which every read sees the latest committed rows.

	Under MariaDB's default level, a request that waited for a lock would go on with the old data it
	saw before waiting, and locking empty child tables would make unrelated bills deadlock.
	Call this before the first write only: it ends the running transaction.
	"""
	if frappe.in_test:
		return
	# The level applies from the next transaction, which commit starts. Frappe opens a new
	# connection for every request and job, so nothing else is affected.
	frappe.db.sql("set session transaction isolation level read committed")
	frappe.db.commit()  # nosemgrep: nothing has been written yet


def lock(doctype, name):
	"""Load a document and hold its row until the transaction ends. See `read_committed`."""
	if not frappe.db.get_value(doctype, name, "name", for_update=True):
		frappe.throw(_("This changed on another device. Refresh and try again."), frappe.DoesNotExistError)
	return frappe.get_doc(doctype, name)


def money(value):
	return flt(value, 2)


def business_date(moment=None):
	"""The trading day a moment belongs to. A night after midnight can count for the day before."""
	hours = min(12, max(0, cint(settings().day_ends_at)))
	return str(getdate(add_to_date(moment or now_datetime(), hours=-hours)))


def day_bounds(start, end):
	"""First and last moment of a range of trading days, for tables that only store a time."""
	hours = min(12, max(0, cint(settings().day_ends_at)))
	return add_to_date(get_datetime(start), hours=hours), add_to_date(get_datetime(end), days=1, hours=hours)


def notify(kind, **data):
	"""Tell every open screen that something changed. Sent only once the change is committed."""
	if frappe.flags.resto_quiet:
		return

	def publish():
		revision = bump_revision()
		if kind == "menu":
			frappe.cache.set(_menu_key(), revision)
		frappe.publish_realtime(
			"resto_update", {"kind": kind, "revision": revision, **data}, room=get_doctype_room("Resto Order")
		)

	frappe.db.after_commit.add(publish)


@contextmanager
def quiet(*kinds):
	"""Hold back the news of many small changes, and send `kinds` once at the end."""
	frappe.flags.resto_quiet = True
	try:
		yield
	finally:
		frappe.flags.resto_quiet = False
		for kind in kinds:
			notify(kind)


def commit():
	"""Keep what a long job has done so far. Tests stay in their one transaction."""
	if not frappe.in_test:
		frappe.db.commit()  # nosemgrep: long jobs must not hold locks or lose finished rows


def _revision_key():
	return frappe.cache.make_key("resto_pos_revision")


def _menu_key():
	return frappe.cache.make_key("resto_pos_menu_revision")


def menu_revision():
	"""The revision at which the menu last changed."""
	return cint(frappe.cache.get(_menu_key()))


def bump_revision():
	return frappe.cache.incr(_revision_key())


def revision():
	return cint(frappe.cache.get(_revision_key()))


def seconds_since(value, now=None):
	return max(0, int(((now or now_datetime()) - value).total_seconds())) if value else None


@contextmanager
def as_system():
	"""Book stock and accounts that the signed in person has no ERPNext rights to touch directly.

	The capability check on the API call has already passed. The session is put back as it was.
	"""
	session, form = dict(frappe.local.session), frappe.local.form_dict
	frappe.set_user("Administrator")
	try:
		yield
	finally:
		frappe.set_user(session["user"])
		frappe.local.session.update(session)
		frappe.local.form_dict = form
