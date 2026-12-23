import { boot, state } from "./store";

/** What is still missing before an order can start, or an empty string. */
export function missing(guest) {
	if (guest.order_type === "Dine In") return "";
	if (guest.order_type === "Online" && !guest.channel) return "Choose the online channel.";
	if (boot.require_guest_details && !(guest.customer_name?.trim() && guest.phone?.trim()) && !guest.channel_ref?.trim()) return "Enter the guest's name and phone number.";
	if (guest.delivery_mode === "Delivery" && !guest.address?.trim()) return "Enter the delivery address.";
	return "";
}

/** Combos a dish can be turned into: those that have it in their first slot. */
export function combosWith(dish) {
	if (dish.is_combo) return [];
	return state.menu.dishes
		.filter((row) => row.is_combo && row.available && row.slots[0]?.choices.some((choice) => choice.dish === dish.item))
		.map((combo) => ({ combo, choice: combo.slots[0].choices.find((choice) => choice.dish === dish.item).name, with: `With ${combo.slots.slice(1).map((slot) => slot.slot.toLowerCase()).join(" and ")}` }));
}

/** Minutes to a booking in words. */
export function untilThen(minutes) {
	const size = Math.abs(minutes);
	const words = size < 60 ? `${size} min` : `${Math.floor(size / 60)} h${size % 60 ? ` ${size % 60} min` : ""}`;
	if (minutes < 0) return `${words} late`;
	return size ? `In ${words}` : "Now";
}
