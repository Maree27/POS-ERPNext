import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, flt, now_datetime

from resto_pos import invoicing, stock
from resto_pos.api import billing, boot, floor, kitchen, orders, reservations, shifts
from resto_pos.api import stock as stock_api
from resto_pos.reporting import REPORTS, run
from resto_pos.utils import settings

USERS = {role: f"{role}@resto.example" for role in ("captain", "cashier", "supervisor", "manager", "kitchen")}


class TestRestaurant(IntegrationTestCase):
	"""Runs against the sample restaurant from resto_pos.demo."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if not settings().pos_profile:
			from resto_pos.demo import create

			create("Resto#Demo2026")

	def setUp(self):
		conf = frappe.get_single("Resto Settings")
		conf.update(
			{
				"deduct_on": "Send to Kitchen",
				"stock_policy": "Warn",
				"service_charge_percent": 0,
				"round_total_to": 0,
				"require_shift": 1,
				"max_cashier_discount": 10,
			}
		)
		conf.save()
		self.floor = frappe.get_doc({"doctype": "Resto Floor", "floor_name": frappe.generate_hash(length=8)}).insert()
		self.table = self.make_table()
		self.addCleanup(frappe.set_user, "Administrator")

	def make_table(self, seats=4):
		return (
			frappe.get_doc(
				{
					"doctype": "Resto Table",
					"table_name": f"X{frappe.generate_hash(length=6)}",
					"floor": self.floor.name,
					"shape": "Round",
					"seats": seats,
				}
			)
			.insert()
			.name
		)

	def as_user(self, role):
		frappe.set_user(USERS[role])

	def order(self, lines, table=None, send=1, **details):
		details = {"order_type": "Dine In", "table_no": table or self.table, "guests": 2, **details}
		return orders.submit(details=details, lines=lines, send=send)

	def open_shift(self, opening=1000):
		mine = shifts.get_shifts()["mine"]
		return mine or shifts.open_shift(opening)

	def cook(self, order):
		for name in frappe.get_all("Resto KOT", {"resto_order": order, "kot_type": "New"}, pluck="name"):
			kitchen.set_status(name, "Preparing")
			kitchen.set_status(name, "Ready")

	def pay(self, order, bill, *payments):
		return billing.pay(order, bill, [{"mode": mode, "amount": amount} for mode, amount in payments])

	def test_dine_in_from_seat_to_invoice(self):
		self.as_user("captain")
		before = stock.on_hand(["Beef Patty"])["Beef Patty"]
		order = self.order([{"item": "Cheese Burger", "qty": 2}, {"item": "Cappuccino", "qty": 1}])
		self.assertEqual(order["status"], "In Kitchen")
		self.assertEqual({ticket["station"] for ticket in order["tickets"]}, {"Kitchen", "Bar"})
		self.assertEqual(stock.on_hand(["Beef Patty"])["Beef Patty"], before - 2)
		patty = next(row for row in order["usage"] if row["item"] == "Beef Patty")
		self.assertEqual((patty["before"], patty["after"]), (before, before - 2))

		self.as_user("kitchen")
		self.cook(order["name"])
		self.as_user("captain")
		self.assertEqual(orders.serve(order["name"])["status"], "Served")

		self.as_user("cashier")
		self.open_shift()
		bill = billing.open_checkout(order["name"])["bills"][0]
		self.assertEqual(bill["total"], 1920)
		result = self.pay(order["name"], bill["name"], ("Card", 900), ("Cash", 1100))
		self.assertEqual(result["bill"]["payments"][1]["change"], 80)
		self.assertEqual(result["order"]["status"], "Completed")
		self.assertEqual(frappe.db.get_value("Resto Table", self.table, "needs_cleaning"), 1)

		# Background jobs run as the person who paid the bill, who has no accounting role.
		invoicing.book(bill["name"])
		stock.post_usage()
		self.assertEqual(frappe.session.user, USERS["cashier"])
		self.assertFalse(frappe.db.exists("Resto Ingredient Usage", {"resto_order": order["name"], "posted": 0}))
		frappe.set_user("Administrator")
		invoice = frappe.get_doc("Sales Invoice", frappe.db.get_value("Resto Bill", bill["name"], "invoice"))
		self.assertEqual((invoice.docstatus, invoice.grand_total, invoice.outstanding_amount), (1, 1920, 0))
		self.assertEqual({p.mode_of_payment: p.amount for p in invoice.payments}, {"Card": 900, "Cash": 1020})

	def test_usage_is_posted_to_erpnext_stock(self):
		stock.post_usage()
		on_hand = lambda: flt(  # noqa: E731
			frappe.db.get_value("Bin", {"item_code": "Burger Bun", "warehouse": stock.warehouse()}, "actual_qty")
		)
		before = on_hand()
		order = self.order([{"item": "Cheese Burger", "qty": 3}])
		self.assertEqual(on_hand(), before)
		stock.post_usage()
		self.assertEqual(on_hand(), before - 3)
		orders.cancel_order(order["name"], reason="Guest left")
		stock.post_usage()
		self.assertEqual(on_hand(), before)

	def test_shortage_blocks_or_waits(self):
		stock.post_usage()
		left = stock.on_hand(["Chocolate Cake Slice"])["Chocolate Cake Slice"]
		conf = frappe.get_single("Resto Settings")
		conf.stock_policy = "Block"
		conf.save()
		with self.assertRaises(frappe.ValidationError):
			self.order([{"item": "Chocolate Cake", "qty": left + 1}])
		conf.stock_policy = "Warn"
		conf.save()
		order = self.order([{"item": "Chocolate Cake", "qty": left + 1}], order_type="Take Away")
		self.assertTrue(order["usage"][0]["short"])
		stock.post_usage()
		self.assertTrue(frappe.db.exists("Resto Ingredient Usage", {"resto_order": order["name"], "posted": 0}))
		stock_api.adjust("Chocolate Cake Slice", "receive", 10, 180, "PO 12")
		stock.post_usage()
		self.assertFalse(frappe.db.exists("Resto Ingredient Usage", {"resto_order": order["name"], "posted": 0}))

	def test_half_units_wait_and_a_bad_ingredient_is_kept_apart(self):
		usage = lambda item, qty: frappe._dict(name=item, item=item, qty=qty)  # noqa: E731
		halves = [usage("a", 0.5), usage("b", 0.5), usage("c", 0.5)]
		self.assertEqual(stock.coverable(halves, 10, whole=1), (halves[:2], 1))
		self.assertEqual(stock.coverable(halves, 10, whole=0), (halves, 1.5))
		self.assertEqual(stock.coverable(halves, 0.9, whole=0), (halves[:1], 0.5))

		stock.post_usage()
		order = self.order([{"item": "Cappuccino", "qty": 1}])
		frappe.db.set_value("Item", "Coffee Beans", "disabled", 1)
		frappe.clear_document_cache("Item", "Coffee Beans")
		stock.post_usage()
		rows = dict(
			frappe.get_all("Resto Ingredient Usage", {"resto_order": order["name"]}, ["item", "posted"], as_list=True)
		)
		self.assertEqual(rows, {"Coffee Beans": 0, "Milk": 1})
		frappe.db.set_value("Item", "Coffee Beans", "disabled", 0)
		frappe.clear_document_cache("Item", "Coffee Beans")
		stock.post_usage()
		self.assertFalse(frappe.db.exists("Resto Ingredient Usage", {"resto_order": order["name"], "posted": 0}))

	def test_split_table_and_split_order(self):
		first = self.order([{"item": "French Fries", "qty": 3, "seat": 1}])
		with self.assertRaises(frappe.ValidationError):
			self.order([{"item": "French Fries", "qty": 1}])
		second = self.order([{"item": "French Fries", "qty": 1}], share=1)
		self.assertEqual((first["party"], second["party"]), ("A", "B"))

		row = first["items"][0]["name"]
		result = orders.split_order(first["name"], [{"row": row, "qty": 1}])
		self.assertEqual(result["source"]["items"][0]["qty"], 2)
		self.assertEqual((result["target"]["party"], result["target"]["items"][0]["qty"]), ("C", 1))
		self.cook(first["name"])
		self.assertEqual(frappe.db.get_value("Resto Order", result["target"]["name"], "status"), "Ready")

		merged = orders.merge_orders(result["target"]["name"], second["name"])
		self.assertEqual(sum(line["qty"] for line in merged["target"]["items"]), 2)
		self.assertEqual(frappe.db.get_value("Resto Order", result["target"]["name"], "status"), "Cancelled")

	def test_each_person_pays_their_own_dishes(self):
		self.open_shift()
		order = self.order(
			[
				{"item": "Cheese Burger", "qty": 1, "seat": 1},
				{"item": "Chicken Biryani", "qty": 1, "seat": 2},
				{"item": "French Fries", "qty": 1, "seat": 0},
			]
		)
		bills = billing.split(order["name"], "person")["bills"]
		self.assertEqual([(b["label"], b["total"]) for b in bills], [("Person 1", 750), ("Person 2", 650), ("Shared", 320)])
		result = self.pay(order["name"], bills[0]["name"], ("Cash", 750))
		self.assertEqual(result["order"]["payment_status"], "Partly Paid")
		with self.assertRaises(frappe.ValidationError):
			orders.cancel_order(order["name"], reason="No")
		# What is left can be split again without touching the paid bill.
		row = next(line["name"] for line in result["order"]["items"] if line["item"] == "French Fries")
		result = billing.split(order["name"], "items", [{"label": "Fries", "lines": [{"row": row, "qty": 1}]}])
		self.assertEqual(sorted((b["label"], b["status"]) for b in result["bills"]), [("Fries", "Unpaid"), ("Person 1", "Paid"), ("Remaining", "Unpaid")])
		for bill in result["bills"]:
			if bill["status"] == "Unpaid":
				final = self.pay(order["name"], bill["name"], ("Card", bill["total"]))
		self.assertEqual(final["order"]["payment_status"], "Paid")
		self.cook(order["name"])
		self.assertEqual(orders.serve(order["name"])["status"], "Completed")

	def test_retries_do_not_double(self):
		self.open_shift()
		details = {"order_type": "Take Away", "client_id": frappe.generate_hash()}
		lines = [{"item": "Cappuccino", "qty": 1, "client_id": frappe.generate_hash()}]
		one = orders.submit(details=details, lines=lines)
		two = orders.submit(details=details, lines=lines)
		self.assertEqual(one["name"], two["name"])
		self.assertEqual(len(two["items"]), 1)
		self.assertEqual(frappe.db.count("Resto KOT", {"resto_order": one["name"]}), 1)
		bill = billing.open_checkout(one["name"])["bills"][0]["name"]
		payment = [{"mode": "Cash", "amount": 420, "client_id": frappe.generate_hash()}]
		billing.pay(one["name"], bill, payment)
		self.assertEqual(billing.pay(one["name"], bill, payment)["bill"]["paid"], 420)

	def test_taxes_service_discount_and_rounding_match_the_invoice(self):
		self.open_shift()
		company = frappe.get_cached_doc("Company", frappe.get_cached_doc("POS Profile", settings().pos_profile).company)
		account = frappe.db.get_value("Account", {"company": company.name, "account_type": "Tax", "is_group": 0})
		income = frappe.db.get_value("Account", {"company": company.name, "root_type": "Income", "is_group": 0})
		for inclusive in (0, 1):
			template = frappe.get_doc(
				{
					"doctype": "Sales Taxes and Charges Template",
					"title": frappe.generate_hash(length=8),
					"company": company.name,
					"taxes": [
						{"charge_type": "On Net Total", "account_head": account, "description": "GST", "rate": 13, "included_in_print_rate": inclusive}
					],
				}
			).insert()
			pos = frappe.get_doc("POS Profile", settings().pos_profile)
			pos.taxes_and_charges = template.name
			pos.save()
			conf = frappe.get_single("Resto Settings")
			conf.update({"service_charge_percent": 7.5, "service_charge_account": income, "round_total_to": 5})
			conf.save()
			table = self.make_table()
			order = self.order([{"item": "Cheese Burger", "qty": 3, "seat": 1}, {"item": "Iced Latte", "qty": 1, "seat": 2}], table=table)
			billing.set_discount(order["name"], "Percent", 7, "Regular guest")
			for bill in billing.split(order["name"], "person")["bills"]:
				self.assertEqual(bill["total"] % 5, 0)
				self.pay(order["name"], bill["name"], ("Card", bill["total"]))
				invoicing.book(bill["name"])
				booked = frappe.db.get_value(
					"Sales Invoice", {"resto_bill": bill["name"]}, ["grand_total", "outstanding_amount"]
				)
				self.assertEqual(booked, (bill["total"], 0))

	def test_refund_makes_a_credit_note(self):
		self.open_shift()
		order = self.order([{"item": "Iced Latte", "qty": 2}], order_type="Take Away")
		bill = billing.open_checkout(order["name"])["bills"][0]["name"]
		self.pay(order["name"], bill, ("Cash", 960))
		invoicing.book(bill)
		cash = shifts.get_shifts()["mine"]["expected"]["Cash"]
		billing.refund(bill, "Wrong order")
		self.assertEqual(shifts.get_shifts()["mine"]["expected"]["Cash"], cash - 960)
		invoicing.book(bill)
		note = frappe.db.get_value("Resto Bill", bill, "credit_note")
		self.assertEqual(frappe.db.get_value("Sales Invoice", note, ["is_return", "grand_total"]), (1, -960))

	def test_roles(self):
		order = self.order([{"item": "French Fries", "qty": 1}])
		self.as_user("captain")
		with self.assertRaises(frappe.PermissionError):
			orders.cancel_order(order["name"], reason="x")
		bill = billing.open_checkout(order["name"])["bills"][0]["name"]
		with self.assertRaises(frappe.PermissionError):
			self.pay(order["name"], bill, ("Cash", 320))
		frappe.db.set_value("Resto Shift", {"cashier": USERS["cashier"], "status": "Open"}, "status", "Closed")
		self.as_user("cashier")
		with self.assertRaises(frappe.PermissionError):
			billing.set_discount(order["name"], "Percent", 25, "Friend")
		with self.assertRaises(frappe.ValidationError):
			self.pay(order["name"], bill, ("Cash", 320))  # no open shift
		self.as_user("kitchen")
		with self.assertRaises(frappe.PermissionError):
			self.order([{"item": "French Fries", "qty": 1}])
		self.as_user("supervisor")
		billing.set_discount(order["name"], "Percent", 25, "Friend")
		self.as_user("manager")
		orders.cancel_order(order["name"], reason="Test")
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			floor.get_floor()

	def test_shift_needs_another_person_to_approve(self):
		self.as_user("supervisor")
		shift = self.open_shift(500)
		shifts.move_cash(shift["name"], "Out", 200, "Vegetables")
		expected = shifts.get_shifts()["mine"]["expected"]
		closed = shifts.close_shift(shift["name"], {**expected, "Cash": expected["Cash"] - 20})
		self.assertEqual(closed["difference"], -20)
		with self.assertRaises(frappe.ValidationError):
			shifts.approve_shift(shift["name"])
		self.as_user("manager")
		self.assertEqual(shifts.approve_shift(shift["name"])["status"], "Approved")

	def test_manager_receives_stock_and_adds_ingredients(self):
		self.as_user("manager")
		before = stock.on_hand(["Potato"])["Potato"]
		stock_api.adjust("Potato", "receive", 5, 95, "PO 7")
		stock_api.adjust("Potato", "write_off", 2, note="Spoiled")
		self.assertEqual(stock.on_hand(["Potato"])["Potato"], before + 3)
		name = stock_api.new_ingredient(f"Herb {frappe.generate_hash(length=6)}", "Kg", 3, 100, 1)
		self.assertEqual(stock.on_hand([name])[name], 3)
		self.as_user("supervisor")
		with self.assertRaises(frappe.PermissionError):
			stock_api.adjust("Potato", "receive", 5)

	def test_reservations_cannot_overlap(self):
		start = add_to_date(now_datetime(), minutes=20, as_datetime=True)
		details = {"customer_name": "Sara", "guests": 2, "table_no": self.table, "from_time": str(start), "minutes": 60}
		name = reservations.save(details)
		with self.assertRaises(frappe.ValidationError):
			reservations.save({**details, "from_time": str(add_to_date(start, minutes=30))})
		reservations.save({**details, "from_time": str(add_to_date(start, minutes=60))})
		self.assertNotIn(self.table, [row.name for row in reservations.free_tables(str(start), 30, 2)])
		table = next(row for row in floor.get_floor()["tables"] if row.name == self.table)
		self.assertTrue(table.reservation.holding)
		orders.submit(
			details={"order_type": "Dine In", "table_no": self.table, "guests": 2}, lines=[], send=0, reservation=name
		)
		self.assertEqual(frappe.db.get_value("Resto Reservation", name, "status"), "Seated")

	def test_move_and_join_tables(self):
		other, third = self.make_table(), self.make_table()
		order = self.order([{"item": "French Fries", "qty": 1}])
		floor.join_tables(self.table, [other])
		with self.assertRaises(frappe.ValidationError):
			floor.join_tables(third, [other])
		floor.move_order(order["name"], third)
		self.assertEqual(frappe.db.get_value("Resto KOT", {"resto_order": order["name"]}, "table_no"), third)
		self.assertEqual(
			frappe.db.get_value("Resto Table", self.table, "needs_cleaning"), 1
		)
		self.assertIsNone(frappe.db.get_value("Resto Table", other, "joined_to"))

	def test_kitchen_board_and_item_ticks(self):
		order = self.order([{"item": "French Fries", "qty": 1}, {"item": "Garden Salad", "qty": 2}])
		ticket = next(t for t in kitchen.get_board("Kitchen")["tickets"] if t.name == order["tickets"][0]["name"])
		self.assertEqual(len(ticket["items"]), 2)
		salad = next(line["name"] for line in order["items"] if line["item"] == "Garden Salad")
		orders.cancel_items(order["name"], [{"row": salad, "qty": 1}], "Changed mind")
		board = kitchen.get_board("Kitchen")["tickets"]
		cancel = next(t for t in board if t.kot_type == "Cancel" and t.table_no == self.table)
		self.assertEqual(kitchen.set_status(cancel.name, "Served")["status"], "Acknowledged")
		lines = next(t for t in board if t.name == ticket.name)["items"]
		self.assertEqual(sum(line.qty for line in lines if line.cancelled), 1)
		for line in lines:
			if not line.cancelled:
				status = kitchen.mark_line(ticket.name, line.name)["status"]
		self.assertEqual(status, "Ready")
		self.assertEqual(orders.get_order(order["name"])["status"], "Ready")

	def addon(self, group, name, count=1):
		return {
			"addon": frappe.db.get_value("Resto Add-on", {"parent": group, "addon_name": name}, "name"),
			"count": count,
		}

	def choice(self, combo, dish, *addons):
		return {
			"choice": frappe.db.get_value("Resto Combo Item", {"parent": combo, "dish": dish}, "name"),
			"addons": list(addons),
		}

	def meal(self, *burger_addons, side="French Fries", drink="Mint Lemonade", **line):
		name = "Cheese Burger Meal"
		parts = [self.choice(name, "Cheese Burger", *burger_addons), self.choice(name, side), self.choice(name, drink)]
		return {"item": name, "qty": 1, **line, "parts": parts}

	def on_hand(self, *items):
		left = stock.on_hand(list(items))
		return [flt(left[item], 4) for item in items]

	def test_addons_change_price_stock_kitchen_and_invoice(self):
		self.open_shift()
		cheese, patty = self.on_hand("Cheese Slice", "Beef Patty")
		extras = [self.addon("Burger Extras", "Extra Cheese", 2), self.addon("Burger Extras", "Extra Beef Patty")]
		order = self.order([{"item": "Cheese Burger", "qty": 2, "addons": extras}, {"item": "Cheese Burger", "qty": 1}])
		self.assertEqual([row["rate"] for row in order["items"]], [750 + 160 + 280, 750])
		self.assertEqual(order["items"][0]["details"], ["2× Extra Cheese, Extra Beef Patty"])
		self.assertEqual(order["tickets"][0]["items"][0]["addons"], "2× Extra Cheese, Extra Beef Patty")
		self.assertEqual(self.on_hand("Cheese Slice", "Beef Patty"), [cheese - 7, patty - 5])

		# Taking one off gives its add-ons back, and strikes the right line on the ticket.
		orders.cancel_items(order["name"], [{"row": order["items"][0]["name"], "qty": 1}], "Changed mind")
		self.assertEqual(self.on_hand("Cheese Slice", "Beef Patty"), [cheese - 4, patty - 3])
		lines = frappe.get_all(
			"Resto KOT Item", {"parent": order["tickets"][0]["name"], "cancelled": 1}, ["qty", "addons"]
		)
		self.assertEqual([(line.qty, line.addons) for line in lines], [(1, "2× Extra Cheese, Extra Beef Patty")])

		bill = billing.open_checkout(order["name"])["bills"][0]
		self.assertEqual(bill["total"], 1190 + 750)
		before = {row.addon: row.qty for row in run("addon_sales", self.today())[1]}
		self.pay(order["name"], bill["name"], ("Cash", 1940))
		invoicing.book(bill["name"])
		self.assertEqual(frappe.db.get_value("Sales Invoice", {"resto_bill": bill["name"]}, "grand_total"), 1940)
		after = {row.addon: row.qty for row in run("addon_sales", self.today())[1]}
		self.assertEqual(after["Extra Cheese"] - before.get("Extra Cheese", 0), 2)

	def today(self):
		day = str(now_datetime().date())
		return {"from_date": day, "to_date": day}

	def test_addon_rules(self):
		mild, hot = self.addon("Spice Level", "Mild"), self.addon("Spice Level", "Hot")
		cheese = self.addon("Burger Extras", "Extra Cheese")
		for addons in ([], [mild, hot], [mild, cheese], [{**mild, "count": -1}]):
			with self.assertRaises(frappe.ValidationError):
				self.order([{"item": "Tikka Rice Bowl", "qty": 1, "addons": addons}])
		self.assertEqual(self.order([{"item": "Tikka Rice Bowl", "qty": 1, "addons": [hot]}])["totals"]["total"], 720)
		other = self.make_table()
		self.addCleanup(frappe.db.set_value, "Resto Add-on", cheese["addon"], "available", 1)
		self.as_user("kitchen")
		boot.set_addon_available(cheese["addon"], 0)
		self.as_user("captain")
		with self.assertRaises(frappe.PermissionError):
			boot.set_addon_available(cheese["addon"], 1)
		with self.assertRaises(frappe.ValidationError):
			self.order([{"item": "Cheese Burger", "qty": 1, "addons": [cheese]}], table=other)

	def test_combo_from_order_to_invoice(self):
		self.open_shift()
		items = ("Burger Bun", "Cheese Slice", "Potato", "Lemon", "Milk")
		before = self.on_hand(*items)
		order = self.order([self.meal(self.addon("Burger Extras", "Extra Cheese"), drink="Iced Latte", qty=2, seat=1)])
		self.assertEqual(len(order["items"]), 1)
		meal = order["items"][0]
		self.assertEqual((meal["rate"], order["totals"]["total"]), (1250 + 150 + 80, 2960))
		self.assertEqual(meal["details"], ["Cheese Burger (Extra Cheese)", "French Fries", "Iced Latte"])
		self.assertEqual(
			{ticket["station"]: [row["item_name"] for row in ticket["items"]] for ticket in order["tickets"]},
			{"Kitchen": ["Cheese Burger", "French Fries"], "Bar": ["Iced Latte"]},
		)
		self.assertEqual(order["tickets"][0]["items"][0]["combo"], "Cheese Burger Meal")
		self.assertEqual(
			self.on_hand(*items), [flt(b - used, 4) for b, used in zip(before, (2, 4, 0.5, 0, 0.4), strict=True)]
		)

		# The combo follows its slowest dish.
		bar = next(ticket["name"] for ticket in order["tickets"] if ticket["station"] == "Bar")
		kitchen.set_status(bar, "Ready")
		self.assertEqual(orders.get_order(order["name"])["items"][0]["status"], "Sent")
		served = orders.serve(order["name"])
		self.assertEqual([part["status"] for part in served["items"][0]["parts"]], ["Sent", "Sent", "Served"])
		with self.assertRaises(frappe.ValidationError):
			orders.cancel_items(order["name"], [{"row": meal["name"], "qty": 1}], "Too late")
		part = frappe.db.get_value("Resto Order Item", {"parent": order["name"], "item": "French Fries"}, "name")
		with self.assertRaises(frappe.ValidationError):
			orders.cancel_items(order["name"], [{"row": part, "qty": 1}], "Only the fries")

		sold = {row["item"]: row for row in run("dish_sales", self.today())[1]}
		bill = billing.split(order["name"], "person")["bills"][0]
		self.assertEqual((bill["total"], bill["items"][0]["details"]), (2960, meal["details"]))
		self.pay(order["name"], bill["name"], ("Card", 1000), ("Cash", 1960))
		invoicing.book(bill["name"])
		invoice = frappe.get_doc("Sales Invoice", {"resto_bill": bill["name"]})
		self.assertEqual((invoice.grand_total, [row.item_code for row in invoice.items]), (2960, ["Cheese Burger Meal"]))
		self.assertIn("Iced Latte", invoice.items[0].description)
		after = {row["item"]: row for row in run("dish_sales", self.today())[1]}
		fries = lambda rows: rows.get("French Fries", {}).get("in_combos", 0)  # noqa: E731
		self.assertEqual(fries(after) - fries(sold), 2)
		food = next(ticket["name"] for ticket in order["tickets"] if ticket["station"] == "Kitchen")
		kitchen.set_status(food, "Ready")
		self.assertEqual(orders.serve(order["name"])["status"], "Completed")

	def test_combo_stays_whole_when_split_moved_or_cancelled(self):
		self.open_shift()
		before = self.on_hand("Burger Bun", "Lemon")
		order = self.order([self.meal(qty=3)])
		row = order["items"][0]["name"]
		result = orders.split_order(order["name"], [{"row": row, "qty": 1}])
		for side, qty in (("source", 2), ("target", 1)):
			line = result[side]["items"][0]
			self.assertEqual((line["qty"], [part["qty"] for part in line["parts"]]), (qty, [qty] * 3))
			self.assertEqual(result[side]["totals"]["total"], 1250 * qty)
		orders.set_seat(order["name"], row, 2)
		self.assertEqual(
			set(frappe.get_all("Resto Order Item", {"parent": order["name"]}, pluck="seat")), {2}
		)
		left = orders.cancel_items(order["name"], [{"row": row, "qty": 1}], "Not hungry")
		self.assertEqual(left["totals"]["total"], 1250)
		self.assertEqual(self.on_hand("Burger Bun", "Lemon"), [before[0] - 2, before[1] - 4])

		merged = orders.merge_orders(order["name"], result["target"]["name"])["target"]
		self.assertEqual((merged["totals"]["total"], len(merged["items"])), (2500, 2))
		bills = billing.split(
			merged["name"], "items", [{"label": "One", "lines": [{"row": merged["items"][0]["name"], "qty": 1}]}]
		)["bills"]
		self.assertEqual([bill["total"] for bill in bills], [1250, 1250])
		for bill in bills:
			paid = self.pay(merged["name"], bill["name"], ("Cash", 1250))
		self.assertEqual(paid["order"]["payment_status"], "Paid")

		order = self.order([self.meal()], table=self.make_table())
		orders.cancel_order(order["name"], reason="Guest left")
		self.assertEqual(self.on_hand("Burger Bun", "Lemon"), [before[0] - 2, before[1] - 4])
		self.assertEqual(
			set(frappe.get_all("Resto Order Item", {"parent": order["name"]}, pluck="kitchen_status")), {"Cancelled"}
		)

	def test_combo_uses_stock_when_paid(self):
		self.open_shift()
		conf = frappe.get_single("Resto Settings")
		conf.deduct_on = "Payment"
		conf.save()
		buns, cheese = self.on_hand("Burger Bun", "Cheese Slice")
		order = self.order([self.meal(self.addon("Burger Extras", "Extra Cheese"), qty=2)])
		self.assertEqual(self.on_hand("Burger Bun"), [buns])
		row = order["items"][0]["name"]
		bills = billing.split(order["name"], "items", [{"lines": [{"row": row, "qty": 1}]}])["bills"]
		self.pay(order["name"], bills[0]["name"], ("Cash", 1330))
		self.assertEqual(self.on_hand("Burger Bun", "Cheese Slice"), [buns - 1, cheese - 2])

	def test_combo_choices_are_checked(self):
		name = "Cheese Burger Meal"
		burger, fries = self.choice(name, "Cheese Burger"), self.choice(name, "French Fries")
		salad, drink = self.choice(name, "Garden Salad"), self.choice(name, "Cappuccino")
		for parts in ([], [fries], [fries, salad, drink], [fries, drink, {"choice": "gone"}]):
			with self.assertRaises(frappe.ValidationError):
				self.order([{"item": name, "qty": 1, "parts": parts}])
		# A part without a choice needs no pick.
		order = self.order([{"item": name, "qty": 1, "parts": [fries, drink]}], send=0)
		self.assertEqual(order["items"][0]["details"][0], "Cheese Burger")
		self.assertEqual(orders.cancel_items(order["name"], [{"row": order["items"][0]["name"]}])["items"], [])
		for dish in ("Cappuccino", "Cheese Burger"):
			self.addCleanup(frappe.db.set_value, "Resto Menu Item", dish, "available", 1)
		boot.set_available("Cappuccino", 0)
		with self.assertRaises(frappe.ValidationError):
			self.order([{"item": name, "qty": 1, "parts": [burger, fries, drink]}], table=self.make_table())
		boot.set_available("Cheese Burger", 0)
		menu = boot.get_menu()
		self.assertFalse(next(dish for dish in menu["dishes"] if dish["item"] == name).available)
		doc = frappe.get_doc("Resto Menu Item", "Pizza for Two")
		doc.append("combo_items", {"slot": "Extra", "dish": name})
		with self.assertRaises(frappe.ValidationError):
			doc.save()

	def test_reports_run(self):
		today = str(now_datetime().date())
		for name in REPORTS:
			columns, rows = run(name, {"from_date": today, "to_date": today})
			self.assertTrue(columns)
			self.assertIsInstance(rows, (list, tuple))
