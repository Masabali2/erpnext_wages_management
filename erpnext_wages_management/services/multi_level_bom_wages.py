import frappe
from frappe.utils import flt

from erpnext.manufacturing.doctype.work_order.work_order import (
    get_operation_target_qty,
)

from erpnext_wages_management.manufacturing.work_order import (
    get_operation_wage_rate,
)


def _is_sub_assembly_operation(operation, work_order_doc):
    """Return True when the operation is an exploded Sub-Assembly operation.

    A Sub-Assembly operation is one whose source BOM (operation.bom) differs
    from the Work Order's Parent BOM (doc.bom_no). Manual operations without
    a BOM reference are Parent BOM operations.

    The source BOM relationship uses the same operation.bom field that the
    existing BOM Operation capture rules use (expected_bom =
    operation.get("bom") or doc.bom_no), so classification is consistent
    with capture. Row order, finished_good, and operation position are not
    used for classification.
    """
    bom = operation.get("bom")
    parent_bom = work_order_doc.bom_no or ""
    return bool(bom) and bom != parent_bom


def _sub_assembly_operation_names(doc):
    """Return the child-row names of Sub-Assembly Work Order Operations."""
    return [
        operation.name
        for operation in doc.get("operations") or []
        if _is_sub_assembly_operation(operation, doc)
    ]


def calculate_sub_assembly_planned_wages(doc):
    """Return the total planned wages for Sub-Assembly operations only.

    Iterates doc.operations, includes only Sub-Assembly operations, and uses
    ERPNext's get_operation_target_qty() for the quantity together with the
    existing get_operation_wage_rate() resolver for the per-piece rate.

    Parent BOM operations are excluded. Captured snapshots, explicit
    overrides, and captured disabled configurations are all respected through
    the existing resolver. Does not modify existing operation-level or Work
    Order totals.
    """
    total = 0

    for operation in doc.get("operations") or []:
        if not _is_sub_assembly_operation(operation, doc):
            continue

        target_qty = flt(get_operation_target_qty(doc, operation))

        wage_rate = flt(
            get_operation_wage_rate(
                operation,
                company=doc.company,
                work_order_doc=doc,
            )
        )

        total += target_qty * wage_rate

    return flt(total)


def calculate_sub_assembly_actual_wages(doc):
    """Return the total actual wages for Sub-Assembly operations.

    Sums total_labour_wage from submitted Job Cards whose operation_id
    references a Sub-Assembly Work Order Operation of this Work Order.
    Cancelled Job Cards (docstatus != 1) and Job Cards of separate Work
    Orders are excluded. Returns zero when there are no Sub-Assembly
    operations.
    """
    if not doc.name or doc.is_new():
        return 0

    sub_assembly_op_names = _sub_assembly_operation_names(doc)

    if not sub_assembly_op_names:
        return 0

    result = frappe.db.sql(
        """
        SELECT COALESCE(SUM(total_labour_wage), 0)
        FROM `tabJob Card`
        WHERE work_order = %(work_order)s
          AND docstatus = 1
          AND operation_id IN %(operation_ids)s
        """,
        {
            "work_order": doc.name,
            "operation_ids": tuple(sub_assembly_op_names),
        },
    )

    return flt(result[0][0]) if result else 0


def calculate_sub_assembly_wages(doc):
    """Calculate and assign Sub-Assembly planned and actual wage costs.

    Assigns doc.sub_assembly_planned_wages_cost and
    doc.sub_assembly_actual_wages_cost without modifying the existing
    planned_wages_cost or actual_wages_cost fields.
    """
    doc.sub_assembly_planned_wages_cost = flt(
        calculate_sub_assembly_planned_wages(doc)
    )
    doc.sub_assembly_actual_wages_cost = flt(
        calculate_sub_assembly_actual_wages(doc)
    )


def refresh_parent_work_order_wages(doc, method=None):
    """Save the parent Work Order so its validation handlers recalculate
    the Sub-Assembly reporting fields.

    Skips the save only when the existing corrective Job Card handler has
    already refreshed the parent Work Order: that happens for a corrective
    Job Card when Manufacturing Settings
    add_corrective_operation_cost_in_finished_good_valuation is not set.
    In all other cases, including ordinary Job Cards, the parent Work Order
    is refreshed.
    """

    if not doc.work_order:
        return

    if doc.is_corrective_job_card:
        include_corrective_cost = frappe.db.get_single_value(
            "Manufacturing Settings",
            "add_corrective_operation_cost_in_finished_good_valuation",
        )

        # The existing corrective handler already saved the parent Work
        # Order in this case; avoid a duplicate save.
        if not include_corrective_cost:
            return

    work_order = frappe.get_doc("Work Order", doc.work_order)
    work_order.flags.ignore_validate_update_after_submit = True
    work_order.save()
