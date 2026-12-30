<template>
	<div class="page">
		<header class="bar">
			<button class="icon-btn" aria-label="Back to settings" @click="go('settings')"><Icon name="back" /></button>
			<h1>Staff</h1>
			<div class="spacer"></div>
			<label class="search"><Icon name="search" /><span class="sr">Find a user</span><input v-model="search" type="search" placeholder="Find any ERPNext user" @input="later" /></label>
			<button class="btn primary" @click="adding = { full_name: '', email: '', password: '', roles: [] }"><Icon name="plus" />Add staff</button>
		</header>
		<div v-if="!staff" class="skeleton-grid"><i v-for="n in 4" :key="n"></i></div>
		<div v-else-if="!staff.length" class="empty"><h2>{{ search ? "No user matches" : "No staff yet" }}</h2><p>{{ search ? "Check the name or email." : "Add your first captain or cashier." }}</p></div>
		<div v-else class="menu-list boxed">
			<button v-for="row in staff" :key="row.name" @click="edit(row)">
				<span class="grow"><b>{{ row.full_name }}</b><small>{{ row.name }}{{ row.enabled ? "" : ", account is switched off" }}</small></span>
				<span class="pills"><span v-for="role in row.roles" :key="role" class="pill Open">{{ short(role) }}</span><span v-if="row.has_pin" class="pill">PIN</span><span v-if="row.locked" class="pill">System Manager</span><span v-if="row.left_out" class="pill Unpaid">Not on POS Profile</span><span v-if="!row.roles.length && !row.locked" class="muted">No restaurant role</span></span>
			</button>
		</div>

		<Sheet v-if="picked" :title="picked.full_name" :subtitle="picked.name" @close="picked = null">
			<p v-if="picked.locked" class="hint">System Managers can do everything. Change this account in ERPNext.</p>
			<template v-else>
				<p v-if="picked.left_out" class="call-out">The POS Profile lists who may use the POS, and this person is not on it. Saving a role adds them.</p>
				<RolePicker v-model="roles" />
			</template>
			<template v-if="!picked.locked && picked.roles.length && picked.enabled">
				<h3>PIN for the POS</h3>
				<p class="hint">{{ picked.has_pin ? "This person has a PIN. Enter a new one to change it, also after too many wrong tries." : "4 digits, to sign in on devices that are set up for it in Settings." }}</p>
				<form class="inline-form" @submit.prevent="savePin"><label>{{ picked.has_pin ? "New PIN" : "PIN" }}<input v-model="code" type="password" inputmode="numeric" maxlength="4" pattern="[0-9]{4}" autocomplete="off" /></label><button class="btn" :disabled="busy || !/^[0-9]{4}$/.test(code)">Save PIN</button><button v-if="picked.has_pin" type="button" class="btn danger" :disabled="busy" @click="run('pin.remove_pin', { user: picked.name }, 'PIN removed')">Remove</button></form>
			</template>
			<template v-if="!picked.locked" #actions><button class="btn primary wide" :disabled="busy" @click="save">Save roles</button></template>
		</Sheet>
		<Sheet v-if="adding" title="Add staff" subtitle="They sign in with this email and password." @close="adding = null">
			<div class="form">
				<label>Name<input v-model="adding.full_name" autocomplete="off" /></label>
				<label>Email<input v-model="adding.email" type="email" autocomplete="off" /></label>
				<label>Password<input v-model="adding.password" type="password" autocomplete="new-password" /></label>
			</div>
			<RolePicker v-model="adding.roles" />
			<template #actions><button class="btn primary wide" :disabled="busy || !adding.full_name.trim() || !adding.email || !adding.password || !adding.roles.length" @click="add">Add staff</button></template>
		</Sheet>
	</div>
</template>

<script>
import { attempt, go } from "./store";
import RolePicker from "./RolePicker.vue";

export default {
	components: { RolePicker },
	data: () => ({ staff: null, search: "", picked: null, roles: [], code: "", adding: null, busy: false }),
	created() {
		this.load();
	},
	beforeUnmount() {
		clearTimeout(this.timer);
	},
	methods: {
		go,
		short(role) {
			return role.replace("Resto ", "");
		},
		later() {
			clearTimeout(this.timer);
			this.timer = setTimeout(this.load, 300);
		},
		async load() {
			this.staff = (await attempt("staff.get_staff", { search: this.search })) || this.staff || [];
		},
		edit(row) {
			this.picked = row;
			this.roles = [...row.roles];
			this.code = "";
		},
		async run(method, args, success) {
			this.busy = true;
			const result = await attempt(method, args, success);
			this.busy = false;
			if (result === undefined) return;
			this.picked = this.adding = null;
			this.load();
		},
		save() {
			this.run("staff.set_roles", { user: this.picked.name, roles: this.roles }, "Roles saved. They count from the next time this person opens the POS.");
		},
		savePin() {
			this.run("pin.set_pin", { user: this.picked.name, code: this.code }, `${this.picked.full_name} can sign in with this PIN`);
		},
		add() {
			this.run("staff.add_staff", this.adding, `${this.adding.full_name} can sign in now`);
		},
	},
};
</script>
