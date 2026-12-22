<template>
	<div class="note-field">
		<div v-for="row in targets" :key="row.key" class="note-row">
			<label><span :class="{ sr: targets.length === 1 }">{{ row.name }}</span><input :value="modelValue[row.key] || ''" maxlength="140" :placeholder="targets.length === 1 ? 'Type a note for the kitchen' : 'No note'" @focus="pick(row.key, $event.target)" @input="put(row.key, $event.target.value)" /></label>
			<div v-if="boot.quick_notes.length && current === row.key" class="chips">
				<button v-for="note in boot.quick_notes" :key="note" type="button" class="chip" :class="{ on: words(row.key).includes(note) }" :aria-pressed="words(row.key).includes(note)" @click="toggle(row.key, note)">{{ note }}</button>
			</div>
		</div>
	</div>
</template>

<script>
import { boot } from "./store";

/** Kitchen notes: one box for a dish, or one for each dish of a combo. */
export default {
	props: {
		/** [{key, name}] */
		targets: { type: Array, required: true },
		/** {key: text} */
		modelValue: { type: Object, required: true },
	},
	emits: ["update:modelValue"],
	data: () => ({ boot, active: null }),
	computed: {
		current() {
			return this.targets.some((row) => row.key === this.active) ? this.active : this.targets[0]?.key;
		},
	},
	methods: {
		words(key) {
			return (this.modelValue[key] || "").split(",").map((text) => text.trim()).filter(Boolean);
		},
		/** The quick notes open under the box in use, so bring both into view. */
		async pick(key, input) {
			this.active = key;
			await this.$nextTick();
			input.closest(".note-row").scrollIntoView({ block: "nearest" });
		},
		put(key, text) {
			this.$emit("update:modelValue", { ...this.modelValue, [key]: text });
		},
		toggle(key, note) {
			const words = this.words(key);
			this.active = key;
			const next = (words.includes(note) ? words.filter((row) => row !== note) : [...words, note]).join(", ");
			if (next.length <= 140) this.put(key, next);
		},
	},
};
</script>
