
import frappe
from frappe.utils import flt

from erpnext_wages_management.services.wage_configuration import (
    get_wage_configuration,
)
from erpnext_wages_management.services.wage_validation import (
    validate_labour_components,
)


def get_bom_operation_wage_quantity(doc, operation):
    """Return the quantity processed by an operation for this BOM batch."""

    if not doc.track_semi_finished_goods:
        return flt(doc.quantity)

    if operation.is_final_finished_good:
        return flt(doc.quantity)

    return flt(operation.finished_good_qty)


def calculate_bom_wages(doc, method=None):
    """
    Validate BOM labour configuration and calculate planned wages.

    BOM-specific components replace Workstation defaults when enabled.
    Otherwise, Workstation defaults are used.
    """

    total_planned_wages = 0

    for operation in doc.get("operations") or []:
        if operation.use_bom_labour_wage_configuration:
            components = operation.get("bom_labour_wage_components") or []

            validate_labour_components(
                components,
                require_components=True,
            )

            wage_components = components
        else:
            configuration = get_wage_configuration(
                workstation=operation.workstation,
            )
            wage_components = configuration["components"]

        wage_rate = sum(
            flt(row.get("wage_rate") if isinstance(row, dict) else row.wage_rate)
            for row in wage_components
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
