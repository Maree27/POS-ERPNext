import { attempt, boot, money, qty, read, span } from "./store";

const escape = (text) =>
	String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const lines = (text) => escape(text).replace(/\n/g, "<br>");

const STYLE = `
	@page { size: PAPERmm auto; margin: 3mm }
	* { box-sizing: border-box }
	body { width: WIDTHmm; margin: 0; font: 12px/1.4 ui-sans-serif, "Segoe UI", Roboto, Arial, sans-serif; color: #000; font-variant-numeric: tabular-nums }
	h1 { font-size: 17px; margin: 0 0 2px } h2 { font-size: 22px; margin: 4px 0 }
	.c { text-align: center } hr { border: 0; border-top: 1px dashed #000; margin: 6px 0 }
	table { width: 100%; border-collapse: collapse } td { padding: 2px 0; vertical-align: top }
	td:last-child { text-align: right; white-space: nowrap }
	small { display: block; font-size: 11px; padding-left: 12px }
	.cook { margin-top: 8px; border-top: 2px solid #000 } .cook td { padding: 7px 0; border-bottom: 1px dashed #000; font-size: 17px; font-weight: 700; line-height: 1.25 }
	.cook td:first-child { width: 10mm; font-size: 22px; font-weight: 800; line-height: 1 } .cook td:last-child { font-size: 13px; padding-left: 6px }
	.cook small { padding: 0; font-size: 13px; font-weight: 500 } .cook p { margin: 4px 0 1px; padding: 3px 7px; border: 1.5px solid #000; border-radius: 4px; font-size: 14px; font-weight: 700 }
	.t td { font-size: 16px; font-weight: 800 } .page { break-after: page } .page:last-child { break-after: auto }
	.logo { display: block; max-width: 44mm; max-height: 24mm; margin: 0 auto 6px; filter: grayscale(1) contrast(1.4) }
	.name { font-size: 21px; font-weight: 800; line-height: 1.15; letter-spacing: .02em; margin: 0 0 3px }
	.head { font-size: 11.5px }
	.number { margin: 9px 0 8px; padding: 5px 8px 6px; border: 2px solid #000; border-radius: 6px; text-align: center }
	.number span { display: block; font-size: 11px; font-weight: 700; letter-spacing: .16em; text-transform: uppercase }
	.number b { display: block; font-size: 34px; line-height: 1.05; font-weight: 800 }
	.meta td { padding: 1px 0 } .meta td:last-child { font-weight: 700; white-space: normal }
	.dishes { margin-top: 8px } .dishes th { font-size: 10.5px; text-align: left; text-transform: uppercase; letter-spacing: .06em; padding: 4px 0; border: solid #000; border-width: 1.5px 0 }
	.dishes th:last-child { text-align: right } .dishes td { padding: 5px 0 0 } .dishes tr:last-child td { padding-bottom: 6px }
	.dishes td:first-child, .dishes th:first-child { width: 8mm } .dishes td:first-child, .dishes td:last-child { font-weight: 700 }
	.dishes td:nth-child(2) { font-weight: 600; padding-right: 6px } .dishes small { padding: 0; font-weight: 400 }
	.dishes .who td { padding: 8px 0 0; font-size: 13px; font-weight: 800; text-align: left }
	.sums { border-top: 1px dashed #000; padding-top: 4px }
	.total { display: flex; justify-content: space-between; align-items: baseline; margin: 5px 0; padding: 6px 0; border: solid #000; border-width: 2px 0; font-size: 21px; font-weight: 800 }
	.paid { margin: 9px 0 0; text-align: center; font-size: 15px; font-weight: 800; letter-spacing: .14em; text-transform: uppercase }
	.foot { margin: 10px 0 0; text-align: center; font-size: 12.5px; font-weight: 600 } .bill-no { margin: 6px 0 0; text-align: center; font-size: 10px }`;

/** Most receipt printers take 80 mm paper. Small ones take 58 mm. */
function style() {
	const paper = read("narrow-paper") ? 58 : 80;
	return STYLE.replace("PAPER", paper).replace("WIDTH", paper - 6);
}

function printHtml(body) {
	const frame = document.createElement("iframe");
	frame.style.cssText = "position:fixed;width:0;height:0;border:0;visibility:hidden";
	document.body.append(frame);
	const doc = frame.contentDocument;
	doc.open();
	doc.write(`<!doctype html><meta charset="utf-8"><style>${style()}</style>${body}`);
	doc.close();
	frame.contentWindow.onafterprint = () => frame.remove();
	// A logo has to be there before the page goes to the printer, but a broken one must not stop it.
	const pictures = [...doc.images].map((image) => image.complete || new Promise((done) => (image.onload = image.onerror = done)));
	const ready = Promise.race([Promise.all(pictures), new Promise((done) => setTimeout(done, 3000))]);
	ready.then(() =>
		setTimeout(() => {
			frame.contentWindow.focus();
			frame.contentWindow.print();
		}, 60)
	);
	setTimeout(() => frame.remove(), 120000);
}

const place = (row) => (row.table_no ? `Table ${row.table_no}${row.party && row.party !== "A" ? " / " + row.party : ""}` : row.order_type);

/** Prints what the kitchen has no paper of yet. When all of it was printed before, everything prints again as a copy. */
export async function printKitchen(order) {
	const tickets = await attempt("orders.print_tickets", { order });
	if (tickets) printTickets(tickets);
}

/** One kitchen ticket for each station, on a page of its own so the printer cuts between them. */
export function printTickets(tickets) {
	const pages = (tickets || []).map((ticket) => ({ ...ticket, items: ticket.items.filter((row) => ticket.kot_type === "Cancel" || !row.cancelled) })).filter((ticket) => ticket.items.length);
	if (!pages.length) return;
	printHtml(
		pages
			.map(
				(ticket) => `<section class="page">
			<div class="number"><span>${escape(ticket.station)}${ticket.kot_type === "Cancel" ? " · cancel" : ""}</span><b>${escape(place(ticket))}</b></div>
			${ticket.copy ? `<p class="paid">Copy</p>` : ""}${ticket.moved_from ? `<p class="paid">Moved from table ${escape(ticket.moved_from)}</p>` : ""}
			<table class="meta">${pair("Order", ticket.token)}${pair("Sent", String(ticket.sent_at).slice(-15).match(/\d\d:\d\d/)?.[0] || "")}
			${pair("Captain", ticket.captain, !!ticket.captain)}${pair("Guest", ticket.customer_name, !!ticket.customer_name)}${pair("Cooking time", ticket.cook_time ? span(ticket.cook_time) : "", !!ticket.cook_time)}${pair("Ready by", ticket.promised_at, !!ticket.promised_at)}</table>
			<table class="cook">${ticket.items
				.map(
					(row) => `<tr><td>${qty(row.qty)}</td><td>${escape(row.item_name)}${row.addons ? `<small>+ ${escape(row.addons)}</small>` : ""}${row.combo ? `<small>${escape(row.combo)}</small>` : ""}${
						row.notes ? `<p>${escape(row.notes)}</p>` : ""
					}</td><td>${row.seat ? `P${row.seat}` : ""}</td></tr>`
				)
				.join("")}</table>${ticket.order_notes ? `<p class="paid">${escape(ticket.order_notes)}</p>` : ""}</section>`
			)
			.join("")
	);
}

const plain = (value) => money(value, true);
const pair = (label, value, show = true) => (show ? `<tr><td>${escape(label)}</td><td>${escape(value)}</td></tr>` : "");
const sum = (rows, field) => rows.reduce((total, row) => total + (row[field] || 0), 0);

function top(order, facts) {
	const seat = place(order);
	return `<div class="c">${boot.receipt_logo ? `<img class="logo" src="${escape(boot.receipt_logo)}" alt="">` : ""}
		<p class="name">${escape(boot.restaurant_name)}</p><div class="head">${lines(boot.receipt_header)}</div></div>
		<div class="number"><span>Order</span><b>${escape(order.token)}</b></div>
		<table class="meta">${pair(order.order_type, seat === order.order_type ? order.channel || "" : seat)}
		${facts.map(([label, value]) => pair(label, value, value)).join("")}
		${pair("Served by", order.captain, order.captain)}${pair("Guest", order.customer_name, order.customer_name)}${pair("Phone", order.phone, order.phone)}
		${pair("Deliver to", order.address, order.delivery_mode === "Delivery" && order.address)}</table>`;
}

function dishRows(items) {
	return items
		.map(
			(line) => `<tr><td>${qty(line.qty)}</td><td>${escape(line.item_name)}${line.qty > 1 ? `<small>${plain(line.rate)} each</small>` : ""}${(line.details || []).map((text) => `<small>${escape(text)}</small>`).join("")}${
				line.discount ? `<small>${qty(line.discount_percent)}% discount, −${plain(line.discount)}</small>` : ""
			}</td><td>${plain(line.amount)}</td></tr>`
		)
		.join("");
}

const dishTable = (body) => `<table class="dishes"><tr><th>Qty</th><th>Dish</th><th>Amount</th></tr>${body}</table>`;

function sums(bills, taxes) {
	const included = taxes.length && taxes.every((tax) => tax.inclusive);
	const taxLabel = taxes.map((tax) => `${tax.label} ${tax.rate}%`).join(", ") || "Tax";
	const of = (field) => Math.round(sum(bills, field) * 100) / 100;
	const row = (label, value, show = value) => pair(label, plain(value), show);
	const onDishes = of("item_discount");
	return `<table class="sums">${row("Subtotal", of("subtotal"), true)}${row("Discount on dishes", -onDishes)}${row("Discount", -(of("discount") - onDishes))}
		${row("Service charge", of("service_charge"))}${row("Delivery", of("delivery_charge"))}
		${row(included ? taxLabel + " (included)" : taxLabel, of("tax"))}${row("Rounding", of("rounding"))}</table>
		<div class="total"><span>Total</span><span>${money(of("total"))}</span></div>`;
}

const paidRows = (bill) => bill.payments.map((pay) => pair(pay.payer ? `${pay.mode} (${pay.payer})` : pay.mode, plain(pay.tendered ?? pay.amount)) + pair("Change", plain(pay.change), pay.change)).join("");

/** The bill or receipt of one guest, or of everybody together. */
export function printBill(order, bill, taxes = []) {
	const left = bill.payments.length ? Math.max(0, Math.round((bill.total - (bill.paid ?? bill.total)) * 100) / 100) : bill.total;
	const state = bill.status === "Refunded" ? "Refunded" : left > 0 || !bill.payments.length ? "Not paid yet" : "Paid";
	printHtml(`${top(order, [["Bill for", bill.label], ["Date", bill.paid_at || stamp()], ["Cashier", bill.cashier], ["Returned", bill.refunded_at], ["Returned to", bill.refunded_by], ["Reason", bill.refund_reason]])}
		${dishTable(dishRows(bill.items))}${sums([bill], taxes)}
		${bill.payments.length ? `<table>${paidRows(bill)}${pair("Left to pay", plain(left), left > 0)}</table>` : ""}
		<p class="paid">${bill.total || bill.status !== "Paid" ? state : "Paid"}</p>
		<p class="foot">${lines(boot.receipt_footer)}</p>${bill.name ? `<p class="bill-no">${escape(bill.name)}</p>` : ""}`);
}

/** One receipt for a whole order, with what each guest had and paid. */
export function printOrder(order, bills, taxes = []) {
	const body = bills.map((bill) => `<tr class="who"><td colspan="3">${escape(bill.label)}</td></tr>${dishRows(bill.items)}`).join("");
	const paid = bills.map((bill) => `<tr><td><b>${escape(bill.label)}</b></td><td><b>${plain(bill.total)}</b></td></tr>${paidRows(bill)}`).join("");
	printHtml(`${top(order, [["Guests who paid", String(bills.length)], ["Date", bills.at(-1).paid_at || stamp()], ["Cashier", bills.at(-1).cashier]])}
		${dishTable(body)}${sums(bills, taxes)}<table>${paid}</table>
		<p class="paid">${order.payment_status === "Paid" ? "Paid" : "Partly paid"}</p><p class="foot">${lines(boot.receipt_footer)}</p>`);
}

function stamp() {
	const now = new Date();
	return new Date(now - now.getTimezoneOffset() * 60000).toISOString().slice(0, 16).replace("T", " ");
}

/** The closing report of a shift, on receipt paper. */
export function printShift(shift) {
	const row = (label, value) => `<tr><td>${escape(label)}</td><td>${escape(value)}</td></tr>`;
	const closed = shift.status !== "Open";
	const modes = Object.entries(shift.expected).map(([mode, amount]) =>
		closed
			? row(`${mode} expected`, money(amount)) + row(`${mode} counted`, money(shift.counted[mode])) + row("Difference", money(shift.counted[mode] - amount))
			: row(`${mode} expected`, money(amount))
	);
	printHtml(`<div class="c"><h1>${escape(boot.restaurant_name)}</h1><b>Shift report</b><br>${escape(shift.name)}</div><hr>
		<table>${row("Opened by", shift.cashier)}${row("Opened", shift.opened_at)}${row("Closed", shift.closed_at || "Still open")}${row("Printed", shift.printed_at)}</table><hr>
		<table>${shift.types.map((type) => row(`${type.order_type} (${type.bills})`, money(type.taken))).join("")}
		<tr class="t"><td>Taken</td><td>${money(shift.taken)}</td></tr>${row("Discounts given", money(shift.discount))}${row("Tax", money(shift.tax))}
		${row(`Refunds (${shift.refunds.count})`, money(-shift.refunds.amount))}</table><hr>
		${shift.people.length ? `<table>${shift.people.map((person) => row(`${person.name}, ${person.mode}`, money(person.amount))).join("")}</table><hr>` : ""}
		<table>${row("Opening cash", money(shift.opening_float))}${shift.movements.map((move) => row(`Cash ${move.direction.toLowerCase()}: ${move.reason}`, money(move.direction === "In" ? move.amount : -move.amount))).join("")}</table><hr>
		<table>${modes.join("")}</table><hr>
		<table>${shift.bills.map((bill) => row(`#${bill.token}${bill.table_no ? ` table ${bill.table_no}` : ""}${bill.status === "Refunded" ? " (refunded)" : ""}`, money(bill.taken))).join("")}</table>
		${shift.closing_note ? `<p>Note: ${escape(shift.closing_note)}</p>` : ""}
		<p>Cashier: ____________________</p><p>Supervisor: _________________</p>`);
}
