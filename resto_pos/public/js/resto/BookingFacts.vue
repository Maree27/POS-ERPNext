<template>
	<p class="facts">
		<span><Icon name="people" />{{ booking.guests }} guests</span>
		<span><Icon name="floor" />{{ booking.table_no ? `Table ${booking.table_no}` : "No table yet" }}</span>
		<span v-if="booking.phone"><Icon name="phone" /><a :href="`tel:${booking.phone}`">{{ booking.phone }}</a></span>
	</p>
	<p v-if="booking.notes" class="note-text"><Icon name="note" />{{ booking.notes }}</p>
</template>

<script>
export default {
	props: { booking: { type: Object, required: true } },
};
</script>
