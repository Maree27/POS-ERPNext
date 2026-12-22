<template>
	<Sheet :size="splitting ? '' : 'wide'" :title="title" :subtitle="`#${order.token}`" @close="$emit('close')">
		<div v-if="!data" class="skeleton-grid"><i v-for="n in 3" :key="n"></i></div>
		<div v-else class="checkout" :class="{ solo: splitting }">
			<section class="bills">
				<div v-if="open && !splitting" class="chips split-modes">
					<button class="chip" @click="split('single')">One bill</button>
					<button v-if="hasPeople" class="chip" @click="split('person')"><Icon name="people" />By person</button>
					<button class="chip" @click="startSplit"><Icon name="split" />By dish</button>
					<button v-if="$can('discount') && !anyPaid" class="chip" @click="discounting = !discounting"><Icon name="tag" />Discount</button>
				</div>

				<form v-if="discounting" class="form call-out" @submit.prevent="saveDiscount">
					<div class="two">
						<label>{{ discount.kind === "Percent" ? "Percent off" : "Amount off" }}<input v-model="discount.value" type="number" min="0" step="any" inputmode="decimal" /></label>
						<div class="seg">
							<button type="button" :class="{ on: discount.kind === 'Percent' }" @click="discount.kind = 'Percent'">%</button>
							<button type="button" :class="{ on: discount.kind === 'Amount' }" @click="discount.kind = 'Amount'">{{ boot.currency.symbol }}</button>
						</div>
					</div>
					<label>Reason<input v-model="discount.reason" maxlength="140" /></label>
					<button class="btn wide">Apply discount</button>
				</form>

				<template v-if="splitting">
					<p class="hint">Choose a guest, then tap what they had.</p>
					<div class="chips">
						<button v-for="(group, index) in groups" :key="index" class="chip" :class="{ on: active === index }" :aria-pressed="active === index" @click="active = index">Guest {{ index + 1 }} · {{ $money(groupTotal(group)) }}</button>
						<button class="chip" @click="addGroup"><Icon name="plus" />Guest</button>
					</div>
					<div class="pick-list">
						<div v-for="row in unpaidLines" :key="row.name" class="pick" :class="{ on: groups[active][row.name] }">
							<button class="line-main" :disabled="!left(row)" @click="give(row, 1)">
								<span>{{ row.item_name }}</span><small v-if="row.details.length">{{ row.details.join(", ") }}</small><small>{{ left(row) ? `${left(row)} of ${$qty(row.free)} left to give` : "All given out" }}</small>
							</button>
							<div v-if="groups[active][row.name]" class="mini-step">
								<button :aria-label="`Take back one ${row.item_name}`" @click="give(row, -1)"><Icon name="minus" /></button><b>{{ groups[active][row.name] }}</b>
								<button :aria-label="`Give one more ${row.item_name}`" :disabled="!left(row)" @click="give(row, 1)"><Icon name="plus" /></button>
							</div>
							<b v-else>{{ $money(row.rate) }}</b>
						</div>
					</div>
					<div class="foot-actions"><button class="btn" @click="splitting = false">Back</button><button class="btn primary grow" :disabled="busy" @click="split('items')">Make {{ billsToMake }} {{ billsToMake === 1 ? "bill" : "bills" }}</button></div>
				</template>

				<template v-else>
					<button v-for="row in data.bills" :key="row.name" class="bill-card" :class="{ on: bill && row.name === bill.name, paid: row.status === 'Paid' }" :aria-pressed="bill && row.name === bill.name" @click="choose(row)">
						<span class="grow"><b>{{ row.label }}</b><small>{{ summary(row) }}</small></span>
						<span class="r"><b>{{ $money(row.total) }}</b><small :class="row.status === 'Paid' ? 'good' : ''">{{ row.status === "Partly Paid" ? `${$money(row.total - row.paid)} left` : row.status }}</small></span>
					</button>
				</template>
			</section>

			<section v-if="bill && !splitting" class="payment">
				<div class="due">
					<small>{{ due > 0 ? "To pay" : bill.status === "Refunded" ? "Refunded" : "Settled" }}</small>
					<strong>{{ $money(due > 0 ? due : bill.total) }}</strong>
				</div>
				<dl class="facts">
					<div><dt>Subtotal</dt><dd>{{ $money(bill.subtotal) }}</dd></div>
					<div v-if="bill.discount"><dt>Discount</dt><dd>−{{ $money(bill.discount) }}</dd></div>
					<div v-if="bill.service_charge"><dt>Service charge</dt><dd>{{ $money(bill.service_charge) }}</dd></div>
					<div v-if="bill.tax"><dt>{{ taxLabel }}</dt><dd>{{ $money(bill.tax) }}</dd></div>
					<div v-if="bill.rounding"><dt>Rounding</dt><dd>{{ $money(bill.rounding) }}</dd></div>
					<div v-for="(row, index) in bill.payments" :key="index" class="good"><dt>{{ row.mode }}{{ row.payer ? `, ${row.payer}` : "" }}</dt><dd>{{ $money(row.amount) }}</dd></div>
				</dl>

				<template v-if="due > 0 && $can('take_payment')">
					<div class="modes">
						<button v-for="row in boot.payment_modes" :key="row.mode" :class="{ on: mode === row.mode }" :aria-pressed="mode === row.mode" @click="pickMode(row.mode)"><Icon :name="row.type === 'Cash' ? 'cash' : 'card'" />{{ row.mode }}</button>
					</div>
					<label class="amount">Amount in {{ mode }}<input ref="amount" v-model="amount" type="number" min="0" step="any" inputmode="decimal" @focus="$event.target.select()" /></label>
					<div class="chips">
						<button v-for="row in quick" :key="row.label" class="chip" @click="amount = row.value">{{ row.label }}</button>
					</div>
					<div class="stepper">
						<span class="grow">Split evenly</span>
						<button class="icon-btn" aria-label="Fewer people" :disabled="ways <= 1" @click="setWays(ways - 1)"><Icon name="minus" /></button>
						<b>{{ ways === 1 ? "Off" : `${ways} ways` }}</b>
						<button class="icon-btn" aria-label="More people" :disabled="ways >= 50" @click="setWays(ways + 1)"><Icon name="plus" /></button>
					</div>
					<p v-if="message" class="change" :class="message.tone">{{ message.text }}</p>
					<button class="btn primary wide big" :disabled="busy || !(Number(amount) > 0) || tooMuch" @click="pay">{{ busy ? "Taking payment…" : `Take ${$money(Math.min(Number(amount) || 0, due))} in ${mode}` }}</button>
				</template>
				<button v-else-if="bill.status === 'Unpaid' && !bill.total && $can('take_payment')" class="btn primary wide" :disabled="busy" @click="closeFree">Close free bill</button>
				<p v-else-if="due > 0" class="hint">A cashier takes the payment. You can print the bill for the guests.</p>

				<div v-if="lastChange" class="change good big-change">Give back {{ $money(lastChange) }}</div>
				<div class="foot-actions">
					<button class="btn grow" @click="print"><Icon name="print" />{{ bill.status === "Paid" ? "Print receipt" : "Print bill" }}</button>
					<button v-if="bill.status === 'Paid' && $can('refund')" class="btn danger" @click="refunding = !refunding">Refund</button>
				</div>
				<ReasonForm v-if="refunding" need-reason :action="`Refund ${$money(bill.total)}`" @submit="refund" />
			</section>
		</div>
	</Sheet>
</template>

<script>
import { attempt, boot, go, read, toast, uid } from "./store";
import { printBill, printTickets } from "./print";
import ReasonForm from "./ReasonForm.vue";

export default {
	components: { ReasonForm },
	props: { order: { type: Object, required: true } },
	emits: ["close", "update"],
	data() {
		const first = boot.payment_modes.find((row) => row.default) || boot.payment_modes[0];
		return {
			boot,
			data: null,
			billName: null,
			mode: first?.mode,
			amount: 0,
			ways: 1,
			busy: false,
			splitting: false,
			groups: [{}, {}],
			active: 0,
			discounting: false,
			discount: { kind: this.order.discount_type || "Percent", value: this.order.discount_value || "", reason: this.order.discount_reason || "" },
			refunding: false,
			lastChange: 0,
			paymentId: uid(),
		};
	},
	computed: {
		title() {
			return this.order.table_no ? `Bill for table ${this.order.table_no}` : `Bill for ${this.order.customer_name || this.order.order_type.toLowerCase()}`;
		},
		open() {
			return !["Completed", "Cancelled"].includes(this.order.status) && this.order.payment_status !== "Paid";
		},
		bill() {
			return this.data?.bills.find((row) => row.name === this.billName);
		},
		due() {
			return this.bill && ["Unpaid", "Partly Paid"].includes(this.bill.status) ? Math.round((this.bill.total - this.bill.paid) * 100) / 100 : 0;
		},
		anyPaid() {
			return this.data.bills.some((row) => row.status !== "Unpaid");
		},
		hasPeople() {
			return this.order.items.some((row) => row.seat && row.status !== "Cancelled");
		},
		isCash() {
			return boot.payment_modes.find((row) => row.mode === this.mode)?.type === "Cash";
		},
		tooMuch() {
			return !this.isCash && Number(this.amount) > this.due + 0.001;
		},
		message() {
			const amount = Number(this.amount) || 0;
			if (this.tooMuch) return { tone: "bad", text: `Only ${this.$money(this.due)} is left. Only cash can give change.` };
			if (amount > this.due) return { tone: "good", text: `Change ${this.$money(amount - this.due)}` };
			if (amount > 0 && amount < this.due) return { tone: "", text: `${this.$money(this.due - amount)} stays open for the next payment` };
			return null;
		},
		quick() {
			const list = [{ label: "Full amount", value: this.due }, { label: "Half", value: Math.round(this.due * 50) / 100 }];
			if (this.isCash) {
				for (const step of [100, 500, 1000, 5000]) {
					const value = Math.ceil(this.due / step) * step;
					if (value > this.due && !list.some((row) => row.value === value)) list.push({ label: this.$money(value), value });
				}
			}
			return list;
		},
		taxLabel() {
			const names = this.data.taxes.map((tax) => `${tax.label} ${tax.rate}%`).join(", ") || "Tax";
			return this.data.taxes.length && this.data.taxes.every((tax) => tax.inclusive) ? `${names} (included)` : names;
		},
		unpaidLines() {
			return this.order.items.filter((row) => row.status !== "Cancelled" && row.free > 0);
		},
		billsToMake() {
			return this.groups.filter((group) => Object.values(group).some(Boolean)).length + (this.unpaidLines.some((row) => this.left(row)) ? 1 : 0);
		},
	},
	async created() {
		const data = await attempt("billing.open_checkout", { order: this.order.name });
		if (data) this.show(data);
		else this.$emit("close");
	},
	methods: {
		show(data) {
			this.data = data;
			this.$emit("update", data.order);
			const next = data.bills.find((row) => row.name === this.billName && row.status !== "Paid") || data.bills.find((row) => ["Unpaid", "Partly Paid"].includes(row.status));
			this.choose(next || data.bills.find((row) => row.name === this.billName) || data.bills[0]);
		},
		choose(row) {
			this.billName = row?.name;
			this.refunding = false;
			this.ways = 1;
			this.$nextTick(() => (this.amount = this.due));
		},
		summary(bill) {
			return bill.items.map((row) => `${this.$qty(row.qty)}× ${row.item_name}`).join(", ");
		},
		pickMode(mode) {
			this.mode = mode;
			this.amount = this.ways > 1 ? this.amount : Math.min(Number(this.amount) || this.due, this.due);
		},
		setWays(ways) {
			this.ways = ways;
			this.amount = ways === 1 ? this.due : Math.ceil((this.due / ways) * 100) / 100;
		},
		async run(method, args, success) {
			this.busy = true;
			const data = await attempt("billing." + method, args, success);
			this.busy = false;
			if (data?.order) this.show(data);
			return data;
		},
		startSplit() {
			this.groups = [{}, {}];
			this.active = 0;
			this.splitting = true;
			this.discounting = false;
		},
		addGroup() {
			this.groups.push({});
			this.active = this.groups.length - 1;
		},
		left(row) {
			return row.free - this.groups.reduce((sum, group) => sum + (group[row.name] || 0), 0);
		},
		give(row, by) {
			this.groups[this.active][row.name] = Math.max(0, (this.groups[this.active][row.name] || 0) + by);
		},
		groupTotal(group) {
			return this.unpaidLines.reduce((sum, row) => sum + (group[row.name] || 0) * row.rate, 0);
		},
		async split(mode) {
			const groups = this.groups.map((group, index) => ({ label: `Guest ${index + 1}`, lines: Object.entries(group).filter(([, qty]) => qty).map(([row, qty]) => ({ row, qty })) }));
			this.billName = null;
			if (await this.run("split", { order: this.order.name, mode, groups: mode === "items" ? groups : [] })) this.splitting = false;
		},
		async saveDiscount() {
			const { kind, value, reason } = this.discount;
			if (await this.run("set_discount", { order: this.order.name, kind, value: Number(value) || 0, reason }, "Discount updated")) this.discounting = false;
		},
		async pay() {
			const ways = this.ways;
			const bill = this.billName;
			// The same id goes with every retry, so a lost answer never charges twice.
			const data = await this.run("pay", { order: this.order.name, bill, payments: [{ mode: this.mode, amount: Number(this.amount), client_id: this.paymentId }] });
			if (!data) return;
			this.paymentId = uid();
			this.lastChange = data.bill.payments.at(-1)?.change || 0;
			if (read("print-kot")) printTickets(data.tickets);
			if (data.bill.status === "Paid") {
				toast(`${data.bill.label} paid`, "good");
				if (read("print-receipt", !!boot.print_receipt)) printBill(data.order, data.bill, data.taxes);
				if (data.order.payment_status === "Paid" && !this.lastChange) {
					this.$emit("close");
					if (data.order.status !== "Completed" && data.order.order_type !== "Dine In") go("orders");
				}
			} else if (ways > 2) this.$nextTick(() => this.setWays(ways - 1));
		},
		closeFree() {
			this.run("close_free_bill", { order: this.order.name, bill: this.billName }, "Bill closed");
		},
		async refund({ reason }) {
			const bill = await attempt("billing.refund", { bill: this.billName, reason }, "Refunded");
			if (bill) {
				this.refunding = false;
				this.data.bills = this.data.bills.map((row) => (row.name === bill.name ? bill : row));
			}
		},
		print() {
			printBill(this.order, this.bill, this.data.taxes);
		},
	},
};
</script>
