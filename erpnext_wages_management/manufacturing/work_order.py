import frappe
from frappe import _
from frappe.utils import flt

from erpnext.manufacturing.doctype.work_order.work_order import (
    get_operation_target_qty,
)

from erpnext_wages_management.services.wage_configuration import (
    get_wage_configuration,
)


def capture_bom_wage_configuration(doc):
    """
    Capture BOM Operation wage configuration on each Work Order Operation
    exactly once.

    Both enabled and disabled BOM configuration decisions are captured,
    preventing subsequent BOM edits from changing existing Work Orders.
    """

    for operation in doc.get("operations") or []:
        if operation.get("bom_wage_configuration_captured"):
            continue

        bom_operation = operation.get("bom_operation")

        if not bom_operation:
            continue

        source = frappe.db.get_value(
            "BOM Operation",
            bom_operation,
            [
                "parent",
                "operation",
                "use_bom_labour_wage_configuration",
            ],
            as_dict=True,
        )

        if not source:
            frappe.throw(
                _("BOM Operation {0} could not be found.").format(
                    frappe.bold(bom_operation)
                )
            )

        if (
            source.parent != (operation.get("bom") or doc.bom_no)
            or source.operation != operation.operation
        ):
            frappe.throw(
                _(
                    "BOM Operation {0} does not match Work Order Operation {1}."
                ).format(
                    frappe.bold(bom_operation),
                    frappe.bold(operation.operation),
                )
            )

        enabled = flt(source.use_bom_labour_wage_configuration)
        components = []

        if enabled:
            components = frappe.get_all(
                "Work Order Operation Wage Component",
                filters={
                    "parent": bom_operation,
                    "parenttype": "BOM Operation",
                    "parentfield": "bom_labour_wage_components",
                },
                fields=[
                    "operating_component",
                    "wage_rate",
                ],
                order_by="idx",
            )

            if not components:
                frappe.throw(
                    _(
                        "BOM Operation {0} has BOM labour wage configuration "
                        "enabled but contains no Labour Components."
                    ).format(frappe.bold(bom_operation))
                )

        operation.set("bom_labour_wage_components", [])

        for component in components:
            operation.append(
                "bom_labour_wage_components",
                {
                    "operating_component": component.operating_component,
                    "wage_rate": component.wage_rate,
                },
            )

        operation.bom_wage_configuration_enabled = enabled
        operation.bom_wage_configuration_captured = 1


def get_operation_wage_rate(operation, company=None):
    """Return the resolved total per-piece labour wage rate."""

    configuration = get_wage_configuration(
        workstation=operation.workstation,
        work_order_operation=operation,
        company=company,
    )

    return sum(
        flt(row.get("wage_rate"))
        for row in configuration["components"]
    )
def calculate_actual_work_order_wages(doc):
    """Sum actual wages from submitted Job Cards."""

    if not doc.name or doc.is_new():
        return 0

    result = frappe.db.sql(
        """
        SELECT COALESCE(SUM(total_labour_wage), 0)
        FROM `tabJob Card`
        WHERE work_order = %s
          AND docstatus = 1
        """,
        (doc.name,),
    )

    return flt(result[0][0]) if result else 0


def calculate_work_order_wages(doc, method=None):
    """Capture BOM wage settings and calculate planned and actual wages."""

    capture_bom_wage_configuration(doc)

    planned_wages = 0

    for operation in doc.get("operations") or []:
        target_qty = get_operation_target_qty(doc, operation)

        wage_rate = get_operation_wage_rate(operation)

        operation_planned_wages = flt(target_qty) * flt(wage_rate)

        operation.planned_wages_cost = flt(operation_planned_wages)

        planned_wages += operation_planned_wages

    doc.planned_wages_cost = flt(planned_wages)

    doc.actual_wages_cost = calculate_actual_work_order_wages(doc)
