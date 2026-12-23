import { reactive, ref } from "vue";
import { io } from "socket.io-client";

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

/** The green, yellow and red rule for a wait, using the station's own limits when it has them. */
export function heat(seconds, station) {
	const limits = (boot.stations || []).find((row) => row.name === station) || {};
	const warn = (limits.warn_minutes || boot.warn_minutes) * 60;
	const late = (limits.late_minutes || boot.late_minutes) * 60;
	return seconds >= late ? "red" : seconds >= warn ? "yellow" : "green";
}

/** Seconds the server reported when `loadedAt` was taken, plus the time since. */
export function ageing(seconds, loadedAt) {
	return seconds + Math.max(0, (now.value - loadedAt) / 1000);
}

// Toasts

export function toast(text, tone = "info", ms = 3800) {
	const id = uid();
	state.toasts = [...state.toasts.slice(-2), { id, text, tone }];
	setTimeout(() => dismiss(id), ms);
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
	if (response.status === 401 || body.session_expired || body.exc_type === "CSRFTokenError") {
		location.href = "/login?redirect-to=/resto";
	}
	throw new Error(
		serverMessage(body) ||
			(response.status === 403 ? "Your role does not allow this." : "Something went wrong. Please try again.")
	);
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

// Live updates: a socket when it is reachable, otherwise a light check every few seconds

const listeners = new Set();
let revision = null;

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
		revision = event.revision;
		announce(event.kind);
		if (event.kind === "ready" && can("serve") && !can("run_kitchen")) {
			const place = event.table ? `Table ${event.table}` : `#${event.token}`;
			toast(`${place}: ${event.station} is ready`, "good", 7000);
			navigator.vibrate?.(120);
		}
		if (event.kind === "rejected" && can("take_order")) {
			const place = event.table ? `Table ${event.table}` : `#${event.token}`;
			toast(`${place}: ${event.station} rejected ${event.dishes}. ${event.reason}`, "bad", 15000);
			navigator.vibrate?.([200, 100, 200]);
		}
		if (event.kind === "menu") loadMenu(true).catch(() => {});
	});
}

async function pulse() {
	if (document.hidden) return;
	try {
		const result = await call("boot.pulse");
		if (revision !== null && result.revision !== revision) announce();
		revision = result.revision;
		if (state.menu && result.menu !== state.menu.revision) loadMenu(true).catch(() => {});
	} catch {
		// `call` already marked the app as offline
	}
}

export function startLive() {
	connect();
	setInterval(() => {
		if (!state.live || !state.online) pulse();
	}, 5000);
	// Even with a socket, check now and then in case a message was missed while asleep.
	setInterval(pulse, 45000);
	document.addEventListener("visibilitychange", pulse);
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
