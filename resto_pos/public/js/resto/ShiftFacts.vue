<template>
	<div class="shift-facts">
		<table class="data">
			<thead><tr><th>Mode</th><th class="r">Expected</th><template v-if="closed"><th class="r">Counted</th><th class="r">Difference</th></template></tr></thead>
			<tbody><tr v-for="(amount, mode) in shift.expected" :key="mode"><td>{{ mode }}</td><td class="r">{{ $money(amount) }}</td><template v-if="closed"><td class="r">{{ $money(shift.counted[mode]) }}</td><td class="r"><b :class="shift.counted[mode] < amount ? 'bad' : 'good'">{{ $money(shift.counted[mode] - amount) }}</b></td></template></tr></tbody>
		</table>
		<ul class="plain">
			<li>Opening cash<b>{{ $money(shift.opening_float) }}</b></li>
			<li v-for="(row, index) in shift.movements" :key="index"><span>{{ row.reason }} <small class="muted">{{ row.at.slice(11) }}</small></span><b>{{ row.direction === "In" ? "+" : "−" }}{{ $money(row.amount) }}</b></li>
		</ul>
		<ul v-if="shift.opening_entry || shift.entry_error" class="plain">
			<li v-if="shift.opening_entry">POS Opening Entry<a v-if="boot.desk" :href="`/desk/pos-opening-entry/${shift.opening_entry}`" @click="toDesk"><b>{{ shift.opening_entry }}</b></a><b v-else>{{ shift.opening_entry }}</b></li>
			<li v-if="shift.closing_entry">POS Closing Entry<a v-if="boot.desk" :href="`/desk/pos-closing-entry/${shift.closing_entry}`" @click="toDesk"><b>{{ shift.closing_entry }}</b></a><b v-else>{{ shift.closing_entry }}</b></li>
			<li v-if="shift.entry_error" class="warn">{{ shift.entry_error }}</li>
		</ul>
		<p v-if="shift.closed_by" class="hint">Closed by {{ shift.closed_by }}</p>
		<p v-if="shift.closing_note" class="hint">Closing note: {{ shift.closing_note }}</p>
		<p v-if="shift.approval_note" class="hint">Approval: {{ shift.approval_note }}</p>
	</div>
</template>

<script>
import { boot, toDesk } from "./store";

export default {
	data: () => ({ boot }),
	methods: { toDesk },
	props: { shift: { type: Object, required: true } },
	computed: {
		closed() {
			return this.shift.status !== "Open";
		},
	},
};
</script>
