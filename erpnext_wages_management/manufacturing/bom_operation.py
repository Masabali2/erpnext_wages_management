import frappe
from frappe import _
from frappe.utils import flt


def validate_wage_configuration(doc, method=None):
    """Validate direct BOM Operation wage configuration."""

    use_direct = bool(doc.get("use_direct_bom_wage_cost"))

    if use_direct:
        wage_rate = flt(doc.get("bom_wage_rate"))

        if wage_rate <= 0:
            frappe.throw(
                _(
                    "BOM Operation {0}: BOM Wage Rate Per Piece must be "
                    "greater than zero when Direct Wage Cost is enabled."
                ).format(frappe.bold(doc.operation))
            )
