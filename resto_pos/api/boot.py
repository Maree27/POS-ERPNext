import frappe
from frappe.utils import cint, flt

from resto_pos import stock
from resto_pos.permissions import MANAGER, capabilities
from resto_pos.utils import api, notify, now_datetime, revision, settings


def boot_data():
	"""What the app needs once, when it opens."""
	conf = settings()
	user = frappe.get_cached_doc("User", frappe.session.user)
	data = {
		"user": {"name": user.name, "full_name": user.full_name, "image": user.user_image},
		"capabilities": capabilities(),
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
		"receipt_header": conf.receipt_header,
		"receipt_footer": conf.receipt_footer,
		"quick_notes": [note.strip() for note in (conf.quick_notes or "").splitlines() if note.strip()],
		"floors": frappe.get_all("Resto Floor", pluck="name", order_by="sort_order asc, name asc"),
		"stations": frappe.get_all(
			"Resto Kitchen Station", fields=["name", "warn_minutes", "late_minutes"], order_by="name asc"
		),
		"channels": frappe.get_all(
			"Resto Online Channel", filters={"disabled": 0}, pluck="name", order_by="name asc"
		),
		"payment_modes": [],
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
	courses = frappe.get_all(
		"Resto Menu Course", fields=["name", "color"], order_by="sort_order asc, name asc"
	)
	dishes = frappe.db.sql(
		"""select m.item, m.menu_name as name, m.course, m.station, m.price, m.online_price, m.available,
			m.description, coalesce(nullif(m.image, ''), i.image) as image
		from `tabResto Menu Item` m join `tabItem` i on i.name = m.item
		where i.disabled = 0
		order by m.sort_order, m.menu_name""",
		as_dict=True,
	)
	portions = stock.portions_left() if settings().pos_profile else {}
	for dish in dishes:
		dish.portions = portions.get(dish["item"])
	return {"courses": courses, "dishes": dishes, "policy": settings().stock_policy}


@api("toggle_availability", write=True)
def set_available(item, available):
	frappe.db.set_value("Resto Menu Item", item, "available", cint(available))
	notify("menu")


@frappe.whitelist(methods=["GET", "POST"])
def pulse():
	"""A tiny check used when live updates are not reachable."""
	if not capabilities():
		raise frappe.PermissionError
	return {"revision": revision(), "now": str(now_datetime())}
