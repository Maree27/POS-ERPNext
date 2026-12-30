<template>
	<form class="form" @submit.prevent="$emit('submit', { qty: count, reason })">
		<div v-if="max > 1" class="stepper">
			<span class="grow">How many?</span>
			<button type="button" class="icon-btn" aria-label="Fewer" :disabled="count <= 1" @click="count--"><Icon name="minus" /></button>
			<b>{{ count }}</b>
			<button type="button" class="icon-btn" aria-label="More" :disabled="count >= max" @click="count++"><Icon name="plus" /></button>
		</div>
		<template v-if="needReason">
			<div class="chips">
				<button v-for="text in reasons" :key="text" type="button" class="chip" :class="{ on: reason === text }" :aria-pressed="reason === text" @click="reason = text">{{ text }}</button>
			</div>
			<label>Reason<input v-model="reason" maxlength="140" required /></label>
		</template>
		<button class="btn danger wide" :disabled="disabled || (needReason && !reason.trim())">{{ action }}</button>
	</form>
</template>

<script>
export default {
	props: { max: { type: Number, default: 1 }, needReason: Boolean, disabled: Boolean, reasons: { type: Array, default: () => ["Guest changed mind", "Entered by mistake", "Took too long", "Out of stock"] }, action: { type: String, required: true } },
	emits: ["submit"],
	data() {
		return { count: this.max, reason: "" };
	},
};
</script>
