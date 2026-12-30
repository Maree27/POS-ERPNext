<template>
	<div class="page kitchen">
		<header class="bar">
			<h1>Kitchen</h1>
			<div class="tabs" role="tablist">
				<button role="tab" :aria-selected="!station" :class="{ on: !station }" @click="pick('')">All <small>{{ count("") }}</small></button>
				<button v-for="row in stations" :key="row.name" role="tab" :aria-selected="station === row.name" :class="{ on: station === row.name }" @click="pick(row.name)">{{ row.name }} <small>{{ count(row.name) }}</small></button>
			</div>
			<div class="seg"><button v-for="(label, key) in SECTIONS" :key="key" :class="{ on: section === key }" :aria-pressed="section === key" @click="show(key)">{{ label }}{{ size(key) }}</button></div>
			<div class="spacer"></div>
			<ul v-if="section === 'todo'" class="heat-key" aria-label="Timer colours, counted from Accept">
				<li><i class="green"></i>On time</li><li><i class="yellow"></i>{{ limits.warn }} min</li><li><i class="red"></i>{{ limits.late }} min</li>
			</ul>
			<button class="btn" :aria-pressed="sound" @click="toggleSound">{{ sound ? "Sound on" : "Sound off" }}</button>
		</header>

		<template v-if="section === 'served' && served">
			<p class="hint">All orders served today, the latest first.{{ served.more ? " Only the last 1,000 tickets are listed. The rest are under Orders, Previous." : "" }}</p>
			<div v-if="!served.orders.length" class="empty"><h2>Nothing served yet</h2><p>Orders come here when they are marked as served.</p></div>
			<div v-else class="kots">
				<article v-for="card in served.orders" :key="card.order" class="kot served">
					<header>
						<div class="grow">
							<h2>{{ place(card) }}<small v-if="card.party && card.party !== 'A'"> / {{ card.party }}</small></h2>
							<p>#{{ card.token }}<template v-if="card.captain"> · {{ card.captain }}</template><template v-if="card.customer_name"> · {{ card.customer_name }}</template></p>
						</div>
						<strong>{{ card.served_at.slice(11) }}</strong>
					</header>
					<section v-for="part in card.parts" :key="part.name" class="kot-part">
						<h3 class="kot-bar"><span class="grow">{{ part.station }}<small>{{ part.sent_at }} to {{ part.served_at }}</small></span><span class="timer" :class="heat(part.took, part)">{{ $clock(part.took) }}</span></h3>
						<ul>
							<li v-for="(line, index) in part.items" :key="index"><div><b>{{ $qty(line.qty) }}</b><span class="grow">{{ line.item_name }}<small v-if="line.notes" class="cook-note"><Icon name="note" />{{ line.notes }}</small><small v-if="line.addons" class="extra">+ {{ line.addons }}</small></span><small v-if="line.seat" class="seat">P{{ line.seat }}</small></div></li>
						</ul>
					</section>
				</article>
			</div>
		</template>
		<template v-else>
		<div v-if="hidden && section === 'todo'" class="strip info" role="status"><span>Only {{ station }} is shown here. {{ hidden === 1 ? "1 ticket is" : `${hidden} tickets are` }} waiting at other stations.</span><button class="btn" @click="pick('')">Show all</button></div>
		<div v-if="!loaded || section === 'served'" class="skeleton-grid"><i v-for="n in 6" :key="n"></i></div>
		<div v-else-if="!tickets.length && section === 'ready'" class="empty"><h2>Nothing is waiting to be served</h2><p>Orders come here when the kitchen marks them as ready, and stay until they are served.</p></div>
		<div v-else-if="!tickets.length" class="empty"><h2>All caught up</h2><p>New tickets appear here as soon as they are sent.</p></div>
		<p v-if="tickets.length >= 200 && section !== 'served'" class="strip warn">Showing the 200 oldest tickets. Pick a station to see fewer.</p>
		<div v-if="tickets.length && section !== 'served'" class="kots">
			<article v-for="card in cards" :key="card.key" class="kot" :class="look(card.parts[0])">
				<header>
					<div class="grow">
						<h2>{{ place(card.parts[0]) }}<small v-if="card.party"> / {{ card.party }}</small></h2>
						<p>#{{ card.parts[0].token }}<template v-if="card.parts.length === 1"> · {{ card.parts[0].station }} · {{ card.parts[0].sent_at }}</template><template v-if="card.parts[0].captain"> · {{ card.parts[0].captain }}</template></p>
					</div>
					<strong v-if="card.parts.length === 1" class="kot-clock">{{ clockText(card.parts[0]) }}</strong>
					<button class="kot-print" :aria-label="`Print the kitchen ticket of order ${card.parts[0].token}`" @click="print(card)"><Icon name="print" /></button>
				</header>
				<p v-if="card.facts.length" class="kot-guest"><span v-for="text in card.facts" :key="text">{{ text }}</span></p>
				<p v-if="card.parts[0].order_notes" class="kot-note">{{ card.parts[0].order_notes }}</p>
				<section v-for="kot in card.parts" :key="kot.name" class="kot-part" :class="look(kot)">
					<h3 v-if="card.parts.length > 1" class="kot-bar"><span class="grow">{{ kot.station }}<small>{{ kot.sent_at }}</small></span><strong>{{ kot.status === "Ready" ? "Ready" : clockText(kot) }}</strong></h3>
					<p v-if="kot.cook_time && kot.kot_type !== 'Cancel'" class="cook-time"><Icon name="clock" />Takes {{ span(kot.cook_time) }}<b v-if="kot.due">Ready by {{ kot.due }}</b></p>
					<ul>
						<li v-for="line in kot.items" :key="line.name" :class="{ done: line.done, gone: line.cancelled || kot.kot_type === 'Cancel' }">
							<button :disabled="!canCook || line.cancelled || kot.kot_type === 'Cancel' || kot.status === 'Ready'" :aria-pressed="!!line.done" @click="tick(kot, line)">
								<b>{{ $qty(line.qty) }}</b>
								<span class="grow">{{ line.item_name }}<small v-if="line.notes && kot.kot_type !== 'Cancel'" class="cook-note"><Icon name="note" />{{ line.notes }}</small><small v-if="line.addons" class="extra">+ {{ line.addons }}</small><small v-if="line.combo" class="combo">{{ line.combo }}</small><small v-if="line.notes && kot.kot_type === 'Cancel'">{{ line.notes }}</small><small v-if="line.reject_reason">Rejected: {{ line.reject_reason }}</small></span>
								<small v-if="line.seat" class="seat">P{{ line.seat }}</small>
								<Icon v-if="line.done" name="check" />
							</button>
						</li>
					</ul>
					<footer v-if="kot.kot_type === 'Cancel'"><button v-if="canCook" class="btn wide" @click="move(kot, 'Served')">Got it</button></footer>
					<footer v-else-if="kot.status === 'Ready'">
						<button v-if="canCook" class="btn" aria-label="Back to cooking" @click="move(kot, 'Preparing')"><Icon name="back" /></button>
						<button class="btn good grow" @click="move(kot, 'Served')"><Icon name="check" />{{ kot.table_no ? "Served" : "Handed over" }}</button>
					</footer>
					<footer v-else-if="canCook">
						<button v-if="kot.status === 'Preparing'" class="btn" aria-label="Back to new" @click="move(kot, 'New')"><Icon name="back" /></button>
						<button class="btn danger" @click="startReject(kot)">Reject</button>
						<button class="btn primary grow" @click="move(kot, kot.status === 'New' ? 'Preparing' : 'Ready')">{{ kot.status === "New" ? "Accept" : "Ready" }}</button>
					</footer>
					<footer v-else><span class="pill" :class="kot.status">{{ kot.status === "New" ? "Waiting" : "Cooking" }}</span></footer>
				</section>
			</article>
		</div>

		</template>

		<Sheet v-if="rejecting" :title="`Reject ${place(rejecting)}?`" subtitle="The captain and the cashier see your note straight away." @close="rejecting = null">
			<fieldset>
				<legend>Which dishes?</legend>
				<div class="option-grid">
					<button v-for="line in rejecting.items.filter((row) => !row.cancelled)" :key="line.name" type="button" class="option" :class="{ on: refused.includes(line.name) }" :aria-pressed="refused.includes(line.name)" @click="toggle(line.name)">
						<span class="grow">{{ $qty(line.qty) }}× {{ line.item_name }}<small v-if="line.combo">The whole {{ line.combo }} goes</small></span><Icon v-if="refused.includes(line.name)" name="check" />
					</button>
				</div>
			</fieldset>
			<fieldset>
				<legend>Why?</legend>
				<div class="chips"><button v-for="text in REASONS" :key="text" type="button" class="chip" :class="{ on: reason === text }" :aria-pressed="reason === text" @click="reason = text">{{ text }}</button></div>
				<label class="note-input"><span class="sr">Note for the captain and cashier</span><input v-model="reason" maxlength="140" placeholder="Note for the captain and cashier" /></label>
			</fieldset>
			<div class="switch-row"><span class="grow"><b>Mark as sold out</b><small>Nobody can order these dishes until you turn them on again in Stock</small></span><button class="switch" role="switch" :aria-checked="soldOut" aria-label="Mark as sold out" @click="soldOut = !soldOut"><i></i></button></div>
			<template #actions><button class="btn danger wide" :disabled="!refused.length || !reason.trim() || busy" @click="reject">Reject {{ refused.length === 1 ? "1 dish" : `${refused.length} dishes` }}</button></template>
		</Sheet>
	</div>
</template>

<script>
import { chime } from "./alerts";
import { printTickets } from "./print";
import { ageing, answeredAt, attempt, boot, call, can, heat, onChange, read, span, toast, write } from "./store";

const REASONS = ["Meat not available", "Out of stock", "Kitchen too busy", "Station closed", "Note not clear"];
const RANK = { New: 0, Preparing: 1, Ready: 2 };
const SECTIONS = { todo: "To do", ready: "Ready", served: "Served" };

export default {
	data() {
		return {
			stations: boot.stations,
			// A station that was renamed or removed would hide every ticket.
			station: boot.stations.some((row) => row.name === read("station")) ? read("station") : "",
			board: [],
			SECTIONS,
			section: "todo",
			served: null,
			counts: [],
			loaded: false,
			loadedAt: 0,
			canCook: can("run_kitchen"),
			sound: read("kitchen-sound", false),
			REASONS,
			rejecting: null,
			refused: [],
			reason: "",
			soldOut: false,
			busy: false,
		};
	},
	computed: {
		tickets() {
			// New tickets wait for an answer, so they come first. Then late food.
			return this.board.filter((kot) => (kot.status === "Ready") === (this.section === "ready")).sort((a, b) => (b.kot_type === "Cancel") - (a.kot_type === "Cancel") || RANK[a.status] - RANK[b.status] || (b.age ?? -1) / b.late - (a.age ?? -1) / a.late || b.waited - a.waited);
		},
		/** One card for each order, so a table shows once with a part for every station and round. */
		cards() {
			const orders = new Map();
			for (const kot of this.tickets) orders.set(kot.order, [...(orders.get(kot.order) || []), kot]);
			const cards = [...orders].map(([key, parts]) => ({ key, parts, table: parts[0].table_no }));
			for (const card of cards) {
				const [{ party, promised_at, customer_name }] = card.parts;
				const shared = card.table && cards.some((other) => other !== card && other.table === card.table);
				card.party = party && (shared || party !== "A") ? party : "";
				const moved = card.parts.find((kot) => kot.moved_from)?.moved_from;
				card.facts = [moved && `Moved from table ${moved}`, promised_at && `Ready by ${promised_at}`, customer_name, card.parts.some((kot) => kot.offline) && "Taken offline", this.elsewhere(card)].filter(Boolean);
			}
			return cards;
		},
		hidden() {
			return this.station ? this.count("") - this.count(this.station) : 0;
		},
		limits() {
			const own = this.stations.find((row) => row.name === this.station) || {};
			return { warn: own.warn_minutes || boot.warn_minutes, late: own.late_minutes || boot.late_minutes };
		},
	},
	created() {
		this.load();
		this.stop = onChange(["kitchen", "order", "floor", "payment"], this.load);
	},
	beforeUnmount() {
		this.stop();
	},
	methods: {
		span,
		heat,
		async show(section) {
			Object.assign(this, { section, served: null });
			if (section !== "served") return;
			const served = await attempt("kitchen.get_served", { station: this.station || null });
			if (this.section !== "served") return;
			if (served) this.served = served;
			else this.section = "todo";
		},
		/** How many orders a section holds. Served is counted once it is open. */
		size(section) {
			if (section === "served") return this.served ? ` (${this.served.orders.length})` : "";
			const orders = new Set(this.board.filter((kot) => (kot.status === "Ready") === (section === "ready")).map((kot) => kot.order));
			return orders.size ? ` (${orders.size})` : "";
		},
		/** Says on a card that another part of the same order is in the other section. */
		elsewhere(card) {
			const others = this.board.filter((kot) => kot.order === card.key && kot.kot_type === "New" && (kot.status === "Ready") !== (this.section === "ready"));
			if (!others.length) return null;
			const dishes = others.flatMap((kot) => kot.items.filter((line) => !line.cancelled).map((line) => line.item_name));
			return `${this.section === "ready" ? "Not ready yet" : "Already ready"}: ${[...new Set(dishes)].join(", ")}`;
		},
		pick(station) {
			this.station = station;
			write("station", station);
			this.load();
		},
		async load() {
			const turn = (this.turn = (this.turn || 0) + 1);
			try {
				const result = await call("kitchen.get_board", { station: this.station || null });
				if (turn !== this.turn) return; // a newer answer is on its way
				const known = new Set(this.board.map((row) => row.name));
				if (this.loaded && this.sound && result.tickets.some((row) => !known.has(row.name))) chime();
				if (this.section === "served") this.served = await call("kitchen.get_served", { station: this.station || null });
				Object.assign(this, { board: result.tickets, counts: result.counts, loaded: true, loadedAt: answeredAt(result) });
			} catch (error) {
				if (!this.loaded) toast(error.message, "bad");
			}
		},
		async print(card) {
			const tickets = await attempt("kitchen.print_tickets", { tickets: card.parts.map((kot) => kot.name) });
			if (tickets) printTickets(tickets);
		},
		count(station) {
			return this.counts.filter((row) => (!station || row.station === station) && row.status !== "Ready").reduce((sum, row) => sum + row.tickets, 0);
		},
		age(kot) {
			return kot.took ?? ageing(kot.age ?? 0, this.loadedAt);
		},
		look(kot) {
			return kot.kot_type === "Cancel" ? "cancel" : "heat-" + this.tone(kot);
		},
		clockText(kot) {
			return kot.kot_type === "Cancel" ? "Cancel" : kot.status === "New" ? "New" : this.$clock(this.age(kot));
		},
		tone(kot) {
			return kot.status === "New" ? "new" : heat(this.age(kot), kot);
		},
		async move(kot, status) {
			const method = status === "Served" ? "serve_ticket" : "set_status";
			await attempt("kitchen." + method, status === "Served" ? { ticket: kot.name } : { ticket: kot.name, status });
			this.load();
		},
		place(kot) {
			if (kot.table_no) return `Table ${kot.table_no}`;
			return kot.channel || (kot.delivery_mode === "Delivery" ? "Delivery" : kot.order_type);
		},
		startReject(kot) {
			Object.assign(this, { rejecting: kot, refused: kot.items.filter((row) => !row.cancelled).map((row) => row.name), reason: "", soldOut: false });
		},
		toggle(name) {
			this.refused = this.refused.includes(name) ? this.refused.filter((row) => row !== name) : [...this.refused, name];
		},
		async reject() {
			this.busy = true;
			const result = await attempt("kitchen.reject", { ticket: this.rejecting.name, lines: this.refused, reason: this.reason, sold_out: this.soldOut ? 1 : 0 }, "Rejected. The captain and cashier see your note.");
			this.busy = false;
			if (result === undefined) return;
			this.rejecting = null;
			this.load();
		},
		async tick(kot, line) {
			line.done = line.done ? 0 : 1;
			const result = await attempt("kitchen.mark_line", { ticket: kot.name, line: line.name, done: line.done });
			if (result === undefined || result.status !== kot.status) this.load();
		},
		toggleSound() {
			this.sound = !this.sound;
			write("kitchen-sound", this.sound);
			if (this.sound) chime();
		},
	},
};
</script>
