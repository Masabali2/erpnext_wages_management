
import frappe
from frappe.utils import flt

from erpnext_wages_management.services.wage_validation import (
    validate_labour_components,
)


def validate_wage_configuration(doc, method=None):
    """Validate labour wage components configured on a Workstation."""

    validate_labour_components(
        doc.get("labour_wage_components") or [],
        require_components=False,
    )


def calculate_net_wages_cost(doc, method=None):
    """Calculate total labour wage cost per piece."""

    doc.net_wages_cost = sum(
        flt(row.wage_rate)
        for row in doc.get("labour_wage_components") or []
    )


def copy_labour_defaults_from_workstation_type(doc, method=None):
    """Copy labour defaults when a Workstation Type is first selected or changed."""

    if doc.is_new():
        # A new Workstation without a type can have its own configuration.
        if not doc.workstation_type:
            return
    elif not doc.has_value_changed("workstation_type"):
        # Preserve independently edited labour components on ordinary saves.
        return

    # If an existing Workstation's type is cleared, clear its copied defaults.
    if not doc.workstation_type:
        doc.set("labour_wage_components", [])
        return

    workstation_type = frappe.get_doc(
        "Workstation Type",
        doc.workstation_type,
    )

    # Replace the entire table; do not merge with the previous configuration.
    doc.set("labour_wage_components", [])

    for row in workstation_type.get("labour_wage_components") or []:
        doc.append(
            "labour_wage_components",
            {
                "operating_component": row.operating_component,
                "wage_rate": row.wage_rate,
            },
        )
