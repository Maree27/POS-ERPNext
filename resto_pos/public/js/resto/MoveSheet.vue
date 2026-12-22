<template>
	<Sheet :title="TITLES[mode]" :subtitle="mode === 'split' ? 'Pick the dishes, then where they go.' : ''" @close="$emit('close')">
		<div v-if="mode === 'split'" class="pick-list">
			<div v-for="row in movable" :key="row.name" class="pick" :class="{ on: picks[row.name] }">
				<button class="line-main" @click="picks[row.name] = picks[row.name] ? 0 : row.free">
					<span>{{ row.item_name }}</span><small v-if="row.details.length">{{ row.details.join(", ") }}</small><small v-if="row.seat">Person {{ row.seat }}</small>
				</button>
				<div class="mini-step">
					<button :aria-label="`Fewer ${row.item_name}`" :disabled="!picks[row.name]" @click="picks[row.name]--"><Icon name="minus" /></button>
					<b>{{ picks[row.name] || 0 }}/{{ $qty(row.free) }}</b>
					<button :aria-label="`More ${row.item_name}`" :disabled="(picks[row.name] || 0) >= row.free" @click="picks[row.name] = (picks[row.name] || 0) + 1"><Icon name="plus" /></button>
				</div>
			</div>
		</div>

		<template v-if="mode === 'split'">
			<h3>Send them to</h3>
			<div class="chips">
				<button class="chip" :class="{ on: place === 'same' }" :aria-pressed="place === 'same'" @click="place = 'same'">{{ order.table_no ? `New party at ${order.table_no}` : "A new order" }}</button>
				<button v-if="order.table_no" class="chip" :class="{ on: place === 'table' }" :aria-pressed="place === 'table'" @click="place = 'table'">Another table</button>
				<button class="chip" :class="{ on: place === 'order' }" :aria-pressed="place === 'order'" @click="place = 'order'">An open order</button>
			</div>
		</template>

		<div v-if="showTables" class="table-picks">
			<button v-for="row in freeTables" :key="row.name" class="num" :class="{ on: target === row.name }" :aria-pressed="target === row.name" @click="target = row.name">{{ row.name }}<small>{{ row.seats }} seats</small></button>
			<p v-if="loaded && !freeTables.length" class="hint">No free table right now.</p>
		</div>
		<template v-if="showOrders">
			<label class="search"><Icon name="search" /><span class="sr">Search orders</span><input v-model="search" type="search" placeholder="Table, number or guest" @input="findOrders" /></label>
			<div class="menu-list">
				<button v-for="row in others" :key="row.name" :class="{ on: target === row.name }" @click="target = row.name">
					<span class="grow"><b>{{ row.table_no ? `Table ${row.table_no} / ${row.party}` : row.customer_name || row.order_type }}</b><small>#{{ row.token }} · {{ row.status }}</small></span>
					<b>{{ $money(row.total) }}</b>
				</button>
			</div>
		</template>

		<template #actions><button class="btn primary wide" :disabled="!ready || busy" @click="run">{{ ACTIONS[mode] }}</button></template>
	</Sheet>
</template>

<script>
import { attempt, call } from "./store";

export default {
	props: { mode: { type: String, required: true }, order: { type: Object, required: true } },
	emits: ["close", "done"],
	data() {
		return {
			TITLES: { move: "Move to another table", split: "Split dishes", merge: "Merge into another order" },
			ACTIONS: { move: "Move party", split: "Split order", merge: "Merge orders" },
			picks: {},
			place: "same",
			target: null,
			tables: [],
			orders: [],
			search: "",
			loaded: false,
			busy: false,
		};
	},
	computed: {
		movable() {
			return this.order.items.filter((row) => row.status !== "Cancelled" && row.free > 0);
		},
		showTables() {
			return this.mode === "move" || (this.mode === "split" && this.place === "table");
		},
		showOrders() {
			return this.mode === "merge" || (this.mode === "split" && this.place === "order");
		},
		freeTables() {
			return this.tables.filter((row) => !row.orders.length && !row.needs_cleaning && !row.joined_to);
		},
		others() {
			return this.orders.filter((row) => row.name !== this.order.name);
		},
		picked() {
			return Object.entries(this.picks).filter(([, qty]) => qty > 0).map(([row, qty]) => ({ row, qty, seat: this.order.items.find((line) => line.name === row)?.seat }));
		},
		ready() {
			if (this.mode === "split") return this.picked.length && (this.place === "same" || this.target);
			return !!this.target;
		},
	},
	watch: {
		place() {
			this.target = null;
		},
	},
	async created() {
		this.tables = (await call("floor.get_floor").catch(() => ({ tables: [] }))).tables;
		this.loaded = true;
		this.findOrders();
	},
	methods: {
		findOrders() {
			clearTimeout(this.timer);
			this.timer = setTimeout(async () => {
				const type = this.mode === "merge" && this.order.order_type === "Dine In" ? "Dine In" : null;
				this.orders = (await call("orders.list_orders", { search: this.search, order_type: type }).catch(() => ({ orders: [] }))).orders;
			}, 200);
		},
		async run() {
			this.busy = true;
			const name = this.order.name;
			let result;
			if (this.mode === "move") result = await attempt("floor.move_order", { order: name, table: this.target }, `Moved to table ${this.target}`);
			else if (this.mode === "merge") result = await attempt("orders.merge_orders", { order: name, target: this.target }, "Orders merged");
			else {
				const where = this.place === "table" ? { table: this.target } : this.place === "order" ? { target: this.target } : {};
				result = await attempt("orders.split_order", { order: name, picks: this.picked, ...where }, "Order split");
			}
			this.busy = false;
			if (result !== undefined) this.$emit("done", result?.target?.name || name);
		},
	},
};
</script>
