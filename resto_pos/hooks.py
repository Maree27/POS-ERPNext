app_name = "resto_pos"
app_title = "Resto POS"
app_publisher = "Umair Akbar"
app_description = "Restaurant point of sale for ERPNext 16"
app_license = "gpl-3.0"

required_apps = ["erpnext"]

add_to_apps_screen = [
	{
		"name": "resto_pos",
		"logo": "/assets/resto_pos/images/logo.svg",
		"title": "Resto POS",
		"route": "/resto",
		"desk_route": "/desk/resto-pos",
		"has_permission": "resto_pos.permissions.has_app_permission",
	}
]

# The POS is a single page app, so every path under /resto serves the same page.
website_route_rules = [{"from_route": "/resto/<path:app_path>", "to_route": "resto"}]

after_install = "resto_pos.install.after_install"
after_migrate = "resto_pos.install.after_migrate"
before_uninstall = "resto_pos.install.before_uninstall"

doc_events = {
	"BOM": {
		"on_submit": "resto_pos.recipes.clear_cache",
		"on_update_after_submit": "resto_pos.recipes.clear_cache",
		"on_cancel": "resto_pos.recipes.clear_cache",
	},
	"Item": {
		"on_update": ["resto_pos.recipes.clear_cache", "resto_pos.menu.item_changed"],
		"on_trash": ["resto_pos.recipes.clear_cache", "resto_pos.menu.item_changed"],
	},
	"Item Price": {"on_update": "resto_pos.menu.item_changed", "on_trash": "resto_pos.menu.item_changed"},
	"Item Group": {"on_update": "resto_pos.menu.group_changed"},
	"POS Profile": {"on_update": "resto_pos.menu.profile_changed"},
}

scheduler_events = {
	"cron": {
		"*/5 * * * *": [
			"resto_pos.stock.post_usage",
			"resto_pos.invoicing.retry_invoices",
			"resto_pos.shift_entries.sync",
		]
	},
}
