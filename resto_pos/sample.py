"""Sample data for trying the POS: loaded with one button and taken out with another.

It never loads by itself. Sample bills make no Sales Invoice, and the dishes have no recipe, so
neither accounts nor stock change. Every record is noted in Resto Sample Record.
"""

import random
from contextlib import contextmanager
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, flt, now_datetime

from resto_pos import billing, menu_file, orders, shifts
from resto_pos.api.orders import place, seat_reservation
from resto_pos.sample_data import (
	ADDONS,
	BOOKINGS_TODAY,
	BOOKINGS_TOMORROW,
	COMBOS,
	DISHES,
	GUESTS,
	STAFF,
	TABLES,
	TASTES,
	menu_rows,
)
from resto_pos.utils import commit, profile, quiet, settings

RECORD = "Resto Sample Record"
PREFIX = "SAMPLE-"
DAYS = 14
# Everywhere else a dinner costs about a hundredth of its price in rupees.
RUPEES = ("PKR", "INR", "LKR", "NPR", "BDT", "JPY")
SCREENS = ("menu", "floor", "order", "kitchen", "payment", "shift")


def loaded():
	return bool(frappe.db.count(RECORD))


def check_empty():
	if not settings().pos_profile:
		frappe.throw(_("Choose a POS Profile in Resto Settings first."))
	if loaded():
		frappe.throw(_("The sample data is already loaded. Remove it first."))
	if not frappe.db.count("Resto Kitchen Station"):
		frappe.throw(_("Add a Resto Kitchen Station first."))


def remember(doctype, name):
	frappe.get_doc({"doctype": RECORD, "document_type": doctype, "document_name": name}).insert(ignore_permissions=True)


def recorded(doctype):
	return frappe.get_all(RECORD, {"document_type": doctype}, pluck="document_name", order_by="creation asc", limit=0)


@contextmanager
def as_someone(user):
	before = frappe.session.user
	frappe.set_user(user)
	try:
		yield
	finally:
		frappe.set_user(before)


# Loading


def load(step=lambda done, total: None):
	check_empty()
	frappe.flags.resto_sample = True
	try:
		with quiet(*SCREENS):
			return Loader(step).run()
	finally:
		frappe.flags.resto_sample = False


class Loader:
	def __init__(self, step):
		self.step = step
		self.random = random.Random(2026)
		self.now = now_datetime().replace(second=0, microsecond=0)
		self.tables = {}
		self.addon_groups = {}
		self.staff = {}

	def run(self):
		total = DAYS + 5
		self.step(1, total)
		remember("Resto Settings", "Resto Settings")
		self.make_menu()
		self.step(3, total)
		self.make_tables()
		self.make_staff()
		commit()
		for place_, days_ago in enumerate(range(DAYS, -1, -1)):
			self.trade(days_ago)
			self.step(4 + place_, total)
		self.make_open_orders()
		self.make_bookings()
		commit()
		return {"notes": []}

	def add(self, doctype, **values):
		doc = frappe.get_doc({"doctype": doctype, **values}).insert(ignore_permissions=True)
		remember(doctype, doc.name)
		return doc

	def make_menu(self):
		currency = frappe.get_cached_value("Company", profile().company, "default_currency")
		found = {}
		rows = menu_rows(1 if currency in RUPEES else 0.01, code_of)
		# Real groups and Items with the same name are never touched.
		self.addon_groups = {name: free_name("Resto Add-on Group", name) for name in ADDONS}
		combos = {
			name: f"{name} (sample)"
			if frappe.db.exists("Item", {"item_name": name, "name": ["not in", codes()]})
			else name
			for name in COMBOS
		}
		for row in rows["Menu"]:
			if row["addons"]:
				row["addons"] = ", ".join(self.addon_groups[name] for name in row["addons"].split(", "))
		for row in rows["Add-ons"]:
			row["group"] = self.addon_groups[row["group"]]
		for row in rows["Combos"]:
			row["combo"] = combos[row["combo"]]
		for sheet, lines in rows.items():
			found[sheet] = [{**line, "row": number} for number, line in enumerate(lines, start=2)]
		checked = menu_file.check(found)
		if checked["problems"]:
			frappe.throw(" ".join(row["text"] for row in checked["problems"][:3]))
		self.combo_codes = {name: code_of(name) for name in COMBOS}
		for entry in checked["plan"]["combos"]:
			entry["code"] = code_of(next(name for name, shown in combos.items() if shown == entry["name"]))
			if frappe.db.exists("Item", entry["code"]):
				# Left over from an earlier round, because a real invoice uses it.
				entry["item"] = entry["code"]
				entry["change"]["disabled"] = 0
		result = menu_file.apply(checked["plan"])
		for doctype, name in result["created"]:
			if doctype not in ("Item", "Item Price", "Resto Menu Item"):
				remember(doctype, name)
		self.sell_groups()
		commit()
		if result["failed"]:
			frappe.throw(result["failed"][0]["text"])

	def sell_groups(self):
		"""A POS Profile that lists its Item Groups has to list the sample ones too."""
		pos = profile()
		if not pos.item_groups:
			return
		from resto_pos.menu import item_groups

		used = set(frappe.get_all("Item", {"name": ["in", codes()]}, pluck="item_group"))
		for group in sorted(used - set(item_groups())):
			row = frappe.get_doc(
				{
					"doctype": "POS Item Group",
					"parent": pos.name,
					"parenttype": "POS Profile",
					"parentfield": "item_groups",
					"item_group": group,
					"idx": 100,
				}
			)
			row.db_insert()
			remember("POS Item Group", row.name)
		frappe.clear_document_cache("POS Profile", pos.name)

	def make_tables(self):
		floors = {}
		for name, (floor, shape, seats, x, y, width, height) in TABLES.items():
			if floor not in floors:
				floors[floor] = self.add(
					"Resto Floor", floor_name=free_name("Resto Floor", floor), sort_order=len(floors) - 10
				).name
			self.tables[name] = self.add(
				"Resto Table",
				table_name=free_name("Resto Table", name),
				floor=floors[floor],
				shape=shape,
				seats=seats,
				pos_x=x,
				pos_y=y,
				width=width,
				height=height,
			).name

	def make_staff(self):
		for key, full_name in STAFF.items():
			email = f"{key}@resto.example"
			first, last = full_name.split(" ")
			if not frappe.db.exists("User", email):
				user = frappe.get_doc(
					{"doctype": "User", "email": email, "first_name": first, "last_name": last, "enabled": 0, "send_welcome_email": 0}
				)
				user.flags.no_welcome_mail = True
				user.insert(ignore_permissions=True)
			remember("User", email)
			self.staff[key.split(".")[1]] = email

	# Orders

	def lines(self, taste):
		"""What the order screen would send for these dishes."""
		menu = orders.load_dishes({code_of(name) for name, _qty in taste})
		result = []
		for name, qty in taste:
			dish = menu[code_of(name)]
			line = {"item": dish.item, "qty": qty, "addons": self.extras(dish)}
			if dish.is_combo:
				line["parts"] = []
				for slot in dish.slots:
					choice = self.random.choice(slot["choices"])
					line["parts"].append({"choice": choice.name, "addons": self.extras(menu[choice.dish])})
			result.append(line)
		return result

	def extras(self, dish):
		picks = []
		for group in dish.groups:
			if group["min"] or self.random.random() < 0.4:
				picks.append({"addon": self.random.choice(group["addons"]).name, "count": 1})
		return picks

	def order(self, moment, taste, captain="captain1", **details):
		with as_someone(self.staff[captain]):
			made = place(details, self.lines(taste), offline=frappe._dict(at=moment, ref=None))
		remember("Resto Order", made["name"])
		frappe.db.set_value("Resto KOT", {"resto_order": made["name"]}, "offline", 0)
		return made["name"]

	def cook(self, name, started, ready=None, served=None):
		"""Move the tickets of an order on, with the times at which it would have happened."""
		status = "Served" if served else "Ready" if ready else "Preparing"
		order = orders.load(name)
		for row in order.items:
			if row.kitchen_status == "Sent" and not row.is_combo:
				row.kitchen_status = status
		orders.save(order)
		frappe.db.set_value(
			"Resto KOT",
			{"resto_order": name, "kot_type": "New"},
			{"status": status, "started_at": started, "ready_at": ready, "served_at": served},
		)

	def pay(self, name, moment, cashier, mixed=False, part=1):
		order = orders.load(name)
		with as_someone(self.staff[cashier]):
			billing.split(order, "single")
			bill = billing.bills_of(name)[0]
			cash, card = self.modes()
			due = flt(bill.total)
			first = round(due * 0.4) if mixed else due if part == 1 else round(due * part)
			payments = [{"mode": cash if mixed or self.random.random() < 0.35 else card, "amount": first}]
			if mixed:
				payments.append({"mode": card, "amount": flt(due - first, 2)})
			billing.pay(order, bill.name, [row for row in payments if row["amount"] > 0], moment=moment)
		if part == 1:
			frappe.db.set_value("Resto Order", name, "closed_at", moment)
		return bill.name

	def modes(self):
		modes = [row.mode_of_payment for row in profile().payments]
		cash = next((mode for mode in modes if billing.is_cash(mode)), modes[0])
		return cash, next((mode for mode in modes if not billing.is_cash(mode)), cash)

	def trade(self, days_ago):
		"""One day of guests, from the opening of the cash shift to its closing."""
		pick = self.random
		noon = (self.now - timedelta(days=days_ago)).replace(hour=12, minute=0)
		last = self.now - timedelta(minutes=100)
		busy = 1.5 if noon.weekday() in (4, 5, 6) else 1
		times = sorted(
			noon + timedelta(minutes=start + pick.randrange(length))
			for start, length, count in ((20, 150, 5), (400, 200, 9))
			for _turn in range(int(count * busy))
		)
		times = [moment for moment in times if moment <= last]
		if not times:
			return
		cashier = "cashier1" if days_ago % 2 else "cashier2"
		with as_someone(self.staff[cashier]):
			shift = shifts.open_shift(200 if frappe.db.get_default("currency") not in RUPEES else 20000, beside=True)
		remember("Resto Shift", shift.name)
		opened = min(noon - timedelta(minutes=30), times[0] - timedelta(minutes=10))
		frappe.db.set_value("Resto Shift", shift.name, "opened_at", opened)
		commit()
		tables = list(self.tables)
		for number, moment in enumerate(times):
			# Tables take turns, so no two parties sit at one table at a time.
			self.visit(moment, tables[(number + days_ago) % len(tables)], number, cashier)
			commit()
		shift.reload()
		expected = shifts.expected(shift)
		cash = shifts.cash_mode(expected)
		counted = {mode: amount - (50 if mode == cash and days_ago % 5 == 0 else 0) for mode, amount in expected.items()}
		with as_someone(self.staff[cashier]):
			shifts.close_shift(shift, counted, "")
		if not days_ago:
			# Today's waits for approval, and the first real order still needs its own shift.
			return
		closed = noon.replace(hour=23, minute=45)
		frappe.db.set_value(
			"Resto Shift",
			shift.name,
			{"status": "Approved", "closed_at": closed, "approved_at": closed + timedelta(minutes=10), "approved_by": frappe.session.user},
		)

	def visit(self, moment, table, number, cashier):
		pick = self.random
		guest, phone = pick.choice(GUESTS)
		captain = pick.choice(("captain1", "captain2"))
		taste = pick.choice(TASTES)
		if number % 6 == 4:
			name = self.order(
				moment, taste, captain, order_type="Take Away", customer_name=guest, phone=phone, delivery_mode="Pickup"
			)
		else:
			details = {"customer_name": guest, "phone": phone} if pick.random() < 0.4 else {}
			name = self.order(
				moment,
				taste,
				captain,
				order_type="Dine In",
				table_no=self.tables[table],
				guests=min(TABLES[table][2], pick.randint(2, 6)),
				**details,
			)
		started = moment + timedelta(minutes=pick.randint(1, 4))
		if number == 7 and pick.random() < 0.5:
			order = orders.load(name)
			orders.cancel_order(order, "Guest had to leave")
			orders.save(order)
			frappe.db.set_value("Resto Order", name, "closed_at", started)
			frappe.db.set_value("Resto KOT", {"resto_order": name, "kot_type": "Cancel"}, {"status": "Acknowledged", "sent_at": started})
			self.wipe_table(table)
			return
		ready = started + timedelta(minutes=pick.randint(9, 24))
		self.cook(name, started, ready, ready + timedelta(minutes=2))
		if number % 9 == 3:
			order = orders.load(name)
			order.update(
				{
					"discount_type": "Percent",
					"discount_value": 10,
					"discount_reason": pick.choice(("Regular guest", "Hotel guest", "Waited too long")),
					"discount_by": self.staff[cashier],
				}
			)
			orders.save(order)
		self.pay(name, ready + timedelta(minutes=pick.randint(30, 60)), cashier, mixed=number % 5 == 2)
		self.wipe_table(table)

	def wipe_table(self, table):
		frappe.db.set_value("Resto Table", self.tables[table], "needs_cleaning", 0)

	def make_open_orders(self):
		"""Tables and orders in every state, for the floor plan and the kitchen."""
		ago = lambda minutes: self.now - timedelta(minutes=minutes)  # noqa: E731
		table = lambda name, guests, **more: {  # noqa: E731
			"order_type": "Dine In",
			"table_no": self.tables[name],
			"guests": guests,
			**more,
		}
		self.order(ago(2), TASTES[0], **table("G1", 2))
		self.cook(self.order(ago(7), TASTES[1], **table("G3", 4)), ago(5))
		self.cook(self.order(ago(16), TASTES[5], "captain2", **table("G5", 4, customer_name="Mr. Rehman")), ago(13))
		self.cook(self.order(ago(28), TASTES[7], **table("G7", 5)), ago(25))
		self.cook(self.order(ago(24), TASTES[3], "captain2", **table("TR2", 2)), ago(20), ago(1))
		self.cook(self.order(ago(55), TASTES[9], **table("G8", 7)), ago(52), ago(35), ago(32))
		part_paid = self.order(ago(80), TASTES[2], "captain2", **table("TR5", 3))
		self.cook(part_paid, ago(77), ago(60), ago(58))
		cashier = frappe.db.get_value("Resto Shift", {"cashier": ["in", list(self.staff.values())], "status": "Open"}, "cashier")
		if cashier:
			self.pay(part_paid, ago(3), cashier.split("@")[0].split(".")[1], part=0.5)
		guest, phone = GUESTS[7]
		self.cook(
			self.order(
				ago(9),
				TASTES[8],
				order_type="Take Away",
				customer_name=guest,
				phone=phone,
				delivery_mode="Pickup",
				promised_at=str(self.now + timedelta(minutes=20)),
			),
			ago(6),
		)
		frappe.db.set_value("Resto Table", self.tables["G6"], "needs_cleaning", 1)
		commit()

	# Bookings

	def make_bookings(self):
		minutes = cint(settings().reservation_minutes) or 90
		rows = []
		for wait, *rest in BOOKINGS_TODAY:
			start = self.now + timedelta(minutes=wait)
			rows.append((start + timedelta(minutes=-start.minute % 15), "Booked", *rest))
		tomorrow = self.now + timedelta(days=1)
		for hour, minute, *rest in BOOKINGS_TOMORROW:
			rows.append((tomorrow.replace(hour=hour, minute=minute), "Booked", *rest))
		yesterday = (self.now - timedelta(days=1)).replace(hour=20, minute=0)
		rows.append((yesterday, "Completed", 1, 4, "G4", ""))
		rows.append((yesterday, "No Show", 6, 2, "G1", ""))
		for start, status, guest, people, table, note in rows:
			name, phone = GUESTS[guest]
			booking = self.add(
				"Resto Reservation",
				customer_name=name,
				phone=phone,
				guests=people,
				table_no=self.tables[table],
				from_time=start,
				to_time=add_to_date(start, minutes=minutes, as_datetime=True),
				notes=note or None,
			)
			if status != "Booked":
				frappe.db.set_value("Resto Reservation", booking.name, "status", status)
		seated = self.add(
			"Resto Reservation",
			customer_name="Mr. Rehman",
			phone="0312 5550113",
			guests=4,
			table_no=self.tables["G5"],
			from_time=self.now - timedelta(minutes=20),
			to_time=self.now + timedelta(minutes=70),
		)
		order = frappe.db.get_value(
			"Resto Order", {"table_no": self.tables["G5"], "status": ["in", orders.OPEN]}, ["name", "table_no"], as_dict=True
		)
		if order:
			seat_reservation(seated.name, order)


def code_of(name):
	plain = "".join(letter if letter.isalnum() else " " for letter in name)
	return PREFIX + "-".join(plain.split()).upper()


def codes():
	return [code_of(name) for name in (*(dish[0] for dish in DISHES), *COMBOS)]


def free_name(doctype, name):
	return name if not frappe.db.exists(doctype, name) else f"{name} sample"


# Removing


def remove(step=lambda done, total: None):
	"""Take the sample data out, with every test order made on it.

	An order that already reached a Sales Invoice or the stock stays, because the books refer to it.
	What such orders use is switched off instead of deleted.
	"""
	with quiet(*SCREENS):
		return Remover(step).run()


class Remover:
	def __init__(self, step):
		self.step = step
		self.off = {}

	def run(self):
		# Also after a load that stopped halfway, before it could note its dishes.
		self.items = frappe.get_all("Item", {"name": ["in", codes()]}, pluck="name", limit=0) if loaded() else []
		self.tables = recorded("Resto Table")
		self.step(1, 6)
		kept = self.drop_orders()
		self.step(3, 6)
		self.drop_bookings()
		self.drop_shifts()
		self.drop_tables()
		self.step(4, 6)
		self.drop_menu()
		self.drop_users()
		self.step(5, 6)
		frappe.db.delete(RECORD)
		return {"notes": self.notes(kept)}

	def notes(self, kept):
		notes = [_("The sample data is removed.")]
		if kept:
			notes.append(
				_("{0} test orders stay, because they already have a Sales Invoice or a stock entry in ERPNext.").format(kept)
			)
		if self.off:
			names = ", ".join(f"{count} {doctype.replace('Resto ', '')}" for doctype, count in self.off.items())
			notes.append(_("Still used elsewhere, so switched off and not deleted: {0}.").format(names))
		return notes

	def drop_orders(self):
		"""Returns how many had to stay."""
		names = set(recorded("Resto Order"))
		if self.tables:
			names |= set(frappe.get_all("Resto Order", {"table_no": ["in", self.tables]}, pluck="name", limit=0))
		if self.items:
			names |= set(frappe.get_all("Resto Order Item", {"item": ["in", self.items]}, pluck="parent", distinct=True, limit=0))
		if not names:
			return 0
		booked = set(
			frappe.get_all(
				"Resto Bill",
				{"resto_order": ["in", list(names)], "invoice_status": ["in", ("Pending", "Created", "Failed")]},
				pluck="resto_order",
				limit=0,
			)
		) | set(frappe.get_all("Resto Ingredient Usage", {"resto_order": ["in", list(names)]}, pluck="resto_order", limit=0))
		gone = sorted(names - booked)
		for start in range(0, len(gone), 200):
			part = gone[start : start + 200]
			for parent, children in (("Resto Bill", ("Resto Bill Item", "Resto Bill Payment")), ("Resto KOT", ("Resto KOT Item",))):
				found = frappe.get_all(parent, {"resto_order": ["in", part]}, pluck="name", limit=0)
				if found:
					for child in children:
						frappe.db.delete(child, {"parent": ["in", found], "parenttype": parent})
					frappe.db.delete(parent, {"name": ["in", found]})
			frappe.db.delete("Resto Order Item", {"parent": ["in", part]})
			frappe.db.delete("Resto Reservation", {"resto_order": ["in", part]})
			frappe.db.delete("Resto Order", {"name": ["in", part]})
		return len(booked)

	def drop_bookings(self):
		names = recorded("Resto Reservation")
		if names:
			frappe.db.delete("Resto Reservation", {"name": ["in", names]})
		if self.tables:
			frappe.db.delete("Resto Reservation", {"table_no": ["in", self.tables], "resto_order": ["is", "not set"]})

	def drop_shifts(self):
		names = recorded("Resto Shift")
		used = set(frappe.get_all("Resto Bill Payment", {"shift": ["in", names or [""]]}, pluck="shift", limit=0))
		names = [name for name in names if name not in used]
		if names:
			for child in ("Resto Shift Movement", "Resto Shift Count"):
				frappe.db.delete(child, {"parent": ["in", names]})
			frappe.db.delete("Resto Shift", {"name": ["in", names]})

	def drop_tables(self):
		if self.tables:
			frappe.db.set_value("Resto Table", {"name": ["in", self.tables]}, "joined_to", None)
		for name in self.tables:
			if frappe.db.exists("Resto Order", {"table_no": name}):
				self.switch_off("Resto Table", name)
			else:
				self.delete("Resto Table", name)
		for name in recorded("Resto Floor"):
			if not frappe.db.exists("Resto Table", {"floor": name}):
				self.delete("Resto Floor", name)

	def drop_menu(self):
		if self.items:
			combos = frappe.get_all("Resto Menu Item", {"name": ["in", self.items], "is_combo": 1}, pluck="name")
			for name in [*combos, *(item for item in self.items if item not in combos)]:
				if frappe.db.exists("Resto Menu Item", name):
					self.delete("Resto Menu Item", name)
			for name in self.items:
				self.delete("Item", name)
		for name in recorded("Resto Add-on Group"):
			if not frappe.db.exists("Resto Dish Add-on Group", {"addon_group": name}):
				self.delete("Resto Add-on Group", name)
		rows = recorded("POS Item Group")
		if rows:
			frappe.db.delete("POS Item Group", {"name": ["in", rows]})
			frappe.clear_document_cache("POS Profile", settings().pos_profile)
		for name in recorded("Item Group"):
			if not frappe.db.exists("Item", {"item_group": name}):
				self.delete("Item Group", name)

	def drop_users(self):
		for name in recorded("User"):
			self.delete("User", name)

	def delete(self, doctype, name):
		"""Delete a record, or switch it off while something real still refers to it."""
		if not frappe.db.exists(doctype, name):
			return
		told = len(frappe.local.message_log)
		frappe.db.savepoint("resto_remove")
		try:
			frappe.delete_doc(doctype, name, ignore_permissions=True, delete_permanently=True)
		except (frappe.LinkExistsError, frappe.ValidationError):
			frappe.db.rollback(save_point="resto_remove")
			self.switch_off(doctype, name)
		finally:
			del frappe.local.message_log[told:]

	def switch_off(self, doctype, name):
		if doctype in ("Item", "Resto Table"):
			frappe.db.set_value(doctype, name, "disabled", 1)
			frappe.clear_document_cache(doctype, name)
		self.off[doctype] = self.off.get(doctype, 0) + 1
