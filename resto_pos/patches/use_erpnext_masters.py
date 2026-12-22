import frappe

SAMPLE_GROUP = "Restaurant Dishes"


def execute():
	"""Menu tabs come from Item Groups now, and discounts follow the POS Profile."""
	keep_discounts()
	repair_learned_prices()
	if frappe.db.has_column("Resto Menu Item", "course"):
		move_sample_dishes()


def keep_discounts():
	profile = frappe.db.get_single_value("Resto Settings", "pos_profile")
	if profile:
		frappe.db.set_value("POS Profile", profile, "allow_discount_change", 1)


def repair_learned_prices():
	"""The POS charged the price on the menu until now, and it reads the price list from here on.

	ERPNext had saved prices from the first restaurant invoices, some of them with add-ons included.
	"""
	price_list = frappe.db.get_value(
		"POS Profile", frappe.db.get_single_value("Resto Settings", "pos_profile"), "selling_price_list"
	)
	learned = frappe.db.sql(
		"""select p.name, m.price from `tabItem Price` p
		join `tabResto Menu Item` m on m.name = p.item_code
		where p.price_list = %s and p.owner = 'Administrator' and p.creation > m.creation
			and p.price_list_rate != m.price and m.price > 0""",
		price_list,
	)
	for name, price in learned:
		frappe.db.set_value("Item Price", name, "price_list_rate", price)


def move_sample_dishes():
	"""Only dishes of the sample restaurant move. A real item keeps the group it has in ERPNext."""
	dishes = frappe.db.sql(
		"""select m.item, m.course from `tabResto Menu Item` m
		join `tabItem` i on i.name = m.item
		left join `tabResto Menu Course` c on c.name = m.course
		where i.item_group = %s and coalesce(m.course, '') != ''
		order by c.sort_order, m.sort_order""",
		SAMPLE_GROUP,
	)
	if not dishes:
		return
	frappe.db.set_value("Item Group", SAMPLE_GROUP, "is_group", 1)
	for item, course in dishes:
		if not frappe.db.exists("Item Group", course):
			frappe.get_doc(
				{"doctype": "Item Group", "item_group_name": course, "parent_item_group": SAMPLE_GROUP}
			).insert(ignore_permissions=True)
		frappe.db.set_value("Item", item, "item_group", course)
