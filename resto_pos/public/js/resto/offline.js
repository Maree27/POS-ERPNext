/* Orders and payments taken without a connection.

Each one is kept on the device as its own entry and sent in order once the server answers again.
Ids made here travel with them, so sending twice never doubles an order or a payment. */

import { reactive, watch } from "vue";
import { boot, call, can, forgetAnswers, loadMenu, read, state, toast, uid, write } from "./store";

const PREFIX = "resto:out:";
const MAP_DAYS = 7;

export const outbox = reactive({ rows: [] });

function refresh() {
	outbox.rows = Object.keys(localStorage)
		.filter((key) => key.startsWith(PREFIX))
		.sort()
		.map((key) => ({ ...read(key.slice(6)), key: key.slice(6) }))
		.filter((row) => row.kind);
	return outbox.rows;
}

const mine = (row) => row.user === boot.user.name;
/** What an entry belongs to: the name of a server order, or the id of one made here. */
const belongsTo = (row) => row.args.order || row.args.client_id || row.args.details.client_id;

/** Keep one piece of work. Returns false when the device has no room, so nothing is lost silently. */
function keep(kind, args, shown = {}) {
	const at = Date.now();
	const row = { kind, args, shown, at, user: boot.user.name };
	const last = outbox.rows.at(-1)?.key || "";
	let key = `out:${at}-${uid()}`;
	if (key <= last) key = `out:${Number(last.slice(4).split("-")[0]) + 1}-${uid()}`;
	if (!write(key, row) || !read(key)) {
		toast("This device has no room to save the order. Write it down and free some space.", "bad", 12000);
		return false;
	}
	refresh();
	if (state.online) setTimeout(flush);
	return true;
}

function nextRef() {
	let device = read("device");
	if (!device) write("device", (device = uid().slice(0, 3).toUpperCase()));
	const number = read("offline-number", 0) + 1;
	write("offline-number", number);
	return `${device}-${number}`;
}

// Taking orders

/** Add dishes to `order`, or start one from `details`. Returns the id to open next, or null. */
export function submitOffline({ order, details, reservation, lines, shown }) {
	if (!order) {
		const ref = nextRef();
		if (!keep("submit", { details, reservation, lines, ref }, { ref, details, lines: shown })) return null;
		return "local-" + details.client_id;
	}
	const target = order.local ? { client_id: order.client_id } : { order: order.name };
	const saved = keep("submit", { ...target, details: {}, lines, ref: order.offline_ref || "" }, { lines: shown });
	return saved ? order.name : null;
}

export function payOffline(order, payments) {
	const target = order.local ? { client_id: order.client_id } : { order: order.name };
	const saved = keep("pay", { ...target, payments: payments.map(({ mode, amount }) => ({ mode, amount, client_id: uid() })) }, { payments });
	// Guests who settle at the table have eaten.
	if (saved && order.order_type === "Dine In") finishOffline(order);
	return saved;
}

export function finishOffline(order) {
	return keep("finish", order.local ? { client_id: order.client_id } : { order: order.name });
}

// Showing them

function round(value) {
	return Math.round((value + Number.EPSILON) * 100) / 100;
}

/** The same sum as resto_pos.billing.totals on the server. */
export function totals(subtotal, order) {
	const onDishes = order.item_discount || 0;
	const wanted = order.discount_type === "Amount" ? order.discount_value || 0 : ((subtotal - onDishes) * (order.discount_value || 0)) / 100;
	const discount = round(Math.min(wanted + onDishes, subtotal));
	const after = round(subtotal - discount);
	const inclusive = boot.taxes.filter((tax) => tax.inclusive).reduce((sum, tax) => sum + tax.rate, 0);
	const net = after / (1 + inclusive / 100);
	const tax = round(boot.taxes.reduce((sum, row) => sum + (net * row.rate) / 100, 0));
	const extra = round(boot.taxes.filter((row) => !row.inclusive).reduce((sum, row) => sum + (net * row.rate) / 100, 0));
	const service = order.order_type === "Dine In" ? round((after * boot.service_charge_percent) / 100) : 0;
	const delivery = subtotal && order.order_type !== "Dine In" ? round(Number(order.delivery_charge) || 0) : 0;
	const exact = round(after + extra + service + delivery);
	const step = boot.round_total_to;
	const total = step > 0 ? round(Math.floor(exact / step + 0.5) * step) : exact;
	return { subtotal: round(subtotal), item_discount: onDishes, discount, service_charge: service, delivery_charge: delivery, tax, rounding: round(total - exact), total };
}

function shownLines(rows, status) {
	return rows
		.filter((row) => row.kind === "submit")
		.flatMap((row) => row.shown.lines)
		.map((line) => ({ ...line, name: line.client_id, amount: line.qty * line.rate, status, free: 0, paid: 0, parts: (line.parts || []).map((part) => ({ ...part, status })), waiting: true }));
}

function progress(rows) {
	const paid = rows.some((row) => row.kind === "pay");
	const done = rows.some((row) => row.kind === "finish");
	return { paid, done, status: done ? (paid ? "Completed" : "Served") : "In Kitchen" };
}

/** An order that only exists on this device, in the shape the server uses. */
export function localOrder(clientId) {
	const rows = outbox.rows.filter((row) => belongsTo(row) === clientId);
	const first = rows.find((row) => row.shown.details);
	if (!first) return null;
	const { details, ref } = first.shown;
	const { paid, done, status } = progress(rows);
	const items = shownLines(rows, done ? "Served" : "Sent");
	return {
		...details,
		name: "local-" + clientId,
		client_id: clientId,
		local: true,
		offline_ref: ref,
		token: ref,
		status,
		payment_status: paid ? "Paid" : "Unpaid",
		party: details.party || "A",
		captain: boot.user.full_name,
		open_seconds: 0,
		opened: first.at,
		totals: totals(items.reduce((sum, row) => sum + row.amount, 0), details),
		items,
		payments: rows.filter((row) => row.kind === "pay").flatMap((row) => row.shown.payments),
		tickets: [],
		usage: [],
	};
}

export function localOrders() {
	const ids = new Set(outbox.rows.filter((row) => row.shown.details).map(belongsTo));
	return [...ids].map(localOrder);
}

/** A server order with the dishes and payments still waiting on this device. */
export function withWaiting(order) {
	const rows = outbox.rows.filter((row) => row.args.order === order.name);
	if (!rows.length) return order;
	const { paid, done } = progress(rows);
	const added = shownLines(rows, done ? "Served" : "Sent");
	const subtotal = order.totals.subtotal + added.reduce((sum, row) => sum + row.amount, 0);
	const next = { ...order, items: [...order.items, ...added], totals: totals(subtotal, order), waiting: true };
	if (paid) Object.assign(next, { payment_status: "Paid", status: done ? "Completed" : order.status });
	return next;
}

/** The server name of an order that began on this device, once it was sent. */
export function sentName(clientId) {
	return read("map:" + clientId)?.name;
}

/** An order this device never opened: only what the floor plan or the list said about it. */
export function outline(name) {
	const kept = (method) => Object.keys(localStorage).filter((key) => key.startsWith(`resto:seen:${method}`)).map((key) => read(key.slice(6)).body);
	const onFloor = kept("floor.get_floor").flatMap((body) => body.tables.flatMap((table) => table.orders.map((row) => ({ ...row, table_no: table.name, order_type: "Dine In" }))));
	const row = [...onFloor, ...kept("orders.list_orders").flatMap((body) => body.orders)].find((other) => other.name === name);
	if (!row) return null;
	return { ...row, outline: true, items: [], tickets: [], usage: [], open_seconds: row.open_seconds || 0, totals: { subtotal: row.total, total: row.total } };
}

// Sending

async function send() {
	const held = new Set();
	let sent = 0;
	for (const row of refresh().filter(mine)) {
		const owner = belongsTo(row);
		if (row.error || held.has(owner)) {
			held.add(owner);
			continue;
		}
		try {
			const result = await call("offline." + row.kind, { ...row.args, age: Math.max(0, Math.round((Date.now() - row.at) / 1000)) });
			if (!row.args.order) write("map:" + owner, { name: result.name, at: Date.now() });
			localStorage.removeItem("resto:" + row.key);
			sent++;
		} catch (error) {
			if (error.offline) break;
			const { key, ...rest } = row;
			write(key, { ...rest, error: error.message });
			held.add(owner);
		}
	}
	refresh();
	if (sent && !outbox.rows.length) toast("Back online. Everything was sent to the server.", "good");
	return sent;
}

let running = null;
const afterSend = new Set();

export function onSent(fn) {
	afterSend.add(fn);
	return () => afterSend.delete(fn);
}

export function flush() {
	if (!running && outbox.rows.some(mine)) {
		// Two tabs of the same device take turns.
		const turn = navigator.locks ? navigator.locks.request("resto-send", send) : send();
		running = turn.then((sent) => sent && afterSend.forEach((fn) => fn())).finally(() => (running = null));
	}
	return running;
}

export function retry(row) {
	const { key, error, ...rest } = row;
	write(key, rest);
	refresh();
	return flush();
}

/** Drop an entry and what came after it for the same order. */
export function discard(row) {
	outbox.rows.filter((other) => belongsTo(other) === belongsTo(row) && other.key >= row.key).forEach((other) => localStorage.removeItem("resto:" + other.key));
	refresh();
}

// Opening without a connection

async function startWorker() {
	if (!navigator.serviceWorker) return;
	await navigator.serviceWorker.register("/api/method/resto_pos.api.offline.worker", { scope: "/resto" });
	const { active } = await navigator.serviceWorker.ready;
	const files = [...document.querySelectorAll("link[href^='/assets'], script[src^='/assets']")].map((node) => node.getAttribute("href") || node.getAttribute("src"));
	const loaded = performance.getEntriesByType("resource").map((entry) => new URL(entry.name)).filter((url) => url.origin === location.origin && url.pathname.startsWith("/assets/")).map((url) => url.pathname + url.search);
	active.postMessage({ type: "keep", urls: [...new Set([...files, ...loaded, ...FONTS])] });
	state.worker = true;
}

const FONTS = ["/assets/resto_pos/fonts/figtree-latin-wght-normal.woff2"];

export function startOffline() {
	// A shared tablet must not show one person what another person saw.
	if (read("last-user") !== boot.user.name) forgetAnswers();
	write("last-user", boot.user.name);
	Object.keys(localStorage)
		.filter((key) => key.startsWith("resto:map:") && read(key.slice(6)).at < Date.now() - MAP_DAYS * 86400000)
		.forEach((key) => localStorage.removeItem(key));
	refresh();
	window.addEventListener("storage", (event) => event.key?.startsWith(PREFIX) && refresh());
	watch(() => state.online, (online) => online && flush());
	setInterval(() => state.online && flush(), 15000);
	flush();
	// The menu is needed to take orders offline, also on a device that has not opened an order yet.
	const later = () => {
		startWorker().catch(() => {});
		if (can("take_order")) loadMenu().catch(() => {});
	};
	if (document.readyState === "complete") later();
	else window.addEventListener("load", later);
}

/** Sign out. The next person gets the PIN screen on a device that is set up for it, or else the login page. */
export async function signOut() {
	if (!state.online) return toast("Sign out when you are back online.", "bad");
	forgetDevice();
	await fetch("/api/method/logout", { method: "POST", headers: { "X-Frappe-CSRF-Token": window.csrf_token } }).catch(() => {});
	location.href = "/resto";
}

export function forgetDevice() {
	forgetAnswers();
	navigator.serviceWorker?.controller?.postMessage({ type: "forget" });
}
