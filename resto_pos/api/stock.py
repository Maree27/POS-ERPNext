import frappe
from frappe import _
from frappe.utils import cstr, flt

from resto_pos import stock
from resto_pos.recipes import recipes
from resto_pos.utils import api, money, notify, profile


@api("view_stock")
def get_stock():
	"""Every ingredient on the menu's recipes with what is left and what uses it."""
	book = recipes()
	names = {row.item: row.menu_name for row in frappe.get_all("Resto Menu Item", fields=["item", "menu_name"])}
	used_in = {}
	for dish, needs in book.items():
		if dish not in names:
			continue
		for ingredient, qty in needs.items():
			used_in.setdefault(ingredient, []).append({"dish": names.get(dish, dish), "qty": flt(qty, 4)})
	for addon in frappe.get_all(
		"Resto Add-on",
		filters={"item": ["is", "set"], "parenttype": "Resto Add-on Group"},
		fields=["addon_name", "parent", "item", "qty"],
	):
		for ingredient, qty in book.get(addon.item, {}).items():
			label = f"{addon.addon_name} ({addon.parent})"
			used_in.setdefault(ingredient, []).append({"dish": label, "qty": flt(qty * flt(addon.qty), 4)})
	if not used_in:
		return {"items": [], "movements": []}
	items = frappe.get_all(
		"Item", filters={"name": ["in", list(used_in)]}, fields=["name", "item_name", "stock_uom", "safety_stock"]
	)
	left = stock.on_hand(list(used_in))
	reorder = dict(
		frappe.db.sql(
			"""select parent, warehouse_reorder_level from `tabItem Reorder` where warehouse = %s and parent in %s""",
			(stock.warehouse(), tuple(used_in)),
		)
	)
	result = [
		{
			"item": row.name,
			"item_name": row.item_name,
			"uom": row.stock_uom,
			"on_hand": flt(left.get(row.name, 0), 3),
			"reorder": flt(reorder.get(row.name) or row.safety_stock),
			"used_in": used_in[row.name],
		}
		for row in items
	]
	result.sort(key=lambda row: (row["on_hand"] > row["reorder"], row["item_name"]))
	movements = frappe.db.sql(
		"""select s.item_code, i.item_name, s.actual_qty as qty, s.stock_uom as uom, s.posting_datetime as at,
			s.voucher_no, e.remarks
		from `tabStock Ledger Entry` s
		join `tabItem` i on i.name = s.item_code
		left join `tabStock Entry` e on e.name = s.voucher_no and s.voucher_type = 'Stock Entry'
		where s.warehouse = %s and s.item_code in %s and s.is_cancelled = 0
		order by s.posting_datetime desc, s.creation desc limit 40""",
		(stock.warehouse(), tuple(used_in)),
		as_dict=True,
	)
	for row in movements:
		row.at = str(row.at)[:16]
	return {"items": result, "movements": movements}


@api("manage_stock", write=True)
def adjust(item, direction, qty, rate=0, note=None):
	"""Receive ingredients or write them off."""
	if direction not in ("receive", "write_off"):
		frappe.throw(_("Choose receive or write off."))
	if flt(qty) <= 0:
		frappe.throw(_("Enter a quantity above zero."))
	if direction == "write_off" and not cstr(note).strip():
		frappe.throw(_("Enter a reason for the write-off."))
	entry = stock.make_entry(
		"Material Receipt" if direction == "receive" else "Material Issue",
		stock.warehouse(),
		{item: (flt(qty), money(rate))} if direction == "receive" and flt(rate) else {item: flt(qty)},
		remarks=cstr(note).strip()[:140] or _("Stock received"),
	)
	stock.request_post()
	notify("stock")
	return entry


@api("manage_stock", write=True)
def new_ingredient(name, uom, opening_qty=0, rate=0, reorder_level=0):
	name = cstr(name).strip()
	if not name:
		frappe.throw(_("Enter a name."))
	if frappe.db.exists("Item", name):
		frappe.throw(_("{0} already exists.").format(name))
	group = "Raw Material" if frappe.db.exists("Item Group", "Raw Material") else frappe.db.get_value("Item Group", {"is_group": 0})
	item = frappe.new_doc("Item")
	item.update(
		{
			"item_code": name,
			"item_name": name,
			"item_group": group,
			"stock_uom": uom,
			"is_stock_item": 1,
			"is_sales_item": 0,
			"safety_stock": flt(reorder_level),
			"valuation_rate": flt(rate),
			"item_defaults": [{"company": profile().company, "default_warehouse": stock.warehouse()}],
		}
	)
	item.flags.ignore_permissions = True
	item.insert()
	if flt(opening_qty) > 0:
		adjust(item.name, "receive", opening_qty, rate, _("Opening stock"))
	return item.name


@api("manage_stock")
def units():
	return frappe.get_all("UOM", filters={"enabled": 1}, pluck="name", order_by="name asc", limit=500)
