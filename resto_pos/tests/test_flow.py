import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, flt, now_datetime

from resto_pos import invoicing, menu, pin, shift_entries, stock
from resto_pos.api import billing, boot, floor, kitchen, offline, orders, reservations, shifts, staff
from resto_pos.api import pin as pin_api
from resto_pos.api import stock as stock_api
from resto_pos.permissions import can
from resto_pos.reporting import REPORTS, run
from resto_pos.utils import business_date, settings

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
		# Tests share one transaction, so dishes marked sold out in one are put back for the next.
		frappe.db.sql("update `tabResto Menu Item` set available = 1")
		conf = frappe.get_single("Resto Settings")
		conf.update(
			{
				"deduct_on": "Send to Kitchen",
				"stock_policy": "Warn",
				"service_charge_percent": 0,
				"round_total_to": 0,
				"require_shift": 1,
				"max_cashier_discount": 10,
				"require_guest_details": 0,
				"day_ends_at": 0,
				"permissions": [],
			}
		)
		conf.save()
		self.floor = frappe.get_doc({"doctype": "Resto Floor", "floor_name": frappe.generate_hash(length=8)}).insert()
		self.table = self.make_table()
		self.addCleanup(frappe.set_user, "Administrator")
		# Nothing is sold without a shift.
		self.open_shift()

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
		"""The open shift of the restaurant, or a new one that Administrator opens."""
		user = frappe.session.user
		frappe.set_user("Administrator")
		try:
			return shifts.get_shifts()["open"] or shifts.open_shift(opening)
		finally:
			frappe.set_user(user)

	def cook(self, order):
		for name in frappe.get_all("Resto KOT", {"resto_order": order, "kot_type": "New"}, pluck="name"):
			kitchen.set_status(name, "Preparing")
			kitchen.set_status(name, "Ready")

	def pay(self, order, bill, *payments):
		return billing.pay(order, bill, [{"mode": mode, "amount": amount} for mode, amount in payments])

	def finish(self, order):
		"""Cook and serve everything, whoever is signed in."""
		user = frappe.session.user
		frappe.set_user("Administrator")
		self.cook(order)
		if frappe.db.get_value("Resto Order", order, "status") == "Ready":
			orders.serve(order)
		frappe.set_user(user)

	def invoice_of(self, bill):
		return frappe.db.get_value("Resto Bill", bill["name"], "invoice")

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
		invoicing.book(order["name"])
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
		self.cook(result["target"]["name"])
		self.assertEqual(frappe.db.get_value("Resto Order", result["target"]["name"], "status"), "Ready")
		self.assertEqual(frappe.db.get_value("Resto Order", first["name"], "status"), "In Kitchen")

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

	def test_checkout_shows_what_each_person_would_pay(self):
		self.open_shift()
		order = self.order([{"item": "Cheese Burger", "qty": 1, "seat": 1}, {"item": "Chicken Biryani", "qty": 1, "seat": 2}])
		checkout = billing.open_checkout(order["name"])
		self.assertEqual([(row["seat"], row["total"]) for row in checkout["people"]], [(1, 750), (2, 650)])
		self.assertEqual(checkout["together"], checkout["bills"][0]["total"])
		bills = billing.split(order["name"], "person")["bills"]
		self.assertEqual([bill["total"] for bill in bills], [750, 650])
		# Card and cash in one go, with the change out of the cash.
		result = self.pay(order["name"], bills[0]["name"], ("Card", 500), ("Cash", 300))
		self.assertEqual((result["bill"]["status"], result["bill"]["payments"][1]["change"]), ("Paid", 50))
		self.assertEqual([row["seat"] for row in result["people"]], [2])
		self.assertEqual(result["together"], 650)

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
			bills = billing.split(order["name"], "person")["bills"]
			for bill in bills:
				self.assertEqual(bill["total"] % 5, 0)
				self.assertIsNone(self.invoice_of(bills[0]))
				self.pay(order["name"], bill["name"], ("Card", bill["total"]))
				invoicing.book(order["name"])
			self.assertEqual(len({self.invoice_of(bill) for bill in bills}), 1)
			total = sum(bill["total"] for bill in bills)
			booked = frappe.db.get_value("Sales Invoice", self.invoice_of(bills[0]), ["grand_total", "outstanding_amount"])
			self.assertEqual(booked, (total, 0))
			self.assertEqual(orders.get_order(order["name"])["totals"]["total"], total)

			# One guest gets the money back. The other one stays on the invoice.
			billing.refund(bills[0]["name"], "Hair in the food")
			invoicing.book(order["name"])
			invoicing.book(order["name"])
			notes = frappe.get_all(
				"Sales Invoice", {"return_against": self.invoice_of(bills[0]), "docstatus": 1}, ["grand_total", "outstanding_amount"]
			)
			self.assertEqual([(note.grand_total, note.outstanding_amount) for note in notes], [(-bills[0]["total"], 0)])

	def test_guests_who_pay_apart_share_one_invoice(self):
		self.open_shift()
		order = self.order(
			[
				{"item": "Cheese Burger", "qty": 1, "seat": 1},
				{"item": "Chicken Biryani", "qty": 1, "seat": 2},
				{"item": "French Fries", "qty": 1, "seat": 3},
			]
		)
		bills = billing.split(order["name"], "person")["bills"]
		self.pay(order["name"], bills[0]["name"], ("Cash", 750))
		self.finish(order["name"])
		invoicing.book(order["name"])
		self.assertIsNone(self.invoice_of(bills[0]))
		self.assertNotIn(order["name"], invoicing.waiting(force=True))
		# A guest who was refunded before the order is done never reaches the accounts.
		billing.refund(bills[0]["name"], "Wrong amount")
		again = [bill for bill in billing.open_checkout(order["name"])["bills"] if bill["status"] == "Unpaid"]
		self.assertEqual(sum(bill["total"] for bill in again), 1720)
		for bill in billing.split(order["name"], "person")["bills"]:
			if bill["status"] == "Unpaid":
				last = self.pay(order["name"], bill["name"], ("Card", 100), ("Cash", bill["total"] - 100))
		self.assertEqual(last["order"]["status"], "Completed")
		invoicing.book(order["name"])
		names = frappe.get_all("Sales Invoice", {"resto_order": order["name"]}, pluck="name")
		self.assertEqual(len(names), 1)
		invoice = frappe.get_doc("Sales Invoice", names[0])
		self.assertEqual((invoice.grand_total, invoice.outstanding_amount, len(invoice.items)), (1720, 0, 3))
		self.assertEqual(invoice.resto_order_no, str(order["token"]))
		self.assertEqual(
			[(row.resto_paid_by, row.mode_of_payment, row.amount) for row in invoice.payments[:2]],
			[("Person 1", "Card", 100), ("Person 1", "Cash", 650)],
		)

	def test_money_on_a_forgotten_order_is_booked(self):
		self.open_shift()
		order = self.order([{"item": "Cheese Burger", "qty": 1, "seat": 1}, {"item": "Chicken Biryani", "qty": 1, "seat": 2}])
		bill = billing.split(order["name"], "person")["bills"][0]
		self.pay(order["name"], bill["name"], ("Cash", 750))
		frappe.db.set_value("Resto Bill", bill["name"], "paid_at", add_to_date(now_datetime(), hours=-7))
		invoicing.book(order["name"])
		self.assertEqual(frappe.db.get_value("Sales Invoice", self.invoice_of(bill), "grand_total"), 750)

	def test_discount_for_one_guest(self):
		self.open_shift()
		order = self.order([{"item": "Cheese Burger", "qty": 2, "seat": 1}, {"item": "Chicken Biryani", "qty": 1, "seat": 2}])
		first, second = billing.split(order["name"], "person")["bills"]
		self.pay(order["name"], first["name"], ("Cash", 1500))
		with self.assertRaises(frappe.ValidationError):
			billing.set_discount(order["name"], "Percent", 10, "Late food")
		with self.assertRaises(frappe.ValidationError):
			billing.set_discount(order["name"], "Percent", 10, "Late food", first["name"])
		result = billing.set_discount(order["name"], "Amount", 50, "Late food", second["name"])
		self.assertEqual([bill["total"] for bill in result["bills"]], [1500, 600])
		self.assertEqual(result["order"]["totals"]["total"], 2100)
		self.assertEqual(billing.set_discount(order["name"], "Percent", 0, bill=second["name"])["bills"][1]["total"], 650)
		billing.set_discount(order["name"], "Percent", 10, "Late food", second["name"])
		self.pay(order["name"], second["name"], ("Cash", 585))
		invoicing.book(order["name"])
		invoice = frappe.db.get_value("Sales Invoice", self.invoice_of(first), ["grand_total", "discount_amount"])
		self.assertEqual(invoice, (2085, 65))
		self.assertEqual(self.invoice_of(first), self.invoice_of(second))

	def test_discount_on_one_dish_and_on_the_bill(self):
		self.open_shift()
		order = self.order([{"item": "Cheese Burger", "qty": 3, "seat": 1}, {"item": "Chicken Biryani", "qty": 1, "seat": 2}])
		burger = next(row["name"] for row in order["items"] if row["item"] == "Cheese Burger")
		with self.assertRaises(frappe.ValidationError):
			billing.set_dish_discount(order["name"], burger, 20)
		# One of the three burgers was cold.
		result = billing.set_dish_discount(order["name"], burger, 20, "Cold", qty=1)
		self.assertEqual(sorted((row["qty"], row["discount"]) for row in result["order"]["items"]), [(1, 0), (1, 150), (2, 0)])
		self.assertEqual(result["together"], 2750)
		result = billing.set_discount(order["name"], "Percent", 10, "Regular guest")
		self.assertEqual((result["together"], result["order"]["totals"]["total"]), (2475, 2475))
		self.assertEqual((result["bills"][0]["item_discount"], result["bills"][0]["discount"]), (150, 425))
		first, second = billing.split(order["name"], "person")["bills"]
		self.assertEqual((first["total"], second["total"]), (1890, 585))
		self.pay(order["name"], first["name"], ("Cash", 1890))
		with self.assertRaises(frappe.ValidationError):
			billing.set_dish_discount(order["name"], burger, 0)
		self.assertEqual(orders.get_order(order["name"])["totals"]["total"], 2475)
		self.pay(order["name"], second["name"], ("Card", 585))
		invoicing.book(order["name"])
		invoice = frappe.get_doc("Sales Invoice", self.invoice_of(first))
		self.assertEqual((invoice.grand_total, invoice.discount_amount), (2475, 275))
		self.assertEqual(sorted((row.qty, row.rate, row.discount_percentage) for row in invoice.items), [(1, 600, 20), (1, 650, 0), (2, 750, 0)])
		billing.refund(first["name"], "Not happy")
		invoicing.book(order["name"])
		note = frappe.db.get_value("Resto Bill", first["name"], "credit_note")
		self.assertEqual(frappe.db.get_value("Sales Invoice", note, "grand_total"), -1890)
		given = [row for row in run("discounts_refunds", self.today())[1] if row.bill == second["name"]]
		self.assertEqual([row.reason for row in given], ["Regular guest"])

	def test_cashier_limit_counts_all_discounts(self):
		order = self.order([{"item": "Cheese Burger", "qty": 1}])
		row = order["items"][0]["name"]
		self.as_user("cashier")
		with self.assertRaises(frappe.PermissionError):
			billing.set_dish_discount(order["name"], row, 15, "Friend")
		billing.set_dish_discount(order["name"], row, 10, "Friend")
		with self.assertRaises(frappe.PermissionError):
			billing.set_discount(order["name"], "Percent", 10, "Friend")
		self.as_user("supervisor")
		self.assertEqual(billing.set_discount(order["name"], "Percent", 10, "Friend")["together"], 607.5)

	def test_refund_makes_a_credit_note(self):
		self.open_shift()
		order = self.order([{"item": "Iced Latte", "qty": 2}], order_type="Take Away")
		bill = billing.open_checkout(order["name"])["bills"][0]["name"]
		self.pay(order["name"], bill, ("Cash", 960))
		invoicing.book(order["name"])
		cash = shifts.get_shifts()["open"]["expected"]["Cash"]
		billing.refund(bill, "Wrong order")
		self.assertEqual(shifts.get_shifts()["open"]["expected"]["Cash"], cash - 960)
		invoicing.book(order["name"])
		note = frappe.db.get_value("Resto Bill", bill, "credit_note")
		self.assertEqual(frappe.db.get_value("Sales Invoice", note, ["is_return", "grand_total"]), (1, -960))

	def finished(self, lines, *payments, **details):
		"""A paid take away order that was handed over."""
		order = self.order(lines, order_type="Take Away", table_no=None, **details)
		bill = billing.open_checkout(order["name"])["bills"][0]
		self.pay(order["name"], bill["name"], *(payments or [("Cash", bill["total"])]))
		self.finish(order["name"])
		self.assertEqual(frappe.db.get_value("Resto Order", order["name"], "status"), "Completed")
		return order["name"]

	def picks(self, order, **wanted):
		return [
			{"bill": bill["name"], "line": line["name"], "qty": wanted[key], "of": line["qty"]}
			for bill in billing.get_return(order)["bills"]
			for line in bill["items"]
			for key in wanted
			if line["item_name"].endswith(key)
		]

	def test_return_of_one_dish(self):
		patties = lambda: stock.on_hand(["Beef Patty"])["Beef Patty"]  # noqa: E731
		before = patties()
		order = self.finished([{"item": "Cheese Burger", "qty": 2}, {"item": "Iced Latte", "qty": 1}], ("Card", 1000), ("Cash", 980))
		invoicing.book(order)
		sold = frappe.db.get_value("Resto Bill", {"resto_order": order}, "invoice")
		self.assertEqual(patties(), before - 2)
		self.as_user("captain")
		with self.assertRaises(frappe.PermissionError):
			billing.get_return(order)
		self.as_user("cashier")
		expected = lambda: shifts.view(frappe.get_doc("Resto Shift", self.open_shift()["name"]))["expected"]  # noqa: E731
		money = expected()
		picks = self.picks(order, Burger=1)
		self.assertEqual(billing.preview_return(picks)["total"], 750)
		with self.assertRaises(frappe.ValidationError):
			billing.return_items(order, picks, " ")
		result = billing.return_items(order, picks, "Food was cold", "Card")
		self.assertEqual([(row["mode"], row["amount"]) for row in result["returned"][0]["payments"]], [("Card", 750)])
		self.assertEqual((expected()["Card"], expected()["Cash"]), (money["Card"] - 750, money["Cash"]))
		self.assertEqual(patties(), before - 1)
		self.assertEqual((result["order"]["totals"]["total"], result["order"]["totals"]["returned"]), (1230, 750))
		self.assertEqual({row["item"]: row["returned"] for row in result["order"]["items"]}, {"Cheese Burger": 1, "Iced Latte": 0})
		# A repeated request gives nothing back twice.
		with self.assertRaises(frappe.ValidationError):
			billing.return_items(order, picks, "Food was cold", "Card")
		invoicing.book(order)
		# Later the rest comes back too.
		billing.return_items(order, self.picks(order, Burger=1, Latte=1), "Not happy")
		invoicing.book(order)
		invoicing.book(order)
		self.assertEqual(patties(), before)
		stock.post_usage()
		frappe.set_user("Administrator")
		self.assertEqual(patties(), before)
		notes = frappe.get_all("Sales Invoice", {"return_against": sold, "docstatus": 1}, ["name", "grand_total", "outstanding_amount"], order_by="creation")
		self.assertEqual(sorted(row.grand_total for row in notes), [-1230, -750])
		self.assertEqual([row.outstanding_amount for row in notes], [0, 0])
		row = next(row for row in orders.list_orders(state="closed")["orders"] if row.name == order)
		self.assertEqual((row.total, row.returned), (0, 1980))

	def test_return_with_discount_service_and_rounding(self):
		company = frappe.get_cached_doc("Company", frappe.get_cached_doc("POS Profile", settings().pos_profile).company)
		account = frappe.db.get_value("Account", {"company": company.name, "account_type": "Tax", "is_group": 0})
		income = frappe.db.get_value("Account", {"company": company.name, "root_type": "Income", "is_group": 0})
		conf = frappe.get_single("Resto Settings")
		conf.update({"service_charge_percent": 7.5, "service_charge_account": income, "round_total_to": 5})
		conf.save()
		for inclusive in (0, 1):
			tax = {"charge_type": "On Net Total", "account_head": account, "description": "GST", "rate": 13, "included_in_print_rate": inclusive}
			template = frappe.get_doc(
				{"doctype": "Sales Taxes and Charges Template", "title": frappe.generate_hash(length=8), "company": company.name, "taxes": [tax]}
			).insert()
			pos = frappe.get_doc("POS Profile", settings().pos_profile)
			pos.taxes_and_charges = template.name
			pos.save()
			order = self.order([{"item": "Cheese Burger", "qty": 3, "seat": 1}, {"item": "Iced Latte", "qty": 1, "seat": 2}], table=self.make_table())
			burger = next(row["name"] for row in order["items"] if row["item"] == "Cheese Burger")
			billing.set_dish_discount(order["name"], burger, 10, "Cold")
			billing.set_discount(order["name"], "Percent", 7, "Regular guest")
			bills = billing.split(order["name"], "person")["bills"]
			for bill in bills:
				self.pay(order["name"], bill["name"], ("Card", bill["total"]))
			self.finish(order["name"])
			invoicing.book(order["name"])
			# The tax rate changes before the guest comes back.
			frappe.db.set_value("Sales Taxes and Charges", {"parent": template.name}, "rate", 20)
			frappe.clear_document_cache("Sales Taxes and Charges Template", template.name)
			for _again in range(2):
				back = billing.return_items(order["name"], self.picks(order["name"], Burger=1), "Cold")["returned"][0]
				self.assertEqual(back["total"] % 5, 0)
				invoicing.book(order["name"])
			billing.return_items(order["name"], self.picks(order["name"], Burger=1, Latte=1), "Cold")
			invoicing.book(order["name"])
			sold = self.invoice_of(bills[0])
			notes = frappe.get_all("Sales Invoice", {"return_against": sold, "docstatus": 1}, ["grand_total", "outstanding_amount"])
			self.assertEqual(len(notes), 4)
			self.assertEqual(sum(row.grand_total for row in notes), -sum(bill["total"] for bill in bills))
			self.assertFalse(any(row.outstanding_amount for row in notes))
			self.assertFalse(frappe.db.exists("Resto Bill", {"resto_order": order["name"], "invoice_status": ["!=", "Created"]}))

	def test_return_before_booking_and_on_open_orders(self):
		order = self.finished([{"item": "Cheese Burger", "qty": 2}])
		billing.return_items(order, self.picks(order, Burger=1), "Cold")
		invoicing.book(order)
		names = frappe.get_all("Sales Invoice", {"resto_order": order}, ["grand_total", "is_return"])
		self.assertEqual([(row.grand_total, row.is_return) for row in names], [(750, 0)])
		waiting = self.order([{"item": "Cheese Burger", "qty": 1}])
		bill = billing.open_checkout(waiting["name"])["bills"][0]
		self.pay(waiting["name"], bill["name"], ("Cash", 750))
		with self.assertRaises(frappe.ValidationError):
			billing.return_items(waiting["name"], self.picks(waiting["name"], Burger=1), "Cold")

	def test_return_in_the_next_shift(self):
		self.close_every_shift()
		frappe.db.sql("update `tabResto Shift` set entry_status = ''")
		frappe.db.sql("update `tabPOS Opening Entry` set status = 'Closed' where status = 'Open'")
		close = lambda name: shifts.close_shift(name, shifts.view(frappe.get_doc("Resto Shift", name))["expected"])  # noqa: E731
		first = self.open_shift()["name"]
		order = self.finished([{"item": "Iced Latte", "qty": 2}])
		invoicing.book(order)
		close(first)
		shift_entries.sync()
		with self.assertRaises(frappe.ValidationError):
			billing.return_items(order, self.picks(order, Latte=1), "Cold")
		second = self.open_shift()["name"]
		billing.return_items(order, self.picks(order, Latte=1), "Cold")
		invoicing.book(order)
		close(second)
		shift_entries.sync()
		closings = [frappe.db.get_value("Resto Shift", name, ["closing_entry", "entry_error"]) for name in (first, second)]
		self.assertEqual([error for _entry, error in closings], [None, None])
		self.assertEqual([frappe.db.get_value("POS Closing Entry", entry, "grand_total") for entry, _error in closings], [960, -480])

	def test_roles(self):
		order = self.order([{"item": "French Fries", "qty": 1}])
		self.as_user("captain")
		with self.assertRaises(frappe.PermissionError):
			orders.cancel_order(order["name"], reason="x")
		bill = billing.open_checkout(order["name"])["bills"][0]["name"]
		with self.assertRaises(frappe.PermissionError):
			self.pay(order["name"], bill, ("Cash", 320))
		self.close_every_shift()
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
		self.close_every_shift()
		self.as_user("supervisor")
		shift = shifts.open_shift(500)
		shifts.move_cash(shift["name"], "Out", 200, "Vegetables")
		expected = shifts.get_shifts()["open"]["expected"]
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

	def test_booking_shows_on_the_floor_and_in_the_book(self):
		start = add_to_date(now_datetime(), hours=5, as_datetime=True)
		details = {"customer_name": "Sara", "guests": 2, "table_no": self.table, "from_time": str(start), "minutes": 60}
		name = reservations.save(details)
		table = next(row for row in floor.get_floor()["tables"] if row.name == self.table)
		self.assertEqual((table.reservation.customer_name, table.reservation.guests), ("Sara", 2))
		self.assertFalse(table.reservation.holding)
		book = reservations.get_book(str(start.date()))
		self.assertIn(self.table, [row.name for row in book["tables"]])
		self.assertEqual([row.table_no for row in book["bookings"] if row.name == name], [self.table])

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

	def board(self, table):
		return {
			ticket.station: ticket
			for ticket in kitchen.get_board()["tickets"]
			if ticket.table_no == table and ticket.kot_type == "New"
		}

	def test_one_guest_moves_with_their_dishes(self):
		other = self.make_table()
		order = self.order(
			[
				{"item": "French Fries", "qty": 1, "seat": 1},
				{"item": "French Fries", "qty": 2, "seat": 3},
				{"item": "Garden Salad", "qty": 1, "seat": 2},
				{"item": "Iced Latte", "qty": 1, "seat": 3},
			],
			guests=3,
		)
		food = next(ticket["name"] for ticket in order["tickets"] if ticket["station"] == "Kitchen")
		bar = next(ticket["name"] for ticket in order["tickets"] if ticket["station"] == "Bar")
		kitchen.set_status(food, "Preparing")
		line = next(row for row in self.board(self.table)["Kitchen"]["items"] if row.qty == 2)
		kitchen.mark_line(food, line.name)
		started = frappe.db.get_value("Resto KOT", food, ["sent_at", "started_at"])

		picks = [{"row": row["name"], "qty": row["qty"]} for row in order["items"] if row["seat"] == 3]
		result = orders.move_guests(order["name"], guests=1, picks=picks, table=other)
		source, target = result["source"], result["target"]
		self.assertEqual((source["table_no"], source["guests"], len(source["items"])), (self.table, 2, 2))
		self.assertEqual((target["table_no"], target["guests"], target["status"]), (other, 1, "In Kitchen"))
		self.assertEqual({row["seat"] for row in target["items"]}, {1})

		# The food ticket is divided, the bar ticket goes along as it is.
		stayed, moved = self.board(self.table), self.board(other)
		self.assertEqual([(row.item_name, row.qty) for row in stayed["Kitchen"]["items"]], [("French Fries", 1), ("Garden Salad", 1)])
		self.assertEqual([(row.qty, row.seat, row.done) for row in moved["Kitchen"]["items"]], [(2, 1, 1)])
		self.assertEqual((moved["Kitchen"].status, moved["Kitchen"].moved_from), ("Preparing", self.table))
		self.assertEqual(frappe.db.get_value("Resto KOT", moved["Kitchen"].name, ["sent_at", "started_at"]), started)
		self.assertNotIn("Bar", stayed)
		self.assertEqual((moved["Bar"].name, moved["Bar"].status), (bar, "New"))

		# Each table is cooked and served by itself.
		kitchen.set_status(moved["Kitchen"].name, "Ready")
		status = lambda row: frappe.db.get_value("Resto Order", row["name"], "status")  # noqa: E731
		self.assertEqual(status(source), "In Kitchen")
		kitchen.set_status(food, "Ready")
		self.assertEqual(status(source), "Ready")

	def test_guest_joins_an_order_at_another_table(self):
		self.open_shift()
		other = self.make_table()
		order = self.order([{"item": "French Fries", "qty": 1, "seat": 1}, {"item": "Garden Salad", "qty": 1, "seat": 2}], guests=2)
		host = self.order([{"item": "French Fries", "qty": 1, "seat": 1}], table=other, guests=2)
		fries = order["items"][0]["name"]
		with self.assertRaises(frappe.ValidationError):
			orders.move_guests(order["name"], picks=[{"row": fries}], table=other)
		with self.assertRaises(frappe.ValidationError):
			orders.move_guests(order["name"], picks=[{"row": fries}], table=self.table, share=1)
		target = orders.move_guests(order["name"], picks=[{"row": fries}], target=host["name"])["target"]
		self.assertEqual((target["guests"], sorted(row["seat"] for row in target["items"])), (3, [1, 3]))

		# The last guest follows, so the old order closes and the table needs cleaning.
		target = orders.merge_orders(order["name"], host["name"])["target"]
		self.assertEqual((target["guests"], sorted(row["seat"] for row in target["items"])), (4, [1, 3, 4]))
		self.assertEqual(frappe.db.get_value("Resto Order", order["name"], "status"), "Cancelled")
		self.assertEqual(frappe.db.get_value("Resto Table", self.table, "needs_cleaning"), 1)

	def test_guest_moves_before_ordering_and_paid_dishes_stay(self):
		self.open_shift()
		other, third = self.make_table(), self.make_table()
		order = self.order([{"item": "French Fries", "qty": 1, "seat": 1}, {"item": "Garden Salad", "qty": 1, "seat": 2}], guests=3)
		result = orders.move_guests(order["name"], guests=1, table=other)
		self.assertEqual((result["source"]["guests"], result["target"]["items"]), (2, []))
		bill = billing.split(order["name"], "person")["bills"][0]
		self.pay(order["name"], bill["name"], ("Cash", bill["total"]))
		with self.assertRaisesRegex(frappe.ValidationError, "already paid"):
			orders.move_guests(order["name"], picks=[{"row": order["items"][0]["name"]}], table=third)
		result = orders.move_guests(order["name"], picks=[{"row": order["items"][1]["name"]}], table=third)
		self.assertEqual((result["source"]["guests"], result["target"]["table_no"]), (1, third))

	def test_kitchen_ticket_prints_new_dishes_first_then_copies(self):
		order = self.order([{"item": "French Fries", "qty": 1}])
		first = orders.print_tickets(order["name"])
		self.assertEqual([(row["items"][0]["item_name"], row["copy"]) for row in first], [("French Fries", 0)])
		orders.submit(order=order["name"], lines=[{"item": "Garden Salad", "qty": 1}], send=1)
		second = orders.print_tickets(order["name"])
		self.assertEqual([row["items"][0]["item_name"] for row in second], ["Garden Salad"])
		names = [row["name"] for row in first + second]
		self.assertEqual([row["copy"] for row in kitchen.print_tickets(names)], [1, 1])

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
		invoicing.book(order["name"])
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
		invoicing.book(order["name"])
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

	def test_notes_on_every_dish(self):
		meal = self.meal(drink="Iced Latte", qty=2, seat=1)
		for part, note in zip(meal["parts"], ("No  onion ", "", "Less ice"), strict=True):
			part["notes"] = note
		order = self.order([meal, {"item": "French Fries", "qty": 2, "notes": "Extra salt"}])
		line, fries = order["items"]
		self.assertEqual((line["notes"], fries["notes"]), (None, "Extra salt"))
		self.assertEqual([part["notes"] for part in line["parts"]], ["No onion", "", "Less ice"])
		on_tickets = lambda: {  # noqa: E731
			(row.item, row.combo, row.qty, row.notes)
			for row in frappe.get_all(
				"Resto KOT Item",
				{"parent": ["in", frappe.get_all("Resto KOT", {"table_no": self.table}, pluck="name")]},
				["item", "combo", "qty", "notes"],
			)
		}
		self.assertIn(("Iced Latte", "Cheese Burger Meal", 2, "Less ice"), on_tickets())

		# One of two portions moves to another party, then only that one gets a new note.
		target = orders.split_order(order["name"], [{"row": fries["name"], "qty": 1}])["target"]
		moved = orders.set_notes(target["name"], {target["items"][0]["name"]: "No salt"})
		self.assertEqual((moved["items"][0]["notes"], len(moved["tickets"])), ("No salt", 1))
		self.assertLessEqual(
			{("French Fries", None, 1, "No salt"), ("French Fries", None, 1, "Extra salt")}, on_tickets()
		)
		parts = [part["name"] for part in line["parts"]]
		orders.set_notes(order["name"], {parts[0]: "Well done", parts[1]: "Crispy"})
		self.assertIn(("Cheese Burger", "Cheese Burger Meal", 2, "Well done"), on_tickets())
		orders.cancel_items(target["name"], [{"row": target["items"][0]["name"], "qty": 1}], "Changed mind")

		# Too late once the kitchen has started, and a combo row itself takes no note.
		bar = next(ticket["name"] for ticket in order["tickets"] if ticket["station"] == "Bar")
		kitchen.set_status(bar, "Preparing")
		for row in (parts[2], line["name"], "unknown"):
			with self.assertRaises(frappe.ValidationError):
				orders.set_notes(order["name"], {row: "Hot"})

		# A note on the combo as a whole, as older devices send it, reaches every dish.
		held = self.order([self.meal(notes="Rush")], table=self.make_table(), send=0)
		self.assertEqual([part["notes"] for part in held["items"][0]["parts"]], ["Rush"] * 3)
		self.assertEqual(orders.set_notes(held["name"], {held["items"][0]["parts"][0]["name"]: ""})["tickets"], [])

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

	def test_guest_details_and_delivery(self):
		conf = frappe.get_single("Resto Settings")
		conf.require_guest_details = 1
		conf.save()
		self.as_user("cashier")
		burger = [{"item": "Cheese Burger", "qty": 1}, {"item": "French Fries", "qty": 1}]
		with self.assertRaises(frappe.ValidationError):
			orders.submit(details={"order_type": "Take Away"}, lines=burger)
		guest = {"customer_name": "Sana", "phone": "0300-5550101"}
		with self.assertRaises(frappe.ValidationError):
			orders.submit(details={"order_type": "Take Away", **guest, "delivery_mode": "Delivery"}, lines=burger)
		order = orders.submit(
			details={
				"order_type": "Take Away",
				**guest,
				"delivery_mode": "Delivery",
				"address": "12 Clifton",
				"delivery_charge": 150,
				"promised_at": "2026-12-22T19:30",
			},
			lines=burger,
		)
		self.assertEqual(order["totals"]["total"], 750 + 320 + 150)
		self.assertEqual(order["tickets"][0]["customer_name"], "Sana")
		self.assertEqual(order["tickets"][0]["promised_at"], "19:30")

		self.open_shift()
		rows = {row["item"]: row["name"] for row in order["items"]}
		groups = [{"label": "A", "lines": [{"row": rows["Cheese Burger"], "qty": 1}]}]
		bills = billing.split(order["name"], "items", groups)["bills"]
		self.assertEqual(round(sum(bill["delivery_charge"] for bill in bills), 2), 150)
		self.assertEqual(round(sum(bill["total"] for bill in bills), 2), 1220)
		for bill in bills:
			self.pay(order["name"], bill["name"], ("Card", bill["total"]))
		invoicing.book(order["name"])
		self.assertEqual(frappe.db.get_value("Sales Invoice", self.invoice_of(bills[0]), "grand_total"), 1220)
		found = orders.find_customers("0300-555")
		self.assertEqual((found[0].customer_name, found[0].visits), ("Sana", 1))
		self.assertIn("Cheese Burger", found[0].favourites)

	def test_group_at_two_tables(self):
		self.as_user("captain")
		second = self.make_table_as_admin()
		a = self.order([{"item": "Cheese Burger", "qty": 1}])
		b = self.order([{"item": "French Fries", "qty": 1}], table=second)

		floor.join_tables(self.table, [second])
		self.assertEqual(orders.get_order(b["name"])["table_no"], self.table)
		self.assertEqual(orders.get_order(b["name"])["party"], "B")
		ticket = frappe.db.get_value("Resto KOT", {"resto_order": b["name"]}, "table_no")
		self.assertEqual(ticket, self.table)
		floor.separate_tables(self.table)
		self.assertEqual(orders.get_order(b["name"])["table_no"], second)
		self.assertEqual(orders.get_order(b["name"])["party"], "A")

		result = floor.join_tables(self.table, [second], one_bill=1)
		self.assertEqual(result["order"], a["name"])
		merged = orders.get_order(a["name"])
		self.assertEqual((merged["totals"]["total"], merged["guests"]), (1070, 4))
		self.assertEqual(frappe.db.get_value("Resto Table", second, "joined_to"), self.table)

	def make_table_as_admin(self):
		user = frappe.session.user
		frappe.set_user("Administrator")
		name = self.make_table()
		frappe.set_user(user)
		return name

	def test_one_table_split_in_two(self):
		self.as_user("captain")
		floor.split_table(self.table, 2)
		right = self.order([{"item": "French Fries", "qty": 1}], party="B")
		left = self.order([{"item": "French Fries", "qty": 1}])
		self.assertEqual((left["party"], right["party"]), ("A", "B"))
		with self.assertRaises(frappe.ValidationError):
			self.order([{"item": "French Fries", "qty": 1}])
		with self.assertRaises(frappe.ValidationError):
			floor.split_table(self.table, 0)
		for order in (left, right):
			frappe.set_user("Administrator")
			orders.cancel_order(order["name"], "Test")
		self.assertEqual(frappe.db.get_value("Resto Table", self.table, "split_into"), 0)

	def test_kitchen_rejects_with_a_note(self):
		self.as_user("captain")
		before = stock.on_hand(["Beef Patty"])["Beef Patty"]
		order = self.order(
			[
				{"item": "Cheese Burger", "qty": 2, "seat": 1},
				{"item": "Cheese Burger", "qty": 1, "seat": 2},
				{"item": "French Fries", "qty": 1},
			]
		)
		with self.assertRaises(frappe.PermissionError):
			kitchen.reject(order["tickets"][0]["name"], "Meat not available")
		self.as_user("kitchen")
		ticket = frappe.get_doc("Resto KOT", order["tickets"][0]["name"])
		with self.assertRaises(frappe.ValidationError):
			kitchen.reject(ticket.name, " ")
		single = next(row for row in ticket.items if row.seat == 2)
		self.assertEqual(kitchen.reject(ticket.name, "Meat not available", [single.name])["status"], "New")
		self.as_user("captain")
		after = orders.get_order(order["name"])
		self.as_user("kitchen")
		self.assertEqual(after["totals"]["total"], 1500 + 320)
		self.assertEqual(after["alert"], "Kitchen rejected 1× Cheese Burger: Meat not available")
		gone = next(row for row in after["items"] if row["status"] == "Cancelled")
		self.assertEqual((gone["seat"], gone["reason"], gone["rejected"]), (2, "Meat not available", 1))
		self.assertEqual(stock.on_hand(["Beef Patty"])["Beef Patty"], before - 2)
		# The kitchen that rejects does not get a cancel ticket for it.
		self.assertFalse(frappe.db.exists("Resto KOT", {"resto_order": order["name"], "kot_type": "Cancel"}))

		self.assertEqual(kitchen.reject(ticket.name, "Closed", sold_out=1)["status"], "Rejected")
		self.assertEqual(frappe.db.get_value("Resto Menu Item", "French Fries", "available"), 0)
		self.as_user("captain")
		self.assertIsNone(orders.clear_alert(order["name"])["alert"])
		orders.cancel_order(order["name"])
		self.as_user("manager")
		lost = [row for row in run("cancelled", self.today())[1] if row.token == order["token"]]
		self.assertEqual({row.kind for row in lost}, {"Kitchen"})

	def test_stock_leaves_when_the_kitchen_accepts(self):
		conf = frappe.get_single("Resto Settings")
		conf.deduct_on = "Kitchen Accepts"
		conf.save()
		patties = lambda: self.on_hand("Beef Patty")[0]  # noqa: E731
		before, free = patties(), stock.free(["Beef Patty"])["Beef Patty"]
		order = self.order([{"item": "Cheese Burger", "qty": 2, "seat": 1}, {"item": "Cheese Burger", "qty": 1, "seat": 2}])
		ticket = order["tickets"][0]["name"]
		# Sent: nothing leaves stock, but the next order cannot count on these patties.
		self.assertEqual(patties(), before)
		self.assertEqual(stock.free(["Beef Patty"])["Beef Patty"], free - 3)
		self.as_user("kitchen")
		single = next(row.name for row in frappe.get_doc("Resto KOT", ticket).items if row.seat == 2)
		kitchen.reject(ticket, "Meat not available", [single])
		self.assertEqual(patties(), before)
		kitchen.set_status(ticket, "Preparing")
		self.assertEqual(patties(), before - 2)
		self.assertEqual(stock.free(["Beef Patty"])["Beef Patty"], free - 2)
		# Taking the accept back returns them. Ready and served do not count them twice.
		kitchen.set_status(ticket, "New")
		self.assertEqual(patties(), before)
		for status in ("Preparing", "Ready", "Preparing", "Ready"):
			kitchen.set_status(ticket, status)
		kitchen.serve_ticket(ticket)
		self.assertEqual(patties(), before - 2)

		# Rejected after accepting: back in stock. Cancelled by staff after accepting: already cooking, so used.
		for by_kitchen, used in ((True, 0), (False, 1)):
			start = patties()
			self.as_user("manager")
			other = orders.submit(details={"order_type": "Take Away"}, lines=[{"item": "Cheese Burger", "qty": 1}])
			kitchen.set_status(other["tickets"][0]["name"], "Preparing")
			self.assertEqual(patties(), start - 1)
			if by_kitchen:
				kitchen.reject(other["tickets"][0]["name"], "Burnt")
			else:
				orders.cancel_order(other["name"], reason="Guest left")
			self.assertEqual(patties(), start - used)

	def test_reject_note_and_served_list(self):
		order = self.order([{"item": "Cheese Burger", "qty": 1}, {"item": "French Fries", "qty": 1}])
		ticket = order["tickets"][0]["name"]
		self.as_user("kitchen")
		burger = next(row.name for row in frappe.get_doc("Resto KOT", ticket).items if row.item == "Cheese Burger")
		kitchen.reject(ticket, "Meat not available", [burger])
		for role in ("captain", "cashier", "supervisor", "manager"):
			self.as_user(role)
			told = [row.alert for row in boot.pulse()["rejected"] if row.order == order["name"]]
			self.assertEqual(told, ["Kitchen rejected 1× Cheese Burger: Meat not available"])
			row = next(row for row in orders.list_rejected()["rejected"] if row.order == order["name"])
			self.assertEqual((row.dishes, row.reason, row.rejected_by), ("1× Cheese Burger", "Meat not available", "Demo Kitchen"))
			self.assertIsNotNone(row.rejected_at)
		self.as_user("kitchen")
		self.assertEqual(boot.pulse()["rejected"], [])
		listed = lambda: [row for row in kitchen.get_served()["orders"] if row["order"] == order["name"]]  # noqa: E731
		self.assertEqual(listed(), [])
		kitchen.set_status(ticket, "Ready")
		kitchen.serve_ticket(ticket)
		self.assertEqual([[dish["item_name"] for dish in part["items"]] for part in listed()[0]["parts"]], [["French Fries"]])

	def test_kitchen_rejects_a_paid_dish(self):
		self.as_user("supervisor")
		self.open_shift()
		order = orders.submit(
			details={"order_type": "Take Away"},
			lines=[{"item": "Cheese Burger", "qty": 1}, {"item": "French Fries", "qty": 1}],
		)
		bill = billing.open_checkout(order["name"])["bills"][0]
		self.pay(order["name"], bill["name"], ("Cash", 1070))
		self.as_user("kitchen")
		ticket = frappe.get_doc("Resto KOT", order["tickets"][0]["name"])
		burger = next(row.name for row in ticket.items if row.item == "Cheese Burger")
		kitchen.reject(ticket.name, "No buns", [burger])
		self.as_user("supervisor")
		self.assertIn("refund", orders.get_order(order["name"])["alert"])
		billing.refund(bill["name"], "Kitchen rejected")
		again = billing.open_checkout(order["name"])["bills"]
		self.assertEqual([row["total"] for row in again if row["status"] == "Unpaid"], [320])

	def test_combo_part_rejected_takes_the_combo(self):
		self.as_user("captain")
		order = self.order([self.meal()])
		self.as_user("kitchen")
		bar = next(row["name"] for row in order["tickets"] if row["station"] == "Bar")
		kitchen.reject(bar, "No lemons")
		self.as_user("captain")
		self.assertEqual(orders.get_order(order["name"])["totals"]["total"], 0)
		others = frappe.get_all("Resto KOT", {"resto_order": order["name"], "kot_type": "Cancel"}, pluck="station")
		self.assertEqual(others, ["Kitchen"])

	def test_work_done_offline(self):
		self.as_user("cashier")
		self.open_shift()
		details = {"order_type": "Dine In", "table_no": self.table, "guests": 2, "client_id": "dev-order-1"}
		first = [{"item": "Cheese Burger", "qty": 1, "client_id": "dev-line-1"}]
		more = [{"item": "Cappuccino", "qty": 1, "client_id": "dev-line-2"}]
		frappe.db.set_value("Resto Table", self.table, "needs_cleaning", 1)
		frappe.db.set_value("Resto Menu Item", "Cappuccino", "available", 0)
		for _try in range(2):
			order = offline.submit(details=details, lines=first, age=600, ref="A7-1")
			offline.submit(client_id="dev-order-1", lines=more, age=500, ref="A7-1")
			payments = [{"mode": "Cash", "amount": 1500, "client_id": "dev-pay-1"}]
			offline.pay(payments, client_id="dev-order-1", age=60)
			result = offline.finish(client_id="dev-order-1")
		self.assertEqual((result["name"], result["status"], len(result["items"])), (order["name"], "Completed", 2))
		self.assertEqual(result["offline_ref"], "A7-1")
		self.assertEqual(frappe.db.count("Resto Bill", {"resto_order": order["name"]}), 1)
		waited = now_datetime() - frappe.db.get_value("Resto Order", order["name"], "opened_at")
		self.assertAlmostEqual(waited.total_seconds(), 600, delta=60)
		with self.assertRaises(frappe.ValidationError):
			offline.submit(client_id="dev-order-1", lines=[{"item": "Cappuccino", "qty": 1, "client_id": "late"}])
		with self.assertRaises(frappe.ValidationError):
			offline.pay([{"mode": "Cash", "amount": 5, "client_id": "twice"}], client_id="dev-order-1")
		with self.assertRaises(frappe.ValidationError):
			offline.pay(payments, client_id="unknown")

	def test_manager_changes_permissions_and_staff(self):
		self.as_user("captain")
		self.assertFalse(can("take_payment"))
		with self.assertRaises(frappe.PermissionError):
			staff.set_permission("take_payment", "Resto Captain", 1)
		self.as_user("manager")
		staff.set_permission("take_payment", "Resto Captain", 1)
		self.assertTrue(can("take_payment", USERS["captain"]))
		with self.assertRaises(frappe.ValidationError):
			staff.set_permission("edit_settings", "Resto Manager", 0)
		with self.assertRaises(frappe.ValidationError):
			staff.set_roles(USERS["captain"], ["System Manager"])
		with self.assertRaises(frappe.PermissionError):
			staff.set_roles("Administrator", ["Resto Captain"])
		staff.reset_permissions()
		self.assertFalse(can("take_payment", USERS["captain"]))
		name = staff.add_staff("New Waiter", "new.waiter@resto.example", "Resto#Demo2026", ["Resto Captain"])
		self.assertTrue(can("take_order", name))
		self.assertFalse(can("view_reports", name))
		staff.set_roles(name, [])
		self.assertFalse(can("take_order", name))

	def test_history_and_captain_change(self):
		self.as_user("captain")
		order = self.order([{"item": "French Fries", "qty": 1}], customer_name="History Guest")
		result = orders.set_captain(order["name"], USERS["manager"])
		self.assertEqual(result["captain"], "Demo Manager")
		with self.assertRaises(frappe.ValidationError):
			orders.set_captain(order["name"], USERS["kitchen"])
		orders.cancel_order(self.order([], table=self.make_table_as_admin(), send=0)["name"])
		frappe.db.set_value("Resto Order", order["name"], {"status": "Completed", "opened_at": "2026-11-05 13:00:00"})
		days = {"state": "closed", "from_date": "2026-11-05", "to_date": "2026-11-05"}
		self.assertNotIn(order["name"], [row.name for row in orders.list_orders(**days)["orders"]])
		self.as_user("cashier")
		found = orders.list_orders(**days)
		self.assertIn(order["name"], [row.name for row in found["orders"]])
		self.assertGreaterEqual(found["summary"].orders, 1)

	def make_item(self, price=None, **values):
		name = f"Item {frappe.generate_hash(length=8)}"
		values = {"item_group": "Drinks", "stock_uom": "Nos", "is_stock_item": 0, "is_sales_item": 1, **values}
		frappe.get_doc({"doctype": "Item", "item_code": name, "item_name": f"{name} on the menu", **values}).insert()
		if price:
			frappe.get_doc(
				{"doctype": "Item Price", "item_code": name, "price_list": menu.price_list(), "price_list_rate": price}
			).insert()
		return name

	def on_screen(self, item):
		return next((row for row in boot.get_menu()["dishes"] if row["item"] == item and not row.hidden), None)

	def test_erpnext_items_are_the_menu(self):
		before = boot.get_menu()["unpriced"]
		juice, flour = self.make_item(price=300), self.make_item()
		off = self.make_item(price=300, is_sales_item=0)
		dish = self.on_screen(juice)
		self.assertEqual((dish.name, dish.price, dish.group), (f"{juice} on the menu", 300, "Drinks"))
		self.assertIsNone(self.on_screen(flour))
		self.assertIsNone(self.on_screen(off))
		self.assertEqual(boot.get_menu()["unpriced"], before + 1)
		for item in (flour, off):
			with self.assertRaises(frappe.ValidationError):
				self.order([{"item": item, "qty": 1}])

		order = self.order([{"item": juice, "qty": 2}])
		self.assertEqual(order["totals"]["total"], 600)
		self.as_user("cashier")
		self.open_shift()
		bill = billing.open_checkout(order["name"])["bills"][0]
		self.pay(order["name"], bill["name"], ("Cash", 600))
		invoicing.book(order["name"])
		frappe.set_user("Administrator")
		invoice = frappe.get_doc("Sales Invoice", frappe.db.get_value("Resto Bill", bill["name"], "invoice"))
		self.assertEqual((invoice.items[0].item_code, invoice.grand_total), (juice, 600))

		# Sold out needs no menu entry first, and an item taken out of use leaves the menu.
		self.as_user("manager")
		boot.set_available(juice, 0)
		self.assertEqual(self.on_screen(juice).available, 0)
		with self.assertRaises(frappe.ValidationError):
			self.order([{"item": juice, "qty": 1}], table=self.make_table_as_admin())
		boot.set_available(juice, 1)
		frappe.set_user("Administrator")
		frappe.db.set_value("Item", juice, "disabled", 1)
		self.assertIsNone(self.on_screen(juice))
		with self.assertRaises(frappe.ValidationError):
			self.order([{"item": juice, "qty": 1}], table=self.make_table())

	def test_station_follows_the_item_group(self):
		hot = frappe.get_doc(
			{"doctype": "Item Group", "item_group_name": frappe.generate_hash(length=8), "parent_item_group": "Restaurant Dishes"}
		).insert()
		conf = frappe.get_single("Resto Settings")
		conf.default_station = "Kitchen"
		conf.save()
		item = self.make_item(price=100, item_group=hot.name)
		self.assertEqual(self.on_screen(item).station, "Kitchen")
		bar = frappe.get_doc("Resto Kitchen Station", "Bar")
		bar.append("item_groups", {"item_group": "Restaurant Dishes"})
		bar.save()
		self.assertEqual(self.on_screen(item).station, "Bar")
		# A dish with its own station keeps it, and the nearest group wins.
		self.assertEqual(self.on_screen("Cheese Burger").station, "Kitchen")
		kitchen_station = frappe.get_doc("Resto Kitchen Station", "Kitchen")
		kitchen_station.append("item_groups", {"item_group": hot.name})
		kitchen_station.save()
		order = self.order([{"item": item, "qty": 1}])
		self.assertEqual([ticket["station"] for ticket in order["tickets"]], ["Kitchen"])
		frappe.db.set_value("Item", item, "disabled", 1)
		for station in (bar, kitchen_station):
			station.item_groups = []
			station.save()

	def test_stock_item_sold_as_it_is(self):
		can = self.make_item(price=120, is_stock_item=1)
		stock.make_entry("Material Receipt", stock.warehouse(), {can: (10, 50)})
		self.assertEqual(self.on_screen(can).portions, 10)
		self.order([{"item": can, "qty": 3}])
		self.assertEqual(stock.on_hand([can])[can], 7)
		self.assertIn(can, [row["item"] for row in stock_api.get_stock()["items"]])

	def test_combo_from_plain_items(self):
		side, deal = self.make_item(), self.make_item(price=900)
		frappe.get_doc(
			{
				"doctype": "Resto Menu Item",
				"item": deal,
				"is_combo": 1,
				"combo_items": [{"slot": "Main", "dish": "Cheese Burger"}, {"slot": "Side", "dish": side}],
			}
		).insert()
		self.assertIsNone(self.on_screen(side))
		order = self.order([{"item": deal, "qty": 1}])
		self.assertEqual(order["totals"]["total"], 900)
		with self.assertRaises(frappe.ValidationError):
			self.order([{"item": side, "qty": 1}, {"item": deal, "qty": 1}], table=self.make_table())

	def test_lists_show_what_guests_pay(self):
		self.as_user("cashier")
		self.open_shift()
		order = orders.submit(
			details={
				"order_type": "Take Away",
				"customer_name": "Lists Guest",
				"phone": "0300-7770001",
				"delivery_mode": "Delivery",
				"address": "House 1",
				"delivery_charge": 150,
				"client_id": frappe.generate_hash(length=12),
			},
			lines=[{"item": "French Fries", "qty": 1, "client_id": frappe.generate_hash(length=12)}],
		)
		billing.set_discount(order["name"], kind="Amount", value=20, reason="Late")

		def listed(state):
			return next(r for r in orders.list_orders(state=state)["orders"] if r.name == order["name"])

		self.assertEqual(listed("open").total, 450)
		bill = billing.open_checkout(order["name"])["bills"][0]
		self.assertEqual(bill["total"], 450)
		self.pay(order["name"], bill["name"], ("Cash", 450))
		frappe.db.set_value("Resto Order", order["name"], "status", "Completed")
		self.assertEqual(listed("closed").total, 450)

		seated = self.order([{"item": "French Fries", "qty": 1}])
		billing.set_discount(seated["name"], kind="Amount", value=20, reason="Late")
		table = next(row for row in floor.get_floor()["tables"] if row.name == self.table)
		self.assertEqual(table.orders[0].total, billing.open_checkout(seated["name"])["bills"][0]["total"])

	def test_business_day_runs_past_midnight(self):
		conf = frappe.get_single("Resto Settings")
		conf.day_ends_at = 4
		conf.save()
		self.assertEqual(business_date(frappe.utils.get_datetime("2026-12-23 02:10:00")), "2026-12-22")
		self.assertEqual(business_date(frappe.utils.get_datetime("2026-12-23 04:10:00")), "2026-12-23")

	def test_shift_shows_in_erpnext(self):
		self.close_every_shift()
		frappe.db.sql("update `tabResto Shift` set entry_status = ''")
		# Anything another test left in ERPNext is not part of this one.
		frappe.db.sql("update `tabPOS Opening Entry` set status = 'Closed' where status = 'Open'")
		self.as_user("supervisor")
		shift = shifts.open_shift(500)["name"]
		shift_entries.sync()
		entry = frappe.get_doc("POS Opening Entry", frappe.db.get_value("Resto Shift", shift, "opening_entry"))
		self.assertEqual((entry.status, entry.user, entry.owner), ("Open", USERS["supervisor"], USERS["supervisor"]))
		self.assertEqual(sum(row.opening_amount for row in entry.balance_details), 500)

		order = self.order([{"item": "French Fries", "qty": 2}])
		bill = billing.open_checkout(order["name"])["bills"][0]["name"]
		self.pay(order["name"], bill, ("Card", 340), ("Cash", 300))
		expected = shifts.get_shifts()["open"]["expected"]
		self.assertEqual((expected["Cash"], expected["Card"]), (800, 340))
		self.as_user("cashier")
		with self.assertRaises(frappe.PermissionError):
			shifts.close_shift(shift, expected)
		self.as_user("manager")
		shifts.close_shift(shift, {**expected, "Cash": 790})
		closing = lambda: frappe.db.get_value("Resto Shift", shift, "closing_entry")  # noqa: E731
		# It waits for the Sales Invoice, and the next shift waits for it.
		following = shifts.open_shift(100)["name"]
		shift_entries.sync()
		self.assertIsNone(closing())
		self.assertIn("1 paid orders", frappe.db.get_value("Resto Shift", shift, "entry_error"))
		self.assertIsNone(frappe.db.get_value("Resto Shift", following, "opening_entry"))
		invoicing.book(order["name"])
		count = frappe.db.count("Sales Invoice")
		shift_entries.sync()
		done = frappe.get_doc("POS Closing Entry", closing())
		invoice = frappe.db.get_value("Resto Bill", bill, "invoice")
		self.assertEqual((done.docstatus, done.status, done.owner), (1, "Submitted", USERS["manager"]))
		self.assertEqual([row.sales_invoice for row in done.sales_invoices], [invoice])
		self.assertEqual(done.grand_total, 640)
		rows = {row.mode_of_payment: row for row in done.payment_reconciliation}
		self.assertEqual((rows["Cash"].opening_amount, rows["Cash"].expected_amount, rows["Cash"].closing_amount, rows["Cash"].difference), (500, 800, 790, -10))
		self.assertEqual(frappe.db.count("Sales Invoice"), count)  # nothing is invoiced twice
		self.assertEqual(frappe.db.get_value("POS Opening Entry", entry.name, "status"), "Closed")
		self.assertTrue(frappe.db.get_value("Resto Shift", following, "opening_entry"))

		# Money given back in the next shift belongs to the closing of that one.
		billing.refund(bill, "Cold")
		invoicing.book(order["name"])
		shifts.close_shift(following, shifts.get_shifts()["open"]["expected"])
		shift_entries.sync()
		self.assertIsNone(frappe.db.get_value("Resto Shift", following, "entry_error"))
		later = frappe.get_doc("POS Closing Entry", frappe.db.get_value("Resto Shift", following, "closing_entry"))
		self.assertEqual([row.sales_invoice for row in later.sales_invoices], [frappe.db.get_value("Resto Bill", bill, "credit_note")])
		self.assertEqual(later.grand_total, -640)

	def test_shift_report(self):
		self.as_user("manager")
		shift = self.open_shift()
		before = shifts.report(shift["name"])
		order = self.order([{"item": "French Fries", "qty": 1}])
		bill = billing.open_checkout(order["name"])["bills"][0]
		self.pay(order["name"], bill["name"], ("Card", 200), ("Cash", 120))
		after = shifts.report(shift["name"])
		self.assertEqual((after["taken"] - before["taken"], len(after["bills"]) - len(before["bills"])), (320, 1))
		self.as_user("captain")
		with self.assertRaises(frappe.PermissionError):
			shifts.report(shift["name"])

	def test_desk_page(self):
		page = frappe.get_doc("Workspace", "Resto POS")
		reports = {row.link_to for row in page.links if row.link_type == "Report"}
		self.assertEqual(len(reports), len(REPORTS))
		self.assertEqual(frappe.db.count("Report", {"name": ["in", list(reports)], "module": "Resto POS"}), len(REPORTS))
		self.assertEqual({row.role for row in page.roles}, {"System Manager", "Resto Manager", "Resto Cash Supervisor"})

	def test_reports_run(self):
		today = str(now_datetime().date())
		for name in REPORTS:
			columns, rows = run(name, {"from_date": today, "to_date": today})
			self.assertTrue(columns)
			self.assertIsInstance(rows, (list, tuple))

	def profile(self, **values):
		"""Change the POS Profile for one test. Tests are rolled back at the end of the class."""
		pos = frappe.get_doc("POS Profile", settings().pos_profile)
		before = {field: [row.as_dict() for row in pos.get(field)] if isinstance(value, list) else pos.get(field) for field, value in values.items()}

		def put(changes):
			frappe.set_user("Administrator")
			document = frappe.get_doc("POS Profile", pos.name)
			for field, value in changes.items():
				document.set(field, value)
			document.save()

		put(values)
		self.addCleanup(put, before)

	def test_tabs_follow_item_groups(self):
		menu = boot.get_menu()
		self.assertEqual([tab["name"] for tab in menu["tabs"]][:3], ["Combos", "Burgers", "Pizza"])
		self.assertTrue(all(tab["color"] for tab in menu["tabs"]))

		# A group listed on the profile brings the groups below it. The list sets the order.
		self.profile(item_groups=[{"item_group": "Drinks"}, {"item_group": "Combos"}])
		menu = boot.get_menu()
		self.assertEqual([tab["name"] for tab in menu["tabs"]], ["Drinks", "Combos"])
		self.assertTrue(next(dish for dish in menu["dishes"] if dish.name == "French Fries").hidden)
		self.as_user("captain")
		with self.assertRaisesRegex(frappe.ValidationError, "does not sell"):
			self.order([{"item": "French Fries", "qty": 1}])
		# Its parts may come from groups that are not sold on their own.
		self.assertTrue(self.order([self.meal()])["items"])

		self.profile(item_groups=[{"item_group": "Restaurant Dishes"}])
		self.assertEqual(len(boot.get_menu()["tabs"]), 7)

	def test_prices_come_from_the_price_list(self):
		price_list = frappe.db.get_value("POS Profile", settings().pos_profile, "selling_price_list")

		def price():
			return next(dish for dish in boot.get_menu()["dishes"] if dish.name == "French Fries")["price"]

		def restore():
			frappe.db.delete("Item Price", {"item_code": "French Fries"})
			frappe.db.set_value("Resto Menu Item", "French Fries", "price", 320)

		self.addCleanup(restore)
		frappe.db.set_value("Resto Menu Item", "French Fries", "price", 111)
		frappe.db.delete("Item Price", {"item_code": "French Fries"})
		self.assertEqual(price(), 111)

		# A restaurant invoice must not teach ERPNext a price.
		sold = self.order([{"item": "French Fries", "qty": 1}])
		self.as_user("cashier")
		self.open_shift()
		bill = billing.open_checkout(sold["name"])["bills"][0]
		self.pay(sold["name"], bill["name"], ("Cash", bill["total"]))
		frappe.set_user("Administrator")
		invoicing.book(sold["name"])
		self.assertTrue(frappe.db.get_value("Resto Bill", bill["name"], "invoice"))
		self.assertEqual(price(), 111)

		def add(rate, **values):
			frappe.get_doc({"doctype": "Item Price", "item_code": "French Fries", "price_list": price_list, "price_list_rate": rate, **values}).insert()

		add(320, valid_from="2020-01-01")
		self.assertEqual(price(), 320)
		add(300, valid_from=add_to_date(now_datetime(), days=-1).date())
		add(500, valid_from=add_to_date(now_datetime(), days=5).date())
		self.assertEqual(price(), 300)
		order = self.order([{"item": "French Fries", "qty": 2}], table=self.make_table())
		self.assertEqual(order["totals"]["total"], 600)

	def test_profile_lists_who_may_use_the_pos(self):
		self.assertTrue(can("take_order", USERS["captain"]))
		self.profile(applicable_for_users=[{"user": USERS["manager"], "default": 1}])
		self.assertFalse(can("take_order", USERS["captain"]))
		self.assertTrue(can("take_order", "Administrator"))
		self.as_user("captain")
		with self.assertRaisesRegex(frappe.PermissionError, "not listed"):
			boot.get_menu()

		self.as_user("manager")
		self.assertTrue(next(row for row in staff.get_staff() if row.name == USERS["captain"]).left_out)
		staff.set_roles(USERS["captain"], ["Resto Captain"])
		self.assertTrue(can("take_order", USERS["captain"]))
		added = staff.add_staff("New Person", f"{frappe.generate_hash(length=8)}@resto.example", "Resto#Demo2026", ["Resto Cashier"])
		self.assertTrue(can("take_payment", added))
		self.assertEqual(frappe.session.user, USERS["manager"])

	def test_profile_switches_discount_and_rounding(self):
		frappe.db.set_single_value("Resto Settings", "round_total_to", 50)
		frappe.clear_document_cache("Resto Settings", "Resto Settings")
		order = self.order([{"item": "French Fries", "qty": 1}])
		self.assertEqual(order["totals"]["total"] % 50, 0)
		self.profile(allow_discount_change=0, disable_rounded_total=1)
		self.assertEqual(orders.get_order(order["name"])["totals"]["rounding"], 0)
		self.as_user("supervisor")
		self.assertFalse(can("discount"))
		with self.assertRaisesRegex(frappe.PermissionError, "switched off"):
			billing.set_discount(order["name"], "Percent", 5, "Guest waited")

	def test_manager_switches_discounts_on(self):
		pos = frappe.get_doc("POS Profile", settings().pos_profile)
		pos.allow_discount_change = 0
		pos.save()
		self.as_user("captain")
		self.assertFalse(boot.boot_data()["discounts_off"])
		self.as_user("cashier")
		self.assertTrue(boot.boot_data()["discounts_off"])
		with self.assertRaises(frappe.PermissionError):
			billing.switch_on_discounts()
		self.as_user("manager")
		self.assertIn("discount", billing.switch_on_discounts())
		self.as_user("cashier")
		self.assertTrue(can("discount"))
		self.assertFalse(boot.boot_data()["discounts_off"])

	def test_kitchen_shows_work_before_finished_food(self):
		"""Old finished tickets must not push new ones off a full board."""
		first = self.order([{"item": "French Fries", "qty": 1}])
		self.cook(first["name"])
		second = self.order([{"item": "French Fries", "qty": 1}], table=self.make_table())
		board = [ticket.order for ticket in kitchen.get_board()["tickets"]]
		self.assertLess(board.index(second["name"]), board.index(first["name"]))

	def close_every_shift(self):
		frappe.db.set_value("Resto Shift", {"status": "Open"}, "status", "Closed")

	def test_shift_comes_first(self):
		self.close_every_shift()
		order = [{"item": "French Fries", "qty": 1}]
		for role in ("captain", "cashier"):
			self.as_user(role)
			self.assertFalse(boot.boot_data()["shift_open"])
			with self.assertRaisesRegex(frappe.ValidationError, "shift is not open"):
				self.order(order)
			with self.assertRaises(frappe.PermissionError):
				shifts.open_shift(100)
			self.assertIn("Demo Manager", shifts.who_opens())
			self.assertNotIn("Demo Cashier", shifts.who_opens())
		self.as_user("supervisor")
		shift = shifts.open_shift(100)
		with self.assertRaisesRegex(frappe.ValidationError, "already open"):
			shifts.open_shift(100)
		# Everyone sells in that shift.
		self.as_user("captain")
		self.assertTrue(boot.pulse()["shift"])
		sold = self.order(order)
		self.as_user("cashier")
		bill = billing.split(sold["name"], "single")["bills"][0]
		self.pay(sold["name"], bill["name"], ("Cash", bill["total"]))
		self.as_user("manager")
		self.assertEqual([(row.name, row.amount) for row in shifts.report(shift["name"])["people"]], [("Demo Cashier", bill["total"])])
		shifts.close_shift(shift["name"], shifts.get_shifts()["open"]["expected"])
		with self.assertRaises(frappe.ValidationError):
			self.order(order, table=self.make_table())

	def test_slow_dish_has_its_own_ticket(self):
		boot.set_cook_time("Chicken Biryani", 120)
		boot.set_cook_time("Garden Salad", 15)
		order = self.order([{"item": item, "qty": 1} for item in ("French Fries", "Chicken Biryani", "Garden Salad")])
		tickets = {ticket["cook_time"]: ticket for ticket in order["tickets"]}
		self.assertEqual(set(tickets), {15 * 60, 7200})
		self.assertEqual([row["item_name"] for row in tickets[7200]["items"]], ["Chicken Biryani"])
		for ticket in tickets.values():
			kitchen.set_status(ticket["name"], "Preparing")
		# After half an hour the quick dishes are late and the biryani is not.
		frappe.db.set_value("Resto KOT", {"resto_order": order["name"]}, "started_at", add_to_date(now_datetime(), minutes=-30))
		board = {row.name: row for row in kitchen.get_board()["tickets"]}
		quick, slow = board[tickets[900]["name"]], board[tickets[7200]["name"]]
		self.assertGreater(quick.age, quick.late)
		self.assertLess(slow.age, slow.warn)
		self.assertEqual((slow.warn, slow.late), (7200, 9000))
		self.assertTrue(slow.due)
		kitchen.set_status(quick.name, "Ready")
		self.assertEqual(frappe.db.get_value("Resto KOT", slow.name, "status"), "Preparing")
		seated = next(row for row in floor.get_floor()["tables"] if row.name == self.table).orders[0]
		self.assertEqual(seated.cooking["late"], 9000)
		run("kitchen_speed", self.today())
		boot.set_cook_time("Chicken Biryani", 0)
		self.assertEqual(menu.cook_times(["Chicken Biryani"]), {})

	def test_pin(self):
		captain = USERS["captain"]
		for code in ("12", "12345", "abcd", "1111", "1234"):
			with self.assertRaises(frappe.ValidationError):
				pin.set_pin(captain, code)
		with self.assertRaises(frappe.ValidationError):
			pin.set_pin("Administrator", "4826")
		pin.set_pin(captain, "4826")
		self.assertIn(captain, [row.name for row in pin.people()])
		self.assertTrue(pin.try_pin(captain, "4826")["ok"])
		for _try in range(5):
			self.assertFalse(pin.try_pin(captain, "0000")["ok"])
		# Locked, also for the right PIN.
		self.assertIn("minutes", pin.try_pin(captain, "4826")["message"])
		frappe.db.set_value("Resto Staff PIN", captain, {"failed": 14, "locked_until": None})
		pin.try_pin(captain, "0000")
		frappe.db.set_value("Resto Staff PIN", captain, "locked_until", None)
		self.assertIn("manager", pin.try_pin(captain, "4826")["message"])
		pin.set_pin(captain, "7391")
		self.assertTrue(pin.try_pin(captain, "7391")["ok"])
		self.assertFalse(pin.try_pin(USERS["cashier"], "7391")["ok"])
		with self.assertRaises(frappe.PermissionError):
			pin_api.sign_in(captain, "7391")  # not from a device that was set up
		pin.remove_pin(captain)
		self.assertNotIn(captain, [row.name for row in pin.people()])
