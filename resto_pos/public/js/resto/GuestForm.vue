<template>
	<div class="form">
		<fieldset v-if="modelValue.order_type === 'Online'">
			<legend>Channel</legend>
			<div class="chips">
				<button v-for="name in channels" :key="name" type="button" class="chip" :class="{ on: modelValue.channel === name }" :aria-pressed="modelValue.channel === name" @click="set('channel', name)">{{ name }}</button>
			</div>
			<p v-if="!channels.length" class="hint">Add channels such as Foodpanda under Resto Online Channel in ERPNext.</p>
		</fieldset>
		<label v-if="modelValue.order_type === 'Online'">Channel order number<input :value="modelValue.channel_ref" @input="set('channel_ref', $event.target.value)" /></label>
		<div class="two">
			<label>Guest name<input :value="modelValue.customer_name" autocomplete="off" @input="typed('customer_name', $event.target.value)" /></label>
			<label>Phone<input :value="modelValue.phone" type="tel" autocomplete="off" @input="typed('phone', $event.target.value)" /></label>
		</div>
		<div v-if="found.length" class="chips">
			<button v-for="row in found" :key="row.phone + row.customer_name" type="button" class="chip" @click="use(row)">{{ row.customer_name }} · {{ row.phone }}</button>
		</div>
		<label v-if="modelValue.order_type === 'Online'">Delivery address<textarea rows="2" :value="modelValue.address" @input="set('address', $event.target.value)"></textarea></label>
	</div>
</template>

<script>
import { boot, call } from "./store";

export default {
	props: { modelValue: { type: Object, required: true } },
	emits: ["update:modelValue"],
	data: () => ({ channels: boot.channels, found: [] }),
	beforeUnmount() {
		clearTimeout(this.timer);
	},
	methods: {
		set(field, value) {
			this.$emit("update:modelValue", { ...this.modelValue, [field]: value });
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
