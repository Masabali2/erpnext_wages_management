
import frappe
from frappe import _
from frappe.utils import flt


def validate_wage_configuration(doc, method=None):
    """Validate operation-specific labour wage components."""

    # When override is disabled, Workstation configuration applies.
    if not doc.override_workstation_wage_settings:
        return

    if not doc.workstation:
        frappe.throw(
            _("Select a Workstation before enabling labour wage override.")
        )

    components = doc.get("operation_labour_components") or []

    # An enabled override must contain its own complete component list.
    if not components:
        frappe.throw(
            _("Add at least one Labour Component when the override is enabled.")
        )

    seen_components = set()

    for row in components:
        component = row.operating_component

        if not component:
            frappe.throw(_("Labour Component is required."))

        # Prevent duplicate components.
        if component in seen_components:
            frappe.throw(
                _("Labour Component {0} is added more than once.").format(
                    frappe.bold(component)
                )
            )

        seen_components.add(component)

        # Only Labour operating components are permitted.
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

        # Every override component needs a positive per-piece rate.
        if flt(row.wage_rate) <= 0:
            frappe.throw(
                _("Wage Rate Per Piece must be greater than zero for {0}.").format(
                    frappe.bold(component)
                )
            )
