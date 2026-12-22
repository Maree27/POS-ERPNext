<template>
	<div class="page orders">
		<header class="bar">
			<h1>Orders</h1>
			<div class="tabs" role="tablist">
				<button v-for="row in types" :key="row.value" role="tab" :aria-selected="type === row.value" :class="{ on: type === row.value }" @click="pick({ type: row.value })">
					{{ row.label }} <small>{{ row.value ? counts[row.value] || 0 : total }}</small>
				</button>
			</div>
			<div class="spacer"></div>
			<div class="seg"><button :class="{ on: when === 'open' }" @click="pick({ when: 'open' })">Open</button><button :class="{ on: when === 'closed' }" @click="pick({ when: 'closed' })">Previous</button></div>
			<label class="search"><Icon name="search" /><span class="sr">Search orders</span><input v-model="search" type="search" placeholder="Number, table, guest or phone" @input="later" /></label>
		</header>

		<div v-if="when === 'closed'" class="filters">
			<template v-if="$can('view_history')">
				<div class="seg"><button v-for="row in ranges" :key="row.label" :class="{ on: from === row.from && to === row.to }" @click="pick({ from: row.from, to: row.to })">{{ row.label }}</button></div>
				<div class="day"><label><span class="sr">From</span><input v-model="from" type="date" @change="pick({})" /></label><span>to</span><label><span class="sr">To</span><input v-model="to" type="date" @change="pick({})" /></label></div>
			</template>
			<p v-else class="hint">Orders closed in the last 24 hours.</p>
			<div class="seg"><button v-for="(label, value) in { '': 'All', Completed: 'Completed', Cancelled: 'Cancelled' }" :key="value" :class="{ on: status === value }" @click="pick({ status: value })">{{ label }}</button></div>
			<p v-if="summary" class="muted"><b>{{ summary.orders }}</b> orders, <b>{{ $money(summary.total) }}</b><template v-if="summary.cancelled">, {{ summary.cancelled }} cancelled</template></p>
		</div>
		<div v-if="!loaded" class="skeleton-grid"><i v-for="n in 9" :key="n"></i></div>
		<div v-else-if="!shown.length" class="empty">
			<h2>{{ search ? "No order matches" : when === "open" ? "No open orders" : "No previous orders in these dates" }}</h2>
			<p>{{ search ? "Try the number on the ticket, or the table name." : "Start one from Tables." }}</p>
			<button v-if="!search" class="btn primary" @click="go('floor')">Go to tables</button>
		</div>
		<div v-else class="order-cards">
			<button v-for="row in shown" :key="row.name" class="order-card" :class="wait(row) === null ? '' : 'heat-' + tone(row)" @click="go('order', row.name)">
				<span class="order-top">
					<b>{{ title(row) }}</b>
					<span v-if="row.alert" class="pill Cancelled">Kitchen rejected</span>
					<span v-if="row.local" class="pill Sent">On this device</span>
					<span v-if="wait(row) !== null" class="timer" :class="tone(row)">{{ $clock(wait(row)) }}</span>
				</span>
				<span class="muted">#{{ row.token }}<template v-if="row.customer_name"> · {{ row.customer_name }}</template><template v-if="row.phone"> · {{ row.phone }}</template><template v-if="row.channel_ref"> · {{ row.channel_ref }}</template></span>
				<span v-if="row.promised_at && when === 'open'" :class="row.promised_in < 0 ? 'bad' : ''"><b>Ready by {{ row.promised_at.slice(11, 16) }}</b><template v-if="row.promised_in < 0">, late</template></span>
				<span class="order-top">
					<span><span class="pill" :class="row.status.replace(' ', '')">{{ row.status }}</span> <span v-if="row.payment_status !== 'Unpaid' && row.status !== 'Completed'" class="pill Paid">{{ row.payment_status }}</span></span>
					<b>{{ $money(row.total) }}</b>
				</span>
				<small class="muted">{{ $qty(row.dishes) }} {{ row.dishes == 1 ? "dish" : "dishes" }} · {{ when === "open" ? `opened ${$clock(age(row))} ago` : row.opened_at }}<template v-if="row.cancel_reason"> · {{ row.cancel_reason }}</template></small>
			</button>
		</div>
		<button v-if="more" class="btn wide" @click="loadMore">Show more orders</button>
	</div>
</template>

<script>
import { ageing, answeredAt, call, go, heat, onChange, toast, tradingDay } from "./store";
import { localOrders, onSent } from "./offline";

export default {
	data() {
		return {
			types: [
				{ value: "", label: "All" },
				{ value: "Dine In", label: "Dine in" },
				{ value: "Take Away", label: "Take away" },
				{ value: "Online", label: "Online" },
			],
			type: "",
			when: "open",
			status: "",
			from: tradingDay(),
			to: tradingDay(),
			ranges: [
				{ label: "Today", from: tradingDay(), to: tradingDay() },
				{ label: "Yesterday", from: tradingDay(1), to: tradingDay(1) },
				{ label: "7 days", from: tradingDay(6), to: tradingDay() },
				{ label: "30 days", from: tradingDay(29), to: tradingDay() },
			],
			summary: null,
			search: "",
			orders: [],
			counts: {},
			more: false,
			pages: 1,
			loaded: false,
			loadedAt: 0,
		};
	},
	computed: {
		/** Orders taken here without a connection come first. */
		shown() {
			if (this.when !== "open") return this.orders;
			const local = localOrders().filter((order) => order.status !== "Completed" && (!this.type || order.order_type === this.type));
			return [...local.map((order) => ({ ...order, total: order.totals.total, dishes: order.items.reduce((sum, row) => sum + row.qty, 0), waiting_seconds: null })), ...this.orders];
		},
		total() {
			return Object.values(this.counts).reduce((sum, count) => sum + count, 0);
		},
	},
	created() {
		this.load();
		this.stopSent = onSent(this.load);
		this.stop = onChange(["order", "payment", "kitchen", "floor"], this.load, 1200);
	},
	beforeUnmount() {
		this.stop();
		this.stopSent();
		clearTimeout(this.timer);
	},
	methods: {
		go,
		pick(change) {
			Object.assign(this, change, { pages: 1 });
			this.load();
		},
		later() {
			clearTimeout(this.timer);
			this.timer = setTimeout(() => this.pick({}), 250);
		},
		async load() {
			const ticket = (this.ticket = (this.ticket || 0) + 1);
			try {
				let orders = [];
				let result;
				let first;
				for (let page = 0; page < this.pages; page++) {
					result = await this.fetchPage(orders.length);
					first = first || result;
					orders = orders.concat(result.orders);
					if (!result.more) break;
				}
				if (ticket !== this.ticket) return; // a newer search has started
				Object.assign(this, { orders, counts: first.counts, summary: first.summary, more: result.more, loaded: true, loadedAt: answeredAt(first) });
			} catch (error) {
				if (!this.loaded) toast(error.message, "bad");
			}
		},
		fetchPage(start) {
			return call("orders.list_orders", { order_type: this.type || null, state: this.when, search: this.search || null, start, ...(this.when === "closed" ? { from_date: this.from, to_date: this.to, status: this.status || null } : {}) });
		},
		loadMore() {
			this.pages++;
			this.load();
		},
		title(row) {
			if (row.table_no) return `Table ${row.table_no}${row.party !== "A" ? ` / ${row.party}` : ""}`;
			return row.channel || row.order_type;
		},
		wait(row) {
			return row.waiting_seconds === null ? null : ageing(row.waiting_seconds, this.loadedAt);
		},
		tone(row) {
			return heat(this.wait(row));
		},
		age(row) {
			return ageing(row.open_seconds, this.loadedAt);
		},
	},
};
</script>
