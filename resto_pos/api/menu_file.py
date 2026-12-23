import base64
import binascii

import frappe
from frappe import _

from resto_pos import jobs, menu_file, menu_sheet
from resto_pos.utils import api

SHOWN = 500


@api("edit_settings")
def download(what="empty"):
	"""The Excel file to fill: empty, with an example menu, or with the menu of today."""
	if what == "current":
		rows = menu_sheet.current()
	elif what == "example":
		from resto_pos.sample_data import menu_rows

		rows = menu_rows()
	else:
		what, rows = "empty", {}
	frappe.response.filename = menu_sheet.file_name(what)
	frappe.response.filecontent = menu_sheet.build(rows)
	frappe.response.type = "binary"


def load(content):
	try:
		data = base64.b64decode((content or "").rsplit(",", 1)[-1], validate=True)
	except (binascii.Error, ValueError):
		frappe.throw(_("The file did not arrive complete. Choose it again."))
	return menu_file.check(*menu_file.read(data))


@api("edit_settings")
def check(content):
	"""What an upload would change. Nothing is saved."""
	found = load(content)
	rows = found["rows"]
	counts = {action: sum(row["action"] == action for row in rows) for action in ("New", "Update", "Same")}
	# Changes first, because a long menu is mostly rows that stay the same.
	rows.sort(key=lambda row: row["action"] == "Same")
	return {
		"counts": counts,
		"rows": rows[:SHOWN],
		"hidden": max(0, len(rows) - SHOWN),
		"problems": found["problems"][:SHOWN],
		"notes": found["notes"],
	}


@api("edit_settings", write=True)
def start(content):
	"""Save the file in the background."""
	found = load(content)
	if found["problems"]:
		frappe.throw(_("Correct the marked rows first."))
	return jobs.start("menu", "resto_pos.api.menu_file.save", "upload", plan=found["plan"])


def save(plan, step):
	result = menu_file.apply(plan, step)
	return {"saved": result["saved"], "failed": result["failed"][:SHOWN]}


@api("edit_settings")
def progress():
	return jobs.state("menu")
