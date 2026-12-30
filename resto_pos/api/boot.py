import frappe
from frappe.utils import add_to_date, cint, flt

from resto_pos import billing, choices, menu, orders, pin, stock
from resto_pos.permissions import MANAGER, can, capabilities, discounts_off
from resto_pos.utils import api, menu_revision, notify, now_datetime, revision, settings

READY_MINUTES = 15


def boot_data():
	"""What the app needs once, when it opens."""
	conf = settings()
	user = frappe.get_cached_doc("User", frappe.session.user)
	data = {
		"revision": revision(),
		"user": {"name": user.name, "full_name": user.full_name, "image": user.user_image},
		"capabilities": capabilities(),
		"discounts_off": discounts_off(),
		"desk": user.user_type == "System User",
		"site": frappe.local.site,
		"socketio_port": frappe.conf.socketio_port or 9000,
		"developer_mode": cint(frappe.conf.developer_mode),
		"ready": bool(conf.pos_profile),
		"is_manager": MANAGER in frappe.get_roles(),
		"restaurant_name": conf.restaurant_name,
		"warn_minutes": cint(conf.warn_minutes) or 10,
		"late_minutes": cint(conf.late_minutes) or 20,
		"reservation_minutes": cint(conf.reservation_minutes) or 90,
		"max_cashier_discount": flt(conf.max_cashier_discount),
		"require_shift": cint(conf.require_shift),
		"shift_open": bool(billing.open_shift_name()),
		"require_guest_details": cint(conf.require_guest_details),
		"delivery_charge": flt(conf.delivery_charge),
		"day_ends_at": cint(conf.day_ends_at),
		"cash_notes": sorted(
			{flt(note) for note in (conf.cash_notes or "").replace(";", ",").split(",") if flt(note) > 0}, reverse=True
		),
		# Enough to work out a bill while the server cannot be reached.
		"service_charge_percent": flt(conf.service_charge_percent),
		"round_total_to": billing.rounding_step(),
		"taxes": [],
		"receipt_logo": conf.receipt_logo,
		"receipt_header": conf.receipt_header,
		"receipt_footer": conf.receipt_footer,
		"quick_notes": [note.strip() for note in (conf.quick_notes or "").splitlines() if note.strip()],
		"floors": frappe.get_all("Resto Floor", pluck="name", order_by="sort_order asc, name asc"),
		"pin_device": bool(pin.known_device()),
		"stations": frappe.get_all(
			"Resto Kitchen Station", fields=["name", "warn_minutes", "late_minutes"], order_by="name asc"
		),
		"channels": frappe.get_all(
			"Resto Online Channel", filters={"disabled": 0}, pluck="name", order_by="name asc"
		),
		"payment_modes": [],
		"print_receipt": 0,
		"hide_images": 0,
		"hide_unavailable": 0,
		"currency": {},
	}
	if conf.pos_profile:
		pos = frappe.get_cached_doc("POS Profile", conf.pos_profile)
		data["payment_modes"] = [
			{
				"mode": row.mode_of_payment,
				"type": frappe.get_cached_value("Mode of Payment", row.mode_of_payment, "type"),
				"default": cint(row.default),
			}
			for row in pos.payments
		]
		data.update(
			{
				"print_receipt": cint(pos.print_receipt_on_order_complete),
				"hide_images": cint(pos.hide_images),
				"hide_unavailable": cint(pos.hide_unavailable_items),
			}
		)
		data["taxes"] = [
			{"label": tax.description, "rate": tax.rate, "inclusive": tax.inclusive} for tax in billing.tax_rows(pos)
		]
		code = frappe.get_cached_value("Company", pos.company, "default_currency")
		currency = frappe.get_cached_doc("Currency", code)
		data["currency"] = {
			"code": code,
			"symbol": currency.symbol or code,
			"on_right": cint(currency.symbol_on_right),
		}
	return data


@api("view_floor")
def get_menu():
	"""The menu with prices and how many portions the stock still covers."""
	# Read before the menu, so a change made meanwhile is noticed.
	read_at = menu_revision()
	linked, groups, slots = choices.dish_groups(), choices.addon_groups(), choices.combo_slots()
	inside = {choice.dish for combo in slots.values() for slot in combo for choice in slot["choices"]}
	found = menu.rows()
	dishes = [dish for dish in found if dish.on_menu or dish["item"] in inside]
	tabs = menu.tabs({dish.group for dish in dishes if dish.on_menu})
	shown = {tab["name"] for tab in tabs}
	sold = set(menu.item_groups())
	unpriced = sum(1 for dish in found if not dish.on_menu and dish.group in sold)
	portions = stock.portions_left() if settings().pos_profile else {}
	for dish in dishes:
		# Still sent, because a combo may contain it.
		dish.hidden = int(not dish.pop("on_menu") or dish.group not in shown)
		dish.pop("disabled")
		dish.portions = portions.get(dish["item"])
		dish.groups = [name for name in linked.get(dish["item"], []) if name in groups]
	by_item = {dish["item"]: dish for dish in dishes}
	for dish in dishes:
		dish.slots = slots.get(dish["item"], []) if dish.is_combo else []
		if dish.is_combo:
			fill_combo(dish, by_item)
	for group in groups.values():
		for addon in group["addons"]:
			left = portions.get(addon.pop("item"))
			qty = flt(addon.pop("qty"))
			addon.portions = int(left / qty) if left is not None and qty else None
	return {
		"tabs": tabs,
		"dishes": dishes,
		"addon_groups": groups,
		"policy": settings().stock_policy,
		"unpriced": unpriced,
		"price_list": menu.price_list(),
		"revision": read_at,
	}


def fill_combo(combo, by_item):
	"""Leave out dishes that are no longer sold, and work out how many combos can still be made."""
	left = []
	for slot in combo.slots:
		slot["choices"] = [choice for choice in slot["choices"] if choice.dish in by_item]
		sellable = [choice for choice in slot["choices"] if by_item[choice.dish].available]
		if not sellable:
			combo.available = 0
			continue
		counts = [by_item[choice.dish].portions for choice in sellable]
		if None not in counts:
			left.append(max(count // max(1, cint(choice.qty)) for count, choice in zip(counts, sellable, strict=True)))
	combo.portions = min(left) if left else None


@api("toggle_availability", write=True)
def set_addon_available(addon, available):
	frappe.db.set_value("Resto Add-on", addon, "available", cint(available))
	notify("menu")


@api("toggle_availability", write=True)
def set_available(item, available):
	menu.set_available(item, available)
	notify("menu")


@api("edit_settings", write=True)
def set_cook_time(item, minutes):
	menu.set_cook_time(item, cint(minutes))
	notify("menu")


@frappe.whitelist(methods=["GET", "POST"])
def pulse():
	"""A tiny check used when live updates are not reachable."""
	if not capabilities():
		raise frappe.PermissionError
	return {
		"user": frappe.session.user,
		"revision": revision(),
		"menu": menu_revision(),
		"shift": bool(billing.open_shift_name()),
		"now": str(now_datetime()),
		"ready": ready_tickets() if can("ready_alert") else [],
		"rejected": rejected_orders() if can("take_order") else [],
	}


def rejected_orders():
	"""What the kitchen turned down on open orders, until someone confirms that the guest knows."""
	return frappe.db.sql(
		"""select name as `order`, token, table_no, party, order_type, alert from `tabResto Order`
		where status in %s and coalesce(alert, '') != '' order by modified""",
		[orders.OPEN],
		as_dict=True,
	)


def ready_tickets():
	"""Food that became ready in the last minutes and is still waiting to be carried out."""
	rows = frappe.db.sql(
		"""select k.name as ticket, k.ready_at, k.resto_order as `order`, k.token, k.table_no, k.party, k.station,
			k.order_type, (select sum(i.qty) from `tabResto KOT Item` i where i.parent = k.name and i.cancelled = 0) as dishes
		from `tabResto KOT` k
		where k.status = 'Ready' and k.kot_type = 'New' and k.ready_at > %s order by k.ready_at""",
		add_to_date(now_datetime(), minutes=-READY_MINUTES, as_datetime=True),
		as_dict=True,
	)
	for row in rows:
		# Food that went back to the cook and is ready again is news.
		row.key = f"{row.ticket} {row.pop('ready_at'):%H%M%S}"
	return rows
