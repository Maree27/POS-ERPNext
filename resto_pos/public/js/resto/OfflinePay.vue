<template>
	<Sheet :title="`Pay ${order.table_no ? `table ${order.table_no}` : order.customer_name || order.token}`" subtitle="No connection. The payment is kept here and sent later." @close="$emit('close')">
		<div class="due"><small>To pay</small><strong>{{ $money(order.totals.total) }}</strong></div>
		<div class="form">
			<label v-for="row in boot.payment_modes" :key="row.mode">{{ row.mode }}<input v-model="amounts[row.mode]" type="number" min="0" step="any" inputmode="decimal" /></label>
		</div>
		<div class="chips"><button v-for="row in boot.payment_modes" :key="row.mode" type="button" class="chip" @click="amounts = { [row.mode]: order.totals.total }">All by {{ row.mode }}</button></div>
		<p :class="problem ? 'hint' : 'good'">{{ problem || (change ? `Change ${$money(change)}` : "The amounts match.") }}</p>
		<p class="hint">Only type a card amount after the card machine has approved it. Bills by person or by dish need the connection.</p>
		<template #actions><button class="btn primary big wide" :disabled="!!problem" @click="save">Save payment</button></template>
	</Sheet>
</template>

<script>
import { boot, read, toast } from "./store";
import { payOffline } from "./offline";
import { printBill } from "./print";

export default {
	props: { order: { type: Object, required: true } },
	emits: ["close", "paid"],
	data() {
		const first = boot.payment_modes.find((row) => row.type === "Cash") || boot.payment_modes[0];
		return { boot, amounts: { [first.mode]: this.order.totals.total } };
	},
	computed: {
		payments() {
			// Card first, so that any change comes out of the cash.
			return boot.payment_modes
				.map((row) => ({ mode: row.mode, cash: row.type === "Cash", amount: Math.round((Number(this.amounts[row.mode]) || 0) * 100) / 100 }))
				.filter((row) => row.amount > 0)
				.sort((a, b) => a.cash - b.cash);
		},
		paid() {
			return this.payments.reduce((sum, row) => sum + row.amount, 0);
		},
		change() {
			return Math.max(0, Math.round((this.paid - this.order.totals.total) * 100) / 100);
		},
		problem() {
			const left = Math.round((this.order.totals.total - this.paid) * 100) / 100;
			if (left > 0) return `${this.$money(left)} is still missing.`;
			const cash = this.payments.filter((row) => row.cash).reduce((sum, row) => sum + row.amount, 0);
			return this.change && this.change >= cash ? "Only cash can give change." : "";
		},
	},
	methods: {
		save() {
			if (!payOffline(this.order, this.payments)) return;
			toast(this.change ? `Saved. Change ${this.$money(this.change)}` : "Payment saved on this device", "good", 8000);
			if (read("print-receipt", !!boot.print_receipt)) {
				const { totals, items } = this.order;
				const lines = items.filter((row) => row.status !== "Cancelled").map((row) => ({ ...row, details: row.details || [] }));
				const payments = this.payments.map((row, index) => ({ mode: row.mode, tendered: row.amount, change: index === this.payments.length - 1 ? this.change : 0 }));
				printBill(this.order, { label: "Full bill", ...totals, items: lines, payments }, boot.taxes);
			}
			this.$emit("paid");
		},
	},
};
</script>
