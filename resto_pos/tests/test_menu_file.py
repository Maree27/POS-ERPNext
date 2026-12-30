import base64

import frappe
from frappe.tests import IntegrationTestCase

from resto_pos import billing, menu, menu_file, menu_sheet, sample, shifts
from resto_pos import orders as lifecycle
from resto_pos.api import boot, kitchen, orders
from resto_pos.api import menu_file as api
from resto_pos.permissions import can, capabilities
from resto_pos.tests.test_flow import USERS
from resto_pos.utils import settings


class TestMenuFile(IntegrationTestCase):
	"""The Excel upload, the sample restaurant, and the kitchen's timer and alerts."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if not settings().pos_profile:
			from resto_pos.demo import create

			create("Resto#Demo2026")

	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.tag = frappe.generate_hash(length=6)
		if not billing.open_shift_name():
			shifts.open_shift(0)
		self.number = 100000 + frappe.db.count("Item") * 7

	def check(self, **sheets):
		names = {"menu": "Menu", "addons": "Add-ons", "combos": "Combos"}
		content = menu_sheet.build({names[key]: rows for key, rows in sheets.items()})
		return menu_file.check(*menu_file.read(content))

	def save(self, **sheets):
		found = self.check(**sheets)
		self.assertEqual(found["problems"], [])
		result = menu_file.apply(found["plan"])
		self.assertEqual(result["failed"], [])
		return found

	def full(self, **price):
		tag = self.tag
		return {
			"menu": [
				{"name": f"Soup {tag}", "group": f"Fine {tag}", "price": 900, "online_price": 950, "station": "Bar"},
				{"code": f"C-{tag}", "name": f"Steak {tag}", "group": f"Fine {tag}", "price": price.get("steak", 5000), "addons": f"Sauce {tag}"},
				{"code": self.number, "name": f"=Plain {tag}", "group": f"Fine {tag}", "price": "1,250.50"},
			],
			"addons": [
				{"group": f"Sauce {tag}", "name": "Pepper", "price": 300, "least": 1, "most": 2},
				{"name": "Truffle", "price": 600, "item": "Cheese Slice", "qty": 0.5},
			],
			"combos": [
				{"combo": f"Dinner {tag}", "group": f"Fine {tag}", "price": 5500, "slot": "First", "dish": f"Soup {tag}"},
				{"slot": "Main", "dish": f"C-{tag}", "extra": 100},
				{"slot": "First", "dish": "Garden Salad", "qty": 2},
			],
		}

	def test_upload_makes_a_menu_that_can_be_ordered(self):
		tag = self.tag
		found = self.save(**self.full())
		self.assertEqual({row["action"] for row in found["rows"]}, {"New"})
		steak = frappe.get_doc("Item", f"C-{tag}")
		self.assertEqual((steak.item_name, steak.is_sales_item, steak.is_stock_item), (f"Steak {tag}", 1, 0))
		self.assertEqual(frappe.db.get_value("Item", str(self.number), "item_name"), f"=Plain {tag}")
		# A dish that needs nothing extra stays a plain Item.
		self.assertFalse(frappe.db.exists("Resto Menu Item", str(self.number)))
		dishes = {dish["item"]: dish for dish in boot.get_menu()["dishes"]}
		self.assertEqual(dishes[str(self.number)].price, 1250.5)
		self.assertEqual((dishes[f"Soup {tag}"].station, dishes[f"Soup {tag}"].online_price), ("Bar", 950))
		combo = dishes[f"Dinner {tag}"]
		self.assertEqual([(slot["slot"], len(slot["choices"])) for slot in combo.slots], [("First", 2), ("Main", 1)])
		pepper = boot.get_menu()["addon_groups"][f"Sauce {tag}"]["addons"][0]
		order = orders.submit(
			details={"order_type": "Take Away", "customer_name": "Test", "phone": "0300"},
			lines=[
				{
					"item": f"Dinner {tag}",
					"qty": 1,
					"parts": [
						{"choice": combo.slots[0]["choices"][0].name},
						{"choice": combo.slots[1]["choices"][0].name, "addons": [{"addon": pepper.name}]},
					],
				}
			],
		)
		self.assertEqual(order["items"][0]["amount"], 5900)

	def test_second_upload_changes_only_what_differs(self):
		self.save(**self.full())
		again = self.check(**self.full())
		self.assertEqual({row["action"] for row in again["rows"]}, {"Same"}, again["rows"])
		self.assertFalse(any(again["plan"].values()))
		changed = self.save(**self.full(steak=5600))
		self.assertEqual([row["name"] for row in changed["rows"] if row["action"] == "Update"], [f"Steak {self.tag}"])
		self.assertEqual(menu.list_prices([f"C-{self.tag}"]), {f"C-{self.tag}": 5600})
		self.assertEqual(frappe.db.count("Item Price", {"item_code": f"C-{self.tag}"}), 1)
		# An empty cell keeps the value, a dash clears it.
		self.save(menu=[{"name": f"Soup {self.tag}", "online_price": "-"}])
		soup = frappe.get_doc("Resto Menu Item", f"Soup {self.tag}")
		self.assertEqual((soup.online_price, soup.station), (0, "Bar"))
		# An open order screen still knows an add-on by its id.
		before = frappe.db.get_value("Resto Add-on", {"parent": f"Sauce {self.tag}", "addon_name": "Pepper"})
		self.save(addons=[{"group": f"Sauce {self.tag}", "name": "Pepper", "price": 350}])
		rows = frappe.get_all("Resto Add-on", {"parent": f"Sauce {self.tag}"}, ["name", "price"])
		self.assertEqual([(row.name, row.price) for row in rows], [(before, 350)])

	def test_todays_menu_uploads_without_changes(self):
		self.save(**self.full())
		found = menu_file.check(*menu_file.read(menu_sheet.build(menu_sheet.current())))
		self.assertEqual(found["problems"], [])
		self.assertEqual([row for row in found["rows"] if row["action"] != "Same"], [])

	def test_mistakes_are_named_with_their_row(self):
		found = self.check(
			menu=[
				{"name": f"A {self.tag}", "group": "Mains", "price": "abc"},
				{"name": f"B {self.tag}", "price": 10},
				{"name": f"C {self.tag}", "group": "Mains", "price": 10, "station": "Nowhere", "addons": "No Such Group"},
				{"name": f"C {self.tag}", "group": "Mains", "price": 10},
				{"name": "Cheese Burger", "price": -5},
			],
			combos=[{"combo": f"D {self.tag}", "group": "Mains", "price": 10, "slot": "One", "dish": "Not A Dish"}],
			addons=[{"group": f"E {self.tag}", "name": "X", "item": "No Such Item", "least": 3, "most": 1}],
		)
		rows = [(row["sheet"], row["row"]) for row in found["problems"]]
		self.assertEqual(rows.count(("Menu", 4)), 2)
		for place in (("Menu", 2), ("Menu", 3), ("Menu", 5), ("Menu", 6), ("Combos", 2), ("Add-ons", 2)):
			self.assertIn(place, rows)
		self.assertRaises(frappe.ValidationError, menu_file.read, b"not a workbook")
		content = base64.b64encode(menu_sheet.build({"Menu": [{"name": "Z"}]})).decode()
		self.assertRaises(frappe.ValidationError, api.start, content)
		frappe.set_user(USERS["cashier"])
		self.assertRaises(frappe.PermissionError, api.check, content)

	def test_sample_data_comes_and_goes(self):
		self.without_sample()
		if not billing.open_shift_name():
			shifts.open_shift(0)
		tables = ("Item", "Item Price", "Item Group", "Resto Menu Item", "Resto Add-on Group", "Resto Table", "Resto Floor", "Resto Order", "Resto Order Item", "Resto Bill", "Resto Bill Item", "Resto Bill Payment", "Resto KOT", "Resto KOT Item", "Resto Reservation", "Resto Shift", "Resto Shift Count", "User", "Sales Invoice", "Stock Entry", "Resto Ingredient Usage")
		count = lambda: {table: frappe.db.count(table) for table in tables}  # noqa: E731
		before = count()
		with self.patch_days(2):
			sample.load()
		after = count()
		self.assertTrue(sample.loaded())
		for table in ("Resto Order", "Resto Bill", "Resto KOT", "Resto Reservation", "Resto Shift", "Resto Table"):
			self.assertGreater(after[table], before[table], table)
		for table in ("Sales Invoice", "Stock Entry", "Resto Ingredient Usage"):
			self.assertEqual(after[table], before[table], table)
		self.assertRaises(frappe.ValidationError, sample.load)
		# Test orders on the sample tables go as well.
		table = frappe.db.get_value("Resto Table", {"name": ["like", "G2%"]})
		orders.submit(details={"order_type": "Dine In", "table_no": table, "guests": 2}, lines=[{"item": sample.code_of("Truffle Fries"), "qty": 1}])
		notes = sample.remove()["notes"]
		self.assertEqual(len(notes), 1, notes)
		self.assertEqual(count(), before)
		self.assertFalse(sample.loaded())

	def test_sample_dish_in_a_real_sale_is_switched_off(self):
		self.without_sample()
		with self.patch_days(1):
			sample.load()
		if not billing.open_shift_name():
			shifts.open_shift(0)
		fries, soup = sample.code_of("Truffle Fries"), sample.code_of("French Onion Soup")
		order = orders.submit(
			details={"order_type": "Take Away", "customer_name": "Test", "phone": "0300"}, lines=[{"item": fries, "qty": 1}]
		)
		billing.split(lifecycle.load(order["name"]), "single")
		bill = billing.bills_of(order["name"])[0]
		frappe.db.set_single_value("Resto Settings", "require_shift", 0)
		frappe.clear_document_cache("Resto Settings", "Resto Settings")
		billing.pay(lifecycle.load(order["name"]), bill.name, [{"mode": "Cash", "amount": bill.total}])
		notes = sample.remove()["notes"]
		self.assertIn("1 test orders stay", " ".join(notes))
		self.assertEqual(frappe.db.get_value("Item", fries, "disabled"), 1)
		self.assertFalse(frappe.db.exists("Item", soup))
		self.assertTrue(frappe.db.exists("Resto Order", order["name"]))
		self.assertNotIn(fries, [dish["item"] for dish in boot.get_menu()["dishes"]])
		# A second round picks the dish up again.
		with self.patch_days(1):
			sample.load()
		self.assertEqual(frappe.db.get_value("Item", fries, "disabled"), 0)
		sample.remove()

	def without_sample(self):
		"""The site may have it loaded already."""
		if sample.loaded():
			sample.remove()

	def patch_days(self, days):
		from unittest.mock import patch

		return patch.object(sample, "DAYS", days)

	def test_timer_starts_when_the_kitchen_accepts(self):
		order = orders.submit(
			details={"order_type": "Take Away", "customer_name": "Test", "phone": "0300"},
			lines=[{"item": "Cheese Burger", "qty": 1}],
		)
		ticket = order["tickets"][0]["name"]
		frappe.db.set_value("Resto KOT", ticket, "sent_at", frappe.utils.add_to_date(None, minutes=-30, as_datetime=True))
		row = self.on_board(ticket)
		self.assertIsNone(row.age)
		self.assertGreaterEqual(row.waited, 1790)
		self.assertIsNone(self.listed(order["name"]).cooking)
		kitchen.set_status(ticket, "Preparing")
		self.assertLess(self.on_board(ticket).age, 60)
		self.assertLess(self.listed(order["name"]).cooking["seconds"], 60)
		self.assertNotIn(ticket, [row.ticket for row in boot.pulse()["ready"]])
		kitchen.set_status(ticket, "Ready")
		self.assertLess(self.on_board(ticket).took, 60)
		alert = next(row for row in boot.pulse()["ready"] if row.ticket == ticket)
		self.assertEqual((alert.order, alert.dishes), (order["name"], 1))
		kitchen.serve_ticket(ticket)
		self.assertNotIn(ticket, [row.ticket for row in boot.pulse()["ready"]])

	def test_ready_alert_follows_the_permission_table(self):
		self.assertTrue(can("ready_alert", USERS["captain"]))
		self.assertNotIn("ready_alert", capabilities(USERS["cashier"]))
		frappe.set_user(USERS["cashier"])
		self.assertEqual(boot.pulse()["ready"], [])

	def on_board(self, ticket):
		return next(row for row in kitchen.get_board()["tickets"] if row.name == ticket)

	def listed(self, order):
		return next(row for row in orders.list_orders(search="Test")["orders"] if row.name == order)

	def test_cooking_time_words(self):
		for text, minutes in ((45, 45), ("2h", 120), ("1h 30m", 90), ("90 min", 90), ("1:30", 90), ("02:30:00", 150), ("1.5 hours", 90), ("soon", None), ("-5", None)):
			self.assertEqual(menu_file.minutes_of(text), minutes, text)
