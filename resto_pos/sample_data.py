"""The fine dining restaurant that `resto_pos.sample` loads. Prices are in rupees."""

import frappe

BAR = "Bar"

# (name, item group, price, add-on groups, description)
DISHES = (
	("Beef Carpaccio", "Starters", 3200, "", "Thin raw fillet, rocket, capers and aged parmesan"),
	("Seared Scallops", "Starters", 4200, "", "Cauliflower purée, brown butter and lemon"),
	("Burrata and Heirloom Tomato", "Starters", 2900, "", "Basil oil and toasted sourdough"),
	("Smoked Salmon Rosette", "Starters", 3400, "", "Crème fraîche, dill and rye crisp"),
	("Wild Mushroom Arancini", "Starters", 2200, "", "Crisp risotto, truffle mayonnaise"),
	("Lobster Bisque", "Soups and Salads", 2600, "", "Finished with cream and chives"),
	("French Onion Soup", "Soups and Salads", 1700, "", "Gruyère toast"),
	("Classic Caesar Salad", "Soups and Salads", 1900, "Salad Toppings", "Romaine, anchovy dressing, parmesan"),
	("Roasted Beetroot Salad", "Soups and Salads", 1800, "Salad Toppings", "Goat cheese, walnut and orange"),
	("Pan-Seared Sea Bass", "Mains", 5800, "", "Saffron sauce, fennel and new potatoes"),
	("Lamb Shank Nihari", "Mains", 4900, "", "Slow cooked overnight, saffron naan"),
	("Truffle Mushroom Risotto", "Mains", 3900, "", "Carnaroli rice and shaved truffle"),
	("Roast Chicken Supreme", "Mains", 3600, "", "Thyme jus, pommes purée"),
	("Lobster Linguine", "Mains", 6900, "", "Half lobster, cherry tomato and chilli"),
	("Beef Tenderloin 220 g", "Grill", 6800, "Steak Doneness, Steak Sauce", "Grass fed, grilled over charcoal"),
	("Ribeye Steak 300 g", "Grill", 7900, "Steak Doneness, Steak Sauce", "Dry aged for 28 days"),
	("Herb-Crusted Lamb Rack", "Grill", 7200, "Steak Doneness, Steak Sauce", "Four cutlets, mint gremolata"),
	("Grilled Tiger Prawns", "Grill", 5600, "", "Garlic butter and charred lime"),
	("Truffle Fries", "Sides", 1100, "", "Parmesan and parsley"),
	("Grilled Asparagus", "Sides", 1300, "", "Lemon and sea salt"),
	("Potato Gratin", "Sides", 1200, "", "Cream, garlic and thyme"),
	("Chocolate Fondant", "Desserts", 1800, "", "Warm centre, vanilla ice cream"),
	("Crème Brûlée", "Desserts", 1600, "", "Madagascar vanilla"),
	("Pistachio Kulfi", "Desserts", 1400, "", "Rose petals and saffron"),
	("Cheese Selection", "Desserts", 2600, "", "Four cheeses, fig jam and crackers"),
	("Saffron Rose Cooler", "Drinks", 950, "", "Saffron, rose and soda"),
	("Smoked Citrus Mocktail", "Drinks", 1100, "", "Orange, rosemary and smoke"),
	("Fresh Mint Lemonade", "Drinks", 750, "", ""),
	("Sparkling Water 750 ml", "Drinks", 900, "", ""),
	("Single Origin Espresso", "Tea and Coffee", 650, "", ""),
	("Cappuccino Royale", "Tea and Coffee", 850, "", ""),
	("Kashmiri Pink Tea", "Tea and Coffee", 700, "", "Almond and cardamom"),
)
AT_THE_BAR = ("Drinks", "Tea and Coffee")

# name: (least, most, ((add-on, extra price), ...))
ADDONS = {
	"Steak Doneness": (1, 1, (("Rare", 0), ("Medium Rare", 0), ("Medium", 0), ("Medium Well", 0), ("Well Done", 0))),
	"Steak Sauce": (0, 2, (("Peppercorn Sauce", 350), ("Béarnaise", 400), ("Truffle Butter", 600))),
	"Salad Toppings": (0, 0, (("Grilled Chicken", 700), ("Smoked Salmon", 1100), ("Avocado", 500))),
}

# name: (price, ((part, dish, quantity, extra price), ...))
COMBOS = {
	"Chef's Three Course Dinner": (
		9500,
		(
			("Starter", "Wild Mushroom Arancini", 1, 0),
			("Starter", "Beef Carpaccio", 1, 600),
			("Main", "Roast Chicken Supreme", 1, 0),
			("Main", "Pan-Seared Sea Bass", 1, 1500),
			("Main", "Beef Tenderloin 220 g", 1, 2500),
			("Dessert", "Chocolate Fondant", 1, 0),
			("Dessert", "Crème Brûlée", 1, 0),
		),
	),
	"Dinner for Two": (
		17500,
		(
			("Starters", "Burrata and Heirloom Tomato", 2, 0),
			("Mains", "Lobster Linguine", 2, 0),
			("Dessert", "Cheese Selection", 1, 0),
			("Drinks", "Saffron Rose Cooler", 2, 0),
		),
	),
	"Business Lunch": (
		4900,
		(
			("Soup or Salad", "French Onion Soup", 1, 0),
			("Soup or Salad", "Classic Caesar Salad", 1, 200),
			("Main", "Truffle Mushroom Risotto", 1, 0),
			("Main", "Roast Chicken Supreme", 1, 0),
			("Coffee", "Single Origin Espresso", 1, 0),
		),
	),
}
COMBO_GROUP = "Set Menus"

# name: (floor, shape, seats, x, y, width, height)
TABLES = {
	"G1": ("Grand Salon", "Round", 2, 60, 60, 92, 92),
	"G2": ("Grand Salon", "Round", 2, 230, 60, 92, 92),
	"G3": ("Grand Salon", "Round", 4, 400, 52, 112, 112),
	"G4": ("Grand Salon", "Round", 4, 590, 52, 112, 112),
	"G5": ("Grand Salon", "Square", 4, 60, 240, 104, 104),
	"G6": ("Grand Salon", "Square", 4, 240, 240, 104, 104),
	"G7": ("Grand Salon", "Rectangle", 6, 420, 240, 190, 104),
	"G8": ("Grand Salon", "Rectangle", 8, 60, 430, 240, 108),
	"G9": ("Grand Salon", "Round", 6, 390, 416, 134, 134),
	"G10": ("Grand Salon", "Round", 8, 600, 400, 156, 156),
	"TR1": ("Terrace", "Round", 2, 60, 60, 92, 92),
	"TR2": ("Terrace", "Round", 2, 230, 60, 92, 92),
	"TR3": ("Terrace", "Round", 4, 400, 52, 112, 112),
	"TR4": ("Terrace", "Square", 4, 60, 230, 104, 104),
	"TR5": ("Terrace", "Rectangle", 6, 250, 230, 190, 104),
	"PD1": ("Private Dining", "Rectangle", 12, 60, 70, 330, 120),
	"PD2": ("Private Dining", "Rectangle", 10, 60, 280, 290, 116),
}

# email name: full name. Accounts that are switched off, so nobody can sign in with them.
STAFF = {
	"sample.captain1": "Ayesha Siddiqui",
	"sample.captain2": "Daniyal Mirza",
	"sample.cashier1": "Sana Qureshi",
	"sample.cashier2": "Omar Farooq",
}

GUESTS = (
	("Zara Ahmed", "0300 5550101"),
	("Hassan Raza", "0301 5550102"),
	("Mehreen Shah", "0302 5550103"),
	("Bilal Chaudhry", "0303 5550104"),
	("Nadia Hussain", "0304 5550105"),
	("Faisal Iqbal", "0305 5550106"),
	("Sophia Khan", "0306 5550107"),
	("Imran Sheikh", "0307 5550108"),
	("Amna Malik", "0308 5550109"),
	("Kamran Lodhi", "0309 5550110"),
	("Laila Anwar", "0310 5550111"),
	("Usman Tariq", "0311 5550112"),
)

# (minutes from now, guest, people, table, note). Times are rounded to the next quarter of an hour.
BOOKINGS_TODAY = (
	(15, 0, 2, "G2", "Anniversary, flowers on the table"),
	(30, 1, 4, "G4", ""),
	(45, 2, 6, "G9", "One guest is allergic to nuts"),
	(75, 3, 2, "TR1", "Window side"),
	(105, 4, 4, "TR3", ""),
	(150, 5, 8, "G10", "Birthday cake after the main course"),
	(180, 6, 12, "PD1", "Company dinner, one bill"),
)
# (hour, minute, guest, people, table, note)
BOOKINGS_TOMORROW = (
	(13, 0, 7, 4, "G3", "Business lunch"),
	(19, 30, 8, 2, "G1", ""),
	(20, 0, 9, 6, "G7", "High chair needed"),
	(20, 30, 10, 10, "PD2", "Engagement dinner"),
	(21, 0, 11, 4, "TR4", ""),
)

# What people order together: dishes and add-ons, or a combo with its choices.
TASTES = (
	(("Beef Carpaccio", 1), ("Ribeye Steak 300 g", 1), ("Pan-Seared Sea Bass", 1), ("Truffle Fries", 1), ("Sparkling Water 750 ml", 1)),
	(("Lobster Bisque", 2), ("Beef Tenderloin 220 g", 2), ("Grilled Asparagus", 1), ("Saffron Rose Cooler", 2)),
	(("Classic Caesar Salad", 1), ("Lamb Shank Nihari", 2), ("Kashmiri Pink Tea", 2)),
	(("Burrata and Heirloom Tomato", 1), ("Lobster Linguine", 2), ("Crème Brûlée", 2), ("Smoked Citrus Mocktail", 2)),
	(("Dinner for Two", 1), ("Sparkling Water 750 ml", 1)),
	(("Chef's Three Course Dinner", 2), ("Fresh Mint Lemonade", 2)),
	(("Business Lunch", 3),),
	(("Seared Scallops", 1), ("Herb-Crusted Lamb Rack", 1), ("Truffle Mushroom Risotto", 1), ("Potato Gratin", 1), ("Single Origin Espresso", 2)),
	(("French Onion Soup", 2), ("Roast Chicken Supreme", 2), ("Pistachio Kulfi", 2)),
	(("Smoked Salmon Rosette", 1), ("Grilled Tiger Prawns", 2), ("Cheese Selection", 1), ("Cappuccino Royale", 2)),
)


def menu_rows(factor=1, code=None):
	"""The sample menu in the rows of the Excel file."""

	def price(rupees):
		return round(rupees * factor, 2) or None

	bar = BAR if frappe.db.exists("Resto Kitchen Station", BAR) else None
	rows = {
		"Menu": [
			{
				"code": code(name) if code else None,
				"name": name,
				"group": group,
				"price": price(cost),
				"station": bar if group in AT_THE_BAR else None,
				"addons": addons or None,
				"description": text or None,
			}
			for name, group, cost, addons, text in DISHES
		],
		"Add-ons": [
			{
				"group": group,
				"name": name,
				"price": price(cost),
				**({"least": least, "most": most} if not place else {}),
			}
			for group, (least, most, addons) in ADDONS.items()
			for place, (name, cost) in enumerate(addons)
		],
		"Combos": [
			{
				"combo": name,
				**({"group": COMBO_GROUP, "price": price(cost)} if not place else {}),
				"slot": slot,
				"dish": dish,
				"qty": qty,
				"extra": price(extra),
			}
			for name, (cost, parts) in COMBOS.items()
			for place, (slot, dish, qty, extra) in enumerate(parts)
		],
	}
	return rows
