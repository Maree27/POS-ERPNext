// Sounds, and alerts that show while the POS is behind another app

let audio;

export function chime(pitches = [880, 1175]) {
	audio = audio || new AudioContext();
	audio.resume?.();
	pitches.forEach((pitch, index) => {
		const at = audio.currentTime + index * 0.16;
		const tone = audio.createOscillator();
		const volume = audio.createGain();
		tone.frequency.value = pitch;
		volume.gain.setValueAtTime(0.25, at);
		volume.gain.exponentialRampToValueAtTime(0.001, at + 0.45);
		tone.connect(volume).connect(audio.destination);
		tone.start(at);
		tone.stop(at + 0.5);
	});
}

export const canNotify = () => "Notification" in window && window.isSecureContext;

/** Ask the browser for permission. Resolves to whether it was given. */
export async function askToNotify() {
	return canNotify() && (await Notification.requestPermission()) === "granted";
}

export async function notifyOutside(title, body, path) {
	if (!canNotify() || Notification.permission !== "granted") return;
	const options = { body, tag: path, renotify: true, icon: "/assets/resto_pos/images/logo.svg", data: { path } };
	// Phones only show alerts that come from the service worker.
	const worker = await navigator.serviceWorker?.getRegistration("/resto");
	if (worker) await worker.showNotification(title, options);
	else {
		const alert = new Notification(title, options);
		alert.onclick = () => window.focus();
	}
}
