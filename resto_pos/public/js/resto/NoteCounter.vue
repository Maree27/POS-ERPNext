<template>
	<details v-if="notes.length" class="notes">
		<summary>Count notes and coins</summary>
		<div class="note-grid">
			<label v-for="note in notes" :key="note"><span>{{ $money(note) }} ×</span><input v-model.number="count[note]" type="number" min="0" inputmode="numeric" @input="$emit('total', total())" /></label>
		</div>
	</details>
</template>

<script>
import { boot } from "./store";

export default {
	emits: ["total"],
	data: () => ({ notes: boot.cash_notes, count: {} }),
	methods: {
		total() {
			return Math.round(this.notes.reduce((sum, note) => sum + note * (Number(this.count[note]) || 0), 0) * 100) / 100;
		},
	},
};
</script>
