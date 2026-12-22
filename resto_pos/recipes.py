"""Turns dishes into the ingredients their recipe (BOM) uses."""

import frappe
from frappe.utils import cint, flt

from resto_pos.utils import settings

CACHE_KEY = "resto_pos_recipes"


def clear_cache(doc=None, method=None):
	frappe.cache.delete_value(CACHE_KEY)


def recipes():
	"""{dish: {ingredient: quantity for one portion}} for the whole menu."""
	return frappe.cache.get_value(CACHE_KEY, build)


def build():
	menu = frappe.db.sql(
		"""
		select m.item, coalesce(nullif(m.bom, ''), i.default_bom) as bom, i.is_stock_item
		from `tabResto Menu Item` m
		join `tabItem` i on i.name = m.item
		""",
		as_dict=True,
	)
	boms = [row.bom for row in menu if row.bom]
	per_bom = {}
	if boms:
		# The explosion table lists raw ingredients through every sub-recipe.
		table = "BOM Explosion Item" if cint(settings().explode_recipes) else "BOM Item"
		for row in frappe.db.sql(
			f"""
			select b.name, d.item_code, sum(d.stock_qty) / b.quantity as qty
			from `tabBOM` b
			join `tab{table}` d on d.parent = b.name and d.parenttype = 'BOM'
			join `tabItem` i on i.name = d.item_code and i.is_stock_item = 1
			where b.name in %(boms)s and b.docstatus = 1
			group by b.name, d.item_code, b.quantity
			""",
			{"boms": boms},
			as_dict=True,
		):
			per_bom.setdefault(row.name, {})[row.item_code] = flt(row.qty)

	result = {}
	for row in menu:
		if row.bom:
			result[row.item] = per_bom.get(row.bom, {})
		elif row.is_stock_item:
			result[row.item] = {row.item: 1.0}
		else:
			result[row.item] = {}
	return result


def ingredients_for(lines):
	"""Total ingredients for [{item, qty}, ...]."""
	book = recipes()
	total = {}
	for line in lines:
		for ingredient, qty in book.get(line["item"], {}).items():
			total[ingredient] = total.get(ingredient, 0) + qty * flt(line["qty"])
	return total
