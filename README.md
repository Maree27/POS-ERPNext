# Resto POS

A restaurant point of sale for ERPNext 16. Staff work on one page, `/resto`, on a phone, tablet or desktop. Sales, payments and ingredient stock end up in ERPNext.

## What it does

- **Tables:** round, square and rectangular tables on a floor plan you can edit, with guest count, live status and timed reservations.
- **Orders:** dine in, take away and online. Dishes can be ordered per person. Orders can be split, merged or moved. Take away and online orders carry the guest's name, phone, address, delivery charge and ready time.
- **Join and split tables:** push free or occupied tables together for one group, with one bill or separate bills. Divide one table into two to four sides, each with its own order and bill.
- **Add-ons:** extras such as extra cheese, or a required choice such as spice level. Each one has its own price and can use stock.
- **Combos:** meal deals at one price, with choices for the guest. A burger can be turned into its meal with one tap. Each dish goes to its own kitchen station and uses its own recipe.
- **Kitchen (KOT):** one board per station with a running timer that turns green, yellow and red. Limits are set per station. The kitchen accepts a ticket, or rejects dishes with a reason that the captain sees at once.
- **Billing:** one bill, by person, by dish or evenly. Any bill can be paid partly in cash and partly by card.
- **Recipe stock:** a dish with a BOM uses up its ingredients. A cheeseburger takes a bun, a patty and cheese out of stock.
- **Shifts:** opening cash, cash in and out, a note and coin count at closing, a printed shift report and supervisor approval.
- **Previous orders:** search every closed order by date, number, table, guest or phone, print it again or order the same again.
- **Staff and permissions:** add people, give them roles, and tick what each role may do.
- **Offline:** the page opens and takes orders and payments without a connection, and sends them when it is back.
- **Reports:** 23 reports on the POS page, each with dates, print and CSV:
  - Sales: day closing, daily, monthly, by hour, average bill, service type, payment modes, bill register, table.
  - Menu: dish, course, add-on.
  - Staff and guests: staff sales, dishes per staff member, customers, repeat customers, customers per day.
  - Control: cancelled dishes, discounts and refunds, shift cash, kitchen speed, ingredient consumption, daily profit.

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

### Update

Back up the site, then:

```bash
bench update --pull --apps resto_pos
bench --site your-site migrate
bench build --app resto_pos
bench restart
```

### Sample restaurant

On a test site, this adds tables, a menu, recipes, stock and one user per role:

```bash
bench --site your-site execute resto_pos.demo.create --kwargs '{"password": "choose-a-password"}'
```

The users are `captain`, `cashier`, `supervisor`, `manager` and `kitchen`, all `@resto.example`. Do not run this on a live site.

If you made the sample restaurant before add-ons and combos existed, add them with `bench --site your-site execute resto_pos.demo.add_choices`.

## Set up your restaurant

1. Create a **POS Profile** with your company, warehouse, price list, walk-in customer and payment modes (Cash, Card).
2. Open **Resto Settings** and choose that POS Profile. Set the kitchen timers, service charge and cashier discount limit.
3. Add **Resto Kitchen Stations**, **Resto Menu Courses** and **Resto Menu Items**. Prices come from the price list.
4. For each dish that uses stock, create the Item as a non-stock item with a submitted, active default **BOM**.
5. Open `/resto/layout` as a manager and draw the floor plan.
6. Give each user one of the roles below.

### Add-ons

1. Create a **Resto Add-on Group**, such as Burger Extras, and list its add-ons with their prices.
2. To take an add-on from stock, choose an item and how much one portion uses. The item can be an ingredient, or a prepared item with its own BOM.
3. "Must Choose at Least" makes the group required. "Can Choose at Most" limits it. Set both to 1 for a choice such as spice level.
4. Open each dish in **Resto Menu Item** and add the group under Add-on Groups.

### Combos

1. Create a non-stock Item for the combo. It needs no BOM.
2. Create a **Resto Menu Item** for it with the combo price, and tick "This Is a Combo".
3. List the dishes. Rows with the same Part, such as Drink, are choices. A part with one row is always included. Extra Price is added when the guest picks that dish.

Add-ons of a dish can also be chosen inside a combo. Staff switch dishes, combos and add-ons on or off under Stock, Menu.

## Roles

These are the standard permissions. A manager can change them under Settings, Permissions, and gives people their role under Settings, Staff.

| | Captain | Cashier | Cash Supervisor | Manager | Kitchen |
|---|---|---|---|---|---|
| Take orders, reserve tables | ✓ | ✓ | ✓ | ✓ | |
| Move, join and split tables, merge orders | ✓ | | ✓ | ✓ | |
| Split a bill | ✓ | ✓ | ✓ | ✓ | |
| Take payment, run a shift | | ✓ | ✓ | ✓ | |
| Look up all previous orders | | ✓ | ✓ | ✓ | |
| Discount | | up to the limit | ✓ | ✓ | |
| Refund, approve shifts, reports | | | ✓ | ✓ | |
| Accept, reject and cook tickets | | | | ✓ | ✓ |
| Cancel dishes already sent to the kitchen | | | | ✓ | |
| Floor plan, staff, settings, stock changes | | | | ✓ | |

A captain sees orders closed in the last 24 hours. The server checks every action. Hiding a button is only for convenience. System Managers can do everything.

## Working offline

Each device must open `/resto` once with a connection, after signing in. The site must use **https**, because browsers only allow offline pages on secure addresses.

Without a connection a device can take new orders, add dishes, take payment for a whole bill in cash and card, and mark food as handed over. Everything waits on that device and is sent when the connection is back. Sending twice never doubles an order or a payment. If the server refuses something, for example because another device already took the payment, it stays on the device under "Fix now".

These need a connection: splitting a bill, discounts, refunds, joining or splitting tables, opening or closing a shift, and the kitchen screen. Devices do not see each other's offline orders, so print the kitchen ticket or tell the kitchen. Do not clear the browser data while something is waiting.

## How sales reach ERPNext

Paying a bill marks it paid at once. A background job then creates and submits the Sales Invoice. If that fails, for example because an account is missing, the bill stays paid and supervisors see it under Reports with a "Try again" button.

A combo is one line on the invoice, and add-ons are part of the price of their dish. The line description lists both. Under Dish sales, the money of a combo is on the combo, and its dishes are counted under "Sold in Combos".

Ingredients are counted as used when the order goes to the kitchen (or when paid, if you choose that) and are posted as Stock Entries in batches, normally within five minutes.

## Known limits

- One restaurant per site.
- Tax templates may only use "On Net Total" rows. The service charge is not taxed.
- Cash in, cash out and shift differences are recorded in the shift but are not posted to the accounts.
- Printing uses the browser's print window. There is no direct printer connection.
- Online orders are entered by staff. There is no link to delivery apps.
- A combo is moved, cancelled and paid as a whole. A kitchen note on a combo goes to every station that cooks part of it.
- A combo has one tax treatment, that of the POS Profile, for all its dishes.
- Some actions need a connection. See "Working offline".
- The daily profit report takes food cost from recipes and adds the expenses entered in Resto Settings. It is an estimate, not the ERPNext Profit and Loss Statement.
- There are no separate menus per room, no staff checklists and no translations yet.

## Tests

```bash
bench --site test-site set-config allow_tests true
bench --site test-site run-tests --app resto_pos
```

Use a separate test site. The tests create the sample restaurant.

## Licence

GPL-3.0. The bundled fonts, Figtree and Bricolage Grotesque, are under the SIL Open Font Licence.
