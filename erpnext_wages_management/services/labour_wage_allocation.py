
import frappe
from frappe.utils import flt


WAGE_ALLOCATION_TOLERANCE = 0.01


def get_job_card_wage_totals(work_order):
    """Return submitted Job Card wages grouped by operation and expense account."""

    job_cards = frappe.get_all(
        "Job Card",
        filters={
            "work_order": work_order,
            "docstatus": 1,
        },
        fields=[
            "name",
            "operation_id",
            "wage_quantity",
            "total_labour_wage",
        ],
    )

    wage_totals = {}

    for job_card in job_cards:
        snapshots = frappe.get_all(
            "Job Card Wage Component Snapshot",
            filters={
                "parent": job_card.name,
                "parenttype": "Job Card",
                "parentfield": "wage_component_snapshot",
            },
            fields=[
                "operating_component",
                "expense_account",
                "wage_rate",
            ],
        )

        wage_quantity = flt(job_card.wage_quantity)

        if wage_quantity < 0:
            frappe.throw(
                f"Job Card {job_card.name} has an invalid "
                "negative labour wage quantity."
            )

        snapshot_total = 0

        for snapshot in snapshots:
            operation_id = job_card.operation_id
            expense_account = snapshot.expense_account
            wage_rate = flt(snapshot.wage_rate)

            if not operation_id or not expense_account:
                frappe.throw(
                    f"Job Card {job_card.name} has an incomplete "
                    "labour wage snapshot."
                )

            if wage_rate < 0:
                frappe.throw(
                    f"Job Card {job_card.name} has an invalid "
                    f"wage rate for {snapshot.operating_component}."
                )

            if wage_rate <= 0 or wage_quantity <= 0:
                continue

            component_wage = wage_quantity * wage_rate
            snapshot_total += component_wage

            key = (operation_id, expense_account)

            wage_totals[key] = (
                wage_totals.get(key, 0) + component_wage
            )

        if (
            abs(snapshot_total - flt(job_card.total_labour_wage))
            > WAGE_ALLOCATION_TOLERANCE
        ):
            frappe.throw(
                f"Labour wage snapshot total does not match Job Card "
                f"{job_card.name} total labour wage."
            )

    return wage_totals


def get_allocated_wage_totals(work_order):
    """Return wages already allocated by submitted Manufacture Stock Entries."""

    rows = frappe.db.sql(
        """
        SELECT
            lct.operation_id,
            lct.expense_account,
            SUM(lct.base_amount) AS allocated_amount
        FROM `tabLanded Cost Taxes and Charges` lct
        INNER JOIN `tabStock Entry` se
            ON se.name = lct.parent
        WHERE
            se.work_order = %s
            AND se.purpose = 'Manufacture'
            AND se.docstatus = 1
            AND lct.has_labour_wage_cost = 1
        GROUP BY
            lct.operation_id,
            lct.expense_account
        """,
        (work_order,),
        as_dict=True,
    )

    return {
        (row.operation_id, row.expense_account): flt(row.allocated_amount)
        for row in rows
    }


def get_remaining_labour_wage_allocation(work_order):
    """Calculate unallocated wages and reject historical over-allocation."""

    wage_totals = get_job_card_wage_totals(work_order)
    allocated_totals = get_allocated_wage_totals(work_order)

    remaining_allocations = []

    # Check keys from both sources, including orphaned historical allocations.
    all_keys = set(wage_totals) | set(allocated_totals)

    for operation_id, expense_account in sorted(all_keys):
        total_wage = flt(
            wage_totals.get((operation_id, expense_account), 0)
        )

        allocated = flt(
            allocated_totals.get((operation_id, expense_account), 0)
        )

        remaining = total_wage - allocated

        if remaining < -WAGE_ALLOCATION_TOLERANCE:
            frappe.throw(
                f"Labour wage over-allocation detected for operation "
                f"{operation_id}, expense account {expense_account}. "
                f"Submitted Job Card wages: {total_wage:.2f}; "
                f"already allocated: {allocated:.2f}. "
                "Review the submitted Stock Entries and Job Cards "
                "before creating another Manufacture Stock Entry."
            )

        if remaining > WAGE_ALLOCATION_TOLERANCE:
            remaining_allocations.append({
                "operation_id": operation_id,
                "expense_account": expense_account,
                "amount": remaining,
            })

    return remaining_allocations
