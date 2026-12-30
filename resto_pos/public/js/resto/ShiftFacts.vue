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
		<p v-if="shift.closing_note" class="hint">Closing note: {{ shift.closing_note }}</p>
		<p v-if="shift.approval_note" class="hint">Approval: {{ shift.approval_note }}</p>
	</div>
</template>

<script>
export default {
	props: { shift: { type: Object, required: true } },
	computed: {
		closed() {
			return this.shift.status !== "Open";
		},
	},
};
</script>
