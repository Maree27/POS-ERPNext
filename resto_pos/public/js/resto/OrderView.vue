<template>
	<div class="page order" :class="{ 'ticket-open': ticketOpen }">
		<section class="menu" @scroll.passive="more">
			<header class="bar">
				<button class="icon-btn" aria-label="Back" @click="leave"><Icon name="back" /></button>
				<h1>{{ heading }}</h1>
				<span v-if="order" class="muted not-phone">#{{ order.token }}</span>
				<div class="spacer"></div>
				<label class="search"><Icon name="search" /><span class="sr">Search dishes</span><input v-model="search" type="search" placeholder="Search dishes" /></label>
			</header>
			<div class="groups" role="tablist">
				<button role="tab" :aria-selected="!group" :class="{ on: !group }" @click="group = ''">All</button>
				<button v-for="row in tabs" :key="row.name" role="tab" :aria-selected="group === row.name" :class="{ on: group === row.name }" :style="{ '--tint': row.color }" @click="group = row.name">{{ row.name }}</button>
			</div>
			<div v-if="!state.menu" class="skeleton-grid"><i v-for="n in 12" :key="n"></i></div>
			<div v-else-if="!dishes.length" class="empty">
				<h2>{{ search ? "No dish matches" : "The menu is empty" }}</h2>
				<p>{{ search ? `Nothing called “${search}”. Check the spelling or clear the search.` : `Items show here once they have a selling price in ERPNext, in the price list ${state.menu.price_list || "of the POS Profile"}.` }}</p>
				<button v-if="search" class="btn" @click="search = ''">Clear search</button>
			</div>
			<div v-else class="dishes">
				<button v-for="dish in dishes.slice(0, limit)" :key="dish.item" class="dish" :disabled="soldOut(dish) || !canOrder" @click="tapDish(dish)">
					<DishArt :name="dish.name" :group="dish.group" :image="dish.image" :color="tint(dish.group)" />
					<span v-if="inCart(dish.item)" class="count">{{ inCart(dish.item) }}</span>
					<span v-if="soldOut(dish)" class="flag bad">Sold out</span>
					<span v-else-if="dish.portions !== null && dish.portions !== undefined && dish.portions <= 10" class="flag">{{ dish.portions > 0 ? `${dish.portions} left` : "Low stock" }}</span>
					<span class="dish-name">{{ dish.name }}</span>
					<span class="dish-price">{{ $money(price(dish)) }}<small v-if="dish.is_combo || dish.groups.length">{{ dish.is_combo ? "Combo" : "Add-ons" }}</small></span>
				</button>
			</div>
		</section>

		<button class="ticket-tab only-phone" @click="ticketOpen = true">
			<span class="count">{{ dishCount }}</span>
			<span class="grow">{{ cart.length ? "Review and send" : "View order" }}</span>
			<b>{{ $money(grandTotal) }}</b>
		</button>

		<aside class="ticket" aria-label="Order">
			<header class="ticket-head">
				<button class="icon-btn only-phone" aria-label="Back to menu" @click="ticketOpen = false"><Icon name="back" /></button>
				<div class="grow">
					<h2>{{ heading }}</h2>
					<p>
						<template v-if="order">#{{ order.token }} · {{ order.captain }} · {{ $clock(openFor) }}</template>
						<template v-else>New order</template>
					</p>
				</div>
				<button v-if="canMove" class="btn small" @click="sheet = 'move'"><Icon name="move" />Move</button>
				<button v-if="order && isOpen && !order.local && !order.outline" class="icon-btn" aria-label="More actions" @click="sheet = 'actions'"><Icon name="more" /></button>
			</header>

			<ol v-if="order" class="steps" aria-label="Progress">
				<li v-for="step in steps" :key="step.name" :class="step.state">{{ step.name }}</li>
			</ol>

			<div v-if="dineIn && isOpen" class="people">
				<span class="people-label"><Icon name="people" />Ordering for</span>
				<div class="people-row">
					<button v-for="n in people" :key="n" :class="{ on: person === n }" :aria-pressed="person === n" @click="person = n">{{ n ? `P${n}` : "Shared" }}</button>
					<button v-if="canOrder" aria-label="Add a person" @click="addPerson"><Icon name="plus" /></button>
				</div>
			</div>
			<button v-else-if="!dineIn && isOpen" class="guest-line" @click="sheet = 'guest'">
				<Icon :name="info.order_type === 'Online' ? 'globe' : 'bag'" />
				<span class="grow">{{ guestLine }}</span><Icon name="note" />
			</button>

			<div class="lines">
				<div v-if="order?.alert" class="call-out red" role="alert">
					<p v-for="text in order.alert.split('\n')" :key="text"><b>{{ text }}</b></p>
					<button v-if="$can('take_order') && !order.outline" class="btn" :disabled="busy" @click="act('orders.clear_alert', { order: order.name })">Got it, guest told</button>
				</div>
				<p v-if="order?.outline" class="hint boxed-hint">Earlier dishes of this order show when the connection is back. You can add more now.</p>
				<div v-if="!groups.length && !order?.outline" class="empty small">
					<h3>Nothing ordered yet</h3>
					<p>{{ dineIn ? "Pick a person, then tap their dishes." : "Tap dishes to add them." }}</p>
				</div>
				<section v-for="group in groups" :key="group.seat">
					<h3 v-if="dineIn">{{ group.seat ? `Person ${group.seat}` : "Shared" }}<small>{{ $money(group.total) }}</small><button v-if="canPayAlone(group)" class="btn small" @click="openBill(group.seat)"><Icon name="card" />Pay</button></h3>
					<div v-for="line in group.lines" :key="line.name || line.client_id" class="line" :class="[line.status, { draft: line.draft }]">
						<div v-if="line.draft" class="mini-step">
							<button :aria-label="`Remove one ${line.item_name}`" @click="change(line, -1)"><Icon :name="line.qty > 1 ? 'minus' : 'trash'" /></button>
							<b>{{ line.qty }}</b>
							<button :aria-label="`Add one ${line.item_name}`" @click="change(line, 1)"><Icon name="plus" /></button>
						</div>
						<b v-else class="line-qty">{{ $qty(line.qty) }}×</b>
						<div class="line-body">
							<button class="line-main" :disabled="!line.draft && (!isOpen || line.waiting || line.status === 'Cancelled')" @click="line.draft ? edit(line) : (chosen = line)">
								<span>{{ line.item_name }}</span>
								<small v-for="(text, index) in line.details" :key="index" class="detail">{{ text }}<em v-if="partStatus(line, index)">{{ partStatus(line, index) }}</em></small>
								<small v-if="line.takes" class="detail">Takes about {{ line.takes }}</small>
								<small v-if="line.reason" class="bad">{{ line.rejected ? "Kitchen: " : "" }}{{ line.reason }}</small>
							</button>
							<button v-if="notesOf(line).length || canNote(line)" class="line-note" :class="{ blank: !notesOf(line).length }" :disabled="!canNote(line)" :aria-label="`Note for ${line.item_name}`" @click="startNote(line)">
								<Icon name="note" /><span><span v-for="(text, index) in notesOf(line)" :key="index">{{ text }}</span><template v-if="!notesOf(line).length">Add note</template></span>
							</button>
						</div>
						<div class="line-end">
							<b>{{ $money(line.amount - (line.discount || 0)) }}</b>
							<small v-if="line.returned" class="bad">{{ $qty(line.returned) }} returned</small>
							<small v-if="line.discount" class="good">{{ $qty(line.discount_percent) }}% off</small>
							<span v-if="!line.draft" class="pill" :class="line.status">{{ line.waiting ? "On this device" : line.rejected ? "Rejected" : line.paid >= line.qty && line.status !== "Cancelled" ? "Paid" : LABEL[line.status] }}</span>
						</div>
					</div>
				</section>
			</div>

			<footer class="ticket-foot">
				<dl v-if="grandTotal || order">
					<template v-if="order && !cart.length">
						<div v-if="order.totals.discount"><dt>Discount</dt><dd>−{{ $money(order.totals.discount) }}</dd></div>
						<div v-if="order.totals.service_charge"><dt>Service charge</dt><dd>{{ $money(order.totals.service_charge) }}</dd></div>
						<div v-if="order.totals.delivery_charge"><dt>Delivery</dt><dd>{{ $money(order.totals.delivery_charge) }}</dd></div>
						<div v-if="order.totals.tax"><dt>Tax</dt><dd>{{ $money(order.totals.tax) }}</dd></div>
					</template>
					<div v-if="order?.totals.returned" class="bad"><dt>Returned</dt><dd>{{ $money(order.totals.returned) }}</dd></div>
					<div class="sum"><dt>{{ cart.length ? "Dishes so far" : "Total" }}</dt><dd>{{ $money(grandTotal) }}</dd></div>
				</dl>
				<div v-if="isOpen" class="foot-actions">
					<template v-if="cart.length">
						<button class="btn" :disabled="busy" @click="submit(false)">Hold</button>
						<button class="btn primary grow" :disabled="busy" @click="submit(true)"><Icon name="fire" />{{ busy ? "Sending…" : `Send ${cartCount} to kitchen` }}</button>
					</template>
					<template v-else-if="order">
						<button v-if="held" class="btn primary grow" :disabled="busy" @click="submit(true)"><Icon name="fire" />Send held dishes</button>
						<template v-if="order.local || order.waiting">
							<button v-if="order.local && order.status === 'In Kitchen' && $can('serve')" class="btn good grow" @click="finishHere"><Icon name="check" />{{ dineIn ? "Mark served" : "Hand over" }}</button>
							<button v-if="canPayHere" class="btn primary grow" @click="sheet = 'offline-pay'"><Icon name="card" />Bill and pay</button>
							<p v-if="order.payment_status === 'Paid'" class="paid-note"><Icon name="check" />Paid, waiting to be sent.</p>
						</template>
						<template v-else>
							<button v-if="hasReady && $can('serve')" class="btn good grow" :disabled="busy" @click="serve"><Icon name="check" />{{ dineIn ? "Mark served" : "Hand over" }}</button>
							<button v-if="order.items.some((row) => row.status !== 'Cancelled') && order.payment_status !== 'Paid' && $can('split_bill')" class="btn grow" :class="{ primary: !held && !hasReady }" @click="openBill()"><Icon name="card" />{{ $can("take_payment") ? "Bill and pay" : "Bill" }}</button>
							<p v-if="order.payment_status === 'Paid'" class="paid-note"><Icon name="check" />Paid. Closes once everything is {{ dineIn ? "served" : "handed over" }}.</p>
						</template>
						<button v-if="cooked && !order.local && !order.waiting" class="btn wide" @click="reprint"><Icon name="print" />Print kitchen ticket</button>
					</template>
				</div>
				<div v-else-if="order" class="foot-actions closed">
					<span class="pill" :class="order.status">{{ order.status }}</span>
					<button v-if="order.status === 'Completed' && !order.local" class="btn grow" @click="openBill()"><Icon name="orders" />Bills and receipts</button>
					<button v-if="canReturn" class="btn grow" @click="sheet = 'return'"><Icon name="back" />Return dishes</button>
					<button v-if="!dineIn && !order.local && $can('take_order')" class="btn grow" @click="orderAgain"><Icon name="plus" />Order again</button>
				</div>
			</footer>
		</aside>

		<DishSheet v-if="picking" :key="picking.line?.client_id || picking.dish.item + (picking.preset || '')" :dish="picking.dish" :line="picking.line" :online="info.order_type === 'Online'" :person="dineIn ? person : 0" :people="dineIn ? people : []" :preset="picking.preset" @close="picking = null" @combo="(row) => (picking = { dish: row.combo, line: null, preset: row.choice })" @save="keepPicked" />

		<Sheet v-if="noting" :title="`Note for ${noting.line.item_name}`" :subtitle="noting.line.status === 'Sent' ? 'The kitchen ticket changes too.' : ''" @close="noting = null">
			<NoteField v-model="noting.notes" :targets="noting.targets" />
			<template #actions><button class="btn primary big wide" :disabled="busy" @click="saveNote">Save note</button></template>
		</Sheet>

		<Sheet v-if="chosen" :title="`${$qty(chosen.qty)}× ${chosen.item_name}`" :subtitle="LABEL[chosen.status]" @close="chosen = null">
			<ul v-if="chosen.details.length" class="plain"><li v-for="(text, index) in chosen.details" :key="index">{{ text }}<b v-if="chosen.parts[index]">{{ LABEL[chosen.parts[index].status] }}</b></li></ul>
			<template v-if="dineIn && chosen.free === chosen.qty">
				<h3>Who is it for?</h3>
				<div class="chips">
					<button v-for="n in people" :key="n" class="chip" :class="{ on: chosen.seat === n }" :aria-pressed="chosen.seat === n" @click="setSeat(n)">{{ n ? `Person ${n}` : "Shared" }}</button>
				</div>
			</template>
			<template v-if="canDiscount(chosen)">
				<button v-if="!discounting" class="btn wide" @click="discounting = true"><Icon name="tag" />{{ chosen.discount_percent ? `Change discount (${$qty(chosen.discount_percent)}%)` : "Discount on this dish" }}</button>
				<DiscountForm v-else :order="order" :dish="chosen" @done="discounted" />
			</template>
			<p v-if="discounting"></p>
			<ReasonForm v-else-if="!partServed(chosen) && chosen.free && (chosen.status === 'New' || $can('void_sent'))" :max="chosen.free" :need-reason="chosen.status !== 'New'" action="Remove from order" @submit="cancelLine" />
			<p v-else-if="partServed(chosen)" class="hint">Served dishes stay on the bill. Use a discount if something was wrong.</p>
			<p v-else-if="chosen.free" class="hint">This dish is in the kitchen. A manager can remove it.</p>
		</Sheet>

		<Sheet v-if="sheet === 'actions'" title="Order actions" @close="sheet = null">
			<div class="menu-list">
				<button v-if="dineIn && $can('move_order')" @click="sheet = 'move'"><Icon name="move" />Move guests to another table</button>
				<button v-if="order.items.length" @click="sheet = 'split'"><Icon name="split" />Split dishes into another order</button>
				<button v-if="dineIn && $can('move_order')" @click="go('floor', order.table_no)"><Icon name="floor" />Join, split or share the table</button>
				<button v-if="$can('move_order')" @click="sheet = 'merge'"><Icon name="link" />Merge into another order</button>
				<button v-if="$can('move_order')" @click="pickCaptain"><Icon name="people" />Change captain</button>
				<button @click="sheet = 'guest'"><Icon name="people" />Guest details</button>
				<button @click="reprint"><Icon name="print" />Print kitchen tickets</button>
				<button v-if="$can('void_sent') || !order.items.some((row) => row.status !== 'New')" class="danger" @click="sheet = 'cancel'"><Icon name="trash" />Cancel order</button>
			</div>
		</Sheet>
		<Sheet v-if="sheet === 'cancel'" :title="`Cancel order #${order.token}?`" subtitle="The kitchen is told straight away." @close="sheet = null">
			<ReasonForm :need-reason="order.items.some((row) => row.status !== 'New')" action="Cancel order" @submit="cancelOrder" />
		</Sheet>
		<Sheet v-if="sheet === 'guest'" title="Guest details" @close="sheet = null">
			<label v-if="dineIn">Number of guests<input v-model.number="guest.guests" type="number" min="1" inputmode="numeric" /></label>
			<GuestForm v-model="guest" />
			<p v-if="tried && missing(guest)" class="bad" role="alert">{{ missing(guest) }}</p>
			<template #actions><button class="btn primary wide" @click="saveGuest">Save</button></template>
		</Sheet>
		<MoveSheet v-if="['split', 'merge'].includes(sheet)" :mode="sheet" :order="order" @close="sheet = null" @done="moved" />
		<SeatMove v-if="sheet === 'move'" :order="order" @close="sheet = null" @done="moved" />
		<Sheet v-if="sheet === 'captain'" title="Who takes over?" @close="sheet = null">
			<div class="menu-list"><button v-for="row in captains" :key="row.name" :class="{ on: row.full_name === order.captain }" @click="setCaptain(row.name)">{{ row.full_name }}</button></div>
		</Sheet>
		<OfflinePay v-if="sheet === 'offline-pay'" :order="order" @close="sheet = null" @paid="paidHere" />
		<Sheet v-if="state.kept" title="Saved on this device" :subtitle="`Number ${state.kept[0].token}`" @close="state.kept = null">
			<p>The kitchen screen gets this order when the connection is back. Until then, print the ticket or tell the kitchen.</p>
			<template #actions><div class="foot-actions"><button class="btn grow" @click="state.kept = null">Close</button><button class="btn primary grow" @click="printKept"><Icon name="print" />Print kitchen ticket</button></div></template>
		</Sheet>
		<CheckoutSheet v-if="sheet === 'checkout'" :order="order" :seat="paySeat" @close="closeCheckout" @update="order = $event" @return="sheet = 'return'" />
		<ReturnSheet v-if="sheet === 'return'" :order="order" @close="sheet = null" @done="order = $event" />

		<Sheet v-if="usage" title="Sent to the kitchen" subtitle="Recipe stock after this order" @close="usage = null">
			<table class="data">
				<thead><tr><th>Ingredient</th><th class="r">Before</th><th class="r">Used</th><th class="r">After</th></tr></thead>
				<tbody>
					<tr v-for="row in usage" :key="row.item" :class="{ short: row.short }">
						<td>{{ row.item_name }}</td><td class="r">{{ $qty(row.before) }}</td><td class="r">{{ $qty(row.used) }}</td><td class="r"><b>{{ $qty(row.after) }}</b> {{ row.uom }}</td>
					</tr>
				</tbody>
			</table>
			<template #actions><button class="btn primary wide" @click="usage = null">Close</button></template>
		</Sheet>
	</div>
</template>

<script>
import { ageing, answeredAt, attempt, boot, call, can, go, loadMenu, onChange, read, span, state, toast, uid, write } from "./store";
import { finishOffline, localOrder, onSent, outline, sentName, submitOffline, withWaiting } from "./offline";
import { printKitchen, printTickets } from "./print";
import { combosWith, missing } from "./rules";
import CheckoutSheet from "./CheckoutSheet.vue";
import DiscountForm from "./DiscountForm.vue";
import DishArt from "./DishArt.vue";
import DishSheet from "./DishSheet.vue";
import GuestForm from "./GuestForm.vue";
import MoveSheet from "./MoveSheet.vue";
import NoteField from "./NoteField.vue";
import OfflinePay from "./OfflinePay.vue";
import ReasonForm from "./ReasonForm.vue";
import ReturnSheet from "./ReturnSheet.vue";
import SeatMove from "./SeatMove.vue";

// Dishes drawn at first, and added each time the list is scrolled to its end.
const BATCH = 120;
const LABEL = { New: "Held", Sent: "Sent", Preparing: "Cooking", Ready: "Ready", Served: "Served", Cancelled: "Cancelled" };
const STEPS = ["Open", "In Kitchen", "Ready", "Served", "Completed"];
const STEP_NAMES = { "In Kitchen": "Kitchen", Completed: "Paid" };

export default {
	components: { CheckoutSheet, DiscountForm, DishArt, DishSheet, GuestForm, MoveSheet, NoteField, OfflinePay, ReasonForm, ReturnSheet, SeatMove },
	props: { id: String },
	data() {
		return {
			LABEL,
			boot,
			state,
			order: null,
			draft: this.id === "new" ? state.draft || read("draft") : null,
			cart: [],
			search: "",
			group: "",
			limit: BATCH,
			person: 0,
			extraPeople: 0,
			picking: null, // {dish, line} while the dish sheet is open
			chosen: null,
			discounting: false,
			noting: null, // {line, targets, notes} while a note is written
			paySeat: null, sheet: null,
			guest: {},
			usage: null,
			busy: false,
			ticketOpen: false,
			tried: false,
			captains: [],
			loadedAt: Date.now(),
		};
	},
	computed: {
		info() {
			return this.order || this.draft || {};
		},
		dineIn() {
			return this.info.order_type === "Dine In";
		},
		isOpen() {
			return !this.order || !["Completed", "Cancelled"].includes(this.order.status);
		},
		canOrder() {
			return can("take_order") && this.isOpen;
		},
		heading() {
			const row = this.info;
			if (this.dineIn) return `Table ${row.table_no}${row.party && row.party !== "A" ? ` / ${row.party}` : ""}`;
			return row.order_type === "Online" ? row.channel : row.order_type || "";
		},
		guestLine() {
			const row = this.info;
			const by = row.promised_at && `Ready by ${row.promised_at.slice(11, 16)}`;
			return [row.customer_name, row.phone, row.channel_ref && `Ref ${row.channel_ref}`, row.delivery_mode === "Delivery" && "Delivery", by].filter(Boolean).join(" · ") || "Add guest name and phone";
		},
		canMove() {
			return this.order && this.dineIn && this.isOpen && !this.order.local && !this.order.outline && can("move_order");
		},
		canReturn() {
			return this.order?.status === "Completed" && !this.order.local && can("refund") && this.order.items.some((row) => row.paid > (row.returned || 0));
		},
		openFor() {
			return ageing(this.order.open_seconds, this.loadedAt);
		},
		cartKey() {
			return "cart:" + (this.id === "new" ? "new:" + this.draft?.client_id : this.id);
		},
		tabs() {
			return this.state.menu?.tabs || [];
		},
		dishes() {
			const words = this.search.trim().toLowerCase();
			return (this.state.menu?.dishes || [])
				.filter((dish) => !dish.hidden && !(boot.hide_unavailable && this.soldOut(dish)))
				.filter((dish) => (words ? dish.name.toLowerCase().includes(words) : !this.group || dish.group === this.group));
		},
		people() {
			const seats = [...(this.order?.items || []), ...this.cart].map((row) => row.seat);
			const last = Math.max(this.info.guests || 1, this.extraPeople, ...seats);
			return Array.from({ length: last + 1 }, (_, i) => i);
		},
		groups() {
			const lines = [...(this.order?.items || []), ...this.cart.map((row) => this.cartLine(row))];
			if (!this.dineIn) return lines.length ? [{ seat: 0, lines }] : [];
			return this.people
				.map((seat) => {
					const mine = lines.filter((row) => row.seat === seat);
					return { seat, lines: mine, total: mine.reduce((sum, row) => sum + row.amount - (row.discount || 0), 0) };
				})
				.filter((group) => group.lines.length);
		},
		cartCount() {
			return this.cart.reduce((sum, row) => sum + row.qty, 0);
		},
		dishCount() {
			return this.cartCount + (this.order?.items || []).filter((row) => row.status !== "Cancelled").reduce((sum, row) => sum + row.qty, 0);
		},
		grandTotal() {
			if (this.order && !this.cart.length) return this.order.totals.total;
			return (this.order?.totals.subtotal || 0) + this.cart.reduce((sum, row) => sum + row.qty * row.rate, 0);
		},
		held() {
			return this.order?.items.some((row) => row.status === "New");
		},
		cooked() {
			return this.order?.items.some((row) => ["Sent", "Preparing", "Ready"].includes(row.status));
		},
		hasReady() {
			return this.order?.items.some((row) => row.status === "Ready" || row.parts.some((part) => part.status === "Ready"));
		},
		/** Without a connection a whole bill can still be paid, when this device knows all of it. */
		canPayHere() {
			const order = this.order;
			return can("take_payment") && order.payment_status === "Unpaid" && !order.outline && order.totals.total > 0;
		},
		steps() {
			const at = STEPS.indexOf(this.order.status);
			return STEPS.filter((name) => this.dineIn || name !== "Served").map((name) => {
				const index = STEPS.indexOf(name);
				return { name: STEP_NAMES[name] || name, state: index < at ? "done" : index === at ? "now" : "" };
			});
		},
	},
	watch: {
		group: "fromTop",
		search: "fromTop",
		chosen() {
			this.discounting = false;
		},
		sheet(value) {
			if (value === "guest") {
				this.guest = { ...this.info };
				this.tried = false;
			}
		},
	},
	async created() {
		if (this.id === "new") {
			if (!this.draft) return go("floor");
			write("draft", this.draft);
			if (this.draft.again) this.fillAgain();
		} else await this.load();
		this.cart = read(this.cartKey, []);
		this.stopSent = onSent(this.load);
		this.person = this.dineIn && (this.info.guests || 1) > 1 ? 1 : 0;
		this.stop = onChange(["order", "payment", "floor"], this.load);
		loadMenu(true).catch((error) => {
			if (!state.menu) toast(error.message, "bad");
		});
	},
	beforeUnmount() {
		this.stop?.();
		this.stopSent?.();
	},
	methods: {
		fromTop() {
			this.limit = BATCH;
		},
		more({ target }) {
			if (this.limit < this.dishes.length && target.scrollTop + target.clientHeight * 2 > target.scrollHeight) this.limit += BATCH;
		},
		async load() {
			if (this.id === "new" || this.busy) return;
			if (this.id.startsWith("local-")) return this.loadLocal();
			try {
				const order = await call("orders.get_order", { name: this.id });
				this.loadedAt = answeredAt(order);
				this.order = withWaiting(order);
			} catch (error) {
				const known = error.offline && outline(this.id);
				if (known) {
					this.order = withWaiting(known);
					return;
				}
				toast(error.message, "bad");
				if (!this.order && !error.offline) go("orders");
			}
		},
		loadLocal() {
			const id = this.id.slice(6);
			const order = localOrder(id);
			if (order) {
				this.order = order;
				this.loadedAt = order.opened;
			} else if (sentName(id)) go("order", sentName(id));
			else go("orders");
		},
		missing,
		go,
		/** Dishes of an earlier order, at today's prices. */
		async fillAgain() {
			await loadMenu().catch(() => {});
			for (const row of this.draft.again) {
				const dish = state.menu?.dishes.find((other) => other.item === row.item);
				if (!dish || this.soldOut(dish) || dish.is_combo || dish.groups.length) toast(`${row.item_name}: please choose it again.`);
				else this.add(dish, { qty: row.qty, rate: this.price(dish), seat: 0, notes: row.notes || "", addons: [], parts: [], details: [] });
			}
			this.draft = { ...this.draft, again: null };
			write("draft", this.draft);
		},
		orderAgain() {
			const { order_type, channel, customer_name, phone, address, delivery_mode, delivery_charge, items } = this.order;
			const again = items.filter((row) => row.status !== "Cancelled").map(({ item, item_name, qty, notes }) => ({ item, item_name, qty, notes }));
			state.draft = { order_type, channel, customer_name, phone, address, delivery_mode, delivery_charge, guests: 1, client_id: uid(), again };
			go("order", "new");
		},
		/** One guest pays for their own dishes while the others keep eating. */
		canPayAlone(group) {
			const order = this.order;
			if (!order || order.local || order.waiting || order.outline || !state.online || this.cart.length || !this.isOpen || this.groups.length < 2) return false;
			return can("take_payment") && can("split_bill") && group.lines.some((row) => row.free > 0);
		},
		canDiscount(line) {
			return (can("discount") || boot.discounts_off) && line.free > 0 && line.status !== "Cancelled" && state.online && !this.order.local && !this.order.waiting;
		},
		discounted({ order }) {
			this.order = order;
			this.chosen = null;
		},
		openBill(seat = null) {
			this.paySeat = seat;
			this.sheet = this.canPayHere && !state.online ? "offline-pay" : "checkout";
		},
		async pickCaptain() {
			this.captains = (await attempt("orders.get_captains")) || [];
			this.sheet = "captain";
		},
		async setCaptain(captain) {
			if (await this.act("orders.set_captain", { order: this.order.name, captain }, "Captain changed")) this.sheet = null;
		},
		finishHere() {
			if (finishOffline(this.order)) this.load();
		},
		paidHere() {
			this.sheet = null;
			this.load();
			go(this.dineIn ? "floor" : "orders");
		},
		printKept() {
			printTickets(state.kept);
			state.kept = null;
		},
		leave() {
			go(this.dineIn ? "floor" : "orders");
		},
		price(dish) {
			return this.info.order_type === "Online" && dish.online_price ? dish.online_price : dish.price;
		},
		tint(group) {
			return this.tabs.find((row) => row.name === group)?.color || "#2E7D5B";
		},
		soldOut(dish) {
			return !dish.available || (this.state.menu.policy === "Block" && dish.portions !== null && dish.portions !== undefined && dish.portions < 1);
		},
		inCart(item) {
			return this.cart.filter((row) => row.item === item).reduce((sum, row) => sum + row.qty, 0);
		},
		cartLine(row) {
			const time = this.state.menu?.dishes.find((dish) => dish.item === row.item)?.cook_time;
			// Guests should know before the order goes to the kitchen.
			return { ...row, draft: true, amount: row.qty * row.rate, takes: time >= boot.late_minutes * 60 ? span(time) : "" };
		},
		keep() {
			write(this.cartKey, this.cart.length ? this.cart : null);
		},
		tapDish(dish) {
			if (dish.is_combo || dish.groups.length || combosWith(dish).length) this.picking = { dish, line: null };
			else this.add(dish, { qty: 1, rate: this.price(dish), seat: this.dineIn ? this.person : 0, notes: "", addons: [], parts: [], details: [] });
		},
		add(dish, values) {
			const same = this.cart.find((row) => row.item === dish.item && this.sameChoice(row, values));
			if (same) same.qty += values.qty;
			else this.cart.push({ client_id: uid(), item: dish.item, item_name: dish.name, ...values });
			this.keep();
		},
		sameChoice(row, values) {
			const key = ({ seat, notes, addons = [], parts = [] }) => JSON.stringify([seat, notes, addons, parts]);
			return key(row) === key(values);
		},
		edit(line) {
			const row = this.inBasket(line);
			const dish = this.state.menu?.dishes.find((other) => other.item === row.item);
			if (dish) this.picking = { dish, line: row };
			else toast(`${row.item_name} is no longer on the menu.`, "bad");
		},
		/** The dishes of a line that can still get a note: until the kitchen starts them. */
		noteTargets(line) {
			const parts = (line.parts || []).map((part, index) => ({ key: line.draft ? index : part.name, name: part.item_name || line.details[index], status: part.status, notes: part.notes ?? line.notes }));
			const rows = parts.length ? parts : [{ key: line.draft ? "" : line.name, name: line.item_name, status: line.status, notes: line.notes }];
			return line.draft ? rows : rows.filter((row) => ["New", "Sent"].includes(row.status));
		},
		canNote(line) {
			return this.canOrder && !line.waiting && !this.order?.outline && this.noteTargets(line).length > 0;
		},
		notesOf(line) {
			const parts = (line.parts || []).map((part, index) => part.notes && `${part.item_name || line.details[index]}: ${part.notes}`);
			return [line.notes, ...parts].filter(Boolean);
		},
		startNote(line) {
			const targets = this.noteTargets(line);
			this.noting = { line, targets, notes: Object.fromEntries(targets.map((row) => [row.key, row.notes || ""])) };
		},
		async saveNote() {
			const { line, notes } = this.noting;
			if (line.draft) {
				const row = this.inBasket(line);
				if (row.parts?.length) {
					row.parts = row.parts.map((part, index) => ({ ...part, notes: notes[index].trim() }));
					row.notes = "";
				} else row.notes = notes[""].trim();
				this.keep();
			} else {
				const result = await this.act("orders.set_notes", { order: this.order.name, notes }, "Note saved");
				if (!result) return;
				if (read("print-kot")) printTickets(result.tickets);
			}
			this.noting = null;
		},
		keepPicked(values) {
			const { dish, line } = this.picking;
			if (line) Object.assign(line, values);
			else this.add(dish, values);
			this.keep();
			this.picking = null;
		},
		/** Where one dish of a combo is, when that differs from the combo as a whole. */
		partStatus(line, index) {
			const part = line.draft ? null : line.parts[index];
			return part && part.status !== line.status ? LABEL[part.status] : "";
		},
		partServed(line) {
			return line.status === "Served" || line.parts.some((part) => part.status === "Served");
		},
		inBasket(line) {
			return this.cart.find((row) => row.client_id === line.client_id);
		},
		change(line, by) {
			const row = this.inBasket(line);
			row.qty += by;
			if (row.qty < 1) this.cart = this.cart.filter((other) => other !== row);
			this.keep();
		},
		addPerson() {
			this.extraPeople = this.people.length;
			this.person = this.extraPeople;
		},
		/** Runs one server action at a time and shows the order it returns. */
		async act(method, args, success) {
			if (this.busy) return undefined;
			this.busy = true;
			const result = await attempt(method, args, success);
			this.busy = false;
			if (result?.items) {
				this.order = result;
				this.loadedAt = Date.now();
			}
			return result;
		},
		async submit(send) {
			const chosen = (rows = []) => rows.map(({ addon, count }) => ({ addon, count }));
			const lines = this.cart.map(({ client_id, item, qty, seat, notes, addons, parts = [] }) => ({ client_id, item, qty, seat, notes, addons: chosen(addons), parts: parts.map((part) => ({ choice: part.choice, notes: part.notes, addons: chosen(part.addons) })) }));
			const { reservation, ...details } = this.draft || {};
			const people = this.dineIn ? this.people.length - 1 : 1;
			const args = this.order
				? { order: this.order.name, details: { guests: Math.max(this.order.guests, people) }, lines, send: send ? 1 : 0 }
				: { details: { ...details, guests: Math.max(details.guests || 1, people) }, reservation, lines, send: send ? 1 : 0 };
			const result = await this.sendOrKeep(args, send);
			if (!result) return;
			write(this.cartKey, null);
			const shown = this.cart;
			this.cart = [];
			this.ticketOpen = false;
			if (result.id) return this.showKept(result, shown);
			if (send) {
				if (result.usage.some((row) => row.short)) this.usage = result.usage;
				else toast(`Sent to ${[...new Set(result.tickets.map((row) => row.station))].join(" and ")}`, "good");
				if (read("print-kot")) printKitchen(result.name);
			} else toast("Order held. Send it when the guests are ready.");
			if (this.id === "new") {
				state.draft = null;
				write("draft", null);
				if (!this.usage) go(this.dineIn && window.innerWidth < 720 ? "floor" : "order", this.dineIn && window.innerWidth < 720 ? "" : result.name);
				else history.replaceState({}, "", "/resto/order/" + result.name);
			}
			loadMenu(true).catch(() => {});
		},
		/** Send to the server, or keep the order on this device when it cannot be reached. */
		async sendOrKeep(args, send) {
			if (this.busy) return null;
			const local = this.order?.local || this.order?.waiting;
			if (!local) {
				this.busy = true;
				try {
					const result = await call("orders.submit", args);
					this.order = result;
					this.loadedAt = Date.now();
					return result;
				} catch (error) {
					if (!error.offline) {
						toast(error.message, "bad", 6000);
						return null;
					}
				} finally {
					this.busy = false;
				}
			}
			if (!send) {
				toast("Held dishes stay on this device until you send them.");
				return null;
			}
			const shown = this.cart.map((row) => ({ ...row }));
			const id = submitOffline({ order: this.order, details: args.details, reservation: args.reservation, lines: args.lines, shown });
			return id && { id };
		},
		/** An order was kept here: show it, and offer paper tickets because the kitchen screen is not told yet. */
		async showKept({ id }, lines) {
			const wasNew = this.id === "new";
			if (wasNew) {
				state.draft = null;
				write("draft", null);
			}
			const order = wasNew ? localOrder(id.slice(6)) : this.order;
			const tickets = this.paperTickets(order, lines);
			if (read("print-kot")) printTickets(tickets);
			else state.kept = tickets;
			if (wasNew) go("order", id);
			else await this.load();
		},
		paperTickets(order, lines) {
			const dishes = Object.fromEntries((state.menu?.dishes || []).map((dish) => [dish.item, dish]));
			const stations = {};
			const put = (dish, row) => (stations[dish?.station || "Kitchen"] ??= []).push(row);
			for (const line of lines) {
				const dish = dishes[line.item];
				const base = { seat: line.seat, notes: line.notes };
				if (!line.parts?.length) put(dish, { ...base, item_name: line.item_name, qty: line.qty, addons: line.details.join(", ") });
				line.parts?.forEach((part, index) => {
					const choice = dish?.slots.flatMap((slot) => slot.choices).find((row) => row.name === part.choice);
					put(dishes[choice?.dish], { ...base, notes: part.notes ?? line.notes, item_name: line.details[index], qty: line.qty, combo: line.item_name });
				});
			}
			const time = new Date();
			const sent_at = `${time.toISOString().slice(0, 11)}${time.toTimeString().slice(0, 5)}`;
			return Object.entries(stations).map(([station, items]) => ({ ...order, station, items, sent_at, kot_type: "New", promised_at: order.promised_at?.slice(11, 16) }));
		},
		serve() {
			this.act("orders.serve", { order: this.order.name }, this.dineIn ? "Marked as served" : "Handed over");
		},
		async setSeat(seat) {
			if (await this.act("orders.set_seat", { order: this.order.name, row: this.chosen.name, seat })) this.chosen = null;
		},
		async cancelLine({ qty, reason }) {
			const picks = [{ row: this.chosen.name, qty }];
			if (await this.act("orders.cancel_items", { order: this.order.name, picks, reason }, "Removed")) this.chosen = null;
		},
		async cancelOrder({ reason }) {
			if ((await this.act("orders.cancel_order", { order: this.order.name, reason }, "Order cancelled")) !== undefined) this.leave();
		},
		async saveGuest() {
			this.tried = true;
			if (missing(this.guest)) return;
			if (this.order) {
				if (this.order.local) return toast("Guest details can change once the order is sent.", "bad");
				const fields = ["customer_name", "phone", "address", "channel", "channel_ref", "guests", "delivery_mode", "delivery_charge", "rider", "promised_at", "notes"];
				const details = Object.fromEntries(fields.filter((field) => this.guest[field] !== undefined).map((field) => [field, this.guest[field]]));
				if (!(await this.act("orders.submit", { order: this.order.name, details, lines: [], send: 0 }, "Saved"))) return;
			} else {
				this.draft = { ...this.guest };
				write("draft", this.draft);
			}
			this.sheet = null;
		},
		async reprint() {
			this.sheet = null;
			await printKitchen(this.order.name);
		},
		moved(target) {
			this.sheet = null;
			if (target && target !== this.order.name) go("order", target);
			else this.load();
		},
		closeCheckout() {
			this.sheet = null;
			if (this.order.status === "Completed" && this.dineIn) go("floor");
		},
	},
};
</script>
