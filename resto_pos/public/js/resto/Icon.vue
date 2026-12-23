<template>
	<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" v-html="shape"></svg>
</template>

<script>
const SHAPES = {
	floor: '<circle cx="12" cy="12" r="4.6"/><path d="M9.8 3.4h4.4M9.8 20.6h4.4M3.4 9.8v4.4M20.6 9.8v4.4"/>',
	orders: '<path d="M6 3h12v18l-3-2-3 2-3-2-3 2z"/><path d="M9.5 8h5M9.5 12h5"/>',
	kitchen: '<path d="M7 20h10v-6.2a4.2 4.2 0 0 0 .8-8.1A5.8 5.8 0 0 0 6.2 5.7 4.2 4.2 0 0 0 7 13.8z"/><path d="M7 16.8h10"/>',
	calendar: '<rect x="3.5" y="5" width="17" height="15.5" rx="3"/><path d="M3.5 10h17M8 3v4M16 3v4"/>',
	stock: '<path d="M4 8l8-4.5L20 8v8.5l-8 4.5-8-4.5z"/><path d="M4 8l8 4.5L20 8M12 12.5V21"/>',
	chart: '<path d="M4 20.5h16"/><path d="M7 17v-5M12 17V6M17 17v-8"/>',
	cash: '<rect x="2.8" y="6" width="18.4" height="12" rx="2.6"/><circle cx="12" cy="12" r="2.7"/><path d="M6.4 12h.01M17.6 12h.01"/>',
	settings: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2.1"/><circle cx="9" cy="17" r="2.1"/>',
	bag: '<path d="M5.5 8h13l1 12.5h-15z"/><path d="M9 10.5V7a3 3 0 0 1 6 0v3.5"/>',
	globe: '<circle cx="12" cy="12" r="8.6"/><path d="M3.6 12h16.8M12 3.4c5 5 5 12.200 0 17.200M12 3.4c-5 5-5 12.200 0 17.200"/>',
	plus: '<path d="M12 5v14M5 12h14"/>',
	minus: '<path d="M5 12h14"/>',
	close: '<path d="M6 6l12 12M18 6L6 18"/>',
	check: '<path d="M5 12.500l4.700 4.700L19.500 7.300"/>',
	back: '<path d="M14.500 5.500L8 12l6.500 6.500"/>',
	next: '<path d="M9.500 5.500L16 12l-6.500 6.500"/>',
	search: '<circle cx="10.800" cy="10.800" r="6.300"/><path d="M15.500 15.500L20.500 20.500"/>',
	people: '<circle cx="9" cy="8" r="3.300"/><path d="M2.800 19.500c.4-3.700 2.900-5.700 6.200-5.700s5.800 2 6.200 5.700M15.500 5a3.200 3.200 0 0 1 0 6.200M17.700 14.200c2 .7 3.200 2.500 3.500 5.300"/>',
	split: '<path d="M12 21v-7M12 14c0-4-6-3-6-9M12 14c0-4 6-3 6-9M3.500 7.200L6 4.500l2.500 2.700M15.500 7.200L18 4.500l2.500 2.700"/>',
	print: '<path d="M7 9V3.500h10V9M7 17H4.500v-6A2 2 0 0 1 6.500 9h11a2 2 0 0 1 2 2v6H17"/><path d="M7 14h10v6.500H7z"/>',
	move: '<path d="M4 12h15M14 6.500l5.500 5.500-5.500 5.500"/>',
	trash: '<path d="M4.500 7h15M9.500 7V4h5v3M6.500 7l1 13.500h9l1-13.500"/>',
	note: '<path d="M4 20l1-4.500L16.500 4l3.500 3.500L8.500 19z"/>',
	card: '<rect x="2.800" y="5" width="18.400" height="14" rx="2.600"/><path d="M2.800 9.800h18.400M6.500 15h4"/>',
	moon: '<path d="M20 14.500A8.300 8.300 0 0 1 9.500 4 8.300 8.300 0 1 0 20 14.500z"/>',
	sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2.800v2M12 19.200v2M2.800 12h2M19.200 12h2M5.500 5.500l1.400 1.400M17.100 17.100l1.400 1.400M5.500 18.500l1.400-1.400M17.100 6.900l1.400-1.400"/>',
	leave: '<path d="M14 4H5.500v16H14M10.500 12H20.500M17 8.500l3.500 3.500-3.500 3.500"/>',
	more: '<path d="M5.500 12h.01M12 12h.01M18.500 12h.01" stroke-width="3"/>',
	fire: '<path d="M12 21a6.500 6.500 0 0 0 6.500-6.500c0-4.500-4-6-4.500-11-3 1.500-4.500 4-4.300 6.800C8.500 9.800 8 9 7.800 8 6.300 9.800 5.500 12 5.500 14.500A6.500 6.500 0 0 0 12 21z"/>',
	broom: '<path d="M14.500 3.500l-3 8M7.500 11.500l8 3-2.500 6.500H4c2-2 3-5 3.500-9.500z"/>',
	link: '<path d="M10 14a4 4 0 0 0 5.700 0l3-3A4 4 0 0 0 13 5.300l-1 1M14 10a4 4 0 0 0-5.700 0l-3 3A4 4 0 0 0 11 18.700l1-1"/>',
	desk: '<rect x="3.5" y="3.5" width="7" height="7" rx="1.6"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.6"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.6"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.6"/>',
	clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
	phone: '<path d="M6 3.500h3.200l1.500 4.300-2 1.700a12 12 0 0 0 5.800 5.800l1.700-2 4.300 1.500V18a2.500 2.500 0 0 1-2.500 2.500A15.500 15.500 0 0 1 3.500 6 2.500 2.500 0 0 1 6 3.500z"/>',
	tag: '<path d="M3.500 12.500v-9h9l8 8-9 9z"/><path d="M8 8h.01" stroke-width="2.600"/>',
};

export default {
	props: { name: { type: String, required: true } },
	computed: {
		shape() {
			return SHAPES[this.name] || "";
		},
	},
};
</script>
