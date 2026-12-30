"""The menu, read from ERPNext.

Every Item that ERPNext may sell and that has a selling price is a dish. Its Item Group is the tab,
and also says which kitchen station cooks it. A Resto Menu Item is only needed for what ERPNext has
no place for: add-ons, combos, an online price, another name or station, or "sold out".
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, nowdate

from resto_pos.permissions import pos_profile
from resto_pos.utils import notify, settings

# Item Groups have no colour in ERPNext, so the tabs take these in turn.
TINTS = ("#C2452D", "#F2A900", "#E4572E", "#2E7D5B", "#B8860B", "#2A7DA8", "#B0467A", "#5B6ABF")

# Which Item Prices count today (p is the Item Price, i its Item). In this order the last one wins.
PRICE_NOW = """p.selling = 1 and coalesce(p.customer, '') = '' and coalesce(p.batch_no, '') = ''
	and coalesce(p.uom, '') in ('', i.stock_uom) and coalesce(p.packing_unit, 0) <= 1
	and (p.valid_from is null or p.valid_from <= %(today)s)
	and (p.valid_upto is null or p.valid_upto >= %(today)s)"""
PRICE_ORDER = "coalesce(p.valid_from, '1900-01-01'), p.modified"

# Dishes without a place of their own come after those that have one.
LAST = 9999

MAX_COOK_MINUTES = 48 * 60


def item_groups():
	"""Item Groups the restaurant sells from, in the order of the tabs.

	Groups listed on the POS Profile limit the menu to them and the groups below them, and set the
	order. Without a list every group counts, in the order of the Item Group tree.
	"""
	tree = frappe.get_all("Item Group", fields=["name", "lft", "rgt"], order_by="lft asc")
	pos = pos_profile()
	listed = [row.item_group for row in pos.item_groups] if pos else []
	if not listed:
		return [group.name for group in tree]
	spans = {group.name: group for group in tree}
	result = []
	for name in listed:
		top = spans.get(name)
		if top:
			result += [group.name for group in tree if group.lft >= top.lft and group.rgt <= top.rgt]
	return list(dict.fromkeys(result))


def price_list():
	"""The selling price list of the POS Profile, or else the one in Selling Settings, as in ERPNext."""
	pos = pos_profile()
	return (pos and pos.selling_price_list) or frappe.db.get_single_value("Selling Settings", "selling_price_list")


def rows(items=None):
	"""Every Item that could be a dish, with its price. `on_menu` says whether the POS sells it.

	With `items`, only those are read, disabled ones included.
	"""
	if items is not None and not items:
		return []
	found = frappe.db.sql(
		f"""select i.name as item, coalesce(nullif(m.menu_name, ''), i.item_name) as name, i.item_group as `group`,
			i.disabled, m.name is not null as listed, m.station, coalesce(m.cook_time, 0) as cook_time, m.online_price, m.description,
			coalesce(nullif(m.price, 0), i.standard_rate, 0) as price,
			coalesce(m.available, 1) as available, coalesce(m.is_combo, 0) as is_combo,
			coalesce(nullif(m.image, ''), i.image) as image
		from `tabItem` i left join `tabResto Menu Item` m on m.item = i.name
		where {"i.name in %(items)s" if items is not None else "i.disabled = 0"}
			and (m.name is not null or (i.is_sales_item = 1 and i.has_variants = 0 and i.is_fixed_asset = 0)
				or i.name in (select c.dish from `tabResto Combo Item` c))
		order by coalesce(m.sort_order, {LAST}), name""",
		{"items": tuple(items or ())},
		as_dict=True,
	)
	prices = list_prices([row["item"] for row in found])
	for row in found:
		row.cook_time = cint(row.cook_time)
		row.price = prices.get(row["item"], flt(row.price))
		# Without a price it would be sold for nothing. Someone who lists it by hand may want that.
		row.on_menu = bool(row.pop("listed") or row.price > 0)
	fill_stations(found)
	return found


def fill_stations(dishes):
	"""Give every dish without its own station the one that cooks its Item Group."""
	open_rows = [dish for dish in dishes if not dish.station and not dish.is_combo]
	if not open_rows:
		return
	names = frappe.get_all("Resto Kitchen Station", order_by="idx asc, creation asc", pluck="name")
	usual = settings().default_station or (names[0] if names else None)
	cooks = {
		row.item_group: row.parent
		for row in frappe.get_all(
			"POS Item Group", {"parenttype": "Resto Kitchen Station"}, ["parent", "item_group"], order_by="creation desc"
		)
	}
	above = (
		dict(frappe.get_all("Item Group", fields=["name", "parent_item_group"], as_list=True)) if cooks else {}
	)
	for dish in open_rows:
		# The nearest group counts, so Drinks can go to the Bar while Hot Drinks go to the Kitchen.
		group = dish.group
		while group and group not in cooks:
			group = above.get(group)
		dish.station = cooks.get(group) or usual


def ensure_extras(item):
	"""A Resto Menu Item for a dish that has none yet."""
	if not frappe.db.exists("Resto Menu Item", item):
		doc = frappe.get_doc({"doctype": "Resto Menu Item", "item": item, "sort_order": LAST})
		try:
			doc.insert(ignore_permissions=True, ignore_if_duplicate=True)
		except frappe.UniqueValidationError:
			# Another device did the same at this moment.
			pass


def set_available(item, available):
	"""Mark a dish as sold out or back in stock."""
	ensure_extras(item)
	frappe.db.set_value("Resto Menu Item", item, "available", cint(available))


def set_cook_time(item, minutes):
	"""How long a dish needs. 0 goes back to the usual kitchen times."""
	if not 0 <= minutes <= MAX_COOK_MINUTES:
		frappe.throw(_("The cooking time can be up to 48 hours."))
	if minutes or frappe.db.exists("Resto Menu Item", item):
		ensure_extras(item)
		frappe.db.set_value("Resto Menu Item", item, "cook_time", minutes * 60)


def cook_times(items):
	"""{item: seconds} for the dishes that have a time of their own."""
	found = frappe.get_all(
		"Resto Menu Item", {"name": ["in", list(items) or [""]], "cook_time": [">", 0]}, ["name", "cook_time"]
	)
	return {row.name: cint(row.cook_time) for row in found}


def tabs(used):
	"""The groups in `used` as tabs with a colour."""
	shown = [name for name in item_groups() if name in used]
	return [{"name": name, "color": TINTS[place % len(TINTS)]} for place, name in enumerate(shown)]


def list_prices(items):
	"""{item: price} from the selling price list of the POS Profile, for items that have one today."""
	source = price_list()
	if not items or not source:
		return {}
	found = frappe.db.sql(
		f"""select p.item_code, p.price_list_rate
		from `tabItem Price` p join `tabItem` i on i.name = p.item_code
		where p.price_list = %(price_list)s and p.item_code in %(items)s and {PRICE_NOW}
		order by {PRICE_ORDER}""",
		{"price_list": source, "items": tuple(items), "today": nowdate()},
	)
	# The newest price comes last and wins.
	return {item: flt(rate) for item, rate in found}


# Hooks, so a change in ERPNext reaches every open screen


def item_changed(doc, method=None):
	notify("menu")


def group_changed(doc, method=None):
	notify("menu")


def profile_changed(doc, method=None):
	if doc.name == settings().pos_profile:
		notify("menu")
		notify("permissions")
