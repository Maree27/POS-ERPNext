"""Ingredient deduction.

Sending an order only writes rows to Resto Ingredient Usage, which is quick and never waits on
stock tables. A background job adds the open rows up and posts them to ERPNext as one Stock Entry,
so a rush of orders becomes a few stock documents. Until a row is posted it still counts against
the quantity on hand.
"""

import frappe
from frappe import _
from frappe.utils import flt
from frappe.utils.synchronization import filelock

from resto_pos.recipes import ingredients_for, recipes
from resto_pos.utils import business_date, notify, profile, settings

THROTTLE_KEY = "resto_pos_stock_post"
THROTTLE_SECONDS = 30
BATCH = 5000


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


def check(lines):
	"""Before and after quantities for a send. Stops the send when the policy is Block."""
	needed = ingredients_for(lines)
	if not needed:
		return []
	available = on_hand(list(needed))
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
		for ingredient, qty in book.get(line["item"], {}).items():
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
		rows = frappe.get_all(
			"Resto Ingredient Usage",
			filters={"posted": 0},
			fields=["name", "item", "qty", "warehouse"],
			order_by="creation asc",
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
	allow_negative = frappe.db.get_single_value("Stock Settings", "allow_negative_stock")
	issue, receipt, settled = {}, {}, []
	for item, rows in items.items():
		net = flt(sum(row.qty for row in rows), 6)
		if net > 0 and not allow_negative and net > flt(stock.get(item)) + 1e-6:
			# Post what the store can cover, oldest first, and keep the rest open.
			left, covered, net = flt(stock.get(item)), [], 0
			for row in rows:
				if row.qty > left - net + 1e-6:
					break
				covered.append(row)
				net = flt(net + row.qty, 6)
			set_error([row for row in rows if row not in covered], _("Stock received for {0}").format(item))
			rows = covered
		if net > 1e-6:
			issue[item] = net
		elif net < -1e-6:
			receipt[item] = -net
		settled.append((item, rows))

	entries = {
		"issue": make_entry("Material Issue", store, issue),
		"receipt": make_entry("Material Receipt", store, receipt),
	}
	for item, rows in settled:
		if rows:
			frappe.db.sql(
				"""update `tabResto Ingredient Usage` set posted = 1, error = null, stock_entry = %s
				where name in %s""",
				(entries["receipt"] if item in receipt else entries["issue"], tuple(r.name for r in rows)),
			)
	notify("stock")
	frappe.db.commit()  # nosemgrep: each store is complete on its own


def set_error(rows, message):
	if rows:
		frappe.db.sql(
			"update `tabResto Ingredient Usage` set error = %s where name in %s",
			(message, tuple(row.name for row in rows)),
		)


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
	entry.insert()
	entry.submit()
	return entry.name


def portions_left(book=None):
	"""{dish: how many more can be cooked}. Dishes without ingredients are left out."""
	book = book or recipes()
	stock = on_hand()
	result = {}
	for dish, needs in book.items():
		if needs:
			result[dish] = max(0, int(min(flt(stock.get(i, 0)) / qty for i, qty in needs.items() if qty)))
	return result
