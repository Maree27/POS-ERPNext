<template>
	<div class="pay-amounts">
		<label v-for="row in modes" :key="row.mode" class="pay-row" :class="{ used: value(row.mode) }">
			<Icon :name="row.type === 'Cash' ? 'cash' : 'card'" /><span class="grow">{{ row.mode }}</span>
			<input :value="shown(row.mode)" type="number" min="0" step="any" inputmode="decimal" placeholder="0" @focus="$event.target.select()" @input="type(row.mode, $event.target.value)" />
		</label>
		<div class="chips">
			<button v-for="row in modes" :key="row.mode" type="button" class="chip" @click="allBy(row.mode)">All {{ row.mode }}</button>
			<button v-for="note in notes" :key="note" type="button" class="chip" @click="type(cash.mode, note)">{{ $money(note) }} {{ cash.mode }}</button>
		</div>
		<p v-if="result.problem" class="change bad">{{ result.problem }}</p>
		<p v-else-if="result.change" class="change good">Change {{ $money(result.change) }}</p>
		<p v-else-if="result.left" class="change">{{ $money(result.left) }} stays open for the next payment</p>
	</div>
</template>

<script>
import { boot } from "./store";

const round = (value) => Math.round(value * 100) / 100;

/** One amount for each payment mode. The mode nobody typed in yet holds the rest, so the amounts always add up. */
export default {
	props: {
		due: { type: Number, required: true },
		/** What this guest pays now, when a bill is shared evenly. */
		share: { type: Number, default: 0 },
	},
	emits: ["change"],
	data() {
		return { modes: boot.payment_modes, typed: {} };
	},
	computed: {
		target() {
			return this.share || this.due;
		},
		cash() {
			return this.modes.find((row) => row.type === "Cash");
		},
		/** The mode that takes the rest: the usual one first. */
		filler() {
			const free = this.modes.filter((row) => !(row.mode in this.typed));
			return (free.find((row) => row.default) || free[0])?.mode;
		},
		typedSum() {
			return Object.values(this.typed).reduce((sum, value) => sum + (Number(value) || 0), 0);
		},
		notes() {
			if (!this.cash) return [];
			const others = this.modes.filter((row) => row !== this.cash).reduce((sum, row) => sum + (Number(this.typed[row.mode]) || 0), 0);
			const rest = round(this.target - others);
			if (rest <= 0) return [];
			return [...new Set([100, 500, 1000, 5000].map((step) => Math.ceil(rest / step) * step))].filter((value) => value > rest).slice(0, 3);
		},
		result() {
			// Cash comes last, so that any change is given from the cash.
			const payments = this.modes
				.map((row) => ({ mode: row.mode, cash: row.type === "Cash", amount: this.value(row.mode) }))
				.filter((row) => row.amount > 0)
				.sort((a, b) => a.cash - b.cash);
			const given = round(payments.reduce((sum, row) => sum + row.amount, 0));
			const change = Math.max(0, round(given - this.due));
			const lastCash = payments.at(-1)?.cash ? payments.at(-1).amount : 0;
			const problem = change && change >= lastCash ? `Only ${this.$money(this.due)} is left. Only cash can give change.` : "";
			return { payments, given, change, problem, taken: round(given - change), left: Math.max(0, round(this.due - given)) };
		},
	},
	watch: {
		result: {
			immediate: true,
			handler(result) {
				this.$emit("change", result);
			},
		},
	},
	methods: {
		value(mode) {
			if (mode in this.typed) return round(Math.max(0, Number(this.typed[mode]) || 0));
			return mode === this.filler ? Math.max(0, round(this.target - this.typedSum)) : 0;
		},
		shown(mode) {
			return mode in this.typed ? this.typed[mode] : this.value(mode) || "";
		},
		type(mode, value) {
			this.typed = { ...this.typed, [mode]: value };
		},
		allBy(mode) {
			this.typed = Object.fromEntries(this.modes.filter((row) => row.mode !== mode).map((row) => [row.mode, ""]));
		},
	},
};
</script>
