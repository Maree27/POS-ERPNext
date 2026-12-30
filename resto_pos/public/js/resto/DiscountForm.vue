<template>
	<div v-if="off" class="call-out">
		<b>Discounts are switched off</b>
		<p>The POS Profile in ERPNext does not let anyone give a discount yet.</p>
		<button v-if="$can('edit_settings')" class="btn primary" :disabled="busy" @click="switchOn">Switch discounts on</button>
		<p v-else class="hint">Ask a manager to open a bill, tap Discount and switch them on.</p>
	</div>
	<form v-else class="form call-out" @submit.prevent="apply(value)">
		<div v-if="scopes.length > 1" class="seg wide" role="group" aria-label="What the discount is for">
			<button v-for="row in scopes" :key="row.key" type="button" :class="{ on: scope === row.key }" :aria-pressed="scope === row.key" @click="pick(row.key)">{{ row.label }}</button>
		</div>
		<div v-if="scope === 'dish' && !dish" class="chips">
			<button v-for="row in dishes" :key="row.name" type="button" class="chip" :class="{ on: line === row }" :aria-pressed="line === row" @click="pickDish(row)">{{ $qty(row.free) }}× {{ row.item_name }}<template v-if="row.discount_percent"> · {{ $qty(row.discount_percent) }}% off</template></button>
		</div>
		<template v-if="scope !== 'dish' || line">
			<div v-if="line && line.free > 1" class="stepper">
				<span class="grow">How many of them?</span>
				<button type="button" class="icon-btn" aria-label="Fewer" :disabled="count <= 1" @click="count--"><Icon name="minus" /></button>
				<b>{{ count }}</b>
				<button type="button" class="icon-btn" aria-label="More" :disabled="count >= line.free" @click="count++"><Icon name="plus" /></button>
			</div>
			<div v-if="kind === 'Percent'" class="chips">
				<button v-for="percent in [5, 10, 15, 20, 50]" :key="percent" type="button" class="chip" :class="{ on: Number(value) === percent }" :aria-pressed="Number(value) === percent" @click="value = percent">{{ percent }}%</button>
			</div>
			<div class="two">
				<label>{{ kind === "Percent" ? "Percent off" : "Amount off" }}<input v-model="value" type="number" min="0" :max="kind === 'Percent' ? 100 : base" step="any" inputmode="decimal" /></label>
				<div v-if="scope !== 'dish'" class="seg" role="group" aria-label="Percent or amount">
					<button type="button" :class="{ on: kind === 'Percent' }" :aria-pressed="kind === 'Percent'" @click="kind = 'Percent'">%</button>
					<button type="button" :class="{ on: kind === 'Amount' }" :aria-pressed="kind === 'Amount'" @click="kind = 'Amount'">{{ boot.currency.symbol }}</button>
				</div>
			</div>
			<div class="chips">
				<button v-for="text in REASONS" :key="text" type="button" class="chip" :class="{ on: reason === text }" :aria-pressed="reason === text" @click="reason = text">{{ text }}</button>
			</div>
			<label>Reason<input v-model="reason" maxlength="140" /></label>
			<p v-if="tooMuch" class="hint">You can give up to {{ boot.max_cashier_discount }}%. A cash supervisor or manager can give more.</p>
			<div class="foot-actions">
				<button v-if="given" type="button" class="btn" :disabled="busy" @click="apply(0)">Remove discount</button>
				<button class="btn primary grow" :disabled="busy || !(taken > 0) || !reason.trim() || tooMuch">{{ taken > 0 ? `Take off ${$money(taken)}` : "Apply discount" }}</button>
			</div>
		</template>
	</form>
</template>

<script>
import { attempt, boot, can } from "./store";

export default {
	props: {
		order: { type: Object, required: true },
		bills: { type: Array, default: () => [] },
		/** The bill that is open, when guests pay apart. */
		bill: { type: Object, default: null },
		/** Only this dish of the order. */
		dish: { type: Object, default: null },
	},
	emits: ["done"],
	data() {
		return { boot, REASONS: ["Regular guest", "Something was wrong", "Offer", "Staff"], off: !!boot.discounts_off, scope: "", line: null, count: 1, kind: "Percent", value: "", reason: "", busy: false };
	},
	computed: {
		scopes() {
			if (this.dish) return [{ key: "dish", label: "One dish" }];
			const rows = [];
			if (!this.bills.some((row) => row.status === "Paid" || row.status === "Partly Paid")) rows.push({ key: "order", label: "Full bill" });
			if (this.bill?.status === "Unpaid" && (!rows.length || this.bills.filter((row) => row.status === "Unpaid").length > 1)) rows.push({ key: "bill", label: this.bill.label });
			if (this.dishes.length) rows.push({ key: "dish", label: "One dish" });
			return rows;
		},
		dishes() {
			const mine = this.bills.filter((row) => row.status === "Unpaid").length > 1 && this.bill ? new Set(this.bill.items.map((row) => row.row)) : null;
			return this.order.items.filter((row) => row.status !== "Cancelled" && row.free > 0 && (!mine || mine.has(row.name)));
		},
		target() {
			return this.scope === "bill" ? this.bill : this.order;
		},
		given() {
			return this.scope === "dish" ? this.line?.discount_percent : this.target.discount_value;
		},
		/** What the discount is taken from. */
		base() {
			if (this.scope === "dish") return this.count * this.line.rate;
			const { subtotal } = this.scope === "bill" ? this.bill : this.order.totals;
			return subtotal - (this.target.item_discount || 0);
		},
		taken() {
			const value = Number(this.value) || 0;
			return Math.min(this.base, this.kind === "Percent" ? (this.base * value) / 100 : value);
		},
		tooMuch() {
			return !can("discount_over_limit") && this.base > 0 && (this.taken / this.base) * 100 > boot.max_cashier_discount + 0.01;
		},
	},
	created() {
		if (this.dish) {
			this.scope = "dish";
			this.pickDish(this.dish);
		} else this.pick(this.scopes[0]?.key);
	},
	methods: {
		pick(scope) {
			this.scope = scope;
			this.line = null;
			if (scope !== "dish") this.fill(this.target.discount_type, this.target.discount_value, this.target.discount_reason);
			else if (this.dishes.length === 1) this.pickDish(this.dishes[0]);
		},
		pickDish(row) {
			this.line = row;
			this.count = row.free;
			this.fill("Percent", row.discount_percent, row.discount_reason);
		},
		fill(kind, value, reason) {
			this.kind = kind || "Percent";
			this.value = value || "";
			this.reason = reason || "";
		},
		async switchOn() {
			this.busy = true;
			const capabilities = await attempt("billing.switch_on_discounts", {}, "Discounts are on");
			this.busy = false;
			if (!capabilities) return;
			Object.assign(boot, { capabilities, discounts_off: false });
			this.off = false;
		},
		async apply(value) {
			const order = this.order.name;
			const [method, args] =
				this.scope === "dish"
					? ["set_dish_discount", { order, row: this.line.name, percent: Number(value) || 0, reason: this.reason, qty: this.count }]
					: ["set_discount", { order, kind: this.kind, value: Number(value) || 0, reason: this.reason, bill: this.scope === "bill" ? this.bill.name : null }];
			this.busy = true;
			const data = await attempt("billing." + method, args, value ? "Discount given" : "Discount removed");
			this.busy = false;
			if (data) this.$emit("done", data);
		},
	},
};
</script>
