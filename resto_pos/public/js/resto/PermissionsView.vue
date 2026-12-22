<template>
	<div class="page">
		<header class="bar">
			<button class="icon-btn" aria-label="Back to settings" @click="go('settings')"><Icon name="back" /></button>
			<h1>Permissions</h1>
			<div class="spacer"></div>
			<button class="btn" @click="reset">{{ sure ? "Tap again to reset" : "Reset to standard" }}</button>
		</header>
		<p class="hint">Tick what each role may do. The server checks every action, so this holds on every device. System Managers can do everything.</p>
		<div v-if="!data" class="skeleton-grid"><i v-for="n in 6" :key="n"></i></div>
		<div v-if="data" class="seg one-role">
			<button v-for="role in data.roles" :key="role" :class="{ on: shown === role }" @click="shown = role">{{ role.replace("Resto ", "") }}</button>
		</div>
		<div v-if="data" class="table-wrap">
			<table class="data rights">
				<thead><tr><th>Permission</th><th v-for="role in data.roles" :key="role" :class="{ other: shown !== role }">{{ role.replace("Resto ", "") }}</th></tr></thead>
				<tbody v-for="group in data.groups" :key="group.label">
					<tr class="group"><th :colspan="data.roles.length + 1">{{ group.label }}</th></tr>
					<tr v-for="row in group.rows" :key="row.capability">
						<td>{{ row.label }}</td>
						<td v-for="role in data.roles" :key="role" :class="{ other: shown !== role }">
							<button class="tick" role="checkbox" :aria-checked="row.roles.includes(role)" :aria-label="`${role.replace('Resto ', '')}: ${row.label}`" :disabled="row.locked.includes(role)" @click="flip(row, role)"><Icon v-if="row.roles.includes(role)" name="check" /></button>
						</td>
					</tr>
				</tbody>
			</table>
		</div>
	</div>
</template>

<script>
import { attempt, go } from "./store";

export default {
	data: () => ({ data: null, sure: false, shown: "Resto Captain" }),
	created() {
		this.load();
	},
	methods: {
		go,
		async load() {
			this.data = (await attempt("staff.get_permissions")) || this.data;
		},
		async flip(row, role) {
			const allowed = !row.roles.includes(role);
			row.roles = allowed ? [...row.roles, role] : row.roles.filter((other) => other !== role);
			if ((await attempt("staff.set_permission", { capability: row.capability, role, allowed: allowed ? 1 : 0 })) === undefined) this.load();
		},
		async reset() {
			if (!this.sure) return (this.sure = true);
			this.sure = false;
			await attempt("staff.reset_permissions", {}, "Standard permissions are back");
			this.load();
		},
	},
};
</script>
