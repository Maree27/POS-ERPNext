import frappe

from resto_pos.install import CUSTOM_FIELDS, create_custom_fields


def execute():
	"""Show the order number on the invoices and credit notes that restaurant bills already have."""
	create_custom_fields(CUSTOM_FIELDS, ignore_validate=True)
	for field in ("invoice", "credit_note"):
		frappe.db.sql(
			f"""update `tabSales Invoice` i join `tabResto Bill` b on b.{field} = i.name
			set i.resto_order = b.resto_order, i.resto_order_no = b.token"""
		)
