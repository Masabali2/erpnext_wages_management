import frappe
from frappe.utils import flt

from erpnext.manufacturing.doctype.work_order.work_order import (
    get_operation_target_qty,
)


def get_operation_wage_rate(operation):
    """Return the total per-piece labour rate for a Work Order operation."""

    # An enabled operation override replaces the Workstation configuration.
    if operation.override_workstation_wage_settings:
        components = operation.get("operation_labour_components") or []
    else:
        if not operation.workstation:
            return 0

        components = frappe.get_all(
            "Workstation Wage Component",
             filters={
                "parent": operation.workstation,
                "parenttype": "Workstation",
                "parentfield": "labour_wage_components",
            },
            fields=["wage_rate"],
        )

    return sum(flt(row.wage_rate) for row in components)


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
    """Calculate planned and actual labour wages for a Work Order."""

    planned_wages = 0

    for operation in doc.get("operations") or []:
        target_qty = get_operation_target_qty(doc, operation)
        wage_rate = get_operation_wage_rate(operation)

        planned_wages += flt(target_qty) * flt(wage_rate)

    doc.planned_wages_cost = flt(planned_wages)
    doc.actual_wages_cost = calculate_actual_work_order_wages(doc)