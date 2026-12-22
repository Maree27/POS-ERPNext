from resto_pos.reporting import script_report


def execute(filters=None):
	return script_report("customer_days", filters)
