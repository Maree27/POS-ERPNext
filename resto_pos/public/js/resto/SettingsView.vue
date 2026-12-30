<template>
	<div class="page">
		<header class="bar"><h1>Settings</h1></header>
		<div class="settings">
			<section class="panel">
				<h2>This device</h2>
				<div class="switch-row"><span class="grow"><b>Dark screen</b><small>Easier on the eyes in a dim room</small></span><button class="switch" role="switch" :aria-checked="state.theme === 'dark'" aria-label="Dark screen" @click="setTheme(state.theme === 'dark' ? 'light' : 'dark')"><i></i></button></div>
				<div v-for="row in prints" :key="row.key" class="switch-row"><span class="grow"><b>{{ row.label }}</b><small>{{ row.hint }}</small></span><button class="switch" role="switch" :aria-checked="row.on" :aria-label="row.label" @click="flip(row)"><i></i></button></div>
			</section>
			<section v-if="$can('edit_settings') || $can('manage_staff')" class="panel">
				<h2>People</h2>
				<div class="menu-list">
					<button v-if="$can('manage_staff')" @click="go('staff')"><Icon name="people" /><span class="grow"><b>Staff</b><small>Add people, give them a role and a PIN</small></span></button>
					<button v-if="$can('edit_settings')" @click="go('permissions')"><Icon name="check" /><span class="grow"><b>Permissions</b><small>What each role may do</small></span></button>
				</div>
			</section>
			<section v-if="$can('edit_settings')" class="panel">
				<h2>Restaurant</h2>
				<div class="menu-list">
					<button @click="go('upload')"><Icon name="orders" /><span class="grow"><b>Upload menu from Excel</b><small>Dishes, prices, add-ons and combos in one file</small></span></button>
					<button @click="go('cooking')"><Icon name="clock" /><span class="grow"><b>Cooking times</b><small>For dishes that take longer than usual, also hours</small></span></button>
					<button @click="go('layout')"><Icon name="floor" /><span class="grow"><b>Floor plan</b><small>Draw tables, shapes and seats</small></span></button>
					<a v-for="row in links" :key="row.href" :href="row.href" target="_blank" rel="noopener"><Icon :name="row.icon" /><span class="grow"><b>{{ row.label }}</b><small>{{ row.hint }}</small></span></a>
				</div>
			</section>
			<PinDevices v-if="$can('manage_staff') && boot.ready" />
			<SampleData v-if="$can('edit_settings') && boot.ready" />
			<section class="panel">
				<h2>{{ boot.user.full_name }}</h2>
				<p class="muted">{{ boot.user.name }}</p>
				<p class="muted">{{ state.live ? "Live updates are on." : "Live updates are not reachable. Screens refresh every few seconds." }}</p>
				<p class="muted">{{ state.worker ? "This device can open the POS without a connection." : "To work without a connection, open the POS over https once and leave it open for a minute." }}</p>
				<p v-if="outbox.rows.length" class="bad">Some orders are still waiting on this device. Stay signed in until they are sent.</p>
				<a v-if="boot.desk" class="btn" href="/desk" @click="toDesk"><Icon name="desk" />ERPNext desk</a>
				<button class="btn" @click="signOut()"><Icon name="leave" />Sign out</button>
			</section>
		</div>
	</div>
</template>

<script>
import { boot, can, go, read, setTheme, state, toast, toDesk, write } from "./store";
import { askToNotify, canNotify, chime } from "./alerts";
import { outbox, signOut } from "./offline";
import PinDevices from "./PinDevices.vue";
import SampleData from "./SampleData.vue";

export default {
	components: { PinDevices, SampleData },
	data() {
		return {
			boot,
			state,
			outbox,
			prints: [
				{ key: "print-kot", label: "Print kitchen tickets when sending", hint: "Off: a ticket prints when you press Print kitchen ticket" },
				{ key: "print-receipt", label: "Print a receipt after payment", hint: "On the printer of this device", usual: !!boot.print_receipt },
				{ key: "narrow-paper", label: "Small receipt paper", hint: "58 mm instead of 80 mm" },
				...(can("ready_alert")
					? [
							{ key: "ready-sound", label: "Sound when food is ready", hint: "With the alert on the screen", usual: true },
							...(canNotify() ? [{ key: "ready-outside", label: "Ready alerts outside the POS", hint: "Also while another app is in front. The POS has to stay open", usual: false }] : []),
						]
					: []),
			].map((row) => ({ ...row, on: !!read(row.key, row.usual) })),
			links: [
				{ href: "/desk/pos-profile", icon: "cash", label: "POS Profile", hint: "Users, payment modes, price list, Item Groups, taxes" },
				{ href: "/desk/item", icon: "orders", label: "Items", hint: "Every item with a selling price is on the menu" },
				{ href: "/desk/item-price", icon: "cash", label: "Item prices", hint: "Selling price of each item" },
				{ href: "/desk/resto-menu-item", icon: "orders", label: "Combos and dish extras", hint: "Add-ons, combos, online price. Other items need nothing here" },
				{ href: "/desk/resto-add-on-group", icon: "plus", label: "Add-ons", hint: "Extras such as cheese, with price and stock" },
				{ href: "/desk/bom", icon: "stock", label: "Recipes", hint: "BOM of each dish" },
				{ href: "/desk/resto-settings", icon: "settings", label: "Rules", hint: "Timers, stock, service charge, receipt" },
				{ href: "/desk/resto-kitchen-station", icon: "kitchen", label: "Kitchen stations", hint: "Which Item Groups each one cooks, and its timers" },
				{ href: "/desk/resto-online-channel", icon: "globe", label: "Online channels", hint: "Foodpanda, website, WhatsApp" },
			],
		};
	},
	methods: {
		go,
		setTheme,
		toDesk,
		async flip(row) {
			if (row.key === "ready-outside" && !row.on && !(await askToNotify())) return toast("Allow notifications for this site in the browser first.", "bad", 6000);
			row.on = !row.on;
			if (row.key === "ready-sound" && row.on) chime();
			write(row.key, row.on);
		},
		signOut,
	},
};
</script>
