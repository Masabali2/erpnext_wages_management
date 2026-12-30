
import frappe
from frappe import _

from erpnext_wages_management.services.wage_validation import (
    validate_labour_components,
)


def validate_wage_configuration(doc, method=None):
    """Validate operation-specific labour wage components."""

    # When override is disabled, Workstation configuration applies.
    if not doc.override_workstation_wage_settings:
        return

    if not doc.workstation:
        frappe.throw(
            _("Select a Workstation before enabling labour wage override.")
        )

    # An enabled override must contain its own complete component list.
    validate_labour_components(
        doc.get("operation_labour_components") or [],
        require_components=True,
    )
