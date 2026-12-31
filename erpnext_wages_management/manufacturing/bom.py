import frappe
from frappe import _
from frappe.utils import flt

from erpnext_wages_management.services.wage_configuration import (
    get_wage_configuration,
)


def validate_bom_operation_wage_configuration(bom_doc, operation):
    """Validate direct BOM Operation wage configuration (run from BOM parent)."""

    use_direct = bool(operation.get("use_direct_bom_wage_cost"))

    if use_direct:
        wage_rate = flt(operation.get("bom_wage_rate"))

        if wage_rate <= 0:
            frappe.throw(
                _(
                    "BOM Operation {0}: BOM Wage Rate Per Piece must be "
                    "greater than zero when Direct Wage Cost is enabled."
                ).format(frappe.bold(operation.operation))
            )


def get_bom_operation_wage_quantity(doc, operation):
    """Return the quantity processed by an operation for this BOM batch."""

    if not doc.track_semi_finished_goods:
        return flt(doc.quantity)

    if operation.is_final_finished_good:
        return flt(doc.quantity)

    return flt(operation.finished_good_qty)


def calculate_bom_wages(doc, method=None):
    """Calculate BOM planned wages independently of machine operating costs."""

    total_planned_wages = 0

    for operation in doc.get("operations") or []:
        validate_bom_operation_wage_configuration(doc, operation)

        # Method 1: Direct per-piece wage configured on this BOM Operation.
        if operation.get("use_direct_bom_wage_cost"):
            wage_rate = flt(operation.get("bom_wage_rate"))

        # Method 2: Workstation Labour Component defaults.
        else:
            configuration = get_wage_configuration(
                workstation=operation.workstation,
            )

            wage_rate = sum(
                flt(row.get("wage_rate"))
                for row in configuration["components"]
            )

        operation_qty = get_bom_operation_wage_quantity(
            doc,
            operation,
        )

        operation.planned_wages_cost = flt(
            operation_qty * wage_rate,
            operation.precision("planned_wages_cost"),
        )

        total_planned_wages += operation.planned_wages_cost

    doc.planned_wages_cost = flt(
        total_planned_wages,
        doc.precision("planned_wages_cost"),
    )
