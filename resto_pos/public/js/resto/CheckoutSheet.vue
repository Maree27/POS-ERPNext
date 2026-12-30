<template>
	<Sheet :size="splitting ? '' : 'wide'" :title="title" :subtitle="progress" @close="$emit('close')">
		<div v-if="!data" class="skeleton-grid"><i v-for="n in 3" :key="n"></i></div>
		<div v-else class="checkout" :class="{ solo: splitting }">
			<section class="bills">
				<h3 v-if="!splitting">{{ choices.length > 1 ? "Who is paying?" : "Bill" }}</h3>
				<template v-if="splitting">
					<p class="hint">{{ groups.length > 1 ? "Choose a guest, then tap what they had." : "Tap what this guest had. The rest stays open." }}</p>
					<div class="chips">
						<template v-if="groups.length > 1"><button v-for="(group, index) in groups" :key="index" class="chip" :class="{ on: active === index }" :aria-pressed="active === index" @click="active = index">Guest {{ firstGuest + index }} · {{ $money(groupTotal(group)) }}</button></template>
						<button class="chip" @click="addGroup"><Icon name="plus" />Another guest</button>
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
					<div class="foot-actions"><button class="btn" @click="splitting = false">Back</button><button class="btn primary grow" :disabled="busy || !groups.some(groupTotal)" @click="splitDishes">{{ groups.length > 1 ? "Make the bills" : `Bill these dishes · ${$money(groupTotal(groups[0]))}` }}</button></div>
				</template>

				<template v-else>
					<button v-for="row in choices" :key="row.key" class="bill-card" :class="{ on: bill && row.bill === bill, paid: row.status === 'Paid' }" :aria-pressed="!!bill && row.bill === bill" :disabled="busy" @click="pick(row)">
						<Icon :name="row.status === 'Paid' ? 'check' : 'people'" />
						<span class="grow"><b>{{ row.label }}</b><small>{{ row.dishes }}</small></span>
						<span class="r"><b>{{ $money(row.total) }}</b><small v-if="row.status" :class="row.status === 'Paid' ? 'good' : ''">{{ row.status }}</small></span>
					</button>
					<div v-if="open" class="foot-actions">
						<button class="btn grow" @click="startSplit"><Icon name="split" />Choose dishes</button>
						<button v-if="$can('discount') || boot.discounts_off" class="btn grow" :aria-expanded="discounting" @click="toggleDiscount"><Icon name="tag" />Discount</button>
					</div>
					<DiscountForm v-if="discounting" ref="discount" :key="billName" :order="data.order" :bills="data.bills" :bill="bill" @done="discounted" />
					<button v-if="settled.length > 1" class="btn wide" @click="printAll"><Icon name="print" />Print one receipt for the whole order</button>
				</template>
			</section>

			<section v-if="bill && !splitting" ref="payment" class="payment">
				<div v-if="lastChange" class="change good big-change">Give back {{ $money(lastChange) }}</div>
				<div class="due">
					<small>{{ due > 0 ? `${bill.label}, to pay` : bill.status === "Refunded" ? "Refunded" : "Settled" }}</small>
					<strong>{{ $money(due > 0 ? due : bill.total) }}</strong>
				</div>
				<dl class="facts">
					<div><dt>Subtotal</dt><dd>{{ $money(bill.subtotal) }}</dd></div>
					<div v-if="bill.item_discount"><dt>Discount on dishes</dt><dd>−{{ $money(bill.item_discount) }}</dd></div>
					<div v-if="bill.discount > bill.item_discount"><dt>Discount</dt><dd>−{{ $money(bill.discount - bill.item_discount) }}</dd></div>
					<div v-if="bill.service_charge"><dt>Service charge</dt><dd>{{ $money(bill.service_charge) }}</dd></div>
					<div v-if="bill.tax"><dt>{{ taxLabel }}</dt><dd>{{ $money(bill.tax) }}</dd></div>
					<div v-if="bill.rounding"><dt>Rounding</dt><dd>{{ $money(bill.rounding) }}</dd></div>
					<div v-for="(row, index) in bill.payments" :key="index" class="good"><dt>{{ row.mode }}{{ row.payer ? `, ${row.payer}` : "" }}</dt><dd>{{ $money(row.amount) }}</dd></div>
				</dl>

				<template v-if="due > 0 && $can('take_payment')">
					<PayAmounts :key="`${bill.name}-${bill.paid}-${ways}`" :due="due" :share="share" @change="money = $event" />
					<div class="stepper">
						<span class="grow">Split evenly</span>
						<button class="icon-btn" aria-label="Fewer people" :disabled="ways <= 1" @click="setWays(ways - 1)"><Icon name="minus" /></button>
						<b>{{ ways === 1 ? "Off" : `${ways} ways` }}</b>
						<button class="icon-btn" aria-label="More people" :disabled="ways >= 50" @click="setWays(ways + 1)"><Icon name="plus" /></button>
					</div>
					<button class="btn primary wide big" :disabled="busy || !money || !money.taken || !!money.problem" @click="pay">{{ busy ? "Taking payment…" : takeLabel }}</button>
				</template>
				<button v-else-if="bill.status === 'Unpaid' && !bill.total && $can('take_payment')" class="btn primary wide" :disabled="busy" @click="closeFree">Close free bill</button>
				<p v-else-if="due > 0" class="hint">A cashier takes the payment. You can print the bill for the guests.</p>

				<div class="foot-actions">
					<button class="btn grow" @click="print"><Icon name="print" />{{ bill.status === "Paid" ? "Print receipt" : "Print bill" }}</button>
					<button v-if="bill.status === 'Paid' && $can('refund') && order.status === 'Completed'" class="btn danger" @click="$emit('return')">Return dishes</button>
					<button v-else-if="bill.status === 'Paid' && $can('refund')" class="btn danger" @click="refunding = !refunding">Refund</button>
				</div>
				<p v-if="bill.refund_reason" class="hint">Returned {{ bill.refunded_at }} by {{ bill.refunded_by }}: {{ bill.refund_reason }}</p>
				<ReasonForm v-if="refunding" need-reason :action="`Refund ${$money(bill.total)}`" @submit="refund" />
			</section>
		</div>
	</Sheet>
</template>

<script>
import { attempt, boot, go, read, toast, uid } from "./store";
import { printBill, printKitchen, printOrder } from "./print";
import DiscountForm from "./DiscountForm.vue";
import PayAmounts from "./PayAmounts.vue";
import ReasonForm from "./ReasonForm.vue";

export default {
	components: { DiscountForm, PayAmounts, ReasonForm },
	props: {
		order: { type: Object, required: true },
		/** The person to bill straight away, 0 for the shared dishes. */
		seat: { type: Number, default: null },
	},
	emits: ["close", "update", "return"],
	data() {
		return {
			boot,
			data: null,
			billName: null,
			money: null,
			ways: 1,
			busy: false,
			splitting: false,
			groups: [{}],
			active: 0,
			discounting: false,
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
		settled() {
			return this.data.bills.filter((row) => row.status === "Paid");
		},
		/** Everybody pays on the same order number, so say how far the order is. */
		progress() {
			const bills = (this.data?.bills || []).filter((row) => row.status !== "Refunded");
			const taken = bills.reduce((sum, row) => sum + row.paid, 0);
			const left = bills.reduce((sum, row) => sum + row.total - row.paid, 0);
			return `Order ${this.order.token}` + (taken && left > 0 ? ` · ${this.$money(taken)} paid, ${this.$money(left)} left` : "");
		},
		/** Every bill, and while nothing is divided yet also each person, ready to pay with one tap. */
		choices() {
			const { bills, people, together } = this.data;
			const unpaid = bills.filter((row) => row.status === "Unpaid");
			const rows = bills.map((row) => ({ key: row.name, bill: row, label: row.label, dishes: this.summary(row.items), total: row.status === "Partly Paid" ? row.total - row.paid : row.total, status: row.status === "Unpaid" ? "" : row.status }));
			if (!this.open || people.length < 2) return rows;
			if (unpaid.length === 1) rows.push(...people.map((row) => ({ key: `seat-${row.seat}`, seat: row.seat, label: row.label, dishes: this.summary(row.items), total: row.total })));
			else if (unpaid.length > 1) rows.push({ key: "all", all: true, label: "All together", dishes: "One bill for everything not paid yet", total: together });
			return rows;
		},
		share() {
			return this.ways > 1 ? Math.ceil((this.due / this.ways) * 100) / 100 : 0;
		},
		takeLabel() {
			const { payments = [], taken = 0 } = this.money || {};
			const parts = payments.length > 1 ? payments.map((row) => `${this.$money(row.amount)} ${row.mode}`).join(" + ") : `${this.$money(taken)} in ${payments[0]?.mode || ""}`;
			return payments.length ? `Take ${parts}` : "Enter an amount";
		},
		/** Guests keep counting up while they pay one after the other. */
		firstGuest() {
			return this.data.bills.filter((row) => row.status !== "Unpaid" && row.status !== "Refunded").length + 1;
		},
		taxLabel() {
			const names = this.data.taxes.map((tax) => `${tax.label} ${tax.rate}%`).join(", ") || "Tax";
			return this.data.taxes.length && this.data.taxes.every((tax) => tax.inclusive) ? `${names} (included)` : names;
		},
		unpaidLines() {
			return this.order.items.filter((row) => row.status !== "Cancelled" && row.free > 0);
		},
	},
	async created() {
		const data = await attempt("billing.open_checkout", { order: this.order.name });
		if (!data) return this.$emit("close");
		this.show(data);
		if (this.seat !== null) {
			await this.pickSeat(this.seat);
			this.toPayment();
		}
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
			this.lastChange = 0;
		},
		async pick(row) {
			if (row.bill) this.choose(row.bill);
			else if (row.all) await this.split("single");
			else await this.pickSeat(row.seat);
			this.toPayment();
		},
		/** On a phone the amounts sit below the list of guests. */
		toPayment() {
			if (window.innerWidth < 720) this.$nextTick(() => this.$refs.payment?.scrollIntoView({ behavior: "smooth", block: "start" }));
		},
		/** Bill one person for their own dishes. The others keep theirs open. */
		async pickSeat(seat) {
			const mine = () => this.data.bills.find((bill) => bill.status !== "Paid" && bill.status !== "Refunded" && bill.items.every((row) => (row.seat || 0) === seat));
			if (!mine() && this.data.people.some((row) => row.seat === seat)) await this.split("person");
			if (mine()) this.choose(mine());
		},
		summary(items) {
			return items.map((row) => `${this.$qty(row.qty)}× ${row.item_name}`).join(", ");
		},
		setWays(ways) {
			this.ways = ways;
		},
		async run(method, args, success) {
			this.busy = true;
			const data = await attempt("billing." + method, args, success);
			this.busy = false;
			if (data?.order) this.show(data);
			return data;
		},
		startSplit() {
			this.groups = [{}];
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
			return this.unpaidLines.reduce((sum, row) => sum + (group[row.name] || 0) * (row.rate - (row.discount || 0) / row.qty), 0);
		},
		async split(mode, groups = []) {
			this.billName = null;
			return this.run("split", { order: this.order.name, mode, groups });
		},
		async splitDishes() {
			const groups = this.groups.map((group, index) => ({ label: `Guest ${this.firstGuest + index}`, lines: Object.entries(group).filter(([, qty]) => qty).map(([row, qty]) => ({ row, qty })) }));
			if (await this.split("items", groups)) this.splitting = false;
		},
		toggleDiscount() {
			this.discounting = !this.discounting;
			if (this.discounting) this.$nextTick(() => this.$refs.discount?.$el.scrollIntoView({ behavior: "smooth", block: "nearest" }));
		},
		/** A discount on a dish or on the whole order makes the bills anew, so open the same guest again. */
		async discounted(data) {
			const seats = new Set(this.bill?.items.map((row) => row.seat || 0));
			const apart = this.data.bills.length > 1 && seats.size === 1;
			this.discounting = false;
			this.show(data);
			if (apart && !data.bills.some((row) => row.name === this.billName && row.status !== "Paid" && row.items.every((line) => seats.has(line.seat || 0)))) await this.pickSeat([...seats][0]);
		},
		async pay() {
			const ways = this.ways;
			const bill = this.billName;
			// The same id goes with every retry, so a lost answer never charges twice.
			const payments = this.money.payments.map(({ mode, amount }) => ({ mode, amount, client_id: `${this.paymentId}-${mode}`.slice(0, 140) }));
			const data = await this.run("pay", { order: this.order.name, bill, payments });
			if (!data) return;
			this.paymentId = uid();
			this.lastChange = data.bill.payments.at(-1)?.change || 0;
			if (read("print-kot") && data.tickets?.length) printKitchen(data.order.name);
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
			printBill(this.data.order, this.bill, this.data.taxes);
		},
		printAll() {
			printOrder(this.data.order, this.settled, this.data.taxes);
		},
	},
};
</script>
