/* Opens the POS without a connection. Orders and payments are kept by the page itself (offline.js). */

const SHELL = "resto-shell";
const ASSETS = "resto-assets";
const PICTURES = "resto-pictures";
const PAGE = "/resto";

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

/** The page tells the worker which files it runs on. Files of an older version are dropped. */
async function keepShell(urls) {
	const page = await fetch(PAGE, { credentials: "same-origin", redirect: "manual" });
	if (!page.ok) return;
	const assets = await caches.open(ASSETS);
	for (const url of urls) {
		if (await assets.match(url)) continue;
		const file = await fetch(url);
		if (!file.ok) return; // keep the last complete version
		await assets.put(url, file);
	}
	const wanted = new Set(urls.map((url) => new URL(url, self.location.origin).href));
	for (const request of await assets.keys()) if (!wanted.has(request.url)) await assets.delete(request);
	await (await caches.open(SHELL)).put(PAGE, page);
}

self.addEventListener("message", (event) => {
	if (event.data.type === "keep") event.waitUntil(keepShell(event.data.urls).catch(() => {}));
	if (event.data.type === "forget") event.waitUntil(caches.delete(SHELL));
});

async function openPage(request) {
	const saved = await (await caches.open(SHELL)).match(PAGE);
	if (!saved) return fetch(request);
	try {
		// A weak connection should not leave staff looking at a blank page.
		const page = await fetch(request, { signal: AbortSignal.timeout(6000) });
		return page.status >= 502 && page.status <= 504 ? saved : page;
	} catch {
		return saved;
	}
}

async function picture(request) {
	const cache = await caches.open(PICTURES);
	const saved = await cache.match(request);
	const fresh = fetch(request).then((response) => {
		if (response.ok) cache.put(request, response.clone());
		return response;
	});
	if (!saved) return fresh;
	fresh.catch(() => {});
	return saved;
}

self.addEventListener("fetch", (event) => {
	const { request } = event;
	const url = new URL(request.url);
	if (request.method !== "GET" || url.origin !== self.location.origin) return;
	if (request.mode === "navigate") {
		if (url.pathname === PAGE || url.pathname.startsWith(PAGE + "/")) event.respondWith(openPage(request));
	} else if (url.pathname.startsWith("/assets/")) {
		event.respondWith(caches.open(ASSETS).then(async (cache) => (await cache.match(request, { ignoreVary: true })) || fetch(request)));
	} else if (request.destination === "image" && url.pathname.startsWith("/files/")) event.respondWith(picture(request));
});

// A tap on "ready to serve" opens that order
self.addEventListener("notificationclick", (event) => {
	event.notification.close();
	const path = event.notification.data?.path || PAGE;
	event.waitUntil(
		self.clients.matchAll({ type: "window" }).then((pages) => {
			const page = pages.find((row) => new URL(row.url).pathname.startsWith(PAGE));
			if (!page) return self.clients.openWindow(path);
			page.postMessage({ type: "open", path });
			return page.focus();
		})
	);
});
