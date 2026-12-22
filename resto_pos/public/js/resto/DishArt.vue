<template>
	<div class="art" :style="{ '--tint': color }">
		<img v-if="image && !boot.hide_images" :src="image" alt="" loading="lazy" />
		<svg v-else viewBox="0 0 80 60" aria-hidden="true" v-html="drawing"></svg>
	</div>
</template>

<script>
// Drawn stand-ins for dishes without a photo, picked by words in the dish or group name.
const ART = {
	burger: '<path d="M18 27c0-10 10-16 22-16s22 6 22 16z" fill="#E8A33D"/><g fill="#FFF1CF"><ellipse cx="32" cy="18" rx="2" ry="1.200"/><ellipse cx="42" cy="16" rx="2" ry="1.200"/><ellipse cx="50" cy="21" rx="2" ry="1.200"/></g><path d="M15 29q4 5 8.300 0t8.300 0 8.300 0 8.300 0 8.300 0 8.500 0v3H15z" fill="#69A84F"/><path d="M18 33h44l-7 6-6-4z" fill="#FFCB45"/><rect x="16" y="35" width="48" height="8" rx="4" fill="#7A4028"/><path d="M18 44h44v2a7 7 0 0 1-7 7H25a7 7 0 0 1-7-7z" fill="#E8A33D"/>',
	pizza: '<path d="M40 55L16 17q24-13 48 0z" fill="#FFD36A"/><path d="M16 17q24-13 48 0l-2.500 5q-21.500-11-43 0z" fill="#C97B32"/><g fill="#C8402F"><circle cx="33" cy="26" r="4"/><circle cx="47" cy="27" r="4"/><circle cx="40" cy="39" r="4"/></g><g fill="#4E8C45"><ellipse cx="40" cy="21" rx="3" ry="1.500"/><ellipse cx="37" cy="33" rx="2.500" ry="1.300"/></g>',
	fries: '<g fill="#FFC93F"><rect x="25" y="13" width="5" height="26" rx="1.500" transform="rotate(-9 27 26)"/><rect x="32" y="8" width="5" height="30" rx="1.500" transform="rotate(-3 34 24)"/><rect x="39" y="10" width="5" height="28" rx="1.500"/><rect x="45" y="8" width="5" height="30" rx="1.500" transform="rotate(5 47 24)"/><rect x="51" y="14" width="5" height="26" rx="1.500" transform="rotate(10 53 26)"/></g><path d="M22 29q18 9 36 0l-4 25H26z" fill="#D8432F"/>',
	pasta: '<ellipse cx="40" cy="42" rx="28" ry="12" fill="#F6F4EE"/><ellipse cx="40" cy="39" rx="20" ry="8" fill="#E9E2D0"/><g fill="none" stroke="#F0B94A" stroke-width="3.200" stroke-linecap="round"><path d="M26 38c4-14 24-14 28 0"/><path d="M30 39c2-10 18-11 20 0"/><path d="M27 34c8-9 20-8 26 1"/><path d="M34 40c1-6 11-6 12 0"/></g><g fill="#4E8C45"><ellipse cx="38" cy="27" rx="3" ry="1.500"/><ellipse cx="45" cy="30" rx="2.500" ry="1.300"/></g>',
	rice: '<path d="M22 33q3-17 18-17t18 17z" fill="#F5C64A"/><g fill="#FFF3CC"><ellipse cx="32" cy="26" rx="3" ry="1.200"/><ellipse cx="44" cy="23" rx="3" ry="1.200"/><ellipse cx="50" cy="29" rx="3" ry="1.200"/><ellipse cx="38" cy="30" rx="3" ry="1.200"/></g><path d="M44 20q8-6 11 1t-6 8z" fill="#B65A2C"/><ellipse cx="33" cy="20" rx="3" ry="1.600" fill="#4E8C45"/><path d="M14 33h52q-2 20-20 20H34Q16 53 14 33z" fill="#2A6F7F"/>',
	salad: '<g fill="#69A84F"><circle cx="28" cy="26" r="9"/><circle cx="41" cy="21" r="10"/><circle cx="53" cy="27" r="9"/></g><circle cx="35" cy="28" r="5" fill="#D8432F"/><circle cx="47" cy="30" r="4.500" fill="#FFCB45"/><path d="M14 33h52q-2 20-20 20H34Q16 53 14 33z" fill="#F0E6D2"/>',
	coffee: '<path d="M20 22h34v14a15 15 0 0 1-15 15h-4a15 15 0 0 1-15-15z" fill="#FBF7EF"/><path d="M54 26h4a7 7 0 0 1 0 14h-5" fill="none" stroke="#FBF7EF" stroke-width="4"/><ellipse cx="37" cy="23" rx="17" ry="4.500" fill="#7A4A2B"/><path d="M37 26c-6-3-6-6-3-6 2 0 3 1.500 3 1.500s1-1.500 3-1.500c3 0 3 3-3 6z" fill="#F0D9B5"/><g fill="none" stroke="#FFFFFF" stroke-opacity=".6" stroke-width="2.200" stroke-linecap="round"><path d="M31 14q-3-4 0-8M43 14q-3-4 0-8"/></g>',
	drink: '<path d="M45 14l5-10 5 1.500" fill="none" stroke="#F3FAF7" stroke-width="2.600" stroke-linecap="round" stroke-linejoin="round"/><path d="M24 13h32l-4 41H28z" fill="#EAF7F2" fill-opacity=".55"/><path d="M25.200 24h29.600l-2.800 30H28z" fill="#A8D65C"/><g fill="#F3FAF7" fill-opacity=".8"><rect x="31" y="27" width="8" height="8" rx="2" transform="rotate(12 35 31)"/><rect x="42" y="32" width="8" height="8" rx="2" transform="rotate(-14 46 36)"/></g><circle cx="26" cy="16" r="8" fill="#F6D743"/><circle cx="26" cy="16" r="5.500" fill="#FFF0A0"/>',
	cake: '<path d="M16 32L52 16l12 16z" fill="#8A4B32"/><path d="M16 32h48v18H16z" fill="#5E2F20"/><path d="M16 39h48v4H16z" fill="#F3D9C0"/><path d="M16 32h48v3q-4 5-8 0t-8 0-8 0-8 0-8 0-8 0z" fill="#8A4B32"/><circle cx="47" cy="17" r="5" fill="#D8324A"/>',
	icecream: '<path d="M28 34h24L40 57z" fill="#D9964A"/><path d="M31 40l12 11M49 40L37 51" stroke="#B87530" stroke-width="1.500"/><circle cx="32" cy="27" r="9" fill="#F7B6C8"/><circle cx="48" cy="27" r="9" fill="#8A5A3C"/><circle cx="40" cy="17" r="9.500" fill="#FFF3D6"/><circle cx="40" cy="7" r="3.500" fill="#D8324A"/>',
	plate: '<ellipse cx="40" cy="36" rx="28" ry="13" fill="#F6F4EE"/><ellipse cx="40" cy="34" rx="19" ry="8" fill="#E3DDCC"/><path d="M26 31a14 12 0 0 1 28 0z" fill="#DCE9E4"/><circle cx="40" cy="17" r="2.500" fill="#DCE9E4"/>',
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
