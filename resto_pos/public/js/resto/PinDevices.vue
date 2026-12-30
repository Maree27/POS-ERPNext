<template>
	<section class="panel">
		<h2>Sign in with a PIN</h2>
		<p class="muted">Staff choose their name and enter 4 digits. It works only on the devices listed here. Give each person a PIN under Staff.</p>
		<form v-if="!here" class="inline-form" @submit.prevent="add"><label>Name of this device<input v-model="label" maxlength="80" placeholder="Counter, Tablet 2" required /></label><button class="btn primary" :disabled="busy || !label.trim()">Allow PINs here</button></form>
		<div v-if="devices.length" class="menu-list">
			<button v-for="row in devices" :key="row.name" @click="remove(row)"><Icon name="desk" /><span class="grow"><b>{{ row.label }}{{ row.this ? " (this device)" : "" }}</b><small>{{ row.last_used ? `Last used ${row.last_used}` : "Not used yet" }}</small></span><span class="bad">{{ asking === row.name ? "Tap again to remove" : "Remove" }}</span></button>
		</div>
	</section>
</template>

<script>
import { attempt, boot } from "./store";

export default {
	data: () => ({ devices: [], label: "", asking: null, busy: false }),
	computed: {
		here() {
			return this.devices.some((row) => row.this);
		},
	},
	created() {
		this.load();
	},
	methods: {
		async load() {
			this.devices = (await attempt("pin.get_devices")) || [];
			boot.pin_device = this.here;
		},
		async add() {
			this.busy = true;
			await attempt("pin.add_device", { label: this.label }, "Staff can sign in with a PIN on this device");
			this.busy = false;
			this.load();
		},
		async remove(row) {
			if (this.asking !== row.name) return (this.asking = row.name);
			await attempt("pin.remove_device", { name: row.name }, `PINs no longer work on ${row.label}`);
			this.asking = null;
			this.load();
		},
	},
};
</script>
