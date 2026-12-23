<template>
	<div class="art" :class="{ photo: image }" :style="{ '--tint': color }">
		<img v-if="image" :src="image" alt="" loading="lazy" />
		<svg v-else viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" v-html="drawing"></svg>
	</div>
</template>

<script>
// Line drawings for dishes without a photo, picked by words in the dish or Item Group name.
const ART = {
	burger: '<path d="M5 14c0-5 5-8 11-8s11 3 11 8zM5 18h22M6 22h20v1a3 3 0 0 1-3 3H9a3 3 0 0 1-3-3z"/><path d="M12 10h.01M17 9h.01M21 11h.01"/>',
	pizza: '<path d="M16 28L5 8c7-4 15-4 22 0z"/><path d="M7 11.500c6-3 12-3 18 0"/><circle cx="13" cy="15" r="1.500"/><circle cx="18.500" cy="16.500" r="1.500"/><circle cx="16" cy="21" r="1.300"/>',
	fries: '<path d="M8 14h16l-2 13H10z"/><path d="M10 14V7h3v7M13 14V4h3v10M16 14V6h3v8M19 14V8h3v6"/>',
	pasta: '<path d="M4 17h24a12 9 0 0 1-8 9h-8a12 9 0 0 1-8-9z"/><path d="M8 17c0-7 5-8 5-3s5 4 5 0 5-4 6 3M12 7V4M20 7V4"/>',
	rice: '<path d="M4 16h24a12 11 0 0 1-8 11h-8A12 11 0 0 1 4 16z"/><path d="M8 16c1-5 4-8 8-8s7 3 8 8M13 12h.01M17 11h.01M19 14h.01"/>',
	salad: '<path d="M4 17h24a12 10 0 0 1-8 10h-8A12 10 0 0 1 4 17z"/><path d="M8 17c-2-4 0-7 4-7 0-4 6-6 8-2 4 0 6 5 4 9M14 17v-4M19 17l1-4"/>',
	coffee: '<path d="M6 13h17v7a6 6 0 0 1-6 6h-5a6 6 0 0 1-6-6zM23 15h2a3 3 0 0 1 0 6h-2M12 9c-1.500-2 1.500-3 0-5M17 9c-1.500-2 1.500-3 0-5"/>',
	drink: '<path d="M8 9h16l-2 18H10zM9 15h14M17 9l2-6h3"/>',
	cake: '<path d="M4 15L21 8a7 7 0 0 1 7 7zM4 15v10h24V15M4 20h24"/>',
	icecream: '<path d="M9 16h14l-7 13zM9 16a7 7 0 1 1 14 0M13 16l5 8M19 16l-5 8"/>',
	plate: '<path d="M4 23h24M6 23a10 10 0 0 1 20 0M16 13v-2M14.500 10h3M6 26.500h20"/>',
};
const WORDS = [
	["icecream", /ice.?cream|sundae|gelato|kulfi/i],
	["burger", /burger|sandwich|zinger/i],
	["pizza", /pizza/i],
	["fries", /fries|chips|wedges/i],
	["pasta", /pasta|spaghetti|noodle|lasagn|chow/i],
	["rice", /rice|biryani|pulao|bowl|karahi|handi|curry/i],
	["salad", /salad|raita/i],
	["coffee", /coffee|cappuccino|latte|tea|chai|espresso|mocha/i],
	["cake", /cake|brownie|dessert|sweet|pie/i],
	["drink", /drink|juice|lemonade|shake|soda|cola|water|mojito|beverage/i],
];

import { boot } from "./store";

export default {
	data: () => ({ boot }),
	props: { name: String, group: String, image: String, color: String },
	computed: {
		drawing() {
			const pick = (text) => WORDS.find(([, words]) => words.test(text || ""))?.[0];
			return ART[pick(this.name) || pick(this.group) || "plate"];
		},
	},
};
</script>
