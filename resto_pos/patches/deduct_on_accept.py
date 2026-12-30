import frappe


def execute():
	"""Ingredients now leave stock when the kitchen accepts a dish, not when the order is sent."""
	saved = frappe.db.get_singles_dict("Resto Settings").get("deduct_on")
	if saved == "Payment":
		return
	# Until now they left when the order was sent, so dishes in the kitchen are already counted.
	frappe.db.sql(
		"""update `tabResto Order Item` set stock_used = 1
		where is_combo = 0 and kitchen_status in ('Sent', 'Preparing', 'Ready', 'Served')"""
	)
	frappe.db.set_single_value("Resto Settings", "deduct_on", "Kitchen Accepts")
