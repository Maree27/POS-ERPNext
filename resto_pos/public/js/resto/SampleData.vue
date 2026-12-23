<template>
	<section class="panel">
		<h2>Sample data for testing</h2>
		<template v-if="working">
			<p role="status">{{ state.action === "remove" ? "Removing the sample data" : "Loading the sample data" }}{{ state.total ? `, ${Math.round((100 * state.done) / state.total)}%` : "" }}</p>
			<progress :max="state.total || 1" :value="state.done || 0"></progress>
			<p v-if="state.status === 'queued' && waited > 20" class="muted">This is waiting for a free background worker on the server.</p>
		</template>
		<template v-else-if="state">
			<p v-if="state.status === 'failed'" class="call-out red">It stopped: {{ state.error }}</p>
			<p v-for="note in state.result?.notes || []" :key="note" class="call-out">{{ note }}</p>
			<template v-if="state.loaded">
				<p>A fine dining restaurant is loaded: menu, combos, add-ons, tables, bookings and two weeks of orders. Removing it leaves your own data as it is.</p>
				<button class="btn danger" @click="run('remove')"><Icon name="trash" />{{ sure ? "Tap again to remove it" : "Remove sample data" }}</button>
			</template>
			<template v-else>
				<p>Fills the POS with a fine dining restaurant to try: menu, combos, add-ons, tables, bookings for today and tomorrow, open orders and two weeks of sales.</p>
				<p v-if="state.orders" class="call-out">This restaurant already has {{ state.orders }} {{ state.orders === 1 ? "order" : "orders" }}. Sample sales show up in the same reports until you remove them.</p>
				<p class="muted">It makes no Sales Invoices and no stock entries. Use it on a test site, not while you are open for guests.</p>
				<button class="btn" @click="run('load')">{{ sure ? "Tap again to load it" : "Load sample data" }}</button>
			</template>
		</template>
	</section>
</template>

<script>
import { attempt, loadMenu } from "./store";

export default {
	data: () => ({ state: null, sure: false, waited: 0 }),
	computed: {
		working() {
			return ["queued", "running"].includes(this.state?.status);
		},
	},
	created() {
		this.follow();
	},
	beforeUnmount() {
		clearTimeout(this.timer);
	},
	methods: {
		async follow() {
			const before = this.working;
			this.state = (await attempt("sample.status")) || this.state;
			// Floors, stations and channels are read when the page opens, so a fresh start shows them all.
			if (before && this.state.status === "done") {
				await loadMenu(true).catch(() => {});
				return location.reload();
			}
			if (!this.working) return;
			this.waited += 1.5;
			this.timer = setTimeout(this.follow, 1500);
		},
		async run(action) {
			if (!this.sure) return (this.sure = true);
			this.sure = false;
			this.waited = 0;
			const state = await attempt("sample." + action);
			if (state) Object.assign(this.state, { result: null, error: null, total: 0, ...state });
			this.timer = setTimeout(this.follow, 1000);
		},
	},
};
</script>
