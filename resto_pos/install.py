import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from resto_pos.permissions import ROLES
from resto_pos.utils import create_sequences

CUSTOM_FIELDS = {
	"Sales Invoice": [
		{
			"fieldname": "resto_bill",
			"label": "Restaurant Bill",
			"fieldtype": "Link",
			"options": "Resto Bill",
			"insert_after": "pos_profile",
			"read_only": 1,
			"no_copy": 1,
			"search_index": 1,
			"module": "Resto POS",
		},
		{
			"fieldname": "resto_order",
			"label": "Restaurant Order",
			"fieldtype": "Link",
			"options": "Resto Order",
			"insert_after": "pos_profile",
			"read_only": 1,
			"no_copy": 1,
			"search_index": 1,
			"module": "Resto POS",
		},
		{
			"fieldname": "resto_order_no",
			"label": "Order Number",
			"fieldtype": "Data",
			"insert_after": "resto_order",
			"read_only": 1,
			"no_copy": 1,
			"in_list_view": 1,
			"in_standard_filter": 1,
			"module": "Resto POS",
		},
	],
	"Sales Invoice Item": [
		{
			"fieldname": "resto_bill_item",
			"label": "Restaurant Bill Line",
			"fieldtype": "Data",
			"insert_after": "description",
			"hidden": 1,
			"read_only": 1,
			"no_copy": 1,
			"print_hide": 1,
			"module": "Resto POS",
		}
	],
	"Sales Invoice Payment": [
		{
			"fieldname": "resto_paid_by",
			"label": "Paid By",
			"fieldtype": "Data",
			"insert_after": "amount",
			"read_only": 1,
			"in_list_view": 1,
			"module": "Resto POS",
		}
	],
}


def create_roles():
	for role in ROLES:
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(
				ignore_permissions=True
			)


def after_install():
	setup()
	settings = frappe.get_single("Resto Settings")
	settings.flags.ignore_mandatory = True
	settings.quick_notes = "Less spicy\nExtra spicy\nNo onion\nNo cheese\nExtra sauce\nWell done"
	settings.save(ignore_permissions=True)
	for order, (station, warn, late) in enumerate((("Kitchen", 10, 20), ("Bar", 4, 8))):
		if not frappe.db.exists("Resto Kitchen Station", station):
			frappe.get_doc(
				{
					"doctype": "Resto Kitchen Station",
					"station_name": station,
					"warn_minutes": warn,
					"late_minutes": late,
					"idx": order,
				}
			).insert(ignore_permissions=True)


def after_migrate():
	setup()


def setup():
	create_roles()
	create_sequences()
	create_custom_fields(CUSTOM_FIELDS, ignore_validate=True)
	add_indexes()


def add_indexes():
	"""Composite indexes for the queries that every device repeats all day."""
	frappe.db.add_index("Resto Order", ["status", "opened_at"], "resto_status_opened")
	frappe.db.add_index("Resto KOT", ["status", "sent_at"], "resto_status_sent")
	frappe.db.add_index("Resto Ingredient Usage", ["posted", "item"], "resto_posted_item")
	frappe.db.add_index("Resto Bill", ["business_date", "status"], "resto_date_status")


def before_uninstall():
	for doctype, fields in CUSTOM_FIELDS.items():
		for field in fields:
			frappe.db.delete("Custom Field", {"dt": doctype, "fieldname": field["fieldname"]})
