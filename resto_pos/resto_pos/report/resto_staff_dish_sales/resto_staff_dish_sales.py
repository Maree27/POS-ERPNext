from resto_pos.reporting import script_report


def execute(filters=None):
	return script_report("staff_dish_sales", filters)
