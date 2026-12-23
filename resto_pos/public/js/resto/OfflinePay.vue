<template>
	<Sheet :title="`Pay ${order.table_no ? `table ${order.table_no}` : order.customer_name || order.token}`" subtitle="No connection. The payment is kept here and sent later." @close="$emit('close')">
		<div class="due"><small>To pay</small><strong>{{ $money(order.totals.total) }}</strong></div>
		<PayAmounts :due="order.totals.total" @change="money = $event" />
		<p class="hint">Only type a card amount after the card machine has approved it. Bills by person or by dish need the connection.</p>
		<template #actions><button class="btn primary big wide" :disabled="!money || !!money.problem || money.left > 0" @click="save">Save payment</button></template>
	</Sheet>
</template>

<script>
import { boot, read, toast } from "./store";
import { payOffline } from "./offline";
import { printBill } from "./print";
import PayAmounts from "./PayAmounts.vue";

export default {
	components: { PayAmounts },
	props: { order: { type: Object, required: true } },
	emits: ["close", "paid"],
	data() {
		return { money: null };
	},
	methods: {
		save() {
			const { payments, change } = this.money;
			if (!payOffline(this.order, payments)) return;
			toast(change ? `Saved. Change ${this.$money(change)}` : "Payment saved on this device", "good", 8000);
			if (read("print-receipt", !!boot.print_receipt)) {
				const { totals, items } = this.order;
				const lines = items.filter((row) => row.status !== "Cancelled").map((row) => ({ ...row, details: row.details || [] }));
				const taken = payments.map((row, index) => ({ mode: row.mode, tendered: row.amount, change: index === payments.length - 1 ? change : 0 }));
				printBill(this.order, { label: "Full bill", ...totals, items: lines, payments: taken }, boot.taxes);
			}
			this.$emit("paid");
		},
	},
};
</script>
