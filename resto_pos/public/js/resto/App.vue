<template>
	<div class="shell">
		<nav class="rail" aria-label="Main">
			<img class="rail-logo" src="/assets/resto_pos/images/logo.svg" alt="" />
			<button v-for="item in primary" :key="item.view" class="rail-item" :class="{ on: active === item.view }" :aria-current="active === item.view ? 'page' : null" @click="open(item.view)">
				<Icon :name="item.icon" /><span>{{ item.label }}</span>
			</button>
			<button v-if="extra.length" class="rail-item only-phone" :class="{ on: extra.some((item) => item.view === active) }" @click="more = true">
				<Icon name="more" /><span>More</span>
			</button>
			<button v-for="item in extra" :key="item.view" class="rail-item not-phone" :class="{ on: active === item.view }" @click="open(item.view)">
				<Icon :name="item.icon" /><span>{{ item.label }}</span>
			</button>
		</nav>

		<main class="stage">
			<div v-if="!state.online" class="strip bad" role="status">You are offline. Dishes you add are kept on this device.</div>
			<div v-if="!boot.ready" class="gate">
				<h1>Almost ready</h1>
				<p>Choose a POS Profile in Resto Settings to connect the restaurant to your company, stock and payment modes.</p>
				<a class="btn primary" href="/desk/resto-settings">Open Resto Settings</a>
			</div>
			<component v-else :is="screen" :key="screenKey" :id="state.route.id" />
		</main>

		<Sheet v-if="more" title="More" @close="more = false">
			<div class="menu-list">
				<button v-for="item in extra" :key="item.view" @click="open(item.view)"><Icon :name="item.icon" />{{ item.label }}</button>
			</div>
		</Sheet>

		<div class="toasts" aria-live="polite">
			<button v-for="row in state.toasts" :key="row.id" class="toast" :class="row.tone" @click="dismiss(row.id)">{{ row.text }}</button>
		</div>
	</div>
</template>

<script>
import { boot, can, dismiss, go, setTheme, startLive, state } from "./store";
import CashView from "./CashView.vue";
import FloorView from "./FloorView.vue";
import KitchenView from "./KitchenView.vue";
import LayoutView from "./LayoutView.vue";
import OrdersView from "./OrdersView.vue";
import OrderView from "./OrderView.vue";
import ReportsView from "./ReportsView.vue";
import ReservationsView from "./ReservationsView.vue";
import SettingsView from "./SettingsView.vue";
import StockView from "./StockView.vue";

const SCREENS = {
	floor: { component: FloorView, icon: "floor", label: "Tables", needs: "view_floor" },
	orders: { component: OrdersView, icon: "orders", label: "Orders", needs: "view_floor" },
	kitchen: { component: KitchenView, icon: "kitchen", label: "Kitchen", needs: "view_kitchen" },
	bookings: { component: ReservationsView, icon: "calendar", label: "Bookings", needs: "reserve" },
	cash: { component: CashView, icon: "cash", label: "Cash", needs: "run_shift" },
	stock: { component: StockView, icon: "stock", label: "Stock", needs: "view_stock" },
	reports: { component: ReportsView, icon: "chart", label: "Reports", needs: "view_reports" },
	settings: { component: SettingsView, icon: "settings", label: "Settings" },
	order: { component: OrderView, needs: "view_floor", parent: "floor" },
	layout: { component: LayoutView, needs: "edit_layout", parent: "settings" },
};

export default {
	data() {
		const allowed = Object.entries(SCREENS)
			.filter(([, row]) => row.label && (!row.needs || can(row.needs)))
			.map(([view, row]) => ({ view, icon: row.icon, label: row.label }));
		return { boot, state, allowed, more: false };
	},
	computed: {
		primary() {
			return this.allowed.slice(0, this.allowed.length > 5 ? 4 : 5);
		},
		extra() {
			return this.allowed.slice(this.primary.length);
		},
		view() {
			const wanted = SCREENS[this.state.route.view];
			return wanted && (!wanted.needs || can(wanted.needs)) ? this.state.route.view : this.allowed[0].view;
		},
		active() {
			return SCREENS[this.view].parent || this.view;
		},
		screen() {
			return SCREENS[this.view].component;
		},
		screenKey() {
			return this.view + (this.view === "order" ? this.state.route.id : "");
		},
	},
	created() {
		setTheme(state.theme);
		if (boot.ready) startLive();
	},
	methods: {
		dismiss,
		open(view) {
			this.more = false;
			go(view);
		},
	},
};
</script>
