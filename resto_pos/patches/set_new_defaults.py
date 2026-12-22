import frappe

DEFAULTS = {
	"require_guest_details": 1,
	"cash_notes": "5000, 1000, 500, 100, 50, 20, 10, 5",
}


def execute():
	"""Settings added later start empty on a restaurant that was installed before them."""
	saved = frappe.db.get_singles_dict("Resto Settings")
	for field, value in DEFAULTS.items():
		if field not in saved:
			frappe.db.set_single_value("Resto Settings", field, value)
