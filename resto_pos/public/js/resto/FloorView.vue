<template>
	<div class="page floor">
		<header class="bar">
			<h1>Tables</h1>
			<div class="tabs" role="tablist">
				<button v-for="name in floors" :key="name" role="tab" :aria-selected="floor === name" :class="{ on: floor === name }" @click="pickFloor(name)">
					{{ name }} <small>{{ freeCount(name) }} free</small>
				</button>
			</div>
			<div class="spacer"></div>
			<button v-if="$can('take_order')" class="btn" @click="startCounter('Take Away')"><Icon name="bag" />Take away</button>
			<button v-if="$can('take_order')" class="btn" @click="startCounter('Online')"><Icon name="globe" />Online</button>
		</header>

		<ul class="legend" aria-label="Table colours">
			<li v-for="row in legend" :key="row.tone"><i :class="row.tone"></i>{{ row.label }} <b>{{ row.count }}</b></li>
			<li class="legend-toggle">
				<button class="chip" :aria-pressed="layout === 'plan'" @click="setLayout(layout === 'plan' ? 'grid' : 'plan')">{{ layout === "plan" ? "Show as list" : "Show floor plan" }}</button>
			</li>
		</ul>

		<div v-if="!loaded" class="skeleton-grid"><i v-for="n in 8" :key="n"></i></div>
		<div v-else-if="!visible.length" class="empty">
			<h2>No tables here yet</h2>
			<p>Draw the floor plan and the tables appear on every device.</p>
			<button v-if="$can('edit_layout')" class="btn primary" @click="go('layout')">Edit floor plan</button>
		</div>

		<div v-else ref="canvas" class="plan" :class="`as-${layout}`">
			<div class="plan-inner" :style="planStyle">
				<button
					v-for="table in visible"
					:key="table.name"
					class="table-btn"
					:class="{ long: table.width > table.height * 1.3 }"
					:style="layout === 'plan' ? spot(table) : null"
					:aria-label="describe(table)"
					@click="tap(table)"
				>
					<TableShape :shape="table.shape" :seats="table.seats" :width="table.width" :height="table.height" :tone="table.tone" :taken="table.guests" :joined="!!table.joined_to">
						<strong>{{ table.name }}</strong>
						<template v-if="table.main.orders.length">
							<span class="tbl-meta">{{ table.guests }}/{{ table.seats }}<template v-if="table.main.orders.length > 1"> · {{ table.main.orders.length }} parties</template></span>
							<span v-if="table.wait !== null" class="timer" :class="table.waitTone">{{ $clock(table.wait) }}</span>
							<span v-else class="tbl-meta">{{ $money(table.total) }}</span>
						</template>
						<span v-else-if="table.joined_to" class="tbl-meta">with {{ table.joined_to }}</span>
						<span v-else-if="table.tone === 'dirty'" class="tbl-meta">Clean</span>
						<span v-else-if="table.reservation" class="tbl-meta">{{ time(table.reservation.from_time) }} · {{ table.reservation.guests }}</span>
						<span v-else class="tbl-meta">{{ table.seats }} seats</span>
					</TableShape>
				</button>
			</div>
		</div>

		<TableSheet v-if="picked" :table="picked" :tables="tables" @close="pickedName = null" @changed="load" />
		<Sheet v-if="counter" :title="counter.order_type === 'Online' ? 'New online order' : 'New take away order'" @close="counter = null">
			<GuestForm v-model="counter" />
			<template #actions><button class="btn primary wide" :disabled="counter.order_type === 'Online' && !counter.channel" @click="openCounter">Choose dishes</button></template>
		</Sheet>
	</div>
</template>

<script>
import { ageing, boot, call, go, heat, onChange, read, state, toast, uid, write } from "./store";
import GuestForm from "./GuestForm.vue";
import TableShape from "./TableShape.vue";
import TableSheet from "./TableSheet.vue";

const LABELS = { free: "Free", reserved: "Reserved", seated: "Seated", cooking: "In kitchen", ready: "Ready to serve", served: "Eating", dirty: "Needs cleaning" };

export default {
	components: { GuestForm, TableShape, TableSheet },
	data() {
		return {
			raw: [],
			loaded: false,
			loadedAt: 0,
			floors: boot.floors,
			floor: read("floor") && boot.floors.includes(read("floor")) ? read("floor") : boot.floors[0],
			layout: read("floor-layout") || (window.innerWidth < 720 ? "grid" : "plan"),
			pickedName: null,
			counter: null,
			scale: 1,
		};
	},
	computed: {
		tables() {
			const byName = Object.fromEntries(this.raw.map((row) => [row.name, row]));
			return this.raw.map((row) => {
				const main = byName[row.joined_to] || row;
				const waits = main.orders.filter((order) => order.waiting_seconds !== null);
				const wait = waits.length ? ageing(Math.max(...waits.map((order) => order.waiting_seconds)), this.loadedAt) : null;
				return {
					...row,
					main,
					wait,
					waitTone: wait === null ? "" : heat(wait),
					guests: row.joined_to ? 0 : main.orders.reduce((sum, order) => sum + order.guests, 0),
					total: main.orders.reduce((sum, order) => sum + order.total, 0),
					tone: this.tone(main),
				};
			});
		},
		visible() {
			return this.tables.filter((row) => row.floor === this.floor);
		},
		picked() {
			return this.tables.find((row) => row.name === this.pickedName);
		},
		legend() {
			return Object.entries(LABELS).map(([tone, label]) => ({ tone, label, count: this.visible.filter((row) => row.tone === tone).length }));
		},
		planSize() {
			return {
				w: Math.max(400, ...this.visible.map((row) => row.pos_x + row.width)) + 50,
				h: Math.max(300, ...this.visible.map((row) => row.pos_y + row.height)) + 50,
			};
		},
		planStyle() {
			if (this.layout !== "plan") return null;
			return { width: this.planSize.w * this.scale + "px", height: this.planSize.h * this.scale + "px" };
		},
	},
	created() {
		this.load();
		this.stop = onChange(["floor", "order", "payment", "kitchen", "reservation"], this.load);
		// A reservation starts holding its table by the clock, without any change on the server.
		this.timer = setInterval(this.load, 60000);
	},
	mounted() {
		this.observer = new ResizeObserver(this.fit);
		this.observer.observe(this.$el);
	},
	beforeUnmount() {
		this.stop();
		clearInterval(this.timer);
		this.observer.disconnect();
	},
	methods: {
		go,
		async load() {
			try {
				const result = await call("floor.get_floor");
				this.raw = result.tables.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
				this.loadedAt = Date.now();
				this.loaded = true;
				this.$nextTick(this.fit);
			} catch (error) {
				if (!this.loaded) toast(error.message, "bad");
			}
		},
		fit() {
			const canvas = this.$refs.canvas;
			if (!canvas?.clientWidth) return;
			// Show the whole floor when it stays readable, and scroll when it would not.
			const fit = Math.min((canvas.clientWidth - 8) / this.planSize.w, (canvas.clientHeight - 8) / this.planSize.h);
			this.scale = Math.min(1.45, Math.max(0.75, fit));
		},
		spot(table) {
			return {
				left: (table.pos_x - 16) * this.scale + "px",
				top: (table.pos_y - 16) * this.scale + "px",
				width: (table.width + 32) * this.scale + "px",
			};
		},
		tone(table) {
			if (table.orders.length) {
				const states = table.orders.map((order) => order.status);
				if (states.includes("Ready")) return "ready";
				if (states.includes("In Kitchen")) return "cooking";
				if (states.includes("Served")) return "served";
				return "seated";
			}
			if (table.needs_cleaning) return "dirty";
			return table.reservation?.holding ? "reserved" : "free";
		},
		describe(table) {
			return `Table ${table.name}, ${table.seats} seats, ${LABELS[table.tone]}`;
		},
		time(value) {
			return value.slice(11, 16);
		},
		freeCount(floor) {
			return this.tables.filter((row) => row.floor === floor && row.tone === "free").length;
		},
		pickFloor(name) {
			this.floor = name;
			write("floor", name);
			this.$nextTick(this.fit);
		},
		setLayout(layout) {
			this.layout = layout;
			write("floor-layout", layout);
			this.$nextTick(this.fit);
		},
		tap(table) {
			const main = table.main;
			if (main.orders.length === 1 && !main.needs_cleaning) go("order", main.orders[0].name);
			else this.pickedName = main.name;
		},
		startCounter(order_type) {
			this.counter = { order_type, channel: order_type === "Online" && boot.channels.length === 1 ? boot.channels[0] : "", customer_name: "", phone: "", address: "", channel_ref: "" };
		},
		openCounter() {
			state.draft = { ...this.counter, guests: 1, client_id: uid() };
			go("order", "new");
		},
	},
};
</script>
