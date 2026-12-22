from resto_pos.reporting import script_report


def execute(filters=None):
	return script_report("item_group_sales", filters)
