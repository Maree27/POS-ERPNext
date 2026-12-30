<template>
	<main class="sign-in">
		<img src="/assets/resto_pos/images/logo.svg" alt="" width="56" height="56" />
		<h1>{{ boot.restaurant_name || "Resto POS" }}</h1>
		<template v-if="!person">
			<p>Who is using the POS?</p>
			<div class="sign-in-people">
				<button v-for="row in boot.sign_in" :key="row.name" class="option" @click="choose(row)"><span class="grow">{{ row.full_name }}<small>{{ row.role }}</small></span></button>
			</div>
		</template>
		<template v-else>
			<p>Hello {{ person.full_name }}, enter your PIN</p>
			<div class="pin-dots" :aria-label="`${code.length} of 4 digits`" role="img"><i v-for="n in 4" :key="n" :class="{ on: code.length >= n }"></i></div>
			<p class="bad pin-error" role="alert">{{ error }}</p>
			<div class="pin-pad">
				<button v-for="n in 9" :key="n" class="num" :disabled="busy" @click="press(n)">{{ n }}</button>
				<button class="num" aria-label="Choose another person" @click="person = null"><Icon name="back" /></button>
				<button class="num" :disabled="busy" @click="press(0)">0</button>
				<button class="num" aria-label="Delete the last digit" :disabled="busy" @click="code = code.slice(0, -1)"><Icon name="close" /></button>
			</div>
		</template>
		<a href="/login?redirect-to=/resto">Sign in with a password</a>
	</main>
</template>

<script>
import { boot, call } from "./store";

export default {
	data: () => ({ boot, person: null, code: "", error: "", busy: false }),
	created() {
		window.addEventListener("keydown", this.key);
	},
	beforeUnmount() {
		window.removeEventListener("keydown", this.key);
	},
	methods: {
		choose(row) {
			Object.assign(this, { person: row, code: "", error: "" });
		},
		key(event) {
			if (!this.person || event.ctrlKey || event.metaKey || event.altKey) return;
			if (/^[0-9]$/.test(event.key)) this.press(event.key);
			else if (event.key === "Backspace") this.code = this.code.slice(0, -1);
			else if (event.key === "Escape") this.person = null;
		},
		press(digit) {
			if (this.busy || this.code.length >= 4) return;
			this.error = "";
			this.code += digit;
			if (this.code.length === 4) this.send();
		},
		async send() {
			this.busy = true;
			try {
				const result = await call("pin.sign_in", { user: this.person.name, code: this.code });
				if (result.ok) return location.replace("/resto");
				this.error = result.message;
			} catch (error) {
				this.error = error.message;
			}
			this.code = "";
			this.busy = false;
		},
	},
};
</script>
