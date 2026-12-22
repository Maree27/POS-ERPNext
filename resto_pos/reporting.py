"""Figures behind the report screen and the ERPNext reports. Both read the same queries."""

import frappe
from frappe import _
from frappe.utils import cint, date_diff, flt, getdate

from resto_pos.choices import unpack

MAX_DAYS = 366


def period(filters):
	start, end = getdate(filters.get("from_date")), getdate(filters.get("to_date"))
	if end < start:
		frappe.throw(_("The end date is before the start date."))
	if date_diff(end, start) > MAX_DAYS:
		frappe.throw(_("Choose at most one year."))
	return {"start": start, "end": end}


def column(name, label, kind="Data", width=130, options=None, total=True):
	return {
		"fieldname": name,
		"label": label,
		"fieldtype": kind,
		"width": width,
		"options": options,
		"disable_total": int(not total),
	}


def rows(query, values):
	return frappe.db.sql(query, values, as_dict=True)


def daily_sales(values):
	sales = rows(
		"""
		select business_date, count(*) as bills, count(distinct resto_order) as orders,
			sum(subtotal) as gross, sum(discount) as discount, sum(service_charge) as service_charge,
			sum(tax) as tax, sum(total) as total,
			sum(if(order_type = 'Dine In', total, 0)) as dine_in,
			sum(if(order_type = 'Take Away', total, 0)) as take_away,
			sum(if(order_type = 'Online', total, 0)) as online,
			avg(total) as average
		from `tabResto Bill`
		where status = 'Paid' and business_date between %(start)s and %(end)s
		group by business_date order by business_date""",
		values,
	)
	refunds = dict(
		frappe.db.sql(
			"""select business_date, sum(total) from `tabResto Bill` where status = 'Refunded'
			and business_date between %(start)s and %(end)s group by business_date""",
			values,
		)
	)
	days = {row.business_date: row for row in sales}
	for day, amount in refunds.items():
		days.setdefault(day, frappe._dict(business_date=day)).refunded = flt(amount)
	return [
		column("business_date", _("Date"), "Date", 110),
		column("orders", _("Orders"), "Int", 80),
		column("bills", _("Bills"), "Int", 80),
		column("gross", _("Dish Sales"), "Currency"),
		column("discount", _("Discount"), "Currency", 110),
		column("service_charge", _("Service Charge"), "Currency"),
		column("tax", _("Tax"), "Currency", 110),
		column("total", _("Total Sales"), "Currency"),
		column("dine_in", _("Dine In"), "Currency"),
		column("take_away", _("Take Away"), "Currency"),
		column("online", _("Online"), "Currency"),
		column("average", _("Average Bill"), "Currency", total=False),
		column("refunded", _("Refunded"), "Currency"),
	], sorted(days.values(), key=lambda row: row.business_date)


def dish_sales(values):
	sold = rows(
		"""
		select i.item, max(i.item_name) as item_name, max(m.course) as course, sum(i.qty) as qty,
			0 as in_combos, sum(i.amount) as amount,
			100 * sum(i.amount) / nullif(sum(sum(i.amount)) over (), 0) as share
		from `tabResto Bill` b
		join `tabResto Bill Item` i on i.parent = b.name
		left join `tabResto Menu Item` m on m.name = i.item
		where b.status = 'Paid' and b.business_date between %(start)s and %(end)s
		group by i.item order by amount desc""",
		values,
	)
	by_item = {row.item: row for row in sold}
	# The money of a combo is on the combo itself. Its dishes are only counted.
	for part in rows(
		"""
		select p.item, max(p.item_name) as item_name, max(p.course) as course, sum(p.qty * i.qty / c.qty) as qty
		from `tabResto Bill` b
		join `tabResto Bill Item` i on i.parent = b.name
		join `tabResto Order Item` c on c.name = i.order_item and c.is_combo = 1
		join `tabResto Order Item` p on p.parent = c.parent and p.combo_key = c.combo_key and p.is_part = 1
		where b.status = 'Paid' and b.business_date between %(start)s and %(end)s
		group by p.item order by qty desc""",
		values,
	):
		row = by_item.get(part["item"])
		if not row:
			row = frappe._dict(part, qty=0, amount=0, share=0)
			sold.append(row)
		row.in_combos = part.qty
	return [
		column("item_name", _("Dish"), "Data", 200),
		column("course", _("Course"), "Data", 140),
		column("qty", _("Sold"), "Float", 90),
		column("in_combos", _("Sold in Combos"), "Float", 130),
		column("amount", _("Sales"), "Currency"),
		column("share", _("Share (%)"), "Percent", 100, total=False),
	], sold


def addon_sales(values):
	totals = {}
	for line in rows(
		"""
		select i.addons, sum(i.qty) as qty from `tabResto Bill` b
		join `tabResto Bill Item` i on i.parent = b.name
		where b.status = 'Paid' and b.business_date between %(start)s and %(end)s and i.addons is not null
		group by i.addons""",
		values,
	):
		for addon in unpack(line.addons):
			row = totals.setdefault(addon["name"], frappe._dict(addon=addon["name"], qty=0, amount=0))
			count = cint(addon["count"]) * flt(line.qty)
			row.qty += count
			row.amount += count * flt(addon["price"])
	return [
		column("addon", _("Add-on"), "Data", 200),
		column("qty", _("Sold"), "Float", 90),
		column("amount", _("Sales"), "Currency"),
	], sorted(totals.values(), key=lambda row: (-row.amount, -row.qty))


def payment_modes(values):
	return [
		column("mode", _("Mode of Payment"), "Data", 180),
		column("payments", _("Payments"), "Int", 100),
		column("amount", _("Received"), "Currency"),
		column("refunded", _("Refunded"), "Currency"),
		column("net", _("Net"), "Currency"),
	], rows(
		"""
		select p.mode_of_payment as mode, count(*) as payments, sum(p.amount) as amount,
			sum(if(b.status = 'Refunded', p.amount, 0)) as refunded,
			sum(if(b.status = 'Refunded', 0, p.amount)) as net
		from `tabResto Bill` b
		join `tabResto Bill Payment` p on p.parent = b.name
		where b.status != 'Unpaid' and b.business_date between %(start)s and %(end)s
		group by p.mode_of_payment order by amount desc""",
		values,
	)


def staff_sales(values):
	return [
		column("full_name", _("Captain"), "Data", 200),
		column("orders", _("Orders"), "Int", 90),
		column("guests", _("Guests"), "Int", 90),
		column("total", _("Sales"), "Currency"),
		column("average", _("Per Order"), "Currency", total=False),
	], rows(
		"""
		select s.captain, max(u.full_name) as full_name, count(*) as orders, sum(s.guests) as guests,
			sum(s.total) as total, avg(s.total) as average
		from (
			select o.name, o.captain, o.guests, sum(b.total) as total
			from `tabResto Bill` b join `tabResto Order` o on o.name = b.resto_order
			where b.status = 'Paid' and b.business_date between %(start)s and %(end)s
			group by o.name, o.captain, o.guests
		) s
		left join `tabUser` u on u.name = s.captain
		group by s.captain order by total desc""",
		values,
	)


def kitchen_speed(values):
	return [
		column("station", _("Station"), "Data", 160),
		column("tickets", _("Tickets"), "Int", 90),
		column("average", _("Average Minutes"), "Float", 140, total=False),
		column("slowest", _("Slowest Minutes"), "Float", 140, total=False),
		column("on_time", _("Green"), "Int", 90),
		column("slow", _("Yellow"), "Int", 90),
		column("late", _("Red"), "Int", 90),
	], rows(
		"""
		select t.station, count(*) as tickets, avg(t.minutes) as average, max(t.minutes) as slowest,
			sum(t.minutes < t.warn) as on_time,
			sum(t.minutes >= t.warn and t.minutes < t.late) as slow,
			sum(t.minutes >= t.late) as late
		from (
			select k.station, timestampdiff(second, k.sent_at, k.ready_at) / 60 as minutes,
				coalesce(nullif(s.warn_minutes, 0), %(warn)s) as warn,
				coalesce(nullif(s.late_minutes, 0), %(late)s) as late
			from `tabResto KOT` k left join `tabResto Kitchen Station` s on s.name = k.station
			where k.kot_type = 'New' and k.ready_at is not null
			and k.sent_at >= %(start)s and k.sent_at < date_add(%(end)s, interval 1 day)
		) t group by t.station order by tickets desc""",
		{**values, **timer_defaults()},
	)


def timer_defaults():
	conf = frappe.get_cached_doc("Resto Settings")
	return {"warn": conf.warn_minutes or 10, "late": conf.late_minutes or 20}


def shift_cash(values):
	return [
		column("name", _("Shift"), "Link", 130, "Resto Shift"),
		column("full_name", _("Cashier"), "Data", 160),
		column("opened_at", _("Opened"), "Datetime", 160),
		column("closed_at", _("Closed"), "Datetime", 160),
		column("status", _("Status"), "Data", 100),
		column("opening_float", _("Opening Float"), "Currency"),
		column("expected", _("Expected"), "Currency"),
		column("counted", _("Counted"), "Currency"),
		column("difference", _("Difference"), "Currency"),
		column("approved_by", _("Approved By"), "Data", 160),
	], rows(
		"""
		select s.name, u.full_name, s.opened_at, s.closed_at, s.status, s.opening_float, s.difference,
			s.approved_by, sum(c.expected) as expected, sum(c.counted) as counted
		from `tabResto Shift` s
		left join `tabUser` u on u.name = s.cashier
		left join `tabResto Shift Count` c on c.parent = s.name
		where s.opened_at >= %(start)s and s.opened_at < date_add(%(end)s, interval 1 day)
		group by s.name order by s.opened_at desc""",
		values,
	)


def ingredient_consumption(values):
	return [
		column("item_name", _("Ingredient"), "Data", 200),
		column("qty", _("Used"), "Float", 110, total=False),
		column("uom", _("Unit"), "Data", 80),
		column("cost", _("Cost at Current Rate"), "Currency", 160),
		column("waiting", _("Not Yet Posted"), "Float", 130, total=False),
	], rows(
		"""
		select u.item, max(i.item_name) as item_name, sum(u.qty) as qty, max(i.stock_uom) as uom,
			sum(u.qty * coalesce(b.valuation_rate, 0)) as cost, sum(if(u.posted = 0, u.qty, 0)) as waiting
		from `tabResto Ingredient Usage` u
		join `tabItem` i on i.name = u.item
		left join `tabBin` b on b.item_code = u.item and b.warehouse = u.warehouse
		where u.business_date between %(start)s and %(end)s
		group by u.item having qty != 0 order by cost desc, qty desc""",
		values,
	)


REPORTS = {
	"daily_sales": daily_sales,
	"dish_sales": dish_sales,
	"addon_sales": addon_sales,
	"payment_modes": payment_modes,
	"staff_sales": staff_sales,
	"kitchen_speed": kitchen_speed,
	"shift_cash": shift_cash,
	"ingredient_consumption": ingredient_consumption,
}


def run(name, filters):
	if name not in REPORTS:
		frappe.throw(_("Unknown report."))
	return REPORTS[name](period(filters))


def script_report(name, filters):
	return run(name, frappe._dict(filters or {}))


def summary(filters):
	values = period(filters)
	head = rows(
		"""select count(*) as bills, count(distinct resto_order) as orders, coalesce(sum(total), 0) as total,
			coalesce(sum(discount), 0) as discount, coalesce(sum(tax), 0) as tax, coalesce(avg(total), 0) as average
		from `tabResto Bill` where status = 'Paid' and business_date between %(start)s and %(end)s""",
		values,
	)[0]
	head.guests = frappe.db.sql(
		"""select coalesce(sum(guests), 0) from `tabResto Order` where order_type = 'Dine In'
		and status != 'Cancelled' and business_date between %(start)s and %(end)s""",
		values,
	)[0][0]
	head.refunded = frappe.db.sql(
		"""select coalesce(sum(total), 0) from `tabResto Bill` where status = 'Refunded'
		and business_date between %(start)s and %(end)s""",
		values,
	)[0][0]
	single_day = values["start"] == values["end"]
	trend = rows(
		f"""select {"hour(paid_at)" if single_day else "business_date"} as point, sum(total) as total, count(*) as bills
		from `tabResto Bill` where status = 'Paid' and business_date between %(start)s and %(end)s
		group by point order by point""",
		values,
	)
	types = rows(
		"""select order_type, count(distinct resto_order) as orders, sum(total) as total from `tabResto Bill`
		where status = 'Paid' and business_date between %(start)s and %(end)s
		group by order_type order by total desc""",
		values,
	)
	return {
		"head": head,
		"trend": trend,
		"trend_by": "hour" if single_day else "day",
		"types": types,
		"modes": payment_modes(values)[1],
		"dishes": [row for row in dish_sales(values)[1] if row.qty][:8],
	}
