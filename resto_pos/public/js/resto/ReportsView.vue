<template>
	<div class="page">
		<header class="bar">
			<h1>Reports</h1>
			<div class="seg">
				<button v-for="row in ranges" :key="row.label" :class="{ on: range === row.label }" @click="pickRange(row)">{{ row.label }}</button>
			</div>
			<div class="day"><label><span class="sr">From</span><input v-model="from" type="date" @change="custom" /></label><span>to</span><label><span class="sr">To</span><input v-model="to" type="date" @change="custom" /></label></div>
			<div class="spacer"></div>
			<label class="picker"><span class="sr">Report</span><select v-model="name" @change="load"><option value="overview">Overview</option><optgroup v-for="(rows, group) in GROUPS" :key="group" :label="group"><option v-for="(label, key) in rows" :key="key" :value="key">{{ label }}</option></optgroup></select></label>
		</header>

		<div v-if="!data" class="skeleton-grid"><i v-for="n in 6" :key="n"></i></div>

		<template v-else-if="name === 'overview'">
			<div class="kpis">
				<div class="kpi lead"><small>Total sales</small><strong>{{ $money(data.head.total) }}</strong><span>{{ plural(data.head.orders, 'order') }}</span></div>
				<div class="kpi"><small>Average bill</small><strong>{{ $money(Math.round(data.head.average)) }}</strong><span>{{ plural(data.head.bills, 'bill') }}</span></div>
				<div class="kpi"><small>Dine in guests</small><strong>{{ $qty(data.head.guests) }}</strong></div>
				<div class="kpi"><small>Discounts</small><strong>{{ $money(data.head.discount) }}</strong></div>
				<div class="kpi"><small>Tax</small><strong>{{ $money(data.head.tax) }}</strong></div>
				<div class="kpi"><small>Refunds</small><strong>{{ $money(data.head.refunded) }}</strong></div>
			</div>
			<div v-if="!data.head.bills" class="empty"><h2>No sales in this period</h2><p>Paid bills show up here straight away.</p></div>
			<div v-else class="panels">
				<section class="panel wide">
					<h2>Sales by {{ data.trend_by }}</h2>
					<div class="columns" @mouseleave="tip = null">
						<span class="grid-top">{{ $money(trendTop) }}</span>
						<div v-for="point in trend" :key="point.key" class="col" tabindex="0" :aria-label="`${point.name}: ${$money(point.total)}`" @mouseenter="tip = point.key" @focus="tip = point.key" @blur="tip = null">
							<div v-if="tip === point.key" class="tip"><b>{{ $money(point.total) }}</b>{{ point.name }}, {{ plural(point.bills, 'bill') }}</div>
							<i :style="{ height: (point.total / trendTop) * 100 + '%' }"></i>
							<small>{{ point.label }}</small>
						</div>
					</div>
				</section>
				<section v-for="block in blocks" :key="block.title" class="panel">
					<h2>{{ block.title }}</h2>
					<ul class="hbars">
						<li v-for="row in block.rows" :key="row.label" :title="`${row.label}: ${$money(row.value)}, ${row.note}`"><span>{{ row.label }}<small>{{ row.note }}</small></span><b>{{ $money(row.value) }}</b><i :style="{ width: (row.value / block.top) * 100 + '%' }"></i></li>
					</ul>
				</section>
			</div>
		</template>

		<template v-else>
			<div class="report-actions"><h2>{{ NAMES[name] }}<small class="print-only">{{ boot.restaurant_name }}, {{ from }}{{ from === to ? "" : ` to ${to}` }}</small></h2><div class="spacer"></div><button class="btn" :disabled="!data.rows.length" @click="csv">Download CSV</button><button class="btn" @click="print"><Icon name="print" />Print</button></div>
			<div v-if="!data.rows.length" class="empty"><h2>Nothing in this period</h2><p>Choose other dates.</p></div>
			<div v-else class="table-wrap">
				<table class="data" :class="name">
					<thead><tr><th v-for="col in data.columns" :key="col.fieldname" :class="{ r: isNumber(col) }">{{ col.label }}</th></tr></thead>
					<tbody><tr v-for="(row, index) in data.rows" :key="index" :class="{ first: row.section && row.section !== data.rows[index - 1]?.section }"><td v-for="col in data.columns" :key="col.fieldname" :class="{ r: isNumber(col) }">{{ show(col, row[col.fieldname]) }}</td></tr></tbody>
					<tfoot v-if="data.rows.length > 1 && data.columns.some(sums)"><tr><td v-for="(col, index) in data.columns" :key="col.fieldname" :class="{ r: isNumber(col) }">{{ index ? (sums(col) ? show(col, total(col)) : "") : "Total" }}</td></tr></tfoot>
				</table>
			</div>
		</template>

		<p v-if="problems.length" class="strip warn">
			{{ problems.length }} paid {{ problems.length === 1 ? "bill is" : "bills are" }} not in ERPNext accounts yet. First reason: {{ problems[0].invoice_error }}
			<button class="btn" @click="retry">Try again</button>
		</p>
	</div>
</template>

<script>
import { attempt, boot, call, isoDate, money, qty, toast, tradingDay } from "./store";

const GROUPS = {
	"Day and sales": {
		day_close: "Day closing",
		daily_sales: "Daily sales",
		monthly_sales: "Monthly sales",
		hourly_sales: "Sales by hour",
		service_sales: "Dine in, take away and online",
		average_bill: "Average bill",
		bill_register: "All bills",
		payment_modes: "Payment modes",
	},
	Menu: { dish_sales: "Dish sales", item_group_sales: "Item group sales", addon_sales: "Add-on sales" },
	"Staff and tables": { staff_sales: "Captain sales", staff_dish_sales: "Dishes by captain", table_sales: "Table sales", kitchen_speed: "Kitchen speed" },
	Guests: { customers: "Guest list", repeat_customers: "Repeat guests", customer_days: "Guests by day" },
	Control: { shift_cash: "Shift cash", cancelled: "Cancelled and rejected dishes", rejected: "Rejected by the kitchen", discounts_refunds: "Discounts and refunds" },
	"Cost and profit": { daily_profit: "Daily profit", ingredient_consumption: "Ingredient consumption" },
};
const NAMES = Object.assign({ overview: "Overview" }, ...Object.values(GROUPS));
const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;
const daysAgo = tradingDay;

export default {
	data() {
		return {
			NAMES,
			GROUPS,
			boot,
			name: "overview",
			ranges: [
				{ label: "Today", from: () => daysAgo(0), to: () => daysAgo(0) },
				{ label: "Yesterday", from: () => daysAgo(1), to: () => daysAgo(1) },
				{ label: "7 days", from: () => daysAgo(6), to: () => daysAgo(0) },
				{ label: "30 days", from: () => daysAgo(29), to: () => daysAgo(0) },
			],
			range: "Today",
			from: daysAgo(0),
			to: daysAgo(0),
			data: null,
			tip: null,
			problems: [],
		};
	},
	computed: {
		trend() {
			const found = new Map(this.data.trend.map((row) => [String(row.point), row]));
			const points = [];
			if (this.data.trend_by === "hour") {
				const hours = this.data.trend.map((row) => Number(row.point));
				for (let hour = Math.min(...hours, 11); hour <= Math.max(...hours, 22); hour++) points.push({ key: String(hour), label: `${hour}`, name: `${hour}:00 to ${hour}:59` });
			} else {
				for (let at = new Date(this.from + "T12:00"); isoDate(at) <= this.to; at.setDate(at.getDate() + 1)) {
					points.push({ key: isoDate(at), label: `${at.getDate()}`, name: at.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" }) });
				}
			}
			const step = Math.ceil(points.length / 16);
			return points.map((point, index) => ({ ...point, total: found.get(point.key)?.total || 0, bills: found.get(point.key)?.bills || 0, label: index % step ? "" : point.label }));
		},
		trendTop() {
			const top = Math.max(1, ...this.trend.map((row) => row.total));
			const unit = 10 ** Math.floor(Math.log10(top));
			return Math.ceil(top / unit) * unit;
		},
		blocks() {
			const block = (title, rows) => ({ title, rows, top: Math.max(1, ...rows.map((row) => row.value)) });
			return [
				block("Top dishes", this.data.dishes.map((row) => ({ label: row.item_name, value: row.amount, note: `${qty(row.qty)} sold` }))),
				block("Order types", this.data.types.map((row) => ({ label: row.order_type, value: row.total, note: plural(row.orders, "order") }))),
				block("Payments", this.data.modes.map((row) => ({ label: row.mode, value: row.net, note: plural(row.payments, "payment") }))),
			].filter((row) => row.rows.length);
		},
	},
	created() {
		this.load();
		call("billing.booking_problems").then((rows) => (this.problems = rows)).catch(() => {});
	},
	methods: {
		plural,
		pickRange(row) {
			Object.assign(this, { range: row.label, from: row.from(), to: row.to() });
			this.load();
		},
		custom() {
			this.range = "";
			if (this.from && this.to) this.load();
		},
		async load() {
			this.data = null;
			const name = this.name;
			const dates = { from_date: this.from, to_date: this.to };
			try {
				const data = name === "overview" ? await call("reports.summary", dates) : await call("reports.report", { name, ...dates });
				if (name === this.name) this.data = data;
			} catch (error) {
				toast(error.message, "bad", 6000);
			}
		},
		isNumber(col) {
			return ["Currency", "Int", "Float", "Percent"].includes(col.fieldtype);
		},
		show(col, value) {
			if (value === null || value === undefined) return "";
			if (col.fieldtype === "Currency") return money(value);
			if (this.isNumber(col)) return Number(value).toLocaleString(undefined, { maximumFractionDigits: 2 });
			return col.fieldtype === "Datetime" ? String(value).slice(0, 16) : value;
		},
		sums(col) {
			return this.isNumber(col) && !col.disable_total;
		},
		total(col) {
			return this.data.rows.reduce((sum, row) => sum + Number(row[col.fieldname] || 0), 0);
		},
		csv() {
			// A leading apostrophe stops spreadsheets from running text such as "=1+1" as a formula.
			const cell = (value) => {
				const text = String(value ?? "");
				return `"${(typeof value === "string" && /^[=+\-@]/.test(text) ? "'" + text : text).replace(/"/g, '""')}"`;
			};
			const { columns, rows } = this.data;
			const text = [columns.map((col) => cell(col.label)), ...rows.map((row) => columns.map((col) => cell(row[col.fieldname])))].map((row) => row.join(",")).join("\r\n");
			const link = document.createElement("a");
			link.href = URL.createObjectURL(new Blob(["\ufeff" + text], { type: "text/csv" }));
			link.download = `${boot.restaurant_name} ${NAMES[this.name]} ${this.from} to ${this.to}.csv`;
			link.click();
			setTimeout(() => URL.revokeObjectURL(link.href), 1000);
		},
		print() {
			window.print();
		},
		async retry() {
			if ((await attempt("billing.retry_booking", {}, "Trying again in the background")) !== undefined) this.problems = [];
		},
	},
};
</script>
