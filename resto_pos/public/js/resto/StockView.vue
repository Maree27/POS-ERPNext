<template>
	<div class="page">
		<header class="bar">
			<h1>Stock</h1>
			<div class="seg"><button :class="{ on: tab === 'items' }" @click="tab = 'items'">Ingredients</button><button :class="{ on: tab === 'log' }" @click="tab = 'log'">Movements</button><button :class="{ on: tab === 'menu' }" @click="tab = 'menu'">Menu</button></div>
			<div class="spacer"></div>
			<label class="search"><Icon name="search" /><span class="sr">Search stock</span><input v-model="search" type="search" placeholder="Search" /></label>
			<button v-if="$can('manage_stock')" class="btn primary" @click="openNew"><Icon name="plus" />New ingredient</button>
		</header>

		<div v-if="!data" class="skeleton-grid"><i v-for="n in 8" :key="n"></i></div>
		<template v-else-if="tab === 'items'">
			<p v-if="low" class="strip warn">{{ low }} {{ low === 1 ? "ingredient is" : "ingredients are" }} at or below the reorder level.</p>
			<div class="stock-cards">
				<button v-for="row in items" :key="row.item" class="stock-card" :class="level(row)" :disabled="!$can('manage_stock')" @click="open(row)">
					<span class="order-top"><b>{{ row.item_name }}</b><span v-if="level(row)" class="pill" :class="level(row)">{{ level(row) === "out" ? "Out" : "Low" }}</span></span>
					<strong>{{ $qty(row.on_hand) }} <small>{{ row.uom }}</small></strong>
					<span class="meter"><i :style="{ width: fill(row) }"></i></span>
					<small class="muted">{{ row.used_in.map((use) => use.dish).slice(0, 3).join(", ") }}{{ row.used_in.length > 3 ? ` and ${row.used_in.length - 3} more` : "" }}</small>
				</button>
			</div>
		</template>
		<div v-else-if="tab === 'log'" class="table-wrap">
			<table class="data">
				<thead><tr><th>When</th><th>Ingredient</th><th class="r">Change</th><th>Reason</th></tr></thead>
				<tbody>
					<tr v-for="(row, index) in log" :key="index"><td>{{ row.at }}</td><td>{{ row.item_name }}</td><td class="r"><b :class="row.qty > 0 ? 'good' : ''">{{ row.qty > 0 ? "+" : "−" }}{{ $qty(Math.abs(row.qty)) }}</b> {{ row.uom }}</td><td>{{ row.remarks || row.voucher_no }}</td></tr>
				</tbody>
			</table>
		</div>
		<div v-else class="menu-list boxed">
			<p v-if="state.menu?.unpriced" class="hint">{{ state.menu.unpriced }} {{ state.menu.unpriced === 1 ? "item is" : "items are" }} not on the menu, because there is no selling price for {{ state.menu.unpriced === 1 ? "it" : "them" }}{{ state.menu.price_list ? ` in ${state.menu.price_list}` : "" }}. That is right for ingredients. To sell one, add an Item Price in ERPNext.</p>
			<div v-for="dish in dishes" :key="dish.item" class="switch-row">
				<span class="grow"><b>{{ dish.name }}</b><small>{{ dish.portions === null || dish.portions === undefined ? (dish.is_combo ? "Combo" : "No recipe") : `Stock for ${dish.portions}` }}</small></span>
				<button class="switch" role="switch" :aria-checked="!!dish.available" :aria-label="`${dish.name} on the menu`" :disabled="!$can('toggle_availability')" @click="toggle(dish)"><i></i></button>
			</div>
			<div v-for="addon in addons" :key="addon.name" class="switch-row">
				<span class="grow"><b>{{ addon.addon_name }}</b><small>{{ addon.group }}{{ addon.portions === null ? "" : `, stock for ${addon.portions}` }}</small></span>
				<button class="switch" role="switch" :aria-checked="!!addon.available" :aria-label="`${addon.addon_name} in ${addon.group}`" :disabled="!$can('toggle_availability')" @click="toggleAddon(addon)"><i></i></button>
			</div>
		</div>

		<Sheet v-if="picked" :title="picked.item_name" :subtitle="`${$qty(picked.on_hand)} ${picked.uom} on hand`" @close="picked = null">
			<div class="seg wide"><button :class="{ on: form.direction === 'receive' }" @click="form.direction = 'receive'">Receive</button><button :class="{ on: form.direction === 'write_off' }" @click="form.direction = 'write_off'">Write off</button></div>
			<div class="form">
				<div class="two">
					<label>Quantity ({{ picked.uom }})<input v-model="form.qty" type="number" min="0" step="any" inputmode="decimal" /></label>
					<label v-if="form.direction === 'receive'">Cost per {{ picked.uom }}<input v-model="form.rate" type="number" min="0" step="any" inputmode="decimal" placeholder="Current rate" /></label>
				</div>
				<label>{{ form.direction === "receive" ? "Supplier or PO" : "Reason" }}<input v-model="form.note" maxlength="140" /></label>
			</div>
			<h3>Used in</h3>
			<ul class="plain"><li v-for="use in picked.used_in" :key="use.dish">{{ use.dish }}<b>{{ $qty(use.qty) }} {{ picked.uom }}</b></li></ul>
			<template #actions><button class="btn primary wide" :disabled="busy || !(Number(form.qty) > 0) || (form.direction === 'write_off' && !form.note.trim())" @click="save">{{ form.direction === "receive" ? "Receive stock" : "Write off" }}</button></template>
		</Sheet>
		<Sheet v-if="fresh" title="New ingredient" @close="fresh = null">
			<div class="form">
				<label>Name<input v-model="fresh.name" /></label>
				<div class="two">
					<label>Unit<select v-model="fresh.uom"><option v-for="uom in uoms" :key="uom">{{ uom }}</option></select></label>
					<label>Reorder level<input v-model="fresh.reorder_level" type="number" min="0" step="any" /></label>
				</div>
				<div class="two">
					<label>Opening quantity<input v-model="fresh.opening_qty" type="number" min="0" step="any" /></label>
					<label>Cost per unit<input v-model="fresh.rate" type="number" min="0" step="any" /></label>
				</div>
				<p class="hint">It shows in this list once a dish recipe (BOM) uses it.</p>
			</div>
			<template #actions><button class="btn primary wide" :disabled="busy || !fresh.name.trim() || !fresh.uom" @click="create">Create ingredient</button></template>
		</Sheet>
	</div>
</template>

<script>
import { attempt, call, loadMenu, onChange, state, toast } from "./store";

export default {
	data: () => ({ data: null, tab: "items", search: "", picked: null, form: {}, fresh: null, uoms: [], busy: false, state }),
	computed: {
		items() {
			return this.data.items.filter((row) => this.match(row.item_name));
		},
		log() {
			return this.data.movements.filter((row) => this.match(row.item_name));
		},
		dishes() {
			return (this.state.menu?.dishes || []).filter((row) => this.match(row.name));
		},
		addons() {
			return Object.values(this.state.menu?.addon_groups || {})
				.flatMap((group) => group.addons.map((addon) => ({ ...addon, group: group.name })))
				.filter((row) => this.match(row.addon_name));
		},
		low() {
			return this.data.items.filter((row) => this.level(row)).length;
		},
	},
	created() {
		this.load();
		loadMenu(true).catch(() => {});
		this.stop = onChange(["stock", "order", "menu"], this.load, 1500);
	},
	beforeUnmount() {
		this.stop();
	},
	methods: {
		match(text) {
			return text.toLowerCase().includes(this.search.trim().toLowerCase());
		},
		async load() {
			try {
				this.data = await call("stock.get_stock");
			} catch (error) {
				toast(error.message, "bad");
			}
		},
		level(row) {
			return row.on_hand <= 0 ? "out" : row.on_hand <= row.reorder ? "low" : "";
		},
		fill(row) {
			return Math.min(100, Math.max(0, (row.on_hand / (row.reorder * 4 || row.on_hand || 1)) * 100)) + "%";
		},
		open(row) {
			this.picked = row;
			this.form = { direction: "receive", qty: "", rate: "", note: "" };
		},
		async save() {
			this.busy = true;
			const done = await attempt("stock.adjust", { item: this.picked.item, ...this.form, qty: Number(this.form.qty), rate: Number(this.form.rate) || 0 }, "Stock updated");
			this.busy = false;
			if (done !== undefined) {
				this.picked = null;
				this.load();
			}
		},
		async openNew() {
			this.fresh = { name: "", uom: "Kg", opening_qty: "", rate: "", reorder_level: "" };
			if (!this.uoms.length) this.uoms = (await attempt("stock.units")) || [];
		},
		async create() {
			this.busy = true;
			const { name, uom, ...numbers } = this.fresh;
			const values = Object.fromEntries(Object.entries(numbers).map(([key, value]) => [key, Number(value) || 0]));
			const done = await attempt("stock.new_ingredient", { name, uom, ...values }, `${name} created`);
			this.busy = false;
			if (done !== undefined) this.fresh = null;
		},
		async toggleAddon(addon) {
			if ((await attempt("boot.set_addon_available", { addon: addon.name, available: addon.available ? 0 : 1 })) !== undefined) loadMenu(true).catch(() => {});
		},
		async toggle(dish) {
			const available = dish.available ? 0 : 1;
			if ((await attempt("boot.set_available", { item: dish.item, available })) !== undefined) dish.available = available;
		},
	},
};
</script>
