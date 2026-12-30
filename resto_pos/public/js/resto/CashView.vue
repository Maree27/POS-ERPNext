<template>
	<div class="page">
		<header class="bar"><h1>Shift</h1></header>
		<div v-if="!data" class="skeleton-grid"><i v-for="n in 3" :key="n"></i></div>
		<template v-else>
			<section v-if="data.open" class="drawer">
				<div class="drawer-head">
					<div><small>Cash that should be in the drawer</small><strong>{{ $money(cashNow) }}</strong><span>Opened by {{ data.open.cashier }}, {{ data.open.opened_at }}</span></div>
					<div class="foot-actions">
						<button class="btn" @click="start('In')">Cash in</button><button class="btn" @click="start('Out')">Cash out</button><button class="btn primary" @click="startClose">Close shift</button><button class="btn" @click="printReport(data.open)"><Icon name="print" />Report so far</button>
					</div>
				</div>
				<ShiftFacts :shift="data.open" />
			</section>
			<section v-else class="empty">
				<h2>The shift is not open</h2>
				<p>Count the cash in the drawer and enter it. Then everyone can take orders and payments.</p>
				<form class="inline-form" @submit.prevent="open"><label>Opening cash<input v-model="opening" type="number" min="0" step="any" inputmode="decimal" required /></label><button class="btn primary" :disabled="busy">Open shift</button></form>
				<NoteCounter @total="(value) => (opening = value)" />
			</section>

			<section v-if="$can('approve_shift') || data.past.length">
				<h2 class="section-title">{{ $can("approve_shift") ? "Shifts" : "My previous shifts" }}</h2>
				<p v-if="!list.length" class="muted">Closed shifts wait here for approval.</p>
				<div class="menu-list boxed">
					<button v-for="row in list" :key="row.name" @click="picked = row">
						<span class="grow"><b>{{ row.cashier }}</b><small>{{ row.opened_at }}{{ row.closed_at ? ` to ${row.closed_at.slice(11)}` : "" }}</small></span>
						<b v-if="row.status !== 'Open'" :class="row.difference < 0 ? 'bad' : row.difference > 0 ? 'warn' : 'good'">{{ row.difference ? $money(row.difference) : "Exact" }}</b>
						<span class="pill" :class="row.status">{{ row.status === "Closed" ? "To approve" : row.status }}</span>
					</button>
				</div>
			</section>
		</template>

		<Sheet v-if="moving" :title="moving === 'In' ? 'Cash in' : 'Cash out'" @close="moving = null">
			<div class="form"><label>Amount<input v-model="amount" type="number" min="0" step="any" inputmode="decimal" /></label><label>Reason<input v-model="reason" maxlength="140" :placeholder="moving === 'In' ? 'Change from the office' : 'Bank drop, vegetables, gas'" /></label></div>
			<template #actions><button class="btn primary wide" :disabled="busy || !(Number(amount) > 0) || !reason.trim()" @click="move">Save</button></template>
		</Sheet>
		<Sheet v-if="closing" :title="closing.name === data.open?.name ? 'Close shift' : `Close shift of ${closing.cashier}`" subtitle="Count what you really have." @close="closing = null">
			<p v-if="outbox.rows.length" class="call-out red">Some orders or payments are still on this device. Wait until they are sent, or the count will not match.</p>
			<p v-if="data.open_orders" class="hint">{{ data.open_orders === 1 ? "1 order is" : `${data.open_orders} orders are` }} still open. {{ data.open_orders === 1 ? "It waits" : "They wait" }} for the next shift. Nobody can take orders or payments until that is open.</p>
			<NoteCounter @total="(value) => (counted[cashMode] = value)" />
			<div class="form">
				<label v-for="(expected, mode) in closing.expected" :key="mode">{{ mode }} counted<input v-model="counted[mode]" type="number" step="any" inputmode="decimal" /><small v-if="counted[mode] !== '' && counted[mode] !== undefined" :class="gap(mode) ? 'bad' : 'good'">{{ gap(mode) ? `${$money(Math.abs(gap(mode)))} ${gap(mode) < 0 ? "short" : "over"}` : "Matches" }}</small></label>
				<label>Note<textarea v-model="note" rows="2"></textarea></label>
			</div>
			<template #actions><button class="btn primary wide" :disabled="busy || !allCounted || outbox.rows.length > 0" @click="close">Close shift</button></template>
		</Sheet>
		<Sheet v-if="picked" :title="picked.cashier" :subtitle="picked.opened_at" @close="picked = null">
			<ShiftFacts :shift="picked" />
			<button class="btn wide" @click="printReport(picked)"><Icon name="print" />Print shift report</button>
			<div v-if="picked.status === 'Closed' && !picked.mine" class="form"><label>Approval note<input v-model="note" maxlength="140" /></label><button class="btn primary wide" :disabled="busy" @click="approve">Approve shift</button></div>
			<p v-else-if="picked.status === 'Closed'" class="hint">Someone else must approve your own shift.</p>
			<button v-if="picked.status === 'Open' && picked.name !== data.open?.name" class="btn wide" @click="startClose(picked)">Close this shift</button>
		</Sheet>
	</div>
</template>

<script>
import { attempt, boot, call, onChange, state, toast } from "./store";
import { outbox } from "./offline";
import { printShift } from "./print";
import NoteCounter from "./NoteCounter.vue";
import ShiftFacts from "./ShiftFacts.vue";

export default {
	components: { NoteCounter, ShiftFacts },
	data: () => ({ outbox, data: null, opening: "", moving: null, amount: "", reason: "", closing: null, counted: {}, note: "", picked: null, busy: false }),
	computed: {
		cashMode() {
			return boot.payment_modes.find((row) => row.type === "Cash")?.mode;
		},
		list() {
			return this.data.team.length ? this.data.team : this.data.past || [];
		},
		cashNow() {
			return this.data.open.expected[this.cashMode] || 0;
		},
		allCounted() {
			return Object.keys(this.closing.expected).every((mode) => this.counted[mode] !== undefined && this.counted[mode] !== "");
		},
	},
	created() {
		this.load();
		this.stop = onChange(["payment", "shift"], this.load, 1000);
	},
	beforeUnmount() {
		this.stop();
	},
	methods: {
		async load() {
			try {
				this.data = { past: [], ...(await call("shifts.get_shifts")) };
				state.shiftOpen = !!this.data.open;
			} catch (error) {
				toast(error.message, "bad");
			}
		},
		async run(method, args, success) {
			this.busy = true;
			const result = await attempt("shifts." + method, args, success);
			this.busy = false;
			if (result === undefined) return false;
			Object.assign(this, { moving: null, closing: null, picked: null, note: "" });
			await this.load();
			return true;
		},
		open() {
			this.run("open_shift", { opening_float: Number(this.opening) || 0 }, "Shift open. Everyone can take orders now.");
		},
		start(direction) {
			Object.assign(this, { moving: direction, amount: "", reason: "" });
		},
		move() {
			this.run("move_cash", { shift: this.data.open.name, direction: this.moving, amount: Number(this.amount), reason: this.reason }, "Saved");
		},
		startClose(shift) {
			this.closing = shift?.name ? shift : this.data.open;
			this.picked = null;
			this.counted = {};
		},
		gap(mode) {
			return Math.round((Number(this.counted[mode]) - this.closing.expected[mode]) * 100) / 100;
		},
		async printReport(shift) {
			const report = await attempt("shifts.report", { shift: shift.name });
			if (report) printShift(report);
		},
		close() {
			this.run("close_shift", { shift: this.closing.name, counted: this.counted, note: this.note }, "Shift closed. Someone else can approve it now.");
		},
		approve() {
			this.run("approve_shift", { shift: this.picked.name, note: this.note }, "Shift approved");
		},
	},
};
</script>
