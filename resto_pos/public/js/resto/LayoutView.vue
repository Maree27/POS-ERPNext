<template>
	<div class="page">
		<header class="bar">
			<button class="icon-btn" aria-label="Back" @click="go('settings')"><Icon name="back" /></button>
			<h1>Floor plan</h1>
			<div class="tabs" role="tablist">
				<button v-for="name in floors" :key="name" role="tab" :aria-selected="floor === name" :class="{ on: floor === name }" @click="((floor = name), (picked = null))">{{ name }}</button>
				<button @click="addingFloor = ''"><Icon name="plus" />Floor</button>
			</div>
			<div class="spacer"></div>
			<button class="btn primary" :disabled="!dirty || busy" @click="save">{{ dirty ? "Save plan" : "Saved" }}</button>
		</header>
		<div v-if="floor" class="layout-tools">
			<span>Add a table</span>
			<button v-for="shape in ['Round', 'Square', 'Rectangle']" :key="shape" class="btn" @click="add(shape)">{{ shape }}</button>
		</div>
		<div v-if="!floor" class="empty"><h2>Start with a floor</h2><p>Add a floor such as Main Hall or Rooftop, then place its tables.</p><button class="btn primary" @click="addingFloor = ''">Add floor</button></div>
		<div v-else class="plan editor">
			<div class="plan-inner" :style="{ width: size.w + 'px', height: size.h + 'px' }" @click.self="picked = null">
				<button
					v-for="table in visible"
					:key="table.key"
					class="table-btn"
					:class="{ on: picked === table.key }"
					:style="{ left: table.pos_x - 16 + 'px', top: table.pos_y - 16 + 'px', width: table.width + 32 + 'px' }"
					:aria-label="`Table ${table.name}. Arrow keys move it.`"
					@pointerdown="grab($event, table)"
					@pointermove="drag"
					@pointerup="held = null"
					@pointercancel="held = null"
					@keydown="nudge($event, table)"
					@focus="picked = table.key"
				>
					<TableShape v-bind="{ shape: table.shape, seats: table.seats, width: table.width, height: table.height }"><strong>{{ table.name }}</strong><span class="tbl-meta">{{ table.seats }} seats</span></TableShape>
				</button>
			</div>
		</div>

		<div v-if="current" class="inspector">
			<label>Name<input v-model.trim="current.name" :disabled="!current.is_new" maxlength="20" @input="touch(current)" /></label>
			<label>Seats<input v-model.number="current.seats" type="number" min="1" max="60" @input="touch(current)" /></label>
			<label>Shape<select v-model="current.shape" @change="reshape(current)"><option>Round</option><option>Square</option><option>Rectangle</option></select></label>
			<label>Width<input v-model.number="current.width" type="range" min="70" max="360" step="10" @input="resize(current, 'width')" /></label>
			<label>Height<input v-model.number="current.height" type="range" min="70" max="360" step="10" @input="resize(current, 'height')" /></label>
			<button class="btn danger" @click="remove(current)"><Icon name="trash" />Remove</button>
		</div>

		<Sheet v-if="addingFloor !== null" title="New floor" @close="addingFloor = null">
			<label>Name<input v-model.trim="addingFloor" placeholder="Rooftop" @keyup.enter="addFloor" /></label>
			<template #actions><button class="btn primary wide" :disabled="!addingFloor" @click="addFloor">Add floor</button></template>
		</Sheet>
	</div>
</template>

<script>
import { attempt, boot, call, go, toast, uid } from "./store";
import TableShape from "./TableShape.vue";

const GRID = 10;
const SIZES = { Round: [100, 100], Square: [104, 104], Rectangle: [184, 100] };
const snap = (value) => Math.max(20, Math.round(value / GRID) * GRID);

export default {
	components: { TableShape },
	data: () => ({ floors: boot.floors, floor: boot.floors[0], tables: [], removed: [], picked: null, held: null, dirty: false, busy: false, addingFloor: null }),
	computed: {
		visible() {
			return this.tables.filter((row) => row.floor === this.floor);
		},
		current() {
			return this.tables.find((row) => row.key === this.picked);
		},
		size() {
			return {
				w: Math.max(860, ...this.visible.map((row) => row.pos_x + row.width + 80)),
				h: Math.max(560, ...this.visible.map((row) => row.pos_y + row.height + 80)),
			};
		},
	},
	created() {
		this.load();
	},
	methods: {
		go,
		async load() {
			try {
				const { tables } = await call("floor.get_floor");
				this.tables = tables.map((row) => ({ key: row.name, name: row.name, floor: row.floor, shape: row.shape, seats: row.seats, pos_x: row.pos_x, pos_y: row.pos_y, width: row.width, height: row.height }));
				Object.assign(this, { removed: [], dirty: false });
			} catch (error) {
				toast(error.message, "bad");
			}
		},
		touch(table) {
			table.changed = true;
			this.dirty = true;
		},
		add(shape) {
			const names = new Set(this.tables.map((row) => row.name));
			let number = this.tables.length + 1;
			while (names.has(`T${number}`)) number++;
			const [width, height] = SIZES[shape];
			const table = { key: uid(), name: `T${number}`, is_new: true, floor: this.floor, shape, seats: shape === "Rectangle" ? 6 : 4, ...this.gap(width, height), width, height };
			this.tables.push(table);
			this.picked = table.key;
			this.touch(this.current);
		},
		/** First open spot on the floor, so a new table never lands on another one. */
		gap(width, height) {
			const clear = (x, y) => this.visible.every((row) => x + width + 40 <= row.pos_x || row.pos_x + row.width + 40 <= x || y + height + 40 <= row.pos_y || row.pos_y + row.height + 40 <= y);
			for (let y = 60; ; y += 40) for (let x = 60; x + width <= 800; x += 40) if (clear(x, y)) return { pos_x: x, pos_y: y };
		},
		grab(event, table) {
			this.picked = table.key;
			event.currentTarget.setPointerCapture(event.pointerId);
			this.held = { table, x: event.clientX - table.pos_x, y: event.clientY - table.pos_y };
		},
		drag(event) {
			if (!this.held) return;
			const { table, x, y } = this.held;
			const next = [snap(event.clientX - x), snap(event.clientY - y)];
			if (next[0] !== table.pos_x || next[1] !== table.pos_y) {
				[table.pos_x, table.pos_y] = next;
				this.touch(table);
			}
		},
		nudge(event, table) {
			const move = { ArrowLeft: [-GRID, 0], ArrowRight: [GRID, 0], ArrowUp: [0, -GRID], ArrowDown: [0, GRID] }[event.key];
			if (!move) return;
			event.preventDefault();
			table.pos_x = snap(table.pos_x + move[0]);
			table.pos_y = snap(table.pos_y + move[1]);
			this.touch(table);
		},
		reshape(table) {
			[table.width, table.height] = SIZES[table.shape];
			this.touch(table);
		},
		resize(table, side) {
			if (table.shape !== "Rectangle") table.width = table.height = table[side];
			this.touch(table);
		},
		remove(table) {
			if (!table.is_new) this.removed.push(table.name);
			this.tables = this.tables.filter((row) => row !== table);
			this.picked = null;
			this.dirty = true;
		},
		async save() {
			const names = this.tables.map((row) => row.name);
			if (names.some((name, index) => !name || names.indexOf(name) !== index)) return toast("Every table needs its own name.", "bad");
			this.busy = true;
			const done = await attempt("floor.save_layout", { tables: this.tables.filter((row) => row.changed), removed: this.removed }, "Floor plan saved");
			this.busy = false;
			if (done !== undefined) this.load();
		},
		async addFloor() {
			const name = await attempt("floor.add_floor", { name: this.addingFloor });
			if (!name) return;
			boot.floors.push(name);
			this.floors = [...boot.floors];
			this.floor = name;
			this.addingFloor = null;
		},
	},
};
</script>
