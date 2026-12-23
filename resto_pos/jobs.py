"""Long work that runs in the background while the screen shows how far it is.

One job of a kind runs at a time. Its state stays readable for a day, so someone who left the screen
still finds the result.
"""

import time

import frappe
from frappe import _

from resto_pos.utils import commit

KEEP = 86400
# A job that has said nothing for this long was stopped, for example by a restart.
SILENT = 900


def key(kind):
	return f"resto_pos_job:{kind}"


def state(kind):
	found = frappe.cache.get_value(key(kind), expires=True, use_local_cache=False) or {}
	if running(found) and time.time() - found["at"] > SILENT:
		found.update({"status": "failed", "error": _("It stopped before it was done. Start it again.")})
	return found


def running(found):
	return found.get("status") in ("queued", "running")


def put(kind, **values):
	frappe.cache.set_value(key(kind), {**values, "at": time.time()}, expires_in_sec=KEEP)


def start(kind, method, action, **kwargs):
	"""Queue `method`. It gets a `step(done, total)` function and returns what the screen shows."""
	if running(state(kind)):
		frappe.throw(_("This is already running. Wait until it is done."))
	put(kind, status="queued", action=action)
	frappe.enqueue(
		"resto_pos.jobs.run",
		queue="long",
		timeout=3600,
		enqueue_after_commit=True,
		kind=kind,
		target=method,
		action=action,
		kwargs=kwargs,
	)
	return state(kind)


def run(kind, target, action, kwargs):
	def step(done, total):
		put(kind, status="running", action=action, done=done, total=total)

	step(0, 0)
	try:
		result = frappe.get_attr(target)(step=step, **kwargs)
		commit()
	except Exception as error:
		frappe.db.rollback()
		frappe.log_error(f"Resto POS: {action} failed")
		commit()
		put(kind, status="failed", action=action, error=str(error)[:500] or type(error).__name__)
		return
	put(kind, status="done", action=action, result=result)
