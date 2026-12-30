"""Staff accounts and role permissions, changed from the POS by a manager."""

import frappe
from frappe import _
from frappe.utils import cint, cstr, validate_email_address

from resto_pos import permissions
from resto_pos.utils import api, as_system, notify, parse

PROTECTED = ("Administrator", "Guest")


@api("manage_staff")
def get_staff(search=None):
	"""Everyone with a restaurant role or on the POS Profile. A search also finds other ERPNext users."""
	listed = permissions.listed_users()
	conditions = """(u.name in %(listed)s
		or exists (select 1 from `tabHas Role` h where h.parent = u.name and h.role in %(roles)s))"""
	if len(cstr(search).strip()) > 2:
		conditions = "(u.full_name like %(like)s or u.name like %(like)s)"
	users = frappe.db.sql(
		f"""select u.name, u.full_name, u.enabled from `tabUser` u
		where u.user_type = 'System User' and u.name not in %(protected)s and {conditions}
		order by u.enabled desc, u.full_name limit 200""",
		{"roles": permissions.ROLES, "listed": tuple(listed) or ("",), "like": f"%{cstr(search).strip()}%", "protected": PROTECTED},
		as_dict=True,
	)
	held = frappe.get_all(
		"Has Role",
		filters={"parenttype": "User", "parent": ["in", [user.name for user in users] or [""]]},
		fields=["parent", "role"],
	)
	pins = set(frappe.get_all("Resto Staff PIN", pluck="name"))
	for user in users:
		user.has_pin = user.name in pins
		roles = {row.role for row in held if row.parent == user.name}
		user.roles = [role for role in permissions.ROLES if role in roles]
		user.locked = "System Manager" in roles
		user.left_out = not user.locked and bool(listed) and user.name not in listed
	return users


def put_on_profile(user):
	"""Add someone to the users of the POS Profile, when it lists any."""
	pos = permissions.pos_profile()
	if not pos or not permissions.left_out(user):
		return
	other = frappe.db.sql(
		"""select 1 from `tabPOS Profile User` u join `tabPOS Profile` p on p.name = u.parent
		where u.user = %s and u.default = 1 and p.company = %s and p.disabled = 0""",
		(user, pos.company),
	)
	with as_system():
		document = frappe.get_doc("POS Profile", pos.name)
		document.append("applicable_for_users", {"user": user, "default": int(not other)})
		document.save()


def check_roles(roles):
	roles = parse(roles, [])
	if any(role not in permissions.ROLES for role in roles):
		frappe.throw(_("Choose restaurant roles only."))
	return roles


@api("manage_staff", write=True)
def set_roles(user, roles):
	"""Give someone their restaurant roles. Their other ERPNext roles are left alone."""
	roles = check_roles(roles)
	document = frappe.get_doc("User", user)
	held = {row.role for row in document.roles}
	if user in PROTECTED or "System Manager" in held:
		frappe.throw(_("Change this account in ERPNext."), frappe.PermissionError)
	if document.user_type != "System User":
		frappe.throw(_("This is not a staff account."), frappe.PermissionError)
	if user == frappe.session.user and permissions.MANAGER not in roles:
		frappe.throw(_("You cannot take the manager role from yourself."))
	document.set("roles", [row for row in document.roles if row.role not in permissions.ROLES])
	for role in roles:
		document.append("roles", {"role": role})
	document.flags.ignore_permissions = True
	document.save()
	if roles:
		put_on_profile(user)


@api("manage_staff", write=True)
def add_staff(full_name, email, password, roles):
	"""A new account that can only use the restaurant."""
	roles = check_roles(roles)
	full_name, email = cstr(full_name).strip(), cstr(email).strip().lower()
	if not full_name or not roles:
		frappe.throw(_("Enter a name and choose at least one role."))
	validate_email_address(email, throw=True)
	if frappe.db.exists("User", email):
		frappe.throw(_("{0} already has an account. Search for it and set its roles.").format(email))
	user = frappe.new_doc("User")
	user.update(
		{
			"email": email,
			"first_name": full_name,
			"send_welcome_email": 0,
			"new_password": password,
			"user_type": "System User",
			"roles": [{"role": role} for role in roles],
		}
	)
	user.flags.ignore_permissions = True
	user.insert()
	put_on_profile(user.name)
	return user.name


@api("edit_settings")
def get_permissions():
	allowed = permissions.matrix()
	return {
		"roles": permissions.ROLES,
		"groups": [
			{
				"label": _(label),
				"rows": [
					{
						"capability": capability,
						"label": _(text),
						"roles": [role for role in permissions.ROLES if role in allowed[capability]],
						"locked": [role for role in permissions.ROLES if (capability, role) in permissions.LOCKED],
					}
					for capability, text in rows
				],
			}
			for label, rows in permissions.GROUPS
		],
	}


@api("edit_settings", write=True)
def set_permission(capability, role, allowed):
	"""Change one box of the permission table. Only differences from the defaults are stored."""
	if capability not in permissions.CAPABILITIES or role not in permissions.ROLES:
		frappe.throw(_("Unknown permission."))
	if (capability, role) in permissions.LOCKED:
		frappe.throw(_("A manager always keeps this permission."))
	allowed = cint(allowed)
	conf = frappe.get_doc("Resto Settings")
	conf.set(
		"permissions",
		[row for row in conf.permissions if (row.capability, row.role) != (capability, role)],
	)
	if bool(allowed) != (role in permissions.CAPABILITIES[capability]):
		conf.append("permissions", {"capability": capability, "role": role, "allowed": allowed})
	conf.flags.ignore_permissions = True
	conf.save()
	notify("permissions")


@api("edit_settings", write=True)
def reset_permissions():
	conf = frappe.get_doc("Resto Settings")
	conf.set("permissions", [])
	conf.flags.ignore_permissions = True
	conf.save()
	notify("permissions")
