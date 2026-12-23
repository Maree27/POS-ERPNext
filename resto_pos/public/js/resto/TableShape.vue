<template>
	<div class="tbl" :class="[tone, { joined, round: shape === 'Round' }]" :style="{ aspectRatio: `${width + PAD * 2} / ${height + PAD * 2}` }">
		<svg :viewBox="`${-PAD} ${-PAD} ${width + PAD * 2} ${height + PAD * 2}`" aria-hidden="true">
			<g class="chairs" :data-taken="taken">
				<rect v-for="(chair, index) in chairs" :key="index" x="-11" y="-5" width="22" height="10" rx="5" :class="{ sat: index < taken }" :transform="`translate(${chair.x} ${chair.y}) rotate(${chair.turn})`" />
			</g>
			<ellipse v-if="shape === 'Round'" class="top" :cx="width / 2" :cy="height / 2" :rx="width / 2" :ry="height / 2" />
			<rect v-else class="top" x="0" y="0" :width="width" :height="height" rx="18" />
			<template v-if="sections.length">
				<clipPath :id="clip"><ellipse v-if="shape === 'Round'" :cx="width / 2" :cy="height / 2" :rx="width / 2" :ry="height / 2" /><rect v-else x="0" y="0" :width="width" :height="height" rx="18" /></clipPath>
				<g :clip-path="`url(#${clip})`">
					<rect v-for="(part, index) in sections" :key="part.party" class="half" :class="part.tone" :x="(index * width) / sections.length" y="0" :width="width / sections.length" :height="height" />
				</g>
				<line v-for="n in sections.length - 1" :key="n" class="cut" :x1="(n * width) / sections.length" y1="-9" :x2="(n * width) / sections.length" :y2="height + 9" />
			</template>
		</svg>
		<div v-if="sections.length" class="tbl-halves">
			<b class="tbl-name">{{ name }}</b>
			<span v-for="part in sections" :key="part.party" :class="part.tone"><strong>{{ part.party }}</strong><small v-if="part.timer" class="timer" :class="part.heat">{{ part.timer }}</small></span>
		</div>
		<div v-else class="tbl-text"><slot /></div>
	</div>
</template>

<script>
const PAD = 16;
let count = 0;

export default {
	props: {
		shape: { type: String, default: "Square" },
		seats: { type: Number, default: 4 },
		width: { type: Number, default: 100 },
		height: { type: Number, default: 100 },
		tone: { type: String, default: "free" },
		taken: { type: Number, default: 0 },
		joined: Boolean,
		name: { type: String, default: "" },
		/** Parties at a divided table: [{party, tone, timer, heat}]. Empty for a whole table. */
		sections: { type: Array, default: () => [] },
	},
	data: () => ({ PAD, clip: `table-${++count}` }),
	computed: {
		chairs() {
			const { width: w, height: h } = this;
			const seats = Math.min(this.seats, 24);
			if (this.shape === "Round") {
				return Array.from({ length: seats }, (_, i) => {
					const angle = (i / seats) * Math.PI * 2 - Math.PI / 2;
					return {
						x: w / 2 + Math.cos(angle) * (w / 2 + 8),
						y: h / 2 + Math.sin(angle) * (h / 2 + 8),
						turn: (angle * 180) / Math.PI + 90,
					};
				});
			}
			// Sides in the order top, bottom, left, right
			const sides = [0, 0, 0, 0];
			const wide = w >= h;
			const long = wide ? [0, 1] : [2, 3];
			const ends = wide ? [2, 3] : [0, 1];
			let left = seats;
			if (this.shape === "Square") {
				for (let i = 0; left > 0; i++, left--) sides[i % 4]++;
			} else {
				if (seats >= 6) ends.forEach((side) => (sides[side]++, left--));
				for (let i = 0; left > 0; i++, left--) sides[long[i % 2]]++;
			}
			const spread = (count, size) => Array.from({ length: count }, (_, i) => ((i + 1) * size) / (count + 1));
			return [
				...spread(sides[0], w).map((x) => ({ x, y: -8, turn: 0 })),
				...spread(sides[1], w).map((x) => ({ x, y: h + 8, turn: 0 })),
				...spread(sides[2], h).map((y) => ({ x: -8, y, turn: 90 })),
				...spread(sides[3], h).map((y) => ({ x: w + 8, y, turn: 90 })),
			];
		},
	},
};
</script>
