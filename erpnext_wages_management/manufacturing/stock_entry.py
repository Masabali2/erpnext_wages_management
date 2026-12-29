
import erpnext
import frappe
from frappe import _
from frappe.utils import flt

from erpnext.accounts.doctype.journal_entry.journal_entry import (
    get_exchange_rate,
)

from erpnext_wages_management.services.labour_wage_allocation import (
    get_remaining_labour_wage_allocation,
)


def add_labour_wage_costs(doc, method=None):
    """Append unallocated Job Card wages to Manufacture Stock Entry costs."""

    if doc.docstatus != 0:
        return

    if doc.purpose != "Manufacture" or not doc.work_order:
        return

    # Remove only our own rows so repeated validation cannot duplicate them.
    doc.set(
        "additional_costs",
        [
            row
            for row in doc.get("additional_costs")
            if not row.get("has_labour_wage_cost")
        ],
    )

    allocations = get_remaining_labour_wage_allocation(doc.work_order)

    if not allocations:
        return

    company_currency = erpnext.get_company_currency(doc.company)
    amount_precision = frappe.get_precision(
        "Landed Cost Taxes and Charges",
        "amount",
    )

    for allocation in allocations:
        expense_account = allocation["expense_account"]
        operation_id = allocation["operation_id"]
        company_amount = flt(allocation["amount"])

        account_currency = (
            frappe.get_cached_value(
                "Account",
                expense_account,
                "account_currency",
            )
            or company_currency
        )

        if account_currency == company_currency:
            exchange_rate = 1
        else:
            exchange_rate = flt(
                get_exchange_rate(
                    doc.posting_date,
                    account=expense_account,
                    account_currency=account_currency,
                    company=doc.company,
                )
            )

        if exchange_rate <= 0:
            frappe.throw(
                _("Unable to determine exchange rate for expense account {0}.")
                .format(expense_account)
            )

        account_amount = flt(
            company_amount / exchange_rate,
            amount_precision,
        )

        if account_amount <= 0:
            continue

        operation_name = frappe.db.get_value(
            "Work Order Operation",
            operation_id,
            "operation",
        )

        if not operation_name:
            frappe.throw(
                _("Operation {0} could not be found for labour wage allocation.")
                .format(operation_id)
            )

        doc.append(
            "additional_costs",
            {
                "expense_account": expense_account,
                "description": _("Labour Wages for operation {0}").format(
                    operation_name
                ),
                "amount": account_amount,
                "account_currency": account_currency,
                "exchange_rate": exchange_rate,
                "operation_id": operation_id,
                "has_labour_wage_cost": 1,
                "has_operating_cost": 0,
            },
        )
