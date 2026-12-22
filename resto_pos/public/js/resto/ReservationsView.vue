<template>
	<div class="page">
		<header class="bar">
			<h1>Bookings</h1>
			<div class="day">
				<button class="icon-btn" aria-label="Day before" @click="shift(-1)"><Icon name="back" /></button>
				<label><span class="sr">Date</span><input v-model="date" type="date" @change="load" /></label>
				<button class="icon-btn" aria-label="Day after" @click="shift(1)"><Icon name="next" /></button>
			</div>
			<div class="spacer"></div>
			<button class="btn primary" @click="edit(null)"><Icon name="plus" />New booking</button>
		</header>

		<div v-if="!rows" class="skeleton-grid"><i v-for="n in 4" :key="n"></i></div>
		<div v-else-if="!rows.length" class="empty"><h2>No bookings on this day</h2><p>Add one and the table shows as reserved before the guests arrive.</p></div>
		<div v-else class="bookings">
			<article v-for="row in rows" :key="row.name" class="booking" :class="row.status.replace(' ', '')">
				<div class="when"><b>{{ row.from_time.slice(11) }}</b><small>to {{ row.to_time.slice(11) }}</small></div>
				<div class="grow">
					<h2>{{ row.customer_name }}</h2>
					<p>{{ row.guests }} guests · {{ row.table_no ? `Table ${row.table_no}` : "No table yet" }}<template v-if="row.phone"> · <a :href="`tel:${row.phone}`">{{ row.phone }}</a></template></p>
					<p v-if="row.notes" class="muted">{{ row.notes }}</p>
				</div>
				<div v-if="row.status === 'Booked'" class="booking-actions">
					<button v-if="row.table_no && $can('take_order') && isToday" class="btn primary" @click="seat(row)">Seat</button>
					<button class="btn" @click="edit(row)">Edit</button>
					<button class="btn" @click="setStatus(row, 'No Show')">No show</button>
					<button class="btn danger" @click="setStatus(row, 'Cancelled')">Cancel</button>
				</div>
				<span v-else class="pill">{{ row.status }}</span>
			</article>
		</div>

		<Sheet v-if="form" :title="form.name ? 'Edit booking' : 'New booking'" @close="form = null">
			<div class="form">
				<div class="two">
					<label>Date<input v-model="form.date" type="date" @change="findTables" /></label>
					<label>Time<input v-model="form.time" type="time" step="300" @change="findTables" /></label>
				</div>
				<div class="two">
					<label>Guests<input v-model.number="form.guests" type="number" min="1" inputmode="numeric" @input="findTables" /></label>
					<label>Length<select v-model.number="form.minutes" @change="findTables"><option v-for="n in lengths" :key="n" :value="n">{{ n / 60 >= 1 ? `${Math.floor(n / 60)} h ${n % 60 ? `${n % 60} min` : ""}` : `${n} min` }}</option></select></label>
				</div>
				<div class="two">
					<label>Guest name<input v-model="form.customer_name" /></label>
					<label>Phone<input v-model="form.phone" type="tel" /></label>
				</div>
				<fieldset>
					<legend>Table free at that time</legend>
					<div class="table-picks">
						<button v-for="row in tables" :key="row.name" type="button" class="num" :class="{ on: form.table_no === row.name, tight: !row.fits }" :aria-pressed="form.table_no === row.name" @click="form.table_no = form.table_no === row.name ? null : row.name">{{ row.name }}<small>{{ row.seats }} seats</small></button>
					</div>
					<p v-if="!tables.length" class="hint">Every table is booked then. Save without a table or pick another time.</p>
				</fieldset>
				<label>Notes<textarea v-model="form.notes" rows="2" placeholder="Birthday, high chair, window seat"></textarea></label>
			</div>
			<template #actions><button class="btn primary wide" :disabled="!form.customer_name || !(form.guests > 0) || busy" @click="save">Save booking</button></template>
		</Sheet>
	</div>
</template>

<script>
import { attempt, boot, call, go, isoDate, onChange, state, toast, uid } from "./store";

export default {
	data() {
		return { date: isoDate(), rows: null, form: null, tables: [], busy: false, lengths: [...new Set([45, 60, 90, 120, 150, 180, 240, boot.reservation_minutes])].sort((a, b) => a - b) };
	},
	computed: {
		isToday() {
			return this.date === isoDate();
		},
	},
	created() {
		this.load();
		this.stop = onChange(["reservation"], this.load);
	},
	beforeUnmount() {
		this.stop();
	},
	methods: {
		async load() {
			try {
				this.rows = await call("reservations.get_day", { date: this.date });
			} catch (error) {
				toast(error.message, "bad");
			}
		},
		shift(days) {
			const date = new Date(this.date + "T12:00");
			date.setDate(date.getDate() + days);
			this.date = isoDate(date);
			this.load();
		},
		edit(row) {
			if (row) {
				const minutes = (new Date(row.to_time.replace(" ", "T")) - new Date(row.from_time.replace(" ", "T"))) / 60000;
				if (!this.lengths.includes(minutes)) this.lengths = [...this.lengths, minutes].sort((a, b) => a - b);
				this.form = { ...row, date: row.from_time.slice(0, 10), time: row.from_time.slice(11), minutes };
			} else {
				const next = new Date(Math.ceil(Date.now() / 1800000) * 1800000 + 1800000);
				this.form = { date: this.isToday ? isoDate(next) : this.date, time: this.isToday ? next.toTimeString().slice(0, 5) : "19:30", guests: 2, minutes: boot.reservation_minutes, customer_name: "", phone: "", notes: "", table_no: null };
			}
			this.findTables();
		},
		async findTables() {
			const { date, time, minutes, guests, name } = this.form;
			if (!date || !time) return;
			this.tables = await call("reservations.free_tables", { from_time: `${date} ${time}`, minutes, guests: guests || 1, exclude: name }).catch(() => []);
			if (this.form && !this.tables.some((row) => row.name === this.form.table_no)) this.form.table_no = null;
		},
		async save() {
			this.busy = true;
			const { date, time, ...rest } = this.form;
			const saved = await attempt("reservations.save", { details: { ...rest, from_time: `${date} ${time}` } }, "Booking saved");
			this.busy = false;
			if (saved === undefined) return;
			this.form = null;
			this.date = date;
			this.load();
		},
		async setStatus(row, status) {
			await attempt("reservations.set_status", { name: row.name, status }, status === "No Show" ? "Marked as no show" : "Booking cancelled");
			this.load();
		},
		seat(row) {
			state.draft = { order_type: "Dine In", table_no: row.table_no, guests: row.guests, customer_name: row.customer_name, phone: row.phone, reservation: row.name, client_id: uid() };
			go("order", "new");
		},
	},
};
</script>
