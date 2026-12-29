
import frappe
from frappe import _


def get_component_expense_account(operating_component, company):
    """Get and validate the component's Expense Account for a company."""

    if not company:
        frappe.throw(
            _("Company is required to resolve the Expense Account for labour component {0}.").format(
                frappe.bold(operating_component)
            )
        )

    expense_account = frappe.db.get_value(
        "Workstation Operating Component Account",
        {
            "parent": operating_component,
            "parenttype": "Workstation Operating Component",
            "parentfield": "accounts",
            "company": company,
        },
        "expense_account",
    )

    if not expense_account:
        frappe.throw(
            _("No Expense Account is configured for labour component {0} and company {1}.").format(
                frappe.bold(operating_component),
                frappe.bold(company),
            )
        )

    account = frappe.db.get_value(
        "Account",
        expense_account,
        ["company", "is_group", "root_type"],
        as_dict=True,
    )

    if (
        not account
        or account.company != company
        or account.is_group
        or account.root_type != "Expense"
    ):
        frappe.throw(
            _("Expense Account {0} for labour component {1} must be an Expense ledger account belonging to company {2}.").format(
                frappe.bold(expense_account),
                frappe.bold(operating_component),
                frappe.bold(company),
            )
        )

    return expense_account


def get_wage_configuration(
    workstation,
    work_order_operation=None,
    company=None,
):
    """
    Resolve component-based labour wage configuration.

    Operation-specific components take priority over Workstation components.
    An enabled operation override replaces the complete Workstation list.

    Each component includes its company-specific Expense Account.
    """

    disabled_configuration = {
        "enabled": False,
        "components": [],
        "source": None,
        "source_document": None,
    }

    if not workstation:
        return disabled_configuration.copy()

    # Check operation-specific configuration first.
    if work_order_operation:
        operation = frappe.get_doc(
            "Work Order Operation",
            work_order_operation,
        )

        if (
            operation.workstation == workstation
            and operation.override_workstation_wage_settings
        ):
            source_components = (
                operation.get("operation_labour_components") or []
            )

            components = [
                {
                    "operating_component": row.operating_component,
                    "wage_rate": row.wage_rate,
                    "expense_account": get_component_expense_account(
                        row.operating_component,
                        company,
                    ),
                }
                for row in source_components
            ]

            return {
                "enabled": bool(components),
                "components": components,
                "source": "Work Order Operation",
                "source_document": operation.name,
            }

    # Fall back to Workstation configuration.
    workstation_doc = frappe.get_doc("Workstation", workstation)

    source_components = (
        workstation_doc.get("labour_wage_components") or []
    )

    components = [
        {
            "operating_component": row.operating_component,
            "wage_rate": row.wage_rate,
            "expense_account": get_component_expense_account(
                row.operating_component,
                company,
            ),
        }
        for row in source_components
    ]

    return {
        "enabled": bool(components),
        "components": components,
        "source": "Workstation" if components else None,
        "source_document": workstation_doc.name if components else None,
    }
