import frappe
from frappe import _
from frappe.utils import flt

from erpnext_wages_management.services.wage_validation import (
    validate_labour_components,
)


def validate_wage_configuration(doc, method=None):
    """Validate direct or legacy BOM Operation wage configuration."""

    use_direct = bool(doc.get("use_direct_bom_wage_cost"))
    use_legacy = bool(doc.get("use_bom_labour_wage_configuration"))

    # The two BOM-level wage methods are mutually exclusive.
    if use_direct and use_legacy:
        frappe.throw(
            _(
                "BOM Operation {0}: Direct Wage Cost and legacy Labour "
                "Components cannot both be enabled."
            ).format(frappe.bold(doc.operation))
        )

    if use_direct:
        wage_rate = flt(doc.get("bom_wage_rate"))

        if wage_rate <= 0:
            frappe.throw(
                _(
                    "BOM Operation {0}: BOM Wage Rate Per Piece must be "
                    "greater than zero when Direct Wage Cost is enabled."
                ).format(frappe.bold(doc.operation))
            )

        return

    # Preserve validation of existing legacy configurations.
    if use_legacy:
        validate_labour_components(
            doc.get("bom_labour_wage_components") or [],
            require_components=True,
        )
