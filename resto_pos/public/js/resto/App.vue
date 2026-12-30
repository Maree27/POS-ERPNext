<template>
	<div class="shell">
		<header class="topbar">
			<div class="top-name"><img src="/assets/resto_pos/images/logo.svg" alt="" /><span>{{ boot.restaurant_name || "Resto POS" }}</span></div>
			<nav class="nav" aria-label="Main">
				<button v-for="item in primary" :key="item.view" class="nav-item" :class="{ on: active === item.view }" :aria-current="active === item.view ? 'page' : null" @click="open(item.view)"><Icon :name="item.icon" /><span>{{ item.label }}</span><b v-if="item.view === 'orders' && state.rejected" class="nav-count" :aria-label="`${state.rejected} rejected by the kitchen`">{{ state.rejected }}</b></button>
				<button v-if="extra.length" class="nav-item only-phone" :class="{ on: extra.some((item) => item.view === active) }" @click="more = true"><Icon name="more" /><span>More</span></button>
				<button v-for="item in extra" :key="item.view" class="nav-item not-phone" :class="{ on: active === item.view }" :aria-current="active === item.view ? 'page' : null" @click="open(item.view)"><Icon :name="item.icon" /><span>{{ item.label }}</span></button>
			</nav>
			<div class="top-side">
				<div class="top-clock">{{ clockTime }}<small>{{ clockDay }}</small></div>
				<button class="icon-btn" :aria-label="dark ? 'Light screen' : 'Dark screen'" @click="setTheme(dark ? 'light' : 'dark')"><Icon :name="dark ? 'sun' : 'moon'" /></button>
				<a v-if="boot.desk" class="btn" href="/desk" aria-label="Go to the ERPNext desk" @click="toDesk"><Icon name="desk" /><span class="desk-word">Desk</span></a>
				<button v-if="boot.pin_device" class="btn" aria-label="Switch person" @click="signOut()"><Icon name="people" /><span class="desk-word">Switch</span></button>
				<button class="me" :class="{ off: !state.online }" :title="`${boot.user.full_name}, ${state.online ? 'connected' : 'no connection'}`" :aria-label="`${boot.user.full_name}, settings`" @click="open('settings')">{{ initials }}</button>
			</div>
		</header>

		<main class="stage">
			<div v-if="!state.online || outbox.rows.length" class="strip" :class="stuck.length ? 'bad' : 'warn'" role="status">
				<span>{{ connection }}</span>
				<button v-if="outbox.rows.length" class="btn" @click="showOutbox = true">{{ stuck.length ? "Fix now" : "See what is waiting" }}</button>
			</div>
			<div v-if="shiftClosed && !gated && view !== 'cash'" class="strip info" role="status"><span>The shift is not open yet, so nobody can take orders.</span><button v-if="$can('run_shift')" class="btn" @click="open('cash')">Open shift</button></div>
			<div v-if="!boot.ready" class="gate">
				<h1>Almost ready</h1>
				<p>Choose a POS Profile in Resto Settings to connect the restaurant to your company, stock and payment modes.</p>
				<a class="btn primary" href="/desk/resto-settings">Open Resto Settings</a>
			</div>
			<ShiftGate v-else-if="gated" />
			<component v-else :is="screen" :key="screenKey" :id="state.route.id" />
		</main>

		<Sheet v-if="more" title="More" @close="more = false">
			<div class="menu-list">
				<button v-for="item in extra" :key="item.view" @click="open(item.view)"><Icon :name="item.icon" />{{ item.label }}</button>
				<a v-if="boot.desk" href="/desk" @click="toDesk"><Icon name="desk" />ERPNext desk</a>
			</div>
		</Sheet>

		<Sheet v-if="showOutbox" title="Waiting to be sent" subtitle="Kept on this device. It goes out by itself once the server answers." @close="showOutbox = false">
			<p v-if="!outbox.rows.length" class="hint">Everything is on the server.</p>
			<div v-for="row in outbox.rows" :key="row.key" class="call-out" :class="{ red: row.error }">
				<p><b>{{ KIND[row.kind] }}</b> {{ about(row) }}<br /><small class="muted">{{ new Date(row.at).toLocaleString() }}{{ row.user === boot.user.name ? "" : `, by ${row.user}. It goes out when they sign in here.` }}</small></p>
				<template v-if="row.error">
					<p class="bad">{{ row.error }}</p>
					<div class="foot-actions"><button class="btn grow" @click="retry(row)">Try again</button><button class="btn danger" @click="drop(row)">{{ dropping === row.key ? "Tap again to delete" : "Delete" }}</button></div>
				</template>
			</div>
		</Sheet>

		<div class="toasts" aria-live="polite">
			<button v-for="row in state.toasts" :key="row.id" class="toast" :class="[row.tone, { ready: row.ready || row.rejected, refused: row.rejected }]" @click="tapToast(row)">{{ row.text }}</button>
		</div>
	</div>
</template>

<script>
import { boot, can, go, money, now, setTheme, startLive, state, tapToast, toDesk } from "./store";
import { discard, outbox, retry, signOut, startOffline } from "./offline";
import CashView from "./CashView.vue";
import CookTimesView from "./CookTimesView.vue";
import FloorView from "./FloorView.vue";
import KitchenView from "./KitchenView.vue";
import LayoutView from "./LayoutView.vue";
import OrdersView from "./OrdersView.vue";
import OrderView from "./OrderView.vue";
import PermissionsView from "./PermissionsView.vue";
import ReportsView from "./ReportsView.vue";
import ReservationsView from "./ReservationsView.vue";
import ShiftGate from "./ShiftGate.vue";
import SettingsView from "./SettingsView.vue";
import StaffView from "./StaffView.vue";
import StockView from "./StockView.vue";
import UploadView from "./UploadView.vue";

const SCREENS = {
	floor: { component: FloorView, icon: "floor", label: "Tables", needs: "view_floor" },
	orders: { component: OrdersView, icon: "orders", label: "Orders", needs: "view_floor" },
	kitchen: { component: KitchenView, icon: "kitchen", label: "Kitchen", needs: "view_kitchen" },
	bookings: { component: ReservationsView, icon: "calendar", label: "Bookings", needs: "reserve" },
	cash: { component: CashView, icon: "cash", label: "Shift", needs: "run_shift" },
	stock: { component: StockView, icon: "stock", label: "Stock", needs: "view_stock" },
	reports: { component: ReportsView, icon: "chart", label: "Reports", needs: "view_reports" },
	settings: { component: SettingsView, icon: "settings", label: "Settings" },
	order: { component: OrderView, needs: "view_floor", parent: "floor" },
	layout: { component: LayoutView, needs: "edit_layout", parent: "settings" },
	staff: { component: StaffView, needs: "manage_staff", parent: "settings" },
	permissions: { component: PermissionsView, needs: "edit_settings", parent: "settings" },
	cooking: { component: CookTimesView, needs: "edit_settings", parent: "settings" },
	upload: { component: UploadView, needs: "edit_settings", parent: "settings" },
};
const KIND = { submit: "Order", pay: "Payment", finish: "Handed over" };

export default {
	components: { ShiftGate },
	data() {
		const allowed = Object.entries(SCREENS)
			.filter(([, row]) => row.label && (!row.needs || can(row.needs)))
			.map(([view, row]) => ({ view, icon: row.icon, label: row.label }));
		return { KIND, boot, state, outbox, allowed, more: false, showOutbox: false, dropping: null };
	},
	computed: {
		dark() {
			return this.state.theme === "dark";
		},
		clockTime() {
			return new Date(now.value).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
		},
		clockDay() {
			return new Date(now.value).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
		},
		initials() {
			return boot.user.full_name.split(" ").filter(Boolean).slice(0, 2).map((word) => word[0].toUpperCase()).join("");
		},
		stuck() {
			return this.outbox.rows.filter((row) => row.error);
		},
		connection() {
			const count = this.outbox.rows.length;
			const waiting = count === 1 ? "1 change is waiting to be sent" : `${count} changes are waiting to be sent`;
			if (this.stuck.length) return `${this.stuck.length} saved ${this.stuck.length === 1 ? "change needs" : "changes need"} your attention.`;
			if (!this.state.online) return `No connection. You can still take orders and payments.${count ? ` ${waiting}.` : ""}`;
			return `${waiting}.`;
		},
		shiftClosed() {
			return boot.ready && !!boot.require_shift && !this.state.shiftOpen;
		},
		/** Selling waits for the shift. The kitchen can finish what it has, and managers can still set things up. */
		gated() {
			return this.shiftClosed && ["floor", "orders", "order"].includes(this.view);
		},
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
			return this.view + (["order", "floor"].includes(this.view) ? this.state.route.id : "");
		},
	},
	created() {
		setTheme(state.theme);
		if (boot.ready) {
			startOffline();
			startLive();
		}
	},
	methods: {
		tapToast,
		retry,
		setTheme,
		signOut,
		toDesk,
		about(row) {
			const { ref, details, lines, payments } = row.shown;
			if (payments) return payments.map((pay) => `${pay.mode} ${money(pay.amount)}`).join(", ");
			const place = details && [ref, details.table_no ? `table ${details.table_no}` : details.customer_name || details.order_type].filter(Boolean).join(", ");
			return [place, lines?.map((line) => `${line.qty}× ${line.item_name}`).join(", ")].filter(Boolean).join(": ");
		},
		drop(row) {
			if (this.dropping === row.key) discard(row);
			else this.dropping = row.key;
		},
		open(view) {
			this.more = false;
			go(view);
		},
	},
};
</script>
