<template>
	<Sheet :title="`Table ${table.name}`" :subtitle="`${table.shape}, ${table.seats} seats`" @close="$emit('close')">
		<div v-if="table.needs_cleaning && !table.orders.length" class="call-out">
			<p>The guests have left and paid.</p>
			<button class="btn primary wide" @click="clean"><Icon name="broom" />Table is clean</button>
		</div>

		<template v-else>
			<div v-if="table.orders.length" class="menu-list">
				<button v-for="order in table.orders" :key="order.name" @click="go('order', order.name)">
					<span class="party">{{ order.party }}</span>
					<span class="grow"><b>{{ order.customer_name || `Party ${order.party}` }}</b><small>#{{ order.token }} · {{ order.guests }} guests · {{ order.status }}</small></span>
					<b>{{ $money(order.total) }}</b>
				</button>
			</div>

			<div v-if="table.reservation" class="call-out blue">
				<p><b>{{ table.reservation.customer_name }}</b>, {{ table.reservation.guests }} guests at {{ table.reservation.from_time.slice(11, 16) }}</p>
				<button v-if="$can('take_order') && !table.orders.length" class="btn wide" @click="seat(table.reservation)">Seat this booking</button>
			</div>

			<template v-if="$can('take_order')">
				<h3>{{ table.orders.length ? "Split the table for another party" : "How many guests?" }}</h3>
				<div class="stepper-row">
					<button v-for="n in quick" :key="n" class="num" :class="{ on: guests === n }" :aria-pressed="guests === n" @click="guests = n">{{ n }}</button>
					<label class="num-input"><span class="sr">Number of guests</span><input v-model.number="guests" type="number" min="1" max="999" inputmode="numeric" /></label>
				</div>
				<p v-if="guests > free" class="hint">That is more than the {{ free }} free seats here. You can still seat them.</p>
				<button class="btn primary wide" :disabled="!(guests >= 1)" @click="seat(null)">{{ table.orders.length ? "Start a separate order" : "Take the order" }}</button>
			</template>

			<div v-if="$can('move_order') && !table.orders.length" class="join">
				<h3>Join tables for a large party</h3>
				<div v-if="joinedHere.length">
					<p>Joined with {{ joinedHere.join(", ") }}.</p>
					<button class="btn" @click="separate">Pull tables apart</button>
				</div>
				<div v-else class="chips">
					<button v-for="row in joinable" :key="row.name" class="chip" :class="{ on: others.includes(row.name) }" :aria-pressed="others.includes(row.name)" @click="toggle(row.name)">{{ row.name }} · {{ row.seats }}</button>
				</div>
				<button v-if="others.length" class="btn wide" @click="join"><Icon name="link" />Join {{ [table.name, ...others].join(" + ") }}</button>
			</div>
		</template>
	</Sheet>
</template>

<script>
import { attempt, go, state, uid } from "./store";

export default {
	props: { table: { type: Object, required: true }, tables: { type: Array, required: true } },
	emits: ["close", "changed"],
	data() {
		return { guests: Math.min(2, this.table.seats), others: [] };
	},
	computed: {
		free() {
			const joined = this.tables.filter((row) => row.joined_to === this.table.name).reduce((sum, row) => sum + row.seats, 0);
			return Math.max(0, this.table.seats + joined - this.table.orders.reduce((sum, order) => sum + order.guests, 0));
		},
		quick() {
			return Array.from({ length: Math.min(8, Math.max(4, this.table.seats)) }, (_, i) => i + 1);
		},
		joinable() {
			return this.tables.filter((row) => row.floor === this.table.floor && row.name !== this.table.name && row.tone === "free" && !row.joined_to);
		},
		joinedHere() {
			return this.tables.filter((row) => row.joined_to === this.table.name).map((row) => row.name);
		},
	},
	methods: {
		go,
		toggle(name) {
			this.others = this.others.includes(name) ? this.others.filter((row) => row !== name) : [...this.others, name];
		},
		seat(booking) {
			state.draft = {
				order_type: "Dine In",
				table_no: this.table.name,
				guests: booking ? booking.guests : this.guests,
				share: this.table.orders.length ? 1 : 0,
				customer_name: booking?.customer_name || "",
				phone: booking?.phone || "",
				reservation: booking?.name || null,
				client_id: uid(),
			};
			go("order", "new");
		},
		async done(promise) {
			if ((await promise) !== undefined) {
				this.$emit("changed");
				this.$emit("close");
			}
		},
		clean() {
			this.done(attempt("floor.clean_table", { table: this.table.name }));
		},
		join() {
			this.done(attempt("floor.join_tables", { table: this.table.name, others: this.others }, "Tables joined"));
		},
		separate() {
			this.done(attempt("floor.separate_tables", { table: this.table.name }));
		},
	},
};
</script>
