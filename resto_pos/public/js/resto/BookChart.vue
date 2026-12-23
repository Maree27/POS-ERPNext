<template>
	<div class="book" :style="{ '--hour': `${100 / hours}%` }">
		<div class="book-grid">
			<div class="book-row book-head">
				<b><small>Table</small></b>
				<div class="lane"><span v-for="n in hours" :key="n" :style="{ left: `${((n - 1) / hours) * 100}%` }">{{ label(first + n - 1) }}</span></div>
			</div>
			<div v-for="row in lanes" :key="row.name || 'none'" class="book-row">
				<b>{{ row.name || "No table" }}<small v-if="row.name">{{ row.seats }} seats</small></b>
				<div class="lane" @click.self="add(row, $event)">
					<button v-for="booking in row.bookings" :key="booking.name" class="block" :class="booking.status.replace(' ', '')" :style="place(booking)" :title="`${booking.customer_name}, ${booking.guests} guests, ${booking.from_time.slice(11)} to ${booking.to_time.slice(11)}, ${booking.status}`" @click="$emit('pick', booking)">{{ booking.customer_name }}<small>{{ booking.from_time.slice(11) }} · {{ booking.guests }} guests</small></button>
					<i v-if="nowAt !== null" class="now-line" :style="{ left: `${nowAt}%` }"></i>
				</div>
			</div>
		</div>
	</div>
</template>

<script>
import { isoDate, now } from "./store";

const HOUR = 3600000;

/** The bookings of one day, with a row for each table and time from left to right. */
export default {
	props: { date: { type: String, required: true }, bookings: { type: Array, required: true }, tables: { type: Array, required: true } },
	emits: ["pick", "add"],
	computed: {
		shown() {
			return this.bookings.filter((row) => !["Cancelled", "No Show"].includes(row.status));
		},
		dayStart() {
			return new Date(this.date + "T00:00").getTime();
		},
		first() {
			const starts = this.shown.map((row) => this.at(row.from_time));
			if (this.date === isoDate()) starts.push((now.value - this.dayStart) / HOUR);
			return Math.max(0, Math.min(16, Math.floor(Math.min(...starts, 16))));
		},
		hours() {
			const last = Math.max(24, ...this.shown.map((row) => Math.ceil(this.at(row.to_time))));
			return last - this.first;
		},
		nowAt() {
			const at = ((now.value - this.dayStart) / HOUR - this.first) / this.hours;
			return at >= 0 && at <= 1 ? at * 100 : null;
		},
		lanes() {
			const names = new Set(this.tables.map((row) => row.name));
			const loose = this.shown.filter((row) => !names.has(row.table_no));
			const rows = [...this.tables].sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true })).map((row) => ({ ...row, bookings: this.shown.filter((booking) => booking.table_no === row.name) }));
			return loose.length ? [{ name: "", bookings: loose }, ...rows] : rows;
		},
	},
	methods: {
		/** Hours since the start of the day. */
		at(time) {
			return (new Date(time.replace(" ", "T")).getTime() - this.dayStart) / HOUR;
		},
		label(hour) {
			return `${String(hour % 24).padStart(2, "0")}:00`;
		},
		place(row) {
			const from = this.at(row.from_time);
			return { left: `${((from - this.first) / this.hours) * 100}%`, width: `calc(${((this.at(row.to_time) - from) / this.hours) * 100}% - 3px)` };
		},
		add(row, event) {
			const half = Math.floor((this.first + (event.offsetX / event.currentTarget.clientWidth) * this.hours) * 2);
			if (half < 48) this.$emit("add", { table_no: row.name || null, time: `${String(Math.floor(half / 2)).padStart(2, "0")}:${half % 2 ? "30" : "00"}` });
		},
	},
};
</script>
