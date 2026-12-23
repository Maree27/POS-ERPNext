<template>
	<SeatMove v-if="moving" :order="moving" @close="moving = null" @done="moved" />
	<Sheet v-else :title="`Table ${table.name}`" :subtitle="`${table.shape}, ${table.seats + joinedSeats} seats${joinedHere.length ? `, joined with ${joinedHere.join(', ')}` : ''}`" @close="$emit('close')">
		<div v-if="table.needs_cleaning && !table.orders.length" class="call-out">
			<p>The guests have left and paid.</p>
			<button class="btn primary wide" @click="clean"><Icon name="broom" />Table is clean</button>
		</div>

		<template v-else-if="!mode">
			<div v-if="table.orders.length" class="menu-list">
				<button v-for="order in table.orders" :key="order.name" @click="go('order', order.name)">
					<span class="party">{{ order.party }}</span>
					<span class="grow"><b>{{ order.customer_name || `Party ${order.party}` }}</b><small>#{{ order.token }} · {{ order.guests }} guests · {{ order.status }}</small></span>
					<b>{{ $money(order.total) }}</b>
				</button>
			</div>

			<div v-if="table.reservation" class="call-out plum">
				<div class="row"><span class="slot">{{ table.reservation.from_time.slice(11, 16) }}</span><span class="grow"><b>{{ table.reservation.customer_name }}</b><small>{{ table.reservation.guests }} guests · {{ untilThen(table.reservation.minutes) }}</small></span></div>
				<button v-if="$can('take_order') && !table.orders.length" class="btn wide" @click="seat(table.reservation)">Seat this booking</button>
			</div>

			<template v-if="$can('take_order')">
				<h3>{{ table.orders.length ? "Seat another party here" : "How many guests?" }}</h3>
				<div v-if="freeParts.length > 1" class="seg wide"><button v-for="letter in freeParts" :key="letter" :class="{ on: party === letter }" @click="party = letter">Side {{ letter }}</button></div>
				<div class="stepper-row">
					<button v-for="n in quick" :key="n" class="num" :class="{ on: guests === n }" :aria-pressed="guests === n" @click="guests = n">{{ n }}</button>
					<label class="num-input"><span class="sr">Number of guests</span><input v-model.number="guests" type="number" min="1" max="999" inputmode="numeric" /></label>
				</div>
				<p v-if="guests > free" class="hint">That is more than the {{ free }} free seats here. You can still seat them.</p>
				<button class="btn primary wide" :disabled="!(guests >= 1)" @click="seat(null)">{{ table.orders.length ? "Start a separate order" : "Take the order" }}</button>
			</template>

			<div v-if="$can('move_order')" class="join">
				<h3>Change this table</h3>
				<div class="menu-list">
					<button v-for="order in movable" :key="order.name" :disabled="busy" @click="move(order)"><Icon name="move" /><span class="grow">{{ movable.length > 1 ? `Move party ${order.party} to another table` : "Move guests to another table" }}<small>Everyone, or only one of them with their dishes</small></span></button>
					<button @click="mode = 'join'"><Icon name="link" /><span class="grow">Join with other tables<small>For a group that needs more than one table</small></span></button>
					<button v-if="joinedHere.length" @click="separate"><Icon name="move" /><span class="grow">Pull tables apart<small>{{ joinedHere.join(", ") }} {{ joinedHere.length === 1 ? "becomes its own table" : "become their own tables" }} again</small></span></button>
					<button v-else-if="!table.split_into" @click="mode = 'split'"><Icon name="split" /><span class="grow">Split this table<small>Two parties at one table, each with their own order</small></span></button>
					<button v-else-if="table.orders.length < 2" @click="split(0)"><Icon name="check" /><span class="grow">Make it one table again</span></button>
				</div>
			</div>
		</template>

		<template v-else-if="mode === 'split'">
			<p class="hint">Each side gets its own order, kitchen tickets and bill. {{ table.orders.length ? "The guests already here keep side " + table.orders[0].party + "." : "" }}</p>
			<div class="split-choices">
				<button v-for="n in 3" :key="n" class="option" @click="split(n + 1)"><TableShape :shape="table.shape" :seats="table.seats" :width="table.width" :height="table.height" :sections="preview(n + 1)" /><span>Into {{ n + 1 }}</span></button>
			</div>
			<button class="btn wide" @click="mode = null">Back</button>
		</template>

		<template v-else>
			<p class="hint">Pick the tables that are pushed together with {{ table.name }}.</p>
			<div class="table-picks">
				<button v-for="row in joinable" :key="row.name" class="num" :class="{ on: others.includes(row.name) }" :aria-pressed="others.includes(row.name)" @click="toggle(row.name)">{{ row.name }}<small>{{ row.orders.length ? "Guests" : `${row.seats} seats` }}</small></button>
			</div>
			<p v-if="!joinable.length" class="hint">No other table on this floor is ready to join.</p>
			<div v-if="withGuests > 1" class="option-grid one">
				<button type="button" class="option" :class="{ on: oneBill }" :aria-pressed="oneBill" @click="oneBill = true"><span class="grow">One order for everyone<small>The orders of these tables become one bill</small></span></button>
				<button type="button" class="option" :class="{ on: !oneBill }" :aria-pressed="!oneBill" @click="oneBill = false"><span class="grow">Keep separate orders<small>They sit together and pay apart</small></span></button>
			</div>
			<div class="foot-actions"><button class="btn" @click="mode = null">Back</button><button class="btn primary grow" :disabled="!others.length || busy" @click="join">{{ others.length ? `Join ${[table.name, ...others].join(" + ")}` : "Join tables" }}</button></div>
		</template>
	</Sheet>
</template>

<script>
import { attempt, go, state, uid } from "./store";
import SeatMove from "./SeatMove.vue";
import TableShape from "./TableShape.vue";
import { untilThen } from "./rules";

const letters = (count) => Array.from({ length: count }, (_, index) => String.fromCharCode(65 + index));

export default {
	components: { SeatMove, TableShape },
	props: { table: { type: Object, required: true }, tables: { type: Array, required: true } },
	emits: ["close", "changed"],
	data() {
		return { guests: Math.min(2, this.table.seats), others: [], mode: null, moving: null, oneBill: true, party: "", busy: false };
	},
	computed: {
		joinedHere() {
			return this.tables.filter((row) => row.joined_to === this.table.name).map((row) => row.name);
		},
		movable() {
			return this.table.orders.filter((order) => !order.local);
		},
		joinedSeats() {
			return this.tables.filter((row) => row.joined_to === this.table.name).reduce((sum, row) => sum + row.seats, 0);
		},
		free() {
			return Math.max(0, this.table.seats + this.joinedSeats - this.table.orders.reduce((sum, order) => sum + order.guests, 0));
		},
		freeParts() {
			return this.table.sections.filter((row) => !row.order).map((row) => row.party);
		},
		quick() {
			return Array.from({ length: Math.min(8, Math.max(4, this.table.seats)) }, (_, i) => i + 1);
		},
		joinable() {
			return this.tables.filter((row) => row.floor === this.table.floor && row.name !== this.table.name && !row.joined_to && !row.needs_cleaning && !row.orders.some((order) => order.local));
		},
		withGuests() {
			return [this.table, ...this.tables.filter((row) => this.others.includes(row.name))].reduce((sum, row) => sum + row.orders.length, 0);
		},
	},
	created() {
		this.party = this.freeParts[0] || "";
	},
	methods: {
		untilThen,
		go,
		preview(count) {
			return letters(count).map((party) => ({ party, tone: "free" }));
		},
		toggle(name) {
			this.others = this.others.includes(name) ? this.others.filter((row) => row !== name) : [...this.others, name];
		},
		seat(booking) {
			state.draft = {
				order_type: "Dine In",
				table_no: this.table.name,
				party: this.party,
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
			this.busy = true;
			const result = await promise;
			this.busy = false;
			if (result !== undefined) {
				this.$emit("changed");
				this.$emit("close");
			}
		},
		async move(order) {
			this.busy = true;
			this.moving = (await attempt("orders.get_order", { name: order.name })) || null;
			this.busy = false;
		},
		moved() {
			this.$emit("changed");
			this.$emit("close");
		},
		clean() {
			this.done(attempt("floor.clean_table", { table: this.table.name }));
		},
		split(parts) {
			this.done(attempt("floor.split_table", { table: this.table.name, parts }, parts ? `Table ${this.table.name} is split into ${parts}` : `Table ${this.table.name} is whole again`));
		},
		join() {
			this.done(attempt("floor.join_tables", { table: this.table.name, others: this.others, one_bill: this.oneBill ? 1 : 0 }, "Tables joined"));
		},
		separate() {
			this.done(attempt("floor.separate_tables", { table: this.table.name }, "Tables are apart again"));
		},
	},
};
</script>
