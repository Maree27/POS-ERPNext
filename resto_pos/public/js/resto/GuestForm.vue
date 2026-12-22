<template>
	<div class="form">
		<fieldset v-if="online">
			<legend>Channel</legend>
			<div class="chips">
				<button v-for="name in channels" :key="name" type="button" class="chip" :class="{ on: modelValue.channel === name }" :aria-pressed="modelValue.channel === name" @click="set('channel', name)">{{ name }}</button>
			</div>
			<p v-if="!channels.length" class="hint">Add channels such as Foodpanda under Resto Online Channel in ERPNext.</p>
		</fieldset>
		<label v-if="online">Channel order number<input :value="modelValue.channel_ref" @input="set('channel_ref', $event.target.value)" /></label>
		<div class="two">
			<label>Guest name<input :value="modelValue.customer_name" autocomplete="off" @input="typed('customer_name', $event.target.value)" /></label>
			<label>Phone<input :value="modelValue.phone" type="tel" autocomplete="off" @input="typed('phone', $event.target.value)" /></label>
		</div>
		<div v-if="found.length" class="menu-list boxed flat">
			<button v-for="row in found" :key="row.phone + row.customer_name" type="button" @click="use(row)">
				<span class="grow"><b>{{ row.customer_name }}</b> {{ row.phone }}<small>{{ row.visits === 1 ? "1 order" : `${row.visits} orders` }}, last on {{ row.last_visit }}<template v-if="row.favourites.length">. Likes {{ row.favourites.join(", ") }}</template></small></span>
			</button>
		</div>
		<template v-if="counter">
			<div class="seg wide">
				<button v-for="mode in ['Pickup', 'Delivery']" :key="mode" type="button" :class="{ on: modelValue.delivery_mode === mode }" :aria-pressed="modelValue.delivery_mode === mode" @click="setMode(mode)">{{ mode }}</button>
			</div>
			<template v-if="modelValue.delivery_mode === 'Delivery'">
				<label>Delivery address<textarea rows="2" :value="modelValue.address" @input="set('address', $event.target.value)"></textarea></label>
				<div class="two">
					<label>Delivery charge<input :value="modelValue.delivery_charge" type="number" min="0" step="any" inputmode="decimal" @input="set('delivery_charge', $event.target.value)" /></label>
					<label>Rider<input :value="modelValue.rider" autocomplete="off" @input="set('rider', $event.target.value)" /></label>
				</div>
			</template>
			<fieldset>
				<legend>Ready by</legend>
				<div class="chips">
					<button type="button" class="chip" :class="{ on: !modelValue.promised_at }" @click="set('promised_at', '')">As soon as possible</button>
					<button v-for="minutes in [20, 30, 45, 60]" :key="minutes" type="button" class="chip" @click="set('promised_at', after(minutes))">In {{ minutes }} min</button>
				</div>
				<label class="note-input"><span class="sr">Date and time</span><input type="datetime-local" :value="(modelValue.promised_at || '').replace(' ', 'T')" @input="set('promised_at', $event.target.value)" /></label>
			</fieldset>
		</template>
		<label>Note for the whole order<input :value="modelValue.notes" maxlength="140" autocomplete="off" @input="set('notes', $event.target.value)" /></label>
	</div>
</template>

<script>
import { boot, call, isoDate } from "./store";

export default {
	props: { modelValue: { type: Object, required: true } },
	emits: ["update:modelValue"],
	data: () => ({ channels: boot.channels, found: [] }),
	computed: {
		online() {
			return this.modelValue.order_type === "Online";
		},
		counter() {
			return this.modelValue.order_type !== "Dine In";
		},
	},
	beforeUnmount() {
		clearTimeout(this.timer);
	},
	methods: {
		set(field, value) {
			this.$emit("update:modelValue", { ...this.modelValue, [field]: value });
		},
		setMode(mode) {
			this.$emit("update:modelValue", { ...this.modelValue, delivery_mode: mode, delivery_charge: mode === "Delivery" ? this.modelValue.delivery_charge || boot.delivery_charge : 0 });
		},
		after(minutes) {
			const at = new Date(Date.now() + minutes * 60000);
			return `${isoDate(at)}T${at.toTimeString().slice(0, 5)}`;
		},
		typed(field, value) {
			this.set(field, value);
			clearTimeout(this.timer);
			this.timer = setTimeout(async () => {
				this.found = value.trim().length > 2 ? await call("orders.find_customers", { text: value }).catch(() => []) : [];
			}, 300);
		},
		use(row) {
			this.$emit("update:modelValue", { ...this.modelValue, customer_name: row.customer_name, phone: row.phone, address: row.address || this.modelValue.address });
			this.found = [];
		},
	},
};
</script>
