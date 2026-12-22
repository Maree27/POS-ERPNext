"""Add-ons and combos: what a guest may choose, what it costs, and how it is kept on an order.

An add-on, such as extra cheese, changes the price of the dish it is added to and can take its own
ingredients from stock. The chosen add-ons are copied onto the order as JSON, so later menu changes
do not touch orders that are already open.

A combo is one priced row on the order (`is_combo`) followed by one row for each dish in it
(`is_part`). The parts have no price. They go to their own kitchen stations and use their own
recipes. `combo_key` ties them to the combo row.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, flt

from resto_pos.utils import money

MAX_ADDONS = 20
STAGES = ("New", "Sent", "Preparing", "Ready", "Served")


# The menu


def addon_groups(names=None):
	"""{group: {name, min, max, addons: [...]}}"""
	filters = {} if names is None else {"name": ["in", list(names) or [""]]}
	groups = {
		row.name: {"name": row.name, "min": cint(row.min_select), "max": cint(row.max_select), "addons": []}
		for row in frappe.get_all("Resto Add-on Group", filters=filters, fields=["name", "min_select", "max_select"])
	}
	if groups:
		for row in frappe.get_all(
			"Resto Add-on",
			filters={"parent": ["in", list(groups)], "parenttype": "Resto Add-on Group"},
			fields=["name", "parent", "addon_name", "price", "online_price", "item", "qty", "available"],
			order_by="idx asc",
		):
			groups[row.pop("parent")]["addons"].append(row)
	return groups


def dish_groups(dishes=None):
	"""{dish: [add-on group names]}"""
	filters = {"parenttype": "Resto Menu Item"}
	if dishes is not None:
		filters["parent"] = ["in", list(dishes) or [""]]
	result = {}
	for row in frappe.get_all(
		"Resto Dish Add-on Group", filters=filters, fields=["parent", "addon_group"], order_by="idx asc"
	):
		if row.addon_group not in result.setdefault(row.parent, []):
			result[row.parent].append(row.addon_group)
	return result


def combo_slots(combos=None):
	"""{combo: [{slot, choices: [{name, dish, qty, extra_price}]}]}"""
	filters = {"parenttype": "Resto Menu Item"}
	if combos is not None:
		filters["parent"] = ["in", list(combos) or [""]]
	result = {}
	for row in frappe.get_all(
		"Resto Combo Item",
		filters=filters,
		fields=["name", "parent", "slot", "dish", "qty", "extra_price"],
		order_by="idx asc",
	):
		slots = result.setdefault(row.pop("parent"), [])
		label = row.pop("slot")
		slot = next((slot for slot in slots if slot["slot"].lower() == label.lower()), None)
		if not slot:
			slot = {"slot": label, "choices": []}
			slots.append(slot)
		slot["choices"].append(row)
	return result


# What the guest picked


def pick_addons(dish_name, groups, picks, online=False):
	"""Check the add-ons picked for one dish, and return them with today's prices.

	picks: [{addon, count}]
	"""
	wanted = {}
	for pick in picks or []:
		count = cint(pick.get("count") or 1)
		if count < 1:
			frappe.throw(_("Choose how many add-ons you want for {0}.").format(dish_name))
		wanted[pick.get("addon")] = wanted.get(pick.get("addon"), 0) + count
	chosen = []
	for group in groups:
		total = 0
		for addon in group["addons"]:
			count = wanted.pop(addon.name, 0)
			if not count:
				continue
			if not addon.available:
				frappe.throw(_("{0} is sold out.").format(addon.addon_name), title=_("Sold Out"))
			total += count
			price = flt(addon.online_price) if online and flt(addon.online_price) else flt(addon.price)
			chosen.append(
				{
					"name": addon.addon_name,
					"price": money(price),
					"count": count,
					"item": addon.item,
					"qty": flt(addon.qty),
				}
			)
		if total < group["min"]:
			frappe.throw(_("{0}: choose at least {1} for {2}.").format(group["name"], group["min"], dish_name))
		if total > (group["max"] or MAX_ADDONS):
			frappe.throw(
				_("{0}: choose at most {1} for {2}.").format(group["name"], group["max"] or MAX_ADDONS, dish_name)
			)
	if wanted:
		frappe.throw(_("The add-ons of {0} have changed. Choose them again.").format(dish_name))
	return chosen


def pick_parts(combo_name, slots, picks):
	"""Match the picks of a combo to its slots. A slot with one dish needs no pick.

	picks: [{choice, addons}]. Returns [(choice, addon picks)] in the order of the slots.
	"""
	by_choice = {pick.get("choice"): pick for pick in picks or []}
	parts = []
	for slot in slots:
		found = [choice for choice in slot["choices"] if choice.name in by_choice]
		if not found and len(slot["choices"]) == 1:
			found = slot["choices"]
		if len(found) != 1:
			frappe.throw(_("{0}: choose one option for {1}.").format(combo_name, slot["slot"]))
		pick = by_choice.pop(found[0].name, {})
		parts.append((found[0], pick.get("addons")))
	if by_choice:
		frappe.throw(_("{0} has changed. Choose its dishes again.").format(combo_name))
	return parts


# Rows on an order


def pack(addons):
	return json.dumps(addons) if addons else None


def unpack(value):
	return json.loads(value) if value else []


def price_of(addons):
	return money(sum(addon["price"] * addon["count"] for addon in addons))


def text(value):
	"""The add-ons of a row in words: Extra cheese, 2× Extra patty"""
	addons = unpack(value) if isinstance(value, str) else value or []
	return ", ".join(f"{a['count']}× {a['name']}" if a["count"] > 1 else a["name"] for a in addons)


def parts_of(order, row):
	"""The dishes inside a combo row. Empty for a normal dish."""
	if not row.is_combo:
		return []
	return [part for part in order.items if part.is_part and part.combo_key == row.combo_key]


def cooked_rows(order, row):
	"""The rows the kitchen makes for a priced row: the dish itself, or the parts of a combo."""
	return parts_of(order, row) if row.is_combo else [row]


def sync_combos(order):
	"""A combo is as far along as its slowest dish."""
	for row in order.items:
		if not row.is_combo:
			continue
		states = [part.kitchen_status for part in parts_of(order, row) if part.kitchen_status != "Cancelled"]
		row.kitchen_status = min(states, key=STAGES.index) if states else "Cancelled"


def details(order, row):
	"""Lines that explain a priced row on a bill."""
	if not row.is_combo:
		words = text(row.addons)
		return [words] if words else []
	lines = []
	for part in parts_of(order, row):
		each = cint(flt(part.qty) / flt(row.qty))
		words = text(part.addons)
		lines.append(f"{f'{each}× ' if each > 1 else ''}{part.item_name}{f' ({words})' if words else ''}")
	return lines


def sold_addons(order, row):
	"""Add-ons in one unit of a priced row, with those inside a combo counted per combo."""
	if not row.is_combo:
		return unpack(row.addons)
	result = []
	for part in parts_of(order, row):
		each = flt(part.qty) / flt(row.qty)
		result += [{**addon, "count": cint(addon["count"] * each)} for addon in unpack(part.addons)]
	return result
