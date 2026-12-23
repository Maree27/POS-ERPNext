<template>
	<div class="page">
		<header class="bar">
			<button class="icon-btn" aria-label="Back to settings" @click="go('settings')"><Icon name="back" /></button>
			<h1>Upload menu</h1>
			<div class="spacer"></div>
			<button v-if="found || done" class="btn" @click="clear"><Icon name="back" />Another file</button>
		</header>

		<div v-if="job && (job.status === 'queued' || job.status === 'running')" class="empty" role="status">
			<h2>{{ job.total ? `Saving ${job.done} of ${job.total}` : "Starting" }}</h2>
			<progress :max="job.total || 1" :value="job.done || 0"></progress>
			<p>{{ slow ? "This is waiting for a free background worker on the server." : "You can leave this screen. The upload goes on." }}</p>
		</div>

		<div v-else-if="done" class="panels">
			<section class="panel">
				<h2>{{ done.failed.length ? "Saved, but some rows were refused" : "Your menu is saved" }}</h2>
				<p>{{ done.saved === 1 ? "1 change was" : `${done.saved} changes were` }} saved. The order screens show the new menu now.</p>
				<div class="foot-actions"><a class="btn" href="/desk/item" target="_blank" rel="noopener">See the Items</a><button class="btn primary" @click="go('floor')">Go to the tables</button></div>
			</section>
			<section v-if="done.failed.length" class="panel"><h2>Refused rows</h2><p v-for="(row, index) in done.failed" :key="index" class="bad">{{ where(row) }}: {{ row.text }}</p></section>
		</div>

		<template v-else-if="found">
			<p v-if="found.problems.length" class="call-out red"><span><b>{{ found.problems.length === 1 ? "1 row needs" : `${found.problems.length} points need` }} your attention.</b> Nothing is saved yet. Correct the file, save it, and choose it again.</span></p>
			<p v-for="note in found.notes" :key="note" class="call-out">{{ note }}</p>
			<div v-if="found.problems.length" class="table-wrap">
				<table class="data"><thead><tr><th>Where</th><th>What to correct</th></tr></thead><tbody><tr v-for="(row, index) in found.problems" :key="index"><td>{{ where(row) }}</td><td>{{ row.text }}</td></tr></tbody></table>
			</div>
			<div class="filters">
				<div class="pills"><span class="pill Ready">{{ found.counts.New }} new</span><span class="pill Preparing">{{ found.counts.Update }} changed</span><span class="pill">{{ found.counts.Same }} the same</span></div>
				<div class="spacer"></div>
				<button v-if="found.problems.length" class="btn primary" @click="$refs.file.click()">Choose the corrected file</button>
				<button v-else class="btn primary" :disabled="busy || !changes" @click="save">{{ changes ? `Save ${changes} ${changes === 1 ? "change" : "changes"}` : "Nothing to save" }}</button>
			</div>
			<div class="table-wrap">
				<table class="data">
					<thead><tr><th>Name</th><th>Item Group</th><th class="r">Price</th><th>Status</th><th>What changes</th></tr></thead>
					<tbody>
						<tr v-for="row in found.rows" :key="row.sheet + row.row">
							<td><b>{{ row.name }}</b><small v-if="row.sheet !== 'Menu'" class="muted">&nbsp; {{ row.sheet === "Combos" ? "Combo" : "Add-on group" }}</small></td>
							<td>{{ row.group }}</td>
							<td class="r">{{ typeof row.price === "number" ? $money(row.price) : "" }}</td>
							<td><span class="pill" :class="{ New: 'Ready', Update: 'Preparing' }[row.action]">{{ { New: "New", Update: "Changed", Same: "Same" }[row.action] }}</span></td>
							<td>{{ row.changes }}</td>
						</tr>
					</tbody>
				</table>
			</div>
			<p v-if="found.hidden" class="hint">{{ found.hidden }} more rows are not listed here.</p>
		</template>

		<div v-else class="panels">
			<p v-if="job && job.status === 'failed'" class="call-out red">The last upload stopped: {{ job.error }}</p>
			<section class="panel">
				<h2>1. Get the file</h2>
				<div class="menu-list">
					<a v-for="row in FILES" :key="row.what" :href="`/api/method/resto_pos.api.menu_file.download?what=${row.what}`" download><Icon :name="row.icon" /><span class="grow"><b>{{ row.label }}</b><small>{{ row.hint }}</small></span></a>
				</div>
			</section>
			<section class="panel">
				<h2>2. Fill it</h2>
				<p>One row is one dish. The file has a sheet for the <b>Menu</b>, one for <b>Add-ons</b> and one for <b>Combos</b>.</p>
				<p class="muted">Dishes become ERPNext Items with a selling price. A dish you already have is updated, never doubled. Uploading never deletes a dish.</p>
			</section>
			<section class="panel" @dragover.prevent @drop.prevent="take($event.dataTransfer.files[0])">
				<h2>3. Upload it</h2>
				<p>You see every change first. Nothing is saved until you say so.</p>
				<button class="btn primary wide" :disabled="busy" @click="$refs.file.click()">{{ busy ? "Reading the file" : "Choose the Excel file" }}</button>
			</section>
		</div>
		<input ref="file" type="file" accept=".xlsx" hidden @change="take($event.target.files[0])" />
	</div>
</template>

<script>
import { attempt, go, toast } from "./store";

const FILES = [
	{ what: "empty", icon: "plus", label: "Empty file", hint: "With headings and drop-down lists" },
	{ what: "example", icon: "note", label: "Filled example", hint: "A fine dining menu, to see how it works" },
	{ what: "current", icon: "orders", label: "Your menu of today", hint: "To change prices or names in Excel" },
];
const MAX_MB = 5;

export default {
	data: () => ({ FILES, content: null, found: null, busy: false, job: null, done: null, waited: 0 }),
	computed: {
		changes() {
			return this.found.counts.New + this.found.counts.Update;
		},
		slow() {
			return this.job.status === "queued" && this.waited > 20;
		},
	},
	created() {
		this.follow(true);
	},
	beforeUnmount() {
		clearTimeout(this.timer);
	},
	methods: {
		go,
		where(row) {
			return row.row ? `${row.sheet}, row ${row.row}` : row.sheet;
		},
		clear() {
			Object.assign(this, { content: null, found: null, done: null, job: null });
		},
		async take(file) {
			this.$refs.file.value = "";
			if (!file) return;
			if (!/\.xlsx$/i.test(file.name)) return toast("Choose an Excel file that ends with .xlsx", "bad", 6000);
			if (file.size > MAX_MB * 1024 * 1024) return toast(`The file is larger than ${MAX_MB} MB.`, "bad", 6000);
			this.busy = true;
			const content = await new Promise((resolve) => {
				const reader = new FileReader();
				reader.onload = () => resolve(reader.result);
				reader.onerror = () => resolve(null);
				reader.readAsDataURL(file);
			});
			const found = content && (await attempt("menu_file.check", { content }));
			this.busy = false;
			if (!content) return toast("The file could not be read. Close it in Excel and choose it again.", "bad", 6000);
			if (found) Object.assign(this, { content, found });
		},
		async save() {
			this.busy = true;
			const job = await attempt("menu_file.start", { content: this.content });
			this.busy = false;
			if (!job) return;
			Object.assign(this, { found: null, content: null, job, waited: 0 });
			this.timer = setTimeout(() => this.follow(), 800);
		},
		async follow(first = false) {
			const job = await attempt("menu_file.progress");
			if (first && job && job.status === "done") return; // an earlier upload
			if (job) this.job = job;
			if (job?.status === "done") return (this.done = job.result);
			if (!this.job || !["queued", "running"].includes(this.job.status)) return;
			this.waited += 1.5;
			this.timer = setTimeout(() => this.follow(), 1500);
		},
	},
};
</script>
