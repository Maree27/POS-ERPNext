"""Writes the Excel file that `resto_pos.menu_file` reads: empty, with the sample menu, or with today's."""

import io

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt

from resto_pos import choices, menu
from resto_pos.menu_file import COLUMNS

INK, GOLD, PALE, LINE = "1F3B36", "B08D57", "F4EFE6", "D9D2C5"
READY_ROWS = 1000
TEXT = {"code", "name", "group", "station", "cook_time", "addons", "description", "image", "item", "combo", "slot", "dish"}


def build(rows):
	"""An .xlsx with one sheet for each part of the menu. rows: {sheet: [{field: value}]}"""
	from openpyxl import Workbook

	book = Workbook()
	guide(book.active)
	for name, columns in COLUMNS.items():
		fill(book.create_sheet(name), columns, rows.get(name, []))
	lists(book)
	book.active = 1
	for sheet in book.worksheets:
		sheet.sheet_view.tabSelected = sheet.title == "Menu"
	out = io.BytesIO()
	book.save(out)
	return out.getvalue()


def fill(sheet, columns, rows):
	from openpyxl.comments import Comment
	from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
	from openpyxl.utils import get_column_letter

	thin = Side(style="thin", color=LINE)
	for place, (field, (heading, needed, width, hint)) in enumerate(columns.items(), start=1):
		letter = get_column_letter(place)
		cell = sheet.cell(1, place, heading + (" *" if needed else ""))
		cell.font = Font(bold=True, color="FFFFFF")
		cell.fill = PatternFill("solid", fgColor=INK if needed else GOLD)
		cell.alignment = Alignment(vertical="center", wrap_text=True)
		cell.comment = Comment(hint, "Resto POS", width=260, height=90)
		sheet.column_dimensions[letter].width = width
		if field not in TEXT:
			sheet.column_dimensions[letter].number_format = "#,##0.###"
	sheet.row_dimensions[1].height = 32
	sheet.freeze_panes = "A2"
	sheet.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{max(2, len(rows) + 1)}"
	for number, row in enumerate(rows, start=2):
		for place, field in enumerate(columns, start=1):
			value = row.get(field)
			cell = sheet.cell(number, place)
			if value not in (None, ""):
				cell.value = value
				if isinstance(value, str):
					# A name that starts with = is a name, not a formula.
					cell.data_type = "s"
			cell.border = Border(bottom=thin)
			cell.alignment = Alignment(vertical="center", wrap_text=field == "description")


def lists(book):
	"""Drop-down lists, so names are picked and not typed twice."""
	from openpyxl.worksheet.datavalidation import DataValidation

	sheet = book.create_sheet("Lists")
	sheet.sheet_state = "hidden"
	stations = frappe.get_all("Resto Kitchen Station", pluck="name", order_by="name asc")
	for place, values in enumerate((menu.item_groups(), stations), start=1):
		for number, value in enumerate(values, start=1):
			sheet.cell(number, place, value).data_type = "s"
	offers = (
		("Menu", "group", f"Lists!$A$1:$A${max(1, len(menu.item_groups()))}"),
		("Combos", "group", f"Lists!$A$1:$A${max(1, len(menu.item_groups()))}"),
		("Menu", "station", f"Lists!$B$1:$B${max(1, len(stations))}"),
		("Combos", "dish", f"Menu!$B$2:$B${READY_ROWS}"),
	)
	for name, field, source in offers:
		# A suggestion only: a new Item Group or a dish from ERPNext may be typed too.
		rule = DataValidation(type="list", formula1=source, allow_blank=True, showErrorMessage=False)
		target = book[name]
		letter = "ABCDEFGHIJ"[list(COLUMNS[name]).index(field)]
		rule.add(f"{letter}2:{letter}{READY_ROWS}")
		target.add_data_validation(rule)


GUIDE = (
	("How to fill this file", None),
	("", "Fill the sheets Menu, Add-ons and Combos, save the file, and upload it in the POS under Settings, Upload menu from Excel."),
	("", "You see every change before anything is saved."),
	("The rules", None),
	("Columns with a star", "Needed for a new dish. For a dish you already have, fill only what should change."),
	("Empty cells", "Keep what ERPNext has now."),
	("A dash ( - )", "Clears the value, for example the online price."),
	("Dishes that are not in the file", "Stay as they are. Uploading never deletes a dish."),
	("Add-ons and combos in the file", "Are replaced by the rows in the file, so list all their rows."),
	("Example for the Add-ons sheet", None),
	("Row 1", "Add-on Group: Steak Sauce.  Add-on: Peppercorn.  Extra Price: 350.  Must Choose at Least: 0.  Can Choose at Most: 2"),
	("Row 2", "Add-on Group: empty.  Add-on: Truffle Butter.  Extra Price: 600"),
	("On the Menu sheet", "Write Steak Sauce in the Add-on Groups column of each steak."),
	("Example for the Combos sheet", None),
	("Row 1", "Combo Name: Chef's Dinner.  Item Group: Set Menus.  Combo Price: 9500.  Part: Starter.  Dish: Tomato Soup"),
	("Row 2", "Part: Starter.  Dish: Caesar Salad.  Extra Price: 300.  The guest chooses one of the two starters."),
	("Row 3", "Part: Main.  Dish: Grilled Salmon"),
)


def guide(sheet):
	from openpyxl.styles import Alignment, Font

	sheet.title = "Read me"
	sheet.sheet_view.showGridLines = False
	sheet.column_dimensions["A"].width = 34
	sheet.column_dimensions["B"].width = 100
	for number, (label, text) in enumerate(GUIDE, start=1):
		cell = sheet.cell(number, 1, label)
		cell.font = Font(bold=True, size=11 if text else 14, color=INK)
		cell.alignment = Alignment(vertical="top")
		if text:
			sheet.cell(number, 2, text).alignment = Alignment(wrap_text=True, vertical="top")
		elif number > 1:
			sheet.row_dimensions[number].height = 30
			cell.alignment = Alignment(vertical="bottom")


def current():
	"""Today's menu in the rows of the file, so it can be changed in Excel and uploaded again."""
	sold = set(menu.item_groups())
	dishes = [row for row in menu.rows() if row.on_menu and row.group in sold]
	own = dict(
		frappe.get_all("Resto Menu Item", {"station": ["is", "set"]}, ["name", "station"], as_list=True)
	)
	linked, slots = choices.dish_groups(), choices.combo_slots()
	names = {row.name: row.item_name for row in frappe.get_all("Item", {"is_sales_item": 1}, ["name", "item_name"])}
	common = {}
	for name in names.values():
		common[cstr(name).lower()] = common.get(cstr(name).lower(), 0) + 1

	def called(item):
		"""The name of a dish, or its code when two dishes share the name."""
		name = cstr(names.get(item))
		return name if common.get(name.lower()) == 1 else item

	rows = {"Menu": [], "Add-ons": [], "Combos": []}
	for dish in dishes:
		if dish.is_combo:
			parts = [(slot["slot"], choice) for slot in slots.get(dish["item"], []) for choice in slot["choices"]]
			for place, (label, choice) in enumerate(parts):
				first = {"group": dish.group, "price": dish.price, "online_price": dish.online_price or None}
				rows["Combos"].append(
					{
						"combo": called(dish["item"]),
						**(first if not place else {}),
						"slot": label,
						"dish": called(choice.dish),
						"qty": choice.qty,
						"extra": flt(choice.extra_price) or None,
					}
				)
			continue
		rows["Menu"].append(
			{
				"code": dish["item"],
				"name": dish.name,
				"group": dish.group,
				"price": dish.price,
				"online_price": dish.online_price or None,
				"station": own.get(dish["item"]),
				"cook_time": cook_text(dish.cook_time),
				"addons": ", ".join(linked.get(dish["item"], [])),
				"description": dish.description,
				"image": dish.image if cstr(dish.image).startswith(("http", "/files/")) else None,
			}
		)
	for group in choices.addon_groups().values():
		for place, addon in enumerate(group["addons"]):
			rows["Add-ons"].append(
				{
					"group": group["name"],
					"name": addon.addon_name,
					"price": addon.price,
					"online_price": flt(addon.online_price) or None,
					**({"least": group["min"], "most": group["max"]} if not place else {}),
					"item": addon.item,
					"qty": addon.qty if addon.item else None,
				}
			)
	return rows


def cook_text(seconds):
	hours, minutes = divmod(cint(seconds) // 60, 60)
	return " ".join(filter(None, (f"{hours}h" if hours else "", f"{minutes}m" if minutes else ""))) or None


def file_name(what):
	return {"empty": _("Menu upload"), "example": _("Menu upload example"), "current": _("My menu")}[what] + ".xlsx"
