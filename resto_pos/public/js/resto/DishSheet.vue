<template>
	<Sheet :title="dish.name" :subtitle="dish.is_combo ? 'Combo' : dish.course" @close="$emit('close')">
		<div v-if="combos.length" class="option-grid one">
			<button v-for="row in combos" :key="row.combo.item" type="button" class="option upsell" @click="$emit('combo', row)"><Icon name="plus" /><span class="grow">Make it a {{ row.combo.name }}<small>{{ row.with }}</small></span><b>{{ $money(online && row.combo.online_price ? row.combo.online_price : row.combo.price) }}</b></button>
		</div>
		<p v-if="included.length" class="hint">Always included: {{ included.join(", ") }}.</p>
		<fieldset v-for="slot in choosable" :key="slot.slot" class="options">
			<legend>{{ slot.slot }}<small :class="{ bad: tried && !picked[slot.slot] }">Choose one</small></legend>
			<div class="option-grid">
				<button v-for="choice in slot.choices" :key="choice.name" type="button" class="option" :class="{ on: picked[slot.slot] === choice.name }" :aria-pressed="picked[slot.slot] === choice.name" :disabled="soldOut(inner(choice))" @click="picked[slot.slot] = choice.name">
					<span class="grow">{{ label(choice) }}</span>
					<small>{{ soldOut(inner(choice)) ? "Sold out" : choice.extra_price ? `+${$money(choice.extra_price)}` : "Included" }}</small>
				</button>
			</div>
		</fieldset>

		<template v-for="target in targets" :key="target.key">
			<fieldset v-for="group in target.groups" :key="group.name" class="options">
				<legend>{{ dish.is_combo ? `${target.name}: ${group.name}` : group.name }}<small :class="{ bad: tried && count(target, group) < group.min }">{{ rule(group) }}</small></legend>
				<div class="option-grid">
					<div v-for="addon in group.addons" :key="addon.name" class="option" :class="{ on: amount(target, addon), off: soldOut(addon) }">
						<button type="button" class="option-main" :aria-pressed="!!amount(target, addon)" :disabled="soldOut(addon)" @click="tap(target, group, addon)">
							<span class="grow">{{ addon.addon_name }}</span>
							<small>{{ soldOut(addon) ? "Sold out" : cost(addon) ? `+${$money(cost(addon))}` : "Free" }}</small>
						</button>
						<div v-if="amount(target, addon) && group.max !== 1" class="mini-step">
							<button type="button" :aria-label="`One less ${addon.addon_name}`" @click="set(target, addon, amount(target, addon) - 1)"><Icon name="minus" /></button>
							<b>{{ amount(target, addon) }}</b>
							<button type="button" :aria-label="`One more ${addon.addon_name}`" :disabled="full(target, group)" @click="set(target, addon, amount(target, addon) + 1)"><Icon name="plus" /></button>
						</div>
					</div>
				</div>
			</fieldset>
		</template>

		<fieldset class="options">
			<legend>Kitchen note</legend>
			<div v-if="boot.quick_notes.length" class="chips">
				<button v-for="note in boot.quick_notes" :key="note" type="button" class="chip" :class="{ on: noteList.includes(note) }" :aria-pressed="noteList.includes(note)" @click="toggleNote(note)">{{ note }}</button>
			</div>
			<label class="note-input"><span class="sr">Anything else</span><input v-model="notes" maxlength="140" placeholder="Anything else" /></label>
		</fieldset>
		<fieldset v-if="people.length" class="options">
			<legend>Who is it for?</legend>
			<div class="chips">
				<button v-for="n in people" :key="n" type="button" class="chip" :class="{ on: seat === n }" :aria-pressed="seat === n" @click="seat = n">{{ n ? `Person ${n}` : "Shared" }}</button>
			</div>
		</fieldset>

		<template #actions>
			<p v-if="tried && missing" class="option-error bad" role="alert">{{ missing }}</p>
			<div class="foot-actions">
				<div class="mini-step tall">
					<button type="button" aria-label="Fewer" :disabled="qty <= 1" @click="qty--"><Icon name="minus" /></button>
					<b>{{ qty }}</b>
					<button type="button" aria-label="More" :disabled="qty >= 999" @click="qty++"><Icon name="plus" /></button>
				</div>
				<button class="btn primary big grow" @click="save">{{ line ? "Update" : "Add to order" }} · {{ $money(rate * qty) }}</button>
			</div>
		</template>
	</Sheet>
</template>

<script>
import { combosWith } from "./rules";
import { boot, state } from "./store";

const MAX_ADDONS = 20;

/** Picks the parts of a combo, add-ons, a note and a person for one dish. Used for new and changed lines. */
export default {
	props: {
		/** A combo slot choice that is already made. */
		preset: { type: String, default: "" },
		dish: { type: Object, required: true },
		line: { type: Object, default: null },
		online: Boolean,
		person: { type: Number, default: 0 },
		people: { type: Array, default: () => [] },
	},
	emits: ["close", "combo", "save"],
	data() {
		const picked = {};
		const chosen = {};
		const parts = this.line?.parts || [];
		for (const slot of this.dish.slots) {
			const before = parts.find((part) => slot.choices.some((row) => row.name === part.choice));
			picked[slot.slot] = before?.choice || slot.choices.find((row) => row.name === this.preset)?.name || (slot.choices.length === 1 ? slot.choices[0].name : null);
			if (before) chosen[slot.slot] = Object.fromEntries(before.addons.map((row) => [row.addon, row.count]));
		}
		if (this.line && !this.dish.is_combo) chosen[""] = Object.fromEntries((this.line.addons || []).map((row) => [row.addon, row.count]));
		return {
			boot,
			picked,
			chosen, // {slot, or "" for the dish itself: {add-on id: count}}
			notes: this.line?.notes || "",
			seat: this.line?.seat ?? this.person,
			qty: this.line?.qty || 1,
			tried: false,
		};
	},
	computed: {
		combos() {
			return this.line ? [] : combosWith(this.dish);
		},
		choosable() {
			return this.dish.slots.filter((slot) => slot.choices.length > 1);
		},
		included() {
			return this.dish.slots.filter((slot) => slot.choices.length === 1).map((slot) => this.label(slot.choices[0]));
		},
		parts() {
			return this.dish.slots
				.map((slot) => ({ slot, choice: slot.choices.find((row) => row.name === this.picked[slot.slot]) }))
				.filter((part) => part.choice);
		},
		/** The dishes that can take add-ons right now: the dish itself, or the chosen parts of a combo. */
		targets() {
			const rows = this.dish.is_combo
				? this.parts.map(({ slot, choice }) => ({ key: slot.slot, dish: this.inner(choice), qty: choice.qty }))
				: [{ key: "", dish: this.dish, qty: 1 }];
			return rows.map((row) => ({ ...row, name: row.dish.name, groups: row.dish.groups.map((name) => state.menu.addon_groups[name]) }));
		},
		rate() {
			const base = this.online && this.dish.online_price ? this.dish.online_price : this.dish.price;
			const swaps = this.parts.reduce((sum, part) => sum + (part.choice.extra_price || 0), 0);
			const extras = this.targets.reduce((sum, target) => sum + target.qty * this.addonsOf(target).reduce((all, row) => all + row.count * row.price, 0), 0);
			return base + swaps + extras;
		},
		noteList() {
			return this.notes.split(", ").filter(Boolean);
		},
		missing() {
			const slot = this.choosable.find((row) => !this.picked[row.slot]);
			if (slot) return `Choose one option for ${slot.slot}.`;
			for (const target of this.targets) {
				const group = target.groups.find((row) => this.count(target, row) < row.min);
				if (group) return `Choose at least ${group.min} from ${group.name}.`;
			}
			return "";
		},
	},
	methods: {
		inner(choice) {
			return state.menu.dishes.find((row) => row.item === choice.dish);
		},
		label(choice) {
			return `${choice.qty > 1 ? `${choice.qty}× ` : ""}${this.inner(choice).name}`;
		},
		soldOut(row) {
			return !row.available || (state.menu.policy === "Block" && (row.portions ?? 1) < 1);
		},
		rule(group) {
			if (group.min && group.min === group.max) return `Choose ${group.min}`;
			if (group.min) return `Choose at least ${group.min}${group.max ? `, up to ${group.max}` : ""}`;
			return group.max ? `Up to ${group.max}` : "Optional";
		},
		cost(addon) {
			return this.online && addon.online_price ? addon.online_price : addon.price;
		},
		amount(target, addon) {
			return this.chosen[target.key]?.[addon.name] || 0;
		},
		count(target, group) {
			return group.addons.reduce((sum, addon) => sum + this.amount(target, addon), 0);
		},
		full(target, group) {
			return this.count(target, group) >= (group.max || MAX_ADDONS);
		},
		set(target, addon, count) {
			this.chosen[target.key] = { ...this.chosen[target.key], [addon.name]: count };
		},
		tap(target, group, addon) {
			if (this.amount(target, addon)) {
				// A required single choice can be swapped, but not cleared.
				if (!(group.max === 1 && group.min === 1)) this.set(target, addon, 0);
				return;
			}
			if (group.max === 1) group.addons.forEach((row) => this.set(target, row, 0));
			if (!this.full(target, group)) this.set(target, addon, 1);
		},
		/** The chosen add-ons of a dish. Add-ons that left the menu are dropped here. */
		addonsOf(target) {
			return target.groups.flatMap((group) =>
				group.addons.filter((addon) => this.amount(target, addon)).map((addon) => ({ addon: addon.name, name: addon.addon_name, price: this.cost(addon), count: this.amount(target, addon) }))
			);
		},
		words(addons) {
			return addons.map((row) => (row.count > 1 ? `${row.count}× ${row.name}` : row.name)).join(", ");
		},
		toggleNote(note) {
			this.notes = (this.noteList.includes(note) ? this.noteList.filter((row) => row !== note) : [...this.noteList, note]).join(", ").slice(0, 140);
		},
		save() {
			this.tried = true;
			if (this.missing) return;
			const own = this.targets.map((target) => this.addonsOf(target));
			const combo = this.dish.is_combo;
			const parts = combo ? this.parts.map((part, index) => ({ choice: part.choice.name, addons: own[index] })) : [];
			const details = combo
				? this.parts.map((part, index) => this.label(part.choice) + (own[index].length ? ` (${this.words(own[index])})` : ""))
				: own[0].length ? [this.words(own[0])] : [];
			this.$emit("save", { qty: this.qty, rate: this.rate, seat: this.seat, notes: this.notes.trim(), addons: combo ? [] : own[0], parts, details });
		},
	},
};
</script>
