import frappe

from resto_pos import jobs, sample
from resto_pos.utils import api


@api("edit_settings")
def status():
	return {
		**jobs.state("sample"),
		"loaded": sample.loaded(),
		"orders": frappe.db.count("Resto Order", {"status": ["!=", "Cancelled"]}),
	}


@api("edit_settings", write=True)
def load():
	sample.check_empty()
	return jobs.start("sample", "resto_pos.sample.load", "load")


@api("edit_settings", write=True)
def remove():
	return jobs.start("sample", "resto_pos.sample.remove", "remove")
