import { reactive, ref } from "vue";
import { io } from "socket.io-client";
import { chime, notifyOutside } from "./alerts";

export const boot = window.resto_boot || {};
export const now = ref(Date.now());
setInterval(() => (now.value = Date.now()), 1000);

export const state = reactive({
	route: parseRoute(),
	menu: null,
	toasts: [],
	online: navigator.onLine,
	live: false,
	kept: null, // kitchen tickets of an order that was just saved on this device
	worker: false, // the page can open without a connection
	theme: read("theme") || "light",
	shiftOpen: !!boot.shift_open,
	rejected: 0, // open orders with a kitchen note that nobody confirmed
	draft: null, // what a new order is for, before its first dish is sent
});

// Small helpers

export function can(capability) {
	return (boot.capabilities || []).includes(capability);
}

export function uid() {
	const bytes = crypto.getRandomValues(new Uint8Array(12));
	return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

export function read(key, fallback = null) {
	try {
		return JSON.parse(localStorage.getItem("resto:" + key)) ?? fallback;
	} catch {
		return fallback;
	}
}

export function write(key, value) {
	try {
		if (value === null) localStorage.removeItem("resto:" + key);
		else localStorage.setItem("resto:" + key, JSON.stringify(value));
		return true;
	} catch {
		// Private windows may refuse storage. The app still works online without it.
		return false;
	}
}

export function qty(value) {
	return Number(value || 0).toLocaleString(undefined, { maximumFractionDigits: 3 });
}

export function money(value, plain = false) {
	const number = Number(value || 0);
	const text = Math.abs(number).toLocaleString(undefined, {
		minimumFractionDigits: number % 1 ? 2 : 0,
		maximumFractionDigits: 2,
	});
	const sign = number < 0 ? "−" : "";
	if (plain) return sign + text;
	const { symbol = "", on_right } = boot.currency || {};
	return on_right ? `${sign}${text} ${symbol}` : `${sign}${symbol}${symbol.length > 1 ? " " : ""}${text}`;
}

/** Seconds as m:ss, or h:mm once past an hour. */
export function clock(seconds) {
	const total = Math.max(0, Math.floor(seconds || 0));
	const h = Math.floor(total / 3600);
	const m = Math.floor((total % 3600) / 60);
	if (h) return `${h}h ${String(m).padStart(2, "0")}m`;
	return `${m}:${String(total % 60).padStart(2, "0")}`;
}

/** The trading day as YYYY-MM-DD. After midnight it can still be the day before. */
export function tradingDay(daysAgo = 0) {
	return isoDate(new Date(Date.now() - daysAgo * 86400000 - (boot.day_ends_at || 0) * 3600000));
}

/** Local date as YYYY-MM-DD. */
export function isoDate(date = new Date()) {
	const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
	return local.toISOString().slice(0, 10);
}

/** Green until `warn` seconds, then yellow, and red from `late`. The server sends both with every ticket. */
export function heat(seconds, { warn, late }) {
	return seconds >= late ? "red" : seconds >= warn ? "yellow" : "green";
}

/** The cooking order that is nearest to being late: {wait, tone}, or null when nothing is cooking. */
export function mostUrgent(orders, loadedAt) {
	const waits = orders.filter((order) => order.cooking).map(({ cooking }) => ({ wait: ageing(cooking.seconds, loadedAt), ...cooking }));
	if (!waits.length) return null;
	const { wait, ...limits } = waits.reduce((worst, row) => (row.wait / row.late > worst.wait / worst.late ? row : worst));
	return { wait, tone: heat(wait, limits) };
}

/** A cooking time as text: 45 min, 2 h, 1 h 30 min. */
export function span(seconds) {
	const total = Math.round(seconds / 60);
	return [total >= 60 && `${Math.floor(total / 60)} h`, total % 60 && `${total % 60} min`].filter(Boolean).join(" ");
}

/** Seconds the server reported when `loadedAt` was taken, plus the time since. */
export function ageing(seconds, loadedAt) {
	return seconds + Math.max(0, (now.value - loadedAt) / 1000);
}

// Toasts

/** `more` can hold `open`, an order that a tap goes to, and for food alerts `ready`, the order, and the `keys` of its tickets. */
export function toast(text, tone = "info", ms = 3800, more = {}) {
	const id = uid();
	const alerts = state.toasts.filter((row) => row.ready || row.rejected);
	const others = state.toasts.filter((row) => !row.ready && !row.rejected);
	// Food that is waiting stays on the screen when other messages come in.
	state.toasts = [...alerts.slice(-4), ...others.slice(-2), { id, text, tone, ...more }];
	setTimeout(() => dismiss(id), ms);
}

export function tapToast(row) {
	dismiss(row.id);
	if (row.keys) write("closed-ready", [...read("closed-ready", []), ...row.keys].slice(-200));
	if (row.rejected) write("closed-rejected", [...read("closed-rejected", []), row.rejected].slice(-100));
	if (row.open) go("order", row.open);
}

export function dismiss(id) {
	state.toasts = state.toasts.filter((row) => row.id !== id);
}

// Server calls

function serverMessage(body) {
	try {
		const list = JSON.parse(body._server_messages || "[]").map((row) => JSON.parse(row));
		const text = list.map((row) => row.message).join(" ");
		if (text) return new DOMParser().parseFromString(text, "text/html").body.textContent;
	} catch {
		// fall through to the general message
	}
	return "";
}

// The last answer to these is kept, so the screens still open without a connection.
const KEEP = new Set(["boot.get_menu", "floor.get_floor", "kitchen.get_board", "orders.get_order", "orders.list_orders", "reservations.get_book", "shifts.get_shifts"]);
const KEEP_ORDERS = 60;
const loadedTimes = new WeakMap();

function keepAnswer(method, args, body) {
	if (method === "orders.list_orders" && (args.state !== "open" || args.search || args.start)) return;
	const key = `seen:${method}:${JSON.stringify(args)}`;
	write(key, { at: Date.now(), body });
	if (method !== "orders.get_order") return;
	const recent = [key, ...read("seen-orders", []).filter((other) => other !== key)];
	recent.splice(KEEP_ORDERS).forEach((old) => write(old, null));
	write("seen-orders", recent);
}

function keptAnswer(method, args) {
	const kept = read(`seen:${method}:${JSON.stringify(args)}`);
	if (kept?.body) loadedTimes.set(kept.body, kept.at);
	return kept?.body;
}

/** When the server gave this answer. Timers count from here, also for an answer that was kept. */
export function answeredAt(answer) {
	return loadedTimes.get(answer) || Date.now();
}

export function forgetAnswers() {
	Object.keys(localStorage)
		.filter((key) => key.startsWith("resto:seen"))
		.forEach((key) => localStorage.removeItem(key));
}

/** Call resto_pos.api.<method>. Rejects with an Error whose message is fit to show. */
export async function call(method, args = {}) {
	try {
		const body = await request(method, args);
		if (KEEP.has(method)) keepAnswer(method, args, body);
		return body;
	} catch (error) {
		if (error.offline || error.failed) behind = true;
		const kept = error.offline && KEEP.has(method) && keptAnswer(method, args);
		if (kept) return kept;
		throw error;
	}
}

async function request(method, args) {
	let response;
	try {
		response = await fetch(`/api/method/resto_pos.api.${method}`, {
			method: "POST",
			headers: {
				"Content-Type": "application/json",
				Accept: "application/json",
				"X-Frappe-CSRF-Token": window.csrf_token,
			},
			body: JSON.stringify(args),
			signal: AbortSignal.timeout(state.online ? 20000 : 5000),
		});
		if (response.status >= 502 && response.status <= 504) throw new Error("The server is not reachable");
	} catch {
		state.online = false;
		const error = new Error("No connection. This needs the server: try again when you are back online.");
		error.offline = true;
		throw error;
	}
	state.online = true;
	const body = await response.json().catch(() => ({}));
	if (response.ok) return body.message;
	if (response.status === 401 || body.session_expired || body.exc_type === "CSRFTokenError" || otherLogin()) openAgain();
	const error = new Error(
		serverMessage(body) ||
			(response.status === 403 ? "Your role does not allow this." : "Something went wrong. Please try again.")
	);
	error.failed = response.status >= 500 || response.status === 429;
	throw error;
}

function openAgain() {
	if (otherLogin()) sessionStorage.setItem("resto:swapped", boot.user.full_name);
	// It asks for the PIN or the password when nobody is signed in.
	location.href = "/resto";
}

/** One browser holds one login. Signing in or out in another tab changes it for this tab too. */
function otherLogin() {
	const user = document.cookie.match(/(?:^|; )user_id=([^;]*)/)?.[1];
	return !!user && !!boot.user && decodeURIComponent(user) !== boot.user.name;
}

/** Like call, but shows the error and resolves to undefined. */
export async function attempt(method, args, success) {
	try {
		const result = await call(method, args);
		if (success) toast(success, "good");
		return result ?? null;
	} catch (error) {
		toast(error.message, "bad", 6000);
		return undefined;
	}
}

export async function loadMenu(force = false) {
	if (!state.menu || force) {
		state.menu = await call("boot.get_menu");
	}
	return state.menu;
}

// Navigation

function parseRoute() {
	const [view = "", id = ""] = location.pathname
		.replace(/^\/resto\/?/, "")
		.split("/")
		.map(decodeURIComponent);
	return { view, id };
}

export function go(view, id = "") {
	const path = "/resto/" + view + (id ? "/" + encodeURIComponent(id) : "");
	if (path !== location.pathname) history.pushState({}, "", path);
	state.route = parseRoute();
}

window.addEventListener("popstate", () => (state.route = parseRoute()));
window.addEventListener("online", () => (state.online = true));
window.addEventListener("offline", () => (state.online = false));

// Live updates: a socket shows changes at once, and a light check every few seconds catches all it missed.
// A socket can be connected and still bring nothing, so the check never stops.

const CHECK_EVERY = 4000;
const listeners = new Set();
// The page was made at this revision. A change since then is noticed by the first check.
let revision = boot.revision ?? null;
// Something could not be loaded, so the screens may show old data although the revision is known.
let behind = false;

/** Run `fn` when one of `kinds` changes. Bursts are folded into one call. Returns a stop function. */
export function onChange(kinds, fn, wait = 350) {
	let timer = null;
	const entry = {
		kinds,
		fire() {
			if (timer) return;
			timer = setTimeout(() => {
				timer = null;
				fn();
			}, wait);
		},
		stop() {
			clearTimeout(timer);
			listeners.delete(entry);
		},
	};
	listeners.add(entry);
	return entry.stop;
}

function announce(kind) {
	for (const entry of listeners) {
		if (!kind || entry.kinds.includes(kind)) entry.fire();
	}
}

function connect() {
	const port = boot.developer_mode || location.port ? `:${boot.socketio_port}` : "";
	const socket = io(`${location.protocol}//${location.hostname}${port}/${boot.site}`, {
		withCredentials: true,
		reconnectionDelayMax: 15000,
	});
	socket.on("connect", () => {
		state.live = true;
		socket.emit("doctype_subscribe", "Resto Order");
		announce();
	});
	socket.on("disconnect", () => (state.live = false));
	socket.on("connect_error", () => (state.live = false));
	socket.on("resto_update", (event) => {
		// A gap means that other news did not arrive.
		announce(revision !== null && event.revision > revision + 1 ? null : event.kind);
		revision = Math.max(revision ?? 0, event.revision);
		if (event.kind === "ready" && can("ready_alert")) pulse();
		if (event.kind === "rejected" && can("take_order")) pulse();
		if (event.kind === "menu") loadMenu(true).catch(() => {});
	});
}

const READY_STAYS = 15 * 60000;

/** Alerts for food that waits at the pass, one for each order. They go away by themselves once someone serves it. */
function showReady(tickets) {
	const seen = read("seen-ready", []);
	const closed = read("closed-ready", []);
	const orders = new Map();
	for (const row of tickets) {
		if (!closed.includes(row.key)) orders.set(row.order, [...(orders.get(row.order) || []), row]);
	}
	const shown = new Map(state.toasts.filter((row) => row.ready).map((row) => [row.ready, row]));
	for (const [order, row] of shown) if (!orders.has(order)) dismiss(row.id);
	for (const [order, rows] of orders) {
		const [row] = rows;
		const dishes = rows.reduce((sum, other) => sum + other.dishes, 0);
		const stations = [...new Set(rows.map((other) => other.station))].join(", ");
		const place = row.table_no ? `Table ${row.table_no}${row.party && row.party !== "A" ? ` / ${row.party}` : ""}` : `${row.order_type} #${row.token}`;
		const text = `${place}: ${dishes === 1 ? "1 dish" : `${dishes} dishes`} ready to ${row.table_no ? "serve" : "hand over"} (${stations})`;
		const before = shown.get(order);
		if (before?.text === text) continue;
		if (before) dismiss(before.id);
		// Also after the page was opened again, but without a second sound.
		toast(text, "good", READY_STAYS, { open: order, ready: order, keys: rows.map((other) => other.key) });
		if (document.hidden && rows.some((other) => !seen.includes(other.key)) && read("ready-outside", false)) notifyOutside("Food is ready", text, `/resto/order/${encodeURIComponent(order)}`).catch(() => {});
	}
	const fresh = tickets.filter((row) => !seen.includes(row.key));
	if (!fresh.length) return;
	write("seen-ready", [...seen, ...fresh.map((row) => row.key)].slice(-200));
	if (read("ready-sound", true)) chime([988, 1319, 1568]);
	navigator.vibrate?.([150, 80, 150]);
}

/** What the kitchen turned down and why. It stays until someone confirms on the order that the guest knows. */
function showRejected(orders) {
	state.rejected = orders.length;
	const seen = read("seen-rejected", []);
	const closed = read("closed-rejected", []);
	const wanted = new Map(orders.map((row) => [`${row.order} ${row.alert}`, row]));
	const shown = state.toasts.filter((row) => row.rejected);
	for (const row of shown) if (!wanted.has(row.rejected)) dismiss(row.id);
	for (const [key, row] of wanted) {
		if (closed.includes(key) || shown.some((other) => other.rejected === key)) continue;
		const place = row.table_no ? `Table ${row.table_no}${row.party && row.party !== "A" ? ` / ${row.party}` : ""}` : `${row.order_type} #${row.token}`;
		toast(`${place}: ${row.alert.split("\n").join(" ")}`, "bad", READY_STAYS, { open: row.order, rejected: key });
		// On a phone it would cover the screen. The number on Orders stays.
		if (window.innerWidth < 720) setTimeout(() => state.toasts.filter((other) => other.rejected === key).forEach((other) => tapToast({ ...other, open: null })), 20000);
	}
	const fresh = [...wanted.keys()].filter((key) => !seen.includes(key));
	if (!fresh.length) return;
	write("seen-rejected", [...seen, ...fresh].slice(-100));
	if (read("ready-sound", true)) chime([660, 494]);
	navigator.vibrate?.([200, 100, 200]);
}

let checking = false;

async function pulse() {
	if (checking) return;
	checking = true;
	const missed = behind;
	behind = false;
	try {
		const result = await call("boot.pulse");
		if (result.user !== boot.user.name) return openAgain();
		if (missed || (revision !== null && result.revision !== revision)) announce();
		revision = result.revision;
		state.shiftOpen = result.shift;
		showReady(result.ready || []);
		showRejected(result.rejected || []);
		if (state.menu && result.menu !== state.menu.revision) loadMenu(true).catch(() => {});
	} catch (error) {
		behind = true;
		// The check itself does not work, but the screens may still load.
		if (!error.offline) announce();
	} finally {
		checking = false;
	}
}

export function startLive() {
	connect();
	setInterval(pulse, CHECK_EVERY);
	document.addEventListener("visibilitychange", pulse);
	const before = sessionStorage.getItem("resto:swapped");
	sessionStorage.removeItem("resto:swapped");
	if (before && before !== boot.user.full_name) {
		toast(`This browser is now signed in as ${boot.user.full_name}, not ${before}. Each person needs their own browser, private window or Chrome profile.`, "bad", 20000);
	}
	navigator.serviceWorker?.addEventListener("message", (event) => {
		if (event.data?.type !== "open") return;
		history.pushState({}, "", event.data.path);
		state.route = parseRoute();
	});
	pulse();
}

/** The desk needs the server, so a click without a connection stays here. */
export function toDesk(event) {
	if (state.online) return;
	event.preventDefault();
	toast("The desk opens once you are back online.", "bad");
}

export function setTheme(theme) {
	state.theme = theme;
	write("theme", theme);
	document.documentElement.dataset.theme = theme;
}
