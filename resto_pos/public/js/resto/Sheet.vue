<template>
	<Teleport to="body">
		<div class="scrim" @click.self="$emit('close')">
			<section ref="panel" class="sheet" :class="size" role="dialog" aria-modal="true" :aria-label="title" tabindex="-1" @keydown.esc="$emit('close')">
				<header class="sheet-head">
					<div>
						<h2>{{ title }}</h2>
						<p v-if="subtitle">{{ subtitle }}</p>
					</div>
					<button class="icon-btn" aria-label="Close" @click="$emit('close')"><Icon name="close" /></button>
				</header>
				<div class="sheet-body"><slot /></div>
				<footer v-if="$slots.actions" class="sheet-foot"><slot name="actions" /></footer>
			</section>
		</div>
	</Teleport>
</template>

<script>
export default {
	props: { title: String, subtitle: String, size: { type: String, default: "" } },
	emits: ["close"],
	mounted() {
		this.before = document.activeElement;
		this.$refs.panel.focus({ preventScroll: true });
	},
	unmounted() {
		this.before?.focus?.({ preventScroll: true });
	},
};
</script>
