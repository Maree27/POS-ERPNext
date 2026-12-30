"""The menu as an Excel file: dishes, add-ons and combos.

`read` turns a workbook into plain rows, `check` compares them with ERPNext and lists what would
change and what is wrong, and `apply` writes the changes. Nothing is ever deleted by leaving a dish
out of the file, and an empty cell keeps the value that ERPNext has.
"""

import io
import re
import zipfile

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt

from resto_pos import choices, menu
from resto_pos.utils import commit, profile, quiet

MAX_ROWS = 5000
MAX_BYTES = 5 * 1024 * 1024
MAX_UNPACKED = 100 * 1024 * 1024
CLEAR = "-"

# sheet: {field: (heading, needed, width, what to write)}
COLUMNS = {
	"Menu": {
		"code": ("Item Code", False, 20, "Your ERPNext Item Code. Leave empty for a new dish to use its name."),
		"name": ("Item Name", True, 32, "The name on the menu and on the bill."),
		"group": ("Item Group", True, 20, "The tab on the order screen, such as Starters. A new group is created for you."),
		"price": ("Price", True, 12, "The selling price."),
		"online_price": ("Online Price", False, 14, "Only if it differs for online orders."),
		"station": ("Kitchen Station", False, 18, "Only if this dish is cooked somewhere other than its group."),
		"cook_time": ("Cooking Time", False, 14, "Only for dishes with a time of their own, such as 2h, 1h 30m or 45 (minutes)."),
		"addons": ("Add-on Groups", False, 34, "Names from the Add-ons sheet, with a comma between them."),
		"description": ("Description", False, 46, "A short line about the dish."),
		"image": ("Image", False, 30, "A link to a picture, starting with https:// or /files/."),
	},
	"Add-ons": {
		"group": ("Add-on Group", True, 24, "Repeat it on every row, or write it only on the first."),
		"name": ("Add-on", True, 26, "What the guest can choose."),
		"price": ("Extra Price", False, 12, "Empty means free."),
		"online_price": ("Online Price", False, 14, "Only if it differs for online orders."),
		"least": ("Must Choose at Least", False, 14, "On the first row of a group. 1 makes the choice required."),
		"most": ("Can Choose at Most", False, 14, "On the first row of a group. Empty or 0 means no limit."),
		"item": ("Takes From Stock", False, 24, "The ERPNext stock Item that one portion uses."),
		"qty": ("Stock Qty", False, 11, "How much of it, such as 0.05."),
	},
	"Combos": {
		"combo": ("Combo Name", True, 30, "Repeat it on every row, or write it only on the first."),
		"group": ("Item Group", True, 20, "On the first row of a combo. The tab on the order screen."),
		"price": ("Combo Price", True, 13, "On the first row of a combo."),
		"online_price": ("Online Price", False, 14, "Only if it differs for online orders."),
		"slot": ("Part", True, 18, "Such as Starter. Rows with the same part are choices for the guest."),
		"dish": ("Dish", True, 32, "A dish from the Menu sheet, or any Item you sell."),
		"qty": ("Qty", False, 8, "Empty means 1."),
		"extra": ("Extra Price", False, 12, "Added when the guest picks this choice."),
	},
}

# Other headings that people already have in their ERPNext files.
ALSO = {
	"Menu": {"standard selling rate": "price", "rate": "price", "selling price": "price", "price list rate": "price"},
	"Add-ons": {"price": "price"},
	"Combos": {"combo": "combo", "price": "price"},
}
NUMBERS = {"price", "online_price", "least", "most", "qty", "extra"}


# Reading


def read(content):
	"""{sheet: [{row, field: value}]} and the problems found on the way."""
	if len(content) > MAX_BYTES:
		frappe.throw(_("This file is larger than {0} MB.").format(MAX_BYTES // 1024 // 1024))
	book = open_book(content)
	found, problems = {name: [] for name in COLUMNS}, []
	sheets = {plain(sheet.title): sheet for sheet in book.worksheets}
	used = {name: sheets[plain(name)] for name in COLUMNS if plain(name) in sheets}
	if not used and len(book.worksheets) == 1:
		# A plain list of items, for example an export of the ERPNext Item list.
		used = {"Menu": book.worksheets[0]}
	if not used:
		frappe.throw(_("This file has no sheet named Menu, Add-ons or Combos. Download the empty file and fill that."))
	for name, sheet in used.items():
		read_sheet(name, sheet, found[name], problems)
	if not any(found.values()) and not problems:
		frappe.throw(_("The file is empty. Write your dishes on the Menu sheet and save it first."))
	return found, problems


def open_book(content):
	from openpyxl import load_workbook

	try:
		with zipfile.ZipFile(io.BytesIO(content)) as packed:
			if sum(part.file_size for part in packed.infolist()) > MAX_UNPACKED:
				frappe.throw(_("This file is too large to read."))
		return load_workbook(io.BytesIO(content), read_only=True, data_only=True)
	except frappe.ValidationError:
		raise
	except Exception:
		frappe.throw(_("This is not an Excel file that can be read. Save it as an Excel Workbook (.xlsx)."))


def plain(text):
	return " ".join(cstr(text).replace("*", " ").replace("-", " ").lower().split())


def read_sheet(name, sheet, found, problems):
	fields = {plain(heading): field for field, (heading, *_rest) in COLUMNS[name].items()}
	for heading, field in ALSO[name].items():
		fields.setdefault(plain(heading), field)
	places = None
	# Some programs save a sheet without its real size, and reading would stop early.
	sheet.reset_dimensions()
	for number, cells in enumerate(sheet.iter_rows(values_only=True, max_col=60), start=1):
		if places is None:
			taken = {}
			for place, cell in enumerate(cells):
				field = fields.get(plain(cell))
				if field and field not in taken.values():
					taken[place] = field
			if len(taken) >= 2:
				places = taken
			elif number >= 10:
				break
			continue
		row = {field: clean(cells[place]) for place, field in places.items() if place < len(cells)}
		if not any(value is not None for value in row.values()):
			continue
		if len(found) >= MAX_ROWS:
			frappe.throw(_("The {0} sheet has more than {1} rows. Split it into two files.").format(name, MAX_ROWS))
		row["row"] = number
		for field in NUMBERS & set(row):
			row[field] = number_of(row[field], name, row, field, problems)
		found.append(row)
	if places is None:
		problems.append(problem(name, 1, _("The headings are missing. Use the headings of the empty file.")))


def clean(value):
	if value is None:
		return None
	if isinstance(value, bool):
		return cstr(cint(value))
	if isinstance(value, float) and value.is_integer():
		value = int(value)
	if isinstance(value, (int, float)):
		return value
	return " ".join(cstr(value).split()) or None


def number_of(value, sheet, row, field, problems):
	if value is None or value == CLEAR or isinstance(value, (int, float)):
		number = value
	else:
		try:
			number = float(cstr(value).replace(",", "").replace(" ", ""))
		except ValueError:
			number = None
	heading = COLUMNS[sheet][field][0]
	if number is None and value is not None or number in (float("inf"), float("-inf")) or number != number:
		problems.append(problem(sheet, row["row"], _("{0} must be a number, not {1}.").format(heading, value)))
		return None
	if number not in (None, CLEAR) and number < 0:
		problems.append(problem(sheet, row["row"], _("{0} cannot be negative.").format(heading)))
		return None
	return number


def minutes_of(value):
	"""45, 2h, 1h 30m, 90 min or 1:30 as minutes. None when it is something else."""
	if isinstance(value, (int, float)):
		return round(value)
	text = cstr(value).lower().replace(" ", "")
	clock = re.fullmatch(r"(\d{1,2}):(\d{2})(:00)?", text)
	if clock:
		return cint(clock[1]) * 60 + cint(clock[2])
	parts = re.fullmatch(r"(?:(\d+(?:\.\d+)?)h(?:ours?|rs?)?)?(?:(\d+)(?:m(?:in(?:ute)?s?)?)?)?", text)
	if not text or not parts:
		return None
	return round(flt(parts[1]) * 60) + cint(parts[2])


def problem(sheet, row, text):
	return {"sheet": sheet, "row": row, "text": text}


# Checking


def check(found, problems=None):
	"""What the file would change. Returns {rows, problems, notes, plan}."""
	return Check(found, problems or []).run()


class Check:
	def __init__(self, found, problems):
		self.found = found
		self.problems = problems
		self.notes = []
		self.rows = []
		self.plan = {"item_groups": [], "addon_groups": [], "dishes": [], "combos": []}

	def wrong(self, sheet, row, text):
		self.problems.append(problem(sheet, row, text))

	def run(self):
		if not menu.price_list():
			frappe.throw(_("Choose a Price List in the POS Profile first, so prices have a place to go."))
		self.stations = {name.lower(): name for name in frappe.get_all("Resto Kitchen Station", pluck="name")}
		self.item_groups = {
			row.name.lower(): row for row in frappe.get_all("Item Group", fields=["name", "is_group"])
		}
		self.sold = {name.lower() for name in menu.item_groups()}
		self.saved_groups = {name.lower(): group for name, group in choices.addon_groups().items()}
		combos = self.gather(self.found["Combos"], "Combos", "combo")
		addon_groups = self.gather(self.found["Add-ons"], "Add-ons", "group")
		self.load_items(combos)
		self.file_groups = {name.lower(): name for name in addon_groups}
		self.in_file = {}
		self.check_dishes()
		self.check_addons(addon_groups)
		self.check_combos(combos)
		self.problems.sort(key=lambda row: (list(COLUMNS).index(row["sheet"]), row["row"]))
		if self.plan["item_groups"]:
			self.notes.append(_("New Item Groups: {0}.").format(", ".join(self.plan["item_groups"])))
		return {"rows": self.rows, "problems": self.problems, "notes": self.notes, "plan": self.plan}

	def gather(self, rows, sheet, field):
		"""{name: rows}. A row without a name belongs to the one above it, as in ERPNext's own import."""
		result, spelling, current = {}, {}, None
		for row in rows:
			name = cstr(row.get(field))
			if name:
				current = spelling.setdefault(name.lower(), name)
			if not current:
				self.wrong(sheet, row["row"], _("{0} is missing.").format(COLUMNS[sheet][field][0]))
				continue
			result.setdefault(current, []).append(row)
		return result

	def load_items(self, combos):
		"""Every Item the file talks about, found by code or else by name."""
		words = {cstr(row.get(field)) for row in self.found["Menu"] for field in ("code", "name")}
		words |= {cstr(row.get("dish")) for row in self.found["Combos"]} | set(combos)
		words |= {cstr(row.get("item")) for row in self.found["Add-ons"]}
		words.discard("")
		fields = ["name", "item_name", "item_group", "disabled", "is_sales_item", "has_variants", "is_stock_item", "image", "standard_rate"]
		items = []
		if words:
			items = frappe.get_all(
				"Item", or_filters={"name": ["in", list(words)], "item_name": ["in", list(words)]}, fields=fields
			)
		self.by_code = {item.name.lower(): item for item in items}
		self.by_name = {}
		for item in items:
			self.by_name.setdefault(cstr(item.item_name).lower(), []).append(item)
		codes = [item.name for item in items]
		self.prices = menu.list_prices(codes)
		self.extras = {
			row.name: row
			for row in frappe.get_all(
				"Resto Menu Item",
				{"name": ["in", codes or [""]]},
				["name", "menu_name", "station", "cook_time", "online_price", "description", "is_combo", "image", "price"],
			)
		}
		for item in items:
			# Without an Item Price the menu falls back to these.
			fallback = flt(self.extras.get(item.name, {}).get("price")) or flt(item.standard_rate)
			if fallback:
				self.prices.setdefault(item.name, fallback)
		self.linked = choices.dish_groups(codes)
		self.slots = choices.combo_slots(codes)

	def find(self, code, name):
		"""The Item a row means. Without a code the name has to be enough."""
		if code:
			return self.by_code.get(code.lower())
		return self.find_word(name)

	def find_word(self, word):
		word = word.lower()
		if word in self.by_code:
			return self.by_code[word]
		same = [item for item in self.by_name.get(word, []) if not item.disabled]
		return same[0] if len(same) == 1 else None

	def check_group(self, sheet, row, name):
		"""The Item Group as ERPNext spells it. A new one is planned."""
		if not self.fits(sheet, row, name, "Item Group"):
			return None
		known = self.item_groups.get(name.lower())
		if not known:
			known = frappe._dict(name=name, is_group=0)
			self.item_groups[name.lower()] = known
			self.plan["item_groups"].append(name)
			if not limited():
				self.sold.add(name.lower())
		if known.name.lower() not in self.sold and known.name not in self.plan["item_groups"]:
			self.sold.add(known.name.lower())
			self.notes.append(
				_("{0} is not among the Item Groups of your POS Profile, so its dishes stay hidden until you add it there.").format(
					known.name
				)
			)
		return known.name

	def fits(self, sheet, row, text, label):
		if len(text) > 140:
			self.wrong(sheet, row, _("{0} is longer than 140 letters.").format(label))
		elif "<" in text or ">" in text:
			self.wrong(sheet, row, _("{0} cannot contain < or >.").format(label))
		else:
			return True
		return False

	def base(self, sheet, row, item, name, code):
		"""The parts that a dish and a combo have in common, with only what differs from ERPNext."""
		number = row["row"]
		change, words = {}, []
		if not name and not item:
			self.wrong(sheet, number, _("{0} is missing.").format("Item Name"))
		for text, label in ((name, "Item Name"), (code, "Item Code")):
			if text:
				self.fits(sheet, number, text, label)
		if item and item.has_variants:
			self.wrong(sheet, number, _("{0} is a template. Use its variants.").format(item.name))
		if item and item.disabled:
			change["disabled"] = 0
			words.append(_("switched on again"))
		if item and not item.is_sales_item:
			change["is_sales_item"] = 1
			words.append(_("Allow Sales on"))
		extra = self.extras.get(item.name) if item else None
		shown = item and ((extra and extra.menu_name) or item.item_name)
		if name and name != shown:
			change["item_name"] = name
			if item:
				words.append(_("name was {0}").format(shown))
		group = cstr(row.get("group"))
		if group:
			group = self.check_group(sheet, number, group)
			if group and (not item or group != item.item_group):
				change["item_group"] = group
				if item:
					words.append(_("group was {0}").format(item.item_group))
		elif not item:
			self.wrong(sheet, number, _("{0} is missing.").format("Item Group"))
		price, old = row.get("price"), self.prices.get(item.name) if item else None
		if price == CLEAR or (price is None and not item):
			if price == CLEAR or not any((known["sheet"], known["row"]) == (sheet, number) for known in self.problems):
				self.wrong(sheet, number, _("{0} is missing.").format(COLUMNS[sheet]["price"][0]))
		elif price is not None and flt(price, 2) != old:
			change["price"] = flt(price, 2)
			if item:
				words.append(_("price was {0}").format(f"{old:g}") if old is not None else _("price added"))
		online = row.get("online_price")
		if online is not None:
			online = 0 if online == CLEAR else flt(online, 2)
			if online != flt(extra and extra.online_price):
				change["online_price"] = online
				words.append(_("online price"))
		return change, words, group or (item and item.item_group), price if price is not None else old

	def add(self, sheet, row, name, group, price, new, words, changed):
		self.rows.append(
			{
				"sheet": sheet,
				"row": row,
				"name": name,
				"group": group,
				"price": price,
				"action": "New" if new else "Update" if changed else "Same",
				"changes": ", ".join(words) if changed and not new else "",
			}
		)

	def check_dishes(self):
		seen = {}
		for row in self.found["Menu"]:
			number = row["row"]
			code, name = cstr(row.get("code")), cstr(row.get("name"))
			item = self.find(code, name)
			if not item and not code and len(self.by_name.get(name.lower(), [])) > 1:
				self.wrong("Menu", number, _("Several Items are named {0}. Write the Item Code.").format(name))
				continue
			key = (item.name if item else code or name).lower()
			if key and key in seen:
				self.wrong("Menu", number, _("{0} is already on row {1}.").format(name or code, seen[key]))
				continue
			seen[key] = number
			change, words, group, price = self.base("Menu", row, item, name, code)
			extra = (item and self.extras.get(item.name)) or frappe._dict()
			if extra.is_combo:
				self.wrong("Menu", number, _("{0} is a combo. Put it on the Combos sheet.").format(name or code))
			station = cstr(row.get("station"))
			if station:
				wanted = None if station == CLEAR else self.stations.get(station.lower())
				if station != CLEAR and not wanted:
					self.wrong(
						"Menu",
						number,
						_("There is no Kitchen Station {0}. Yours are: {1}.").format(
							station, ", ".join(self.stations.values()) or _("none yet")
						),
					)
				elif wanted != (extra.station or None):
					change["station"] = wanted
					words.append(_("kitchen station"))
			if row.get("cook_time") is not None:
				time = 0 if row["cook_time"] == CLEAR else minutes_of(row["cook_time"])
				if time is None or not 0 <= time <= menu.MAX_COOK_MINUTES:
					self.wrong("Menu", number, _("Write the Cooking Time as 2h, 1h 30m or 45 for minutes, up to 48h."))
				elif time * 60 != cint(extra.cook_time):
					change["cook_time"] = time * 60
					words.append(_("cooking time"))
			if row.get("description"):
				text = "" if row["description"] == CLEAR else cstr(row["description"])[:500]
				if text != cstr(extra.description):
					change["description"] = text
					words.append(_("description"))
			if row.get("image"):
				self.check_image(row, item, extra, change, words)
			if row.get("addons"):
				self.check_links(row, item, change, words)
			entry = {
				"item": item.name if item else None,
				"code": code,
				"name": name or (item and item.item_name),
				"row": number,
				"change": change,
			}
			for word in filter(None, (code, name, item and item.name)):
				self.in_file.setdefault(word.lower(), entry)
			if change or not item:
				self.plan["dishes"].append(entry)
			self.add("Menu", number, entry["name"] or code, group, price, not item, words, change)

	def check_image(self, row, item, extra, change, words):
		link = cstr(row["image"])
		if link != CLEAR and not link.startswith(("https://", "http://", "/files/")):
			self.wrong("Menu", row["row"], _("Image must be a link that starts with https:// or /files/."))
			return
		link = "" if link == CLEAR else link
		if link != cstr(extra.image or (item and item.image)):
			change["image"] = link
			words.append(_("image"))

	def check_links(self, row, item, change, words):
		wanted = []
		for name in [] if row["addons"] == CLEAR else cstr(row["addons"]).replace(";", ",").split(","):
			name = name.strip()
			if not name:
				continue
			saved = self.saved_groups.get(name.lower())
			known = saved["name"] if saved else self.file_groups.get(name.lower())
			if not known:
				self.wrong("Menu", row["row"], _("There is no Add-on Group {0}. Add it on the Add-ons sheet.").format(name))
			elif known not in wanted:
				wanted.append(known)
		if wanted != (self.linked.get(item.name, []) if item else []):
			change["addon_groups"] = wanted
			words.append(_("add-on groups"))

	def check_addons(self, groups):
		for name, rows in groups.items():
			first = rows[0]["row"]
			self.fits("Add-ons", first, name, "Add-on Group")
			saved = self.saved_groups.get(name.lower())
			old = {row.addon_name.lower(): row for row in saved["addons"]} if saved else {}
			least = next((row["least"] for row in rows if row.get("least") is not None), saved["min"] if saved else 0)
			most = next((row["most"] for row in rows if row.get("most") is not None), saved["max"] if saved else 0)
			least, most = (0 if value == CLEAR else cint(value) for value in (least, most))
			if most and least > most:
				self.wrong("Add-ons", first, _("{0}: the least number of choices is higher than the most.").format(name))
			addons, seen = [], set()
			for row in rows:
				text = cstr(row.get("name"))
				if not text:
					self.wrong("Add-ons", row["row"], _("{0} is missing.").format("Add-on"))
					continue
				self.fits("Add-ons", row["row"], text, "Add-on")
				if text.lower() in seen:
					self.wrong("Add-ons", row["row"], _("{0} is listed twice in {1}.").format(text, name))
				seen.add(text.lower())
				before = old.get(text.lower()) or frappe._dict(price=0, online_price=0, item=None, qty=0, available=1)
				item, qty = before.item, before.qty
				if row.get("item"):
					item = None if row["item"] == CLEAR else self.find_word(cstr(row["item"]))
					if not item and row["item"] != CLEAR:
						self.wrong("Add-ons", row["row"], _("There is no Item {0} to take from stock.").format(row["item"]))
					item = item.name if item else None
				if row.get("qty") is not None:
					qty = 0 if row["qty"] == CLEAR else flt(row["qty"])
				if item and flt(qty) <= 0:
					self.wrong("Add-ons", row["row"], _("Write the Stock Qty that one {0} uses.").format(text))
				addons.append(
					{
						"addon_name": text,
						"price": pick(row, "price", before.price),
						"online_price": pick(row, "online_price", before.online_price),
						"item": item,
						"qty": flt(qty) if item else 0,
						"available": cint(before.available),
					}
				)
			gone = [row.addon_name for key, row in old.items() if key not in seen]
			same = saved and (saved["min"], saved["max"]) == (least, most) and addons == [
				{
					"addon_name": row.addon_name,
					"price": flt(row.price),
					"online_price": flt(row.online_price),
					"item": row.item or None,
					"qty": flt(row.qty) if row.item else 0,
					"available": cint(row.available),
				}
				for row in saved["addons"]
			]
			words = [_("{0} add-ons").format(len(addons))]
			if gone:
				words.append(_("removes {0}").format(", ".join(gone)))
			if not same:
				self.plan["addon_groups"].append(
					{"name": saved["name"] if saved else name, "new": not saved, "row": first, "least": least, "most": most, "addons": addons}
				)
			self.add("Add-ons", first, name, _("{0} add-ons").format(len(addons)), None, not saved, words, not same)

	def check_combos(self, combos):
		names = {name.lower() for name in combos}
		for name, rows in combos.items():
			first = {**rows[0]}
			for field in ("group", "price", "online_price"):
				first[field] = next((row[field] for row in rows if row.get(field) is not None), None)
			number = first["row"]
			if name.lower() in self.in_file:
				self.wrong("Combos", number, _("{0} is also on the Menu sheet. Keep it only here.").format(name))
			item = self.find_word(name)
			change, words, group, price = self.base("Combos", first, item, name if not item else "", "")
			parts, seen = [], set()
			for row in rows:
				slot, dish = cstr(row.get("slot")), cstr(row.get("dish"))
				for field, text in (("slot", slot), ("dish", dish)):
					if not text:
						self.wrong("Combos", row["row"], _("{0} is missing.").format(COLUMNS["Combos"][field][0]))
				if not slot or not dish:
					continue
				ref = self.part(dish, row["row"], names)
				if not ref:
					continue
				if (slot.lower(), ref.lower()) in seen:
					self.wrong("Combos", row["row"], _("{0} is listed twice for {1}.").format(dish, slot))
				seen.add((slot.lower(), ref.lower()))
				qty = 1 if row.get("qty") in (None, CLEAR) else flt(row["qty"])
				if qty != cint(qty) or qty < 1:
					self.wrong("Combos", row["row"], _("Qty must be a whole number, 1 or more."))
				parts.append({"slot": slot, "dish": ref, "qty": cint(qty), "extra_price": pick(row, "extra", 0)})
			saved = [
				{"slot": slot["slot"], "dish": choice.dish, "qty": cint(choice.qty) or 1, "extra_price": flt(choice.extra_price)}
				for slot in (self.slots.get(item.name, []) if item else [])
				for choice in slot["choices"]
			]
			slot_order = {}
			for part in parts:
				slot_order.setdefault(part["slot"].lower(), len(slot_order))
			parts.sort(key=lambda part: slot_order[part["slot"].lower()])
			if parts != saved:
				change["combo_items"] = parts
				words.append(_("dishes in the combo"))
			if change or not item:
				self.plan["combos"].append(
					{"item": item.name if item else None, "code": "", "name": name, "row": number, "change": change}
				)
			self.add("Combos", number, name, group, price, not item, words, change)

	def part(self, dish, row, combos):
		"""The Item code of a dish in a combo, or the word that will find it once the Menu sheet is saved."""
		if dish.lower() in combos:
			self.wrong("Combos", row, _("{0} is a combo. A combo cannot contain another combo.").format(dish))
			return None
		entry = self.in_file.get(dish.lower())
		if entry:
			return entry["item"] or entry["code"] or entry["name"]
		item = self.find_word(dish)
		if not item or item.disabled:
			self.wrong("Combos", row, _("There is no dish {0}. Add it on the Menu sheet.").format(dish))
			return None
		if self.extras.get(item.name, {}).get("is_combo"):
			self.wrong("Combos", row, _("{0} is a combo. A combo cannot contain another combo.").format(dish))
			return None
		return item.name


def pick(row, field, before):
	value = row.get(field)
	return flt(before) if value is None else 0 if value == CLEAR else flt(value, 2)


def limited():
	"""Whether the POS Profile lists the Item Groups it sells."""
	return bool(profile().item_groups)


# Writing


def apply(plan, step=None):
	"""Write a plan from `check`. A row that ERPNext refuses is reported, the others are kept."""
	return Writer(plan, step).run()


class Writer:
	def __init__(self, plan, step=None):
		self.plan = plan
		self.step = step or (lambda done, total: None)
		self.items = {}  # what the file calls a dish: its Item code
		self.created = []  # (doctype, name)
		self.failed = []
		self.saved = 0

	def run(self):
		plan = self.plan
		work = [
			*(("Menu", self.item_group, name) for name in plan["item_groups"]),
			*(("Menu", self.item, row) for row in plan["dishes"]),
			*(("Add-ons", self.addon_group, row) for row in plan["addon_groups"]),
			*(("Menu", self.extras, row) for row in plan["dishes"]),
			*(("Combos", self.combo, row) for row in plan["combos"]),
		]
		with quiet("menu"):
			for done, (sheet, write, row) in enumerate(work):
				self.one(sheet, write, row)
				if done % 10 == 0:
					self.step(done, len(work))
		return {"saved": self.saved, "failed": self.failed, "created": self.created, "items": self.items}

	def one(self, sheet, write, row):
		frappe.db.savepoint("resto_row")
		made, told = len(self.created), len(frappe.local.message_log)
		try:
			if write(row):
				self.saved += 1
			commit()
		except Exception as error:
			frappe.db.rollback(save_point="resto_row")
			del self.created[made:]
			name = row if isinstance(row, str) else row["name"]
			text = frappe.utils.strip_html(cstr(error)) or type(error).__name__
			self.failed.append({"sheet": sheet, "row": 0 if isinstance(row, str) else row["row"], "text": f"{name}: {text}"[:300]})
			if not isinstance(row, str):
				row["failed"] = True
		finally:
			del frappe.local.message_log[told:]

	def insert(self, doctype, values, name=None):
		doc = frappe.get_doc({"doctype": doctype, **values})
		doc.insert(ignore_permissions=True, set_name=name)
		self.created.append((doctype, doc.name))
		return doc

	def item_group(self, name):
		self.insert("Item Group", {"item_group_name": name, "parent_item_group": group_parent()})

	def item(self, row):
		change = row["change"]
		values = {
			field: change[field]
			for field in ("item_name", "item_group", "disabled", "is_sales_item", "image")
			if field in change
		}
		if not row["item"]:
			code = row["code"]
			if not code and frappe.db.get_default("item_naming_by") != "Naming Series":
				code = row["name"]
			item = self.insert(
				"Item",
				{
					"item_code": code or row["name"],
					"stock_uom": frappe.db.get_single_value("Stock Settings", "stock_uom") or "Nos",
					"is_stock_item": 0,
					"is_sales_item": 1,
					**values,
				},
				name=code or None,
			)
			row["item"] = item.name
		elif values:
			item = frappe.get_doc("Item", row["item"])
			item.update(values)
			item.save(ignore_permissions=True)
		for word in (row["code"], row["name"], row["item"]):
			if word:
				self.items.setdefault(word.lower(), row["item"])
		if "price" in change:
			self.price(row["item"], change["price"])
		return True

	def price(self, item, price):
		"""Change the price that counts today, or add one."""
		source = menu.price_list()
		known = frappe.db.sql(
			f"""select p.name from `tabItem Price` p join `tabItem` i on i.name = p.item_code
			where p.item_code = %(item)s and p.price_list = %(price_list)s and {menu.PRICE_NOW}
			order by {menu.PRICE_ORDER}""",
			{"item": item, "price_list": source, "today": frappe.utils.nowdate()},
		)
		if known:
			doc = frappe.get_doc("Item Price", known[-1][0])
			doc.price_list_rate = price
			doc.save(ignore_permissions=True)
		else:
			self.insert("Item Price", {"item_code": item, "price_list": source, "price_list_rate": price})

	def addon_group(self, row):
		values = {"min_select": row["least"], "max_select": row["most"]}
		if row["new"]:
			self.insert("Resto Add-on Group", {"group_name": row["name"], **values, "addons": row["addons"]})
			return True
		doc = frappe.get_doc("Resto Add-on Group", row["name"])
		doc.update(values)
		# Rows keep their id, so an order screen that is open still finds the add-on it shows.
		old = {addon.addon_name.lower(): addon for addon in doc.addons}
		doc.addons = []
		for addon in row["addons"]:
			kept = old.get(addon["addon_name"].lower())
			doc.append("addons", {**(kept.as_dict() if kept else {}), **addon})
		doc.save(ignore_permissions=True)
		return True

	def extras(self, row):
		"""What ERPNext's Item has no place for. A dish without any of it needs no Resto Menu Item."""
		if row.get("failed"):
			return
		change = row["change"]
		known = frappe.db.exists("Resto Menu Item", row["item"])
		values = {field: change[field] for field in ("station", "cook_time", "online_price", "description") if field in change}
		if known and "item_name" in change:
			values["menu_name"] = change["item_name"]
		if known and "image" in change:
			values["image"] = change["image"]
		if "addon_groups" in change:
			values["addon_groups"] = [{"addon_group": name} for name in change["addon_groups"]]
		if values:
			self.menu_item(row["item"], values, known)

	def menu_item(self, item, values, known):
		if known:
			doc = frappe.get_doc("Resto Menu Item", item)
			for table in ("addon_groups", "combo_items"):
				if table in values:
					doc.set(table, [])
			doc.update(values)
			doc.save(ignore_permissions=True)
		else:
			self.insert("Resto Menu Item", {"item": item, "sort_order": menu.LAST, **values})

	def combo(self, row):
		self.item(row)
		change = row["change"]
		values = {"is_combo": 1, **{field: change[field] for field in ("online_price",) if field in change}}
		if "combo_items" in change:
			values["combo_items"] = [
				{**part, "dish": self.items.get(part["dish"].lower(), part["dish"])} for part in change["combo_items"]
			]
		self.menu_item(row["item"], values, frappe.db.exists("Resto Menu Item", row["item"]))
		return True


def group_parent():
	"""New Item Groups go below the first group of the POS Profile that can hold others."""
	for row in profile().item_groups:
		if frappe.db.get_value("Item Group", row.item_group, "is_group"):
			return row.item_group
	return frappe.db.get_value("Item Group", {"is_group": 1, "parent_item_group": ["in", ("", None)]})
