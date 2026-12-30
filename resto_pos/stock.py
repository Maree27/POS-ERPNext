"""Ingredient deduction.

The moment is a setting: when the kitchen accepts, when the order is sent, or on payment. It only writes rows to Resto Ingredient Usage, which is quick and never waits on
stock tables. A background job adds the open rows up and posts them to ERPNext as one Stock Entry,
so a rush of orders becomes a few stock documents. Until a row is posted it still counts against
the quantity on hand.
"""

import frappe
from frappe import _
from frappe.utils import flt
from frappe.utils.synchronization import filelock

from resto_pos.choices import unpack
from resto_pos.recipes import ingredients_for, needs, recipes
from resto_pos.utils import as_system, business_date, notify, profile, read_committed, settings

THROTTLE_KEY = "resto_pos_stock_post"
THROTTLE_SECONDS = 30
BATCH = 50000
CHUNK = 5000


def warehouse():
	return profile().warehouse


def on_hand(items=None):
	"""{ingredient: ERPNext quantity less usage that is not posted yet}"""
	if items is not None and not items:
		return {}
	values = {"warehouse": warehouse(), "items": tuple(items or ())}
	condition = "and {0} in %(items)s" if items else ""
	stock = dict(
		frappe.db.sql(
			f"select item_code, actual_qty from `tabBin` where warehouse = %(warehouse)s {condition.format('item_code')}",
			values,
		)
	)
	waiting = frappe.db.sql(
		f"""select item, sum(qty) from `tabResto Ingredient Usage`
		where posted = 0 {condition.format("item")} group by item""",
		values,
	)
	result = {item: flt(qty) for item, qty in stock.items()}
	for item, qty in waiting:
		result[item] = result.get(item, 0) - flt(qty)
	return result


def promised():
	"""{ingredient: quantity} for dishes that were sent and that no kitchen accepted yet."""
	if settings().deduct_on != "Kitchen Accepts":
		return {}
	rows = frappe.db.sql(
		"""select i.item, i.addons, sum(i.qty) as qty from `tabResto Order Item` i
		join `tabResto Order` o on o.name = i.parent
		where o.status = 'In Kitchen' and i.kitchen_status = 'Sent' and i.stock_used = 0 and i.is_combo = 0
		group by i.item, i.addons""",
		as_dict=True,
	)
	return ingredients_for([{"item": row.item, "qty": row.qty, "addons": unpack(row.addons)} for row in rows])


def free(items=None):
	"""What new orders can still use: the quantity on hand without what waiting tickets need."""
	result = on_hand(items)
	for item, qty in promised().items():
		if items is None or item in items:
			result[item] = result.get(item, 0) - qty
	return result


def check(lines):
	"""Before and after quantities for a send. Stops the send when the policy is Block."""
	needed = ingredients_for(lines)
	if not needed:
		return []
	available = free(list(needed))
	info = {
		row.name: row
		for row in frappe.get_all(
			"Item", filters={"name": ["in", list(needed)]}, fields=["name", "item_name", "stock_uom"]
		)
	}
	result = []
	for item, qty in sorted(needed.items()):
		before = flt(available.get(item, 0), 4)
		after = flt(before - qty, 4)
		result.append(
			{
				"item": item,
				"item_name": info[item].item_name,
				"uom": info[item].stock_uom,
				"before": before,
				"used": flt(qty, 4),
				"after": after,
				"short": after < 0,
			}
		)
	short = [row["item_name"] for row in result if row["short"]]
	if short and settings().stock_policy == "Block":
		frappe.throw(_("Not enough stock: {0}").format(", ".join(short)), title=_("Out of Stock"))
	return result


FIELDS = [
	"name",
	"creation",
	"modified",
	"owner",
	"modified_by",
	"item",
	"qty",
	"warehouse",
	"dish",
	"dish_qty",
	"resto_order",
	"kot",
	"business_date",
	"posted",
]


def record(order, lines, kot=None, direction=1):
	"""Write usage for lines. A direction of -1 puts ingredients back after a cancellation."""
	book = recipes()
	now, user, store = frappe.utils.now(), frappe.session.user, warehouse()
	rows = []
	for line in lines:
		for ingredient, qty in needs(line, book).items():
			rows.append(
				(
					frappe.generate_hash(length=16),
					now,
					now,
					user,
					user,
					ingredient,
					flt(qty * flt(line["qty"]) * direction, 6),
					store,
					line["item"],
					flt(line["qty"]) * direction,
					order,
					line.get("kot") or kot,
					business_date(),
					0,
				)
			)
	if rows:
		frappe.db.bulk_insert("Resto Ingredient Usage", FIELDS, rows)
		request_post()


def request_post():
	"""Queue a posting run, at most one every THROTTLE_SECONDS. The scheduler collects the rest."""
	if frappe.cache.set(
		frappe.cache.make_key(THROTTLE_KEY), 1, ex=THROTTLE_SECONDS, nx=True
	):
		frappe.enqueue(
			"resto_pos.stock.post_usage",
			queue="short",
			enqueue_after_commit=True,
			job_id="resto_pos_post_usage",
			deduplicate=True,
		)


def post_usage():
	"""Move open usage rows into ERPNext stock."""
	if not settings().pos_profile:
		return
	with filelock("resto_pos_post_usage", timeout=60):
		read_committed()
		rows = frappe.get_all(
			"Resto Ingredient Usage",
			filters={"posted": 0},
			fields=["name", "item", "qty", "warehouse", "creation"],
			# Rows already waiting for stock come last, so they can never crowd out new ones.
			order_by="error asc, creation asc",
			limit=BATCH,
		)
		by_store = {}
		for row in rows:
			by_store.setdefault(row.warehouse, {}).setdefault(row.item, []).append(row)
		for store, items in by_store.items():
			post_store(store, items)


def post_store(store, items):
	stock = dict(
		frappe.db.sql(
			"select item_code, actual_qty from `tabBin` where warehouse = %s and item_code in %s",
			(store, tuple(items)),
		)
	)
	unlimited = frappe.db.get_single_value("Stock Settings", "allow_negative_stock")
	ready = {}
	for item, rows in items.items():
		rows.sort(key=lambda row: row.creation)
		covered, net = coverable(rows, None if unlimited else flt(stock.get(item)), is_whole(item))
		if len(covered) < len(rows):
			reason = _("Not enough {0} in stock") if not unlimited else _("Waiting for a whole unit of {0}")
			mark(rows[len(covered) :], "error = %s", reason.format(item))
		if covered:
			ready[item] = (covered, net)

	try:
		post_items(store, ready)
	except Exception:
		# One bad ingredient, say a disabled item, must not hold up the others.
		frappe.db.rollback(save_point="resto_pos_usage")
		for item, values in ready.items():
			try:
				post_items(store, {item: values})
			except Exception as error:
				frappe.db.rollback(save_point="resto_pos_usage")
				mark(values[0], "error = %s", frappe.utils.strip_html(str(error))[:140])
	notify("stock")
	if not frappe.in_test:
		frappe.db.commit()  # nosemgrep: each store is complete on its own


def is_whole(item):
	uom = frappe.get_cached_value("Item", item, "stock_uom")
	return frappe.get_cached_value("UOM", uom, "must_be_whole_number")


def coverable(rows, available, whole):
	"""The longest run of rows, oldest first, that can be posted now, and its total.

	The total may not be more than what is `available` (None for no limit), and must be a whole
	number for units such as Nos: half a lemon waits until the other half is used.
	"""
	count, net, total = 0, 0, 0
	for index, row in enumerate(rows, 1):
		total = flt(total + row.qty, 6)
		if whole and abs(total - round(total)) > 0.001:
			continue
		if available is None or total <= available + 1e-6:
			count, net = index, round(total) if whole else total
	return rows[:count], net


def post_items(store, ready):
	"""Issue used ingredients, and take back what cancelled orders returned."""
	frappe.db.savepoint("resto_pos_usage")
	issue = {item: net for item, (_rows, net) in ready.items() if net > 1e-6}
	receipt = {item: -net for item, (_rows, net) in ready.items() if net < -1e-6}
	issued = make_entry("Material Issue", store, issue)
	received = make_entry("Material Receipt", store, receipt)
	for item, (rows, _net) in ready.items():
		mark(rows, "posted = 1, error = null, stock_entry = %s", received if item in receipt else issued)


def mark(rows, change, value):
	for start in range(0, len(rows), CHUNK):
		names = tuple(row.name for row in rows[start : start + CHUNK])
		frappe.db.sql(f"update `tabResto Ingredient Usage` set {change} where name in %s", (value, names))


def make_entry(purpose, store, items, remarks=None):
	if not items:
		return None
	pos = profile()
	entry = frappe.new_doc("Stock Entry")
	entry.update(
		{
			"purpose": purpose,
			"stock_entry_type": purpose,
			"company": pos.company,
			"remarks": remarks or _("Restaurant recipe usage"),
		}
	)
	side = "s_warehouse" if purpose == "Material Issue" else "t_warehouse"
	for item, qty in items.items():
		rate = None
		if isinstance(qty, tuple):
			qty, rate = qty
		uom = frappe.get_cached_value("Item", item, "stock_uom")
		line = {
			"item_code": item,
			"qty": qty,
			"uom": uom,
			"stock_uom": uom,
			"conversion_factor": 1,
			side: store,
			"cost_center": pos.cost_center,
		}
		if rate:
			line.update({"basic_rate": rate, "set_basic_rate_manually": 1})
		elif purpose == "Material Receipt":
			line["allow_zero_valuation_rate"] = 1
		entry.append("items", line)
	entry.flags.ignore_permissions = True
	with as_system():
		entry.insert()
		entry.submit()
	return entry.name


def portions_left(book=None):
	"""{dish: how many more can be cooked}. Dishes without ingredients are left out."""
	book = book or recipes()
	stock = free()
	result = {}
	for dish, recipe in book.items():
		if recipe:
			result[dish] = max(0, int(min(flt(stock.get(i, 0)) / qty for i, qty in recipe.items() if qty)))
	return result
