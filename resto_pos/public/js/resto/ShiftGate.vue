<template>
	<section class="gate">
		<Icon name="cash" class="gate-icon" />
		<template v-if="$can('run_shift')">
			<h1>Open the shift first</h1>
			<p>Nobody can take orders or payments until the shift is open. Count the cash in the drawer and enter it.</p>
			<form class="inline-form" @submit.prevent="open"><label>Opening cash<input v-model="opening" type="number" min="0" step="any" inputmode="decimal" required /></label><button class="btn primary" :disabled="busy || !state.online">Open shift</button></form>
			<NoteCounter @total="(value) => (opening = value)" />
		</template>
		<template v-else>
			<h1>The shift is not open yet</h1>
			<p>A cash supervisor or manager has to open it before you can take orders. This screen opens by itself as soon as they do.</p>
			<p v-if="names.length"><b>Ask {{ names.join(", ") }}</b></p>
			<button v-if="boot.pin_device" class="btn" @click="signOut()"><Icon name="people" />Let someone else sign in</button>
		</template>
	</section>
</template>

<script>
import { attempt, boot, call, state } from "./store";
import { signOut } from "./offline";
import NoteCounter from "./NoteCounter.vue";

export default {
	components: { NoteCounter },
	data: () => ({ boot, state, opening: "", names: [], busy: false }),
	async created() {
		if (!this.$can("run_shift")) this.names = await call("shifts.who_opens").catch(() => []);
	},
	methods: {
		signOut,
		async open() {
			this.busy = true;
			const shift = await attempt("shifts.open_shift", { opening_float: Number(this.opening) || 0 }, "Shift open. Everyone can take orders now.");
			this.busy = false;
			if (shift) state.shiftOpen = true;
		},
	},
};
</script>
