import { boot, money, qty, span } from "./store";

const escape = (text) =>
	String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const lines = (text) => escape(text).replace(/\n/g, "<br>");

const STYLE = `
	@page { size: 80mm auto; margin: 3mm }
	* { box-sizing: border-box }
	body { width: 74mm; margin: 0; font: 12px/1.4 ui-sans-serif, system-ui, sans-serif; color: #000 }
	h1 { font-size: 17px; margin: 0 0 2px } h2 { font-size: 22px; margin: 4px 0 }
	.c { text-align: center } hr { border: 0; border-top: 1px dashed #000; margin: 6px 0 }
	table { width: 100%; border-collapse: collapse } td { padding: 2px 0; vertical-align: top }
	td:last-child { text-align: right; white-space: nowrap }
	small { display: block; font-size: 11px; padding-left: 12px } .big small { padding-left: 0 }
	.big td { font-size: 15px; font-weight: 700; padding: 4px 0 } .big small { display: block; font-size: 12px; font-weight: 500 }
	.big p { margin: 3px 0 1px; padding: 2px 6px; border: 1.5px solid #000; font-size: 13px; font-weight: 700 }
	.t td { font-size: 16px; font-weight: 800 } .page { break-after: page } .page:last-child { break-after: auto }`;

function printHtml(body) {
	const frame = document.createElement("iframe");
	frame.style.cssText = "position:fixed;width:0;height:0;border:0;visibility:hidden";
	document.body.append(frame);
	const doc = frame.contentDocument;
	doc.open();
	doc.write(`<!doctype html><meta charset="utf-8"><style>${STYLE}</style>${body}`);
	doc.close();
	frame.contentWindow.onafterprint = () => frame.remove();
	setTimeout(() => {
		frame.contentWindow.focus();
		frame.contentWindow.print();
	}, 60);
	setTimeout(() => frame.remove(), 120000);
}

const place = (row) => (row.table_no ? `Table ${row.table_no}${row.party && row.party !== "A" ? " / " + row.party : ""}` : row.order_type);

export function printTickets(tickets) {
	if (!tickets?.length) return;
	printHtml(
		tickets
			.map(
				(ticket) => `<section class="page">
			<div class="c"><b>${escape(ticket.station)}${ticket.kot_type === "Cancel" ? " · CANCEL" : ""}</b>
			<h2>${escape(place(ticket))}</h2>${ticket.cook_time ? `<b>Cooking time ${span(ticket.cook_time)}</b><br>` : ""}${ticket.moved_from ? `<b>MOVED FROM TABLE ${escape(ticket.moved_from)}</b><br>` : ""}#${escape(ticket.token)} · ${escape(String(ticket.sent_at).slice(11, 16))}
			${ticket.customer_name ? `<br><b>${escape(ticket.customer_name)}</b>` : ""}${ticket.promised_at ? `<br><b>Ready by ${escape(ticket.promised_at)}</b>` : ""}</div><hr>
			<table class="big">${ticket.items
				.map(
					(row) => `<tr><td>${escape(row.item_name)}${row.addons ? `<small>+ ${escape(row.addons)}</small>` : ""}${row.combo ? `<small>${escape(row.combo)}</small>` : ""}${row.seat ? `<small>Person ${row.seat}</small>` : ""}${
						row.notes ? `<p>${escape(row.notes)}</p>` : ""
					}</td><td>× ${qty(row.qty)}</td></tr>`
				)
				.join("")}</table></section>`
			)
			.join("")
	);
}

export function printBill(order, bill, taxes = []) {
	const row = (label, value, show = true) => (show ? `<tr><td>${escape(label)}</td><td>${money(value)}</td></tr>` : "");
	const included = taxes.length && taxes.every((tax) => tax.inclusive);
	const taxLabel = taxes.map((tax) => `${tax.label} ${tax.rate}%`).join(", ") || "Tax";
	printHtml(`<div class="c"><h1>${escape(boot.restaurant_name)}</h1>${lines(boot.receipt_header)}</div><hr>
		<table><tr><td>${escape(place(order))}</td><td>#${escape(order.token)}</td></tr>
		<tr><td>${escape(bill.label)}</td><td>${escape(bill.paid_at || new Date().toLocaleString())}</td></tr>
		${[order.customer_name, order.phone, order.delivery_mode === "Delivery" && order.address].filter(Boolean).map((text) => `<tr><td colspan="2" style="text-align:left;white-space:normal">${escape(text)}</td></tr>`).join("")}</table><hr>
		<table>${bill.items.map((line) => `<tr><td>${qty(line.qty)} × ${escape(line.item_name)}${line.details.map((text) => `<small>${escape(text)}</small>`).join("")}</td><td>${money(line.amount)}</td></tr>`).join("")}</table><hr>
		<table>${row("Subtotal", bill.subtotal)}${row("Discount", -bill.discount, bill.discount)}
		${row("Service charge", bill.service_charge, bill.service_charge)}
		${row("Delivery", bill.delivery_charge, bill.delivery_charge)}
		${row(included ? taxLabel + " (included)" : taxLabel, bill.tax, bill.tax)}${row("Rounding", bill.rounding, bill.rounding)}
		<tr class="t"><td>Total</td><td>${money(bill.total)}</td></tr></table>
		${
			bill.payments.length
				? `<hr><table>${bill.payments
						.map((pay) => row(pay.payer ? `${pay.mode} (${pay.payer})` : pay.mode, pay.tendered) + row("Change", pay.change, pay.change))
						.join("")}</table>`
				: `<p class="c">Not paid yet</p>`
		}
		<p class="c">${lines(boot.receipt_footer)}</p>`);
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
