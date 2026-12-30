# Resto POS

A restaurant point of sale for ERPNext 16. Staff work on one page, `/resto`, on a phone, tablet or desktop. Sales, payments and ingredient stock end up in ERPNext.

## What it does

- **Tables:** round, square and rectangular tables on a floor plan you can edit, with guest count, live status and timed reservations. A booked table turns purple with the guest name and time as soon as its booking is within 12 hours, and darker shortly before the guests arrive. Bookings show as a timeline by table or as a list.
- **Orders:** dine in, take away and online. Dishes can be ordered per person. Orders can be split or merged. A whole party can move to another table, or one guest with their own dishes while the others stay. Guests who move can keep their own bill or join an order at the new table, and the kitchen ticket shows the new table with its status and timer kept. Take away and online orders carry the guest's name, phone, address, delivery charge and ready time.
- **Payment:** type the cash and card amounts side by side and take both with one press. The mode nobody typed in fills with the rest. Each person has a Pay button for only their own dishes, and the next person is ready right after.
- **ERPNext desk:** the Desk button in the top bar (under More on a phone) opens ERPNext.
- **Join and split tables:** push free or occupied tables together for one group, with one bill or separate bills. Divide one table into two to four sides, each with its own order and bill.
- **Add-ons:** extras such as extra cheese, or a required choice such as spice level. Each one has its own price and can use stock.
- **Combos:** meal deals at one price, with choices for the guest. A burger can be turned into its meal with one tap. Each dish goes to its own kitchen station and uses its own recipe.
- **Kitchen notes:** a note on every dish, typed or picked from quick notes, also on each dish inside a combo. It can change until the kitchen accepts the dish, and it shows on the kitchen screen and the printed ticket. Edit the quick notes in Resto Settings.
- **Kitchen (KOT):** one board per station. The kitchen accepts a ticket, or rejects dishes with a reason. Captains, cashiers, cash supervisors and managers see the reason at once, and Orders has a list of everything rejected with the date, time and who did it. A ready order moves to the Ready section and stays there until it is served. Then it is listed under Served. The timer starts when the kitchen accepts, and turns green, yellow and red. Limits are set per station.
- **Ready alerts:** when food is ready to serve, the chosen roles get a message with a sound. Captains get it from the start. Tick other roles under Settings > Permissions.
- **Excel upload:** dishes, prices, add-ons and combos in one file, with a check before anything is saved.
- **Billing:** one bill, by person, by dish or evenly. Any bill can be paid partly in cash and partly by card.
- **Recipe stock:** a dish with a BOM uses up its ingredients. A cheeseburger takes a bun, a patty and cheese out of stock.
- **Sign in with a PIN:** staff choose their name and enter 4 digits. A manager gives each person a PIN under Settings, Staff, and allows PINs on each device once under Settings. After 5 wrong tries a PIN waits 10 minutes, and after 15 a manager has to set a new one. System Managers always use their password.
- **Cooking times:** a dish can have its own time, from minutes to 48 hours, under Settings, Cooking times, or in the Excel menu file. A dish slower than the red limit gets its own part on the kitchen card, so quick dishes go out first. It turns yellow when its time is over and red a quarter later.
- **Shifts:** the POS asks for the shift first. A cash supervisor or manager opens it, then everyone can take orders and payments in that one shift. Opening cash, cash in and out, a note and coin count at closing, a printed shift report and supervisor approval. Only a cash supervisor or manager can close it. Every shift also makes a **POS Opening Entry** and a **POS Closing Entry** in ERPNext, with the same expected and counted amounts. The closing entry lists the Sales Invoices that exist already and creates none, so nothing is counted twice. It appears once all paid orders of the shift are booked, usually within five minutes.
- **Previous orders:** search every closed order by date, number, table, guest or phone, print it again or order the same again.
- **Staff and permissions:** add people, give them roles, and tick what each role may do.
- **Offline:** the page opens and takes orders and payments without a connection, and sends them when it is back.
- **Reports:** 24 reports on the POS page, each with dates, print and CSV. The same reports are on the Resto POS page of the ERPNext desk, for System Managers, managers and cash supervisors:
  - Sales: day closing, daily, monthly, by hour, average bill, service type, payment modes, bill register, table.
  - Menu: dish, item group, add-on.
  - Staff and guests: staff sales, dishes per staff member, customers, repeat customers, customers per day.
  - Control: cancelled dishes, discounts and refunds, shift cash, kitchen speed, ingredient consumption, daily profit.

## Install

You need a bench with Frappe 16 and ERPNext 16, and a site where the ERPNext setup wizard is finished.

```bash
bench get-app https://github.com/maree27/pos-erpnext --branch version-16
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

### Sample data for testing

In the POS, a manager opens Settings and chooses **Load sample data**. It adds a fine dining restaurant: 32 dishes, 3 combos, add-ons, 17 tables, bookings for today and tomorrow, open orders and two weeks of sales. **Remove sample data** takes it out again, with every test order made on it. It never loads by itself.

Sample sales make no Sales Invoices and no stock entries, and the sample dishes have no recipes. If you sell a sample dish yourself, that is a real sale: it makes a Sales Invoice, and that order stays when you remove the sample data.

Both the sample data and the Excel upload run as background jobs, so the bench needs a running worker for the `long` queue.

### Sample restaurant from the command line

On a test site, this adds tables, a menu, recipes, stock and one user per role:

```bash
bench --site your-site execute resto_pos.demo.create --kwargs '{"password": "choose-a-password"}'
```

The users are `captain`, `cashier`, `supervisor`, `manager` and `kitchen`, all `@resto.example`. Do not run this on a live site.

If you made the sample restaurant before add-ons and combos existed, add them with `bench --site your-site execute resto_pos.demo.add_choices`.

## Set up your restaurant

1. Create a **POS Profile** with your company, warehouse, price list, walk-in customer and payment modes (Cash, Card). See "What the POS Profile controls".
2. Open **Resto Settings** and choose that POS Profile. Set the kitchen timers, service charge and cashier discount limit.
3. Create your **Item Groups** in ERPNext, such as Burgers and Drinks. They become the tabs on the order screen.
4. Your ERPNext **Items** are the menu. An Item shows on the order screen when "Allow Sales" is on and it has a selling **Item Price** in the price list of the POS Profile. Items without a price, such as ingredients, stay off. If a dish uses stock, turn off "Maintain Stock" and add a submitted, active default **BOM**. An Item that keeps stock and has no BOM, such as a bottled drink, is taken from stock itself.
5. Open each **Resto Kitchen Station** and list the Item Groups it cooks, such as Drinks for the Bar. All other items go to the Usual Kitchen Station in Resto Settings.
6. Open `/resto/layout` as a manager and draw the floor plan.
7. Give each user one of the roles below.

### What the POS Profile controls

| On the POS Profile | In the POS |
|---|---|
| Applicable for Users | Only these people can open the POS. If the list is empty, everyone with a restaurant role can. System Managers always can. |
| Payment Methods | The payment buttons, and which one is chosen first |
| Item Groups | Only these groups, and the groups below them, are sold. They set the order of the tabs. If the list is empty, every group with dishes is shown. |
| Price List | Dish prices. If it is empty, the one in Selling Settings is used. Without an Item Price, the POS uses the Fallback Price on the Resto Menu Item, then the Standard Selling Rate of the Item. An Item with none of these is not on the menu. |
| Allow User to Edit Discount | Must be on for anyone to give a discount. ERPNext leaves it off for a new profile. A manager can switch it on from the Discount button of a bill. Roles still decide who, and how much. |
| Disable Rounded Total | Switches off the rounding set in Resto Settings |
| Print Receipt on Order Complete | Printing a receipt after payment is on, unless a device switched it off |
| Hide Images, Hide Unavailable Items | Dish photos, and sold out dishes, are not shown |
| Taxes, Warehouse, Customer, Accounts, Cost Center | Used for bills, Sales Invoices and stock |

The list of users decides who gets in. The role decides what they may do. When the list is in use, giving someone a role under Settings, Staff also adds them to it.

### When you need a Resto Menu Item

Only for something ERPNext has no field for: add-ons, a combo, an online price, a shorter name, or a station that differs from the rest of the Item Group. Every other Item works without one.

If items you do not sell in the restaurant show up, list the right Item Groups on the POS Profile, or turn off "Allow Sales" on the Item.

### Upload the menu from Excel

Open Settings > **Upload menu from Excel** in the POS, or the button on the Resto Menu Item list. Download the empty file, a filled example, or your menu of today. The file has three sheets:

- **Menu:** one row for each dish. It becomes an ERPNext Item with an Item Price in the price list of the POS Profile.
- **Add-ons:** the add-on groups, with prices and the stock each add-on uses.
- **Combos:** one row for each dish in a combo. Rows with the same part are choices for the guest.

The POS shows what is new, what changes and which rows have a mistake. Nothing is saved until you confirm. An empty cell keeps the value ERPNext has, and a dash clears it. A dish that is not in the file stays as it is. An add-on group or combo in the file replaces the old one, so list all its rows. One sheet holds up to 5,000 rows.

### Add-ons

1. Create a **Resto Add-on Group**, such as Burger Extras, and list its add-ons with their prices.
2. To take an add-on from stock, choose an item and how much one portion uses. The item can be an ingredient, or a prepared item with its own BOM.
3. "Must Choose at Least" makes the group required. "Can Choose at Most" limits it. Set both to 1 for a choice such as spice level.
4. Create a **Resto Menu Item** for the dish, or open the one it has, and add the group under Add-on Groups.

### Combos

1. Create a non-stock Item for the combo. It needs no BOM.
2. Add an Item Price for it, create a **Resto Menu Item**, and tick "This Is a Combo".
3. List the dishes. Rows with the same Part, such as Drink, are choices. A part with one row is always included. Extra Price is added when the guest picks that dish.

Add-ons of a dish can also be chosen inside a combo. Staff switch dishes, combos and add-ons on or off under Stock, Menu.

## Roles

These are the standard permissions. A manager can change them under Settings, Permissions, and gives people their role under Settings, Staff.

| | Captain | Cashier | Cash Supervisor | Manager | Kitchen |
|---|---|---|---|---|---|
| Take orders, reserve tables | ✓ | ✓ | ✓ | ✓ | |
| Move, join and split tables, merge orders | ✓ | | ✓ | ✓ | |
| Split a bill | ✓ | ✓ | ✓ | ✓ | |
| Take payment | | ✓ | ✓ | ✓ | |
| Open and close the shift | | | ✓ | ✓ | |
| Look up all previous orders | | ✓ | ✓ | ✓ | |
| Discount | | up to the limit | ✓ | ✓ | |
| Return dishes of a previous order, refund a bill | | ✓ | ✓ | ✓ | |
| Approve shifts, reports | | | ✓ | ✓ | |
| Accept, reject and cook tickets | | | | ✓ | ✓ |
| Cancel dishes already sent to the kitchen | | | | ✓ | |
| Floor plan, staff, settings, stock changes | | | | ✓ | |

A captain sees orders closed in the last 24 hours. The server checks every action. Hiding a button is only for convenience. System Managers can do everything.

## Working offline

Each device must open `/resto` once with a connection, after signing in. The site must use **https**, because browsers only allow offline pages on secure addresses.

Without a connection a device can take new orders, add dishes, take payment for a whole bill in cash and card, and mark food as handed over. Everything waits on that device and is sent when the connection is back. Sending twice never doubles an order or a payment. If the server refuses something, for example because another device already took the payment, it stays on the device under "Fix now".

These need a connection: splitting a bill, discounts, returns and refunds, joining or splitting tables, opening or closing a shift, and the kitchen screen. Devices do not see each other's offline orders, so print the kitchen ticket or tell the kitchen. Do not clear the browser data while something is waiting.

## How sales reach ERPNext

Paying a bill marks it paid at once. When everybody at the table has paid, a background job creates and submits one Sales Invoice for the order. It carries the order number, and its payments show which guest paid what. Dishes ordered after everybody has paid go on a second invoice with the same order number. If some guests still owe money six hours later, what was paid is booked without them. A refund makes a credit note for that guest only.

**Returns:** open a finished order under Orders, Previous, and press Return dishes. Staff choose the dishes, a reason and how the money goes back. ERPNext gets a credit note against the original Sales Invoice, and the ingredients of the returned dishes go back to stock. A shift must be open, and the money leaves that shift. The delivery charge is only given back when the whole bill comes back.

A discount can be on the full bill, on the bill of one guest, or a percentage off one dish. The cashier limit counts all of them together. On the invoice, a dish discount is on the line of the dish and the rest is the additional discount.

Receipts print on 80 mm paper, or 58 mm if a device is set to small paper under Settings. The logo, header and footer are in Resto Settings.

**Kitchen tickets on paper.** Press **Print kitchen ticket** on a sent order, or the printer sign on a card of the Kitchen screen. Only dishes the kitchen has no paper of yet are printed. If everything was printed before, it prints again marked as a copy. The ticket comes out of the default printer of the device that is used, so set the kitchen printer as the default there, or pick it in the print window. A device can also print every ticket on sending: Settings, **Print kitchen tickets when sending**.

If booking fails, for example because an account is missing, the bill stays paid and supervisors see it under Reports with a "Try again" button.

A combo is one line on the invoice, and add-ons are part of the price of their dish. The line description lists both. Under Dish sales, the money of a combo is on the combo, and its dishes are counted under "Sold in Combos".

Ingredients leave stock when the kitchen accepts the order. In Resto Settings you can also choose the moment the order is sent, or payment. A dish the kitchen rejects goes back to stock, also after it was accepted. A dish that staff cancel after the kitchen accepted it counts as used, because it was already being cooked. A dish marked as ready or served without being accepted leaves stock at that moment. Ingredients of orders that wait for the kitchen are kept aside, so new orders cannot count on them. Used ingredients are posted as Stock Entries in batches, normally within five minutes.

## Known limits

- One restaurant per site.
- Tax templates may only use "On Net Total" rows. The service charge is not taxed.
- Cash in, cash out and shift differences are recorded in the shift but are not posted to the accounts.
- Printing uses the browser, so any printer that Windows, Android or macOS can use works, by USB or network. There is no direct printer connection.
- Online orders are entered by staff. There is no link to delivery apps.
- A combo is moved, cancelled and paid as a whole. Each dish in it has its own kitchen note.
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
