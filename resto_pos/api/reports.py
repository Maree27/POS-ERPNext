from resto_pos import reporting
from resto_pos.utils import api


@api("view_reports")
def summary(from_date, to_date):
	return reporting.summary({"from_date": from_date, "to_date": to_date})


@api("view_reports")
def report(name, from_date, to_date):
	columns, rows = reporting.run(name, {"from_date": from_date, "to_date": to_date})
	return {"columns": columns, "rows": rows}
