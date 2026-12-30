
import frappe
from frappe import _
from frappe.utils import flt


def validate_labour_components(
    components,
    require_components=False,
):
    """
    Validate a list of labour wage components.

    Shared by Workstation, Work Order Operation and BOM Operation.
    """

    components = components or []

    if require_components and not components:
        frappe.throw(
            _("Add at least one Labour Component when wage configuration is enabled.")
        )

    seen_components = set()

    for row in components:
        component = row.operating_component

        if not component:
            frappe.throw(_("Labour Component is required."))

        if component in seen_components:
            frappe.throw(
                _("Labour Component {0} is added more than once.").format(
                    frappe.bold(component)
                )
            )

        seen_components.add(component)

        cost_type = frappe.db.get_value(
            "Workstation Operating Component",
            component,
            "cost_type",
        )

        if cost_type != "Labour":
            frappe.throw(
                _("Operating Component {0} must be classified as Labour.").format(
                    frappe.bold(component)
                )
            )

        if flt(row.wage_rate) <= 0:
            frappe.throw(
                _("Wage Rate Per Piece must be greater than zero for {0}.").format(
                    frappe.bold(component)
                )
            )
