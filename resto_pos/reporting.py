"""Figures behind the report screen and the ERPNext reports. Both read the same queries."""

import frappe
from frappe import _
from frappe.utils import add_days, cint, date_diff, flt, getdate

from resto_pos import billing
from resto_pos.choices import unpack
from resto_pos.utils import business_date, day_bounds, settings

MAX_DAYS = 366


def period(filters):
	start, end = getdate(filters.get("from_date")), getdate(filters.get("to_date"))
	if end < start:
		frappe.throw(_("The end date is before the start date."))
	if date_diff(end, start) > MAX_DAYS:
		frappe.throw(_("Choose at most one year."))
	since, until = day_bounds(start, end)
	return {"start": start, "end": end, "since": since, "until": until}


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
			sum(delivery_charge) as delivery_charge, sum(tax) as tax, sum(total) as total,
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
			"""select business_date, sum(paid) from `tabResto Bill` where status = 'Refunded'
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
		column("delivery_charge", _("Delivery"), "Currency", 110),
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
		select i.item, max(i.item_name) as item_name, max(t.item_group) as item_group, sum(i.qty) as qty,
			0 as in_combos, sum(i.amount) as amount,
			100 * sum(i.amount) / nullif(sum(sum(i.amount)) over (), 0) as share
		from `tabResto Bill` b
		join `tabResto Bill Item` i on i.parent = b.name
		left join `tabItem` t on t.name = i.item
		where b.status = 'Paid' and b.business_date between %(start)s and %(end)s
		group by i.item order by amount desc""",
		values,
	)
	by_item = {row.item: row for row in sold}
	# The money of a combo is on the combo itself. Its dishes are only counted.
	for part in rows(
		"""
		select p.item, max(p.item_name) as item_name, max(t.item_group) as item_group, sum(p.qty * i.qty / c.qty) as qty
		from `tabResto Bill` b
		join `tabResto Bill Item` i on i.parent = b.name
		join `tabResto Order Item` c on c.name = i.order_item and c.is_combo = 1
		join `tabResto Order Item` p on p.parent = c.parent and p.combo_key = c.combo_key and p.is_part = 1
		left join `tabItem` t on t.name = p.item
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
		column("item_group", _("Item Group"), "Link", 160, "Item Group"),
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
		select p.mode_of_payment as mode, sum(b.return_of is null or b.return_of = '') as payments, sum(p.amount) as amount,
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
			select k.station, timestampdiff(second, coalesce(k.started_at, k.sent_at), k.ready_at) / 60 as minutes,
				if(k.cook_time > 0, k.cook_time / 60, coalesce(nullif(s.warn_minutes, 0), %(warn)s)) as warn,
				if(k.cook_time > 0, (k.cook_time + greatest(300, k.cook_time / 4)) / 60,
					coalesce(nullif(s.late_minutes, 0), %(late)s)) as late
			from `tabResto KOT` k left join `tabResto Kitchen Station` s on s.name = k.station
			where k.kot_type = 'New' and k.ready_at is not null
			and k.sent_at >= %(since)s and k.sent_at < %(until)s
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
		where s.opened_at >= %(since)s and s.opened_at < %(until)s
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


PAID = "b.status = 'Paid' and b.business_date between %(start)s and %(end)s"


def monthly_sales(values):
	return [
		column("month", _("Month"), "Data", 110),
		column("orders", _("Orders"), "Int", 90),
		column("bills", _("Bills"), "Int", 90),
		column("discount", _("Discount"), "Currency", 110),
		column("tax", _("Tax"), "Currency", 110),
		column("total", _("Total Sales"), "Currency"),
		column("average", _("Average Bill"), "Currency", total=False),
	], rows(
		f"""select date_format(b.business_date, '%%Y-%%m') as month, count(distinct b.resto_order) as orders,
			count(*) as bills, sum(b.discount) as discount, sum(b.tax) as tax, sum(b.total) as total,
			avg(b.total) as average
		from `tabResto Bill` b where {PAID} group by month order by month""",
		values,
	)


def hourly_sales(values):
	data = rows(
		f"""select hour(b.paid_at) as hour, count(distinct b.resto_order) as orders, count(*) as bills,
			sum(b.total) as total, avg(b.total) as average
		from `tabResto Bill` b where {PAID} group by hour order by hour""",
		values,
	)
	for row in data:
		row.time = f"{row.hour:02d}:00 - {row.hour:02d}:59"
	return [
		column("time", _("Time"), "Data", 130),
		column("orders", _("Orders"), "Int", 90),
		column("bills", _("Bills"), "Int", 90),
		column("total", _("Sales"), "Currency"),
		column("average", _("Average Bill"), "Currency", total=False),
	], data


def average_bill(values):
	return [
		column("business_date", _("Date"), "Date", 110),
		column("order_type", _("Service"), "Data", 120),
		column("bills", _("Bills"), "Int", 80),
		column("total", _("Sales"), "Currency"),
		column("average", _("Average Bill"), "Currency", total=False),
		column("smallest", _("Smallest"), "Currency", total=False),
		column("largest", _("Largest"), "Currency", total=False),
	], rows(
		f"""select b.business_date, b.order_type, count(*) as bills, sum(b.total) as total,
			avg(b.total) as average, min(b.total) as smallest, max(b.total) as largest
		from `tabResto Bill` b where {PAID}
		group by b.business_date, b.order_type order by b.business_date, b.order_type""",
		values,
	)


def item_group_sales(values):
	return [
		column("item_group", _("Item Group"), "Link", 180, "Item Group"),
		column("qty", _("Sold"), "Float", 90),
		column("amount", _("Sales"), "Currency"),
		column("share", _("Share (%)"), "Percent", 100, total=False),
	], rows(
		f"""select coalesce(t.item_group, 'Other') as item_group, sum(i.qty) as qty, sum(i.amount) as amount,
			100 * sum(i.amount) / nullif(sum(sum(i.amount)) over (), 0) as share
		from `tabResto Bill` b join `tabResto Bill Item` i on i.parent = b.name
		left join `tabItem` t on t.name = i.item
		where {PAID} group by coalesce(t.item_group, 'Other') order by amount desc""",
		values,
	)


def service_sales(values):
	return [
		column("order_type", _("Service"), "Data", 130),
		column("channel", _("Channel"), "Data", 140),
		column("orders", _("Orders"), "Int", 90),
		column("total", _("Sales"), "Currency"),
		column("delivery", _("Delivery Charges"), "Currency"),
		column("average", _("Average Bill"), "Currency", total=False),
		column("commission", _("Channel Commission"), "Currency", 150),
		column("net", _("After Commission"), "Currency", 140),
	], rows(
		f"""select b.order_type, coalesce(o.channel, '') as channel, count(distinct o.name) as orders,
			sum(b.total) as total, sum(b.delivery_charge) as delivery, avg(b.total) as average,
			sum(b.total) * coalesce(max(c.commission_percent), 0) / 100 as commission,
			sum(b.total) * (1 - coalesce(max(c.commission_percent), 0) / 100) as net
		from `tabResto Bill` b join `tabResto Order` o on o.name = b.resto_order
		left join `tabResto Online Channel` c on c.name = o.channel
		where {PAID} group by b.order_type, coalesce(o.channel, '') order by total desc""",
		values,
	)


def table_sales(values):
	return [
		column("table_no", _("Table"), "Data", 110),
		column("floor", _("Floor"), "Data", 130),
		column("parties", _("Parties"), "Int", 90),
		column("guests", _("Guests"), "Int", 90),
		column("total", _("Sales"), "Currency"),
		column("per_guest", _("Per Guest"), "Currency", total=False),
		column("average", _("Average Stay (Minutes)"), "Float", 160, total=False),
	], rows(
		f"""select s.table_no, max(t.floor) as floor, count(*) as parties, sum(s.guests) as guests,
			sum(s.total) as total, sum(s.total) / nullif(sum(s.guests), 0) as per_guest, avg(s.stay) as average
		from (
			select o.name, o.table_no, o.guests, sum(b.total) as total,
				timestampdiff(minute, o.opened_at, o.closed_at) as stay
			from `tabResto Bill` b join `tabResto Order` o on o.name = b.resto_order
			where {PAID} and o.table_no is not null group by o.name
		) s left join `tabResto Table` t on t.name = s.table_no
		group by s.table_no order by total desc""",
		values,
	)


def staff_dish_sales(values):
	return [
		column("full_name", _("Captain"), "Data", 180),
		column("item_name", _("Dish"), "Data", 200),
		column("qty", _("Sold"), "Float", 90),
		column("amount", _("Sales"), "Currency"),
	], rows(
		f"""select max(u.full_name) as full_name, max(i.item_name) as item_name, sum(i.qty) as qty,
			sum(i.amount) as amount
		from `tabResto Bill` b join `tabResto Bill Item` i on i.parent = b.name
		join `tabResto Order` o on o.name = b.resto_order
		left join `tabUser` u on u.name = o.captain
		where {PAID} group by o.captain, i.item order by full_name, amount desc""",
		values,
	)


# A guest is known by phone number, or by name when no number was taken.
GUEST = "coalesce(nullif(o.phone, ''), o.customer_name)"


def customer_rows(values, having=""):
	return rows(
		f"""select max(o.customer_name) as customer_name, max(o.phone) as phone, count(distinct o.name) as orders,
			sum(b.total) as total, sum(b.total) / count(distinct o.name) as average,
			min(b.business_date) as first_visit, max(b.business_date) as last_visit
		from `tabResto Bill` b join `tabResto Order` o on o.name = b.resto_order
		where {PAID} and {GUEST} is not null
		group by {GUEST} {having} order by total desc limit 2000""",
		values,
	)


def customer_columns():
	return [
		column("customer_name", _("Guest"), "Data", 180),
		column("phone", _("Phone"), "Data", 140),
		column("orders", _("Orders"), "Int", 90),
		column("total", _("Spent"), "Currency"),
		column("average", _("Per Order"), "Currency", total=False),
		column("first_visit", _("First Order"), "Date", 120),
		column("last_visit", _("Last Order"), "Date", 120),
	]


def customers(values):
	return customer_columns(), customer_rows(values)


def repeat_customers(values):
	return customer_columns(), customer_rows(values, "having count(distinct o.name) > 1")


def customer_days(values):
	return [
		column("business_date", _("Date"), "Date", 110),
		column("customer_name", _("Guest"), "Data", 180),
		column("phone", _("Phone"), "Data", 140),
		column("order_type", _("Service"), "Data", 110),
		column("orders", _("Orders"), "Int", 90),
		column("total", _("Spent"), "Currency"),
	], rows(
		f"""select b.business_date, max(o.customer_name) as customer_name, max(o.phone) as phone, o.order_type,
			count(distinct o.name) as orders, sum(b.total) as total
		from `tabResto Bill` b join `tabResto Order` o on o.name = b.resto_order
		where {PAID} and {GUEST} is not null
		group by b.business_date, {GUEST}, o.order_type
		order by b.business_date desc, total desc limit 5000""",
		values,
	)


def bill_register(values):
	return [
		column("business_date", _("Date"), "Date", 110),
		column("time", _("Time"), "Data", 70),
		column("token", _("Order"), "Data", 80),
		column("bill", _("Bill"), "Link", 130, "Resto Bill"),
		column("order_type", _("Service"), "Data", 100),
		column("table_no", _("Table"), "Data", 70),
		column("customer_name", _("Guest"), "Data", 140),
		column("discount", _("Discount"), "Currency", 100),
		column("tax", _("Tax"), "Currency", 100),
		column("total", _("Total"), "Currency", 110),
		column("modes", _("Paid By"), "Data", 150),
		column("status", _("Status"), "Data", 90),
		column("invoice", _("Sales Invoice"), "Link", 170, "Sales Invoice"),
	], rows(
		"""select b.business_date, date_format(b.paid_at, '%%H:%%i') as time, b.token, b.name as bill, b.order_type,
			b.table_no, o.customer_name, b.discount, b.tax, if(b.status = 'Refunded', 0, b.total) as total,
			(select group_concat(distinct p.mode_of_payment order by p.idx separator ' + ')
				from `tabResto Bill Payment` p where p.parent = b.name) as modes,
			b.status, b.invoice
		from `tabResto Bill` b join `tabResto Order` o on o.name = b.resto_order
		where b.status in ('Paid', 'Refunded') and b.business_date between %(start)s and %(end)s
		order by b.paid_at desc limit 5000""",
		values,
	)


def cancelled(values):
	return [
		column("business_date", _("Date"), "Date", 110),
		column("token", _("Order"), "Data", 80),
		column("table_no", _("Table"), "Data", 80),
		column("item_name", _("Dish"), "Data", 180),
		column("qty", _("Quantity"), "Float", 90),
		column("amount", _("Value"), "Currency", 110),
		column("kind", _("By"), "Data", 110),
		column("reason", _("Reason"), "Data", 220),
		column("captain", _("Captain"), "Data", 140),
	], rows(
		"""select o.business_date, o.token, o.table_no, i.item_name, i.qty, i.qty * i.rate as amount,
			if(i.rejected = 1, 'Kitchen', 'Staff') as kind, i.cancel_reason as reason, u.full_name as captain
		from `tabResto Order` o join `tabResto Order Item` i on i.parent = o.name
		left join `tabUser` u on u.name = o.captain
		where i.kitchen_status = 'Cancelled' and i.is_part = 0
			and o.business_date between %(start)s and %(end)s
		order by o.opened_at desc limit 5000""",
		values,
	)


def rejected(values):
	"""What the kitchen turned down: one row for each time it did."""
	return [
		column("rejected_at", _("Date and Time"), "Datetime", 160),
		column("token", _("Order"), "Data", 80),
		column("order_type", _("Type"), "Data", 100),
		column("table_no", _("Table"), "Data", 80),
		column("dishes", _("Dishes"), "Data", 240),
		column("reason", _("Reason"), "Data", 220),
		column("rejected_by", _("Rejected By"), "Data", 140),
		column("station", _("Station"), "Data", 100),
		column("captain", _("Captain"), "Data", 140),
		column("customer_name", _("Guest"), "Data", 140),
	], rows(
		"""select min(coalesce(i.rejected_at, k.rejected_at, k.modified)) as rejected_at, k.resto_order as `order`, k.token,
			k.order_type, k.table_no, k.party, k.station, k.customer_name, i.reject_reason as reason,
			group_concat(concat(cast(i.qty as signed), '× ', i.item_name) order by i.idx separator ', ') as dishes,
			c.full_name as captain, r.full_name as rejected_by
		from `tabResto KOT Item` i join `tabResto KOT` k on k.name = i.parent
		left join `tabUser` c on c.name = k.captain
		left join `tabUser` r on r.name = coalesce(i.rejected_by, k.rejected_by)
		where coalesce(i.reject_reason, '') != '' and k.modified >= %(since)s
			and coalesce(i.rejected_at, k.rejected_at, k.modified) >= %(since)s
			and coalesce(i.rejected_at, k.rejected_at, k.modified) < %(until)s
		group by k.name, i.reject_reason, i.rejected_at, k.resto_order, k.token, k.order_type, k.table_no, k.party,
			k.station, k.customer_name, c.full_name, r.full_name
		order by rejected_at desc limit 5000""",
		values,
	)


def discounts_refunds(values):
	return [
		column("business_date", _("Date"), "Date", 110),
		column("kind", _("Type"), "Data", 90),
		column("token", _("Order"), "Data", 80),
		column("bill", _("Bill"), "Link", 130, "Resto Bill"),
		column("total", _("Bill Total"), "Currency", 110),
		column("amount", _("Given Back"), "Currency", 110),
		column("reason", _("Reason"), "Data", 220),
		column("by_user", _("By"), "Data", 150),
	], rows(
		"""select d.business_date, d.kind, d.token, d.bill, d.total, d.amount, d.reason, u.full_name as by_user from (
			select b.business_date, 'Discount' as kind, b.token, b.name as bill, b.total, b.discount as amount,
				coalesce(b.discount_reason, o.discount_reason, d.reason) as reason,
				coalesce(b.discount_by, o.discount_by, d.user) as user
			from `tabResto Bill` b join `tabResto Order` o on o.name = b.resto_order
			left join (
				select bi.parent, group_concat(distinct concat(oi.item_name, ': ', oi.discount_reason) separator ', ') as reason,
					max(oi.discount_by) as user
				from `tabResto Bill Item` bi join `tabResto Order Item` oi on oi.name = bi.order_item
				where bi.discount > 0 group by bi.parent
			) d on d.parent = b.name
			where b.status = 'Paid' and b.discount > 0 and b.business_date between %(start)s and %(end)s
			union all
			select date(b.refunded_at), 'Refund', b.token, b.name, b.total, b.paid,
				concat(b.refund_reason, ' (', (
					select group_concat(concat(cast(i.qty as signed), '× ', i.item_name) order by i.idx separator ', ')
					from `tabResto Bill Item` i where i.parent = b.name
				), ')'), b.refunded_by
			from `tabResto Bill` b
			where b.status = 'Refunded' and b.refunded_at >= %(since)s and b.refunded_at < %(until)s
		) d left join `tabUser` u on u.name = d.user order by d.business_date desc, d.token desc limit 5000""",
		values,
	)


def daily_profit(values):
	"""Sales less recipe cost and the running expenses set in Resto Settings."""
	sales = dict(
		frappe.db.sql(
			f"select b.business_date, sum(b.total - b.tax) from `tabResto Bill` b where {PAID} group by b.business_date",
			values,
		)
	)
	food = dict(
		frappe.db.sql(
			"""select u.business_date, sum(u.qty * coalesce(b.valuation_rate, 0))
			from `tabResto Ingredient Usage` u
			left join `tabBin` b on b.item_code = u.item and b.warehouse = u.warehouse
			where u.business_date between %(start)s and %(end)s group by u.business_date""",
			values,
		)
	)
	expenses = settings().get("expenses") or []
	last = min(values["end"], getdate(business_date()))
	result = []
	for offset in range(max(0, date_diff(last, values["start"]) + 1)):
		day = getdate(add_days(values["start"], offset))
		sold = flt(sales.get(day))
		groups = {"Direct": 0.0, "Staff": 0.0, "Other": 0.0}
		for row in expenses:
			groups[row.expense_group] += sold * flt(row.amount) / 100 if row.basis == "Percent of Sales" else flt(row.amount)
		cost = flt(food.get(day))
		gross = sold - cost - groups["Direct"]
		net = gross - groups["Staff"] - groups["Other"]
		result.append(
			frappe._dict(
				business_date=day,
				sales=sold,
				food=cost,
				direct=groups["Direct"],
				gross=gross,
				staff=groups["Staff"],
				other=groups["Other"],
				net=net,
				margin=net / sold * 100 if sold else None,
			)
		)
	return [
		column("business_date", _("Date"), "Date", 110),
		column("sales", _("Sales Before Tax"), "Currency", 140),
		column("food", _("Food Cost"), "Currency", 120),
		column("direct", _("Direct Expenses"), "Currency", 130),
		column("gross", _("Gross Profit"), "Currency", 120),
		column("staff", _("Staff"), "Currency", 110),
		column("other", _("Other Expenses"), "Currency", 130),
		column("net", _("Net Profit"), "Currency", 120),
		column("margin", _("Margin (%)"), "Percent", 100, total=False),
	], result


def day_close(values):
	"""One page with everything a manager checks at the end of the day."""
	head = headline(values)
	result = []

	def add(section, label, count=None, amount=None):
		result.append(frappe._dict(section=section, label=label, count=count, amount=amount))

	sales = _("Sales")
	add(sales, _("Dish sales"), None, head.gross)
	add(sales, _("Discounts"), None, -flt(head.discount))
	add(sales, _("Service charge"), None, head.service_charge)
	add(sales, _("Delivery charges"), None, head.delivery_charge)
	add(sales, _("Tax"), None, head.tax)
	add(sales, _("Total sales"), head.bills, head.total)
	add(sales, _("Refunds"), head.refunds, head.refunded)
	for row in service_sales(values)[1]:
		add(_("Service"), " · ".join(filter(None, (row.order_type, row.channel))), row.orders, row.total)
	for row in payment_modes(values)[1]:
		add(_("Payments"), row["mode"], row.payments, row.net)
	for row in item_group_sales(values)[1]:
		add(_("Item Groups"), row.item_group, row.qty, row.amount)
	for row in [row for row in dish_sales(values)[1] if row.qty][:10]:
		add(_("Top dishes"), row.item_name, row.qty, row.amount)
	lost = cancelled(values)[1]
	for kind, label in (("Staff", _("Cancelled by staff")), ("Kitchen", _("Rejected by the kitchen"))):
		mine = [row for row in lost if row.kind == kind]
		add(_("Cancelled dishes"), label, sum(row.qty for row in mine), sum(flt(row.amount) for row in mine))
	for row in shift_cash(values)[1]:
		state = _("Difference") if row.status != "Open" else _("Still open")
		add(_("Shifts"), f"{row.full_name} · {state}", None, row.difference if row.status != "Open" else None)
	open_orders = rows(
		"select name, status, order_type, total, discount_type, discount_value, item_discount, delivery_charge from `tabResto Order` "
		"where status not in ('Completed', 'Cancelled') and business_date <= %(end)s",
		values,
	)
	owed = sum(row.total for row in billing.show_payable(open_orders))
	add(_("Still open"), _("Orders not paid or closed"), len(open_orders), owed)
	return [
		column("section", _("Section"), "Data", 150),
		column("label", _("Detail"), "Data", 240),
		column("count", _("Count"), "Float", 90, total=False),
		column("amount", _("Amount"), "Currency", 140, total=False),
	], result


REPORTS = {
	"day_close": day_close,
	"daily_sales": daily_sales,
	"monthly_sales": monthly_sales,
	"hourly_sales": hourly_sales,
	"average_bill": average_bill,
	"service_sales": service_sales,
	"payment_modes": payment_modes,
	"bill_register": bill_register,
	"dish_sales": dish_sales,
	"item_group_sales": item_group_sales,
	"addon_sales": addon_sales,
	"table_sales": table_sales,
	"staff_sales": staff_sales,
	"staff_dish_sales": staff_dish_sales,
	"customers": customers,
	"repeat_customers": repeat_customers,
	"customer_days": customer_days,
	"cancelled": cancelled,
	"rejected": rejected,
	"discounts_refunds": discounts_refunds,
	"shift_cash": shift_cash,
	"kitchen_speed": kitchen_speed,
	"ingredient_consumption": ingredient_consumption,
	"daily_profit": daily_profit,
}


def run(name, filters):
	if name not in REPORTS:
		frappe.throw(_("Unknown report."))
	return REPORTS[name](period(filters))


def script_report(name, filters):
	return run(name, frappe._dict(filters or {}))


def headline(values):
	head = rows(
		f"""select count(*) as bills, count(distinct b.resto_order) as orders, coalesce(sum(b.subtotal), 0) as gross,
			coalesce(sum(b.total), 0) as total, coalesce(sum(b.discount), 0) as discount,
			coalesce(sum(b.service_charge), 0) as service_charge,
			coalesce(sum(b.delivery_charge), 0) as delivery_charge, coalesce(sum(b.tax), 0) as tax,
			coalesce(avg(b.total), 0) as average
		from `tabResto Bill` b where {PAID}""",
		values,
	)[0]
	head.guests = frappe.db.sql(
		"""select coalesce(sum(guests), 0) from `tabResto Order` where order_type = 'Dine In'
		and status != 'Cancelled' and business_date between %(start)s and %(end)s""",
		values,
	)[0][0]
	head.refunds, head.refunded = frappe.db.sql(
		"""select count(*), coalesce(sum(paid), 0) from `tabResto Bill` where status = 'Refunded'
		and business_date between %(start)s and %(end)s""",
		values,
	)[0]
	return head


def summary(filters):
	values = period(filters)
	head = headline(values)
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
