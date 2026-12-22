"""What ERPNext says about the menu: Item Groups, and prices from the POS Profile's price list."""

import frappe
from frappe.utils import flt, nowdate

from resto_pos.permissions import pos_profile
from resto_pos.utils import notify, settings

# Item Groups have no colour in ERPNext, so the tabs take these in turn.
TINTS = ("#C2452D", "#F2A900", "#E4572E", "#2E7D5B", "#B8860B", "#2A7DA8", "#B0467A", "#5B6ABF")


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


def tabs(used):
	"""The groups in `used` as tabs with a colour."""
	shown = [name for name in item_groups() if name in used]
	return [{"name": name, "color": TINTS[place % len(TINTS)]} for place, name in enumerate(shown)]


def list_prices(items):
	"""{item: price} from the selling price list of the POS Profile, for items that have one today."""
	pos = pos_profile()
	if not items or not pos or not pos.selling_price_list:
		return {}
	rows = frappe.db.sql(
		"""select p.item_code, p.price_list_rate
		from `tabItem Price` p join `tabItem` i on i.name = p.item_code
		where p.price_list = %(price_list)s and p.item_code in %(items)s and p.selling = 1
			and coalesce(p.customer, '') = '' and coalesce(p.batch_no, '') = ''
			and coalesce(p.uom, '') in ('', i.stock_uom) and coalesce(p.packing_unit, 0) <= 1
			and (p.valid_from is null or p.valid_from <= %(today)s)
			and (p.valid_upto is null or p.valid_upto >= %(today)s)
		order by coalesce(p.valid_from, '1900-01-01'), p.modified""",
		{"price_list": pos.selling_price_list, "items": tuple(items), "today": nowdate()},
	)
	# The newest price comes last and wins.
	return {item: flt(rate) for item, rate in rows}


def use_list_prices(dishes):
	"""Put the price list over the fallback price kept on each dish."""
	prices = list_prices([dish["item"] for dish in dishes])
	for dish in dishes:
		dish["price"] = prices.get(dish["item"], flt(dish["price"]))


# Hooks, so a change in ERPNext reaches every open screen


def item_changed(doc, method=None):
	if frappe.db.exists("Resto Menu Item", doc.get("item_code") or doc.name):
		notify("menu")


def group_changed(doc, method=None):
	notify("menu")


def profile_changed(doc, method=None):
	if doc.name == settings().pos_profile:
		notify("menu")
		notify("permissions")
