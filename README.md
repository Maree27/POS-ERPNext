# Resto POS

A restaurant point of sale for ERPNext 16. Staff work on one page, `/resto`, on a phone, tablet or desktop. Sales, payments and ingredient stock end up in ERPNext.

## What it does

- **Tables:** round, square and rectangular tables on a floor plan you can edit, with guest count, live status and timed reservations.
- **Orders:** dine in, take away and online. Dishes can be ordered per person. Orders can be split, merged or moved, and tables can be joined or shared by several parties.
- **Kitchen (KOT):** one board per station with a running timer that turns green, yellow and red. Limits are set per station.
- **Billing:** one bill, by person, by dish or evenly. Any bill can be paid partly in cash and partly by card.
- **Recipe stock:** a dish with a BOM uses up its ingredients. A cheeseburger takes a bun, a patty and cheese out of stock.
- **Cash:** shifts with opening cash, cash in and out, closing count and supervisor approval.
- **Reports:** daily sales, dish sales, payment modes, staff sales, kitchen speed, shift cash and ingredient consumption.

## Install

You need a bench with Frappe 16 and ERPNext 16, and a site where the ERPNext setup wizard is finished.

```bash
bench get-app https://github.com/maree27/pos-erpnext --branch claude/project-thread-02hvix
bench --site your-site install-app resto_pos
bench build --app resto_pos
bench restart
```

The scheduler and background workers must be running. They create the Sales Invoices and Stock Entries.

Try it on a test site first. Back up a live site before you install.

### Sample restaurant

On a test site, this adds tables, a menu, recipes, stock and one user per role:

```bash
bench --site your-site execute resto_pos.demo.create --kwargs '{"password": "choose-a-password"}'
```

The users are `captain`, `cashier`, `supervisor`, `manager` and `kitchen`, all `@resto.example`. Do not run this on a live site.

## Set up your restaurant

1. Create a **POS Profile** with your company, warehouse, price list, walk-in customer and payment modes (Cash, Card).
2. Open **Resto Settings** and choose that POS Profile. Set the kitchen timers, service charge and cashier discount limit.
3. Add **Resto Kitchen Stations**, **Resto Menu Courses** and **Resto Menu Items**. Prices come from the price list.
4. For each dish that uses stock, create the Item as a non-stock item with a submitted, active default **BOM**.
5. Open `/resto/layout` as a manager and draw the floor plan.
6. Give each user one of the roles below.

## Roles

| | Captain | Cashier | Cash Supervisor | Manager | Kitchen |
|---|---|---|---|---|---|
| Take orders, reserve tables | ✓ | ✓ | ✓ | ✓ | |
| Move, split between tables, merge | ✓ | | ✓ | ✓ | |
| Split a bill | ✓ | ✓ | ✓ | ✓ | |
| Take payment, run a shift | | ✓ | ✓ | ✓ | |
| Discount | | up to the limit | ✓ | ✓ | |
| Refund, approve shifts, reports | | | ✓ | ✓ | |
| Cook tickets | | | | ✓ | ✓ |
| Cancel dishes already sent to the kitchen | | | | ✓ | |
| Floor plan, settings, stock changes | | | | ✓ | |

The server checks every action. Hiding a button is only for convenience. System Managers can do everything.

## How sales reach ERPNext

Paying a bill marks it paid at once. A background job then creates and submits the Sales Invoice. If that fails, for example because an account is missing, the bill stays paid and supervisors see it under Reports with a "Try again" button.

Ingredients are counted as used when the order goes to the kitchen (or when paid, if you choose that) and are posted as Stock Entries in batches, normally within five minutes.

## Known limits

- One restaurant per site.
- Tax templates may only use "On Net Total" rows. The service charge is not taxed.
- Cash in, cash out and shift differences are recorded in the shift but are not posted to the accounts.
- Printing uses the browser's print window. There is no direct printer connection.
- Online orders are entered by staff. There is no link to delivery apps.
- The POS needs a connection to the server. It does not work offline.

## Tests

```bash
bench --site test-site set-config allow_tests true
bench --site test-site run-tests --app resto_pos
```

Use a separate test site. The tests create the sample restaurant.

## Licence

GPL-3.0. The bundled fonts, Figtree and Bricolage Grotesque, are under the SIL Open Font Licence.
