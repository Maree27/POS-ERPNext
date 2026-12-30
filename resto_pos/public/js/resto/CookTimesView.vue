<template>
	<div class="page">
		<header class="bar">
			<button class="icon-btn" aria-label="Back to settings" @click="go('settings')"><Icon name="back" /></button>
			<h1>Cooking times</h1>
			<div class="spacer"></div>
			<label class="search"><Icon name="search" /><span class="sr">Find a dish</span><input v-model="search" type="search" placeholder="Find a dish" /></label>
		</header>
		<p class="hint">Fill in only the dishes that need a time of their own. The others turn yellow after {{ boot.warn_minutes }} minutes and red after {{ boot.late_minutes }}. A dish that takes longer gets its own part on the kitchen card, so the quick dishes can go out first.</p>
		<div v-if="!state.menu" class="skeleton-grid"><i v-for="n in 6" :key="n"></i></div>
		<div v-else-if="!dishes.length" class="empty"><h2>No dish matches</h2></div>
		<div v-else class="menu-list boxed">
			<div v-for="dish in dishes.slice(0, limit)" :key="dish.item" class="cook-row">
				<span class="grow"><b>{{ dish.name }}</b><small>{{ dish.group }}</small></span>
				<label><input type="number" min="0" max="48" inputmode="numeric" :value="hours(dish) || ''" placeholder="0" :aria-label="`Hours for ${dish.name}`" @change="save(dish, $event.target.value, minutes(dish))" />h</label>
				<label><input type="number" min="0" max="59" inputmode="numeric" :value="minutes(dish) || ''" placeholder="0" :aria-label="`Minutes for ${dish.name}`" @change="save(dish, hours(dish), $event.target.value)" />min</label>
			</div>
			<button v-if="dishes.length > limit" @click="limit += 100">Show more dishes</button>
		</div>
	</div>
</template>

<script>
import { attempt, boot, go, loadMenu, state, toast } from "./store";

export default {
	data: () => ({ boot, state, search: "", limit: 100 }),
	computed: {
		dishes() {
			const words = this.search.trim().toLowerCase();
			return (this.state.menu?.dishes || []).filter((dish) => !dish.is_combo && dish.name.toLowerCase().includes(words));
		},
	},
	created() {
		loadMenu().catch((error) => toast(error.message, "bad"));
	},
	methods: {
		go,
		hours: (dish) => Math.floor(dish.cook_time / 3600),
		minutes: (dish) => Math.floor((dish.cook_time % 3600) / 60),
		async save(dish, hours, minutes) {
			const before = dish.cook_time;
			const total = Math.max(0, Math.round((Number(hours) || 0) * 60 + (Number(minutes) || 0)));
			dish.cook_time = total * 60;
			if ((await attempt("boot.set_cook_time", { item: dish.item, minutes: total }, `${dish.name} saved`)) === undefined) dish.cook_time = before;
		},
	},
};
</script>
