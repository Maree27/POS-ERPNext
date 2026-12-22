<template>
	<div class="page kitchen">
		<header class="bar">
			<h1>Kitchen</h1>
			<div class="tabs" role="tablist">
				<button role="tab" :aria-selected="!station" :class="{ on: !station }" @click="pick('')">All <small>{{ count("") }}</small></button>
				<button v-for="row in stations" :key="row.name" role="tab" :aria-selected="station === row.name" :class="{ on: station === row.name }" @click="pick(row.name)">{{ row.name }} <small>{{ count(row.name) }}</small></button>
			</div>
			<div class="spacer"></div>
			<ul class="heat-key" aria-label="Timer colours">
				<li><i class="green"></i>On time</li><li><i class="yellow"></i>{{ limits.warn }} min</li><li><i class="red"></i>{{ limits.late }} min</li>
			</ul>
			<button class="btn" :aria-pressed="sound" @click="toggleSound">{{ sound ? "Sound on" : "Sound off" }}</button>
		</header>

		<div v-if="!loaded" class="skeleton-grid"><i v-for="n in 6" :key="n"></i></div>
		<div v-else-if="!tickets.length" class="empty"><h2>All caught up</h2><p>New tickets appear here as soon as they are sent.</p></div>
		<p v-if="tickets.length >= 200" class="strip warn">Showing the 200 oldest tickets. Pick a station to see fewer.</p>
		<div v-if="tickets.length" class="kots">
			<article v-for="kot in tickets" :key="kot.name" class="kot" :class="[kot.kot_type === 'Cancel' ? 'cancel' : 'heat-' + tone(kot), kot.status]">
				<header>
					<div class="grow">
						<h2>{{ place(kot) }}<small v-if="kot.party && kot.party !== 'A'"> / {{ kot.party }}</small></h2>
						<p>#{{ kot.token }} · {{ kot.station }} · {{ kot.sent_at }}<template v-if="kot.captain"> · {{ kot.captain }}</template></p>
					</div>
					<strong class="kot-clock">{{ kot.kot_type === "Cancel" ? "Cancel" : $clock(age(kot)) }}</strong>
				</header>
				<p v-if="kot.customer_name || kot.promised_at || kot.offline" class="kot-guest"><b v-if="kot.promised_at">Ready by {{ kot.promised_at }}</b><span v-if="kot.customer_name">{{ kot.customer_name }}</span><span v-if="kot.offline">Taken offline</span></p>
				<p v-if="kot.order_notes" class="kot-note">{{ kot.order_notes }}</p>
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
			</article>
		</div>

		<Sheet v-if="rejecting" :title="`Reject ${place(rejecting)}?`" subtitle="The captain sees your note straight away." @close="rejecting = null">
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
				<label class="note-input"><span class="sr">Note for the captain</span><input v-model="reason" maxlength="140" placeholder="Note for the captain" /></label>
			</fieldset>
			<div class="switch-row"><span class="grow"><b>Mark as sold out</b><small>Nobody can order these dishes until you turn them on again in Stock</small></span><button class="switch" role="switch" :aria-checked="soldOut" aria-label="Mark as sold out" @click="soldOut = !soldOut"><i></i></button></div>
			<template #actions><button class="btn danger wide" :disabled="!refused.length || !reason.trim() || busy" @click="reject">Reject {{ refused.length === 1 ? "1 dish" : `${refused.length} dishes` }}</button></template>
		</Sheet>
	</div>
</template>

<script>
import { ageing, answeredAt, attempt, boot, call, can, heat, onChange, read, toast, write } from "./store";

const REASONS = ["Meat not available", "Out of stock", "Kitchen too busy", "Station closed", "Note not clear"];
const RANK = { Preparing: 0, New: 0, Ready: 1 };

export default {
	data() {
		return {
			stations: boot.stations,
			station: read("station", ""),
			board: [],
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
			// Late food first, finished food last
			return [...this.board].sort((a, b) => (b.kot_type === "Cancel") - (a.kot_type === "Cancel") || RANK[a.status] - RANK[b.status] || b.age - a.age);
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
		pick(station) {
			this.station = station;
			write("station", station);
			this.load();
		},
		async load() {
			try {
				const result = await call("kitchen.get_board", { station: this.station || null });
				const known = new Set(this.board.map((row) => row.name));
				if (this.loaded && this.sound && result.tickets.some((row) => !known.has(row.name))) this.chime();
				Object.assign(this, { board: result.tickets, counts: result.counts, loaded: true, loadedAt: answeredAt(result) });
			} catch (error) {
				if (!this.loaded) toast(error.message, "bad");
			}
		},
		count(station) {
			return this.counts.filter((row) => (!station || row.station === station) && row.status !== "Ready").reduce((sum, row) => sum + row.tickets, 0);
		},
		age(kot) {
			return kot.took ?? ageing(kot.age, this.loadedAt);
		},
		tone(kot) {
			return heat(this.age(kot), kot.station);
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
			const result = await attempt("kitchen.reject", { ticket: this.rejecting.name, lines: this.refused, reason: this.reason, sold_out: this.soldOut ? 1 : 0 }, "Rejected. The captain has been told.");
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
			if (this.sound) this.chime();
		},
		chime() {
			this.audio = this.audio || new AudioContext();
			[880, 1175].forEach((pitch, index) => {
				const at = this.audio.currentTime + index * 0.16;
				const tone = this.audio.createOscillator();
				const volume = this.audio.createGain();
				tone.frequency.value = pitch;
				volume.gain.setValueAtTime(0.25, at);
				volume.gain.exponentialRampToValueAtTime(0.001, at + 0.45);
				tone.connect(volume).connect(this.audio.destination);
				tone.start(at);
				tone.stop(at + 0.5);
			});
		},
	},
};
</script>
