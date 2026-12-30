<template>
	<Sheet :title="made ? 'Return done' : `Return from order ${order.token}`" :subtitle="made ? '' : 'Choose the dishes that come back.'" @close="$emit('close')">
		<template v-if="made">
			<div class="change good big-change">Give back {{ $money(givenBack) }}</div>
			<dl class="facts"><div v-for="(amount, name) in modes" :key="name"><dt>{{ name }}</dt><dd>{{ $money(amount) }}</dd></div></dl>
			<p class="hint">The ingredients in their recipes go back to stock.</p>
			<div class="foot-actions"><button class="btn grow" @click="print"><Icon name="print" />Print return receipt</button><button class="btn primary grow" @click="$emit('close')">Done</button></div>
		</template>
		<div v-else-if="!bills" class="skeleton-grid"><i v-for="n in 3" :key="n"></i></div>
		<template v-else>
			<section v-for="bill in bills" :key="bill.name">
				<h3 v-if="bills.length > 1">{{ bill.label }}</h3>
				<div class="pick-list">
					<div v-for="line in bill.items" :key="line.name" class="pick" :class="{ on: picked[line.name] }">
						<button class="line-main" :disabled="count(line) >= line.qty" @click="give(line, 1)">
							<span>{{ line.item_name }}</span><small v-if="line.details.length">{{ line.details.join(", ") }}</small><small>{{ $qty(line.qty) }} sold</small>
						</button>
						<div v-if="picked[line.name]" class="mini-step">
							<button :aria-label="`One less ${line.item_name}`" @click="give(line, -1)"><Icon name="minus" /></button><b>{{ picked[line.name] }}</b>
							<button :aria-label="`One more ${line.item_name}`" :disabled="count(line) >= line.qty" @click="give(line, 1)"><Icon name="plus" /></button>
						</div>
						<b v-else>{{ $money(line.rate) }}</b>
					</div>
				</div>
			</section>
			<button class="btn wide" @click="everything">Everything comes back</button>
			<template v-if="paidWith.length > 1">
				<h3>Give the money back in</h3>
				<div class="seg"><button v-for="name in paidWith" :key="name" :class="{ on: mode === name }" :aria-pressed="mode === name" @click="mode = name">{{ name }}</button></div>
			</template>
			<ReasonForm need-reason :reasons="REASONS" :disabled="busy || total === null" :action="total === null ? 'Choose dishes' : `Return and give back ${$money(total)}`" @submit="save" />
		</template>
	</Sheet>
</template>

<script>
import { attempt } from "./store";
import { printBill } from "./print";
import ReasonForm from "./ReasonForm.vue";

export default {
	components: { ReasonForm },
	props: { order: { type: Object, required: true } },
	emits: ["close", "done"],
	data() {
		return { REASONS: ["Not happy with the food", "Wrong dish", "Food was cold", "Guest changed mind"], bills: null, picked: {}, mode: null, total: null, busy: false, made: null, taxes: [] };
	},
	computed: {
		picks() {
			return this.bills.flatMap((bill) => bill.items.filter((line) => this.picked[line.name]).map((line) => ({ bill: bill.name, line: line.name, qty: this.picked[line.name], of: line.qty })));
		},
		/** The ways the chosen guests paid. */
		paidWith() {
			const names = new Set(this.picks.map((pick) => pick.bill));
			return [...new Set(this.bills.filter((bill) => names.has(bill.name)).flatMap((bill) => bill.payments.map((row) => row.mode)))];
		},
		givenBack() {
			return this.made.reduce((sum, bill) => sum + bill.paid, 0);
		},
		modes() {
			const result = {};
			for (const row of this.made.flatMap((bill) => bill.payments)) result[row.mode] = (result[row.mode] || 0) + row.amount;
			return result;
		},
	},
	async created() {
		const data = await attempt("billing.get_return", { order: this.order.name });
		if (!data) return this.$emit("close");
		this.bills = data.bills;
	},
	methods: {
		count(line) {
			return this.picked[line.name] || 0;
		},
		give(line, by) {
			this.picked[line.name] = this.count(line) + by;
			this.price();
		},
		everything() {
			this.picked = Object.fromEntries(this.bills.flatMap((bill) => bill.items.map((line) => [line.name, line.qty])));
			this.price();
		},
		/** The server knows the share of discount, tax and service charge. */
		async price() {
			const ticket = (this.ticket = (this.ticket || 0) + 1);
			this.total = null;
			if (!this.paidWith.includes(this.mode)) this.mode = this.paidWith[0] || null;
			if (!this.picks.length) return;
			const data = await attempt("billing.preview_return", { picks: this.picks });
			if (data && ticket === this.ticket) this.total = data.total;
		},
		async save({ reason }) {
			this.busy = true;
			const data = await attempt("billing.return_items", { order: this.order.name, picks: this.picks, reason, mode: this.mode });
			this.busy = false;
			if (!data) return;
			Object.assign(this, { made: data.returned, taxes: data.taxes });
			this.$emit("done", data.order);
		},
		print() {
			this.made.forEach((bill) => printBill(this.order, bill, this.taxes));
		},
	},
};
</script>
