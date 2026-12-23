<template>
	<Sheet title="Move to another table" :subtitle="`Now at table ${order.table_no}`" @close="$emit('close')">
		<h3>Who is moving?</h3>
		<div class="option-grid one">
			<button type="button" class="option" :class="{ on: everyone }" :aria-pressed="everyone" @click="pickAll"><span class="grow">Everyone<small>The whole order goes with them</small></span><small>{{ $money(order.totals.subtotal) }}</small></button>
			<button v-for="row in people" :key="row.seat" type="button" class="option" :class="{ on: !all && who.includes(row.seat) }" :aria-pressed="!all && who.includes(row.seat)" @click="toggle(row.seat)">
				<span class="grow">Person {{ row.seat }}<small>{{ row.text }}</small></span><small>{{ $money(row.total) }}</small>
			</button>
		</div>
		<button v-if="!byDish && movable.length" type="button" class="btn wide" @click="showDishes">{{ who.length && !all ? "Change which dishes go along" : "Pick single dishes" }}</button>
		<div v-if="byDish" class="pick-list">
			<div v-for="row in movable" :key="row.name" class="pick" :class="{ on: picks[row.name] }">
				<button class="line-main" @click="setPick(row, picks[row.name] ? 0 : row.free)">
					<span>{{ row.item_name }}</span><small v-if="row.details.length">{{ row.details.join(", ") }}</small><small>{{ row.seat ? `Person ${row.seat}` : "Shared" }}</small>
				</button>
				<div class="mini-step">
					<button :aria-label="`Fewer ${row.item_name}`" :disabled="!picks[row.name]" @click="setPick(row, picks[row.name] - 1)"><Icon name="minus" /></button>
					<b>{{ picks[row.name] || 0 }}/{{ $qty(row.free) }}</b>
					<button :aria-label="`More ${row.item_name}`" :disabled="(picks[row.name] || 0) >= row.free" @click="setPick(row, (picks[row.name] || 0) + 1)"><Icon name="plus" /></button>
				</div>
			</div>
		</div>
		<p v-if="paid" class="hint">Dishes that are already paid stay on the bill of table {{ order.table_no }}.</p>

		<h3>To which table?</h3>
		<div v-if="free.length" class="table-picks">
			<button v-for="row in free" :key="row.name" class="num" :class="{ on: table === row.name }" :aria-pressed="table === row.name" @click="choose(row)">{{ row.name }}<small>{{ row.reservation ? `Booked ${row.reservation.from_time.slice(11, 16)}` : `${row.seats} seats` }}</small></button>
		</div>
		<p v-else-if="loaded" class="hint">No free table right now.</p>
		<template v-if="taken.length">
			<h3>Tables with guests</h3>
			<div class="table-picks">
				<button v-for="row in taken" :key="row.name" class="num" :class="{ on: table === row.name }" :aria-pressed="table === row.name" @click="choose(row)">{{ row.name }}<small>{{ guestsAt(row) }}/{{ row.seats }}</small></button>
			</div>
		</template>
		<template v-if="hosts.length">
			<h3 ref="pay">Table {{ table }} has guests. How will they pay?</h3>
			<div class="option-grid one">
				<button type="button" class="option" :class="{ on: join === '' }" :aria-pressed="join === ''" @click="join = ''"><span class="grow">Separate bill<small>They sit there and keep their own order</small></span></button>
				<button v-for="row in hosts" :key="row.name" type="button" class="option" :class="{ on: join === row.name }" :aria-pressed="join === row.name" @click="join = row.name"><span class="grow">Together with {{ row.customer_name || (hosts.length > 1 ? `party ${row.party}` : "the guests there") }}<small>Everything goes on order #{{ row.token }}</small></span></button>
			</div>
		</template>

		<template #actions><button class="btn primary wide" :disabled="!ready || busy" @click="run">{{ label }}</button></template>
	</Sheet>
</template>

<script>
import { attempt, call, read } from "./store";
import { printTickets } from "./print";

const ACTIVE = ["New", "Preparing", "Ready"];

export default {
	props: { order: { type: Object, required: true } },
	emits: ["close", "done"],
	data() {
		return { all: false, who: [], picks: {}, byDish: false, tables: [], loaded: false, table: null, join: null, busy: false };
	},
	computed: {
		live() {
			return this.order.items.filter((row) => row.status !== "Cancelled");
		},
		movable() {
			return this.live.filter((row) => row.free > 0);
		},
		paid() {
			return this.live.some((row) => row.free < row.qty);
		},
		people() {
			const seats = new Set(this.live.map((row) => row.seat).filter(Boolean));
			// Guests without dishes take the free numbers. Numbers stay as they are when somebody has left.
			for (let seat = 1; seats.size < (this.order.guests || 1); seat++) seats.add(seat);
			// A guest who came alone moves as "Everyone".
			if (seats.size < 2) return [];
			return [...seats].sort((a, b) => a - b).map((seat) => {
				const rows = this.live.filter((row) => row.seat === seat);
				return { seat, text: rows.map((row) => `${this.$qty(row.qty)}× ${row.item_name}`).join(", ") || "Nothing ordered yet", total: rows.reduce((sum, row) => sum + row.amount, 0) };
			});
		},
		everyone() {
			return this.all || (this.people.length > 0 && this.who.length === this.people.length);
		},
		picked() {
			return Object.entries(this.picks).filter(([, qty]) => qty > 0).map(([row, qty]) => ({ row, qty }));
		},
		open() {
			return this.tables.filter((row) => row.name !== this.order.table_no && !row.joined_to && !row.needs_cleaning);
		},
		free() {
			return this.open.filter((row) => !row.orders.length);
		},
		taken() {
			return this.open.filter((row) => row.orders.length);
		},
		hosts() {
			return this.taken.find((row) => row.name === this.table)?.orders || [];
		},
		moving() {
			return this.everyone || this.who.length > 0 || this.picked.length > 0;
		},
		ready() {
			return this.moving && this.table && (!this.hosts.length || this.join !== null);
		},
		subject() {
			if (this.everyone) return "everyone";
			if (this.who.length === 1) return `person ${this.who[0]}`;
			return this.who.length ? `${this.who.length} guests` : "the dishes";
		},
		label() {
			if (!this.moving) return "Choose who is moving";
			if (!this.table) return "Choose a table";
			if (!this.ready) return "Choose how they pay";
			return `Move ${this.subject} to ${this.table}`;
		},
	},
	async created() {
		this.all = this.people.length === 0;
		this.tables = (await attempt("floor.get_floor"))?.tables || [];
		this.loaded = true;
	},
	methods: {
		guestsAt(table) {
			return table.orders.reduce((sum, order) => sum + order.guests, 0);
		},
		pickAll() {
			this.all = true;
			this.byDish = false;
			this.who = [];
			this.picks = {};
		},
		toggle(seat) {
			this.all = false;
			const on = !this.who.includes(seat);
			this.who = on ? [...this.who, seat].sort((a, b) => a - b) : this.who.filter((row) => row !== seat);
			for (const row of this.movable) if (row.seat === seat) this.picks[row.name] = on ? row.free : 0;
		},
		showDishes() {
			this.all = false;
			this.byDish = true;
		},
		setPick(row, qty) {
			this.all = false;
			this.picks[row.name] = qty;
		},
		choose(row) {
			this.table = row.name;
			this.join = null;
			// On a phone the question about the bill is below the tables.
			this.$nextTick(() => this.$refs.pay?.scrollIntoView({ behavior: "smooth" }));
		},
		async run() {
			this.busy = true;
			const { name } = this.order;
			const target = this.join || null;
			const share = this.hosts.length ? 1 : 0;
			const said = `${this.subject[0].toUpperCase()}${this.subject.slice(1)} moved to table ${this.table}`;
			let result;
			if (!this.everyone) result = await attempt("orders.move_guests", { order: name, guests: Math.max(1, this.who.length), picks: this.picked, table: this.table, target, share }, said);
			else if (target) result = await attempt("orders.merge_orders", { order: name, target }, said);
			else result = await attempt("floor.move_order", { order: name, table: this.table, share }, said);
			this.busy = false;
			if (result === undefined) return;
			const now = result.target?.name || name;
			if (read("print-kot")) this.reprint(now);
			// Whoever stays is still the order on the screen.
			this.$emit("done", this.everyone ? now : name);
		},
		/** A kitchen without a screen gets the waiting tickets again, with the new table on them. */
		async reprint(order) {
			const tickets = await call("orders.get_tickets", { order }).catch(() => []);
			printTickets(tickets.filter((row) => row.kot_type === "New" && row.moved_from && ACTIVE.includes(row.status)));
		},
	},
};
</script>
