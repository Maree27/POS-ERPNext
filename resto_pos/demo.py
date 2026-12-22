"""Sample restaurant for a test site.

	bench --site <site> execute resto_pos.demo.create --kwargs "{'password': '<choose one>'}"

Creates a menu with recipes, opening stock, tables and one user for each role.
"""

import frappe
from frappe import _

from resto_pos.permissions import CAPTAIN, CASHIER, KITCHEN, MANAGER, SUPERVISOR

# name: (unit, opening quantity, cost of one unit, reorder level)
INGREDIENTS = {
	"Burger Bun": ("Nos", 400, 25, 60),
	"Beef Patty": ("Nos", 300, 140, 50),
	"Chicken Fillet": ("Nos", 300, 120, 50),
	"Cheese Slice": ("Nos", 500, 30, 80),
	"Lettuce": ("Kg", 20, 200, 3),
	"Tomato": ("Kg", 30, 120, 5),
	"Burger Sauce": ("Kg", 15, 450, 2),
	"Potato": ("Kg", 80, 90, 10),
	"Frying Oil": ("Litre", 60, 480, 10),
	"Pizza Dough Ball": ("Nos", 200, 60, 30),
	"Mozzarella": ("Kg", 40, 1400, 6),
	"Pizza Sauce": ("Kg", 25, 320, 4),
	"Pasta": ("Kg", 30, 350, 5),
	"Cream": ("Litre", 25, 700, 4),
	"Basmati Rice": ("Kg", 60, 340, 10),
	"Chicken Tikka Boti": ("Kg", 40, 850, 6),
	"Milk": ("Litre", 50, 220, 8),
	"Coffee Beans": ("Kg", 10, 3200, 1),
	"Lemon": ("Nos", 300, 12, 40),
	"Mint": ("Kg", 4, 300, 0.5),
	"Sugar": ("Kg", 30, 150, 5),
	"Chocolate Cake Slice": ("Nos", 80, 180, 12),
	"Ice Cream": ("Litre", 30, 600, 5),
}

ITEM_GROUPS = ("Combos", "Burgers", "Pizza", "Mains", "Sides", "Drinks", "Desserts")

# name: (item group, station, price, recipe)
DISHES = {
	"Cheese Burger": ("Burgers", "Kitchen", 750, {"Burger Bun": 1, "Beef Patty": 1, "Cheese Slice": 1, "Lettuce": 0.02, "Tomato": 0.03, "Burger Sauce": 0.02}),
	"Double Cheese Burger": ("Burgers", "Kitchen", 1050, {"Burger Bun": 1, "Beef Patty": 2, "Cheese Slice": 2, "Lettuce": 0.02, "Tomato": 0.03, "Burger Sauce": 0.03}),
	"Crispy Chicken Burger": ("Burgers", "Kitchen", 690, {"Burger Bun": 1, "Chicken Fillet": 1, "Lettuce": 0.02, "Burger Sauce": 0.02, "Frying Oil": 0.05}),
	"Margherita Pizza": ("Pizza", "Kitchen", 1200, {"Pizza Dough Ball": 1, "Mozzarella": 0.15, "Pizza Sauce": 0.1}),
	"Chicken Tikka Pizza": ("Pizza", "Kitchen", 1550, {"Pizza Dough Ball": 1, "Mozzarella": 0.15, "Pizza Sauce": 0.1, "Chicken Tikka Boti": 0.12}),
	"Alfredo Pasta": ("Mains", "Kitchen", 1150, {"Pasta": 0.15, "Cream": 0.12, "Chicken Fillet": 1}),
	"Chicken Biryani": ("Mains", "Kitchen", 650, {"Basmati Rice": 0.18, "Chicken Tikka Boti": 0.2, "Frying Oil": 0.03}),
	"Tikka Rice Bowl": ("Mains", "Kitchen", 720, {"Basmati Rice": 0.15, "Chicken Tikka Boti": 0.15, "Lettuce": 0.03}),
	"French Fries": ("Sides", "Kitchen", 320, {"Potato": 0.25, "Frying Oil": 0.05}),
	"Loaded Cheese Fries": ("Sides", "Kitchen", 520, {"Potato": 0.25, "Frying Oil": 0.05, "Cheese Slice": 2}),
	"Garden Salad": ("Sides", "Kitchen", 380, {"Lettuce": 0.12, "Tomato": 0.1, "Lemon": 1}),
	"Mint Lemonade": ("Drinks", "Bar", 280, {"Lemon": 2, "Mint": 0.01, "Sugar": 0.03}),
	"Cappuccino": ("Drinks", "Bar", 420, {"Coffee Beans": 0.018, "Milk": 0.15}),
	"Iced Latte": ("Drinks", "Bar", 480, {"Coffee Beans": 0.018, "Milk": 0.2, "Sugar": 0.01}),
	"Chocolate Cake": ("Desserts", "Bar", 450, {"Chocolate Cake Slice": 1}),
	"Ice Cream Sundae": ("Desserts", "Bar", 390, {"Ice Cream": 0.15, "Milk": 0.05}),
}

# name: (least, most, {add-on: (price, ingredient, quantity)}, dishes)
ADDONS = {
	"Burger Extras": (
		0,
		0,
		{
			"Extra Cheese": (80, "Cheese Slice", 1),
			"Extra Beef Patty": (280, "Beef Patty", 1),
			"Extra Sauce": (40, "Burger Sauce", 0.02),
		},
		("Cheese Burger", "Double Cheese Burger", "Crispy Chicken Burger"),
	),
	"Pizza Toppings": (
		0,
		3,
		{
			"Extra Mozzarella": (220, "Mozzarella", 0.08),
			"Chicken Tikka": (260, "Chicken Tikka Boti", 0.08),
			"Tomato": (60, "Tomato", 0.05),
		},
		("Margherita Pizza", "Chicken Tikka Pizza"),
	),
	"Spice Level": (
		1,
		1,
		{"Mild": (0, None, 0), "Medium": (0, None, 0), "Hot": (0, None, 0)},
		("Tikka Rice Bowl",),
	),
}

# name: (price, {part: [(dish, quantity, extra price)]})
COMBOS = {
	"Cheese Burger Meal": (
		1250,
		{
			"Burger": [("Cheese Burger", 1, 0)],
			"Side": [("French Fries", 1, 0), ("Loaded Cheese Fries", 1, 150), ("Garden Salad", 1, 50)],
			"Drink": [("Mint Lemonade", 1, 0), ("Cappuccino", 1, 100), ("Iced Latte", 1, 150)],
		},
	),
	"Pizza for Two": (
		1990,
		{
			"Pizza": [("Margherita Pizza", 1, 0), ("Chicken Tikka Pizza", 1, 300)],
			"Drinks": [("Mint Lemonade", 2, 0)],
			"Dessert": [("Chocolate Cake", 1, 0), ("Ice Cream Sundae", 1, 0)],
		},
	),
}

# name: (floor, shape, seats, x, y, width, height)
TABLES = {
	"T1": ("Main Hall", "Round", 2, 60, 60, 92, 92),
	"T2": ("Main Hall", "Round", 2, 240, 60, 92, 92),
	"T3": ("Main Hall", "Square", 4, 420, 56, 104, 104),
	"T4": ("Main Hall", "Square", 4, 620, 56, 104, 104),
	"T5": ("Main Hall", "Rectangle", 6, 60, 250, 184, 100),
	"T6": ("Main Hall", "Rectangle", 8, 330, 250, 230, 104),
	"T7": ("Main Hall", "Round", 6, 650, 236, 130, 130),
	"T8": ("Main Hall", "Square", 4, 60, 450, 104, 104),
	"T9": ("Main Hall", "Round", 4, 260, 446, 112, 112),
	"T10": ("Main Hall", "Rectangle", 10, 470, 450, 300, 104),
	"P1": ("Patio", "Round", 2, 60, 60, 92, 92),
	"P2": ("Patio", "Round", 4, 240, 56, 112, 112),
	"P3": ("Patio", "Round", 4, 440, 56, 112, 112),
	"P4": ("Patio", "Rectangle", 6, 60, 250, 184, 100),
	"P5": ("Patio", "Rectangle", 6, 330, 250, 184, 100),
	"F1": ("Family Hall", "Rectangle", 8, 60, 70, 230, 104),
	"F2": ("Family Hall", "Rectangle", 8, 390, 70, 230, 104),
	"F3": ("Family Hall", "Round", 8, 70, 270, 150, 150),
	"F4": ("Family Hall", "Square", 4, 330, 290, 104, 104),
}

USERS = {
	"captain": ("Demo Captain", CAPTAIN),
	"cashier": ("Demo Cashier", CASHIER),
	"supervisor": ("Demo Cash Supervisor", SUPERVISOR),
	"manager": ("Demo Manager", MANAGER),
	"kitchen": ("Demo Kitchen", KITCHEN),
}


def create(password, company=None):
	if not password or len(password) < 8:
		frappe.throw(_("Choose a password of at least 8 characters for the demo users."))
	company = company or frappe.defaults.get_global_default("company")
	if not company:
		frappe.throw(_("Finish the ERPNext setup wizard first."))
	if frappe.db.get_single_value("Resto Settings", "pos_profile"):
		frappe.throw(_("This site already has a restaurant set up."))

	profile = make_profile(company)
	make_menu(company, profile)
	settings = frappe.get_single("Resto Settings")
	settings.update(
		{
			"pos_profile": profile.name,
			"restaurant_name": "Saffron & Smoke",
			"delivery_charge": 150,
			"expenses": [
				{"expense": "Rent", "expense_group": "Other", "basis": "Per Day", "amount": 5000},
				{"expense": "Gas and packaging", "expense_group": "Direct", "basis": "Percent of Sales", "amount": 4},
				{"expense": "Salaries", "expense_group": "Staff", "basis": "Per Day", "amount": 9000},
			],
		}
	)
	settings.save()
	make_floor()
	for channel, commission in (("Foodpanda", 25), ("Website", 0), ("WhatsApp", 0)):
		insert("Resto Online Channel", channel, channel_name=channel, commission_percent=commission)
	make_users(password)
	receive_stock()
	frappe.db.commit()  # nosemgrep: run from the command line


def insert(doctype, name, /, *, submit=False, **values):
	if frappe.db.exists(doctype, name):
		return frappe.get_doc(doctype, name)
	doc = frappe.get_doc({"doctype": doctype, **values}).insert(ignore_permissions=True)
	if submit:
		doc.submit()
	return doc


def make_profile(company):
	defaults = frappe.get_cached_doc("Company", company)
	store = frappe.db.get_value("Warehouse", {"warehouse_name": "Restaurant Kitchen", "company": company})
	if not store:
		store = insert("Warehouse", None, warehouse_name="Restaurant Kitchen", company=company).name
	customer = insert(
		"Customer",
		"Walk-in Guest",
		customer_name="Walk-in Guest",
		customer_type="Individual",
		customer_group=frappe.db.get_value("Customer Group", {"is_group": 0}),
		territory=frappe.db.get_value("Territory", {"is_group": 0}),
	)
	cash = defaults.default_cash_account or frappe.db.get_value(
		"Account", {"company": company, "account_type": "Cash", "is_group": 0}
	)
	bank = defaults.default_bank_account or frappe.db.get_value(
		"Account", {"company": company, "account_type": "Bank", "is_group": 0}
	)
	if not bank:
		parent = frappe.db.get_value("Account", {"company": company, "account_type": "Bank", "is_group": 1})
		bank = insert(
			"Account", None, account_name="Card Settlements", company=company, parent_account=parent, account_type="Bank"
		).name
	for mode, kind, account in (("Cash", "Cash", cash), ("Card", "Bank", bank)):
		doc = insert("Mode of Payment", mode, mode_of_payment=mode, type=kind, enabled=1)
		if not any(row.company == company for row in doc.accounts):
			doc.append("accounts", {"company": company, "default_account": account})
			doc.save(ignore_permissions=True)
	return insert(
		"POS Profile",
		"Restaurant",
		name="Restaurant",
		company=company,
		customer=customer.name,
		warehouse=store,
		currency=defaults.default_currency,
		selling_price_list=frappe.db.get_value("Price List", {"selling": 1, "enabled": 1}),
		write_off_account=defaults.write_off_account
		or frappe.db.get_value("Account", {"company": company, "root_type": "Expense", "is_group": 0}),
		write_off_cost_center=defaults.cost_center,
		cost_center=defaults.cost_center,
		income_account=defaults.default_income_account,
		allow_discount_change=1,
		expense_account=defaults.default_expense_account,
		payments=[{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "Card"}],
	)


def make_menu(company, profile):
	for group in ("Restaurant Dishes", "Restaurant Ingredients"):
		insert("Item Group", group, item_group_name=group, is_group=int(group == "Restaurant Dishes"), parent_item_group=frappe.db.get_value("Item Group", {"is_group": 1, "parent_item_group": ["in", ("", None)]}))
	for uom in ("Nos", "Kg", "Litre"):
		insert("UOM", uom, uom_name=uom)
	for name, (uom, _qty, rate, reorder) in INGREDIENTS.items():
		insert(
			"Item",
			name,
			item_code=name,
			item_name=name,
			item_group="Restaurant Ingredients",
			stock_uom=uom,
			is_stock_item=1,
			is_sales_item=0,
			safety_stock=reorder,
			valuation_rate=rate,
		)
	make_item_groups()
	for order, (name, (group, station, price, recipe)) in enumerate(DISHES.items()):
		insert(
			"Item",
			name,
			item_code=name,
			item_name=name,
			item_group=group,
			stock_uom="Nos",
			is_stock_item=0,
			is_sales_item=1,
		)
		if not frappe.db.exists("BOM", {"item": name, "docstatus": 1}):
			insert(
				"BOM",
				None,
				submit=True,
				item=name,
				company=company,
				quantity=1,
				currency=profile.currency,
				conversion_rate=1,
				rm_cost_as_per="Valuation Rate",
				is_default=1,
				items=[{"item_code": item, "qty": qty, "uom": INGREDIENTS[item][0], "stock_uom": INGREDIENTS[item][0], "conversion_factor": 1, "rate": INGREDIENTS[item][2]} for item, qty in recipe.items()],
			)
		insert(
			"Resto Menu Item",
			name,
			item=name,
			menu_name=name,
			station=station,
			online_price=round(price * 1.1, -1),
			sort_order=order,
		)
		set_price(name, price)

	make_addons()
	make_combos()


def make_item_groups():
	for group in ITEM_GROUPS:
		insert("Item Group", group, item_group_name=group, parent_item_group="Restaurant Dishes")


def set_price(item, price):
	price_list = frappe.get_cached_doc("POS Profile", "Restaurant").selling_price_list
	if not frappe.db.exists("Item Price", {"item_code": item, "price_list": price_list}):
		insert("Item Price", None, item_code=item, price_list=price_list, price_list_rate=price)


def add_choices():
	"""Add the sample add-ons and combos to a sample restaurant made before they existed.

	bench --site <site> execute resto_pos.demo.add_choices
	"""
	if not all(frappe.db.exists("Resto Menu Item", name) for name in DISHES):
		frappe.throw(_("Create the sample restaurant first."))
	make_item_groups()
	make_addons()
	make_combos()
	frappe.db.commit()  # nosemgrep: run from the command line


def make_addons():
	for name, (least, most, addons, dishes) in ADDONS.items():
		insert(
			"Resto Add-on Group",
			name,
			group_name=name,
			min_select=least,
			max_select=most,
			addons=[
				{"addon_name": addon, "price": price, "item": item, "qty": qty}
				for addon, (price, item, qty) in addons.items()
			],
		)
		for dish in dishes:
			doc = frappe.get_doc("Resto Menu Item", dish)
			if not any(row.addon_group == name for row in doc.addon_groups):
				doc.append("addon_groups", {"addon_group": name})
				doc.save(ignore_permissions=True)


def make_combos():
	for order, (name, (price, parts)) in enumerate(COMBOS.items()):
		insert(
			"Item",
			name,
			item_code=name,
			item_name=name,
			item_group="Combos",
			stock_uom="Nos",
			is_stock_item=0,
			is_sales_item=1,
		)
		insert(
			"Resto Menu Item",
			name,
			item=name,
			menu_name=name,
			online_price=round(price * 1.1, -1),
			sort_order=order - len(COMBOS),
			is_combo=1,
			combo_items=[
				{"slot": slot, "dish": dish, "qty": qty, "extra_price": extra}
				for slot, options in parts.items()
				for dish, qty, extra in options
			],
		)
		set_price(name, price)


def make_floor():
	for order, floor in enumerate(("Main Hall", "Patio", "Family Hall")):
		insert("Resto Floor", floor, floor_name=floor, sort_order=order)
	for name, (floor, shape, seats, x, y, width, height) in TABLES.items():
		insert(
			"Resto Table",
			name,
			table_name=name,
			floor=floor,
			shape=shape,
			seats=seats,
			pos_x=x,
			pos_y=y,
			width=width,
			height=height,
		)


def make_users(password):
	for key, (full_name, role) in USERS.items():
		email = f"{key}@resto.example"
		if frappe.db.exists("User", email):
			continue
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": full_name,
				"user_type": "System User",
				"send_welcome_email": 0,
				"new_password": password,
				"roles": [{"role": role}],
			}
		)
		user.flags.no_welcome_mail = True
		user.insert(ignore_permissions=True)


def receive_stock():
	from resto_pos.stock import make_entry, warehouse

	make_entry(
		"Material Receipt",
		warehouse(),
		{name: (qty, rate) for name, (_uom, qty, rate, _reorder) in INGREDIENTS.items()},
		remarks="Opening stock",
	)
