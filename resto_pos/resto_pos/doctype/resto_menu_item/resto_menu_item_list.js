frappe.listview_settings["Resto Menu Item"] = {
	onload(list) {
		list.page.add_inner_button(__("Upload from Excel"), () => window.open("/resto/upload"));
	},
};
