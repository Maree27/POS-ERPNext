<template>
	<fieldset>
		<legend>Role</legend>
		<div class="option-grid one">
			<button v-for="(hint, role) in ROLES" :key="role" type="button" class="option" :class="{ on: modelValue.includes(role) }" :aria-pressed="modelValue.includes(role)" @click="toggle(role)">
				<span class="grow">{{ role.replace("Resto ", "") }}<small>{{ hint }}</small></span><Icon v-if="modelValue.includes(role)" name="check" />
			</button>
		</div>
	</fieldset>
</template>

<script>
const ROLES = {
	"Resto Captain": "Tables, orders and reservations",
	"Resto Cashier": "Payments, returns and take away orders",
	"Resto Cash Supervisor": "Refunds, discounts, shift approval, reports",
	"Resto Manager": "Everything in the restaurant",
	"Resto Kitchen": "Kitchen screen only",
};

export default {
	props: { modelValue: { type: Array, required: true } },
	emits: ["update:modelValue"],
	data: () => ({ ROLES }),
	methods: {
		toggle(role) {
			this.$emit("update:modelValue", this.modelValue.includes(role) ? this.modelValue.filter((row) => row !== role) : [...this.modelValue, role]);
		},
	},
};
</script>
