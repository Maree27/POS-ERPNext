<template>
	<div class="page">
		<header class="bar"><h1>Settings</h1></header>
		<div class="settings">
			<section class="panel">
				<h2>This device</h2>
				<div class="switch-row"><span class="grow"><b>Dark screen</b><small>Easier on the eyes in a dim room</small></span><button class="switch" role="switch" :aria-checked="state.theme === 'dark'" aria-label="Dark screen" @click="setTheme(state.theme === 'dark' ? 'light' : 'dark')"><i></i></button></div>
				<div v-for="row in prints" :key="row.key" class="switch-row"><span class="grow"><b>{{ row.label }}</b><small>{{ row.hint }}</small></span><button class="switch" role="switch" :aria-checked="row.on" :aria-label="row.label" @click="flip(row)"><i></i></button></div>
			</section>
			<section v-if="$can('edit_settings')" class="panel">
				<h2>Restaurant</h2>
				<div class="menu-list">
					<button @click="go('layout')"><Icon name="floor" /><span class="grow"><b>Floor plan</b><small>Draw tables, shapes and seats</small></span></button>
					<a v-for="row in links" :key="row.href" :href="row.href" target="_blank" rel="noopener"><Icon :name="row.icon" /><span class="grow"><b>{{ row.label }}</b><small>{{ row.hint }}</small></span></a>
				</div>
			</section>
			<section class="panel">
				<h2>{{ boot.user.full_name }}</h2>
				<p class="muted">{{ boot.user.name }}</p>
				<p class="muted">{{ state.live ? "Live updates are on." : "Live updates are not reachable. Screens refresh every few seconds." }}</p>
				<button class="btn" @click="logout"><Icon name="leave" />Sign out</button>
			</section>
		</div>
	</div>
</template>

<script>
import { boot, go, read, setTheme, state, write } from "./store";

export default {
	data() {
		return {
			boot,
			state,
			prints: [
				{ key: "print-kot", label: "Print kitchen tickets when sending", hint: "For kitchens without a screen" },
				{ key: "print-receipt", label: "Print a receipt after payment", hint: "80 mm paper" },
			].map((row) => ({ ...row, on: !!read(row.key) })),
			links: [
				{ href: "/desk/resto-menu-item", icon: "orders", label: "Menu and prices", hint: "Dishes, combos, online prices, kitchen station" },
				{ href: "/desk/resto-add-on-group", icon: "plus", label: "Add-ons", hint: "Extras such as cheese, with price and stock" },
				{ href: "/desk/bom", icon: "stock", label: "Recipes", hint: "BOM of each dish" },
				{ href: "/desk/resto-settings", icon: "settings", label: "Rules", hint: "Timers, stock, service charge, receipt" },
				{ href: "/desk/resto-kitchen-station", icon: "kitchen", label: "Kitchen stations", hint: "Own timer limits for each station" },
				{ href: "/desk/resto-online-channel", icon: "globe", label: "Online channels", hint: "Foodpanda, website, WhatsApp" },
				{ href: "/desk/user", icon: "people", label: "Staff", hint: "Give users their restaurant role" },
			],
		};
	},
	methods: {
		go,
		setTheme,
		flip(row) {
			row.on = !row.on;
			write(row.key, row.on);
		},
		async logout() {
			await fetch("/api/method/logout", { method: "POST", headers: { "X-Frappe-CSRF-Token": window.csrf_token } }).catch(() => {});
			location.href = "/login?redirect-to=/resto";
		},
	},
};
</script>
